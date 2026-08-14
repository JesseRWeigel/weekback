"""The guards that are dormant when everything is fine.

None of these fire during a normal run, which is exactly why they need their own tests.
Code that never runs is code nobody notices has been deleted.
"""

import os
import shutil
import tempfile
import unittest

from weekback.gitio import NotARepo, UnsafeGitCommand, git, is_repo
from weekback.model import Commit, Window
from weekback.collect import assert_unique, find_repos, scan_repo


class Allowlist(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="weekback-guard-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_writing_subcommand_is_refused(self):
        for subcommand in ("commit", "push", "checkout", "gc", "reset", "clean", "add"):
            with self.assertRaises(UnsafeGitCommand, msg=subcommand):
                git(self.tmp, subcommand, "--help")

    def test_leading_flags_do_not_smuggle_a_subcommand_past_the_check(self):
        with self.assertRaises(UnsafeGitCommand):
            git(self.tmp, "--no-pager", "push")

    def test_an_empty_command_is_refused(self):
        with self.assertRaises(UnsafeGitCommand):
            git(self.tmp)

    def test_a_reading_subcommand_is_allowed(self):
        with self.assertRaises(NotARepo):
            git(self.tmp, "rev-parse", "--is-inside-work-tree")


class MissingRepositories(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="weekback-missing-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_plain_directory_is_not_a_repo(self):
        self.assertFalse(is_repo(self.tmp))

    def test_scanning_a_non_repository_raises_rather_than_returning_nothing(self):
        with self.assertRaises(NotARepo):
            scan_repo(self.tmp, Window("2026-08-08", "2026-08-14"))

    def test_a_missing_root_raises(self):
        with self.assertRaises(NotARepo):
            find_repos([os.path.join(self.tmp, "does-not-exist")])

    def test_an_empty_directory_of_repos_is_empty_and_not_an_error(self):
        self.assertEqual([], find_repos([self.tmp]))


class DoubleCounting(unittest.TestCase):
    def test_a_repeated_commit_in_one_strand_is_refused(self):
        twice = [Commit(sha="a" * 40, day="2026-08-09", subject="one"),
                 Commit(sha="a" * 40, day="2026-08-09", subject="one")]
        with self.assertRaises(ValueError):
            assert_unique("r/b", twice)

    def test_distinct_commits_pass(self):
        once = [Commit(sha="a" * 40, day="2026-08-09", subject="one"),
                Commit(sha="b" * 40, day="2026-08-10", subject="two")]
        self.assertIsNone(assert_unique("r/b", once))


class WindowArithmetic(unittest.TestCase):
    def test_a_zero_length_window_is_refused(self):
        with self.assertRaises(ValueError):
            Window.ending("2026-08-14", 0)

    def test_the_window_is_inclusive_at_both_ends(self):
        window = Window.ending("2026-08-14", 7)
        self.assertEqual("2026-08-08", window.start)
        self.assertTrue(window.contains("2026-08-08"))
        self.assertTrue(window.contains("2026-08-14"))
        self.assertFalse(window.contains("2026-08-07"))
        self.assertEqual(7, window.days)

    def test_age_counts_back_from_the_last_day(self):
        window = Window.ending("2026-08-14", 7)
        self.assertEqual(0, window.age("2026-08-14"))
        self.assertEqual(6, window.age("2026-08-08"))


if __name__ == "__main__":
    unittest.main()
