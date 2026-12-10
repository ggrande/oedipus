---
name: setup
description: Check ChildFix hook registration and explain the remaining setup step after installing the Windows plugin.
---

Run the installed plugin’s `Get-HookSetup.ps1` using Windows PowerShell. It is two directories above this skill directory. Use the current workspace so Codex reports its effective hook settings.

Report the returned `hook` and `schedule` states and the `next` action. When Codex reports a pending review, direct the user to review the ChildFix hook in Codex. The trusted session-start hook handles registration when a chat starts or resumes. If the user has just completed that step, rerun the check.

This check describes the updater. For a question about storage deduplication on the current Desktop build, also run the plugin's `ChildFix.ps1 -Action Status` and report its compatibility result.
