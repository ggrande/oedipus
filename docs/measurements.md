# What ChildFix measured on Windows

ChildFix changes how Codex stores histories. Three measurements answer different questions: how many bytes a child can read, how many distinct bytes the store needs and how many tokens go into a model request.

## Live child histories

A Windows x64 profile completed its **All chats** cutover on December 10, 2026 at 17:18:38 UTC. The worker reported 2,806 verified history files. The comparison below covers direct children of one long-running parent chat, all recorded as `gpt-6-sol` with Ultra reasoning. We included children created from 00:00 UTC up to 21:10 UTC on that date and split them at cutover completion. Every eligible child had a recorded input count.

| Measurement | Created before cutover | Created after cutover |
| --- | ---: | ---: |
| Direct Ultra children | 21 | 12 |
| Median inherited history per child, excluding its own header | 11.70 MiB | 10.39 MiB |
| Median input tokens on the first measured child request | 156,090 | 164,111 |
| Range of first-request input tokens | 100,200–240,593 | 101,410–219,349 |
| Total file bytes visible to Codex | 387.2 MiB | 183.2 MiB |
| Distinct uncompressed block bytes within the cohort | 179.0 MiB | 31.2 MiB |
| Share of logical bytes represented by repeats | 53.8% | 83.0% |

**The 21 pre-existing files give a paired storage check.** After cutover, their reconstructed SHA-256 hashes still matched both the original raw and logical hashes in the sealed pre-cutover inventory. Their 387.2 MiB of ordinary file content could be represented by 179.0 MiB of distinct block content before compression and database overhead. The 12 later children had no pre-cutover originals. Their two byte figures compare representations of the same post-cutover files.

**The input-token comparison is observational.** The median increased by 8,021 tokens (5.1%). The inherited file prefix was smaller in the later cohort, but first-request inputs still ranged above 219,000 tokens. The children received different tasks at different points in their parent’s history. This single, small, related sample shows no evidence of a reduction in model input attributable to ChildFix. It cannot establish a causal increase either.

**Whole-store snapshot.** At about 21:13 UTC, 2,822 visible rollout files represented 40.53 GiB. The main SQLite file, WAL and shared-memory file had a combined file length of 11.18 GiB. This is a same-time footprint comparison. The figure includes database overhead and compression and excludes the rest of the Codex profile. It is not a measurement of Windows free space before and after installation.

## How to repeat the measurement locally

On a completed Windows **All chats** installation, run the read-only measurement tool against a parent whose direct children span the cutover. Substitute your local parent ID, UTC window and model. The tool reads a snapshot of the Codex thread index and another of the rollout store. It outputs aggregate counts and sizes. It expects the `state_5.sqlite` index and plain JSONL children with a recorded inheritance boundary.

~~~powershell
python -B tools/measure_children.py YOUR_PARENT_CHAT_ID --from 2026-12-10T00:00:00Z --until 2026-12-10T21:10:00Z --model gpt-6-sol
~~~

- **File size** sums byte-verified blocks in file-offset order. Distinct size counts each referenced SHA-256 once within that cohort, including repetition within a file and across siblings. It excludes compression and index overhead. File totals can grow if children keep running after the birth window closes.
- **Inherited history** sums complete serialized records between the child’s own header and its `subagent_history_start_ordinal`. This is measured in bytes.
- **Model input** uses the first positive `last_token_usage.input_tokens` after the child’s inheritance boundary and its own `task_started` event. Each child contributes one observation. Inherited token events and cumulative thread totals would answer a different question. The field reports input tokens including any cached input. It does not measure billed cost.
- **Original integrity** counts children whose current whole-file hash equals both hashes in the sealed inventory. A legitimate later append changes the whole-file hash. A nonmatch alone does not diagnose corruption.

## Reproduce the Windows trial

Use stock Codex Desktop, Windows x64, Python 3.13 or later, WinFsp and a free drive letter from D through Z. From a checkout, run both trials. The temporary profiles use a loopback model. The normal Desktop session can stay open. [Python for Windows](https://www.python.org/downloads/windows/) · [WinFsp](https://winfsp.dev/rel/)

~~~powershell
$package = Get-AppxPackage -Name OpenAI.Codex
$backend = Join-Path $package.InstallLocation 'app/resources/codex.exe'
python -B -u .\smoke_storage.py $backend
python -B -u .\tests\shared_storage.py
~~~

On Desktop **26.1201.5006.0**, backend **0.174.0-alpha.17**, ordinary storage and ChildFix both resumed the two sub-agents and manual fork with inherited text in a fresh process. With ChildFix the siblings referenced **39,802 shared fixture bytes in legacy mode** and **20,184 in paginated mode**. All four rollout files in each mode were byte-identical after restarting the provider. The fixture verifies inherited text in a model request. Its synthetic usage counters cannot measure real model token savings. [Mounted test](../plugins/childfix/storage/trial.py) · [Loopback model](../plugins/childfix/storage/smoke_storage.py)
