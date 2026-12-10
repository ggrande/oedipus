"""Exercise the PowerShell monitor with a disposable worker status file."""
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
from threading import Thread

STORAGE = Path(__file__).resolve().parents[1]/"plugins/childfix/storage"
sys.path.insert(0,str(STORAGE))
from job import Status


def check():
    with tempfile.TemporaryDirectory(prefix="childfix-progress-") as temp:
        home = Path(temp)
        control = home/".childfix-cutover"
        control.mkdir()
        status = Status(control/"status.json")
        cmd = ["powershell.exe","-NoProfile","-File",str(STORAGE/"Watch-Migration.ps1"),"-ProfilePath",temp]
        status.set("waiting_for_desktop_exit")
        with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as proc:
            lines = Queue()
            def collect():
                for line in proc.stdout:
                    lines.put(line.strip())
            Thread(target=collect,daemon=True).start()
            try:
                assert "Waiting for Codex" in lines.get(timeout=10)
                for phase in ("verifying_originals","migrating_verified_files","verifying_mounted_histories"):
                    status.set(phase,completed=1,total=2)
                    assert "1/2 files (50%)" in lines.get(timeout=5)
                status.set("complete",files=2)
                assert "Verified 2 histories" in lines.get(timeout=5)
                assert proc.wait(timeout=5) == 0
            finally:
                if proc.poll() is None:
                    proc.kill()
        status.set("stopped",step="migrating_verified_files",error="fixture disk full")
        failed = subprocess.run(cmd+["-Once"],capture_output=True,text=True,timeout=10)
        assert failed.returncode and "fixture disk full" in failed.stderr
        print("Terminal progress, completion and worker-error reporting passed.")


if __name__ == "__main__":
    check()
