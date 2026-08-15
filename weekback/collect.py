"""Read the week off disk.

Four primary sources, in descending order of how hard they are to fake:

  1. git commits and branch topology, per repository
  2. a run log, meaning records of a check actually being executed
  3. merged and open pull requests, exported from `gh` ahead of time
  4. coding session titles, which record attention and never output

Nothing here asks anyone what they did. Nothing here reaches the network. Every git call
goes through `gitio`, which refuses to run anything that could write.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re

from .gitio import RECORD_SEP, UNIT_SEP, NotARepo, git, has_commits, is_repo
from .model import (Change, Collection, Commit, PullRequest, Record, Repo, Session,
                    Strand, Window, day_of)

MERGE_SUBJECT = re.compile(r"""Merge (?:remote-tracking )?branch '(?:origin/)?([^']+)'""")
REVERT_SUBJECT = re.compile(r"""^Revert\s+["'](.+)["']\s*$""")
LOG_FORMAT = RECORD_SEP + UNIT_SEP.join(["%H", "%cd", "%P", "%s"])


def _pad(window: Window, days: int = 1) -> tuple[str, str]:
    """Widen the git query by a day at each end.

    `--since` compares absolute times while `%cd` prints the day in the commit's own
    timezone, so a commit late on a Sunday in one offset lands on Monday in another. Ask
    git for slightly more than the window, then filter on the day that will be reported.
    """
    start = _dt.date.fromisoformat(window.start) - _dt.timedelta(days=days)
    end = _dt.date.fromisoformat(window.end) + _dt.timedelta(days=days)
    return start.isoformat(), end.isoformat()


def default_branch(path: str) -> str:
    try:
        head = git(path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").strip()
        if head:
            return head.split("/", 1)[1] if "/" in head else head
    except NotARepo:
        pass
    heads = local_branches(path)
    for name in ("main", "master", "trunk"):
        if name in heads:
            return name
    try:
        current = git(path, "symbolic-ref", "--short", "HEAD").strip()
        if current:
            return current
    except NotARepo:
        pass
    return heads[0] if heads else "HEAD"


def local_branches(path: str) -> list[str]:
    out = git(path, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return [line.strip() for line in out.splitlines() if line.strip()]


def merged_branches(path: str, default: str) -> set[str]:
    """Branches whose tip is already in the default branch.

    Deliberately `git branch --merged`. `scripts/check_independent.py` answers the same
    question with `git merge-base --is-ancestor`, so the two never share a mistake.
    """
    out = git(path, "branch", "--merged", default, "--format=%(refname:short)", check=False)
    return {line.strip() for line in out.splitlines() if line.strip()}


def commits_on(path: str, refs: list[str], window: Window) -> list[Commit]:
    since, until = _pad(window)
    out = git(path, "log", *refs, f"--since={since}", f"--until={until}",
              "--date=short", f"--format={LOG_FORMAT}", "--numstat", "--no-renames",
              check=False)
    commits: list[Commit] = []
    for chunk in out.split(RECORD_SEP)[1:]:
        lines = chunk.splitlines()
        if not lines:
            continue
        parts = lines[0].split(UNIT_SEP)
        if len(parts) != 4:
            continue
        sha, day, parents, subject = parts
        files: list[str] = []
        insertions = deletions = 0
        for line in lines[1:]:
            if "\t" not in line:
                continue
            added, removed, name = (line.split("\t", 2) + ["", "", ""])[:3]
            if not name:
                continue
            files.append(name)
            insertions += int(added) if added.isdigit() else 0
            deletions += int(removed) if removed.isdigit() else 0
        parent_list = parents.split()
        if not window.contains(day):
            continue
        commits.append(Commit(sha=sha, day=day_of(day), subject=subject.strip(),
                              files=tuple(files), insertions=insertions,
                              deletions=deletions, is_merge=len(parent_list) > 1,
                              is_root=not parent_list, parents=tuple(parent_list)))
    return commits


def branch_tips(path: str) -> dict[str, str]:
    out = git(path, "for-each-ref", "--format=%(objectname)" + UNIT_SEP + "%(refname:short)",
              "refs/heads")
    tips: dict[str, str] = {}
    for line in out.splitlines():
        if UNIT_SEP in line:
            sha, name = line.split(UNIT_SEP, 1)
            tips[name.strip()] = sha.strip()
    return tips


def brought_in(path: str, merge: Commit) -> list[str]:
    """The commits a merge commit added to the branch it landed on.

    `M^2 ^M^1` is the set the merge introduced. It is the only reliable way to give a
    merged branch its own commits back, because once a branch is merged every one of its
    commits is also reachable from the default branch and topology alone cannot say which
    side they came from.
    """
    if len(merge.parents) < 2:
        return []
    out = git(path, "rev-list", merge.parents[1], "--not", merge.parents[0], check=False)
    return [line.strip() for line in out.splitlines() if line.strip()]


def working_tree(path: str, window: Window) -> list[Change]:
    # --untracked-files=all, because the default collapses a new directory to one entry
    # and a whole directory of abandoned files then reports as a single path.
    out = git(path, "status", "--porcelain", "--untracked-files=all", check=False)
    changes: list[Change] = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        status, name = line[:2].strip() or "?", line[3:].strip().strip('"')
        full = os.path.join(path, name)
        try:
            stamp = os.path.getmtime(full)
        except OSError:
            continue
        day = _dt.datetime.fromtimestamp(stamp, _dt.timezone.utc).date().isoformat()
        change = Change(status=status, path=name, day=day)
        if window.contains(day):
            changes.append(change)
    return sorted(changes, key=lambda c: (c.day, c.path))


def assert_unique(label: str, commits: list[Commit]) -> None:
    """Refuse to build a strand that counts the same commit twice.

    Dormant while attribution is correct, which is why `tests/test_guards.py` calls it
    directly. Double counting would inflate every number in the review at once, and a
    weekly summary that quietly reports more work than happened is the exact failure this
    project exists to avoid.
    """
    seen: set[str] = set()
    for commit in commits:
        if commit.sha in seen:
            raise ValueError(f"{label}: commit {commit.sha[:8]} attributed twice")
        seen.add(commit.sha)


def scan_repo(path: str, window: Window) -> Repo:
    """One repository, split into strands. Raises rather than returning an empty result."""
    if not is_repo(path):
        raise NotARepo(f"{os.path.basename(path)} is not a git working tree")
    name = os.path.basename(os.path.abspath(path))
    if not has_commits(path):
        return Repo(name=name, default_branch="HEAD", strands=())

    default = default_branch(path)
    branches = local_branches(path)
    merged = merged_branches(path, default)
    tips = branch_tips(path)

    on_default = commits_on(path, [default], window)
    by_sha = {c.sha: c for c in on_default}

    # A merged branch's commits sit in the default branch's history, so they have to be
    # handed back to the branch that introduced them. The merge commit says which those
    # were. A fast-forward merge leaves no merge commit and therefore no evidence, and
    # those commits stay attributed to the default branch.
    claimed: dict[str, str] = {}
    merges: list[tuple[str, str]] = []
    merged_day: dict[str, str] = {}
    for commit in on_default:
        if not commit.is_merge:
            continue
        introduced = brought_in(path, commit)
        side = commit.parents[1] if len(commit.parents) > 1 else ""
        candidates = sorted(b for b in branches
                            if b != default and tips.get(b) in set(introduced) | {side})
        match = MERGE_SUBJECT.search(commit.subject)
        named = match.group(1) if match else None
        owner_branch = named if named in candidates else (candidates[0] if candidates else None)
        if named:
            merges.append((commit.day, named))
            merged_day.setdefault(named, commit.day)
        if owner_branch:
            merged_day.setdefault(owner_branch, commit.day)
            for sha in introduced:
                claimed.setdefault(sha, owner_branch)

    unmerged_own: dict[str, list[Commit]] = {}
    for branch in branches:
        if branch == default or branch in merged:
            continue
        unmerged_own[branch] = commits_on(path, [branch, "--not", default], window)

    reverted: set[str] = set()
    for commit in list(by_sha.values()) + [c for v in unmerged_own.values() for c in v]:
        match = REVERT_SUBJECT.match(commit.subject)
        if match:
            reverted.add(match.group(1))

    strands: list[Strand] = []
    for branch in sorted(branches):
        if branch == default:
            own = [c for c in on_default if not c.is_merge and c.sha not in claimed]
        elif branch in merged:
            own = [by_sha[sha] for sha, owner in sorted(claimed.items())
                   if owner == branch and sha in by_sha]
        else:
            own = list(unmerged_own.get(branch, []))
        assert_unique(f"{name}/{branch}", own)
        if not own:
            continue
        strands.append(Strand(
            repo=name, branch=branch,
            landed=branch == default or branch in merged,
            commits=tuple(sorted(own, key=lambda c: (c.day, c.sha))),
            merged_day=merged_day.get(branch) if branch in merged else None,
            is_default=branch == default,
        ))

    changes = working_tree(path, window)
    if changes:
        strands.append(Strand(repo=name, branch="(working tree)", landed=False,
                              uncommitted=tuple(changes)))

    return Repo(name=name, default_branch=default, strands=tuple(strands),
                merges=tuple(sorted(merges)), reverted=frozenset(reverted))


def read_records(path: str) -> list[Record]:
    """A run log in the JSON-lines shape `tools/logrun.py` writes."""
    records: list[Record] = []
    if not path or not os.path.exists(path):
        return records
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            slug = str(row.get("slug") or row.get("repo") or "").strip()
            stamp = str(row.get("ts") or row.get("timestamp") or "")
            if not slug or not stamp:
                continue
            ok = bool(row.get("passed")) or row.get("exit_code") == 0
            records.append(Record(day=day_of(stamp), slug=slug, ok=ok))
    return records


def _repo_for_session(encoded: str, known: list[str]) -> str:
    """Map an encoded session directory to a repository name.

    Only the matched name is kept. The encoded directory carries somebody's home path and
    never leaves this function.
    """
    # The encoder flattens every path separator to a dash, and a repository called
    # `example.com` appears both as `example.com` and as `example-com` depending on the
    # version that wrote the directory. Flatten both sides before matching.
    flat = re.sub(r"[^A-Za-z0-9]+", "-", encoded)
    # A session run inside a throwaway worktree still belongs to the repository the
    # worktree was cut from.
    flat = re.split(r"-claude-worktrees-", flat)[0]
    best = ""
    for name in known:
        needle = "-" + re.sub(r"[^A-Za-z0-9]+", "-", name)
        if flat.endswith(needle) and len(name) > len(best):
            best = name
    # No guess. A tail segment of the encoded path is often a fragment of a directory
    # name, and half a name presented as a repository is worse than saying nothing.
    return best or "(unmatched)"


def read_sessions(root: str, window: Window, known: list[str]) -> list[Session]:
    sessions: list[Session] = []
    if not root or not os.path.isdir(root):
        return sessions
    for encoded in sorted(os.listdir(root)):
        folder = os.path.join(root, encoded)
        if not os.path.isdir(folder):
            continue
        repo = _repo_for_session(encoded, known)
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".jsonl"):
                continue
            title, day = None, None
            with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    stamp = row.get("timestamp") or row.get("ts")
                    if stamp and day is None:
                        day = day_of(str(stamp))
                    if row.get("type") in ("ai-title", "summary"):
                        title = title or row.get("aiTitle") or row.get("summary")
            if title and day and window.contains(day):
                sessions.append(Session(day=day, title=str(title).strip(), repo=repo))
    return sorted(sessions, key=lambda s: (s.day, s.repo, s.title))


def read_pull_requests(path: str, window: Window) -> list[PullRequest]:
    """PRs exported ahead of time. Nothing in this package talks to GitHub.

        gh pr list --state all --limit 200 \\
          --json number,title,headRefName,state,mergedAt > prs.json

    Either a flat list with a `repo` key on each row, or an object of repo to list.
    """
    out: list[PullRequest] = []
    if not path or not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as handle:
        blob = json.load(handle)
    rows: list[tuple[str, dict]] = []
    if isinstance(blob, dict):
        for repo, items in blob.items():
            rows.extend((repo, item) for item in items)
    else:
        rows = [(str(item.get("repo", "")), item) for item in blob]
    for repo, item in rows:
        merged = item.get("mergedAt") or item.get("merged_at")
        merged_day = day_of(str(merged)) if merged else None
        if merged_day and not window.contains(merged_day):
            merged_day = None
        out.append(PullRequest(
            repo=repo,
            number=int(item.get("number", 0)),
            title=str(item.get("title", "")).strip(),
            branch=str(item.get("headRefName") or item.get("branch") or "").strip(),
            state=str(item.get("state", "")).upper(),
            merged_day=merged_day,
        ))
    return sorted(out, key=lambda p: (p.repo, p.number))


def find_repos(roots: list[str]) -> list[str]:
    """Every git working tree one level under each root, plus roots that are repos."""
    found: list[str] = []
    for root in roots:
        root = os.path.abspath(root)
        if is_repo(root):
            found.append(root)
            continue
        if not os.path.isdir(root):
            raise NotARepo(f"{root} is neither a repository nor a directory")
        for name in sorted(os.listdir(root)):
            path = os.path.join(root, name)
            if os.path.isdir(path) and is_repo(path):
                found.append(path)
    return found


def collect(roots: list[str], window: Window, records_path: str = "",
            sessions_root: str = "", pr_path: str = "") -> Collection:
    collection = Collection(window=window)
    scanned: list[str] = []
    for path in find_repos(roots):
        scanned.append(os.path.basename(os.path.abspath(path)))
        try:
            repo = scan_repo(path, window)
        except (NotARepo, OSError, ValueError) as exc:
            collection.unreadable.append(f"{os.path.basename(path)}: {exc}")
            continue
        if repo.strands:
            collection.repos.append(repo)
    collection.records = read_records(records_path)
    collection.pull_requests = read_pull_requests(pr_path, window)
    collection.sessions = read_sessions(sessions_root, window, scanned)
    return collection
