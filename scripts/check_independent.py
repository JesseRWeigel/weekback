#!/usr/bin/env python3
"""A second opinion that imports nothing from the package it is checking.

Two things are recomputed here by routes that share no code with `weekback`:

  1. **What happened.** The set of commits in the window is rebuilt with `git rev-list`
     over all branch heads, filtered in this file on `%cI`, and compared against the union
     of the commits the tool attributed to strands. Then every attribution is tested with
     `git merge-base --is-ancestor`: a commit on an unmerged branch must be unreachable
     from the default branch, and a commit on a merged branch must be reachable from both.
     The package answers the merged question with `git branch --merged`, so the two never
     share a mistake.

  2. **What it means.** The four verdicts are reimplemented below from the written
     criteria, and every strand's verdict has to agree. Two implementations of the same
     rules can still be wrong together, so the criteria themselves are stated in the
     report and are somebody's judgement to argue with. What this catches is the rules
     drifting away from what the project says they are.

Independence is proved by walking this file's import graph with `ast`, not by grep, which
a comment satisfies and `importlib.import_module` walks straight past. The probes beside
this script are the control: three that must be rejected, one that must be accepted.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBES = os.path.join(ROOT, "scripts", "probes")
FORBIDDEN = "weekback"
WINDOW = ("2026-08-08", "2026-08-14")
UNIT = "\x1f"

SCAFFOLD = re.compile(r"(?i)^(?:chore(?:\([^)]*\))?:\s*)?"
                      r"(?:initial(?:\s+commit)?|init|first\s+commit|"
                      r"scaffold(?:ing|ed)?(?:\s+[\w.@/-]+)?|"
                      r"project\s+skeleton|add\s+readme|create\s+repository)\s*$")
PROVISIONAL = re.compile(r"(?i)(?:^(?:fixup!|squash!|amend!)|"
                         r"\b(?:wip|tmp|temp|todo|checkpoint|scratch|do not merge|dnm|"
                         r"placeholder|stash)\b)")
REVERT = re.compile(r"""^Revert\s+["'](.+)["']\s*$""")


# ----------------------------------------------------------------- proving independence

def imported_names(path: str) -> set[str]:
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module.split(".")[0])
            if node.level:
                names.add("<relative>")
        elif isinstance(node, ast.Call):
            target = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if target in ("import_module", "__import__"):
                arg = node.args[0] if node.args else None
                names.add(arg.value.split(".")[0]
                          if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                          else "<computed>")
    return names


def prove_independence() -> list[str]:
    problems = []
    reached = imported_names(os.path.abspath(__file__))
    for banned in (FORBIDDEN, "<computed>", "<relative>"):
        if banned in reached:
            problems.append(f"this checker reaches {banned}")
    if not problems:
        print(f"  independent: imports nothing from {FORBIDDEN}")
    probes = sorted(f for f in os.listdir(PROBES) if f.startswith("probe_"))
    if len(probes) < 2:
        return ["fewer than two probes on disk, so the prover was never shown able to "
                "both accept and reject"]
    for name in probes:
        reached = imported_names(os.path.join(PROBES, name))
        rejects = bool({FORBIDDEN, "<computed>", "<relative>"} & reached)
        if rejects != ("clean" not in name):
            problems.append(f"{name}: prover said {'reject' if rejects else 'accept'}")
        else:
            print(f"  {'rejected' if rejects else 'accepted'} as required: {name}")
    return problems


# ----------------------------------------------------------------- reading git directly

def git(repo: str, *args: str) -> str:
    out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                         env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
    return out.stdout


def ancestor(repo: str, child: str, parent: str) -> bool:
    """True when `child` is reachable from `parent`. A different route to merged-ness."""
    return subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", child, parent],
                          capture_output=True).returncode == 0


def in_window(day: str) -> bool:
    return WINDOW[0] <= day <= WINDOW[1]


def branch_heads(repo: str) -> list[str]:
    names = []
    for line in git(repo, "show-ref", "--heads").splitlines():
        if " " in line:
            names.append(line.split(" ", 1)[1].strip()[len("refs/heads/"):])
    return sorted(names)


def head_branch(repo: str) -> str:
    heads = branch_heads(repo)
    for name in ("main", "master", "trunk"):
        if name in heads:
            return name
    return git(repo, "symbolic-ref", "--short", "HEAD").strip() or "main"


def window_commits(repo: str) -> dict[str, tuple[str, str, int]]:
    """Every commit in the window reachable from any branch: sha -> (day, subject, parents)."""
    out = git(repo, "log", "--branches", "--format=%H" + UNIT + "%cI" + UNIT + "%P" + UNIT + "%s")
    found = {}
    for line in out.splitlines():
        parts = line.split(UNIT)
        if len(parts) != 4:
            continue
        sha, stamp, parents, subject = parts
        day = dt.datetime.fromisoformat(stamp).astimezone(dt.timezone.utc).date().isoformat()
        if in_window(day):
            found[sha] = (day, subject, len(parents.split()))
    return found


def dirty_paths(repo: str) -> set[str]:
    paths = set()
    for line in git(repo, "status", "--porcelain", "--untracked-files=all").splitlines():
        if len(line) < 4:
            continue
        name = line[3:].strip().strip('"')
        full = os.path.join(repo, name)
        if not os.path.exists(full):
            continue
        day = dt.datetime.fromtimestamp(os.path.getmtime(full),
                                        dt.timezone.utc).date().isoformat()
        if in_window(day):
            paths.add(name)
    return paths


# ----------------------------------------------------------------- the rules, rewritten

def verdict_for(entry: dict, facts: dict) -> str:
    """The four verdicts, written again from the criteria the report prints."""
    subjects = entry["subjects"]
    days = sorted(set(entry["days"]))
    if not subjects and not entry["uncommitted"]:
        return "none"
    if not subjects:
        return "touched"
    real = [s for s in subjects if not REVERT.match(s)]
    if real and all(s in facts["reverted"] for s in real):
        return "touched"
    if (facts["lone_strand"] and not facts["ok_in_window"]
            and subjects and all(SCAFFOLD.match(s) for s in subjects)):
        return "touched"
    if entry["landed"]:
        if facts["covered"] and facts["ok_in_window"]:
            return "done"
        return "touched" if facts["covered"] else "done"
    last = dt.date.fromisoformat(days[-1])
    age = (dt.date.fromisoformat(WINDOW[1]) - last).days
    if age < 2:
        return "in-flight"
    effort = [s for s in subjects if not PROVISIONAL.search(s)]
    effort_days = {d for d, s in zip(entry["days"], subjects) if not PROVISIONAL.search(s)}
    if len(effort) >= 2 and len(effort_days) >= 2:
        return "stalled"
    return "touched"


def rescore_corpus() -> list[str]:
    """Score the hand-labelled corpus with the rules rewritten here.

    The answers in `fixtures/labelled.json` were written by hand before the code existed.
    If a second implementation of the criteria disagrees with one of them, either the
    criteria are ambiguous or an answer is wrong, and both are worth knowing.
    """
    problems = []
    with open(os.path.join(ROOT, "fixtures", "labelled.json"), encoding="utf-8") as handle:
        blob = json.load(handle)
    for case in blob["cases"]:
        commits = case.get("commits", [])
        entry = {
            "subjects": [subject for _, subject in commits],
            "days": [day for day, _ in commits],
            "landed": case["landed"],
            "uncommitted": case.get("uncommitted", []),
        }
        facts = {
            "covered": case.get("covered", False),
            "ok_in_window": case.get("ok_in_window", False),
            "reverted": set(case.get("reverted", [])),
            "lone_strand": case.get("lone_strand", True),
        }
        mine = verdict_for(entry, facts)
        if mine != case["expect"]:
            problems.append(f"corpus case {case['name']!r}: written answer "
                            f"{case['expect']}, the rules rewritten here say {mine}")
    if not problems:
        print(f"  ok    all {len(blob['cases'])} written answers agree with the rules "
              f"rewritten from the criteria")
    return problems


def recount(root: str, data: dict) -> list[str]:
    problems: list[str] = []
    repos_root = os.path.join(root, "repos")

    records = []
    with open(os.path.join(root, "records.jsonl"), encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                records.append(json.loads(line))
    scope = {r["slug"] for r in records}

    by_repo: dict[str, list[dict]] = {}
    for entry in data["strands"]:
        by_repo.setdefault(entry["repo"], []).append(entry)

    total_seen = 0
    for name in sorted(os.listdir(repos_root)):
        repo = os.path.join(repos_root, name)
        if not os.path.isdir(os.path.join(repo, ".git")):
            continue
        default = head_branch(repo)
        found = window_commits(repo)
        non_merge = {sha for sha, (_, _, parents) in found.items() if parents < 2}
        entries = by_repo.get(name, [])

        reported: set[str] = set()
        for entry in entries:
            if entry["branch"] == "(working tree)":
                if set(entry["uncommitted"]) != dirty_paths(repo):
                    problems.append(f"{name}: uncommitted files disagree, tool said "
                                    f"{sorted(entry['uncommitted'])}, git says "
                                    f"{sorted(dirty_paths(repo))}")
                continue
            branch = entry["branch"]
            if branch not in branch_heads(repo):
                problems.append(f"{name}: reported a branch git does not have: {branch}")
                continue
            landed = branch == default or ancestor(repo, branch, default)
            if landed != entry["landed"]:
                problems.append(f"{name}/{branch}: tool says landed={entry['landed']}, "
                                f"merge-base says {landed}")
            subjects = [s for s in entry["subjects"]]
            matching = [sha for sha, (_, subject, _) in found.items() if subject in subjects]
            for sha in matching:
                reported.add(sha)
                if not ancestor(repo, sha, branch):
                    problems.append(f"{name}/{branch}: {sha[:8]} is not even on that branch")
                on_default = ancestor(repo, sha, default)
                if landed and not on_default:
                    problems.append(f"{name}/{branch}: {sha[:8]} is called landed but is "
                                    f"not reachable from {default}")
                if not landed and on_default:
                    problems.append(f"{name}/{branch}: {sha[:8]} is already on {default}, "
                                    f"so it did not belong to an unmerged branch")
            if len(matching) != entry["commits"]:
                problems.append(f"{name}/{branch}: tool reported {entry['commits']} "
                                f"commits, git matches {len(matching)}")

        missing = non_merge - reported
        if missing:
            subjects = sorted(found[s][1] for s in missing)
            problems.append(f"{name}: {len(missing)} in-window commit(s) reached no "
                            f"strand: {subjects}")
        total_seen += len(non_merge)

        # The verdicts, decided again.
        reverted = {m.group(1) for m in
                    (REVERT.match(subject) for _, subject, _ in found.values()) if m}
        with_commits = [e for e in entries if e["commits"]]
        for entry in entries:
            facts = {
                "covered": name in scope,
                "ok_in_window": any(r["slug"] == name and r.get("passed")
                                    and in_window(r["ts"][:10]) for r in records),
                "reverted": reverted,
                "lone_strand": len(with_commits) <= 1,
            }
            mine = verdict_for(entry, facts)
            if mine != entry["verdict"]:
                problems.append(f"{name}/{entry['branch']}: tool said {entry['verdict']}, "
                                f"the rules rewritten here say {mine}")

    if total_seen != data["totals"]["commits"]:
        problems.append(f"the report claims {data['totals']['commits']} commits, "
                        f"rev-list over all branch heads finds {total_seen}")
    else:
        print(f"  ok    {total_seen} in-window commits, counted again with rev-list")
    return problems


# ----------------------------------------------------------------- driving the tool

def build_fixture(where: str) -> None:
    out = subprocess.run([sys.executable, os.path.join(ROOT, "fixtures", "make_repos.py"),
                          where], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"could not build the fixture: {out.stderr[:300]}")


def run_tool(root: str) -> dict:
    out = subprocess.run(
        [sys.executable, "-m", "weekback", "review", os.path.join(root, "repos"),
         "--end", WINDOW[1], "--days", "7",
         "--records", os.path.join(root, "records.jsonl"),
         "--sessions", os.path.join(root, "sessions"),
         "--pr-json", os.path.join(root, "prs.json"), "--format", "json"],
        capture_output=True, text=True, cwd=ROOT,
        env={**os.environ, "PYTHONPATH": ROOT})
    if out.returncode != 0:
        raise RuntimeError(f"the tool failed: {out.stderr[:400]}")
    return json.loads(out.stdout)


def main() -> int:
    print("independence of this checker")
    problems = prove_independence()
    if problems:
        for message in problems:
            print(f"  FAIL {message}")
        return 1

    problems.extend(rescore_corpus())

    workspace = tempfile.mkdtemp(prefix="weekback-independent-")
    try:
        build_fixture(workspace)
        data = run_tool(workspace)
        print()
        problems.extend(recount(workspace, data))
        if not any("say" in p for p in problems):
            print(f"  ok    all {len(data['strands'])} verdicts agree with the rules "
                  f"rewritten from the criteria")

        # Control: change the world and require the recount to notice. If the numbers
        # above came from anywhere other than these repositories, this stays quiet.
        control = tempfile.mkdtemp(prefix="weekback-control-")
        try:
            build_fixture(control)
            extra = os.path.join(control, "repos", "gamma")
            subprocess.run(["git", "-C", extra, "checkout", "-q", "-b", "spike/idea"],
                           capture_output=True)
            with open(os.path.join(extra, "idea.md"), "w", encoding="utf-8") as handle:
                handle.write("half an idea\n")
            stamp = "2026-08-10T12:00:00+0000"
            subprocess.run(["git", "-C", extra, "add", "-A"], capture_output=True)
            subprocess.run(["git", "-C", extra, "commit", "-q", "--no-gpg-sign",
                            "-m", "spike: an idea nobody finished"],
                           capture_output=True,
                           env={**os.environ, "GIT_AUTHOR_DATE": stamp,
                                "GIT_COMMITTER_DATE": stamp,
                                "GIT_AUTHOR_NAME": "Fixture Author",
                                "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                                "GIT_COMMITTER_NAME": "Fixture Author",
                                "GIT_COMMITTER_EMAIL": "fixture@example.invalid"})
            subprocess.run(["git", "-C", extra, "checkout", "-q", "main"],
                           capture_output=True)
            changed = run_tool(control)
            control_problems = recount(control, changed)
            if changed["totals"]["commits"] <= data["totals"]["commits"]:
                problems.append("control: an extra commit in the fixture did not change "
                                "the totals, so the tool is not reading these repositories")
            elif changed["counts"]["touched"] <= data["counts"]["touched"]:
                problems.append("control: an abandoned branch was added and the touched "
                                "count did not move")
            elif control_problems:
                problems.append("control: the recount disagreed with the tool on a fixture "
                                "that only gained one ordinary abandoned branch")
                problems.extend(f"  {p}" for p in control_problems)
            else:
                print("  ok    control: an extra abandoned branch shows up in both counts")
        finally:
            shutil.rmtree(control, ignore_errors=True)
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    print()
    if problems:
        for message in problems:
            print(f"FAIL {message}")
        print(f"INDEPENDENT CHECK FAILED with {len(problems)} problem(s)")
        return 1
    print("INDEPENDENT CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
