"""Turn a collection of evidence into a week's review.

Structured output first, prose second. Everything the report says is a field in the
dictionary this builds, so the page, the JSON and the markdown cannot drift apart.
"""

from __future__ import annotations

from .classify import (DONE, IN_FLIGHT, NONE, ORDER, Context, Rules, Verdict, classify,
                       orphan_files)
from .model import Collection, Strand


def _context(collection: Collection, repo, strand: Strand, rules: Rules) -> Context:
    scope = collection.record_scope
    ok = any(r.slug == repo.name and r.ok and collection.window.contains(r.day)
             for r in collection.records)
    with_commits = [s for s in repo.strands if s.commits]
    return Context(
        window=collection.window,
        rules=rules,
        covered=repo.name in scope,
        ok_in_window=ok,
        reverted=repo.reverted,
        lone_strand=len(with_commits) <= 1,
        pull_requests=tuple(p for p in collection.pull_requests if p.repo == repo.name),
    )


def review(collection: Collection, rules: Rules = Rules()) -> dict:
    entries: list[dict] = []
    for repo in collection.repos:
        for strand in repo.strands:
            context = _context(collection, repo, strand, rules)
            verdict: Verdict = classify(strand, context)
            if verdict.name == NONE:
                continue
            entries.append({
                "repo": strand.repo,
                "branch": strand.branch,
                "verdict": verdict.name,
                "reasons": list(verdict.reasons),
                "landed": strand.landed,
                "commits": len(strand.commits),
                "days": list(strand.days_touched),
                "files": list(strand.files),
                "lines": sum(c.insertions + c.deletions for c in strand.commits),
                "subjects": [c.subject for c in strand.commits],
                "uncommitted": [c.path for c in strand.uncommitted],
                "orphan_files": (orphan_files(strand)
                                 if verdict.name not in (DONE, IN_FLIGHT) else []),
            })

    entries.sort(key=lambda e: (ORDER.index(e["verdict"]), e["repo"], e["branch"]))

    active = {e["repo"] for e in entries}
    talked = [
        {"day": s.day, "title": s.title, "repo": s.repo}
        for s in collection.sessions if s.repo not in active
    ]

    counts = {name: sum(1 for e in entries if e["verdict"] == name) for name in ORDER}
    return {
        "window": {"start": collection.window.start, "end": collection.window.end,
                   "days": collection.window.days},
        "criteria": rules.describe(),
        "thresholds": {"active_days": rules.active_days,
                       "sustained_commits": rules.sustained_commits,
                       "sustained_days": rules.sustained_days},
        "counts": counts,
        "totals": {
            "repos_with_activity": len(active),
            "strands": len(entries),
            "commits": sum(e["commits"] for e in entries),
            "lines": sum(e["lines"] for e in entries),
            "files": len({(e["repo"], f) for e in entries for f in e["files"]}),
        },
        "sources": {
            "records": len(collection.records),
            "repos_covered_by_records": len(
                collection.record_scope & {r.name for r in collection.repos}),
            "sessions": len(collection.sessions),
            "pull_requests": len(collection.pull_requests),
            "merged_pull_requests": sum(1 for p in collection.pull_requests if p.merged_day),
        },
        "strands": entries,
        "sessions_without_commits": talked,
        "merges": [{"repo": r.name, "day": day, "branch": branch}
                   for r in collection.repos for day, branch in r.merges],
        "unreadable": list(collection.unreadable),
    }
