"""Read existing rollout formats locally. Never write the input or its legacy CAS."""
from contextlib import nullcontext
from hashlib import sha256
import json
import re
import stat

BUFFER = 256 * 1024
MARKER = b'{"steward_cas_v1":'


def zstd_reader(file):
    try:
        from compression import zstd
    except ImportError:
        from backports import zstd
    return zstd.open(file, "rb")


def buffers(stream):
    while data := stream.read(BUFFER):
        yield data


def physical(path):
    if path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Unexpected reparse point: {path.name}")
    return path


def legacy(file, path, home):
    header = file.readline(16 * 1024 * 1024)
    if not header.endswith(b"\n"):
        raise ValueError("Incomplete legacy header")
    head = json.loads(header)["steward_cas_v1"]
    end = head["prefix_end_ordinal"]
    meta = head["logical_session_meta"].encode()
    if type(end) is not int or end < 2 or not meta.endswith(b"\n"):
        raise ValueError("Invalid legacy header")
    yield meta
    cas = physical(home / "steward-cas-v1")
    blobs = physical(cas / "blobs")
    manifest = physical(physical(cas / "prefixes") / (path.name + ".prefix"))
    if manifest.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("Oversized legacy manifest")
    count = 0
    with manifest.open("rb") as records:
        for line in records:
            if line == b"\n":
                continue
            if not line.endswith(b"\n"):
                raise ValueError("Truncated legacy manifest")
            rec = json.loads(line)
            count += 1
            digest = rec["sha256"]
            codec = rec.get("codec", "raw")
            size = rec["bytes"]
            if (rec["ordinal"] != count or count >= end or not re.fullmatch("[0-9a-f]{64}", digest)
                    or codec not in ("raw", "zstd") or type(size) is not int or not 0 <= size <= 512 * 1024**2):
                raise ValueError("Invalid legacy record")
            blob = physical(blobs / (digest + (".zst" if codec == "zstd" else "")))
            stored = blob.stat().st_size
            if stored > 513 * 1024**2 or rec.get("stored_bytes", stored) not in (None, stored):
                raise ValueError("Legacy blob size mismatch")
            yield rec["literal"].encode()
            total = 0
            actual = sha256()
            with blob.open("rb") as raw, (zstd_reader(raw) if codec == "zstd" else nullcontext(raw)) as stream:
                for data in buffers(stream):
                    total += len(data)
                    if total > size:
                        raise ValueError("Oversized legacy blob")
                    actual.update(data)
                    yield data
            if total != size or actual.hexdigest() != digest:
                raise ValueError("Corrupt legacy blob")
    # A clean but incomplete legacy publication can still acquire more records.
    # Do not freeze it as a complete stock history during migration.
    if count + 1 != end:
        raise ValueError("Legacy prefix is incomplete")
    yield from buffers(file)


def history(file, path, home):
    file.seek(0)
    if path.suffix == ".zst":
        # Preserve the exact name and compressed representation. Some state DB
        # rows point directly at .zst files. Reject a nested legacy representation.
        with zstd_reader(file) as reader:
            if reader.read(len(MARKER)) == MARKER:
                raise ValueError("Compressed legacy manifest needs separate conversion")
            for _ in buffers(reader):
                pass
        file.seek(0)
    marker = file.read(len(MARKER))
    file.seek(0)
    yield from (legacy(file, path, home) if marker == MARKER else buffers(file))
