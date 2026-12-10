#!/usr/bin/env python3
"""Build test-results/report.html from the JSON results of both test suites.

For every failing test the report shows what failed, the code that broke (excerpts of the
current sources, found through tests/report_bugs.py or through file:line references in the
failure output, e.g. sanitizer stack traces) and a possible fix.

usage: html_report.py --unit unit.json --integration integration.json --out report.html
"""
import argparse
import datetime
import html
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report_bugs import BUGS, by_test, bug_for  # noqa: E402
import report_history as hist  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HISTORY_FILE = os.path.join(ROOT, ".test-history.json")
RECENT_DAYS = 30
PRIO_ORDER = {"P0": 0, "P1": 1, "P2": 2, "?": 3}
PRIO_TEXT = {"P0": "crash / forbidden", "P1": "game rules / protocol", "P2": "robustness", "?": "unknown"}
REF_RE = re.compile(r"((?:srcs|inc|tests)/[\w./-]+\.(?:cpp|hpp|py)):(\d+)")


def esc(s):
    return html.escape(str(s), quote=True)


# --------------------------------------------------------------------- sources
_cache = {}


def read_lines(rel):
    if rel not in _cache:
        try:
            with open(os.path.join(ROOT, rel), encoding="utf-8", errors="replace") as f:
                _cache[rel] = f.read().split("\n")
        except OSError:
            _cache[rel] = None
    return _cache[rel]


def find_anchor(lines, anchor):
    """1-based line numbers whose text contains the anchor (whitespace-insensitive)."""
    norm = " ".join(anchor.split())
    return [i + 1 for i, line in enumerate(lines) if norm in " ".join(line.split())]


def excerpt(rel, hits, before=2, after=2, note=None):
    """HTML block with the lines around the hit lines, hits highlighted."""
    lines = read_lines(rel)
    if lines is None:
        return '<div class="code missing">%s: file not found</div>' % esc(rel)
    start = max(1, min(hits) - before)
    end = min(len(lines), max(hits) + after)
    rows = []
    for n in range(start, end + 1):
        cls = ' class="hit"' if n in hits else ""
        text = lines[n - 1].replace("\t", "    ")
        rows.append('<tr%s><td class="ln">%d</td><td><code>%s</code></td></tr>' % (cls, n, esc(text) or " "))
    title = "%s:%s" % (rel, ",".join(str(h) for h in sorted(set(hits))))
    head = '<div class="loc">%s%s</div>' % (esc(title), ' <span class="note">— %s</span>' % esc(note) if note else "")
    return '%s<table class="code">%s</table>' % (head, "".join(rows))


def scope_html(scope):
    """Excerpts for the scope entries of a bug. Returns (html, found_any)."""
    parts, found, shown = [], False, set()
    for s in scope:
        lines = read_lines(s["file"])
        hits = []
        if lines is not None:
            for a in s["anchors"]:
                hits += find_anchor(lines, a)
        if not hits:
            parts.append('<div class="loc gone">%s — code not found any more (rewritten or fixed?): '
                         '<code>%s</code></div>' % (esc(s["file"]), esc(s["anchors"][0])))
            continue
        found = True
        shown.update((s["file"], h) for h in hits)
        # several hits far apart -> one block each
        groups, cur = [], [hits[0]]
        for h in sorted(set(hits))[1:]:
            if h - cur[-1] > 12:
                groups.append(cur)
                cur = [h]
            else:
                cur.append(h)
        groups.append(cur)
        for g in groups:
            parts.append(excerpt(s["file"], g, s.get("before", 2), s.get("after", 2), s.get("note")))
    return "".join(parts), found, shown


def refs_in(text):
    """file:line references of project files found in a failure message (deduplicated, in order)."""
    seen, out = set(), []
    for rel, ln in REF_RE.findall(text):
        key = (rel, int(ln))
        if key not in seen and read_lines(rel) is not None:
            seen.add(key)
            out.append(key)
    return out


def test_source(suite, name):
    """(file, first line, last line) of the test definition."""
    if suite == "unit":
        pattern = re.compile(r"^TEST\(%s\)" % re.escape(name))
        files = sorted(os.path.join("tests/unit", f) for f in os.listdir(os.path.join(ROOT, "tests/unit"))
                       if f.endswith(".cpp"))
        stop = re.compile(r"^TEST\(")
    else:
        pattern = re.compile(r"^def %s\(" % re.escape(name))
        files = ["tests/integration/test_server.py"]
        stop = re.compile(r"^(@test|def |# -{5,}|if __name__)")
    for rel in files:
        lines = read_lines(rel) or []
        for i, line in enumerate(lines):
            if pattern.match(line):
                j = i + 1
                while j < len(lines) and not stop.match(lines[j]) and j - i < 60:
                    j += 1
                while j > i + 1 and not lines[j - 1].strip():
                    j -= 1
                return rel, i + 1, j
    return None


# --------------------------------------------------------------------- data
def load(path, suite):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("tests", [])
    except (OSError, ValueError) as e:
        return [{"name": "(%s suite did not produce a report)" % suite, "status": "FAIL",
                 "detail": "%s: %s" % (path, e)}]


def git(*args):
    try:
        return subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except Exception:
        return ""


# --------------------------------------------------------------------- html
CSS = """
:root{--bg:#fff;--fg:#1f2328;--mut:#656d76;--line:#d0d7de;--card:#f6f8fa;--fail:#cf222e;--warn:#9a6700;
--pass:#1a7f37;--hit:#fff8c5;--code:#f6f8fa;--p0:#cf222e;--p1:#bc4c00;--p2:#6e7781}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--mut:#8d96a0;--line:#30363d;--card:#161b22;
--fail:#f85149;--warn:#d29922;--pass:#3fb950;--hit:#3b2e00;--code:#0d1117;--p0:#f85149;--p1:#db6d28;--p2:#8d96a0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px}h1{margin:0 0 4px;font-size:24px}
h2{margin:32px 0 12px;font-size:18px;border-bottom:1px solid var(--line);padding-bottom:6px}
.meta{color:var(--mut)}.tiles{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}
.tile{border:1px solid var(--line);border-radius:8px;padding:10px 16px;min-width:130px;background:var(--card)}
.tile b{display:block;font-size:22px}.tile.fail b{color:var(--fail)}.tile.warn b{color:var(--warn)}
.tile.pass b{color:var(--pass)}a.tile{color:inherit;text-decoration:none}a.tile:hover{border-color:var(--pass)}
.badge.new{background:var(--fail);margin-left:6px}table.fixed td{vertical-align:top;font-size:13px}
table.sum.fixed td:last-child{white-space:normal}
table.sum{border-collapse:collapse;width:100%}table.sum td,table.sum th{border-bottom:1px solid var(--line);
padding:4px 8px;text-align:left}table.sum a{color:inherit}table.sum td:last-child{white-space:nowrap;font-size:13px}
.card{border:1px solid var(--line);border-radius:8px;margin:16px 0;overflow:hidden}
.card>header{background:var(--card);padding:10px 14px;border-bottom:1px solid var(--line)}
.card>header h3{margin:0;font-size:16px;display:inline}.card section{padding:4px 14px 12px}
.card h4{margin:14px 0 6px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut)}
.badge{display:inline-block;border-radius:12px;padding:0 8px;font-size:12px;font-weight:600;color:#fff;
margin-right:6px;vertical-align:2px}.P0{background:var(--p0)}.P1{background:var(--p1)}.P2{background:var(--p2)}
.\\?{background:var(--p2)}.st{font-weight:600}.st.FAIL{color:var(--fail)}.st.WARN{color:var(--warn)}
.st.PASS{color:var(--pass)}
pre{background:var(--code);border:1px solid var(--line);border-radius:6px;padding:8px 10px;overflow:auto;
margin:4px 0 8px;font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:pre-wrap}
table.code{border-collapse:collapse;width:100%;background:var(--code);border:1px solid var(--line);
border-radius:6px;margin:2px 0 10px;font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
table.code td{padding:0 8px;white-space:pre;vertical-align:top}table.code code{font:inherit}
table.code td.ln{color:var(--mut);text-align:right;user-select:none;width:1%;border-right:1px solid var(--line)}
table.code tr.hit{background:var(--hit)}table.code tr.hit td.ln{color:var(--fg);font-weight:600}
.code{overflow-x:auto;display:block}.loc{font:12px ui-monospace,Menlo,Consolas,monospace;margin-top:8px}
.loc.gone{color:var(--warn)}.note{color:var(--mut);font-family:-apple-system,Segoe UI,sans-serif}
.test{margin:8px 0}.test .name{font:13px ui-monospace,Menlo,Consolas,monospace}
details>summary{cursor:pointer;color:var(--mut)}code.i{background:var(--code);padding:0 4px;border-radius:4px}
html{scroll-behavior:smooth}[id]{scroll-margin-top:12px}body{padding-left:280px}
nav.side{position:fixed;top:0;left:0;bottom:0;width:280px;overflow-y:auto;background:var(--card);
border-right:1px solid var(--line);padding:16px 10px 40px;font-size:13px}
nav.side .brand{font-weight:700;font-size:15px;padding:0 8px 10px}
nav.side a{display:block;color:var(--fg);text-decoration:none;padding:3px 8px;border-radius:6px;
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
nav.side a:hover{background:var(--line)}nav.side a.active{background:var(--line);font-weight:600}
nav.side .grp{margin-top:14px;font-weight:600}nav.side details{margin:2px 0 0 4px}
nav.side summary{padding:2px 0;color:var(--mut)}nav.side summary a{display:inline-block;width:calc(100% - 16px);
vertical-align:middle}nav.side a.bug{padding-left:22px;color:var(--mut)}nav.side a.bug.active{color:var(--fg)}
nav.side .cnt{float:right;color:var(--mut);font-weight:400}nav.side .cnt.hot{color:var(--fail);font-weight:700}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px;vertical-align:1px}
.dot.FAIL{background:var(--fail)}.dot.WARN{background:var(--warn)}
h3.prio{margin:24px 0 4px;font-size:15px}
@media (max-width:1000px){nav.side{display:none}body{padding-left:0}}
.ok{padding:24px;border:1px solid var(--pass);border-radius:8px;color:var(--pass);font-weight:600}
"""


def md_inline(text):
    """`code` -> <code>, rest escaped"""
    return re.sub(r"`([^`]+)`", lambda m: '<code class="i">%s</code>' % m.group(1), esc(text))


def run_label(r):
    d = hist.parse_date(r.get("date"))
    return "%s · %s%s" % (d.strftime("%Y-%m-%d %H:%M") if d else "?", (r.get("commit") or "?")[:7],
                          " + uncommitted changes" if r.get("dirty") else "")


def test_block(suite, t, new=None):
    passed = new.get("%s/%s" % (suite, t["name"])) if new else None
    badge = (' <span class="badge new" title="passed in the run of %s">NEW</span>' % esc(run_label(passed))
             if passed else "")
    out = ['<div class="test"><span class="st %s">%s</span> <span class="name">%s</span> '
           '<span class="meta">(%s)</span>%s' % (t["status"], t["status"], esc(t["name"]), suite, badge)]
    if passed:
        out.append('<div class="meta">passed in the run of %s</div>' % esc(run_label(passed)))
    if t.get("detail"):
        out.append("<pre>%s</pre>" % esc(t["detail"].strip("\n")))
    src = test_source(suite, t["name"])
    if src:
        rel, a, b = src
        out.append('<details><summary>test code — %s:%d</summary>%s</details>'
                   % (esc(rel), a, excerpt(rel, [a], 0, b - a)))
    out.append("</div>")
    return "".join(out)


def detail_refs_html(tests, shown=()):
    """Excerpts for server file:line references in the failure output (e.g. a sanitizer stack),
    skipping lines already shown in the scope."""
    refs = []
    for _, t in tests:
        refs += [r for r in refs_in(t.get("detail", "")) if r not in refs]
    srv = [r for r in refs if not r[0].startswith("tests/") and r not in shown]
    return "".join(excerpt(rel, [ln], 3, 3, "stack frame from the failure output") for rel, ln in srv[:3])


def fix_commits(info, files):
    """Commits between the last failing run and the first passing one, touching the bug's files
    when known (falls back to every commit of the range that changed server code)."""
    a, b = info["last_bad"].get("commit"), info["first_good"].get("commit")
    if not a or not b or a == b:
        return []
    fmt = ["log", "--no-merges", "--format=%h%x09%ad%x09%an%x09%s", "--date=short", "-n", "8", "%s..%s" % (a, b)]
    out = git(*(fmt + ["--"] + files)) if files else ""
    if not out:
        out = git(*(fmt + ["--", "srcs", "inc"]))
    return [line.split("\t", 3) for line in out.splitlines() if line.count("\t") == 3]


def fixed_section(fixed, cur, have_history):
    bugs_of = by_test()
    now = datetime.datetime.now().astimezone()
    groups = {}
    for key, info in fixed.items():
        d = hist.parse_date(info["first_good"].get("date"))
        try:
            if d and (now - d).days > RECENT_DAYS:
                continue
        except TypeError:  # naive date in an old history file
            pass
        suite, name = key.split("/", 1)
        bug = bugs_of.get(name)
        groups.setdefault(bug["id"] if bug else key, (bug, []))[1].append((suite, name, info))

    h = ["<h2>Recently fixed</h2>"]
    if not groups:
        h.append('<p class="meta">%s</p>' % (
            "No test went from failing to passing in the last %d days." % RECENT_DAYS if have_history else
            "No run history yet (<code class=\"i\">.test-history.json</code>): from the next "
            "<code class=\"i\">make test</code> on, tests that start passing are listed here."))
        return "".join(h), 0

    def newest(item):
        return max(i["first_good"].get("date") or "" for _, _, i in item[1][1])

    h.append('<p class="meta">Tests that failed in an earlier <code class="i">make test</code> and pass now '
             '(last %d days, from <code class="i">.test-history.json</code>).</p>' % RECENT_DAYS)
    h.append('<table class="sum fixed"><tr><th>Bug</th><th>Tests now passing</th><th>Fixed in</th>'
             '<th>Commits that touched the code</th></tr>')
    for key, (bug, items) in sorted(groups.items(), key=newest, reverse=True):
        prio = bug["priority"] if bug else "?"
        title = md_inline(bug["title"]) if bug else "<span class=name>%s</span>" % esc(items[0][1])
        if bug:
            still = [t for t in bug["tests"] for k, st in cur["status"].items()
                     if k.split("/", 1)[1] == t and st != "PASS"]
            if still:
                title += '<div class="meta">partly fixed — still failing: %s</div>' % esc(", ".join(still))
        tests = "<br>".join('<span class="st %s">%s</span>→<span class="st PASS">PASS</span> %s'
                            % (i["was"], i["was"], esc(n)) for _, n, i in items)
        info = items[0][2]
        when = "first pass: %s<br><span class=meta>last fail: %s</span>" % (
            esc(run_label(info["first_good"])), esc(run_label(info["last_bad"])))
        files = sorted({s["file"] for s in bug["scope"]}) if bug else []
        commits = fix_commits(info, files)
        if commits:
            ctext = "<br>".join('<code class="i">%s</code> %s <span class=meta>(%s, %s)</span>'
                                % (esc(c[0]), esc(c[3]), esc(c[2]), esc(c[1])) for c in commits)
        elif info["first_good"].get("dirty"):
            ctext = '<span class=meta>uncommitted changes</span>'
        else:
            ctext = '<span class=meta>no commit in between (flaky test?)</span>'
        h.append('<tr><td><span class="badge %s">%s</span>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
                 % (prio, prio, title, tests, when, ctext))
    h.append("</table>")
    return "".join(h), len(groups)


def bug_card(anchor_id, bug, tests, new=None):
    prio = bug["priority"] if bug else "?"
    worst = "FAIL" if any(t["status"] == "FAIL" for _, t in tests) else "WARN"
    title = bug["title"] if bug else tests[0][1]["name"]
    h = ['<article class="card" id="%s"><header><span class="badge %s">%s</span>'
         '<h3>%s</h3> <span class="st %s">%s</span></header><section>'
         % (esc(anchor_id), prio, prio, md_inline(title), worst, worst)]
    h.append("<h4>Failing tests</h4>")
    h += [test_block(s, t, new) for s, t in tests]
    h.append("<h4>Scope of the code that broke</h4>")
    if bug:
        h.append("<p>%s</p>" % md_inline(bug["why"]))
        code, found, shown = scope_html(bug["scope"])
        h.append(code)
        from_output = detail_refs_html(tests, shown)
        if from_output:
            h.append("<details><summary>call stack from the failure output</summary>%s</details>" % from_output)
        if not found:
            h.append('<p class="loc gone">None of the known locations exist any more: the code was '
                     'changed, but the test still fails. Look at the test output and code above.</p>')
        h.append("<h4>Possible fix</h4><p>%s</p><pre>%s</pre>" % (md_inline(bug["fix"]), esc(bug["patch"])))
    else:
        h.append(detail_refs_html(tests) or '<p class="meta">This failure is not in <code class="i">tests/report_bugs.py</code> '
                 'and its output has no source location. Start from the assertion in the test code.</p>')
        h.append('<h4>Possible fix</h4><p class="meta">Unknown bug: compare the expected and actual '
                 'values above with the subject, fix the code, then add an entry for it to '
                 '<code class="i">tests/report_bugs.py</code> so the report can explain it next time.</p>')
    h.append("</section></article>")
    return "".join(h)


PRIO_ID = {"P0": "P0", "P1": "P1", "P2": "P2", "?": "unknown"}

# highlights the side menu entry of the section on screen
JS = """
(function(){
  var links = {};
  document.querySelectorAll('nav.side a[href^="#"]').forEach(function(a){
    (links[a.getAttribute('href').slice(1)] = links[a.getAttribute('href').slice(1)] || []).push(a);
  });
  var targets = Object.keys(links).map(function(id){ return document.getElementById(id); })
                      .filter(Boolean);
  function update(){
    var cur = null, best = -Infinity;   // the section header closest above the top of the screen
    targets.forEach(function(t){
      var top = t.getBoundingClientRect().top;
      if (top < 120 && top > best) { best = top; cur = t; }
    });
    document.querySelectorAll('nav.side a.active').forEach(function(a){ a.classList.remove('active'); });
    if (!cur) return;
    links[cur.id].forEach(function(a){
      a.classList.add('active');
      var d = a.closest('details'); if (d) d.open = true;
      var r = a.getBoundingClientRect(), n = a.closest('nav').getBoundingClientRect();
      if (r.top < n.top || r.bottom > n.bottom) a.scrollIntoView({block: 'nearest'});
    });
  }
  window.addEventListener('scroll', update, {passive: true});
  update();
})();
"""


def plain(text):
    return esc(text.replace("`", ""))


def side_menu(failing, warning, new, nfixed, card_of):
    new_cards = {card_of.get(k) for k in new}

    def bug_links(items):
        out = []
        for k, (b, ts) in items:
            worst = "FAIL" if any(t["status"] == "FAIL" for _, t in ts) else "WARN"
            title = b["title"] if b else ts[0][1]["name"]
            out.append('<a class="bug" href="#%s" title="%s"><i class="dot %s"></i>%s%s</a>'
                       % (esc(k), plain(title), worst, plain(title),
                          '<span class="badge new">NEW</span>' if k in new_cards else ""))
        return "".join(out)

    h = ['<nav class="side"><div class="brand">Zappy test report</div>',
         '<a href="#summary">Summary</a>',
         '<a href="#new-failures">New failures<span class="cnt%s">%d</span></a>' % (" hot" if new else "", len(new)),
         '<a href="#recently-fixed">Recently fixed<span class="cnt">%d</span></a>' % nfixed,
         '<div class="grp"><a href="#failures">Failures<span class="cnt">%d</span></a></div>' % len(failing)]
    for prio in ("P0", "P1", "P2", "?"):
        items = [(k, v) for k, v in failing if (v[0]["priority"] if v[0] else "?") == prio]
        if items:
            h.append('<details open><summary><a href="#prio-%s"><span class="badge %s">%s</span>%s'
                     '<span class="cnt">%d</span></a></summary>%s</details>'
                     % (PRIO_ID[prio], prio, prio, PRIO_TEXT[prio], len(items), bug_links(items)))
    h.append('<div class="grp"><a href="#warnings">Warnings<span class="cnt">%d</span></a></div>' % len(warning))
    if warning:
        h.append('<details><summary>show all</summary>%s</details>' % bug_links(warning))
    h.append("</nav>")
    return "".join(h)


def new_section(new, cur, card_of, bugs_of, have_history):
    h = ['<h2 id="new-failures">New failures</h2>']
    if not new:
        h.append('<p class="meta">%s</p>' % (
            "No test that passed in the previous run fails now." if have_history else
            "No run history yet: new failures are detected from the next <code class=\"i\">make test</code> on."))
        return "".join(h)
    h.append('<p class="meta">Tests that passed in the previous run that executed them and fail now.</p>'
             '<table class="sum"><tr><th>Test</th><th>Now</th><th>Bug</th><th>Last pass</th></tr>')
    for key, run in sorted(new.items()):
        suite, name = key.split("/", 1)
        bug = next((b for b in BUGS if b["id"] == card_of.get(key)), None)   # same bug as its card
        st = cur["status"][key]
        h.append('<tr><td><a href="#%s"><span class="name">%s</span></a> <span class="meta">(%s)</span></td>'
                 '<td><span class="st %s">%s</span></td><td>%s</td><td>%s</td></tr>'
                 % (esc(card_of.get(key, "")), esc(name), suite, st, st,
                    md_inline(bug["title"]) if bug else '<span class="meta">unknown bug</span>',
                    esc(run_label(run))))
    h.append("</table>")
    return "".join(h)


def build(unit, integ, runs):
    results = [("unit", t) for t in unit] + [("integration", t) for t in integ]
    dirty_flag = bool(git("status", "--porcelain", "--untracked-files=no"))
    cur = hist.make_run(results, git("rev-parse", "HEAD"), dirty_flag)
    fixed, new = hist.analyse(runs, cur)
    fixed_html, nfixed = fixed_section(fixed, cur, bool(runs))
    bugs_of = by_test()
    groups = {}  # key -> (bug, [(suite, test)])
    for suite, t in results:
        if t["status"] == "PASS":
            continue
        bug = bug_for(t["name"], t.get("detail", ""))   # the failure message picks the bug
        key = bug["id"] if bug else "unknown-%s-%s" % (suite, t["name"])
        groups.setdefault(key, (bug, []))[1].append((suite, t))

    def sort_key(item):
        key, (bug, tests) = item
        fail = any(t["status"] == "FAIL" for _, t in tests)
        prio = bug["priority"] if bug else "?"
        order = BUGS.index(bug) if bug else 999
        return (0 if fail else 1, PRIO_ORDER[prio], order, key)

    ordered = sorted(groups.items(), key=sort_key)
    failing = [(k, v) for k, v in ordered if any(t["status"] == "FAIL" for _, t in v[1])]
    warning = [(k, v) for k, v in ordered if (k, v) not in failing]

    counts = {}
    for suite, t in results:
        counts.setdefault(suite, {"PASS": 0, "WARN": 0, "FAIL": 0})
        counts[suite][t["status"]] = counts[suite].get(t["status"], 0) + 1
    tot = {s: sum(c.get(s, 0) for c in counts.values()) for s in ("PASS", "WARN", "FAIL")}

    commit = git("log", "-1", "--format=%h %s")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    dirty = " (uncommitted changes)" if dirty_flag else ""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    card_of = {"%s/%s" % (s, t["name"]): k for k, (_, ts) in ordered for s, t in ts}

    h = ['<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width,initial-scale=1">'
         '<title>Zappy test report — %d failing</title><style>%s</style></head><body>' % (tot["FAIL"], CSS)]
    h.append(side_menu(failing, warning, new, nfixed, card_of))
    h.append('<main><h1 id="summary">Zappy test report</h1><div class=meta>%s · %s · %s%s</div>'
             % (esc(now), esc(branch), esc(commit), esc(dirty)))
    h.append('<div class="tiles"><a class="tile fail" href="#failures"><b>%d</b>failing tests</a>'
             '<a class="tile fail" href="#failure-details"><b>%d</b>bugs behind them</a>'
             '<a class="tile warn" href="#warnings"><b>%d</b>warnings</a><div class="tile pass"><b>%d</b>passing</div>'
             '<a class="tile pass" href="#recently-fixed"><b>%d</b>recently fixed</a>'
             '<a class="tile fail" href="#new-failures"><b>%d</b>new failures</a></div>'
             % (tot["FAIL"], len(failing), tot["WARN"], tot["PASS"], nfixed, len(new)))
    h.append('<table class="sum"><tr><th>Suite</th><th>Pass</th><th>Warn</th><th>Fail</th></tr>')
    for suite, c in counts.items():
        h.append("<tr><td>%s</td><td>%d</td><td>%d</td><td>%d</td></tr>" % (suite, c["PASS"], c["WARN"], c["FAIL"]))
    h.append("</table>")

    if failing:
        h.append("<h2 id=failures>Failures</h2><table class=sum><tr><th>Priority</th><th>Bug</th><th>Tests</th></tr>")
        for key, (bug, tests) in failing:
            prio = bug["priority"] if bug else "?"
            title = bug["title"] if bug else tests[0][1]["name"]
            h.append('<tr><td><span class="badge %s">%s</span>%s</td><td><a href="#%s">%s</a></td><td>%s</td></tr>'
                     % (prio, prio, PRIO_TEXT[prio], esc(key), md_inline(title),
                        "<br>".join('<span class="st %s">%s</span> %s' % (t["status"], t["status"][0], esc(t["name"]))
                                    for _, t in tests)))
        h.append("</table>")
    else:
        h.append('<h2 id=failures>Failures</h2><div class="ok">No failing tests.</div>')

    h.append(new_section(new, cur, card_of, bugs_of, bool(runs)))
    h.append('<div id="recently-fixed">%s</div>' % fixed_html)

    if failing:
        h.append("<h2 id=failure-details>Failure details</h2>")
        last_prio = None
        for k, (b, ts) in failing:
            prio = b["priority"] if b else "?"
            if prio != last_prio:
                h.append('<h3 class="prio" id="prio-%s"><span class="badge %s">%s</span>%s</h3>'
                         % (PRIO_ID[prio], prio, prio, PRIO_TEXT[prio]))
                last_prio = prio
            h.append(bug_card(k, b, ts, new))

    h.append("<h2 id=warnings>Warnings</h2>")
    if warning:
        h.append("<p class=meta>Behaviour that differs from the subject or is fragile, "
                 "but does not break a client on its own.</p>")
        h += [bug_card(k, b, ts, new) for k, (b, ts) in warning]
    else:
        h.append('<p class="meta">No warnings.</p>')

    h.append("</main><script>%s</script></body></html>" % JS)
    return "\n".join(h), tot, len(failing), cur, nfixed, len(new)


def link(path):
    """file:// URL of the report, clickable in the terminal (Ctrl+click in Windows Terminal / VS Code).
    Under WSL the URL points to \\\\wsl.localhost\\<distro>\\... so a Windows browser can open it."""
    distro = os.environ.get("WSL_DISTRO_NAME")
    url = "file://wsl.localhost/%s%s" % (distro, path) if distro else "file://" + path
    if sys.stdout.isatty():  # OSC 8 hyperlink; terminals without support just show the text
        return "\033]8;;%s\033\\%s\033]8;;\033\\" % (url, url)
    return url


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--unit", required=True)
    ap.add_argument("--integration", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--strict", action="store_true", help="exit 1 when a test failed")
    a = ap.parse_args()
    runs = hist.load(HISTORY_FILE)
    doc, tot, nbugs, cur, nfixed, nnew = build(load(a.unit, "unit"), load(a.integration, "integration"), runs)
    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(doc)
    hist.save(HISTORY_FILE, runs, cur)
    print("\n%d passed, %d warnings, %d failed (%d bugs), %d recently fixed, %d new failures"
          % (tot["PASS"], tot["WARN"], tot["FAIL"], nbugs, nfixed, nnew))
    print("Report: %s" % link(out))
    return 1 if a.strict and tot["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
