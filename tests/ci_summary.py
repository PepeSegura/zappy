#!/usr/bin/env python3
"""
Builds a Markdown summary of the test results (unit + integration).

    python3 tests/ci_summary.py --unit unit.json --integration integration.json [--out summary.md]

- Writes to $GITHUB_STEP_SUMMARY when it is set (GitHub Actions job summary),
  otherwise to stdout (and to --out if given).
- For every failing test, shows the matching TODO.md item with its file/line.
- Emits GitHub annotations (::error / ::warning) when running in Actions.
- Exit code: 1 if any test failed or a suite did not produce a report, else 0.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(path, suite):
    if not path or not Path(path).exists():
        return None
    try:
        with open(path) as f:
            data = json.load(f)
        return data.get("tests", [])
    except (OSError, json.JSONDecodeError) as e:
        print(f"warning: cannot read {suite} report {path}: {e}", file=sys.stderr)
        return None


def parse_todo():
    """Returns a list of (priority, title, locations, text) for each TODO.md item."""
    todo = ROOT / "TODO.md"
    if not todo.exists():
        return []
    items, priority, cur = [], "", None
    for line in todo.read_text().splitlines():
        if line.startswith("## "):
            priority = line[3:].split()[0]
            continue
        if line.startswith("- [ ]") or line.startswith("- [x]"):
            cur = {"priority": priority, "title": line[6:].strip(), "locations": [], "text": line}
            items.append(cur)
        elif cur is not None and line.startswith("  "):
            cur["text"] += "\n" + line
            stripped = line.strip()
            if stripped.startswith("- ") and not stripped.startswith("- Test"):
                cur["locations"].append(stripped[2:])
        elif line.strip() == "":
            continue
        else:
            cur = None
    return items


def short_title(title):
    m = re.match(r"\*\*(.+?)\*\*", title)
    if m:
        return m.group(1)
    # first sentence, without cutting at "e.g." / "i.e."
    m = re.match(r"(?:e\.g\.|i\.e\.|[^.;])*[.;]?", title)
    return m.group(0).strip() if m else title


def todo_for(test_name, todo_items):
    pat = re.compile(r"`" + re.escape(test_name) + r"`")
    return [it for it in todo_items if pat.search(it["text"])]


def md_escape_cell(text):
    return text.replace("|", "\\|").replace("\n", " ")


def annotate(kind, title, message):
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    msg = message.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    ttl = title.replace(",", " ").replace("::", ":")
    print(f"::{kind} title={ttl}::{msg}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit")
    ap.add_argument("--integration")
    ap.add_argument("--out")
    opts = ap.parse_args()

    suites = [("Unit", load(opts.unit, "unit")), ("Integration", load(opts.integration, "integration"))]
    todo_items = parse_todo()

    lines = ["# Zappy test report", ""]
    total_fail = 0
    missing = []

    lines += ["| Suite | Passed | Warnings | Failed |", "|---|---:|---:|---:|"]
    for name, tests in suites:
        if tests is None:
            missing.append(name)
            lines.append(f"| {name} | – | – | did not run |")
            continue
        p = sum(t["status"] == "PASS" for t in tests)
        w = sum(t["status"] == "WARN" for t in tests)
        f = sum(t["status"] == "FAIL" for t in tests)
        total_fail += f
        lines.append(f"| {name} | {p} | {w} | **{f}** |" if f else f"| {name} | {p} | {w} | 0 |")
    lines.append("")

    if missing:
        lines += [f"> :x: **{', '.join(missing)} suite did not produce a report** "
                  "(build error or crash of the test runner, see the job log).", ""]
    if total_fail == 0 and not missing:
        lines += [":white_check_mark: **All tests passed.**", ""]

    # Failures grouped by TODO priority.
    failures = []
    for suite, tests in suites:
        for t in tests or []:
            if t["status"] == "FAIL":
                failures.append((suite, t, todo_for(t["name"], todo_items)))

    if failures:
        lines += ["## Failures", "",
                  "| Suite | Test | Bug (TODO.md) | Where |", "|---|---|---|---|"]
        order = {"P0": 0, "P1": 1, "P2": 2}
        failures.sort(key=lambda x: (order.get(x[2][0]["priority"], 9) if x[2] else 9, x[0], x[1]["name"]))
        for suite, t, items in failures:
            if items:
                it = items[0]
                bug = f"{it['priority']} – {md_escape_cell(short_title(it['title']))}"
                where = "<br>".join(md_escape_cell(l) for l in it["locations"][:3]) or "–"
            else:
                bug, where = "_not in TODO.md_", "–"
            lines.append(f"| {suite} | `{t['name']}` | {bug} | {where} |")
            annotate("error", f"{suite}: {t['name']}",
                     (short_title(items[0]["title"]) + "\n" if items else "") + t["detail"][:900])
        lines.append("")

        lines += ["<details><summary>Failure details</summary>", ""]
        for suite, t, _ in failures:
            detail = t["detail"].strip() or "(no detail)"
            lines += [f"#### {suite}: `{t['name']}`", "", "```", detail[:3000], "```", ""]
        lines += ["</details>", ""]

    warnings = [(suite, t) for suite, tests in suites for t in (tests or []) if t["status"] == "WARN"]
    if warnings:
        lines += ["## Warnings (robustness / ambiguous points of the subject)", ""]
        for suite, t in warnings:
            first = next((l.strip() for l in t["detail"].splitlines() if l.strip()), "")
            first = re.sub(r"^WARN \S+: ", "", first)
            lines.append(f"- **{suite}** `{t['name']}` – {md_escape_cell(first)[:300]}")
            annotate("warning", f"{suite}: {t['name']}", t["detail"][:900])
        lines.append("")

    text = "\n".join(lines) + "\n"
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as f:
            f.write(text)
    if opts.out:
        Path(opts.out).write_text(text)
    if not step_summary:
        print(text)

    return 1 if (total_fail or missing) else 0


if __name__ == "__main__":
    sys.exit(main())
