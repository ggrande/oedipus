<a id="readme-top"></a>

<p align="center">
  <a href="https://github.com/ggrande/oedipus/forks"><img alt="Forks" src="https://img.shields.io/github/forks/ggrande/oedipus?style=for-the-badge&amp;label=Forks&amp;color=156692"></a>
  <a href="https://github.com/ggrande/oedipus/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/ggrande/oedipus?style=for-the-badge&amp;label=Stars&amp;color=156692"></a>
  <a href="https://github.com/ggrande/oedipus/issues"><img alt="Open issues" src="https://img.shields.io/github/issues/ggrande/oedipus?style=for-the-badge&amp;label=Open%20issues&amp;color=936200"></a>
  <a href="https://www.linkedin.com/in/gregorygrande"><img alt="Gregory Grande on LinkedIn" src="https://img.shields.io/badge/LinkedIn-Greg%20Grande-0A66C2?style=for-the-badge"></a>
  <a href="https://ko-fi.com/grandiose"><img alt="Support Oedipus on Ko-fi" src="https://img.shields.io/badge/Ko--fi-Support-B44B48?style=for-the-badge&amp;logo=kofi&amp;logoColor=white"></a>
</p>

<p align="center"><img src="docs/assets/oedipus.png" width="520" alt="Oedipus"></p>

<h1 align="center">Oedipus ChildFix</h1>

ChildFix lets Codex Desktop keep complete chats while storing identical history blocks once. Its optional scoped handoffs let a parent give each independent worker a short assignment.

<p align="center">
  <a href="#getting-started">Install on Windows</a> ·
  <a href="docs/measurements.md">See the measurements</a> ·
  <a href="docs/porting.md">Build a port</a> ·
  <a href="https://github.com/ggrande/oedipus/issues">Report an issue</a>
</p>

## Measured results

| 85% fewer input tokens on the median first request | 50.5% fewer estimated first-request credits | 73% smaller chat-history store |
| --- | --- | --- |
| **173,847 → 26,617** input tokens per worker | **52.19 → 25.81** estimated Standard-speed credits per group of 50 workers | **42.20 GiB** of readable history in **11.47 GiB** on disk, a **30.73 GiB** difference |

**Ponytail was active in both groups.** One parent chat launched 50 GPT-6 Sol workers with inherited history, then 50 with Oedipus scoped handoffs. The token and credit figures cover their opening requests. The workers received different assignments. The storage measurement covers all 2,908 history files in the profile at the time of the snapshot. [Worker comparison](docs/measurements.md#scoped-handoffs-in-live-chats) · [Storage measurements](docs/measurements.md#storage-after-a-live-cutover)

<details>
<summary>Contents</summary>

- [Getting started](#getting-started)
- [Architecture](#architecture)
- [DeepSWE pilot](#deepswe-pilot)
- [Prior art and research](#prior-art-and-research)
- [Usage and progress](#usage-and-progress)
- [Compatibility and updates](#compatibility-and-updates)
- [Publishing a compatible version](#publishing-a-compatible-version)
- [Contact and credits](#contact-and-credits)

</details>

## Getting started

Use Windows x64 with Codex Desktop, the Codex CLI on your PATH, and a local NTFS profile and store. Setup locates or installs 64-bit Python and WinFsp. Driver policy or a backend that fails the disposable test can prevent activation. macOS and Linux developers can start with the [porting blueprint](docs/porting.md).

1. In PowerShell, install the marketplace and plugin.

   ~~~powershell
   codex plugin marketplace add ggrande/oedipus --ref main; if ($LASTEXITCODE -eq 0) { codex plugin add childfix@oedipus }
   ~~~

2. In Codex Desktop, open **ChildFix → Set up** and choose which chats to store.

   | Choice | Existing chats | New chats and forks |
   | --- | --- | --- |
   | **Only new chats** | Keep their ordinary NTFS files. Desktop can still read, update and archive them. | Use shared blocks. |
   | **All chats** | The worker verifies each replacement before reclaiming its original. Afterward the store holds the only local copy unless you kept a backup. | Use shared blocks. |

3. Setup checks your profile, selects a free drive letter and tests the backend with disposable chats. Approve Windows driver or link requests if prompted. Once setup reports that the change is queued, quit Desktop and any Codex CLI using the profile. The worker verifies the mounted histories and reopens the registered Desktop app.

Upgrading from a preview? Run `codex plugin marketplace upgrade oedipus`, then `codex plugin add childfix@oedipus`, and reopen **Set up**. The Installed tab should show **0.4.0**. Profiles using native v0.1 histories require **All chats** for stock Desktop.

### Scoped sub-agent handoffs

Codex already supports starting a worker without the parent transcript through `fork_turns="none"`. ChildFix 0.4.0 adds an opt-in preference that tells the parent when to use it. Choose **Scoped** in **Set up** to give independent workers the goal, relevant files, key decisions and a completion check. The parent can pass full history when earlier decisions are essential. **Brief** also asks workers for concise findings. **Off** uses the usual Codex behavior. [ChildFix handoff instruction](plugins/childfix/Handoffs.ps1) · [Codex spawn implementation](https://github.com/openai/codex/blob/097a2c3a077df104c771fd85e4707ed8030b0579/codex-rs/core/src/tools/handlers/multi_agents_v2/spawn.rs)

Review the ChildFix hooks under **Settings > Hooks** when prompted. Trusted hooks in the selected Windows profile deliver the preference when a chat starts, resumes, clears or forks, when a sub-agent starts, and after root context compaction. The parent chooses how much history each worker needs. [Codex hook lifecycle](https://learn.chatgpt.com/docs/hooks#sessionstart)

During the four-hour observation on Windows, eight parents explicitly chose scoped handoffs for **58 of 58 workers** after receiving the instruction. [Measurement method and token counts](docs/measurements.md#scoped-handoffs-in-live-chats)

### Optional compaction prompt

On Codex providers that use the local compaction prompt, **Set up** can append a Caveman-style or experimental BabelTele-inspired instruction to your existing summary prompt. You can restore the original in the same workflow. The default OpenAI route on the tested Windows build uses remote compaction and ignores both prompt overrides. [Prompts, setup and reversal](plugins/childfix/skills/setup/compaction.md) · [Provider configuration](https://learn.chatgpt.com/docs/config-file/config-reference)

## Architecture

```mermaid
flowchart TD
    D[Codex Desktop or CLI] --> R[Active and archived rollout paths]
    R --> V[Local WinFsp volume]
    V --> S[SQLite file map and shared blocks]
    V -->|Only new chats mode| N[Retained NTFS files for existing chats]
    D --> A[Codex application databases on the original volume]
    W[Offline cutover worker] -->|Verifies files before activation| V
```

On writes, the provider splits a file into blocks and hashes them. Each file has its own list of offsets. Two children can reference the same stored block at different offsets. On reads, the provider reconstructs the requested byte range. The SQLite store and Windows provider run on the user’s device. [Storage implementation](plugins/childfix/storage/store.py) · [Components and porting blueprint](docs/porting.md)

On one Windows profile, **98 children across six parents shared 92.0% of their inherited history bytes with their own parent**. The children could read 891.1 MiB of inherited history. Of that, 819.6 MiB referenced blocks also present in the parent files. [Measurements and scope](docs/measurements.md)

## DeepSWE pilot

We ran [DeepSWE’s cattrs error recovery task](https://github.com/datacurve-ai/deep-swe/tree/0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea/tasks/cattrs-partial-structuring-recovery) twice on Windows, once with full history and once with a scoped handoff. Both runs started from the same code and briefing with Ponytail and ChildFix storage enabled. Each parent delegated one independent review. Both parents and both workers used GPT-6 Sol at Ultra.

![Full history used 36,690 input tokens on the worker’s first request and the final patch passed 75 of 76 checks. Scoped used 18,464 tokens and the patch passed all 76 checks.](docs/assets/deepswe-handoffs.svg)

The scoped worker started with **49.7% fewer input tokens**. Both patches passed all seven regression checks. The scoped patch also passed all 69 feature checks. The full-history patch missed one case where a failed conversion should set an optional field to `None`.

<details>
<summary>Run totals and grading method</summary>

| Parent and worker combined | Full history | Scoped |
| --- | ---: | ---: |
| Model requests | 134 | 50 |
| Input tokens, including cached input | 10,881,410 | 3,538,147 |
| Cached input tokens | 10,756,992 | 3,391,104 |
| Output tokens, including reasoning | 59,178 | 47,818 |
| Estimated Standard-speed credits | 74.80 | 36.26 |

The scoped run used 67.5% fewer input tokens and an estimated 51.5% fewer credits overall. These totals count all requests, including retries. With one run per mode and different request counts, we can’t attribute the whole difference to the handoff.

The first worker request was cheaper with full history. It reused 29,440 cached tokens and cost an estimated 0.61 credits, compared with 1.03 credits for the scoped worker with no cache hit. We estimated credits from local token counts using the [Codex rate card](https://learn.chatgpt.com/docs/pricing).

The check counts come from the **final workspace patches**. DeepSWE’s default collector read the primary checkout’s Git `HEAD` and missed final edits, so both runs initially scored zero. We collected the final changes against the same base commit and graded each patch locally in a fresh Linux container with DeepSWE’s unmodified verifier.

</details>

## Prior art and research

**Why share parent history?** A Codex user traced 731.5 GiB of logical rollout data to 2,393 children of one parent. Contributors asked for children to reference inherited records and write only their own additions. A separate request proposed preloading one context and spawning several workers with small individual tasks. OpenAI closed the batch-spawn request for insufficient votes. Oedipus v0.1 verified parent references for paginated manual forks and shared inherited records for sub-agents on its patched Windows build. [Disk-usage report and proposed fix](https://github.com/openai/codex/issues/34061#issuecomment-5013254179) · [Batch-spawn request](https://github.com/openai/codex/issues/18683) · [Oedipus v0.1 verification](https://github.com/ggrande/oedipus/blob/v0.1.0/README.md#what-was-verified)

ChildFix uses the same storage principle as **Venti** (FAST 2002). Files can reference the same block by its content hash, and readers can reconstruct each file’s original bytes. **codex-vault** is a related project that archives and restores Codex sessions and tests their reconstruction. [Venti paper](https://www.usenix.org/conference/fast-02/presentation/venti-new-approach-archival-data-storage) · [codex-vault](https://github.com/nassim-arifette/codex-vault)

## Usage and progress

In **This PC**, the local WinFsp volume appears as **Codex Oedipus Storage**. Its network-style path lets stock Codex reopen files locally across Desktop updates. The drive stays visible. Setup uses the installed ChatGPT icon when available. Run **Set up** again to verify the installation or refresh the drive appearance.

To watch a queued migration from a separate terminal, run `Watch-Migration.ps1` from the storage directory. To try ChildFix on disposable chats first, use the Windows test in the measurement guide. [Live progress and recovery](plugins/childfix/storage/README.md) · [Disposable trial](docs/measurements.md#reproduce-the-windows-trial)

## Compatibility updater and terminal setup

Review ChildFix under **Settings > Hooks** if Desktop requests it. The first trusted session-start hook registers the current user's two-day compatibility check. Codex may require a new review when the hook changes. [Codex hook trust](https://learn.chatgpt.com/docs/hooks#plugin-bundled-hooks)

From a checkout of this release, Windows PowerShell also supports:

~~~powershell
.\ChildFix.ps1 Install
.\ChildFix.ps1 Setup
.\ChildFix.ps1 Status
.\ChildFix.ps1 Refresh
.\ChildFix.ps1 Uninstall
~~~

Status identifies the registered Desktop build and its backend and companion hashes. It separately checks the executable of a running Desktop app-server. An inaccessible process or multiple candidates produces `unconfirmed`. Refresh verifies and caches the latest signed catalog. Uninstall removes the plugin, its marketplace, its compatibility task, its catalog cache, and its managed shortcut. The separate storage provider remains necessary to read an activated profile. Keep the v0.1 reader with any histories stored using that version.

## Compatibility and updates

The hook and scheduled task verify the catalog signature with the public key bundled in the reviewed plugin. The version interval, architecture, stock backend hash, and Code Mode host hash must all match. A changed Desktop folder or shell version can reuse the same entry. An unknown pair stays on stock. The status check reads process metadata and binaries; it does not read chats or credentials.

On a matching v0.1 backend, ChildFix checks the existing patched executable and companion before maintaining an **Oedipus ChildFix** shortcut. The shortcut rechecks compatibility and runs the storage self-test before starting Desktop. It takes effect when you quit Desktop and use that shortcut. The original v0.1 installer and export instructions remain in [the archived source](https://github.com/ggrande/oedipus/tree/v0.1.0) and [the release](https://github.com/ggrande/oedipus/releases/tag/v0.1.0).

## Publishing a compatible version

1. Verify each new adapter against disposable profiles. Check sub-agent and manual-fork history after restart, actual storage sharing, and compatibility with stock-created databases. The loopback fixture in `smoke_storage.py` creates two children and a manual fork, reopens each in a fresh process, and checks the inherited text sent to the model. On stock 0.174.0-alpha.17 both children stored a literal copy in both tested history modes.
2. For an existing adapter, update `catalog.json` with the tested compatibility data and increase `revision`. For a new adapter implementation, publish the new plugin version and generation to `main` first. Point `pluginCommit` in the next catalog at that full commit and increase `pluginGeneration`. The updater verifies the published and checked-out marketplace commit and uses Codex's own plugin installer. The catalog has no executable commands or arbitrary download URLs.
3. On the publisher's Windows account, run `.\tools\Sign-Catalog.ps1`, then `.\tests\catalog.ps1`. Publish the source catalog and `plugins/childfix/catalog.signed.json` together to the `codex/childfix-plugin` distribution branch. Consumers verify the signature before accepting a revision. The publisher's private key is in the Windows current-user cryptographic key container named `ggrande-oedipus-catalog-v1`. Back up that key through your Windows key-management process. Rotating it requires a plugin update.

The v0.1 release contains the earlier native implementation and its third-party notices.

## Contact and credits

Report bugs or propose a port through [GitHub issues](https://github.com/ggrande/oedipus/issues).

<p>
  <a href="https://www.linkedin.com/in/gregorygrande"><img alt="Gregory Grande on LinkedIn" src="https://img.shields.io/badge/LinkedIn-Gregory%20Grande-0A66C2?style=for-the-badge"></a>
  <a href="https://ko-fi.com/grandiose"><img alt="Support Oedipus on Ko-fi" src="https://img.shields.io/badge/Ko--fi-Support-B44B48?style=for-the-badge&amp;logo=kofi&amp;logoColor=white"></a>
</p>

Oedipus is distributed under [Apache 2.0](LICENSE). Third-party credits are in [NOTICE](NOTICE). The README follows [Best-README-Template](https://github.com/othneildrew/Best-README-Template). The Windows provider uses [WinFsp](https://winfsp.dev/) and [mfusepy](https://pypi.org/project/mfusepy/).

[Back to top](#readme-top)
