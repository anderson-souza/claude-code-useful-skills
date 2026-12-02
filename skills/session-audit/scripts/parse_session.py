#!/usr/bin/env python3
"""Parse a Claude Code session transcript (.jsonl + subagents) into audit.json.

Usage:
  parse_session.py --list [--project DIR]          list recent sessions of a project
  parse_session.py [SESSION | --current] [--out FILE] [--pause-min 30] [--project DIR]

SESSION is a session id, an id prefix, or a path to a .jsonl. --current audits the
most recently modified session (normally the one running this script; the report
is partial). Without either, the second most recently modified session is used.
--project defaults to the current working directory.
"""
import argparse
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

EXCERPT = 200
QUESTION_TOOLS = {"AskUserQuestion", "ExitPlanMode"}
KNOWN_TYPES = {
    "user", "assistant", "system", "attachment", "mode", "session-owner", "atis-latch", "last-prompt",
    "ai-title", "data-flow-records", "api-request", "api-request-blob", "api-request-shape", "tools-used",
    "file-history-snapshot", "file-history-delta", "queue-operation", "cost-state", "derived-from", "pr-link",
    "permission-mode", "summary", "custom-title",
}
SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[bpas]-[A-Za-z0-9\-]{10,}"
    r"|(?i:(?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*)\S+)"
)
NOT_HUMAN = ("<local-command-caveat", "<local-command-stdout", "<task-notification", "<system-reminder")


def projects_root():
    return os.path.join(os.path.expanduser("~"), ".claude", "projects")


def project_dir(cwd):
    return os.path.join(projects_root(), re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(cwd)))


def sessions_of(pdir):
    if not os.path.isdir(pdir):
        sys.exit(f"Pasta de sessões não encontrada: {pdir}")
    files = [os.path.join(pdir, f) for f in os.listdir(pdir) if f.endswith(".jsonl")]
    return sorted(files, key=os.path.getmtime, reverse=True)


def title_of(path):
    title, first = None, None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "ai-title":
                title = d.get("aiTitle")
            if first is None and d.get("timestamp"):
                first = d["timestamp"]
    return title, first


def resolve(arg, pdir, current=False):
    if arg and os.path.isfile(arg):
        return os.path.abspath(arg)
    files = sessions_of(pdir)
    if current:
        if not files:
            sys.exit(f"Nenhuma sessão em {pdir}.")
        return files[0]
    if arg:
        hits = [f for f in files if os.path.basename(f).startswith(arg)]
        if len(hits) != 1:
            sys.exit(f"Sessão '{arg}' {'ambígua' if hits else 'não encontrada'} em {pdir}")
        return hits[0]
    if len(files) < 2:
        sys.exit("Não há sessão anterior neste projeto; passe o id ou o caminho da sessão.")
    return files[1]


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def redact(text):
    return SECRET.sub("[REDACTED]", text)


def excerpt(value, n=EXCERPT):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = redact(" ".join(text.split()))
    return text if len(text) <= n else text[: n - 1] + "…"


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def result_text(block):
    c = block.get("content")
    if isinstance(c, list):
        return "\n".join(b.get("text", "") for b in c if isinstance(b, dict))
    return c if isinstance(c, str) else ""


def load(path):
    rows, bad = [], 0
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                rows.append(json.loads(line))
            except ValueError:
                bad += 1
    return rows, bad


def tool_input_summary(inp):
    if not isinstance(inp, dict):
        return excerpt(inp)
    for key in ("command", "file_path", "pattern", "query", "url", "description", "prompt", "skill"):
        if key in inp:
            return excerpt(f"{key}: {inp[key]}")
    return excerpt(inp)


def parse_lane(rows, lane, pause_s, sidechain_ok):
    """Turn transcript rows into ordered events, then classify each gap between events."""
    events, usage, tools = [], {}, {}
    msg_model = {}
    for d in rows:
        if d.get("isSidechain") and not sidechain_ok:
            continue
        t, stamp = d.get("type"), d.get("timestamp")
        if not stamp or t not in ("user", "assistant"):
            continue
        at = ts(stamp)
        msg = d.get("message") or {}
        if t == "assistant":
            mid = msg.get("id") or d.get("uuid")
            if msg.get("usage"):
                usage[mid] = msg["usage"]
            msg_model[mid] = msg.get("model")
            for b in msg.get("content") or []:
                kind = b.get("type")
                ev = {"t": at, "kind": "assistant", "block": kind, "msg": mid}
                if kind == "tool_use":
                    ev.update(tool_id=b.get("id"), tool=b.get("name"), input=b.get("input"))
                    tools[b.get("id")] = {"id": b.get("id"), "name": b.get("name"), "start": at,
                                          "input": tool_input_summary(b.get("input")),
                                          "raw_input": json.dumps(b.get("input"), sort_keys=True, ensure_ascii=False),
                                          "lane": lane, "msg": mid}
                elif kind == "text":
                    ev["text"] = excerpt(b.get("text", ""))
                events.append(ev)
            continue
        content = msg.get("content")
        blocks = content if isinstance(content, list) else []
        results = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
        if results:
            for b in results:
                tid = b.get("tool_use_id")
                rt = result_text(b)
                perm = d.get("permissionDecision") or {}
                events.append({"t": at, "kind": "tool_result", "tool_id": tid, "error": bool(b.get("is_error")),
                               "permission": perm.get("source"), "decision": perm.get("decision"),
                               "size": len(rt), "text": excerpt(rt)})
            continue
        text = text_of(content)
        if d.get("isMeta") or not text.strip() or d.get("isCompactSummary"):
            continue
        if text.lstrip().startswith("<task-notification"):
            summ = re.search(r"<summary>(.*?)</summary>", text, re.S)
            events.append({"t": at, "kind": "notification", "text": excerpt(summ.group(1) if summ else text)})
        elif text.startswith("[Request interrupted"):
            events.append({"t": at, "kind": "interrupt", "text": excerpt(text)})
        elif not text.lstrip().startswith(NOT_HUMAN):
            cmd = re.search(r"<command-name>(.*?)</command-name>", text)
            args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
            shown = f"{cmd.group(1)} {args.group(1) if args else ''}".strip() if cmd else text
            events.append({"t": at, "kind": "prompt", "text": excerpt(shown), "command": bool(cmd)})
    events.sort(key=lambda e: e["t"])

    segments, pending = [], {}
    for prev, ev in zip(events, events[1:], strict=False):
        if ev["kind"] == "tool_result" and ev["tool_id"] in tools:
            tools[ev["tool_id"]].update(end=ev["t"], error=ev["error"], permission=ev["permission"],
                                        size=ev["size"], result=ev["text"], decision=ev["decision"])
        if prev["kind"] == "assistant" and prev.get("block") == "tool_use":
            pending[prev["tool_id"]] = prev["tool"]
        if prev["kind"] == "tool_result":
            pending.pop(prev["tool_id"], None)
        gap = ev["t"] - prev["t"]
        if gap <= 0:
            continue
        k = ev["kind"]
        if k == "assistant":
            cat = "model"
        elif k == "tool_result":
            name = tools.get(ev["tool_id"], {}).get("name")
            cat = ("question" if name in QUESTION_TOOLS
                   else "permission" if ev["permission"] == "user_temporary" else "tool")
            if cat != "tool" and gap >= pause_s:
                cat = "pause"
        elif k == "prompt":
            cat = "pause" if gap >= pause_s else "user"
        elif k == "notification":
            cat = "pause" if gap >= pause_s else "background"
        else:  # interrupt: whatever was running when the user stopped it
            cat = "tool" if pending else "model"
        segments.append({"start": prev["t"], "end": ev["t"], "cat": cat, "lane": lane,
                         "tool": tools.get(ev.get("tool_id"), {}).get("name") if k == "tool_result" else None})
    if events and events[-1]["kind"] == "tool_result" and events[-1]["tool_id"] in tools:
        e = events[-1]
        tools[e["tool_id"]].update(end=e["t"], error=e["error"], permission=e["permission"], size=e["size"],
                                   result=e["text"], decision=e["decision"])
    for tl in tools.values():
        tl["duration"] = round(tl["end"] - tl["start"], 3) if "end" in tl else None
    return events, segments, tools, usage, msg_model


def tok(u):
    return {"input": u.get("input_tokens", 0), "cache_write": u.get("cache_creation_input_tokens", 0),
            "cache_read": u.get("cache_read_input_tokens", 0), "output": u.get("output_tokens", 0)}


def add(a, b):
    for k, v in b.items():
        a[k] = a.get(k, 0) + v
    return a


def build_turns(events, segments, tools, usage):
    starts = [e for e in events if e["kind"] in ("prompt", "notification")]
    turns = []
    for i, s in enumerate(starts):
        end_bound = starts[i + 1]["t"] if i + 1 < len(starts) else float("inf")
        inside = [e for e in events if s["t"] <= e["t"] < end_bound]
        last = inside[-1]["t"]
        cats = Counter()
        for seg in segments:
            if s["t"] <= seg["start"] and seg["end"] <= last:
                cats[seg["cat"]] += seg["end"] - seg["start"]
        msgs = {e["msg"] for e in inside if e["kind"] == "assistant"}
        tokens = {}
        for m in msgs:
            if m in usage:
                add(tokens, tok(usage[m]))
        tcalls = [e for e in inside if e["kind"] == "assistant" and e.get("block") == "tool_use"]
        turns.append({"n": i + 1, "start": s["t"], "end": last, "duration": round(last - s["t"], 3),
                      "origin": s["kind"], "text": s["text"], "command": s.get("command", False),
                      "cats": {k: round(v, 3) for k, v in cats.items()}, "tokens": tokens,
                      "tool_calls": len(tcalls), "api_calls": len(msgs),
                      "errors": sum(1 for e in inside if e["kind"] == "tool_result" and e["error"]),
                      "interrupted": any(e["kind"] == "interrupt" for e in inside)})
    return turns


def signals(all_tools, segments, turns, subagents):
    sig = {}
    by_key = defaultdict(list)
    for t in all_tools:
        by_key[(t["lane"], t["name"], t["raw_input"])].append(t)
    sig["repeated_calls"] = sorted(
        [{"lane": k[0], "tool": k[1], "input": v[0]["input"], "count": len(v), "at": [iso(x["start"]) for x in v]}
         for k, v in by_key.items() if len(v) > 1], key=lambda x: -x["count"])[:20]
    sig["errors"] = [{"lane": t["lane"], "tool": t["name"], "at": iso(t["start"]), "input": t["input"],
                      "result": t.get("result", "")} for t in all_tools if t.get("error")]
    timed = [t for t in all_tools if t["duration"] is not None]
    sig["slowest_tools"] = [{"lane": t["lane"], "tool": t["name"], "at": iso(t["start"]), "seconds": t["duration"],
                             "input": t["input"]} for t in sorted(timed, key=lambda t: -t["duration"])[:10]]
    sig["long_user_waits"] = [{"at": iso(s["start"]), "seconds": round(s["end"] - s["start"]), "cat": s["cat"]}
                              for s in segments if s["lane"] == "main" and s["cat"] in ("user", "pause")
                              and s["end"] - s["start"] >= 300]
    perm = defaultdict(lambda: {"count": 0, "seconds": 0.0, "examples": []})
    for t in all_tools:
        if t.get("permission") == "user_temporary" and t["name"] not in QUESTION_TOOLS:
            p = perm[t["name"]]
            p["count"] += 1
            p["seconds"] += t["duration"] or 0
            if len(p["examples"]) < 3:
                p["examples"].append(t["input"])
    sig["manual_permissions"] = [{"tool": k, **{**v, "seconds": round(v["seconds"])}} for k, v in perm.items()]
    sig["denied_tools"] = [{"tool": t["name"], "at": iso(t["start"]), "input": t["input"]}
                           for t in all_tools if t.get("decision") not in (None, "accept")
                           or "doesn't want to proceed" in t.get("result", "")]
    reread = []
    by_lane = defaultdict(list)
    for t in sorted(all_tools, key=lambda t: t["start"]):
        by_lane[t["lane"]].append(t)
    for lane, lane_tools in by_lane.items():
        edited = {}
        for t in lane_tools:
            try:
                inp = json.loads(t["raw_input"])
            except ValueError:
                continue
            fp = inp.get("file_path") if isinstance(inp, dict) else None
            if not fp:
                continue
            if t["name"] in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                edited[fp] = t
            elif t["name"] == "Read" and fp in edited:
                reread.append({"lane": lane, "file": fp, "edit_at": iso(edited.pop(fp)["start"]),
                               "read_at": iso(t["start"])})
    sig["read_after_edit"] = reread
    sig["big_outputs"] = [{"lane": t["lane"], "tool": t["name"], "at": iso(t["start"]), "chars": t["size"],
                           "input": t["input"]} for t in all_tools if (t.get("size") or 0) >= 20000]
    sig["interrupted_turns"] = [{"turn": t["n"], "text": t["text"]} for t in turns if t["interrupted"]]
    sig["subagents"] = [{k: s[k] for k in ("id", "description", "type", "model", "duration", "tokens",
                                           "tool_calls", "result_chars")} for s in subagents]
    heavy = sorted(turns, key=lambda t: -t["tool_calls"])[:5]
    sig["busiest_turns"] = [{"turn": t["n"], "tool_calls": t["tool_calls"], "duration": t["duration"],
                             "text": t["text"]} for t in heavy if t["tool_calls"]]
    return sig


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", nargs="?")
    ap.add_argument("--project", default=os.getcwd())
    ap.add_argument("--out")
    ap.add_argument("--pause-min", type=float, default=30)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--current", action="store_true")
    a = ap.parse_args()
    if a.current and a.session:
        sys.exit("Use --current ou um id de sessão, não os dois.")
    pdir = project_dir(a.project)

    if a.list:
        for i, f in enumerate(sessions_of(pdir)[:15]):
            title, first = title_of(f)
            mark = "  (provavelmente a sessão atual)" if i == 0 else ""
            print(f"{os.path.basename(f)[:-6]}  {first or '?':24}  {title or '(sem título)'}{mark}")
        return

    path = resolve(a.session, pdir, a.current)
    pause_s = a.pause_min * 60
    rows, bad = load(path)
    sid = os.path.basename(path)[:-6]
    unknown = Counter(d.get("type") for d in rows if d.get("type") not in KNOWN_TYPES)

    meta = {"title": None, "branches": [], "models": Counter(), "cost": None, "prs": [], "derived_from": [],
            "permission_mode": None, "version": None, "cwd": None}
    turn_durations, compactions, hooks_err, away = [], [], [], 0
    for d in rows:
        t = d.get("type")
        if t == "ai-title":
            meta["title"] = d.get("aiTitle")
        elif t == "cost-state":
            meta["cost"] = {k: d.get(k) for k in ("totalCostUSD", "totalAPIDuration", "totalToolDuration",
                                                  "totalDuration", "totalLinesAdded", "totalLinesRemoved",
                                                  "modelUsage")}
        elif t == "pr-link":
            if d.get("prUrl") not in meta["prs"]:
                meta["prs"].append(d.get("prUrl"))
        elif t == "derived-from":
            meta["derived_from"] = [s.get("id") for s in d.get("sessions", [])]
        elif t == "permission-mode":
            meta["permission_mode"] = d.get("permissionMode")
        elif t == "system":
            st = d.get("subtype")
            if st == "turn_duration":
                turn_durations.append({"t": ts(d["timestamp"]), "ms": d.get("durationMs")})
            elif st == "compact_boundary":
                compactions.append(d.get("timestamp"))
            elif st == "away_summary":
                away += 1
            if d.get("hookErrors"):
                hooks_err.append({"at": d.get("timestamp"), "errors": excerpt(d["hookErrors"])})
        if d.get("gitBranch") and d["gitBranch"] not in meta["branches"]:
            meta["branches"].append(d["gitBranch"])
        meta["version"] = d.get("version") or meta["version"]
        meta["cwd"] = d.get("cwd") or meta["cwd"]

    events, segments, tools, usage, msg_model = parse_lane(rows, "main", pause_s, sidechain_ok=False)
    if not events:
        sys.exit(f"Nenhum evento com horário em {path}.")
    for m, model in msg_model.items():
        if model and m in usage:
            meta["models"][model] += 1
    turns = build_turns(events, segments, tools, usage)

    subagents, all_tools = [], list(tools.values())
    sdir = os.path.join(os.path.dirname(path), sid, "subagents")
    if os.path.isdir(sdir):
        for f in sorted(os.listdir(sdir)):
            if not f.endswith(".jsonl"):
                continue
            aid = f[:-6]
            info = {}
            mp = os.path.join(sdir, aid + ".meta.json")
            if os.path.isfile(mp):
                with open(mp, encoding="utf-8") as fh:
                    info = json.load(fh)
            srows, sbad = load(os.path.join(sdir, f))
            bad += sbad
            sev, sseg, stools, susage, _ = parse_lane(srows, aid, pause_s, sidechain_ok=True)
            if not sev:
                continue
            last_text = next((e.get("text", "") for e in reversed(sev) if e.get("block") == "text"), "")
            tokens = {}
            for u in susage.values():
                add(tokens, tok(u))
            parent = tools.get(info.get("toolUseId"))
            subagents.append({"id": aid, "description": info.get("description"), "type": info.get("agentType"),
                              "model": info.get("model"), "background": info.get("requestShape") == "background",
                              "parent_tool": info.get("toolUseId"), "parent_at": parent["start"] if parent else None,
                              "start": sev[0]["t"], "end": sev[-1]["t"],
                              "duration": round(sev[-1]["t"] - sev[0]["t"], 3), "tokens": tokens,
                              "tool_calls": len(stools), "result_chars": len(last_text),
                              "result": last_text, "cats": dict(Counter())})
            cats = Counter()
            for s in sseg:
                cats[s["cat"]] += s["end"] - s["start"]
            subagents[-1]["cats"] = {k: round(v, 3) for k, v in cats.items()}
            segments.extend(sseg)
            all_tools.extend(stools.values())

    start, end = events[0]["t"], events[-1]["t"]
    cats = Counter()
    for s in segments:
        if s["lane"] == "main":
            cats[s["cat"]] += s["end"] - s["start"]
    tot_tokens = {}
    for u in usage.values():
        add(tot_tokens, tok(u))

    tool_stats = defaultdict(lambda: {"count": 0, "errors": 0, "durations": [], "manual_permission": 0})
    for t in all_tools:
        st = tool_stats[t["name"]]
        st["count"] += 1
        st["errors"] += bool(t.get("error"))
        st["manual_permission"] += t.get("permission") == "user_temporary" and t["name"] not in QUESTION_TOOLS
        if t["duration"] is not None:
            st["durations"].append(t["duration"])
    tool_table = []
    for name, st in tool_stats.items():
        ds = st.pop("durations")
        tool_table.append({"tool": name, **st, "total": round(sum(ds), 1),
                           "median": round(statistics.median(ds), 2) if ds else None,
                           "max": round(max(ds), 1) if ds else None})
    tool_table.sort(key=lambda r: -r["total"])

    checks = []
    span = end - start
    if abs(sum(cats.values()) - span) > 1:
        checks.append(f"Soma das categorias ({sum(cats.values()):.0f}s) difere da duração total ({span:.0f}s).")
    # why: turn_duration leaves out question waits, and a notification turn counts from the turn before it
    for td in turn_durations:
        idx = next((i for i in range(len(turns) - 1, -1, -1) if turns[i]["start"] <= td["t"]), None)
        if idx is None or not td["ms"]:
            continue
        turn, theirs = turns[idx], td["ms"] / 1000
        waits = sum(turn["cats"].get(c, 0) for c in ("question", "pause"))
        options = [turn["duration"], turn["duration"] - waits]
        if idx > 0:
            options.append(td["t"] - turns[idx - 1]["start"])
        if min(abs(o - theirs) for o in options) > max(2, 0.05 * theirs):
            checks.append(f"Turno {turn['n']}: medido {turn['duration']:.0f}s, Claude Code registrou {theirs:.0f}s.")
    if meta["cost"] and meta["cost"].get("totalToolDuration"):
        ours = sum(t["duration"] or 0 for t in all_tools if t["name"] not in QUESTION_TOOLS)
        theirs = meta["cost"]["totalToolDuration"] / 1000
        if abs(ours - theirs) > max(5, 0.05 * theirs):
            checks.append(f"Tempo total de tools medido {ours:.0f}s; Claude Code registrou {theirs:.0f}s "
                          "(soma fio principal + subagentes; diferença pode vir de sessões retomadas ou tools em segundo plano).")
    if a.current:
        checks.append(f"Sessão em andamento: relatório parcial até {iso(end)}; a chamada que gerou este "
                      "relatório e o que veio depois não aparecem.")
    for t in all_tools:
        if t["duration"] is None and not (a.current and t["start"] >= turns[-1]["start"]):
            checks.append(f"Tool sem resultado: {t['name']} em {iso(t['start'])} ({t['lane']}).")

    out = {
        "schema": 1, "generated_at": iso(datetime.now().timestamp()), "session_id": sid, "path": path,
        "pause_threshold_s": pause_s, "partial": a.current,
        "meta": {**meta, "models": dict(meta["models"])},
        "summary": {"start": iso(start), "end": iso(end), "wall_s": round(span, 1),
                    "active_s": round(sum(cats.get(k, 0) for k in ("model", "tool")), 1),
                    "waiting_s": round(sum(cats.get(k, 0) for k in ("user", "question", "permission")), 1),
                    "cats": {k: round(v, 1) for k, v in cats.items()}, "tokens": tot_tokens,
                    "turns": len(turns), "prompts": sum(1 for t in turns if t["origin"] == "prompt"),
                    "api_calls": len(usage), "tool_calls": len(all_tools),
                    "tool_errors": sum(1 for t in all_tools if t.get("error")), "subagents": len(subagents),
                    "compactions": len(compactions), "interrupts": sum(1 for e in events if e["kind"] == "interrupt"),
                    "away_summaries": away, "hook_errors": hooks_err},
        "turns": [{**t, "start": iso(t["start"]), "end": iso(t["end"])} for t in turns],
        "segments": [{**s, "start": iso(s["start"]), "end": iso(s["end"])} for s in segments],
        "tools": [{k: (iso(v) if k in ("start", "end") else v) for k, v in t.items() if k != "raw_input"}
                  for t in sorted(all_tools, key=lambda t: t["start"])],
        "tool_table": tool_table,
        "subagents": [{**s, "start": iso(s["start"]), "end": iso(s["end"]),
                       "parent_at": iso(s["parent_at"]) if s["parent_at"] else None} for s in subagents],
        "signals": signals(all_tools, segments, turns, subagents),
        "checks": checks,
        "skipped": {"bad_lines": bad, "unknown_types": dict(unknown)},
    }
    out_path = a.out or os.path.join(os.path.expanduser("~"), ".claude", "session-audits",
                                     f"{datetime.fromtimestamp(start).strftime('%Y-%m-%d')}-{sid[:8]}.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    s = out["summary"]
    print(f"Sessão: {sid}  ({meta['title'] or 'sem título'})")
    print(f"Período: {s['start']} → {s['end']}  | total {span / 60:.1f} min, Claude ativo {s['active_s'] / 60:.1f} min, "
          f"esperando você {s['waiting_s'] / 60:.1f} min")
    print("Categorias (s): " + ", ".join(f"{k}={v:.0f}" for k, v in sorted(s["cats"].items(), key=lambda x: -x[1])))
    print(f"Turnos {s['turns']}, chamadas API {s['api_calls']}, tools {s['tool_calls']} "
          f"({s['tool_errors']} erros), subagentes {s['subagents']}")
    if meta["cost"]:
        print(f"Custo registrado: US$ {meta['cost']['totalCostUSD']:.2f}")
    print(f"Verificações: {len(checks)}  | linhas ignoradas: {bad}  | tipos desconhecidos: {dict(unknown) or 'nenhum'}")
    print(f"JSON: {out_path}")


if __name__ == "__main__":
    main()
