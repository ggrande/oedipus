"""Run stock Codex against mounted storage, including fresh-process resume and remount."""
from contextlib import closing, contextmanager
from http.server import ThreadingHTTPServer
import os
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from threading import Thread
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import smoke_storage as smoke
sys.path.insert(0, str(ROOT/"plugins/childfix/storage"))
from store import volume_name

@contextmanager
def mounted(root):
    drives = {Path(d).drive.upper() for d in os.listdrives()}
    volume = next((Path(f"{c}:/") for c in "ZYXWVUTSRQPONMLK" if f"{c}:" not in drives),None)
    if volume is None:
        raise RuntimeError("The disposable test needs an unused drive letter between K: and Z:")
    expected = Path(volume_name((root/"store").resolve()))
    with (root / "provider.log").open("a", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, str(ROOT/"plugins/childfix/storage/mount.py"),
                                 str(root/"store"), str(volume)], stdout=log, stderr=log,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError((root/"provider.log").read_text()[-1600:])
                if volume.is_dir() and expected.is_dir() and volume.samefile(expected):
                    break
                time.sleep(.1)
            else:
                raise TimeoutError("WinFsp volume did not mount")
            yield volume
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=10)
            for _ in range(100):
                if not os.path.lexists(volume):
                    break
                time.sleep(.05)


def test(binary, mode, port):
    with tempfile.TemporaryDirectory(prefix="childfix-shared-") as temp:
        root = Path(temp)
        print(f"[{mode}] Mounting a temporary store.",flush=True)
        with mounted(root) as volume:
            home = volume / "profile"
            home.mkdir()
            (home/"archived_sessions").mkdir()
            smoke.write_config(home,port)
            cfg = home/"config.toml"
            cfg.write_text("sqlite_home = " + json.dumps(str(root/"state")) + "\n" + cfg.read_text(),encoding="utf-8")
            print(f"[{mode}] Creating a parent, two sub-agents and a fork, then checking fresh-process resumes.",flush=True)
            ids = smoke.run(binary, home, port, False, mode, [str(binary),"app-server"], archive_roundtrip=True)
            paths = sorted((home/"sessions").rglob("rollout-*.jsonl"))
            snapshots = {p.relative_to(home): p.read_bytes() for p in paths}
            child_names = [p.name for p in paths if not any(i in p.name for i in ids.values())]
            assert len(child_names) == 2
            with closing(sqlite3.connect(root/"store"/"rollouts.sqlite")) as db:
                shared = db.execute("""
                    SELECT b.hash, b.data, b.compressed
                    FROM blocks b JOIN parts p USING(hash) JOIN nodes n ON n.id=p.node
                    WHERE n.name IN (?,?)
                    GROUP BY b.hash HAVING count(DISTINCT p.node)=2""",
                    child_names).fetchall()
                shared = [zlib.decompress(data) if compressed else data for _, data, compressed in shared]
                shared = [data for data in shared if smoke.PREFIX.encode() in data]
                assert shared, "Sibling prefixes do not reference the same stored bytes"
                print(f"{mode}: both children reference {sum(map(len,shared))} bytes of shared record data")
            # Check a same-volume cross-directory rename for byte identity.
            src = paths[0]
            dst = home/"archived_sessions"/src.name
            src.rename(dst)
            assert dst.read_bytes() == snapshots[src.relative_to(home)]
            dst.rename(src)
        print(f"[{mode}] Restarting the provider and comparing all four histories.",flush=True)
        with mounted(root) as remount:
            for rel, data in snapshots.items():
                assert (remount/"profile"/rel).read_bytes() == data
            print(f"{mode}: all {len(snapshots)} rollouts byte-identical after provider restart")


if __name__ == "__main__":
    if os.name != "nt" or sys.version_info < (3,13):
        sys.exit("Run this preview with 64-bit Windows CPython 3.13 or later.")
    if sys.flags.optimize:
        sys.exit("Run the trial with Python assertions enabled.")
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    package = subprocess.check_output([str(ps),"-NoProfile","-Command",
                                      "(Get-AppxPackage -Name OpenAI.Codex).InstallLocation"],text=True).strip()
    binary = Path(package)/"app/resources/codex.exe"
    if not package or not binary.is_file():
        cli = shutil.which("codex.exe")
        if not cli:
            sys.exit("Install Codex Desktop or put codex.exe on PATH before running the preview.")
        binary = Path(cli)
    print(f"Testing {binary} ({subprocess.check_output([str(binary),'--version'],text=True).strip()})",flush=True)
    with ThreadingHTTPServer(("127.0.0.1",0),smoke.Model) as server:
        Thread(target=server.serve_forever,daemon=True).start()
        try:
            for mode in ("legacy","paginated"):
                test(binary,mode,server.server_port)
        finally:
            server.shutdown()
    print("Preview passed. Both history modes shared data and preserved all four chats after restart.")
