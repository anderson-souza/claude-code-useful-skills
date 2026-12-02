#!/usr/bin/env python3
"""Render audit.json (from parse_session.py) plus optional findings.json into one self-contained HTML file.

Usage: render_report.py AUDIT_JSON [--findings FINDINGS_JSON] [--out FILE]

findings.json is a list of objects:
  {"severity": "alta|média|baixa", "title": "...", "evidence": "...", "recommendation": "..."}
"""
import argparse
import json
import os
import sys

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "report.html")


def embed(obj):
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audit")
    ap.add_argument("--findings")
    ap.add_argument("--out")
    a = ap.parse_args()
    with open(a.audit, encoding="utf-8") as fh:
        audit = json.load(fh)
    findings = []
    if a.findings:
        with open(a.findings, encoding="utf-8") as fh:
            findings = json.load(fh)
        if not isinstance(findings, list):
            sys.exit("findings.json precisa ser uma lista de objetos.")
        missing = [i for i, f in enumerate(findings) if not isinstance(f, dict) or not f.get("title")]
        if missing:
            sys.exit(f"Achados sem 'title' nas posições {missing}.")
    out = a.out or os.path.splitext(a.audit)[0] + ".html"
    with open(TEMPLATE, encoding="utf-8") as fh:
        template = fh.read()
    html = template.replace("__AUDIT__", embed(audit)).replace("__FINDINGS__", embed(findings))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"Relatório: {out}  ({len(findings)} achados)")


if __name__ == "__main__":
    main()
