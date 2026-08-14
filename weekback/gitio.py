"""Every git call goes through here, and every one of them is read only.

This tool points at other people's repositories. It must not leave a mark on any of them,
so the subcommand allowlist below is enforced rather than documented, `--no-optional-locks`
stops git refreshing the index on our behalf, and the environment is stripped of the
user's own git config so a stray alias or hook cannot turn a read into a write.

The allowlist is dormant in normal use, since the only callers are in this file. That is
the point of it. `tests/test_guards.py` is what proves it still bites.
"""

from __future__ import annotations

import os
import subprocess

# Separators for machine-readable git output. Deliberately not the NUL byte: a single NUL
# makes git and grep treat a source file as binary, and every secret scanner in this fleet
# then skips it silently.
RECORD_SEP = "\x1e"
UNIT_SEP = "\x1f"

READ_ONLY = frozenset({
    "log", "rev-list", "rev-parse", "for-each-ref", "branch", "status",
    "merge-base", "show-ref", "symbolic-ref", "cat-file", "diff-tree", "config",
})


class UnsafeGitCommand(RuntimeError):
    """Raised when something tries to run a git subcommand that could write."""


class NotARepo(RuntimeError):
    """Raised when a path is not a git working tree.

    A missing repository is an error and never an empty result. Collapsing "could not
    look" into "looked and found nothing" is how a weekly review quietly loses a repo.
    """


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "LC_ALL": "C",
        "TZ": "UTC",
    })
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    return env


def git(repo: str, *args: str, check: bool = True, timeout: int = 120) -> str:
    if not args:
        raise UnsafeGitCommand("no git subcommand given")
    subcommand = next((a for a in args if not a.startswith("-")), None)
    if subcommand not in READ_ONLY:
        raise UnsafeGitCommand(
            f"{subcommand!r} is not on the read-only allowlist; weekback never writes to a "
            f"repository it is reading"
        )
    out = subprocess.run(
        ["git", "--no-optional-locks", "-C", repo, *args],
        capture_output=True, text=True, env=_env(), timeout=timeout,
    )
    if check and out.returncode != 0:
        raise NotARepo(f"git {' '.join(args)} failed in {os.path.basename(repo)}: "
                       f"{out.stderr.strip()[:200]}")
    return out.stdout


def is_repo(path: str) -> bool:
    if not os.path.isdir(os.path.join(path, ".git")) and not os.path.isdir(
            os.path.join(path, "objects")):
        return False
    try:
        return git(path, "rev-parse", "--is-inside-work-tree").strip() == "true"
    except (NotARepo, OSError, subprocess.SubprocessError):
        return False


def has_commits(path: str) -> bool:
    try:
        git(path, "rev-parse", "--verify", "HEAD")
        return True
    except NotARepo:
        return False
