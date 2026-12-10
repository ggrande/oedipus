"""Exercise existing NTFS histories and new shared histories on the same mounted volume."""
from contextlib import closing
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from threading import Thread

from shared_storage import mounted, smoke
from linked_storage import check_resumes
import cutover
import migrate
from store import Store


def test(binary,port):
    with tempfile.TemporaryDirectory(prefix="childfix-new-only-") as tmp:
        root = Path(tmp)
        home,directory = root/"old-profile",root/"store"
        home.mkdir()
        (home/"archived_sessions").mkdir()
        smoke.run(binary,home,port,False,"paginated")
        cutover.select_mode(home,directory,"new")
        control = home/migrate.CONTROL
        detached = control/"originals"
        detached.mkdir()
        before = cutover.files_digest(home,home)
        cutover.write_plan(control/"plan.json",dict(version=1,mode="new",home=str(home),store=str(directory),files=before))
        original_ids = {rel:(home/rel).stat().st_ino for rel in before}
        for name in migrate.ROOTS:
            (home/name).rename(detached/name)
            cutover.place_guard(control,home/name)
        with closing(Store(directory)) as store:
            migrate.retain_existing(store,home)
            migrate.retain_existing(store,home)
            assert store.db.execute("SELECT count(*) FROM parts").fetchone()[0] == 0
            try:
                migrate.run(store,home,detached,migrate.inventory(detached),reclaim=True)
            except ValueError as exc:
                assert "prohibit" in str(exc)
            else:
                raise AssertionError("New mode reached reclamation")
        for rel,pair in before.items():
            assert (detached/rel).stat().st_ino == original_ids[rel]
            migrate.verify(directory/"rollouts.sqlite",rel,bytes.fromhex(pair[1]))
        with mounted(root) as volume:
            smoke.write_config(volume,port)
            cfg = volume/"config.toml"
            cfg.write_text("sqlite_home = "+json.dumps(str(root/"new-state"))+"\n"+cfg.read_text())
            check_resumes(binary,volume)
            smoke.run(binary,volume,port,False,"paginated",[str(binary),"app-server"],archive_roundtrip=True)
            rel = Path(next(iter(before)))
            live,source = volume/rel,detached/rel
            saved = live.read_bytes()
            dst = volume/"archived_sessions"/live.name
            live.rename(dst)
            with dst.open("ab") as file:
                file.write(b"extra")
            assert source.read_bytes() == saved+b"extra"
            dst.rename(live)
            with live.open("r+b") as file:
                file.truncate(len(saved))
            assert source.read_bytes() == saved
            replacement = volume/"temporary-compression-output"
            replacement.write_bytes(b"ordinary replacement")
            compressed = live.with_suffix(".jsonl.zst")
            replacement.rename(compressed)
            assert compressed.read_bytes() == b"ordinary replacement"
            with closing(sqlite3.connect(directory/"rollouts.sqlite")) as db:
                assert db.execute("SELECT count(*) FROM parts JOIN retained USING(node)").fetchone()[0] == 0
                assert db.execute("SELECT count(*) FROM retained WHERE node IS NOT NULL").fetchone()[0] == len(before)+1
                assert db.execute("SELECT 1 FROM parts GROUP BY hash HAVING count(DISTINCT node)>1 LIMIT 1").fetchone()
        with mounted(root) as volume:
            assert (volume/rel).read_bytes() == saved
            (volume/rel).unlink()
            # WinFsp completes close/delete callbacks after returning to Win32.
            for _ in range(50):
                if not source.exists():
                    break
                time.sleep(.1)
            assert not source.exists()
            assert (volume/rel.with_suffix(".jsonl.zst")).read_bytes() == b"ordinary replacement"
        print("New-only mode kept original NTFS file identities, wrote and archived old chats, shared new chats and survived remount.")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1",0),smoke.Model) as server:
        Thread(target=server.serve_forever,daemon=True).start()
        try:
            test(Path(shutil.which("codex.exe")),server.server_port)
        finally:
            server.shutdown()
