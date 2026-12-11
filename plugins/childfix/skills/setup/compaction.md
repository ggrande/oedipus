# Optional compaction prompt

Offer **Codex default**, **Caveman-style**, or **BabelTele-inspired (experimental)** as a choice separate from scoped handoffs and brief worker replies. These are ChildFix prompt styles. Default is the initial choice. Apply a style only when requested. Either style changes what Codex asks the summarizing model to write during both manual and automatic local-prompt compaction.

1. Inspect the effective provider, profile, compaction settings and their sources for the target workspace. On the tested stock OpenAI backend, OpenAI and Azure Responses default to remote v2 compaction and ignore both prompt settings. A custom provider with `capabilities.remote_compaction = "unsupported"` uses the local prompt path on that build. Here “local” describes where Codex selects the prompt. The configured model still generates the summary. If the route is remote, unknown, or uses a separate context-management workflow, explain the limitation and leave the config alone. Preserve the user's provider, credentials, reasoning settings and compaction thresholds.
2. Identify the effective base prompt. On the tested build a nonempty inline `compact_prompt` takes precedence over `experimental_compact_prompt_file`. Preserve that inline content or the contents of the effective file. If neither is set, use the stock prompt from the source tag matching the installed backend. For 0.174.0-alpha.17 use [this pinned OpenAI source](https://github.com/openai/codex/blob/097a2c3a077df104c771fd85e4707ed8030b0579/codex-rs/prompts/templates/compact/prompt.md). If the base or the effective setting is ambiguous, show the proposed style without installing an override.
3. Append the selected block below to the base. On a switch, replace only the previous ChildFix block. For an existing user-owned inline prompt, edit the string using valid TOML. For a user-owned prompt file within the requested scope, edit only that file. To start from the stock prompt, create `childfix-compact.md` in the effective Codex home and set `experimental_compact_prompt_file` to its absolute path in the user's config. Record the source tag at setup so the agent can recheck the stock base after upgrades. Preserve existing settings and comments. If a shared or managed file, an existing file with the same name, or a conflicting config layer prevents a scoped edit, explain it before making changes.
4. Read back the effective setting and the generated prompt. Check the original base and exactly one selected block. Report separately whether a disposable compaction verified delivery to the model on that backend. The plugin fixture exercises this with a loopback provider. A saved key alone cannot prove which route an existing Desktop session uses. Start a new local chat for a changed config.
5. For **Codex default**, remove only the ChildFix block from an existing custom prompt. If ChildFix created the prompt from stock, remove its config key to restore the backend's current default. Remove its generated file only if it still contains the expected stock text and ChildFix block. Preserve any later user edits.

### Caveman-style

```text
[ChildFix compact style: Caveman]
Write the checkpoint as short, readable bullets. Drop filler and repeated narration. Keep exact identifiers, paths, commands, errors, numbers, negations, permissions and uncertainty. Distinguish completed work from open tasks. Use full sentences wherever shortening could change meaning.
[/ChildFix compact style]
```

### BabelTele-inspired

```text
[ChildFix compact style: BabelTele]
For the next model, encode repeated project concepts with short local aliases only when the alias plus its definition saves space. Define each alias once in a small legend. Preserve exact source references, commands, constraints, negations, approvals and uncertainty literally. Distinguish decisions from hypotheses and completed work from open tasks. Prefer ordinary text for unique or ambiguous details.
[/ChildFix compact style]
```

The BabelTele paper studies model-dependent compact representations. This prompt uses a readable key to make a missed reference recoverable. It has no demonstrated cost or fidelity advantage on Codex. Compare tokens and the receiving agent's ability to recover exact constraints before adopting it broadly.
