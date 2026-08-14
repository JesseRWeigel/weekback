"""The shapes the evidence takes.

Everything downstream reads these. Nothing here knows how to run git, and nothing here
decides whether a piece of work is finished. Collection fills these in, classification
reads them.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field


def day_of(text: str) -> str:
    """Normalise a timestamp to a YYYY-MM-DD day string."""
    return text.strip()[:10]


def to_date(day: str) -> _dt.date:
    return _dt.date.fromisoformat(day_of(day))


@dataclass(frozen=True)
class Window:
    """An inclusive range of days. The week under review."""

    start: str
    end: str

    @classmethod
    def ending(cls, end: str, days: int = 7) -> "Window":
        if days < 1:
            raise ValueError("a window needs at least one day")
        last = to_date(end)
        return cls((last - _dt.timedelta(days=days - 1)).isoformat(), last.isoformat())

    def contains(self, day: str) -> bool:
        return self.start <= day_of(day) <= self.end

    def age(self, day: str) -> int:
        """Days between `day` and the last day of the window. 0 means the final day."""
        return (to_date(self.end) - to_date(day)).days

    @property
    def days(self) -> int:
        return (to_date(self.end) - to_date(self.start)).days + 1


@dataclass(frozen=True)
class Commit:
    sha: str
    day: str
    subject: str
    files: tuple[str, ...] = ()
    insertions: int = 0
    deletions: int = 0
    is_merge: bool = False
    is_root: bool = False
    parents: tuple[str, ...] = ()


@dataclass(frozen=True)
class Change:
    """An edit sitting in the working tree, committed by nobody."""

    status: str
    path: str
    day: str


@dataclass(frozen=True)
class Strand:
    """One line of work: a branch in a repo, or that repo's uncommitted changes.

    `landed` means the work is reachable from the repository's default branch, either
    because the branch was merged or because the commits were made on the default branch
    directly. It is the single strongest completion signal git offers on its own, and it
    is still weak, which is why the rules corroborate it.
    """

    repo: str
    branch: str
    landed: bool
    commits: tuple[Commit, ...] = ()
    uncommitted: tuple[Change, ...] = ()
    merged_day: str | None = None
    is_default: bool = False

    @property
    def days_touched(self) -> tuple[str, ...]:
        return tuple(sorted({c.day for c in self.commits}))

    @property
    def last_day(self) -> str | None:
        days = self.days_touched
        return days[-1] if days else None

    @property
    def first_day(self) -> str | None:
        days = self.days_touched
        return days[0] if days else None

    @property
    def files(self) -> tuple[str, ...]:
        seen: list[str] = []
        for commit in self.commits:
            for path in commit.files:
                if path not in seen:
                    seen.append(path)
        return tuple(seen)

    def file_touch_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for commit in self.commits:
            for path in commit.files:
                counts[path] = counts.get(path, 0) + 1
        return counts


@dataclass(frozen=True)
class Record:
    """A row from a run log: someone ran a check against a project and it exited N."""

    day: str
    slug: str
    ok: bool


@dataclass(frozen=True)
class Session:
    """A coding session title. Evidence of attention, never evidence of output."""

    day: str
    title: str
    repo: str


@dataclass(frozen=True)
class PullRequest:
    repo: str
    number: int
    title: str
    branch: str
    state: str
    merged_day: str | None = None


@dataclass(frozen=True)
class Repo:
    name: str
    default_branch: str
    strands: tuple[Strand, ...] = ()
    merges: tuple[tuple[str, str], ...] = ()  # (day, branch name taken from the merge subject)
    reverted: frozenset[str] = frozenset()


@dataclass
class Collection:
    window: Window
    repos: list[Repo] = field(default_factory=list)
    records: list[Record] = field(default_factory=list)
    sessions: list[Session] = field(default_factory=list)
    pull_requests: list[PullRequest] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)

    @property
    def record_scope(self) -> frozenset[str]:
        """Repos the run log knows about at all, whatever the window.

        Silence from a repo the log has never heard of says nothing. Silence from a repo
        it has recorded before is evidence.
        """
        return frozenset(r.slug for r in self.records)
