# Build a ChildFix port

The Windows release gives stock Codex two ordinary-looking rollout directories backed by a local store. A port succeeds when Codex can reopen the exact bytes it wrote, a sibling can reuse the same stored bytes, and a provider restart preserves both. macOS and Linux are design targets. The shipped installer and mounted provider have been exercised on Windows.

## Start with the byte format

Clone the repository, change into its root, and run this small proof with Python 3 on macOS or Linux. It calls the actual chunker, creates two different children with an identical inherited record body and reconstructs both from their keys. It runs in memory.

~~~sh
git clone https://github.com/ggrande/oedipus.git
cd oedipus
python3 - <<'PY'
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path("plugins/childfix/storage").resolve()))
from store import chunks

body = b',"type":"message","payload":"shared history"}\n'
siblings = [b'{"timestamp":"A"' + body, b'{"timestamp":"B"' + body]
blocks = {}
maps = []
for original in siblings:
    keys = []
    for part in chunks(original):
        key = sha256(part).digest()
        blocks.setdefault(key, part)
        keys.append(key)
    assert b"".join(blocks[k] for k in keys) == original
    maps.append(keys)
assert sha256(body).digest() in set(maps[0]) & set(maps[1])
print("Two byte-identical round trips. One shared record body.")
PY
~~~

Each real file has an entry in `nodes`. Its `parts` map byte offsets to SHA-256 keys in `blocks`. The chunker splits around newlines and a JSON field boundary, and caps blocks at 64 KiB. Timestamps can differ between two inherited records while their bodies still share a key. Compression is per block when it saves space. Opaque Zstandard files retain their compressed bytes. [Store and schema](../plugins/childfix/storage/store.py)

## Divide the work by component

| Component | Reuse from Windows | Port on the target |
| --- | --- | --- |
| Storage engine | SQLite schema, chunks, offset reads and writes, SHA-256 verification, deletion of unreferenced blocks | Replace the `msvcrt` writer lock with a process-held POSIX lock. Test exclusion with two processes. Choose case-sensitive or case-insensitive name comparison to match the target. The Windows schema declares `NOCASE`. |
| Filesystem provider | The operations in `Rollouts`, especially read by offset, truncate, open file handles and rename | Implement the target FUSE calling convention. Supply correct UID/GID, permissions, errno and filesystem statistics. Replace drive-letter validation, UNC paths, SID lookup and Windows ACLs. |
| Profile and startup | Only the active and archived rollout trees go through the provider. Keep the Codex application databases on the original local filesystem. | Mount under a stable, private user directory and verify what path the local backend records and reopens. Start the provider at login using a user LaunchAgent on macOS or a user systemd service where available on Linux. |
| Existing histories | Inventory and hashes, verified import, exact handling of ordinary JSONL, legacy native histories and opaque compressed files | Replace reparse-point tests, file identity, exclusive Windows source handles and deletion by handle. Port retained-file handling separately if you offer **Only new chats** over an existing profile. |
| Installer and updates | Explicit scope choice, a disposable backend trial, persisted job phase and mounted readback | Discover the actual target executable and dependencies. Use the user’s effective `CODEX_HOME` and a local store with private permissions. Windows compatibility hashes and scheduled tasks describe Windows builds. |

Implementation references: [provider](../plugins/childfix/storage/mount.py) · [format reader](../plugins/childfix/storage/history.py) · [retained files](../plugins/childfix/storage/retained.py) · [verified import](../plugins/childfix/storage/migrate.py) · [cutover](../plugins/childfix/storage/cutover.py) · [worker](../plugins/childfix/storage/job.py)

## Bring up one disposable mount

1. **Choose a filesystem interface.** On Linux, start with libfuse and a binding built for the installed libfuse major version. On macOS, use a macFUSE release compatible with your OS and confirm its example filesystem mounts as the signed-in user. The Windows wheel and mount options are specific to the Windows release. [libfuse](https://github.com/libfuse/libfuse) · [macFUSE](https://macfuse.github.io/)
2. **Port one writer and one filesystem first.** Use a private temporary store and mountpoint outside your real Codex profile. Expose only the two history trees. Exercise create, append, overlapping writes, offset reads, truncate, archive/restore renames, rename-over-open, unlink-while-open and remount. Close the database cleanly, reopen it and compare file hashes. Check case-only names and concurrent readers on the intended filesystem.
3. **Point a temporary Codex profile at the mount.** Create separate real directories for the profile, the mount and SQLite state. Link only `sessions` and `archived_sessions` into the temporary profile. Use a loopback model. Adapt the fixture’s executable discovery, drive allocation and process controls to the target. Have stock Codex create a parent, two sub-agents and a manual fork in each supported history mode. In a fresh process resume each child and fork, archive and restore a chat, restart the mount and compare file hashes. Verify siblings actually reference common blocks. [Stock backend fixture](../plugins/childfix/storage/smoke_storage.py) · [mounted acceptance test](../plugins/childfix/storage/trial.py)
4. **Fail closed when the mount is missing.** Stop the provider and try to resume a disposable chat. The backend must not create a second, ordinary history tree at the unmounted path. Restore the mount and verify the original chat resumes. Record the OS, filesystem, binding, backend version, history modes and test output. This is a useful first release milestone for fresh profiles.

## Add existing-profile migration last

Pause every writer and seal a path-and-hash inventory. Import into the store, commit, then read through a separate database connection and verify against the seal. Verify the full mounted inventory before switching the application paths. For the first port, retain all originals and rehearse restoration into an empty directory with enough space. POSIX advisory locks do not grant Windows-style exclusive access or deletion by open handle. Automatic reclamation needs a separately tested way to exclude writers and prevent path substitution.

Exercise a process kill after commit and before source removal, an out-of-space failure, a damaged block, a provider outage and a retry. For **Only new chats**, additionally test appends, replacement by compressed files, archive/restore and deletion against retained originals. Publish which modes passed on each backend. [Crash and reclamation tests](../tests/rolling_storage.py) · [existing-file tests](../tests/new_chats.py)
