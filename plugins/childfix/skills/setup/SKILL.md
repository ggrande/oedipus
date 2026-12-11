---
name: setup
description: Set up or change ChildFix scoped sub-agent handoffs and shared chat storage in local Codex on Windows. Verify or repair an existing setup.
---

Resolve the plugin root two directories above this file. Use Windows PowerShell and the effective Codex profile, including `CODEX_HOME`. Run `Get-HookSetup.ps1` from the user's workspace to check hook availability. For storage onboarding or repair, also run `Setup-Storage.ps1 -Mode Inspect` and read its JSON. Windows x64, a local NTFS profile and a working Codex Desktop backend are the supported storage environment.

Read the current handoff preference with the bundled `Handoffs.ps1 -Mode Status`. During onboarding, offer these independent choices alongside the storage question. A user asking only about handoffs can set them without a storage cutover.

- **Scoped** (recommended). Give each authorized worker a self-contained assignment. Choose full history when important decisions cannot be captured reliably in a short handoff or when requested.
- **Brief**. Use scoped handoffs and concise, evidence-bearing worker replies. User-facing replies keep their usual style.
- **Off**. Use Codex's own delegation defaults.

Use the user's stated preference, including a choice already made in this chat. Save it with `Handoffs.ps1 -Mode Scoped`, `Brief` or `Off` and verify it with `-Mode Status`. A deferred choice leaves the current setting in place. On repeat setup, report the saved choice and offer to change it. For Scoped or Brief, check `handoffHooks` in the hook inventory. If it reports `needs-review` or `disabled`, direct the user to Settings > Hooks to review or enable ChildFix; for `unconfirmed`, report that this workspace could not confirm both hooks. A saved choice takes effect at the next matching trusted hook. The plugin guides local Codex sessions and restores its guidance after root compaction. It does not replace the hosted summary.

During onboarding, also offer an optional change to the compaction prompt on compatible providers. Keep Codex's default unless the user selects a style. For a compaction request read [compaction prompt setup](compaction.md). Caveman-style and experimental BabelTele-inspired compaction are independent of Brief worker replies. For a handoff-only or compaction-only request, finish after reporting the chosen setting and its availability.

For a fresh storage installation, ask **“Which chats should use ChildFix?”** and wait for a choice. Explain these options before acting:

- **Only new chats.** Keep existing histories as ordinary NTFS files. They remain visible, writable and archivable through Desktop. New chats and forks use shared storage.
- **All chats.** Convert existing and future chats. For each existing file the installer verifies the replacement and then reclaims the original. After reclamation the store is the only local copy unless the user kept a separate backup.

Either choice installs the per-user storage provider and worker, resolves the supported Python and WinFsp dependencies, and requests Windows approval for directory links if needed. The user can defer setup. Never infer a choice from silence.

After the choice, run the installed `Setup-Storage.ps1 -Mode New -NoWait` or `-Mode All -NoWait`. Use the full script path. Follow its output through completion or the waiting-for-Desktop-exit phase. The script tests disposable chats against the installed backend before queuing the selected operation. When queued, tell the user to quit Desktop and any Codex CLI using the profile. The independent worker verifies the mounted histories before reopening registered Desktop. Offer the bundled `storage/Watch-Migration.ps1` from a separate terminal for live progress.

Use the inspection state on repeat setup. If active, rerun the selected mode with `-NoWait` to refresh the Explorer name and icon, then report the verified mode. If queued, read the worker status. If interrupted or stopped, diagnose the saved error, retain the selected mode and store, and retry after resolving the cause. For a previously complete installation with unavailable live links, run `-Mode Repair -NoWait` to restore the registered provider and verify the live paths. Report success only after Inspect returns `active`.

Resolve routine machine differences yourself. The installer discovers installed Python interpreters, allocates an unused drive letter, and can install official dependencies. If discovery misses a compatible local interpreter, pass its absolute path with `-PythonPath`. If the default volume is unavailable or short of space before setup starts, use a private writable directory on another local NTFS volume with `-Store` and tell the user where their histories will live. Recheck after Windows approval or a required restart. If management policy denies a driver, or the disposable backend trial fails, report that specific blocker and preserve the user's existing histories. A legacy native history that requires reconstruction needs explicit selection of All chats.

If hook trust is pending, direct the user to Settings > Hooks to review ChildFix. Hook trust governs the update checks. Storage activation is determined by the live directories and provider.
