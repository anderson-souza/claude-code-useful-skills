# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

A Claude Code plugin marketplace (`useful-skills`) of personal skills. There is no build, lint or test suite. The only "build" is the marketplace manifest, and each skill is shipped as-is.

## Marketplace layout

- `.claude-plugin/marketplace.json` lists one plugin per skill. Every entry uses `"source": "./"` + `"strict": false` + `"skills": ["./skills/<name>"]`, so skills sit flat under `skills/` and need no per-skill `plugin.json`. Keep this pattern when adding skills.
- Adding a skill means three edits: create `skills/<name>/SKILL.md` (frontmatter `name`, `description`), add a `marketplace.json` entry, and add a row to the table in `README.md`.
- In a SKILL.md, refer to the skill's own files as `"${CLAUDE_SKILL_DIR}/scripts/..."` (quoted, since paths can contain spaces). Never hardcode `~/.claude/skills/<name>/`: a marketplace install lives in the plugin cache, so a hardcoded path only works on machines that also have the skill there. The author's own `~/.claude/skills/session-audit` is a symlink to this repo, which hides the bug locally. To check that the substitution works, load a copy of the repo from another directory with `claude -p --plugin-dir <copy>` and call the namespaced skill.
- When you change an existing skill, bump its `version` in `marketplace.json` (and `metadata.version` in its `SKILL.md`). Installed users only receive updates on a version change.

## Validating and testing install

```bash
claude plugin validate .
```

To test a real install without touching `~/.claude`, point `CLAUDE_CONFIG_DIR` at a throwaway directory:

```bash
export CLAUDE_CONFIG_DIR=$(mktemp -d)
claude plugin marketplace add "$PWD"
claude plugin install <skill>@useful-skills
claude plugin details <skill>@useful-skills   # confirms the skill is discovered
```

## Skill: session-audit

The pipeline is: transcript `.jsonl` → `scripts/parse_session.py` → `audit.json` → Claude writes `findings.json` → `scripts/render_report.py` → a self-contained HTML file. The audit, findings and HTML all go to `~/.claude/session-audits/`.

- **Measurement belongs to the scripts.** The SKILL.md forbids Claude from reading raw transcripts or recomputing numbers. Fix measurement bugs in `parse_session.py`, not in the instructions.
- `parse_session.py` uses only the Python standard library. It splits time into exclusive categories per lane (`model`, `tool`, `permission`, `question`, `user`, `background`, `pause`). Subagent transcripts are parsed as separate lanes. `KNOWN_TYPES` is the allowlist of transcript event types: unknown types are counted in `skipped`, never dropped silently. When Claude Code adds a new event type, update that set. The `SECRET` regex redacts excerpts before they reach `audit.json`.
- `render_report.py` swaps the `__AUDIT__` and `__FINDINGS__` placeholders in `assets/report.html` for JSON. All rendering is client-side JS in that template, with no network access. Report schema changes therefore touch both `parse_session.py` and `report.html`.
- `references/heuristics.md` holds the rules Claude follows when writing findings, and is loaded at Step 4.
- To run it manually against a real session: `python3 skills/session-audit/scripts/parse_session.py --list --project <dir>`, then `parse_session.py <id> --project <dir>` and `render_report.py <audit.json> --findings <file>`.
- User-facing text (findings, report labels, error messages) is in Portuguese. SKILL.md instructions are in English.
