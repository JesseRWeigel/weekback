"""The collector, run against real git repositories built from scratch in a temp directory.

Nothing here reads anybody's actual history. `fixtures/make_repos.py` builds five small
repositories with fixed content, fixed dates and a fixed author, so these assertions mean
the same thing on every machine and on every day.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures"))

import make_repos  # noqa: E402

from weekback.collect import (collect, default_branch, find_repos, local_branches,  # noqa: E402
                              merged_branches, read_pull_requests, read_records,
                              read_sessions, scan_repo, working_tree)
from weekback.model import Window  # noqa: E402

WINDOW = Window("2026-08-08", "2026-08-14")


class Fixture(unittest.TestCase):
    root = ""

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="weekback-tests-")
        make_repos.build(cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def repo(self, name):
        return os.path.join(self.root, "repos", name)


class Topology(Fixture):
    def test_default_branch(self):
        self.assertEqual("main", default_branch(self.repo("alpha")))

    def test_branches_are_all_found(self):
        self.assertEqual(
            ["feature/audit", "feature/export", "feature/polish", "feature/retry",
             "main", "spike/websocket"],
            sorted(local_branches(self.repo("alpha"))))

    def test_merged_branches(self):
        merged = merged_branches(self.repo("alpha"), "main")
        self.assertIn("feature/export", merged)
        self.assertNotIn("feature/retry", merged)

    def test_a_merged_branch_keeps_its_own_commits(self):
        repo = scan_repo(self.repo("alpha"), WINDOW)
        export = next(s for s in repo.strands if s.branch == "feature/export")
        self.assertEqual(2, len(export.commits))
        self.assertTrue(export.landed)
        self.assertEqual("2026-08-10", export.merged_day)

    def test_the_merge_commit_is_not_attributed_to_a_later_branch(self):
        """A branch cut after a merge reaches that merge commit but did not make it."""
        repo = scan_repo(self.repo("alpha"), WINDOW)
        polish = next(s for s in repo.strands if s.branch == "feature/polish")
        self.assertEqual(["polish: tighten the readme wording"],
                         [c.subject for c in polish.commits])

    def test_the_default_branch_strand_holds_no_merge_commits(self):
        repo = scan_repo(self.repo("alpha"), WINDOW)
        main = [s for s in repo.strands if s.branch == "main"]
        self.assertEqual([], main, "the merge was the only thing on main and is reported "
                                   "as part of the branch it merged")

    def test_every_commit_is_attributed_exactly_once(self):
        repo = scan_repo(self.repo("alpha"), WINDOW)
        shas = [c.sha for s in repo.strands for c in s.commits]
        self.assertEqual(len(shas), len(set(shas)))

    def test_merges_are_recorded_by_name(self):
        repo = scan_repo(self.repo("alpha"), WINDOW)
        self.assertEqual([("2026-08-10", "feature/export")], list(repo.merges))

    def test_a_revert_is_seen(self):
        repo = scan_repo(self.repo("epsilon"), WINDOW)
        self.assertIn("add a cache layer", repo.reverted)


class Commits(Fixture):
    def test_commits_outside_the_window_are_excluded(self):
        repo = scan_repo(self.repo("beta"), WINDOW)
        days = sorted({c.day for s in repo.strands for c in s.commits})
        self.assertEqual(["2026-08-11", "2026-08-12"], days)

    def test_files_and_line_counts_come_from_numstat(self):
        repo = scan_repo(self.repo("gamma"), WINDOW)
        commit = repo.strands[0].commits[0]
        self.assertEqual(("notes/migration.md",), commit.files)
        self.assertEqual(1, commit.insertions)

    def test_the_fixture_is_byte_for_byte_reproducible(self):
        """Two builds of the fixture must produce the same commit hashes.

        If they do not, every measurement below is a measurement of the clock.
        """
        second = tempfile.mkdtemp(prefix="weekback-repeat-")
        try:
            make_repos.build(second)
            for name in ("alpha", "beta", "gamma", "delta", "epsilon"):
                first_log = subprocess.run(
                    ["git", "-C", self.repo(name), "log", "--all", "--format=%H %s"],
                    capture_output=True, text=True).stdout
                repeat_log = subprocess.run(
                    ["git", "-C", os.path.join(second, "repos", name), "log", "--all",
                     "--format=%H %s"], capture_output=True, text=True).stdout
                self.assertEqual(first_log, repeat_log, name)
        finally:
            shutil.rmtree(second, ignore_errors=True)


class WorkingTree(Fixture):
    def test_untracked_files_are_listed_individually(self):
        changes = working_tree(self.repo("alpha"), WINDOW)
        self.assertEqual(["scratch/notes.md", "src/app.py"], sorted(c.path for c in changes))

    def test_a_clean_repository_has_no_working_tree_strand(self):
        self.assertEqual([], working_tree(self.repo("beta"), WINDOW))

    def test_changes_outside_the_window_are_dropped(self):
        narrow = Window("2026-08-08", "2026-08-09")
        self.assertEqual([], working_tree(self.repo("alpha"), narrow))


class Sources(Fixture):
    def test_records_read_pass_and_fail(self):
        records = read_records(os.path.join(self.root, "records.jsonl"))
        self.assertEqual(4, len(records))
        self.assertEqual({"alpha", "beta"}, {r.slug for r in records})
        self.assertEqual(1, sum(1 for r in records if r.ok and r.day.startswith("2026-08")))

    def test_a_missing_record_file_is_empty_and_not_an_error(self):
        self.assertEqual([], read_records(os.path.join(self.root, "nothing.jsonl")))

    def test_pull_requests_outside_the_window_lose_their_merge_day(self):
        pulls = read_pull_requests(os.path.join(self.root, "prs.json"),
                                   Window("2026-08-12", "2026-08-14"))
        self.assertTrue(all(p.merged_day is None for p in pulls))

    def test_sessions_are_matched_to_repositories_by_name(self):
        sessions = read_sessions(os.path.join(self.root, "sessions"), WINDOW,
                                 ["alpha", "beta"])
        self.assertEqual({"alpha": 1, "beta": 1, "(unmatched)": 2},
                         {r: sum(1 for s in sessions if s.repo == r)
                          for r in {s.repo for s in sessions}})

    def test_an_unmatched_session_never_leaks_a_path(self):
        sessions = read_sessions(os.path.join(self.root, "sessions"), WINDOW, [])
        for session in sessions:
            self.assertEqual("(unmatched)", session.repo)
            self.assertNotIn("/", session.title + session.repo)


class EndToEnd(Fixture):
    def test_find_repos_walks_one_level(self):
        found = find_repos([os.path.join(self.root, "repos")])
        self.assertEqual(["alpha", "beta", "delta", "epsilon", "gamma"],
                         sorted(os.path.basename(p) for p in found))

    def test_collect_pulls_every_source_together(self):
        collection = collect(
            [os.path.join(self.root, "repos")], WINDOW,
            records_path=os.path.join(self.root, "records.jsonl"),
            sessions_root=os.path.join(self.root, "sessions"),
            pr_path=os.path.join(self.root, "prs.json"))
        self.assertEqual(5, len(collection.repos))
        self.assertEqual(4, len(collection.records))
        self.assertEqual(3, len(collection.pull_requests))
        self.assertEqual(4, len(collection.sessions))
        self.assertEqual([], collection.unreadable)
        self.assertEqual({"alpha", "beta"}, set(collection.record_scope))

    def test_scanning_leaves_the_repositories_untouched(self):
        def digest(path):
            out = subprocess.run(["git", "-C", path, "status", "--porcelain",
                                  "--untracked-files=all"], capture_output=True, text=True)
            head = subprocess.run(["git", "-C", path, "rev-parse", "--all"],
                                  capture_output=True, text=True)
            return out.stdout + head.stdout

        before = {n: digest(self.repo(n)) for n in ("alpha", "beta", "gamma")}
        collect([os.path.join(self.root, "repos")], WINDOW)
        after = {n: digest(self.repo(n)) for n in ("alpha", "beta", "gamma")}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
