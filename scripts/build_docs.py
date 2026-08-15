#!/usr/bin/env python3
"""Generate docs/index.html from a real run over the git fixture.

Every number on the page comes from building the fixture repositories and reviewing them,
so the page cannot drift away from the code. `--check` rebuilds and fails if what is on
disk differs, which is what `scripts/verify.sh` uses.
"""

from __future__ import annotations

import html
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "fixtures"))

import make_repos  # noqa: E402

from weekback.classify import Rules  # noqa: E402
from weekback.collect import collect  # noqa: E402
from weekback.corpus import load  # noqa: E402
from weekback.model import Window  # noqa: E402
from weekback.review import review  # noqa: E402

WINDOW = Window("2026-08-08", "2026-08-14")

STYLE = """
:root{color-scheme:light dark;--bg:#fbfaf8;--fg:#1a1b1d;--muted:#5d626a;--line:#e3e4e7;
  --card:#fff;--done:#2f7a4f;--stalled:#9a6b12;--touched:#a5453a;--flight:#41608f}
@media (prefers-color-scheme:dark){:root{--bg:#131416;--fg:#e9e7e3;--muted:#8f959d;
  --line:#26292d;--card:#191b1e;--done:#6ec38f;--stalled:#d4a441;--touched:#e08a7e;
  --flight:#89a9d8}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
  font:16px/1.6 ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:52rem;margin:0 auto;padding:3rem 1.25rem 4rem}
h1{font-size:clamp(1.9rem,5vw,2.5rem);margin:0 0 .4rem;letter-spacing:-.03em}
h2{font-size:1.1rem;margin:2.4rem 0 .7rem;padding-bottom:.35rem;
  border-bottom:1px solid var(--line)}
p{color:var(--muted);max-width:40rem}
.lede{color:var(--fg);font-size:1.05rem}
table{width:100%;border-collapse:collapse;font-size:.87rem}
.scroll{overflow-x:auto}
th,td{text-align:left;padding:.4rem .6rem;border-bottom:1px solid var(--line);
  vertical-align:top}
th{color:var(--muted);font-weight:600}
td.num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
.v{font-weight:600;white-space:nowrap}
.done{color:var(--done)}.stalled{color:var(--stalled)}.touched{color:var(--touched)}
.in-flight{color:var(--flight)}
ul{color:var(--muted);max-width:40rem;padding-left:1.1rem}
li{margin:.3rem 0}
pre{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:.9rem;
  overflow-x:auto;font-size:.82rem;line-height:1.5}
code{background:var(--card);border:1px solid var(--line);border-radius:3px;
  padding:.08rem .3rem;font-size:.85em}
footer{margin-top:3rem;color:var(--muted);font-size:.85rem}
a{color:inherit}
"""


def esc(text: str) -> str:
    return html.escape(str(text), quote=False)


def build_page() -> str:
    workspace = tempfile.mkdtemp(prefix="weekback-docs-")
    try:
        make_repos.build(workspace)
        collection = collect(
            [os.path.join(workspace, "repos")], WINDOW,
            records_path=os.path.join(workspace, "records.jsonl"),
            sessions_root=os.path.join(workspace, "sessions"),
            pr_path=os.path.join(workspace, "prs.json"))
        data = review(collection, Rules())
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    with open(os.path.join(ROOT, "fixtures", "real_run.json"), encoding="utf-8") as handle:
        real = json.load(handle)
    _, cases = load()

    rows = "".join(
        f"<tr><td class=\"v {esc(e['verdict'])}\">{esc(e['verdict'])}</td>"
        f"<td>{esc(e['repo'])} / {esc(e['branch'])}</td>"
        f"<td class=\"num\">{e['commits']}</td>"
        f"<td class=\"num\">{len(e['days'])}</td>"
        f"<td>{esc(e['reasons'][-1])}</td></tr>"
        for e in data["strands"]
    )

    counts = data["counts"]
    totals = data["totals"]
    criteria = "".join(f"<li>{esc(line)}</li>" for line in data["criteria"])
    findings = "".join(f"<li>{esc(line)}</li>" for line in real["findings"])

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>weekback</title>
<meta name="description" content="Reconstruct the week from git, run logs, pull requests
and session titles, and say honestly what finished.">
<style>{STYLE}</style></head><body><main>

<h1>weekback</h1>
<p class="lede">Every Friday, rebuild the week from what the machine recorded rather than
from what anybody remembers. Then say which work finished, which stalled, and which was
opened once and left.</p>

<h2>The distinction is the whole job</h2>
<p>Counting commits is easy and useless. The useful question is which of them went
anywhere, and the honest answer has to come out of artefacts: whether a branch reached the
default branch, whether anything recorded the result being run, whether the last commit
was three days ago or this morning, whether a file was touched once and never again.</p>

<h2>A week, reconstructed</h2>
<p>Below is the review of {totals['commits']} commits across
{totals['repos_with_activity']} repositories, built from the fixture in this repository.
{counts['done']} done, {counts['stalled']} stalled, {counts['touched']} touched and never
finished, {counts['in-flight']} still moving.</p>
<div class="scroll"><table>
<thead><tr><th>verdict</th><th>strand</th><th>commits</th><th>days</th>
<th>the evidence that decided it</th></tr></thead>
<tbody>{rows}</tbody></table></div>

<h2>The criteria</h2>
<ul>{criteria}</ul>
<p>They are checked against {len(cases)} hand-written cases whose answers were written
down before the code existed, and against a git fixture built from scratch on every run.
<code>scripts/check_independent.py</code> decides all of them a second time, from
<code>git merge-base</code> and <code>git rev-list</code>, sharing no code with the
package.</p>

<h2>What one real week looked like</h2>
<p>Run on {esc(real['ran_on'])} over {real['repositories_scanned']} repositories,
{real['repositories_with_activity']} of which moved, {real['commits']} commits.</p>
<ul>{findings}</ul>
<p>None of that output is committed here. It names somebody's private directories, and a
tool for reading them has no business publishing them.</p>

<h2>Using it</h2>
<pre><code>python3 -m weekback review ~/code --end 2026-08-14 --days 7 \\
  --records runs.jsonl --sessions ~/.claude/projects --pr-json prs.json</code></pre>
<p>Standard library only. It reads git through a read-only allowlist and never writes to a
repository it is looking at. Pull requests come from a file you export with
<code>gh</code> beforehand, so nothing here touches the network.</p>

<footer><a href="https://github.com/JesseRWeigel/weekback">weekback</a> is MIT licensed.
Generated from the fixture by <code>scripts/build_docs.py</code>; the build fails if this
page drifts from the code.</footer>
</main></body></html>
"""


def main() -> int:
    path = os.path.join(ROOT, "docs", "index.html")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    page = build_page()
    previous = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    if "--check" in sys.argv:
        if previous is None:
            print("  FAIL docs/index.html does not exist")
            return 1
        if previous != page:
            print("  FAIL docs/index.html is stale, rerun scripts/build_docs.py")
            return 1
        print(f"  docs/index.html matches the code ({len(page) // 1024} KB)")
        return 0
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(page)
    print(f"wrote docs/index.html ({len(page) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
