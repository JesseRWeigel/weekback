"""Decide, from evidence only, whether a strand of work finished.

The whole point of this project is the difference between finished and touched. That
difference has to come out of the artefacts, because the alternative is asking the person
who did the work, and people round their week up.

Four verdicts:

  done       the work reached the default branch, and where a run log covers the repo it
             also recorded a successful run inside the window
  stalled    unmerged, cold by the end of the window, and there was real effort behind it
  touched    unmerged and cold with little behind it, or landed with nothing corroborating
             it, or scaffolded and never returned to, or landed and then reverted
  in-flight  unmerged but still warm on the last days of the window, so not yet judged

Rules run in order and the first one that fires wins. Each records the evidence it used.
The thresholds live in `Rules` so the report can print the criteria it applied, and so
that changing one is a visible change rather than an edit buried in a condition.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .model import PullRequest, Strand, Window

# A commit that only creates a project. Matched against the whole subject.
# `scaffold weekback` is a scaffold commit and `scaffolding was removed` is not, so the
# name after the verb is limited to a single word. Anything longer is a sentence about
# scaffolding rather than the act of creating a project.
SCAFFOLD = re.compile(
    r"(?i)^(?:chore(?:\([^)]*\))?:\s*)?"
    r"(?:initial(?:\s+commit)?|init|first\s+commit|"
    r"scaffold(?:ing|ed)?(?:\s+[\w.@/-]+)?|"
    r"project\s+skeleton|add\s+readme|create\s+repository)\s*$"
)

# A commit whose own message says it is not finished.
PROVISIONAL = re.compile(
    r"(?i)(?:^(?:fixup!|squash!|amend!)|\b(?:wip|tmp|temp|todo|checkpoint|scratch|"
    r"do not merge|dnm|placeholder|stash)\b)"
)

REVERT = re.compile(r"""^Revert\s+["'](.+)["']\s*$""")


@dataclass(frozen=True)
class Rules:
    """Every threshold in one place, so the report can state what it applied."""

    active_days: int = 2
    sustained_commits: int = 2
    sustained_days: int = 2

    def describe(self) -> list[str]:
        return [
            f"A strand is judged only if its last commit is at least {self.active_days} "
            f"days before the window closes. Anything newer is still in flight.",
            f"Effort counts as sustained at {self.sustained_commits} or more commits "
            f"spread over {self.sustained_days} or more distinct days, ignoring commits "
            f"whose own subject says they are provisional.",
            "Landing means the commits are reachable from the repository's default "
            "branch, by merge or by committing there directly.",
            "A run log covers a repository once it has ever recorded a run for it. "
            "Silence from a covered repository is evidence. Silence from one the log has "
            "never heard of is not.",
        ]


@dataclass(frozen=True)
class Context:
    """Everything outside the strand that the rules are allowed to consult."""

    window: Window
    rules: Rules = Rules()
    covered: bool = False
    ok_in_window: bool = False
    reverted: frozenset[str] = frozenset()
    lone_strand: bool = True
    pull_requests: tuple[PullRequest, ...] = ()


@dataclass(frozen=True)
class Verdict:
    name: str
    reasons: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return self.name != "none"


DONE = "done"
STALLED = "stalled"
TOUCHED = "touched"
IN_FLIGHT = "in-flight"
NONE = "none"
ORDER = (DONE, STALLED, TOUCHED, IN_FLIGHT)


def is_scaffold(subject: str) -> bool:
    return bool(SCAFFOLD.match(subject.strip()))


def is_provisional(subject: str) -> bool:
    return bool(PROVISIONAL.search(subject))


def substantive(strand: Strand) -> list:
    """Commits that are not merges and do not announce themselves as provisional."""
    return [c for c in strand.commits if not c.is_merge and not is_provisional(c.subject)]


def sustained(strand: Strand, rules: Rules) -> bool:
    real = substantive(strand)
    days = {c.day for c in real}
    return len(real) >= rules.sustained_commits and len(days) >= rules.sustained_days


def all_reverted(strand: Strand, reverted: frozenset[str]) -> bool:
    """Every real commit in this strand was undone by a revert inside the window."""
    real = [c for c in strand.commits if not c.is_merge and not REVERT.match(c.subject)]
    if not real:
        return False
    return all(c.subject in reverted for c in real)


def pr_notes(strand: Strand, context: Context) -> list[str]:
    notes = []
    for pull in context.pull_requests:
        if pull.repo != strand.repo or pull.branch != strand.branch:
            continue
        if pull.merged_day:
            notes.append(f"pull request #{pull.number} merged {pull.merged_day}")
        elif pull.state == "OPEN":
            notes.append(f"pull request #{pull.number} still open")
        elif pull.state == "CLOSED":
            notes.append(f"pull request #{pull.number} closed unmerged")
    return notes


def shape(strand: Strand, context: Context) -> str:
    """A one-line description of the raw evidence, before any judgement."""
    if not strand.commits:
        return (f"{len(strand.uncommitted)} file(s) changed in the working tree and never "
                f"committed")
    days = strand.days_touched
    span = days[0] if len(days) == 1 else f"{days[0]} to {days[-1]}"
    lines = sum(c.insertions + c.deletions for c in strand.commits)
    return (f"{len(strand.commits)} commit(s) on {len(days)} day(s), {span}, "
            f"{len(strand.files)} file(s), {lines} line(s) changed, "
            f"last touched {context.window.age(days[-1])} day(s) before the window closed")


def classify(strand: Strand, context: Context) -> Verdict:
    rules = context.rules
    reasons = [shape(strand, context)]
    reasons.extend(pr_notes(strand, context))

    if not strand.commits and not strand.uncommitted:
        return Verdict(NONE, ("nothing happened in this strand inside the window",))

    if not strand.commits:
        paths = ", ".join(c.path for c in strand.uncommitted[:4])
        return Verdict(TOUCHED, tuple(reasons + [
            f"never committed anywhere: {paths}"]))

    if all_reverted(strand, context.reverted):
        return Verdict(TOUCHED, tuple(reasons + [
            "every commit in this strand was reverted inside the same window"]))

    if (context.lone_strand and not context.ok_in_window
            and all(is_scaffold(c.subject) for c in strand.commits)):
        return Verdict(TOUCHED, tuple(reasons + [
            "the only commits here create the project and nothing came back to it"]))

    if strand.landed:
        where = ("committed straight to the default branch" if strand.is_default
                 else f"merged into the default branch on {strand.merged_day or 'an unknown day'}")
        if context.covered and context.ok_in_window:
            return Verdict(DONE, tuple(reasons + [
                where, "a successful run was recorded for this repository in the window"]))
        if context.covered:
            return Verdict(TOUCHED, tuple(reasons + [
                where,
                "the run log covers this repository and recorded no successful run in the "
                "window, so nothing corroborates that it works"]))
        return Verdict(DONE, tuple(reasons + [
            where, "no run log covers this repository, so landing is the only evidence"]))

    age = context.window.age(strand.last_day or context.window.end)
    if age < rules.active_days:
        return Verdict(IN_FLIGHT, tuple(reasons + [
            f"unmerged, and still moving {age} day(s) before the window closed"]))

    if sustained(strand, rules):
        return Verdict(STALLED, tuple(reasons + [
            "unmerged and cold, after sustained work"]))

    provisional = [c for c in strand.commits if is_provisional(c.subject)]
    detail = ("every commit says it is provisional" if provisional and
              len(provisional) == len(strand.commits) else "not enough behind it to call it a push")
    return Verdict(TOUCHED, tuple(reasons + [f"unmerged and cold, {detail}"]))


def orphan_files(strand: Strand) -> list[str]:
    """Files this strand created or edited exactly once and never came back to."""
    return sorted(path for path, count in strand.file_touch_counts().items() if count == 1)
