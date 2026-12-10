# Oedipus ChildFix

ChildFix shares repeated history bytes across Codex chats on Windows. This preview branch includes a local storage provider and a disposable trial. The marketplace plugin on `main` handles compatibility checks and updates.

## Try it with disposable chats

Use Windows x64 with Codex Desktop, 64-bit CPython 3.13 or later, WinFsp, and an available drive letter between K: and Z:. The commands below use Git. [Python for Windows](https://www.python.org/downloads/windows/) · [WinFsp installer](https://winfsp.dev/rel/)

~~~powershell
git clone --single-branch --branch codex/shared-rollout-storage https://github.com/ggrande/oedipus.git
cd oedipus
python -u .\tests\shared_storage.py
~~~

The terminal shows the backend version, mounting, chat creation, fresh-process resumes, shared bytes and restart verification. The trial creates four synthetic chats in each history mode using a temporary profile and a loopback model. The last line starts with **Preview passed** when all checks succeed. Your usual Desktop session can stay open.

The shared store has completed a live cutover on Windows Desktop 26.1201.5006.0 with backend 0.174.0-alpha.17. Migrating personal histories is a separate operator procedure. It reclaims originals after verification, and exporting a full copy later requires disk space. [Live migration and terminal monitoring](plugins/childfix/storage/README.md)

## Install the compatibility plugin

The plugin checks the installed Desktop build against a signed catalog and can launch a verified v0.1 installation. Installing it on the tested stock backend enables the compatibility checks. Shared storage uses the separate provider in this preview.

Run this line in PowerShell:

~~~powershell
codex plugin marketplace add ggrande/oedipus --ref main; if ($LASTEXITCODE -eq 0) { codex plugin add childfix@oedipus }
~~~

Codex installs the ChildFix session-start hook with the plugin. Choose **Set up** on the plugin in Desktop to check its status. The PowerShell installer runs the same check automatically. If review is pending, open **Settings > Hooks**, review ChildFix, then start or resume a chat. Its first trusted run registers a limited-permission Windows task for the current user. That task checks every two days while the user is signed in and catches up after a missed run. Codex may require a new review when bundled hook code changes. [Codex hook trust](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

From a checkout of this release, Windows PowerShell also supports:

~~~powershell
.\ChildFix.ps1 Install
.\ChildFix.ps1 Setup
.\ChildFix.ps1 Status
.\ChildFix.ps1 Refresh
.\ChildFix.ps1 Uninstall
~~~

Status identifies the registered Desktop build and its backend and companion hashes. It separately checks the executable of a running Desktop app-server. An inaccessible process or multiple candidates produces `unconfirmed`. Refresh verifies and caches the latest signed catalog. Uninstall removes the plugin, its marketplace, its task, its catalog cache, and its managed shortcut. Keep the v0.1 reader with any histories stored using that version.

## Compatibility and updates

The hook and scheduled task verify the catalog signature with the public key bundled in the reviewed plugin. The version interval, architecture, stock backend hash, and Code Mode host hash must all match. A changed Desktop folder or shell version can reuse the same entry. An unknown pair stays on stock. The status check reads process metadata and binaries; it does not read chats or credentials.

On a matching v0.1 backend, ChildFix checks the existing patched executable and companion before maintaining an **Oedipus ChildFix** shortcut. The shortcut rechecks compatibility and runs the storage self-test before starting Desktop. It takes effect when you quit Desktop and use that shortcut. The original v0.1 installer and export instructions remain in [the archived source](https://github.com/ggrande/oedipus/tree/v0.1.0) and [the release](https://github.com/ggrande/oedipus/releases/tag/v0.1.0).

## Publishing a compatible version

1. Verify each new adapter against disposable profiles. Check sub-agent and manual-fork history after restart, actual storage sharing, and compatibility with stock-created databases. The loopback fixture in `smoke_storage.py` creates two children and a manual fork, reopens each in a fresh process, and checks the inherited text sent to the model. On stock 0.174.0-alpha.17 both children stored a literal copy in both tested history modes.
2. For an existing adapter, update `catalog.json` with the tested compatibility data and increase `revision`. For a new adapter implementation, publish the new plugin version and generation to `main` first. Point `pluginCommit` in the next catalog at that full commit and increase `pluginGeneration`. The updater verifies the published and checked-out marketplace commit and uses Codex's own plugin installer. The catalog has no executable commands or arbitrary download URLs.
3. On the publisher's Windows account, run `.\tools\Sign-Catalog.ps1`, then `.\tests\catalog.ps1`. Publish the source catalog and `plugins/childfix/catalog.signed.json` together to the `codex/childfix-plugin` distribution branch. Consumers verify the signature before accepting a revision. The publisher's private key is in the Windows current-user cryptographic key container named `ggrande-oedipus-catalog-v1`. Back up that key through your Windows key-management process. Rotating it requires a plugin update.

The v0.1 release contains the earlier native implementation and its third-party notices.
