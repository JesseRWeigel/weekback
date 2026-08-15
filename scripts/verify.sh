#!/usr/bin/env bash
# The verify command. Its exit code is the result.
#
# Nothing here prints success for a step it did not run. A missing dependency is a FAILURE
# and never a skip, because in a log a week later a skipped check and a passing check look
# exactly the same.
#
# The tree is digested before and after. A verify run that edits the repository can pass on
# a later run for reasons an earlier run created, which is indistinguishable from working.
#
# Nothing here reaches the network. Pull requests are read from a file, so `gh` being slow,
# rate limited or logged out cannot turn this into a check that did not run.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1

STEP=0
FAILED=0

step() {
  STEP=$((STEP + 1))
  printf '\n== %d. %s\n' "$STEP" "$1"
}

check() {
  if [ "$1" -eq 0 ]; then
    printf '   PASS\n'
  else
    printf '   FAIL (exit %d)\n' "$1"
    FAILED=$((FAILED + 1))
  fi
}

digest_tree() {
  "$PY" - <<'EOF'
import hashlib, os, subprocess
out = subprocess.run(["git", "ls-files"], capture_output=True, text=True)
digest = hashlib.sha256()
for name in sorted(out.stdout.split()):
    if os.path.exists(name):
        with open(name, "rb") as handle:
            digest.update(name.encode())
            digest.update(handle.read())
print(digest.hexdigest())
EOF
}

# ---------------------------------------------------------------- interpreter and tools

step "python and git"
PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then
  printf '   FAIL no python3 on PATH. Install python 3.10 or newer; there are no other\n'
  printf '        dependencies and nothing below can run without it.\n'
  exit 1
fi
if ! command -v git >/dev/null 2>&1; then
  printf '   FAIL no git on PATH. Install git; every check below reads git repositories\n'
  printf '        and none of them can be run without it.\n'
  exit 1
fi
"$PY" - <<'EOF'
import sys
if sys.version_info < (3, 10):
    raise SystemExit(f"python {sys.version.split()[0]} is too old, 3.10 or newer is needed")
print(f"   python {sys.version.split()[0]}, standard library only")
EOF
check $?
printf '   %s\n' "$(git --version)"
if [ "$FAILED" -ne 0 ]; then
  printf '\nVERIFY FAILED: the interpreter is unusable, so nothing below could be run honestly.\n'
  exit 1
fi

export PYTHONPATH="$ROOT"
export PYTHONDONTWRITEBYTECODE=1
BEFORE="$(digest_tree)"

# ---------------------------------------------------------------- the checks

step "unit tests"
TESTS_OUT="$("$PY" -m unittest discover -s tests 2>&1)"
TESTS_STATUS=$?
printf '%s\n' "$TESTS_OUT" | tail -4
check "$TESTS_STATUS"
TEST_COUNT="$(printf '%s' "$TESTS_OUT" | sed -n 's/^Ran \([0-9]*\) tests.*/\1/p' | head -1)"

step "the measurement is deterministic"
A="$("$PY" scripts/measure.py | grep '^FINGERPRINT')"
B="$("$PY" scripts/measure.py | grep '^FINGERPRINT')"
if [ -n "$A" ] && [ "$A" = "$B" ]; then
  printf '   %s\n' "$A"
  check 0
else
  printf '   two runs disagreed:\n     %s\n     %s\n' "$A" "$B"
  check 1
fi

step "sabotage suite, three gates and a null control"
SAB_OUT="$("$PY" scripts/sabotage.py 2>&1)"
SAB_STATUS=$?
printf '%s\n' "$SAB_OUT" | tail -4
check "$SAB_STATUS"
SAB_COUNT="$(printf '%s' "$SAB_OUT" | sed -n 's/^\([0-9]*\) of [0-9]* sabotages caught.*/\1/p' | head -1)"

step "independent recount, by merge-base and rev-list, importing nothing from the package"
"$PY" scripts/check_independent.py 2>&1 | tail -6
check "${PIPESTATUS[0]}"

step "privacy scan with two planted controls"
"$PY" scripts/privacy_scan.py
check $?

step "the published page is not stale"
"$PY" scripts/build_docs.py --check
check $?

step "the tool reconstructs a week it has never seen"
PACK="$(mktemp -d)"
"$PY" fixtures/make_repos.py "$PACK" >/dev/null 2>&1 &&
"$PY" -m weekback review "$PACK/repos" --end 2026-08-14 --days 7 \
  --records "$PACK/records.jsonl" --sessions "$PACK/sessions" \
  --pr-json "$PACK/prs.json" --format json > "$PACK/out.json" 2>/dev/null
RUN_STATUS=$?
"$PY" - "$PACK" <<'EOF'
import json, os, sys

pack = sys.argv[1]
with open(os.path.join(pack, "out.json"), encoding="utf-8") as handle:
    data = json.load(handle)

# Written down here, and not read out of the output.
want = {
    ("alpha", "feature/export"): "done",
    ("alpha", "feature/audit"): "stalled",
    ("alpha", "feature/retry"): "stalled",
    ("alpha", "spike/websocket"): "touched",
    ("alpha", "feature/polish"): "in-flight",
    ("alpha", "(working tree)"): "touched",
    ("beta", "main"): "touched",
    ("gamma", "main"): "done",
    ("delta", "main"): "touched",
    ("epsilon", "main"): "touched",
}
got = {(e["repo"], e["branch"]): e["verdict"] for e in data["strands"]}
problems = [f"{r}/{b}: wanted {v}, got {got.get((r, b), 'nothing')}"
            for (r, b), v in want.items() if got.get((r, b)) != v]
extra = sorted(set(got) - set(want))
if extra:
    problems.append(f"unexpected strands reported: {extra}")
if data["totals"]["commits"] != 14:
    problems.append(f"{data['totals']['commits']} commits, expected 14")
if len(data["sessions_without_commits"]) != 2:
    problems.append("the sessions with nothing behind them were not separated out")
blob = json.dumps(data)
for leak in ("/home/", "/tmp/", pack):
    if leak in blob:
        problems.append(f"an absolute path reached the output: {leak}")
print(f"   {data['counts']} over {data['totals']['commits']} commits, "
      f"{len(problems)} problem(s)")
sys.exit(1 if problems else 0)
EOF
CHECK_STATUS=$?
if [ "$RUN_STATUS" -ne 0 ]; then check "$RUN_STATUS"; else check "$CHECK_STATUS"; fi

step "reading a repository does not modify it"
"$PY" - "$PACK" <<'EOF'
import os, subprocess, sys

pack = sys.argv[1]
repos = os.path.join(pack, "repos")


def snapshot():
    state = {}
    for name in sorted(os.listdir(repos)):
        path = os.path.join(repos, name)
        parts = []
        for args in (["rev-parse", "--all"], ["status", "--porcelain", "-uall"],
                     ["for-each-ref"]):
            parts.append(subprocess.run(["git", "-C", path, *args],
                                        capture_output=True, text=True).stdout)
        for root, _, files in os.walk(os.path.join(path, ".git")):
            for name_ in sorted(files):
                full = os.path.join(root, name_)
                rel = os.path.relpath(full, path)
                if rel.startswith(".git/index"):
                    continue
                try:
                    parts.append(f"{rel}:{os.path.getsize(full)}")
                except OSError:
                    pass
        state[name] = "\n".join(parts)
    return state


before = snapshot()
run = subprocess.run([sys.executable, "-m", "weekback", "review", repos,
                      "--end", "2026-08-14"], capture_output=True, text=True)
if run.returncode != 0:
    print(f"   the review failed: {run.stderr[:200]}")
    sys.exit(1)
after = snapshot()
changed = [name for name in before if before[name] != after[name]]
if changed:
    print(f"   weekback changed the repositories it read: {changed}")
    sys.exit(1)
print(f"   {len(before)} repositories byte for byte unchanged after being read")
EOF
check $?
rm -rf "$PACK"

step "the read-only allowlist actually refuses a writing subcommand"
"$PY" - <<'EOF'
import sys, tempfile

from weekback.gitio import UnsafeGitCommand, git

try:
    git(tempfile.mkdtemp(), "commit", "-m", "no")
except UnsafeGitCommand as exc:
    print(f"   refused: {str(exc)[:70]}")
    sys.exit(0)
print("   a writing git subcommand was allowed through")
sys.exit(1)
EOF
check $?

step "the README is finished and matches this run"
"$PY" - "$TEST_COUNT" "$SAB_COUNT" <<'EOF'
import re, sys

tests, sabotages = sys.argv[1], sys.argv[2]
with open("README.md", encoding="utf-8") as handle:
    text = handle.read()

# Fenced blocks hold the pasted transcript of this very script, so a scaffold-marker
# search would otherwise match its own output.
prose = re.sub(r"```.*?```", "", text, flags=re.S)

problems = []
for marker in ("TODO", "NOT YET VERIFIED", "replace with a real description",
               "Everything."):
    if marker in prose:
        problems.append(f"the README still carries the scaffold marker {marker!r}")
if "## Status" not in text:
    problems.append("the README has no Status section")
if "VERIFY PASSED" not in text:
    problems.append("the Status section does not contain a passing verify transcript")
if "## Unfinished" not in text:
    problems.append("the README does not say what is unfinished")
if tests and f"{tests} unit tests" not in text:
    problems.append(f"the README does not claim {tests} unit tests, which is what just ran")
if sabotages and f"{sabotages} sabotages" not in text:
    problems.append(f"the README does not claim {sabotages} sabotages, which is what "
                    f"just ran")
if re.search(r"/home/[a-z]", text):
    problems.append("the README contains a home directory path")
for message in problems:
    print(f"   {message}")
print(f"   README claims {tests} unit tests and {sabotages} sabotages, "
      f"{len(problems)} problem(s)")
sys.exit(1 if problems else 0)
EOF
check $?

# ---------------------------------------------------------------- the tree must be unchanged

step "verify did not modify the tree it was verifying"
AFTER="$(digest_tree)"
if [ "$BEFORE" = "$AFTER" ]; then
  printf '   %s tracked files unchanged\n' "$(git ls-files | wc -l)"
  check 0
else
  printf '   the tree changed during verification\n     before %s\n     after  %s\n' \
    "$BEFORE" "$AFTER"
  check 1
fi

# ---------------------------------------------------------------- result

printf '\n'
if [ "$FAILED" -eq 0 ]; then
  printf 'VERIFY PASSED: weekback, %d of %d steps\n' "$STEP" "$STEP"
  exit 0
fi
printf 'VERIFY FAILED: %d of %d steps failed\n' "$FAILED" "$STEP"
exit 1
