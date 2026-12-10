"""Run history for tests/html_report.py.

Every `make test` appends the status of each test to .test-history.json (repo root, not
versioned, kept by `make tclean`). Comparing the current run with that history gives:
  - fixed tests: passing now, failing (or warning) in an earlier run;
  - new failures: failing now, passing in the previous run that executed them.
"""
import datetime
import json
import os

KEEP_RUNS = 300


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def parse_date(s):
    try:
        return datetime.datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            runs = json.load(f).get("runs", [])
        return [r for r in runs if isinstance(r, dict) and isinstance(r.get("status"), dict)]
    except (OSError, ValueError):
        return []


def make_run(results, commit, dirty):
    """results: [(suite, test dict)]"""
    return {"date": now_iso(), "commit": commit, "dirty": dirty,
            "status": {"%s/%s" % (s, t["name"]): t["status"] for s, t in results}}


def save(path, runs, cur):
    last = runs[-1] if runs else None
    if not (last and last.get("commit") == cur["commit"] and last.get("dirty") == cur["dirty"]
            and last["status"] == cur["status"]):
        runs = runs + [cur]  # identical consecutive runs are stored once (keeps the first date)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"runs": runs[-KEEP_RUNS:]}, f, indent=1)
        f.write("\n")


def analyse(runs, cur):
    """Returns (fixed, new):
    fixed: key -> {"was": status, "last_bad": run, "first_good": run}   (first_good may be cur)
    new:   key -> last run where the test passed"""
    fixed, new = {}, {}
    for key, st in cur["status"].items():
        if st == "PASS":
            first_good = cur
            for r in reversed(runs):
                s = r["status"].get(key)
                if s is None:
                    continue
                if s == "PASS":
                    first_good = r
                    continue
                fixed[key] = {"was": s, "last_bad": r, "first_good": first_good}
                break
        else:
            # a re-run with identical results is not a new state: compare with the run before it
            prev = runs[:-1] if runs and runs[-1]["status"] == cur["status"] else runs
            for r in reversed(prev):
                s = r["status"].get(key)
                if s is None:
                    continue
                if s == "PASS":
                    new[key] = r
                break
    return fixed, new
