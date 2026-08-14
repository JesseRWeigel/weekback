#!/usr/bin/env python3
"""Deterministic fingerprint of what weekback sees and decides. Measurements, never verdicts.

Prints the collector's raw view of the git fixture, the verdict for every strand, the
verdict for every case in the labelled corpus, and a digest of the rendered report. No
absolute path appears anywhere in the output: the fixture is built in a temporary
directory that differs on every run, and a fingerprint that moved with it would make
gate 2 of `scripts/sabotage.py` pass for free.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "fixtures"))

import make_repos  # noqa: E402

from weekback.classify import Rules, classify  # noqa: E402
from weekback.collect import collect  # noqa: E402
from weekback.corpus import load  # noqa: E402
from weekback.model import Window  # noqa: E402
from weekback.report import render  # noqa: E402
from weekback.review import review  # noqa: E402

WINDOW = Window("2026-08-08", "2026-08-14")


def main() -> int:
    workspace = tempfile.mkdtemp(prefix="weekback-measure-")
    try:
        make_repos.build(workspace)
        collection = collect(
            [os.path.join(workspace, "repos")], WINDOW,
            records_path=os.path.join(workspace, "records.jsonl"),
            sessions_root=os.path.join(workspace, "sessions"),
            pr_path=os.path.join(workspace, "prs.json"))

        lines = ["=== collection"]
        for repo in collection.repos:
            lines.append(f"  repo {repo.name} default={repo.default_branch} "
                         f"merges={list(repo.merges)} reverted={sorted(repo.reverted)}")
            for strand in repo.strands:
                lines.append(f"    strand {strand.branch} landed={strand.landed} "
                             f"default={strand.is_default} merged_day={strand.merged_day} "
                             f"commits={len(strand.commits)} "
                             f"uncommitted={[c.path for c in strand.uncommitted]}")
                for commit in strand.commits:
                    lines.append(f"      {commit.sha[:10]} {commit.day} "
                                 f"+{commit.insertions}-{commit.deletions} "
                                 f"{list(commit.files)} {commit.subject}")
        lines.append(f"  records={len(collection.records)} "
                     f"scope={sorted(collection.record_scope)}")
        for session in collection.sessions:
            lines.append(f"  session {session.day} {session.repo} {session.title}")
        for pull in collection.pull_requests:
            lines.append(f"  pull {pull.repo} #{pull.number} {pull.branch} {pull.state} "
                         f"{pull.merged_day}")
        lines.append(f"  unreadable={collection.unreadable}")

        data = review(collection, Rules())
        lines.append("=== verdicts")
        for entry in data["strands"]:
            lines.append(f"  {entry['verdict']:9} {entry['repo']}/{entry['branch']} "
                         f"commits={entry['commits']} days={entry['days']} "
                         f"lines={entry['lines']} orphans={entry['orphan_files']}")
            for reason in entry["reasons"]:
                lines.append(f"      because {reason}")
        lines.append(f"  counts={data['counts']} totals={data['totals']} "
                     f"sources={data['sources']}")
        for item in data["sessions_without_commits"]:
            lines.append(f"  talked {item['day']} {item['repo']} {item['title']}")

        lines.append("=== corpus")
        _, cases = load()
        agree = 0
        for name, strand, context, expect, _ in cases:
            got = classify(strand, context).name
            agree += 1 if got == expect else 0
            lines.append(f"  got={got:9} want={expect:9} {name}")
        lines.append(f"  cases={len(cases)} matching_the_written_answer={agree}")

        lines.append("=== report")
        text = render(data)
        lines.append(f"  chars={len(text)} lines={len(text.splitlines())} "
                     f"sha={hashlib.sha256(text.encode()).hexdigest()[:16]}")

        body = "\n".join(lines)
        if workspace in body:
            print("REFUSING to print a fingerprint that contains the working directory")
            return 1
        print(body)
        print(f"\nFINGERPRINT {hashlib.sha256(body.encode()).hexdigest()}")
        print(f"LINES {len(lines)}")
        return 0
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
