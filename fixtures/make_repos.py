#!/usr/bin/env python3
"""Build the deterministic git fixture the whole suite runs against.

Real history belongs to whoever made it and changes under you. Every test here runs
against repositories built from scratch in a temporary directory, with fixed content,
fixed author, fixed dates and a fixed branch name, so the commit hashes themselves come
out the same on every machine.

The environment is stripped of the user's git config on purpose. A global
`commit.gpgsign = true` or a template hook would otherwise make the fixture depend on the
machine that built it, and then the null control in `scripts/sabotage.py` would fail for
a reason that has nothing to do with any sabotage.

This module imports nothing from `weekback`, so `scripts/check_independent.py` can build
the same input without touching the package it is checking.

    python3 fixtures/make_repos.py <directory>

Written so that each repository is one worked example of a verdict:

    alpha    a merged branch, a stalled branch, a drive-by branch, a live branch,
             and uncommitted changes
    beta     landed on the default branch, with a run log that covers it and recorded
             only a failure
    gamma    landed on the default branch, in a repository no run log knows about
    delta    scaffolded on one day and never returned to
    epsilon  landed and then reverted inside the same week
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

WINDOW_END = "2026-08-14"
WINDOW_DAYS = 7

AUTHOR = ("Fixture Author", "fixture@example.invalid")


def _env(day: str | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": AUTHOR[0],
        "GIT_AUTHOR_EMAIL": AUTHOR[1],
        "GIT_COMMITTER_NAME": AUTHOR[0],
        "GIT_COMMITTER_EMAIL": AUTHOR[1],
        "LC_ALL": "C",
        "TZ": "UTC",
    })
    if day:
        stamp = f"{day}T12:00:00+0000"
        env["GIT_AUTHOR_DATE"] = stamp
        env["GIT_COMMITTER_DATE"] = stamp
    return env


def run(repo: str, *args: str, day: str | None = None) -> str:
    out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                         env=_env(day))
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} in {repo}: {out.stderr.strip()}")
    return out.stdout


def write(repo: str, path: str, body: str, mtime_day: str | None = None) -> None:
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(body)
    if mtime_day:
        stamp = _epoch(mtime_day)
        os.utime(full, (stamp, stamp))


def _epoch(day: str) -> int:
    import datetime as dt
    moment = dt.datetime.fromisoformat(day + "T12:00:00+00:00")
    return int(moment.timestamp())


def commit(repo: str, day: str, subject: str) -> None:
    run(repo, "add", "-A", day=day)
    run(repo, "commit", "-q", "--no-gpg-sign", "-m", subject, day=day)


def new_repo(root: str, name: str) -> str:
    path = os.path.join(root, name)
    os.makedirs(path, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", path], check=True,
                   capture_output=True, env=_env())
    run(path, "config", "user.name", AUTHOR[0])
    run(path, "config", "user.email", AUTHOR[1])
    run(path, "config", "commit.gpgsign", "false")
    return path


def build_alpha(root: str) -> None:
    repo = new_repo(root, "alpha")
    write(repo, "README.md", "# alpha\n")
    write(repo, "src/app.py", "def main():\n    return 1\n")
    commit(repo, "2026-07-01", "initial commit")

    run(repo, "checkout", "-q", "-b", "feature/export")
    write(repo, "src/export.py", "def to_csv(rows):\n    return rows\n")
    commit(repo, "2026-08-09", "add CSV export")
    write(repo, "src/export.py", "def to_csv(rows):\n    if not rows:\n        return []\n"
                                 "    return rows\n")
    commit(repo, "2026-08-10", "export: handle empty rows")

    run(repo, "checkout", "-q", "main")
    run(repo, "merge", "-q", "--no-ff", "--no-gpg-sign", "-m",
        "Merge branch 'feature/export'", "feature/export", day="2026-08-10")

    run(repo, "checkout", "-q", "-b", "feature/retry", "main")
    write(repo, "src/retry.py", "def retry(fn):\n    return fn()\n")
    commit(repo, "2026-08-09", "retry: first pass at a backoff helper")
    write(repo, "src/retry.py", "import time\n\n\ndef retry(fn, tries=3):\n"
                                "    for _ in range(tries):\n        return fn()\n")
    write(repo, "tests/test_retry.py", "def test_retry():\n    assert True\n")
    commit(repo, "2026-08-11", "retry: three attempts with a sleep")

    # Ends exactly on the boundary between still in flight and cold, so that moving the
    # threshold by one day is visible in the fixture and not only in the corpus.
    run(repo, "checkout", "-q", "-b", "feature/audit", "main")
    write(repo, "src/audit.py", "def record(event):\n    pass\n")
    commit(repo, "2026-08-11", "audit: log the events we already have")
    write(repo, "src/audit.py", "def record(event):\n    print(event)\n")
    commit(repo, "2026-08-12", "audit: write them to the log file")

    run(repo, "checkout", "-q", "-b", "spike/websocket", "main")
    write(repo, "src/ws.py", "# does not work yet\n")
    commit(repo, "2026-08-09", "wip: try websockets for the live feed")

    run(repo, "checkout", "-q", "-b", "feature/polish", "main")
    write(repo, "README.md", "# alpha\n\nA small service.\n")
    commit(repo, "2026-08-14", "polish: tighten the readme wording")

    run(repo, "checkout", "-q", "main")
    write(repo, "src/app.py", "def main():\n    return 2  # half changed\n",
          mtime_day="2026-08-13")
    write(repo, "scratch/notes.md", "ideas that went nowhere\n", mtime_day="2026-08-12")
    # Untracked, and last touched long before the window. Present so that the date filter
    # on working tree changes has something to filter, rather than being a line of code
    # the fixture never exercises.
    write(repo, "stale/old-idea.md", "abandoned in June\n", mtime_day="2026-06-01")


def build_beta(root: str) -> None:
    repo = new_repo(root, "beta")
    write(repo, "README.md", "# beta\n")
    commit(repo, "2026-07-02", "initial commit")
    # The day before the window opens. Present so that the date filter on commits has
    # something to filter that the git query itself does not already exclude.
    write(repo, "src/importer.py", "def parse(row):\n    return row\n")
    commit(repo, "2026-08-07", "importer: rename the module")
    write(repo, "src/importer.py", "def parse(row):\n    return row  # dates next\n")
    commit(repo, "2026-08-11", "parse dates in the importer")
    write(repo, "src/importer.py", "def parse(row):\n    return row[1:]\n")
    commit(repo, "2026-08-12", "importer: fix an off by one")


def build_gamma(root: str) -> None:
    repo = new_repo(root, "gamma")
    write(repo, "README.md", "# gamma\n")
    commit(repo, "2026-07-03", "initial commit")
    write(repo, "notes/migration.md", "Steps for the storage migration.\n")
    commit(repo, "2026-08-13", "write up the migration notes")


def build_delta(root: str) -> None:
    repo = new_repo(root, "delta")
    write(repo, "README.md", "# delta\n\nTODO\n")
    write(repo, ".gitignore", "__pycache__/\n")
    commit(repo, "2026-08-09", "scaffold delta")


def build_epsilon(root: str) -> None:
    repo = new_repo(root, "epsilon")
    write(repo, "README.md", "# epsilon\n")
    commit(repo, "2026-07-04", "initial commit")
    write(repo, "src/cache.py", "CACHE = {}\n\n\ndef get(key):\n    return CACHE.get(key)\n")
    commit(repo, "2026-08-10", "add a cache layer")
    os.remove(os.path.join(repo, "src/cache.py"))
    commit(repo, "2026-08-12", 'Revert "add a cache layer"')


RECORDS = [
    {"ts": "2026-07-20T09:14:02", "slug": "beta", "exit_code": 0, "passed": True},
    {"ts": "2026-08-10T11:31:55", "slug": "alpha", "exit_code": 0, "passed": True},
    {"ts": "2026-08-11T16:02:10", "slug": "beta", "exit_code": 1, "passed": False},
    {"ts": "2026-08-12T08:45:00", "slug": "beta", "exit_code": 1, "passed": False},
]

PULL_REQUESTS = [
    {"repo": "alpha", "number": 12, "title": "CSV export", "headRefName": "feature/export",
     "state": "MERGED", "mergedAt": "2026-08-10T13:00:00Z"},
    {"repo": "alpha", "number": 14, "title": "Retry helper", "headRefName": "feature/retry",
     "state": "OPEN", "mergedAt": None},
    {"repo": "alpha", "number": 15, "title": "Websocket spike",
     "headRefName": "spike/websocket", "state": "CLOSED", "mergedAt": None},
]

# Session directory names are encoded the way Claude Code encodes them, with the path
# separators replaced by dashes. These carry no real path on purpose: a fixture that
# embedded the temporary directory would make every fingerprint depend on where the tree
# happened to be copied, which is exactly what the null control exists to catch.
SESSIONS = [
    ("-x-alpha", "2026-08-09T10:00:00Z", "Add CSV export to the report endpoint"),
    ("-x-beta", "2026-08-11T09:30:00Z", "Debug the importer date parser"),
    ("-x-zeta", "2026-08-11T14:05:00Z", "Plan the billing rewrite"),
    ("-x-zeta", "2026-08-13T15:40:00Z", "Sketch the billing data model"),
]


def build(root: str) -> str:
    os.makedirs(root, exist_ok=True)
    repos = os.path.join(root, "repos")
    os.makedirs(repos, exist_ok=True)
    build_alpha(repos)
    build_beta(repos)
    build_gamma(repos)
    build_delta(repos)
    build_epsilon(repos)

    with open(os.path.join(root, "records.jsonl"), "w", encoding="utf-8") as handle:
        for row in RECORDS:
            handle.write(json.dumps(row, sort_keys=True) + "\n")

    with open(os.path.join(root, "prs.json"), "w", encoding="utf-8") as handle:
        json.dump(PULL_REQUESTS, handle, indent=2, sort_keys=True)

    sessions = os.path.join(root, "sessions")
    for index, (folder, stamp, title) in enumerate(SESSIONS):
        target = os.path.join(sessions, folder)
        os.makedirs(target, exist_ok=True)
        rows = [
            {"type": "user", "timestamp": stamp, "sessionId": f"s{index:02d}"},
            {"type": "ai-title", "aiTitle": title, "sessionId": f"s{index:02d}"},
        ]
        with open(os.path.join(target, f"s{index:02d}.jsonl"), "w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, sort_keys=True) + "\n")

    return root


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: make_repos.py <directory>", file=sys.stderr)
        return 2
    build(sys.argv[1])
    print(sys.argv[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
