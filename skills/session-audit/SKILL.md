---
name: session-audit
description: Audits a past Claude Code session from its transcript and writes an interactive HTML report with a timeline (model time, tool execution, waits for the user, permission and question waits, pauses), per-turn and per-tool tables, tokens, cost, subagents, detected signals and improvement findings. Use when the user says "auditar sessão", "analisar a sessão anterior", "linha do tempo da sessão", "onde perdi tempo na sessão", "relatório da sessão", "audit this session", "session timeline", "auditar esta sessão", or passes a session id or .jsonl transcript to analyze. Covers the current session (partial report) or any past one. Do NOT use for reviewing code changes (use code-review), for building permission allowlists (use fewer-permission-prompts), or for editing CLAUDE.md (use claude-md-management).
license: CC-BY-4.0
metadata:
  author: Anderson Souza
  version: 1.0.0
---

# Session Audit

Turn one Claude Code session transcript into `~/.claude/session-audits/<date>-<id8>.html`: measured facts from a deterministic script, plus 3-8 findings you write from those facts. Write user-facing text (findings, final message) in the user's language.

The scripts do every measurement. Never read the raw `.jsonl` yourself or recompute numbers: transcripts run to megabytes, and hand counts drift from the script's.

## Step 1: Ask which session

If the request already names the session (an id, id prefix or path, or explicitly "esta sessão"/"sessão atual"/"current session" or "sessão anterior"/"previous session"), skip the question and use that. Otherwise, before running anything, ask with AskUserQuestion:

- **Sessão atual**: this conversation, up to now. → `--current`
- **Sessão específica**: another session. → run `--list`, show the id, start time and title of the recent sessions, and ask which one; the newest entry, marked "(provavelmente a sessão atual)", is this conversation, so leave it out of the choices. → pass the chosen id.

```bash
python3 ~/.claude/skills/session-audit/scripts/parse_session.py --list [--project <repo dir>]
```

`--current` takes the most recently modified transcript, which is normally this conversation. If another Claude session in the same project wrote more recently, it picks that one instead, so check the title it prints in Step 2 and, if it is wrong, ask the user for the id. A current-session report is partial: it stops before the command that generated it, and the report says so.

With no session argument and no `--current`, the script picks the previous session (second most recently modified). `--project` defaults to the current working directory. Transcripts live in `~/.claude/projects/<cwd with every non-alphanumeric char replaced by ->/`.

## Step 2: Measure

```bash
python3 ~/.claude/skills/session-audit/scripts/parse_session.py [SESSION | --current] [--project DIR] [--pause-min 30]
```

Expected output: a short summary (title, period, active vs waiting time, categories, counts, cost, number of verification warnings) and the path of `audit.json` in `~/.claude/session-audits/`. Tell the user which session was picked (id and title) so they can correct a wrong default.

Time categories (each gap between two consecutive events of a lane gets exactly one):

| cat | meaning |
|---|---|
| `model` | waiting for the API until the next assistant block |
| `tool` | tool running, auto-approved |
| `permission` | tool the user approved by hand; includes execution, because the transcript does not record when approval happened |
| `question` | waiting for an answer to AskUserQuestion / ExitPlanMode |
| `user` | turn ended, waiting for the next prompt |
| `background` | idle until a background task or agent notification |
| `pause` | any user-side wait at or above `--pause-min`; excluded from active/waiting totals |

## Step 3: Read the facts

Read only these keys of `audit.json` (use `python3 -c` / `jq` to print them; skip `segments` and `tools`, which are large): `summary`, `meta`, `turns`, `tool_table`, `subagents` (without `result`), `signals`, `checks`, `skipped`.

If `checks` or `skipped` are non-empty, the report shows them under "Qualidade dos dados". Mention them in your final message; do not hide or explain them away.

## Step 4: Write findings

Read `references/heuristics.md` now, then write the findings next to the audit, as `<audit name>.findings.json` (e.g. `2026-11-28-5f9ab5d1.findings.json`). Times in `audit.json` are UTC; the report shows local time, so convert before quoting a time in evidence:

```json
[
  {"severity": "alta", "title": "Short claim", "evidence": "Turno 3, 19:04: Bash `pytest` ran 3m00s, 2 of 4 runs failed", "recommendation": "Concrete change to the workflow"}
]
```

Rules:
- 3-8 findings, sorted by severity (`alta`, `média`, `baixa`), each tied to a concrete turn, time, tool, or number from `audit.json`.
- A finding without evidence from the data is not allowed. If the session was clean, write fewer findings and say so.
- Recommend changes the user can make (prompt wording, CLAUDE.md rule, allowlist, skill, splitting work), not generic advice.

## Step 5: Render

```bash
python3 ~/.claude/skills/session-audit/scripts/render_report.py <audit.json> --findings <findings.json>
```

Expected output: `Relatório: <path>.html (N achados)`. The HTML is self-contained (no network). Do not publish it as an Artifact unless the user asks: transcripts can contain private code and paths.

## Step 6: Report back

Reply with: the HTML path (full absolute path), session id and title, total / active / waiting time, cost, the top 3 findings in one line each, and any data-quality warnings.

## Examples

### Example 1: no session named
User says: "quero uma auditoria de sessão"
Actions: ask "Sessão atual ou específica?" → user picks "Sessão atual" → `parse_session.py --current` → confirm "Sessão 97c83b41 (Skill de auditoria…)" → steps 3-6.
Result: a partial report with the in-progress banner, plus a 5-line summary.

### Example 1b: previous session
User says: "audita a sessão anterior"
Actions: no question (session named) → `parse_session.py` without a session → report "Sessão 5f9ab5d1 (Melhorias de impressão P1)" → steps 3-6.
Result: `~/.claude/session-audits/2026-11-28-5f9ab5d1.html`.

### Example 2: specific session, other project
User says: "gera a linha do tempo da sessão 4b1c4343 do repo ~/repos/foo"
Actions: `parse_session.py 4b1c4343 --project ~/repos/foo` → steps 3-6.

### Example 3: specific but unnamed
User says: "quero ver onde perdi tempo ontem"
Actions: ask → user picks "Sessão específica" → `parse_session.py --list` → show ids, dates, and titles (without the current one) → ask which one → steps 2-6.

## Troubleshooting

- `Pasta de sessões não encontrada`: wrong `--project`; it must be the directory the session ran in.
- `Sessão '<x>' ambígua`: the prefix matches several transcripts; pass more characters.
- `Não há sessão anterior neste projeto`: only the running session exists; ask the user for an id or path.
- Many `unknown_types` in `skipped`: the Claude Code transcript format changed. The report still renders; tell the user which event types were ignored, so the parser can be updated.
- `Turno N: medido Xs, Claude Code registrou Ys`: the turn boundaries differ from Claude Code's own `turn_duration`, usually around interrupts or queued messages. Report it; do not adjust numbers.
