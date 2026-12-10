"""Prepare and activate a cold cutover between local Codex rollout directories."""
import argparse
import _winapi
from contextlib import closing
import csv
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

from migrate import (CONTROL, GUARD, ROOTS, buffers, digest_stream, history, inventory,
                     load_plan, locked_source, physical, verify)
from store import volume_name
from history import MARKER,zstd_reader


class DesktopRunning(RuntimeError):
    pass


def offline():
    output = subprocess.check_output(["tasklist.exe","/fo","csv","/nh"], encoding="mbcs")
    rows = list(csv.reader(io.StringIO(output)))
    if not rows or not any(len(row) >= 5 for row in rows):
        raise RuntimeError("Could not check running Windows processes")
    if any(row and row[0].lower() in ("codex.exe","chatgpt.exe","codex-app-server.exe") for row in rows):
        raise DesktopRunning("Quit Codex Desktop and Codex CLI before the cold cutover")


def volume_root(directory):
    return Path(volume_name(directory) + "/")


def wait_provider(directory, up):
    root = volume_root(directory)
    for _ in range(120):
        if all((root/name).is_dir() == up for name in ROOTS):
            return
        time.sleep(.5)
    raise TimeoutError("Private rollout provider did not change state")


def files_digest(home, root, progress=None):
    result = {}
    files = inventory(root)
    for index, (_, rel) in enumerate(files,1):
        path = root / rel
        with locked_source(path, False) as stream:
            raw = digest_stream(buffers(stream))
            logical = digest_stream(history(stream, path, home))
        result[str(rel)] = [raw.hex(), logical.hex()]
        if progress:
            progress(index,len(files))
    return result


def write_plan(plan_path, plan):
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=plan_path.parent,delete=False) as tmp:
        json.dump(plan,tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.rename(tmp.name, plan_path)  # Windows refuses to overwrite an existing plan.
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def check_link(path, target):
    if not path.is_symlink() or path.resolve(strict=True) != target.resolve(strict=True):
        raise ValueError(f"Unexpected directory link at {path}")


def link_pair(links, volume, request_uac):
    pending = [(links/name,volume/name) for name in ROOTS]
    try:
        for link,target in pending:
            if os.path.lexists(link):
                check_link(link,target)
            else:
                link.symlink_to(target,target_is_directory=True)
        return
    except OSError as exc:
        if exc.winerror != 1314 or not request_uac:
            raise
    account = subprocess.check_output(["whoami.exe","/user","/fo","csv","/nh"],text=True)
    sid = next(csv.reader(account.splitlines()))[1]
    subprocess.run(["icacls.exe",str(links),"/grant",f"*{sid}:(OI)(CI)F"],check=True,capture_output=True)
    # Elevate only the built-in link creation commands, never Python or repository code.
    commands = []
    for link,target in pending:
        if os.path.lexists(link):
            check_link(link,target)
            continue
        if any(ch in str(link)+str(target) for ch in '"%&^!|<>\r\n'):
            raise ValueError("Unsupported shell metacharacter in link path")
        commands.append(f'mklink /D "{link}" "{target}"')
    arguments = '/d /v:off /c ' + " && ".join(commands)
    ps = "$p=Start-Process -Verb RunAs -WindowStyle Hidden -Wait -PassThru -FilePath ([IO.Path]::Combine([Environment]::SystemDirectory,'cmd.exe')) -ArgumentList '" + arguments.replace("'","''") + "'; exit $p.ExitCode"
    powershell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run([str(powershell),"-NoProfile","-Command",ps],check=True,timeout=180)
    for link,target in pending:
        check_link(link,target)


def check_guard(path):
    physical(path)
    if not path.is_file() or path.stat().st_size != len(GUARD) or path.read_bytes() != GUARD:
        raise ValueError(f"Unexpected occupant at {path}")


def place_guard(control, path):
    with tempfile.NamedTemporaryFile(dir=control,delete=False) as tmp:
        tmp.write(GUARD)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.rename(tmp.name,path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def select_mode(home,directory,mode):
    if directory.exists():
        allowed = {"writer.lock","rollouts.sqlite","rollouts.sqlite-shm","rollouts.sqlite-wal","rollouts.sqlite-journal"}
        if any(child.name not in allowed or child.is_symlink() or child.is_junction() for child in directory.iterdir()):
            raise ValueError("Choose a dedicated empty store directory or the store owned by this profile")
        database = directory/"rollouts.sqlite"
        if database.exists():
            with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as db:
                row = db.execute("SELECT home FROM migration_origin").fetchone()
            if not row or Path(row[0]) != home:
                raise ValueError("The selected store belongs to another profile")
    control = home/CONTROL
    control.mkdir(exist_ok=True)
    physical(control)
    selection = dict(home=str(home),store=str(directory),mode=mode)
    path = control/"selection.json"
    if path.exists():
        if json.loads(physical(path).read_text(encoding="utf-8")) != selection:
            raise ValueError("Another store or installation mode was already selected for this profile")
        return
    if (control/"plan.json").exists():
        plan = load_plan(home,directory)
        if plan.get("mode","all") != mode:
            raise ValueError("Existing cutover has a different mode")
    else:
        for name in ROOTS:
            folder = home/name
            if os.path.lexists(folder):
                physical(folder)
                if not folder.is_dir():
                    raise ValueError("Unexpected occupant at the rollout root")
                if mode == "new":
                    for source in folder.rglob("rollout-*"):
                        with physical(source).open("rb") as file:
                            if source.suffix == ".zst":
                                with zstd_reader(file) as reader:
                                    marker = reader.read(len(MARKER))
                            else:
                                marker = file.read(len(MARKER))
                            if marker == MARKER:
                                if source.suffix == ".zst":
                                    raise ValueError("Compressed legacy manifest needs separate conversion. No selection was saved.")
                                raise ValueError("Existing native ChildFix history requires the All chats conversion. No selection was saved.")
    write_plan(path,selection)


def switch_links(control, root):
    # Elevated symbolic links can be administrator-owned. A user-owned junction
    # to each local link can be renamed into place under the normal Desktop token.
    pending = control/"switch"
    pending.mkdir(exist_ok=True)
    physical(pending)
    for name in ROOTS:
        target = control/"links"/name
        check_link(target, root/name)
        alias = pending/name
        if not os.path.lexists(alias):
            _winapi.CreateJunction(str(target),str(alias))
        if not alias.is_junction() or alias.resolve(strict=True) != (root/name).resolve(strict=True):
            raise ValueError("Pending rollout junction points at a different store")
    return pending


def prepare_links(home, directory, request_uac=False):
    root = volume_root(directory)
    control = home / CONTROL
    control.mkdir(exist_ok=True)
    physical(control)
    originals, links = control/"originals", control/"links"
    for folder in (originals,links):
        folder.mkdir(exist_ok=True)
        physical(folder)
    for name in ROOTS:
        target, link = root/name, links/name
        if not target.is_dir():
            raise ValueError("Initialize the staging store and start its private volume first")
    link_pair(links,root,request_uac)
    pending = switch_links(control,root)
    # Exercise a write, cross-directory rename, read, and delete through the final layout.
    probe = pending/ROOTS[0]/".childfix-cutover-probe"
    moved = pending/ROOTS[1]/probe.name
    for path in (probe,moved):
        if os.path.lexists(path):
            if path.stat().st_size > len(GUARD) or not GUARD.startswith(path.read_bytes()):
                raise ValueError("Unexpected contents at reserved probe path")
            path.unlink()
    try:
        with probe.open("xb") as file:
            file.write(GUARD)
            file.flush()
            os.fsync(file.fileno())
        probe.rename(moved)
        if moved.read_bytes() != GUARD:
            raise OSError("Directory-link round trip failed")
    finally:
        probe.unlink(missing_ok=True)
        moved.unlink(missing_ok=True)


def prepare(home, directory, progress=None, mode="all"):
    if mode not in ("new","all"):
        raise ValueError("Unknown installation mode")
    prepare_links(home,directory)
    control = home/CONTROL
    planfile = control/"plan.json"
    originals = control/"originals"
    if planfile.exists():
        if load_plan(home,directory).get("mode","all") != mode:
            raise ValueError("Resume the originally selected installation mode")
    else:
        if any(originals.iterdir()):
            raise ValueError("Unexpected detached data before sealing the cutover plan")
        for name in ROOTS:
            (home/name).mkdir(exist_ok=True)
            physical(home/name)
        files = files_digest(home,home,progress)
        if mode == "new" and any(raw != logical for raw,logical in files.values()):
            raise ValueError("This profile contains native ChildFix histories. Select All chats to convert them for stock Desktop.")
        plan = dict(version=1, mode=mode, home=str(home), store=str(directory), files=files)
        write_plan(planfile,plan)
    offline()
    for name in ROOTS:
        src, dest = home/name, originals/name
        if not dest.exists():
            physical(src)
            if not src.is_dir():
                raise ValueError("Missing rollout directory")
            src.rename(dest)
        physical(dest)
        if not os.path.lexists(src):
            place_guard(control,src)
        check_guard(src)


def activate(home, directory, progress=None):
    plan = load_plan(home,directory)
    database = directory/"rollouts.sqlite"
    with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as db:
        actual = {p:[raw.hex(),logical.hex()] for p,raw,logical in db.execute("SELECT path,raw,logical FROM imports")}
    if actual != plan["files"]:
        raise ValueError("Staged inventory differs from the full sealed inventory")
    detached = physical(physical(home/CONTROL)/"originals")
    if any(actual.get(key) != pair for key,pair in files_digest(home,detached).items()):
        raise ValueError("A detached source changed after the inventory was sealed")
    root = volume_root(directory)
    # Confirm that the mounted view also exposes precisely the sealed file set.
    mounted = inventory(root)
    if {str(rel) for _,rel in mounted} != actual.keys():
        raise ValueError("Mounted file inventory differs from the sealed inventory")
    for index, (_,rel) in enumerate(mounted,1):
        expected = bytes.fromhex(actual[str(rel)][1])
        with (root/rel).open("rb") as f:
            if digest_stream(buffers(f)) != expected:
                raise ValueError("Mounted history differs from the sealed inventory")
        verify(database,rel,expected)
        if progress:
            progress(index,len(mounted))
    pending = switch_links(home/CONTROL,root)
    for name in ROOTS:
        live = home/name
        if live.is_junction():
            if live.resolve(strict=True) != (root/name).resolve(strict=True):
                raise ValueError("Live rollout junction points at a different store")
        else:
            if os.path.lexists(live):
                check_guard(live)
    offline()
    for name in ROOTS:
        live = home/name
        if not live.is_junction():
            live.unlink(missing_ok=True)
            try:
                (pending/name).rename(live)
            except OSError:
                if not os.path.lexists(live):
                    place_guard(home/CONTROL,live)
                raise
        if live.resolve(strict=True) != (root/name).resolve(strict=True):
            raise ValueError("Activated junction points at a different store")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("links","prepare","activate","select","verify-live"))
    parser.add_argument("--mode",choices=("new","all"))
    parser.add_argument("--request-uac",action="store_true",help="Request Windows approval for the two local directory links")
    parser.add_argument("home",type=Path)
    parser.add_argument("store",type=Path)
    args = parser.parse_args()
    home = args.home.resolve(strict=True)
    directory = args.store.resolve(strict=args.action != "select")
    if directory.is_relative_to(home) or home.is_relative_to(directory):
        parser.error("Keep the private store outside the Codex profile")
    if args.action == "select":
        if not args.mode:
            parser.error("Choose an explicit installation mode")
        select_mode(home,directory,args.mode)
    elif args.action == "verify-live":
        plan = load_plan(home,directory)
        root = volume_root(directory)
        if not all((home/name).is_junction() and (home/name).samefile(root/name) for name in ROOTS):
            raise RuntimeError("The two live rollout folders do not resolve to this running provider")
        print(json.dumps(dict(state="active",mode=plan.get("mode","all"))))
        sys.exit(0)
    elif args.action == "links":
        print("Waiting for the local rollout volume before checking the directory links.",flush=True)
        wait_provider(directory,True)
        prepare_links(home,directory,args.request_uac)
    else:
        offline()
        (prepare if args.action == "prepare" else activate)(home,directory)
    print(f"Cutover {args.action} completed")
