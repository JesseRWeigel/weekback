# weekback

Rebuild the week from what the machine recorded, then say which work finished, which
stalled, and which was opened once and left.

Catalog task: `LIFE-016`. [Example week](https://jesserweigel.github.io/weekback/) ·
[catalog](https://github.com/JesseRWeigel/722-things-to-build)

```bash
python3 -m weekback review ~/code --end 2026-08-14 --days 7 \
  --records runs.jsonl --sessions ~/.claude/projects --pr-json prs.json
python3 -m weekback rules
```

Standard library only. Four primary sources: git commits and branch topology, a run log,
pull requests exported from `gh` beforehand, and coding session titles. Nobody is asked
what they did.

## The distinction is the whole job

Counting commits is easy and useless. The question worth answering is which of them went
anywhere, and the answer has to come out of artefacts. Four verdicts, decided in order:

| verdict | what the evidence has to show |
|---|---|
| `done` | reached the default branch, and where a run log covers the repository it recorded a passing run inside the window |
| `stalled` | unmerged, cold by the last days of the window, with sustained work behind it |
| `touched` | unmerged and cold with little behind it, or landed with nothing corroborating it, or scaffolded and never returned to, or landed and then reverted |
| `in-flight` | unmerged but still moving, so not judged at all |

The thresholds are printed by the tool and by every report it writes: cold at two days,
sustained at two commits over two distinct days, ignoring commits whose own subject says
they are provisional. A run log counts as covering a repository once it has ever recorded
a run for it, so silence from a covered repository is evidence and silence from an unknown
one is not.

Those answers are written down in `fixtures/labelled.json` for 24 hand-written strands,
with a case on each side of every boundary, and the answers were written before the code
existed.

## Findings

**Branch topology said almost nothing about a real week.** Over 131 repositories on the
author's workstation, 20 of the 21 active strands were committed straight to a default
branch. The merged against unmerged test, which is the standard way to separate finished
work from abandoned work, had exactly one strand to speak about. The `stalled` bucket
stayed empty because nothing on that machine lives on a long branch. Where a workflow has
no branches, the run log does all the discriminating and git does none of it.

**One project was refused.** In that same week `vram-oracle` landed 956 lines across five
files on its default branch. Its run log holds five recorded runs and every one exited
nonzero. That single downgrade is the whole value of the tool: the commit history says
shipped and the evidence says otherwise.

**A merged branch has to be given its commits back.** Once a branch merges, every one of
its commits is also reachable from the default branch, and a branch cut afterwards reaches
the merge commit too. Attributing by reachability put somebody else's merge commit on a
one-commit branch. The fix reads `M^2 ^M^1` off the merge commit, which is the only record
of which side the work came from. A fast-forward merge leaves no such record, and those
commits stay attributed to the default branch.

**Two sabotages were no-ops against the first fixture, and both times the fixture was
wrong rather than the check.** The date filter on commits had nothing to filter, because
the git query was already padded to a day either side, so a commit dated the day before
the window went in. Nothing in the fixture sat exactly on the two day cold boundary, so
moving that threshold changed no output at all, and a branch that ends on the boundary
went in too.

**Session directories name a person.** Claude Code encodes the working directory into the
folder name, so a session log for `~/Projects/thing` is a directory whose name contains
the home path. An earlier version guessed the repository from the last dash-separated
segment and produced `com` for `jesseweigel.com` and `Projects` for the root. It now
matches whole repository names with punctuation flattened, and reports `(unmatched)` when
it cannot, because half a directory name presented as a repository is worse than nothing.

## Verifying

```bash
bash scripts/verify.sh
```

Twelve steps. 68 unit tests against git repositories built from scratch in a temp
directory, so nothing depends on anybody's real history. `scripts/sabotage.py` breaks the
package 29 ways under the three-gate rule with a null control, five of them dormant guards
scored the other way round. `scripts/check_independent.py` imports nothing from the
package, proves it by walking its own import graph with `ast`, and decides every verdict a
second time from `git merge-base` and `git rev-list`. Nothing in the suite touches the
network.

## Status

Verified 2026-08-14, exit code 0.

```text
== 1. python and git
   python 3.12.3, standard library only
   PASS
   git version 2.43.0

== 2. unit tests
----------------------------------------------------------------------
Ran 68 tests in 1.742s

OK
   PASS

== 3. the measurement is deterministic
   FINGERPRINT 877a7af8a2944f37c0109918df65865444a3cf545a1c41472570cb29b4562b5f
   PASS

== 4. sabotage suite, three gates and a null control
  caught       a window with no days in it is accepted (dormant guard)

29 of 29 sabotages caught (5 of them scored as dormant code)
SABOTAGE SUITE PASSED
   PASS

== 5. independent recount, by merge-base and rev-list, importing nothing from the package
  ok    14 in-window commits, counted again with rev-list
  ok    all 10 verdicts agree with the rules rewritten from the criteria
  ok    15 in-window commits, counted again with rev-list
  ok    control: an extra abandoned branch shows up in both counts

INDEPENDENT CHECK PASSED
   PASS

== 6. privacy scan with two planted controls
  read 32 of 32 tracked files, both planted controls detected
PRIVACY SCAN PASSED
   PASS

== 7. the published page is not stale
  docs/index.html matches the code (7 KB)
   PASS

== 8. the tool reconstructs a week it has never seen
   {'done': 2, 'in-flight': 1, 'stalled': 2, 'touched': 5} over 14 commits, 0 problem(s)
   PASS

== 9. reading a repository does not modify it
   5 repositories byte for byte unchanged after being read
   PASS

== 10. the read-only allowlist actually refuses a writing subcommand
   refused: 'commit' is not on the read-only allowlist; weekback never writes to a
   PASS

== 11. the README is finished and matches this run
   README claims 68 unit tests and 29 sabotages, 0 problem(s)
   PASS

== 12. verify did not modify the tree it was verifying
   32 tracked files unchanged
   PASS

VERIFY PASSED: weekback, 12 of 12 steps
```

## Unfinished

- **No output from the real run is committed, and none of it is checkable.** The numbers
  in Findings were recorded by hand from one run on one machine. Only the fixture results
  are reproducible.
- **Fast-forward merges are invisible.** They leave no merge commit, so work merged that
  way is reported as having been committed straight to the default branch.
- **A deleted branch loses its identity.** Merged work whose branch was deleted collapses
  into the default branch strand. The merge subject is recorded as corroboration and is
  not used to rebuild the strand.
- **`gh` is never called.** Pull requests come from a file you export yourself. That keeps
  the suite offline, and it means the PR data is as old as the file.
- **Session titles are matched by directory name.** A session run somewhere other than a
  repository root reports `(unmatched)`, and the title is the only thing read from the
  log.
- **One week at a time.** There is no history, no trend, and no way to ask whether the
  same strand has been stalled for a month.
- **The verdicts are rules, not judgement.** A one-commit fix that closed a real bug is
  reported the same way as an abandoned spike, because from the artefacts they look alike.
