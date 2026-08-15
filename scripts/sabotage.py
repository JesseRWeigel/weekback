#!/usr/bin/env python3
"""Break the package on purpose and require the tests to notice.

A green suite proves nothing by itself. It has to be shown failing against a tree that is
genuinely wrong, or "all passed" only ever meant "nothing ran".

Three gates, and a sabotage scores only if it clears all three.

  1. It APPLIES. The edit changed the file. A patch whose target string has drifted does
     nothing at all, and a suite passing against an untouched tree looks exactly like a
     suite that caught something.
  2. It MOVES THE MEASUREMENT. `scripts/measure.py` prints a different fingerprint. A
     change that alters no output is a refactor, and demanding the tests catch it is
     demanding they hold an opinion about style.
  3. Only then, it is CAUGHT. The unit suite fails.

Guard code inverts gate 2. Disabling a check that nothing currently trips changes no
output, so for those the requirement is the opposite and stricter: the fingerprint stays
identical and the suite fails anyway. A guard whose removal moves the output was never
dormant, and is rerun as a plain attack instead.

The null control runs first. An unmodified copy of the tree, in a directory with a
different name and a different path length, must fingerprint identically. If it does not,
the measurement is tracking where the code lives rather than what it does, gate 2 is free
for every sabotage below, and the whole run is void.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {".git", ".venv", "__pycache__", "docs", "out"}

# (name, file, find, replace, dormant)
SABOTAGES = [
    # ---------------------------------------------------------------- reading the repos
    ("a merged branch loses the commits it introduced", "weekback/collect.py",
     '    out = git(path, "rev-list", merge.parents[1], "--not", merge.parents[0], check=False)\n'
     '    return [line.strip() for line in out.splitlines() if line.strip()]',
     "    return []", False),
    ("untracked directories are not expanded to files", "weekback/collect.py",
     '    out = git(path, "status", "--porcelain", "--untracked-files=all", check=False)',
     '    out = git(path, "status", "--porcelain", check=False)', False),
    ("commits outside the window are kept", "weekback/collect.py",
     "        if not window.contains(day):\n            continue",
     "        pass", False),
    ("a merge commit is treated as ordinary work", "weekback/collect.py",
     "is_merge=len(parent_list) > 1,", "is_merge=False,", False),
    ("working tree changes are not filtered by date", "weekback/collect.py",
     "        if window.contains(day):\n            changes.append(change)",
     "        changes.append(change)", False),
    ("branches merged into the default branch are not recognised", "weekback/collect.py",
     '    out = git(path, "branch", "--merged", default, "--format=%(refname:short)", check=False)',
     '    out = ""', False),
    ("a failing run is read as a passing one", "weekback/collect.py",
     '            ok = bool(row.get("passed")) or row.get("exit_code") == 0',
     "            ok = True", False),
    ("an unmatched session directory is reported by its path", "weekback/collect.py",
     '    return best or "(unmatched)"', "    return best or encoded", False),

    # ---------------------------------------------------------------- the criteria
    ("the last active day counts as cold", "weekback/classify.py",
     "    if age < rules.active_days:", "    if age <= rules.active_days:", False),
    ("one day of work counts as sustained", "weekback/classify.py",
     "    return len(real) >= rules.sustained_commits and len(days) >= rules.sustained_days",
     "    return len(real) >= rules.sustained_commits and len(days) >= 1", False),
    ("commits that call themselves unfinished count as effort", "weekback/classify.py",
     "    return [c for c in strand.commits if not c.is_merge and not is_provisional(c.subject)]",
     "    return [c for c in strand.commits if not c.is_merge]", False),
    ("one revert marks a whole strand undone", "weekback/classify.py",
     "    return all(c.subject in reverted for c in real)",
     "    return any(c.subject in reverted for c in real)", False),
    ("a scaffold commit is judged without looking at the rest of the repo",
     "weekback/classify.py",
     "    if (context.lone_strand and not context.ok_in_window\n"
     "            and all(is_scaffold(c.subject) for c in strand.commits)):",
     "    if all(is_scaffold(c.subject) for c in strand.commits):", False),
    ("a scaffold commit is not recognised as one", "weekback/classify.py",
     '    r"scaffold(?:ing|ed)?(?:\\s+[\\w.@/-]+)?|"', '    r"(?!x)x|"', False),
    ("no commit is ever recognised as provisional", "weekback/classify.py",
     '    r"(?i)(?:^(?:fixup!|squash!|amend!)|\\b(?:wip|tmp|temp|todo|checkpoint|scratch|"',
     '    r"(?i)(?:^(?!x)x|\\b(?:zzzz|tmp|temp|todo|checkpoint|scratch|"', False),
    ("landing on the default branch is enough on its own", "weekback/classify.py",
     "        if context.covered:\n            return Verdict(TOUCHED, tuple(reasons + [",
     "        if False:\n            return Verdict(TOUCHED, tuple(reasons + [", False),
    ("uncommitted work is dropped instead of reported", "weekback/classify.py",
     "        return Verdict(TOUCHED, tuple(reasons + [\n"
     '            f"never committed anywhere: {paths}"]))',
     "        return Verdict(NONE, ())", False),

    # ---------------------------------------------------------------- assembling the week
    ("a passing run from any week counts for this one", "weekback/review.py",
     "    ok = any(r.slug == repo.name and r.ok and collection.window.contains(r.day)\n"
     "             for r in collection.records)",
     "    ok = any(r.slug == repo.name and r.ok for r in collection.records)", False),
    ("the run log is treated as covering nothing", "weekback/review.py",
     "        covered=repo.name in scope,", "        covered=False,", False),
    ("a repository is never seen as having a single strand", "weekback/review.py",
     "        lone_strand=len(with_commits) <= 1,", "        lone_strand=False,", False),
    ("files touched once and never again are not reported", "weekback/review.py",
     '                "orphan_files": (orphan_files(strand)\n'
     '                                 if verdict.name not in (DONE, IN_FLIGHT) else []),',
     '                "orphan_files": [],', False),
    ("sessions are not checked against the repositories that moved", "weekback/review.py",
     "        for s in collection.sessions if s.repo not in active",
     "        for s in collection.sessions", False),

    # ---------------------------------------------------------------- the report itself
    ("the report drops the section about unfinished work", "weekback/report.py",
     '    (TOUCHED, "Touched, never finished", "Opened and left. This is the section the week "\n'
     '                                        "usually forgets."),',
     "", False),
    ("the report no longer states the criteria it applied", "weekback/report.py",
     '    out.append("## How this was decided")\n    out.append("")\n'
     '    for line in data["criteria"]:\n        out.append(f"- {line}")',
     '    out.append("## How this was decided")\n    out.append("")', False),

    # ---------------------------------------------------------------- dormant guards
    ("the read-only allowlist on git is disarmed", "weekback/gitio.py",
     "    if subcommand not in READ_ONLY:", "    if False:", True),
    ("scanning something that is not a repository is silently allowed",
     "weekback/collect.py",
     "    if not is_repo(path):", "    if False:", True),
    ("the same commit may be counted twice in one strand", "weekback/collect.py",
     "    seen: set[str] = set()\n    for commit in commits:\n"
     "        if commit.sha in seen:\n"
     '            raise ValueError(f"{label}: commit {commit.sha[:8]} attributed twice")\n'
     "        seen.add(commit.sha)",
     "    return", True),
    ("a root that does not exist is not an error", "weekback/collect.py",
     "        if not os.path.isdir(root):", "        if False:", True),
    ("a window with no days in it is accepted", "weekback/model.py",
     "        if days < 1:", "        if False:", True),
]


def copy_tree(destination: str) -> None:
    os.makedirs(destination, exist_ok=True)
    for name in os.listdir(ROOT):
        if name in SKIP:
            continue
        source = os.path.join(ROOT, name)
        target = os.path.join(destination, name)
        if os.path.isdir(source):
            shutil.copytree(source, target, ignore=shutil.ignore_patterns(*SKIP))
        else:
            shutil.copy2(source, target)


def run(tree: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *args], cwd=tree, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": tree, "PYTHONDONTWRITEBYTECODE": "1"},
    )


def fingerprint(tree: str) -> str | None:
    out = run(tree, ["scripts/measure.py"])
    for line in out.stdout.splitlines():
        if line.startswith("FINGERPRINT "):
            return line.split(" ", 1)[1].strip()
    return None


def tests_pass(tree: str) -> bool:
    return run(tree, ["-m", "unittest", "discover", "-s", "tests"]).returncode == 0


def main() -> int:
    workspace = tempfile.mkdtemp(prefix="weekback-sabotage-")

    baseline_tree = os.path.join(workspace, "baseline")
    copy_tree(baseline_tree)
    baseline = fingerprint(baseline_tree)
    if baseline is None:
        print("FAIL the baseline tree produced no fingerprint at all")
        return 1

    control_tree = os.path.join(workspace, "a-directory-with-quite-another-name")
    copy_tree(control_tree)
    control = fingerprint(control_tree)
    if control != baseline:
        print("FAIL null control: an unmodified copy fingerprinted differently.")
        print(f"     baseline {baseline}\n     control  {control}")
        print("     The measurement tracks the working directory, so gate 2 is free for")
        print("     every sabotage below and this run proves nothing. Not scoring it.")
        return 1
    print(f"null control: an unmodified copy fingerprints identically ({baseline[:16]})")

    if not tests_pass(baseline_tree):
        print("FAIL the suite does not pass on an unsabotaged tree, so a failure below "
              "would mean nothing")
        return 1
    print("baseline: the suite passes before anything is broken\n")

    caught = 0
    failures: list[str] = []
    for index, (name, relative, find, replace, dormant) in enumerate(SABOTAGES):
        tree = os.path.join(workspace, f"s{index:02d}")
        copy_tree(tree)
        path = os.path.join(tree, relative)
        with open(path, encoding="utf-8") as handle:
            original = handle.read()
        if find not in original:
            failures.append(f"{name}: DID NOT APPLY, the target text is not in {relative}")
            print(f"  gate 1 FAIL  {name}")
            continue
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(original.replace(find, replace, 1))

        moved = fingerprint(tree)
        if dormant:
            if moved != baseline:
                failures.append(
                    f"{name}: expected a dormant guard, but the output moved. It was doing "
                    f"something visible, so it is not dormant and should be rerun as a "
                    f"plain attack.")
                print(f"  gate 2 FAIL  {name} (a dormant guard changed the output)")
                continue
        else:
            if moved is None:
                failures.append(f"{name}: the tree stopped producing a fingerprint at all")
                print(f"  gate 2 FAIL  {name} (no output to compare)")
                continue
            if moved == baseline:
                failures.append(
                    f"{name}: APPLIED but changed nothing measurable, so the fixture never "
                    f"exercises this code and requiring the tests to catch it would be "
                    f"requiring an opinion about style")
                print(f"  gate 2 FAIL  {name} (output unchanged)")
                continue

        if tests_pass(tree):
            failures.append(f"{name}: NOT CAUGHT, the suite passed on a broken tree")
            print(f"  gate 3 FAIL  {name}")
            continue

        caught += 1
        print(f"  caught       {name} ({'dormant guard' if dormant else 'output moved'})")

    print()
    total = len(SABOTAGES)
    dormant_count = sum(1 for s in SABOTAGES if s[4])
    print(f"{caught} of {total} sabotages caught "
          f"({dormant_count} of them scored as dormant code)")
    for message in failures:
        print(f"  FAIL {message}")
    if failures:
        print("SABOTAGE SUITE FAILED")
        return 1
    print("SABOTAGE SUITE PASSED")
    shutil.rmtree(workspace, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
