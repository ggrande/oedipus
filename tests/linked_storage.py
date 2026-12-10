"""Test an offline cutover of a disposable NTFS profile and resume through its directory links."""
from contextlib import closing
from http.server import ThreadingHTTPServer
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

from shared_storage import ROOT, mounted, smoke
sys.path.insert(0,str(ROOT/"plugins/childfix/storage"))
import cutover
import migrate
from store import Store


def check_resumes(binary,home):
    paths = list((home/"sessions").rglob("rollout-*.jsonl"))
    assert len(paths) == 4
    env = {k:v for k,v in os.environ.items() if not k.startswith(("OPENAI_","CHATGPT_","CODEX_","AZURE_OPENAI_"))}
    env["CODEX_HOME"] = str(home)
    import json
    for path in paths:
        with path.open(encoding="utf-8") as f:
            thread = json.loads(f.readline())["payload"]["id"]
        result = subprocess.run([str(binary),"exec","resume","--skip-git-repo-check","--json",
                                 thread,"Check inherited fixture after restart."],cwd=home,env=env,
                                capture_output=True,encoding="utf-8",timeout=45)
        assert result.returncode == 0 and "Inherited fixture present." in result.stdout
    print("All four migrated chats cold-resumed through the NTFS profile links.")


def test(binary, port, request_uac):
    with tempfile.TemporaryDirectory(prefix="childfix-linked-") as tmp:
        root = Path(tmp)
        home = root/"profile"
        home.mkdir()
        (home/"archived_sessions").mkdir()
        smoke.run(binary,home,port,False,"paginated")
        directory = root/"store"
        with closing(Store(directory)) as store:
            migrate.initialize(store,home)
        with mounted(root):
            links = home/migrate.CONTROL/"links"
            links.mkdir(parents=True)
            cutover.link_pair(links,cutover.volume_root(directory),request_uac)
            # Real Desktop may stay open. The disposable profile's servers exited above.
            with patch.object(cutover,"offline"):
                cutover.prepare(home,directory)
        detached = home/migrate.CONTROL/"originals"
        with closing(Store(directory)) as store:
            migrate.run(store,home,detached,migrate.inventory(detached),reclaim=True)
        with mounted(root):
            counts = []
            with patch.object(cutover,"offline"):
                cutover.activate(home,directory,lambda n,total: counts.append((n,total)))
            assert counts == [(i,4) for i in range(1,5)]
            check_resumes(binary,home)
            smoke.run(binary,home,port,False,"paginated",[str(binary),"app-server"],archive_roundtrip=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request-uac",action="store_true",help="Request one Windows prompt for two disposable links")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",0),smoke.Model) as server:
        Thread(target=server.serve_forever,daemon=True).start()
        try:
            test(Path(shutil.which("codex.exe")),server.server_port,args.request_uac)
        finally:
            server.shutdown()
