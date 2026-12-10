"""Measure direct Ultra child histories in a Windows All-chats store. Prints aggregates only."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from statistics import median
import zlib


def instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Include a UTC offset in each timestamp.")
    return stamp.timestamp()


def readonly(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def measure_child(store, node, expected_size, child, parent, counts, lengths):
    contents = bytearray()
    references = Counter()
    for pos, key, data, compressed in store.execute("""
        SELECT pos, hash, data, compressed FROM parts JOIN blocks USING(hash)
        WHERE node=? ORDER BY pos
    """, (node,)):
        chunk = zlib.decompress(data) if compressed else data
        if pos != len(contents) or sha256(chunk).digest() != key:
            raise ValueError("Extent offset or hash mismatch.")
        contents.extend(chunk)
        lengths[key] = len(chunk)
        references[key] += 1
    if len(contents) != expected_size:
        raise ValueError("Extent lengths differ from the file size.")
    lines = contents.splitlines(keepends=True)
    header = json.loads(lines[0])["payload"]
    boundary = header.get("subagent_history_start_ordinal")
    if header.get("id") != child or header.get("parent_thread_id") != parent:
        raise ValueError("Chat lineage disagrees with the rollout header.")
    if type(boundary) is not int or not 1 <= boundary <= len(lines):
        raise ValueError("This rollout has no supported child history boundary.")
    first_input = None
    started = False
    for line in lines[boundary:]:
        event = json.loads(line)
        if event.get("type") != "event_msg":
            continue
        payload = event["payload"]
        if payload.get("type") == "task_started":
            started = True
        elif started and payload.get("type") == "token_count":
            usage = (payload.get("info") or {}).get("last_token_usage") or {}
            if usage.get("input_tokens", 0) > 0:
                first_input = usage["input_tokens"]
                break
    counts.update(references)
    return first_input, sum(map(len, lines[1:boundary])), sha256(contents).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", help="Local parent chat ID")
    parser.add_argument("--from", dest="start", type=instant, required=True)
    parser.add_argument("--until", type=instant, required=True, help="Exclusive end of birth window")
    parser.add_argument("--profile", type=Path, default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"))
    parser.add_argument("--model", default="gpt-6-sol")
    args = parser.parse_args()
    control = args.profile / ".childfix-cutover"
    plan = json.loads((control / "plan.json").read_bytes())
    status = json.loads((control / "status.json").read_bytes())
    if status["phase"] != "complete" or plan.get("mode", "all") != "all":
        parser.error("This measurement requires a completed All-chats cutover.")
    split = instant(status["utc"])
    if not args.start < split < args.until:
        parser.error("The birth window must span the recorded cutover completion.")
    sealed_files = {}
    for path, hashes in plan["files"].items():
        name = Path(path).name
        if name in sealed_files:
            raise ValueError("Ambiguous rollout filename in the cutover inventory.")
        sealed_files[name] = hashes
    store_path = Path(plan["store"]) / "rollouts.sqlite"
    with closing(readonly(args.profile / "state_5.sqlite")) as state, closing(readonly(store_path)) as store:
        for label, low, high in [("before", args.start, split), ("after", split, args.until)]:
            children = state.execute("""
                SELECT t.id, t.rollout_path FROM thread_spawn_edges e JOIN threads t ON t.id=e.child_thread_id
                WHERE e.parent_thread_id=? AND t.created_at>=? AND t.created_at<?
                AND t.reasoning_effort='ultra' AND t.model=? ORDER BY t.created_at
            """, (args.parent, low, high, args.model))
            counts = Counter()
            lengths, inputs, inherited = {}, [], []
            eligible = matched = 0
            for child, path in children:
                eligible += 1
                name = Path(path).name
                nodes = store.execute("SELECT id,size FROM nodes WHERE name=?", (name,)).fetchall()
                if not name.endswith(".jsonl") or len(nodes) != 1:
                    raise ValueError("Expected one accessible plain JSONL per child. Cohort incomplete.")
                node, size = nodes[0]
                first, prefix_size, digest = measure_child(store, node, size, child, args.parent, counts, lengths)
                if first is not None:
                    inputs.append(first)
                inherited.append(prefix_size)
                if sealed_files.get(name) == [digest, digest]:
                    matched += 1
            print(json.dumps(dict(cohort=label, eligible=eligible, with_input=len(inputs),
                                  median_first_input=median(inputs) if inputs else None,
                                  first_input_range=[min(inputs), max(inputs)] if inputs else None,
                                  median_inherited_bytes=median(inherited) if inherited else None,
                                  logical_bytes=sum(lengths[k]*n for k, n in counts.items()),
                                  unique_uncompressed_bytes=sum(lengths.values()), matched_originals=matched)))


if __name__ == "__main__":
    main()
