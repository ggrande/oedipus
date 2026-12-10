---
name: setup
description: Guide the user through installing ChildFix shared chat storage on Windows, choosing a history scope, and verifying or repairing an existing installation.
---

Resolve the plugin root two directories above this file. On Windows, run the bundled `Setup-Storage.ps1 -Mode Inspect` with Windows PowerShell and read its JSON. Use the effective Codex profile, including `CODEX_HOME`. Also run `Get-HookSetup.ps1` from the user's workspace to check the compatibility updater. Windows x64, a local NTFS profile and a working Codex Desktop backend are the supported environment.

For a fresh installation, ask **“Which chats should use ChildFix?”** and wait for a choice. Explain these options before acting:

- **Only new chats.** Keep existing histories as ordinary NTFS files. They remain visible, writable and archivable through Desktop. New chats and forks use shared storage.
- **All chats.** Convert existing and future chats. For each existing file the installer verifies the replacement and then reclaims the original. After reclamation the store is the only local copy unless the user kept a separate backup.

Either choice installs the per-user storage provider and worker, resolves the supported Python and WinFsp dependencies, and requests Windows approval for directory links if needed. The user can defer setup. Never infer a choice from silence.

After the choice, run the installed `Setup-Storage.ps1 -Mode New -NoWait` or `-Mode All -NoWait`. Use the full script path. Follow its output through completion or the waiting-for-Desktop-exit phase. The script tests disposable chats against the installed backend before queuing the selected operation. When queued, tell the user to quit Desktop and any Codex CLI using the profile. The independent worker verifies the mounted histories before reopening registered Desktop. Offer the bundled `storage/Watch-Migration.ps1` from a separate terminal for live progress.

Use the inspection state on repeat setup. If active, rerun the selected mode with `-NoWait` to refresh the Explorer name and icon, then report the verified mode. If queued, read the worker status. If interrupted or stopped, diagnose the saved error, retain the selected mode and store, and retry after resolving the cause. For a previously complete installation with unavailable live links, run `-Mode Repair -NoWait` to restore the registered provider and verify the live paths. Report success only after Inspect returns `active`.

Resolve routine machine differences yourself. The installer discovers installed Python interpreters, allocates an unused drive letter, and can install official dependencies. If discovery misses a compatible local interpreter, pass its absolute path with `-PythonPath`. If the default volume is unavailable or short of space before setup starts, use a private writable directory on another local NTFS volume with `-Store` and tell the user where their histories will live. Recheck after Windows approval or a required restart. If management policy denies a driver, or the disposable backend trial fails, report that specific blocker and preserve the user's existing histories. A legacy native history that requires reconstruction needs explicit selection of All chats.

If hook trust is pending, direct the user to Settings > Hooks to review ChildFix. Hook trust governs the update checks. Storage activation is determined by the live directories and provider.
