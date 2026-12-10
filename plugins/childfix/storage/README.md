# Shared rollout storage preview

ChildFix presents ordinary rollout files to the stock Windows Codex backend. A local WinFsp volume stores repeated byte sequences once in a private SQLite database. Per-chat timestamps, messages, tool calls, order and offsets survive. Reading a cold chat reconstructs its original logical bytes. Model context and token use are independent of the physical storage savings.

The provider runs as the signed-in user. Windows CPython 3.13 or later and WinFsp are required. Zstandard support for migration is built into Python 3.14. With Python 3.13, install the prebuilt `backports.zstd==1.8.1` wheel. The bundled mfusepy binding requires no compilation. Store the database on local NTFS in a directory private to the Windows user. A projected, loopback-only UNC path gives Codex a stable canonical path across Desktop version changes.

## Coverage

The stock 0.174.0-alpha.17 backend created two sub-agents and a manual fork in legacy and paginated history modes. Tests checked the inherited text in the model request after fresh-process resumes, shared extents, archive and restore, and exact file bytes across a provider restart. A separate disposable NTFS profile on Windows went through detachment, verified reclamation, mounting and reactivation. All four existing chats resumed. New children and a fork also resumed through those links. These tests exercise Desktop's backend with a loopback model.

Plain JSONL is stored losslessly. For a v0.1 Steward file the importer validates each inherited record, reconstructs the native export, and keeps the legacy CAS directory. Existing ordinary Zstandard files retain their exact compressed bytes and paths. Their storage overhead can grow slightly. Whole-file compression by future Desktop versions can reduce extent sharing.

## Choosing a storage mode

Use **Set up** on the installed plugin. Both choices keep active and archived directories visible through the provider. For **Only new chats**, the original trees move into the profile's private cutover directory. The provider indexes their NTFS file identities, reads and appends to those files directly, and preserves ordinary storage when Desktop replaces a compressed representation. New chat IDs use shared extents. Retain the original trees for the lifetime of this mode. Archiving, restoring and deleting a chat still work through Desktop.

**All chats** uses the rolling cutover below. The selected mode and store are recorded locally before the worker is queued. A repeat setup verifies an active provider. The setup conversation can also reconnect a stopped provider.

## Rolling cutover

The standalone worker runs after Desktop and Codex CLI exit. It inventories active and archived files, verifies their source bytes, and writes a sealed inventory. It detaches the two source directories on the same volume and puts guard files at their live paths. It then handles ordinary, legacy and compressed files, in that order. Each source remains locked through commit and independent SQLite readback. The worker deletes that exact file by handle only when the result matches the sealed hashes. A crash between commit and removal leaves both copies. Restarting the worker rechecks the inventory and committed files. The source reclamation tests cover forced exits, damaged readback and the free-space floor.

**Once an original is reclaimed, the store is its only local copy.** An interruption or low-space stop can require additional free space before Desktop can reopen. A stopped job records its phase and error in the profile's `.childfix-cutover/status.json`. Resolve the reported condition and rerun the registered migration task. Keep the store, the cutover directory and the per-user provider registration after activation. Removing the compatibility plugin does not export the store. Returning to ordinary NTFS storage after reclamation requires space to export and verify the projected files.

## Operator commands

Setup gives the local volume the Explorer name **Codex Oedipus Storage** and copies the installed ChatGPT icon into the user's local app data when available. It preserves other custom names and icons. To restore Windows' defaults before reusing the letter, run `python explorer.py "C:\path\to\your\store" --restore` from this directory. This command changes Explorer settings only.

The plugin setup conversation handles these operations automatically. For manual operation, run from this directory in Windows PowerShell. Choose a private store path outside the profile and an unused drive letter. The link command requests Windows approval when Developer Mode is off. The two permanent symbolic links sit under the control directory. The final profile paths are user-owned NTFS junctions to those links. Codex application databases stay on their original volume.

~~~powershell
$profileDir = Join-Path $env:USERPROFILE '.codex'
$storeDir = Join-Path $env:LOCALAPPDATA 'Oedipus\ChildFix\rollout-store-v1'
python migrate.py init $profileDir $storeDir
.\Provider.ps1 Register -Store $storeDir -Drive Z:
.\Provider.ps1 Start
python cutover.py links --request-uac $profileDir $storeDir
~~~

After explicitly choosing reclamation without a full rollback copy, queue the independent worker. A separate Python dependency directory, if used, can be supplied with `-Dependencies`. `-ReopenAppId` accepts the installed Codex Desktop app ID and reopens it on completion.

~~~powershell
.\Queue.ps1 -ProfilePath $profileDir -Store $storeDir -ReclaimVerified
~~~

An interactive PowerShell terminal follows the background worker automatically. It shows the current phase and file counts during source checks, migration and final mounted verification. Use a terminal outside Codex to keep the display open when you quit Desktop. Ctrl+C detaches the display. The scheduled worker continues.

Pass `-NoWait` to queue and return immediately. To reconnect from this directory, or to check a completed run, use the read-only monitor:

~~~powershell
.\Watch-Migration.ps1 -ProfilePath $profileDir
.\Watch-Migration.ps1 -ProfilePath $profileDir -Once
~~~

The provider and migration task use limited permissions and pin a hash-verified local copy of their runtime outside the plugin cache. After successful activation the provider starts at sign-in. The updater on the release channel continues its normal signed compatibility checks. Promotion of new provider code into an active store requires a verified offline upgrade. User history stays on the device.
