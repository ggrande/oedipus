"""Interrupt a rolling migration at both commit boundaries using disposable histories."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"plugins/childfix/storage"))
import migrate
from cutover import files_digest, write_plan
from store import Store
try:
    from compression import zstd
except ImportError:
    from backports import zstd


def setup(home):
    detached = home/migrate.CONTROL/"originals"
    for name in migrate.ROOTS:
        (detached/name).mkdir(parents=True)
        (home/name).write_bytes(migrate.GUARD)
    data = (b'{"timestamp":"1","type":"response_item","payload":"inherited context"}\n' * 6000)
    (detached/"archived_sessions"/"rollout-a.jsonl.zst").write_bytes(zstd.compress(data))
    (detached/"sessions"/"rollout-b.jsonl").write_bytes(data)
    path = detached/"sessions"/"rollout-c.jsonl"
    cas = home/"steward-cas-v1"
    (cas/"blobs").mkdir(parents=True)
    (cas/"prefixes").mkdir()
    digest = hashlib.sha256(data).hexdigest()
    encoded = zstd.compress(data)
    (cas/"blobs"/(digest+".zst")).write_bytes(encoded)
    meta, literal, tail = '{"type":"session_meta"}\n','{"timestamp":"x"}\n', b'{"type":"tail"}\n'
    header = {"steward_cas_v1":{"prefix_end_ordinal":2,"logical_session_meta":meta}}
    path.write_bytes(json.dumps(header,separators=(",",":")).encode()+b"\n"+tail)
    rec = dict(ordinal=1,sha256=digest,codec="zstd",literal=literal,bytes=len(data),stored_bytes=len(encoded))
    (cas/"prefixes"/(path.name+".prefix")).write_bytes(json.dumps(rec).encode()+b"\n")
    return detached, {p.relative_to(detached):p.read_bytes() for p in detached.rglob("rollout-*")} | {
        path.relative_to(detached): meta.encode()+literal.encode()+data+tail}


def interrupt(home, directory, point):
    if point == "during-write":
        original = Store.write
        def stop(store, *args, **kwargs):
            original(store,*args, **kwargs)
            os._exit(73)
        Store.write = stop
    else:
        def stop(*args):
            os._exit(74)
        migrate.verify = stop
    detached = home/migrate.CONTROL/"originals"
    with closing(Store(directory)) as store:
        migrate.run(store, home, detached, migrate.inventory(detached), reclaim=True)


def test():
    with tempfile.TemporaryDirectory(prefix="childfix-rolling-") as tmp:
        home = Path(tmp)/"home"
        directory = Path(tmp)/"store"
        detached, expected = setup(home)
        files = migrate.inventory(detached)
        write_plan(home/migrate.CONTROL/"plan.json",dict(version=1,home=str(home),store=str(directory),
                                                       files=files_digest(home,detached)))
        with closing(Store(directory)) as store:
            try:
                migrate.run(store, home, detached, files, reclaim=True, reserve=2**60)
            except OSError as exc:
                assert "reserve" in str(exc)
            else:
                raise AssertionError("Space guard did not stop reclamation")
        for point, code in (("during-write",73),("after-commit",74)):
            result = subprocess.run([sys.executable,__file__,point,str(home),str(directory)],timeout=30)
            assert result.returncode == code, (point,result.returncode)
            assert migrate.inventory(detached) == files
        # A damaged committed replacement must block source deletion on resume.
        with closing(Store(directory)) as store:
            key, data = store.db.execute("SELECT hash,data FROM blocks LIMIT 1").fetchone()
            with store.db:
                store.db.execute("UPDATE blocks SET data=? WHERE hash=?", (b"bad",key))
            try:
                migrate.run(store, home, detached, files, reclaim=True)
            except (OSError,ValueError,migrate.zlib.error):
                assert migrate.inventory(detached) == files
            else:
                raise AssertionError("Corrupt readback passed")
            with store.db:
                store.db.execute("UPDATE blocks SET data=? WHERE hash=?", (data,key))
            migrate.run(store, home, detached, files, reclaim=True)
        assert not migrate.inventory(detached)
        with closing(Store(directory)) as store:
            for rel, data in expected.items():
                node = store.lookup(rel.as_posix())
                assert store.read(node["id"],0,node["size"]) == data
        print("Plain, .zst and legacy histories survived a space limit, two forced exits and corrupt readback. All committed outputs match the expected bytes.")


if __name__ == "__main__":
    if len(sys.argv) == 4:
        interrupt(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[1])
    else:
        test()
