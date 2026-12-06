#!/usr/bin/env python3
"""
Compares the current test results with a baseline of known failures and
reports NEW bugs (regressions). Used by the pre-push hook and by CI.

    python3 tests/regression_check.py --unit U.json --integration I.json \
        [--reference-rev REV ...] [--out report.md] [--no-rerun]
    python3 tests/regression_check.py --unit U.json --integration I.json --update-baseline

Baseline (tests/baseline.json):
    {"tests":          {"unit": [every test name], "integration": [...]},
     "known_failures": {"unit": [failing test names], "integration": [...]}}

Reference baseline: the first --reference-rev whose tests/baseline.json exists
(e.g. the commit already on the remote), otherwise the baseline of the commit
under test. Comparing against the *reference* means a push cannot hide a new
bug by adding it to the baseline in the same push.

A test blocks when it fails now and:
  - it existed in the reference and was not a known failure  -> regression, or
  - it is a new test that is not listed in the current baseline.
A new test that fails and IS listed in the current baseline is a newly
documented known bug: reported, not blocking.
Blocking tests are re-run once; if they pass on the re-run they are reported
as flaky and do not block.

Exit code: 0 = no new bug, 1 = new bug(s), 2 = missing/unreadable report.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests" / "baseline.json"
SUITES = ("unit", "integration")


def load_results(path):
    try:
        with open(path) as f:
            return {t["name"]: t for t in json.load(f)["tests"]}
    except (OSError, ValueError, KeyError):
        return None


def load_baseline_file(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def baseline_at_rev(rev):
    try:
        out = subprocess.run(["git", "show", f"{rev}:tests/baseline.json"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)
    except (subprocess.CalledProcessError, ValueError, OSError):
        return None


def changed_files(rev):
    try:
        out = subprocess.run(["git", "diff", "--name-only", f"{rev}..HEAD"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
        return [l for l in out.splitlines() if l]
    except (subprocess.CalledProcessError, OSError):
        return []


def rerun(suite, name):
    """Runs one test again; returns its result dict or None."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "r.json")
        if suite == "unit":
            cmd = [str(ROOT / "unit_tests"), "--json", out, name]
            env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
        else:
            cmd = [sys.executable, str(ROOT / "tests" / "integration" / "test_server.py"), name, "--json", out]
            env = None
        try:
            subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired):
            return None
        res = load_results(out)
        return res.get(name) if res else None


def gh(kind, title, msg):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        msg = msg.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"::{kind} title={title.replace(',', ' ')}::{msg}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit", required=True)
    ap.add_argument("--integration", required=True)
    ap.add_argument("--baseline", default=str(BASELINE))
    ap.add_argument("--reference-rev", action="append", default=[])
    ap.add_argument("--out")
    ap.add_argument("--no-rerun", action="store_true")
    ap.add_argument("--update-baseline", action="store_true")
    opts = ap.parse_args()

    results = {"unit": load_results(opts.unit), "integration": load_results(opts.integration)}
    missing = [s for s in SUITES if results[s] is None]

    current = load_baseline_file(opts.baseline) or {"tests": {}, "known_failures": {}}

    # ------------------------------------------------------------ update mode
    if opts.update_baseline:
        if missing:
            print(f"cannot update the baseline: no report for {', '.join(missing)}")
            return 2
        new = {"tests": {s: sorted(results[s]) for s in SUITES},
               "known_failures": {s: sorted(n for n, t in results[s].items() if t["status"] == "FAIL")
                                  for s in SUITES}}
        for s in SUITES:
            old = set(current.get("known_failures", {}).get(s, []))
            now = set(new["known_failures"][s])
            for n in sorted(now - old):
                print(f"  + known failure ({s}): {n}")
            for n in sorted(old - now):
                print(f"  - fixed ({s}): {n}")
        with open(opts.baseline, "w") as f:
            json.dump(new, f, indent=2)
            f.write("\n")
        print(f"baseline written: {opts.baseline}")
        return 0

    # ------------------------------------------------------------ compare mode
    reference, ref_desc, ref_rev = None, "", None
    for rev in opts.reference_rev:
        reference = baseline_at_rev(rev)
        if reference is not None:
            ref_rev = rev
            try:
                sha = subprocess.run(["git", "rev-parse", "--short=10", f"{rev}^{{commit}}"], cwd=ROOT,
                                     capture_output=True, text=True, check=True).stdout.strip()
            except (subprocess.CalledProcessError, OSError):
                sha = rev
            ref_desc = f"commit `{sha}`" + (f" (`{rev}`)" if not sha.startswith(rev[:10]) else "")
            break
    if reference is None:
        reference, ref_desc = current, "the baseline of the commit under test"

    blocking, documented, flaky, fixed = [], [], [], []
    for s in SUITES:
        if results[s] is None:
            continue
        ref_tests = set(reference.get("tests", {}).get(s, []))
        ref_known = set(reference.get("known_failures", {}).get(s, []))
        cur_known = set(current.get("known_failures", {}).get(s, []))
        for name, t in results[s].items():
            if t["status"] != "FAIL":
                if name in ref_known:
                    fixed.append((s, name))
                continue
            if name in ref_tests:
                if name in ref_known:
                    continue                      # known bug, still there
                blocking.append((s, t, "regression: this test passed before"))
            elif name in cur_known:
                documented.append((s, t))         # new test, declared as known bug
            else:
                blocking.append((s, t, "new test failing (not declared in tests/baseline.json)"))

    # Re-run blocking tests once to filter out flaky ones.
    if blocking and not opts.no_rerun:
        still = []
        for s, t, why in blocking:
            print(f"re-running {s}/{t['name']} ...", file=sys.stderr)
            again = rerun(s, t["name"])
            if again is not None and again["status"] != "FAIL":
                flaky.append((s, t))
            else:
                still.append((s, again or t, why))
        blocking = still

    # ------------------------------------------------------------ report
    L = []
    if missing:
        L += [f"# :x: Test report missing for: {', '.join(missing)}", "",
              "The suite did not run (build error or crash of the runner). See the log.", ""]
    if blocking:
        L += [f"# :no_entry: {len(blocking)} new bug(s) detected", "",
              f"Compared with the known failures of {ref_desc}.", "",
              "| Suite | Test | Why it blocks |", "|---|---|---|"]
        for s, t, why in blocking:
            L.append(f"| {s} | `{t['name']}` | {why} |")
        L.append("")
        for s, t, why in blocking:
            L += [f"### {s}: `{t['name']}`", "", "```", (t.get("detail") or "(no detail)").strip()[:4000], "```", ""]
            gh("error", f"New bug: {s}/{t['name']}", (t.get("detail") or why)[:900])
        if ref_rev:
            files = changed_files(ref_rev)
            if files:
                L += ["**Files changed since the reference** (the bug is probably in one of these):", ""]
                L += [f"- `{f}`" for f in files[:50]] + [""]
        L += ["How to proceed:",
              "- Fix the bug and push again, **or**",
              "- if the failure is expected (a new test documenting a bug that already existed), "
              "run `make baseline` and commit `tests/baseline.json`.", ""]
    elif not missing:
        L += ["# :white_check_mark: No new bugs", "", f"Compared with the known failures of {ref_desc}.", ""]

    if documented:
        L += ["## New tests declared as known bugs (not blocking)", ""]
        L += [f"- {s}: `{t['name']}`" for s, t in documented] + [""]
    if flaky:
        L += ["## Flaky (failed, then passed on re-run; not blocking)", ""]
        L += [f"- {s}: `{t['name']}`" for s, t in flaky] + [""]
        for s, t in flaky:
            gh("warning", f"Flaky: {s}/{t['name']}", (t.get("detail") or "")[:900])
    if fixed:
        L += [f"## Fixed since the reference ({len(fixed)})", "",
              "Run `make baseline` and commit `tests/baseline.json` so these can never break again unnoticed.", ""]
        L += [f"- {s}: `{n}`" for s, n in fixed] + [""]

    text = "\n".join(L) + "\n"
    if opts.out:
        Path(opts.out).parent.mkdir(parents=True, exist_ok=True)
        Path(opts.out).write_text(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(text)
    print(text)
    if missing:
        return 2
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
