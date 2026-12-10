"""Offline rollout import. Stage preserves originals. Reclaim accepts only detached sources."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import time
import zlib

from history import BUFFER, MARKER, buffers, history, physical
from store import Store
from retained import RetainedFiles, dispose, locked_source

ROOTS = ("sessions", "archived_sessions")
CONTROL = ".childfix-cutover"
GUARD = b"ChildFix offline migration in progress\r\n"
RESERVE = 256 * 1024**2


def inventory(root):
    files = []
    def fail(error):
        raise error
    for name in ROOTS:
        folder = physical(root / name)
        for base, directories, names in os.walk(folder, onerror=fail):
            for child in directories:
                physical(Path(base) / child)
            for child in names:
                path = physical(Path(base) / child)
                if not child.startswith("rollout-") or not child.endswith((".jsonl", ".jsonl.zst")):
                    raise ValueError(f"Unexpected file in rollout tree: {child}")
                files.append((path.stat().st_size, path.relative_to(root)))
    def order(item):
        _, rel = item
        if rel.suffix == ".zst":
            return (2, *item)
        with (root / rel).open("rb") as file:
            return (int(file.read(len(MARKER)) == MARKER), *item)
    return sorted(files, key=order)


def digest_stream(pieces):
    digest = hashlib.sha256()
    for data in pieces:
        digest.update(data)
    return digest.digest()


def verify(database, relative, expected):
    # Reopen after the publishing transaction, verifying the file independently.
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        node = 1
        for name in Path(relative).parts:
            node, length = reader.execute("SELECT id,size FROM nodes WHERE parent=? AND name=?", (node,name)).fetchone()
        if reader.execute("PRAGMA user_version").fetchone()[0] == 2:
            retained = RetainedFiles(reader)
            row = retained.lookup(node)
            if row:
                with retained.open(row) as stream:
                    if digest_stream(buffers(stream)) != expected:
                        raise ValueError("Retained file differs from sealed history")
                return
        actual = hashlib.sha256()
        offset = 0
        for pos, key, blob, packed in reader.execute("""
                SELECT pos,hash,data,compressed FROM parts JOIN blocks USING(hash)
                WHERE node=? ORDER BY pos""", (node,)):
            data = zlib.decompress(blob) if packed else blob
            if pos != offset or hashlib.sha256(data).digest() != key:
                raise ValueError("Stored file has a gap or corrupt extent")
            offset += len(data)
            actual.update(data)
        if actual.digest() != expected or offset != length:
            raise ValueError("Committed file differs from source")


def make_dirs(store, path):
    parent = 1
    now = time.time_ns()
    for name in path.parts:
        store.db.execute("INSERT OR IGNORE INTO nodes(parent,name,mode,created,modified) VALUES(?,?,?,?,?)",
                         (parent,name,0o40700,now,now))
        parent, mode = store.db.execute("SELECT id,mode FROM nodes WHERE parent=? AND name=?",(parent,name)).fetchone()
        if not stat.S_ISDIR(mode):
            raise ValueError("Import path collides with an existing file")
    return parent


def stage_one(store, home, source, rel, stream, reserve):
    database = store.directory / "rollouts.sqlite"
    raw = digest_stream(buffers(stream))
    saved = store.db.execute("SELECT raw,logical FROM imports WHERE path=?", (str(rel),)).fetchone()
    if saved:
        if raw != saved["raw"] or digest_stream(history(stream, source, home)) != saved["logical"]:
            raise ValueError("Previously staged source or legacy references changed")
        verify(database, rel, saved["logical"])
        return raw, saved["logical"]
    with store.db:
        parent = make_dirs(store, rel.parent)
        now = source.stat().st_mtime_ns
        node = store.db.execute("INSERT INTO nodes(mode,created,modified) VALUES(?,?,?)",
                                (0o100600,now,now)).lastrowid
    digest = hashlib.sha256()
    offset = 0
    try:
        batch = bytearray()
        def flush():
            nonlocal offset
            if shutil.disk_usage(store.directory).free < reserve + 16 * 1024**2:
                raise OSError("Staging stopped at the free-space reserve")
            with store.db:
                store.write(node, offset, bytes(batch), opaque=rel.suffix == ".zst")
            offset += len(batch)
            batch.clear()
        for data in history(stream, source, home):
            digest.update(data)
            for pos in range(0, len(data), BUFFER):
                batch.extend(data[pos:pos + BUFFER])
                if len(batch) >= BUFFER:
                    flush()
        if batch:
            flush()
        logical = digest.digest()
        if digest_stream(history(stream, source, home)) != logical:
            raise ValueError("Source changed during conversion")
        with store.db:
            store.db.execute("UPDATE nodes SET parent=?,name=?,modified=? WHERE id=?", (parent,rel.name,now,node))
            store.db.execute("INSERT INTO imports VALUES(?,?,?)",(str(rel),raw,logical))
    finally:
        with store.db:
            store.db.execute("DELETE FROM nodes WHERE id=? AND name IS NULL", (node,))
    verify(database, rel, logical)
    return raw, logical


def initialize(store, home):
    store.db.executescript("""
        CREATE TABLE IF NOT EXISTS imports(path TEXT PRIMARY KEY, raw BLOB NOT NULL, logical BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS migration_origin(home TEXT PRIMARY KEY);
    """)
    origin = store.db.execute("SELECT home FROM migration_origin").fetchone()
    with store.db:
        if origin is None:
            if store.db.execute("SELECT 1 FROM nodes WHERE id<>1 LIMIT 1").fetchone():
                raise ValueError("Migration requires a new store or its original staging store")
            store.db.execute("INSERT INTO migration_origin VALUES(?)", (str(home),))
        elif Path(origin[0]) != home:
            raise ValueError("Staging store belongs to a different profile")
        for name in ROOTS:
            make_dirs(store, Path(name))


def retain_existing(store, home, progress=None):
    initialize(store,home)
    plan = load_plan(home,store.directory)
    if plan.get("mode") != "new":
        raise ValueError("Retaining originals requires a new-chats-only plan")
    source = physical(physical(home/CONTROL)/"originals")
    for name in ROOTS:
        guard = physical(home/name)
        if not guard.is_file() or guard.stat().st_size != len(GUARD) or guard.read_bytes() != GUARD:
            raise ValueError("Expected guarded rollout directories")
    files = inventory(source)
    if {str(rel) for _,rel in files} != plan["files"].keys():
        raise ValueError("Retained inventory changed")
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        store.db.execute("""CREATE TABLE IF NOT EXISTS retained(
            path TEXT PRIMARY KEY, node INTEGER UNIQUE REFERENCES nodes(id) ON DELETE SET NULL,
            device TEXT NOT NULL, inode TEXT NOT NULL)""")
        store.db.execute("PRAGMA user_version=2")
        store.db.execute("CREATE TABLE IF NOT EXISTS retained_names(name TEXT PRIMARY KEY)")
        for index, (_,rel) in enumerate(files,1):
            key = str(rel)
            raw, logical = plan["files"][key]
            if raw != logical:
                raise ValueError("Native ChildFix histories require the All chats conversion")
            with locked_source(source/rel) as file:
                info = os.fstat(file.fileno())
                if not info.st_ino:
                    raise ValueError("Original file identity is unavailable")
                identity = (str(info.st_dev),str(info.st_ino))
                saved = store.db.execute("SELECT device,inode FROM retained WHERE path=?", (key,)).fetchone()
                if saved:
                    if tuple(saved) != identity:
                        raise ValueError("Retained file identity changed")
                else:
                    parent = make_dirs(store,rel.parent)
                    node = store.db.execute("INSERT INTO nodes(parent,name,mode,size,created,modified) VALUES(?,?,?,?,?,?)",
                                            (parent,rel.name,0o100600,info.st_size,info.st_ctime_ns,info.st_mtime_ns)).lastrowid
                    store.db.execute("INSERT INTO retained VALUES(?,?,?,?)",(key,node,*identity))
                    store.db.execute("INSERT OR IGNORE INTO retained_names VALUES(?)",(rel.name.casefold().removesuffix(".zst"),))
                    store.db.execute("INSERT INTO imports VALUES(?,?,?)",(key,bytes.fromhex(raw),bytes.fromhex(logical)))
            if progress:
                progress(index,len(files))
    store.retained = RetainedFiles(store.db)


def run(store, home, source_root, files, reclaim=False, reserve=RESERVE, progress=None):
    initialize(store, home)
    if reclaim:
        control = physical(home / CONTROL)
        if source_root != physical(control / "originals"):
            raise ValueError("Can only reclaim detached source files")
        plan = load_plan(home, store.directory)
        if plan.get("mode","all") != "all":
            raise ValueError("New-chats-only plans prohibit source reclamation")
        retained = {str(rel) for _,rel in files}
        saved = {p:[raw.hex(),logical.hex()] for p,raw,logical in store.db.execute("SELECT * FROM imports")}
        if retained | saved.keys() != plan["files"].keys():
            raise ValueError("Source and committed files do not cover the sealed inventory")
        for key, hashes in saved.items():
            if plan["files"][key] != hashes:
                raise ValueError("Committed inventory disagrees with the cutover plan")
            if key not in retained:
                verify(store.directory/"rollouts.sqlite", key, bytes.fromhex(hashes[1]))
        for name in ROOTS:
            guard = physical(home / name)
            if not guard.is_file() or guard.stat().st_size != len(GUARD) or guard.read_bytes() != GUARD:
                raise ValueError("Live rollout paths must be guarded before reclamation")
    for index, (_, rel) in enumerate(files,1):
        source = source_root / rel
        with locked_source(source, reclaim) as stream:
            raw, logical = stage_one(store, home, source, rel, stream, reserve)
            if reclaim:
                if plan["files"].get(str(rel)) != [raw.hex(), logical.hex()]:
                    raise ValueError("File differs from its sealed pre-cutover history")
                dispose(stream)
        if progress:
            progress(index,len(files))


def load_plan(home, directory):
    plan = json.loads(physical(physical(home/CONTROL)/"plan.json").read_text(encoding="utf-8"))
    if plan["version"] != 1 or Path(plan["home"]) != home or Path(plan["store"]) != directory:
        raise ValueError("Cutover plan belongs to a different profile or store")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "stage", "verify", "reclaim"))
    parser.add_argument("home", type=Path)
    parser.add_argument("store", type=Path)
    args = parser.parse_args()
    home = args.home.resolve(strict=True)
    directory = args.store.resolve()
    if directory.is_relative_to(home) or home.is_relative_to(directory):
        parser.error("Keep the private store outside the Codex profile")
    with closing(Store(directory)) as store:
        if args.action == "init":
            initialize(store, home)
        elif args.action == "verify":
            rows = store.db.execute("SELECT path,logical FROM imports").fetchall()
            for rel, digest in rows:
                verify(directory/"rollouts.sqlite", rel, digest)
            print(f"Verified {len(rows)} staged files")
        else:
            reclaim = args.action == "reclaim"
            source = (home/CONTROL/"originals") if reclaim else home
            files = inventory(source)
            run(store, home, source, files, reclaim)
            print(f"Verified {len(files)} files; source reclamation = {reclaim}")


if __name__ == "__main__":
    main()
