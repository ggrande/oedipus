"""Run an explicitly authorized rolling cutover outside the Desktop process."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import time

import cutover
import migrate
from store import Store


def provider(action):
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run([str(ps),"-NoProfile","-NonInteractive","-File",str(Path(__file__).with_name("Provider.ps1")),
                    action], check=True,timeout=90)


def wait_provider(directory, up):
    root = cutover.volume_root(directory)
    for _ in range(120):
        if all((root/name).is_dir() for name in migrate.ROOTS) == up:
            return
        time.sleep(.5)
    raise TimeoutError("Private rollout provider did not change state")


class Status:
    def __init__(self, path):
        self.path = path
        self.phase = ""
        self.last = 0

    def set(self, phase, **fields):
        data = dict(phase=phase,utc=datetime.now(timezone.utc).isoformat(),**fields)
        tmp = self.path.with_suffix(".new")
        with tmp.open("w",encoding="utf-8") as file:
            json.dump(data,file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp,self.path)
        self.phase = phase
        self.last = time.monotonic()

    def count(self, completed, total):
        if completed == total or completed == 1 or time.monotonic()-self.last >= 15:
            self.set(self.phase,completed=completed,total=total)


def execute(home, directory, status):
    status.set("waiting_for_desktop_exit")
    while True:
        try:
            cutover.offline()
            time.sleep(2)
            cutover.offline()
            break
        except cutover.DesktopRunning:
            time.sleep(4)
    provider("Start")
    wait_provider(directory,True)
    if not any((home/name).is_junction() for name in migrate.ROOTS):
        status.set("verifying_originals")
        cutover.prepare(home,directory,status.count)
        status.set("stopping_provider_for_import")
        provider("Stop")
        wait_provider(directory,False)
        detached = home/migrate.CONTROL/"originals"
        files = migrate.inventory(detached)
        status.set("migrating_verified_files",completed=0,total=len(files))
        with closing(Store(directory)) as store:
            migrate.run(store, home, detached, files, reclaim=True, progress=status.count)
        status.set("starting_provider")
        provider("Start")
        wait_provider(directory,True)
    status.set("verifying_mounted_histories")
    cutover.activate(home,directory)
    status.set("complete",files=len(migrate.load_plan(home,directory)["files"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("home",type=Path)
    parser.add_argument("store",type=Path)
    parser.add_argument("--deps",type=Path)
    parser.add_argument("--reopen",help="Registered Desktop app ID to reopen on success")
    args = parser.parse_args()
    home,directory = args.home.resolve(strict=True),args.store.resolve(strict=True)
    if directory.is_relative_to(home) or home.is_relative_to(directory):
        parser.error("Keep the private store outside the Codex profile")
    if args.deps:
        sys.path.insert(0,str(args.deps.resolve(strict=True)))
    control = migrate.physical(home/migrate.CONTROL)
    status = Status(control/"status.json")
    with (control/"worker.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        if status.path.exists() and json.loads(status.path.read_text())["phase"] == "complete":
            return
        try:
            execute(home,directory,status)
        except Exception as exc:
            status.set("stopped",step=status.phase,error=str(exc))
            raise
        if args.reopen:
            subprocess.Popen([str(Path(os.environ["SystemRoot"])/"explorer.exe"),"shell:AppsFolder\\"+args.reopen])


if __name__ == "__main__":
    main()
