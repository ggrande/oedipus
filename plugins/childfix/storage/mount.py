"""Mount a local ChildFix store with WinFsp. Only rollout files belong on this volume."""
import argparse
from collections import Counter
import csv
import errno
from functools import wraps
import os
from pathlib import Path
import posixpath
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).parent / "vendor" / "mfusepy-3.2.0-py3-none-any.whl"))
from mfusepy import FUSE, FuseOSError, Operations
from store import Store, volume_name


def transaction(method):
    @wraps(method)
    def locked(self, *args):
        with self.guard:
            try:
                with self.store.db:
                    result = method(self, *args)
                if self.store.retained and method.__name__ in ("unlink","rename","release"):
                    self.store.retained.collect()
                return result
            except sqlite3.Error as exc:
                code = getattr(exc, "sqlite_errorcode", 0) or 0
                raise FuseOSError(errno.ENOSPC if code & 255 == sqlite3.SQLITE_FULL else errno.EIO) from exc
    return locked


class Rollouts(Operations):
    use_ns = True

    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.guard = threading.RLock()
        self.open_files = Counter()

    def node(self, path, fh=None):
        if fh:
            row = self.db.execute("SELECT * FROM nodes WHERE id=?", (fh,)).fetchone()
            if row is None:
                raise FuseOSError(errno.EBADF)
            return row
        return self.store.lookup(path)

    def parent(self, path):
        folder, name = posixpath.split(path)
        if not name or name in (".", "..") or ":" in name:
            raise FuseOSError(errno.EINVAL)
        parent = self.node(folder)
        if not stat.S_ISDIR(parent["mode"]):
            raise FuseOSError(errno.ENOTDIR)
        return parent["id"], name

    def add(self, path, mode):
        parent, name = self.parent(path)
        if self.db.execute("SELECT id FROM nodes WHERE parent=? AND name=?", (parent,name)).fetchone():
            raise FuseOSError(errno.EEXIST)
        now = time.time_ns()
        return self.db.execute("INSERT INTO nodes(parent,name,mode,created,modified) VALUES(?,?,?,?,?)",
                               (parent,name,mode,now,now)).lastrowid

    @transaction
    def getattr(self, path, fh=None):
        n = self.store.file_info(self.node(path, fh))
        return dict(st_ino=n["id"], st_mode=n["mode"], st_nlink=1, st_size=n["size"],
                    st_atime=n["modified"], st_mtime=n["modified"], st_ctime=n["modified"],
                    st_birthtime=n["created"])

    @transaction
    def opendir(self, path):
        row = self.node(path)
        if not stat.S_ISDIR(row["mode"]):
            raise FuseOSError(errno.ENOTDIR)
        self.open_files[row["id"]] += 1
        return row["id"]

    def releasedir(self, path, fh):
        return self.release(path, fh)

    @transaction
    def readdir(self, path, fh):
        row = self.node(path, fh)
        return [".", "..", *(r[0] for r in self.db.execute(
            "SELECT name FROM nodes WHERE parent=? AND name IS NOT NULL", (row["id"],)))]

    @transaction
    def mkdir(self, path, mode):
        self.add(path, stat.S_IFDIR | 0o700)
        return 0

    @transaction
    def create(self, path, mode, flags=None):
        node = self.add(path, stat.S_IFREG | 0o600)
        if self.store.retained and self.store.retained.is_old_name(posixpath.basename(path)):
            self.store.retained.keep_raw(self.store,node,0)
        self.open_files[node] += 1
        return node

    @transaction
    def open(self, path, flags):
        n = self.node(path)
        if stat.S_ISDIR(n["mode"]):
            raise FuseOSError(errno.EISDIR)
        self.open_files[n["id"]] += 1
        return n["id"]

    @transaction
    def read(self, path, size, offset, fh):
        node = self.store.file_info(self.node(path, fh))
        return self.store.read(node["id"], offset, max(0,min(size, node["size"]-offset)))

    @transaction
    def write(self, path, data, offset, fh):
        node = self.node(path, fh)
        self.store.write(node["id"], offset, data, opaque=(node["name"] or "").endswith(".zst"))
        return len(data)

    @transaction
    def truncate(self, path, size, fh=None):
        self.store.truncate(self.node(path, fh)["id"], size)
        return 0

    def remove(self, n):
        if n["id"] == 1:
            raise FuseOSError(errno.EBUSY)
        if self.db.execute("SELECT 1 FROM nodes WHERE parent=? AND name IS NOT NULL LIMIT 1",(n["id"],)).fetchone():
            raise FuseOSError(errno.ENOTEMPTY)
        if self.open_files[n["id"]]:
            self.db.execute("UPDATE nodes SET parent=NULL,name=NULL WHERE id=?", (n["id"],))
        else:
            self.db.execute("DELETE FROM nodes WHERE id=?", (n["id"],))

    @transaction
    def unlink(self, path):
        n = self.node(path)
        if stat.S_ISDIR(n["mode"]):
            raise FuseOSError(errno.EISDIR)
        self.remove(n)
        return 0

    @transaction
    def rmdir(self, path):
        n = self.node(path)
        if not stat.S_ISDIR(n["mode"]):
            raise FuseOSError(errno.ENOTDIR)
        self.remove(n)
        return 0

    @transaction
    def rename(self, old, new):
        n = self.node(old)
        parent, name = self.parent(new)
        if n["id"] == 1 or new.casefold().startswith(old.casefold() + "/"):
            raise FuseOSError(errno.EINVAL)
        dest = self.db.execute("SELECT * FROM nodes WHERE parent=? AND name=?", (parent,name)).fetchone()
        if dest and dest["id"] != n["id"]:
            if stat.S_ISDIR(n["mode"]) != stat.S_ISDIR(dest["mode"]):
                raise FuseOSError(errno.EINVAL)
            self.remove(dest)
        if self.store.retained and stat.S_ISREG(n["mode"]) and self.store.retained.is_old_name(name):
            self.store.retained.keep_raw(self.store,n["id"],n["size"])
        self.db.execute("UPDATE nodes SET parent=?,name=? WHERE id=?", (parent,name,n["id"]))
        return 0

    @transaction
    def release(self, path, fh):
        self.open_files[fh] -= 1
        if self.open_files[fh] <= 0:
            del self.open_files[fh]
            self.db.execute("DELETE FROM nodes WHERE id=? AND name IS NULL", (fh,))
        return 0

    @transaction
    def utimens(self, path, times=None):
        node = self.node(path)["id"]
        modified = times[1] if times else time.time_ns()
        if self.store.retained and (row := self.store.retained.lookup(node)):
            self.store.retained.set_mtime(row,modified)
        self.db.execute("UPDATE nodes SET modified=? WHERE id=?",
                        (modified,node))
        return 0

    def flush(self, path, fh):
        return 0  # Each write already committed a synchronous SQLite transaction.

    def fsync(self, path, datasync, fh):
        return 0

    def statfs(self, path):
        disk = shutil.disk_usage(self.store.directory)
        return dict(f_bsize=4096, f_frsize=4096, f_blocks=disk.total//4096,
                    f_bfree=disk.free//4096, f_bavail=disk.free//4096, f_namemax=255)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("mount", type=Path)
    parser.add_argument("--existing", action="store_true", help="Require an initialized store")
    args = parser.parse_args()
    mount = args.mount
    if not mount.is_absolute() or mount != Path(mount.anchor) or not re.fullmatch(r"[A-Za-z]:", mount.drive):
        parser.error("Use an unused drive root, for example Z:/")
    if os.path.lexists(mount):
        parser.error("The requested drive is already in use")
    if args.existing and not (args.store/"rollouts.sqlite").is_file():
        parser.error("The initialized store is unavailable")
    who = subprocess.check_output(["whoami.exe","/user","/fo","csv","/nh"],text=True)
    sid = next(csv.reader(who.splitlines()))[1]
    if not re.fullmatch(r"S-1-(?:\d+-)*\d+", sid):
        raise ValueError("Could not determine the filesystem owner")
    store = Store(args.store)
    try:
        # Win32 canonical paths require a network-style WinFsp volume or an
        # administrator-created global drive. This UNC provider is local to WinFsp.
        FUSE(Rollouts(store), mount.drive, foreground=True, uid="-1", gid="-1",
             VolumePrefix=volume_name(store.directory)[1:],
             FileSecurity=f"O:{sid}G:{sid}D:P(A;;FA;;;{sid})(A;;FA;;;SY)", volname="ChildFix")
    finally:
        store.close()


if __name__ == "__main__":
    main()
