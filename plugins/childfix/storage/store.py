"""Lossless extent store for Codex rollout files. Offsets refer to the original bytes."""
import errno
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import time
import zlib

BLOCK = 64 * 1024
# A rollout timestamp varies between children. Cut before the following JSON field
# so identical record bodies get the same key even when their absolute offsets differ.
BOUNDARY = re.compile(rb'\n|,"type":')


def volume_name(directory):
    digest = hashlib.sha256(str(directory).casefold().encode()).hexdigest()[:24]
    return f"//localhost/childfix-{digest}"


def chunks(data, opaque=False):
    start = 0
    for match in (() if opaque else BOUNDARY.finditer(data)):
        end = match.end() if match[0] == b"\n" else match.start()
        while start < end:
            stop = min(start + BLOCK, end)
            yield data[start:stop]
            start = stop
    while start < len(data):
        yield data[start:start + BLOCK]
        start += BLOCK


class Store:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        import msvcrt
        self.lock = (self.directory / "writer.lock").open("a+b")
        self.lock.seek(0)
        try:
            msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.lock.close()
            raise RuntimeError("This rollout store already has a writer.")
        try:
            self.db = sqlite3.connect(self.directory / "rollouts.sqlite", check_same_thread=False)
            self.initialize()
        except BaseException:
            if hasattr(self, "db"):
                self.db.close()
            self.lock.close()
            raise

    def initialize(self):
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA foreign_keys=ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2):
            raise ValueError("Unsupported rollout store version")
        self.db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS nodes(
                id INTEGER PRIMARY KEY, parent INTEGER REFERENCES nodes(id), name TEXT COLLATE NOCASE,
                mode INTEGER NOT NULL, size INTEGER NOT NULL DEFAULT 0,
                created INTEGER NOT NULL, modified INTEGER NOT NULL, UNIQUE(parent,name));
            CREATE TABLE IF NOT EXISTS blocks(hash BLOB NOT NULL PRIMARY KEY, data BLOB NOT NULL, compressed INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS parts(
                node INTEGER REFERENCES nodes(id) ON DELETE CASCADE, pos INTEGER NOT NULL,
                hash BLOB NOT NULL REFERENCES blocks(hash), PRIMARY KEY(node,pos)) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS by_hash ON parts(hash);
            CREATE TRIGGER IF NOT EXISTS free_unused AFTER DELETE ON parts BEGIN
                DELETE FROM blocks WHERE hash=old.hash AND NOT EXISTS(SELECT 1 FROM parts WHERE hash=old.hash);
            END;
            COMMIT;
        """)
        with self.db:
            if version == 0:
                self.db.execute("PRAGMA user_version=1")
            now = time.time_ns()
            self.db.execute("INSERT OR IGNORE INTO nodes(id,parent,name,mode,created,modified) VALUES(1,NULL,'',?, ?,?)",
                            (0o40700, now, now))
            self.db.execute("DELETE FROM nodes WHERE name IS NULL")
        self.retained = None
        if version == 2:
            from retained import RetainedFiles
            self.retained = RetainedFiles(self.db)
            self.retained.collect()
            self.retained.sweep_unpublished()

    def file_info(self, node):
        if self.retained and (row := self.retained.lookup(node["id"])):
            with self.retained.open(row) as file:
                info = os.fstat(file.fileno())
            return dict(dict(node),size=info.st_size,modified=info.st_mtime_ns)
        return node

    def close(self):
        self.db.close()
        self.lock.close()

    def extent_rows(self, node, start, end):
        # Include the preceding block because an I/O request can start inside it.
        rows = self.db.execute("""
            SELECT pos,hash,data,compressed FROM parts JOIN blocks USING(hash)
            WHERE node=? AND pos>=coalesce((SELECT max(pos) FROM parts WHERE node=? AND pos<=?),?)
              AND pos<? ORDER BY pos""", (node, node, start, start, end))
        for pos, digest, encoded, compressed in rows:
            value = zlib.decompress(encoded) if compressed else encoded
            if hashlib.sha256(value).digest() != digest:
                raise OSError(errno.EIO, "Stored extent failed verification")
            yield pos, value

    def read(self, node, offset, length):
        if self.retained and (row := self.retained.lookup(node)):
            with self.retained.open(row) as file:
                file.seek(offset)
                return file.read(length)
        buf = bytearray(length)
        for pos, data in self.extent_rows(node, offset, offset + length):
            lo, hi = max(pos, offset), min(pos + len(data), offset + length)
            if lo < hi:
                buf[lo-offset:hi-offset] = data[lo-pos:hi-pos]
        return bytes(buf)

    def write(self, node, offset, data, opaque=False):
        if not data:
            return
        if self.retained and (row := self.retained.lookup(node)):
            with self.retained.open(row,write=True) as file:
                file.seek(offset)
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
                self.db.execute("UPDATE nodes SET size=?,modified=? WHERE id=?",
                                (os.fstat(file.fileno()).st_size,time.time_ns(),node))
            return
        end = offset + len(data)
        left = right = b""
        begin = offset
        for pos, old in self.extent_rows(node, offset, end):
            old_end = pos + len(old)
            if old_end < offset:
                continue
            if pos < offset:
                left, begin = old[:offset-pos], pos
            if old_end > end:
                right = old[end-pos:]
        self.db.execute("DELETE FROM parts WHERE node=? AND pos>=? AND pos<?", (node, begin, end))
        pos = begin
        for chunk in chunks(left + data + right, opaque=opaque):
            digest = hashlib.sha256(chunk).digest()
            if not self.db.execute("SELECT 1 FROM blocks WHERE hash=?", (digest,)).fetchone():
                packed = zlib.compress(chunk, 1) if len(chunk) >= 256 and not opaque else chunk
                compressed = len(packed) < len(chunk)
                self.db.execute("INSERT INTO blocks VALUES(?,?,?)",
                                (digest, packed if compressed else chunk, int(compressed)))
            self.db.execute("INSERT INTO parts VALUES(?,?,?)", (node, pos, digest))
            pos += len(chunk)
        self.db.execute("UPDATE nodes SET size=max(size,?), modified=? WHERE id=?", (end, time.time_ns(), node))

    def truncate(self, node, size):
        if self.retained and (row := self.retained.lookup(node)):
            with self.retained.open(row,write=True) as file:
                file.truncate(size)
                file.flush()
                os.fsync(file.fileno())
            self.db.execute("UPDATE nodes SET size=?,modified=? WHERE id=?",(size,time.time_ns(),node))
            return
        last = next(iter(self.extent_rows(node, max(0,size-1), size)), None)
        self.db.execute("DELETE FROM parts WHERE node=? AND pos>=?", (node, size))
        if last and last[0] + len(last[1]) > size:
            self.db.execute("DELETE FROM parts WHERE node=? AND pos=?", (node,last[0]))
            self.write(node, last[0], last[1][:size-last[0]])
        self.db.execute("UPDATE nodes SET size=?,modified=? WHERE id=?", (size,time.time_ns(),node))

    def lookup(self, path):
        node = self.db.execute("SELECT * FROM nodes WHERE id=1").fetchone()
        for part in path.strip("/").split("/") if path.strip("/") else ():
            node = self.db.execute("SELECT * FROM nodes WHERE parent=? AND name=?", (node["id"], part)).fetchone()
            if node is None:
                raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path)
        return node
