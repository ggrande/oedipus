"""Original NTFS files for the new-chats-only installation mode."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as w
import msvcrt
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateFileW.argtypes = (w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE)
kernel.CreateFileW.restype = w.HANDLE
kernel.CloseHandle.argtypes = (w.HANDLE,)
kernel.SetFileInformationByHandle.argtypes = (w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD)
kernel.SetFileTime.argtypes = (w.HANDLE,w.LPVOID,w.LPVOID,w.LPVOID)


@contextmanager
def locked_source(path, reclaim=False, write=False):
    access = 0x80000000 | (0x10000 if reclaim else 0) | (0x40000000 if write else 0)
    handle = kernel.CreateFileW(str(path), access, 1, None, 3, 0x00200000, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, (os.O_RDWR if write else os.O_RDONLY) | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "r+b" if write else "rb") as stream:
        if os.fstat(fd).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Source changed to a reparse point")
        yield stream


def dispose(stream):
    flag = ctypes.c_ubyte(1)
    if not kernel.SetFileInformationByHandle(msvcrt.get_osfhandle(stream.fileno()),4,
                                           ctypes.byref(flag),ctypes.sizeof(flag)):
        raise ctypes.WinError(ctypes.get_last_error())


class RetainedFiles:
    def __init__(self, db):
        self.db = db
        home, = db.execute("SELECT home FROM migration_origin").fetchone()
        self.root = Path(home)/".childfix-cutover"/"originals"

    def lookup(self, node):
        return self.db.execute("SELECT path,device,inode FROM retained WHERE node=?", (node,)).fetchone()

    def is_old_name(self, name):
        return self.db.execute("SELECT 1 FROM retained_names WHERE name=?",
                               (name.casefold().removesuffix(".zst"),)).fetchone() is not None

    def keep_raw(self, store, node, size):
        # Codex can replace a compressed history via a temporary name. Convert
        # that temporary output to ordinary NTFS bytes in the rename transaction.
        if self.lookup(node):
            return
        folder = self.root/".writes"
        folder.mkdir(exist_ok=True)
        if folder.resolve(strict=True) != folder:
            raise ValueError("Retained output directory was redirected")
        with NamedTemporaryFile(dir=folder,prefix="rollout-",suffix=".raw",delete=False) as file:
            for offset in range(0,size,256*1024):
                file.write(store.read(node,offset,min(256*1024,size-offset)))
            file.flush()
            os.fsync(file.fileno())
            info = os.fstat(file.fileno())
            relative = str(Path(file.name).relative_to(self.root))
        self.db.execute("INSERT INTO retained VALUES(?,?,?,?)",
                        (relative,node,str(info.st_dev),str(info.st_ino)))
        self.db.execute("DELETE FROM parts WHERE node=?",(node,))

    def sweep_unpublished(self):
        folder = self.root/".writes"
        if not folder.exists():
            return
        if folder.resolve(strict=True) != folder:
            raise ValueError("Retained output directory was redirected")
        for path in folder.glob("rollout-*.raw"):
            if not self.db.execute("SELECT 1 FROM retained WHERE path=?",(str(path.relative_to(self.root)),)).fetchone():
                with locked_source(path,reclaim=True) as file:
                    dispose(file)

    @contextmanager
    def open(self, row, *, write=False, delete=False):
        relative, device, inode = row
        rel = Path(relative)
        if rel.anchor or ".." in rel.parts or not rel.parts or rel.parts[0] not in ("sessions","archived_sessions",".writes"):
            raise ValueError("Invalid retained rollout path")
        path = self.root/rel
        if path.resolve(strict=True) != path:
            raise ValueError("Retained rollout path was redirected")
        with locked_source(path,delete,write) as stream:
            info = os.fstat(stream.fileno())
            if (str(info.st_dev),str(info.st_ino)) != (device,inode):
                raise OSError("Retained rollout identity changed")
            yield stream

    def collect(self):
        # A committed unlink makes a row orphaned. A crash before file removal
        # leaves this durable work item for the next provider startup.
        for row in self.db.execute("SELECT path,device,inode FROM retained WHERE node IS NULL").fetchall():
            try:
                with self.open(row,delete=True) as stream:
                    dispose(stream)
            except FileNotFoundError:
                if not self.root.is_dir():
                    raise
            with self.db:
                self.db.execute("DELETE FROM retained WHERE path=? AND node IS NULL",(row[0],))

    def set_mtime(self,row,ns):
        ticks = ctypes.c_uint64(ns//100 + 116444736000000000)
        with self.open(row,write=True) as file:
            if not kernel.SetFileTime(msvcrt.get_osfhandle(file.fileno()),None,None,ctypes.byref(ticks)):
                raise ctypes.WinError(ctypes.get_last_error())
