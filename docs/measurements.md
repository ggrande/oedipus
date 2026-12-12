# What ChildFix measured on Windows

## Storage after a live cutover

A Windows x64 profile completed an **All chats** cutover on December 10, 2026 at 17:18 UTC. The worker verified 2,806 history files. Two later snapshots compare the file lengths visible to Codex with the combined lengths of the SQLite database, write-ahead log and shared-memory file. They cover the rollout store only.

| UTC snapshot | Rollout files | Readable history | Store footprint | Difference |
| --- | ---: | ---: | ---: | ---: |
| Dec 10 at 21:13 | 2,822 | 40.53 GiB | 11.18 GiB | 29.35 GiB |
| Dec 11 at 15:09 | 2,908 | 42.20 GiB | 11.47 GiB | 30.73 GiB |

At the December 11 snapshot, the store occupied **72.8% less space** than the readable file lengths it represented. The 30.73 GiB difference includes both shared blocks and compression.

Over that interval the histories grew by **1.67 GiB** and the store grew by **0.29 GiB**. Comparing the unrounded byte counts gives **82.7% less growth** in the store. These figures include compression and SQLite overhead. Windows free space also changes when unrelated files change.

**Direct parent sharing.** We checked all 98 direct children recorded across six parents from cutover through Dec 11 at 15:09 UTC. For each child we verified block hashes and offsets, excluded its own file header, and counted bytes up to its recorded inheritance boundary. We compared those byte ranges with the block hashes in that child’s actual parent rollout at measurement time. Of **891.1 MiB** of inherited records, **819.6 MiB (92.0%)** referenced the same blocks as the parent. This comparison counts only the overlapping bytes when a block crosses a boundary. It measures shared file content, independent of compression or prompt caching.

## Original before-and-after sample

The original comparison followed direct Ultra children of one long-running parent. It included children created on Dec 10 from 00:00 to 21:10 UTC, split at the cutover. Both columns describe files as observed after the migration. The pre-cutover inventory also lets us compare the older files against their originals.

| Measurement | Created before cutover | Created after cutover |
| --- | ---: | ---: |
| Direct children | 21 | 12 |
| Median inherited history per child, excluding its own header | 11.70 MiB | 10.39 MiB |
| Total file bytes visible to Codex | 387.2 MiB | 183.2 MiB |
| Distinct uncompressed block bytes within the cohort | 179.0 MiB | 31.2 MiB |
| Share of logical bytes represented by repeats | 53.8% | 83.0% |

All 21 pre-existing files matched both the raw and logical SHA-256 hashes in the pre-cutover inventory. Their 387.2 MiB of ordinary file content was represented by 179.0 MiB of distinct block content before compression and database overhead. The 12 later children had no pre-cutover originals.

## Scoped handoffs in live chats

On December 12, 2026, the first recorded ChildFix Scoped instruction appeared at 02:21:12 UTC. Through 06:21:30 UTC, eight parent chats on that Windows profile created 58 workers after receiving the instruction. All 58 successful spawn calls explicitly set `fork_turns="none"`. Each child's creation record confirmed that it started without the parent transcript. The median assignment was 1,228 characters. A scoped worker still receives its own instructions, tools and task.

The busiest parent created 50 of those workers. We compared them with its 50 most recent workers that inherited history before the instruction appeared. All 100 used GPT-6 Sol. For each worker we counted its first positive `last_token_usage` after its own `task_started` event, skipping any inherited records. Input includes cached tokens. Medians are rounded to the nearest whole token.

The profile owner confirmed that Ponytail was active for all 100 workers. All 50 scoped workers' startup records also contained the project instruction to prioritize Ponytail for coding tasks. The baseline used Ponytail with inherited history. The later group used Ponytail with Oedipus scoped handoffs.

| First-request measurement | 50 inherited-history workers | 50 scoped workers |
| --- | ---: | ---: |
| Median input tokens per worker | 173,847 | 26,617 |
| Input tokens across the group | 8,734,246 | 1,331,639 |
| Of those, cached input tokens | 8,682,496 | 1,025,408 |
| Output tokens across the group | 24,744 | 21,491 |
| Estimated Standard-speed credits across the group | 52.19 | 25.81 |

The median starting input was 84.7% lower. Estimated first-request credits were 50.5% lower. The estimate uses 50 credits per million uncached input tokens, 5 per million cached input tokens and 250 per million output tokens. It covers only the first worker requests and comes from local usage counters. The two groups performed different tasks, so the comparison cannot establish savings per completed task or an effect on answer quality. [Codex credit rates](https://learn.chatgpt.com/docs/pricing)

## How to repeat the measurement locally

To reproduce the storage cutover comparison on a Windows **All chats** installation, run the read-only measurement tool against a parent whose direct children span the cutover. Substitute your local parent ID, UTC window and model. The tool reads a snapshot of the Codex thread index and another of the rollout store. It outputs aggregate counts and sizes. It expects the `state_5.sqlite` index and plain JSONL children with a recorded inheritance boundary.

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

<details>
<summary>Model input, prompt caching and interpretation</summary>

The original comparison found median first-request inputs of 156,090 tokens (21 children, range 100,200–240,593) and 164,111 (12 children, range 101,410–219,349). Expanding the later group through Dec 11 at 15:09 UTC gave 87 direct Ultra children of the same parent. Their first requests reported 14,523,870 input tokens in total, including 14,433,536 cached input tokens (99.38%), and 38,970 output tokens including reasoning. These children received different tasks. The usage counters do not identify which cache entries came from the parent or itemize credits by transcript segment.

A cache hit can reuse earlier computation while the prefix still counts as cached input. Passing an API `previous_response_id` can shorten the payload sent over the network, while the Responses API still bills prior input in the chain. The ChildFix storage provider shares local file blocks independently of these model-side mechanisms. [Codex credit rates](https://learn.chatgpt.com/docs/pricing) · [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching) · [Responses conversation state](https://developers.openai.com/api/docs/guides/conversation-state)

**Reducing repeated input in Codex.** A parent using MultiAgentV2 can request `fork_turns: "none"` when it spawns a worker. Give the worker a bounded objective, the relevant files or symbols, any essential decisions and one acceptance check. Group related items in one assignment and ask for short findings with file and line references. A fresh worker still receives its own instructions and task inputs. Full history is useful when a worker would have to reconstruct many prior decisions. [Codex spawn implementation](https://github.com/openai/codex/blob/55616cb8eac4e7e05162eed041442bc3e6854fba/codex-rs/core/src/tools/handlers/multi_agents_v2/spawn.rs#L246-L253) · [OpenAI subagent guide](https://learn.chatgpt.com/docs/agent-configuration/subagents?surface=app)

A Codex user requested shared cache routing for forks. OpenAI later merged cache affinity for ephemeral root forks, and upstream tests cover API-key sub-agents. Matching prefixes can qualify for cached-input rates. The local counters above cannot establish that a specific child reused its parent's cache entry. [User request](https://github.com/openai/codex/issues/24704) · [Merged change](https://github.com/openai/codex/pull/44862) · [Upstream test](https://github.com/openai/codex/blob/55616cb8eac4e7e05162eed041442bc3e6854fba/codex-rs/core/tests/suite/prompt_cache_key.rs#L87)

Two experiments support testing smaller handoffs. **AgentPrune** reduced token use by 28.1–72.8% when it removed redundant messages in the multi-agent systems it evaluated. **The Complexity Trap** found that hiding older tool observations from a coding agent on SWE-bench Verified roughly halved cost against the full-history baseline. Neither study measured Codex credits. To test the idea locally, compare full and scoped workers on the same tasks with the same model, effort and speed. Count parent and child input, cached input and output across every turn, including retries. Check completed results against the same acceptance criteria. [AgentPrune](https://arxiv.org/abs/2410.02506) · [The Complexity Trap](https://arxiv.org/abs/2508.21433)

ChildFix's optional **Brief** mode applies terse writing to worker reports. The Cavewoman study found that concise model outputs often lowered cost, while compressing the input prompts increased average cost in its benchmarks. The Caveman project also offers a separate proxy that changes model inputs. ChildFix uses its own short instruction and installs no proxy. BabelTele explores model-readable encodings for shorter text. Using such an encoding for automatic compaction would need a compactor that accepts it and tests of the receiving model's ability to recover exact decisions, constraints and identifiers. Neither result establishes savings for this plugin. [Cavewoman study](https://arxiv.org/abs/2606.24083) · [Caveman project](https://github.com/JuliusBrussee/caveman) · [BabelTele study](https://arxiv.org/abs/2606.19857)

</details>
