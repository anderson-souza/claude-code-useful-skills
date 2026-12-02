# Heuristics for findings

Each entry: the signal in `audit.json`, how to read it, and the kind of recommendation it supports. Only raise a finding when the numbers clear the threshold; thresholds are starting points, so say when a case is borderline.

## Time

- **Waiting dominates active time.** `summary.waiting_s` > `summary.active_s`. Look at which category: `question` (Claude asked a lot or asked too late), `permission` (allowlist), `user` (user had to read long output before replying). Recommend batching questions up front, or shorter checkpoints.
- **Long single waits.** `signals.long_user_waits` entries of type `user` ≥ 5 min right after a long assistant answer suggest the answer needed digesting. Check the turn text; recommend a summary-first answer style.
- **Pauses.** `pause` time is the user being away; never call it inefficiency. Mention it only to explain wall time.
- **Background idle.** Large `background` share means the main thread waited on agents or tasks with nothing to do. Recommend running independent work meanwhile, or not backgrounding short tasks.

## Tools

- **Slow tools.** `signals.slowest_tools` and `tool_table` max. A test/build command over 60 s that runs many times → recommend a faster subset (e.g. `-m "not slow"`, a single test) during iteration and the full run once at the end.
- **Errors.** `signals.errors`. Group by cause (wrong path, missing dependency, lint, test failure). Repeated errors of the same cause → a CLAUDE.md rule or a hook. A test failure fixed in the next turn is normal work, not a finding.
- **Repeated identical calls.** `signals.repeated_calls` with count ≥ 2 for Read/Grep/Bash reads means context was lost or not trusted. Recommend keeping results or using an index (e.g. codegraph) instead of re-reading.
- **Read after Edit.** `signals.read_after_edit` means verification by re-reading; Edit already fails on mismatch. Recommend dropping the habit (or a CLAUDE.md note).
- **Big outputs.** `signals.big_outputs` ≥ 20k chars burn context. Recommend `head`, `--quiet`, filters, or a subagent for the search.
- **Manual permissions.** `signals.manual_permissions` with count ≥ 3 for one tool → suggest the `fewer-permission-prompts` skill or an allowlist entry; quote the examples.
- **Denied tools.** `signals.denied_tools`: Claude tried something the user did not want. Read the input; recommend a CLAUDE.md rule stating the boundary.

## Model and turns

- **Busiest turns.** `signals.busiest_turns` with > 30 tool calls in one turn and no checkpoint: check rule "checkpoints after significant steps" if the project has one.
- **Model time per call.** `turns[].cats.model / turns[].api_calls` well above the session median suggests heavy thinking or huge context; correlate with `tokens.cache_write` spikes.
- **Cache.** `summary.tokens.cache_write` large relative to `cache_read` means context kept changing (e.g. many file reads, tool list changes, compactions). Mention with numbers; recommend fewer, targeted reads.
- **Interruptions.** `signals.interrupted_turns`: the user stopped Claude. Read the turn text and the next prompt to infer why (wrong direction, too slow); recommend clearer scope in the prompt or an earlier check-in.
- **Compactions.** `summary.compactions` > 0: the session outgrew context. Recommend splitting the work into sessions or using subagents for exploration.

## Subagents

- **Cost vs value.** `subagents[].tokens.output` and `duration` against `result_chars`. A long, expensive agent with a short or "nothing found" answer → recommend doing the lookup inline or narrowing the brief.
- **Serial agents.** Several non-background agents one after another that could have run in parallel → recommend launching them together.

## Writing the finding

- Title: the claim in one line ("Testes completos rodaram 6× durante a iteração").
- Evidence: turn number, local time from the report, tool, and the number ("Turnos 3-5, Bash `pytest` 6×, 3m00s cada, total 18m").
- Recommendation: one concrete change, and who makes it (the user's prompt, CLAUDE.md, a hook, a skill).
