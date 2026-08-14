"""The criteria, checked against answers written down before the code ran."""

import unittest

from weekback.classify import (Context, Rules, Verdict, classify, is_provisional,
                               is_scaffold, orphan_files, sustained)
from weekback.corpus import load
from weekback.model import Commit, Strand, Window


def strand(days_and_subjects, landed=False, **kwargs):
    commits = tuple(Commit(sha=f"{i:040d}", day=d, subject=s)
                    for i, (d, s) in enumerate(days_and_subjects))
    return Strand(repo="r", branch="b", landed=landed, commits=commits, **kwargs)


WINDOW = Window("2026-08-08", "2026-08-14")


class Corpus(unittest.TestCase):
    def test_every_labelled_case(self):
        _, cases = load()
        wrong = []
        for name, item, context, expect, why in cases:
            got = classify(item, context).name
            if got != expect:
                wrong.append(f"{name}: expected {expect}, got {got} ({why})")
        self.assertEqual([], wrong, "\n".join(wrong))

    def test_the_corpus_covers_every_verdict(self):
        _, cases = load()
        seen = {expect for _, _, _, expect, _ in cases}
        self.assertEqual({"done", "stalled", "touched", "in-flight", "none"}, seen)

    def test_every_case_carries_its_reasoning(self):
        _, cases = load()
        for name, _, _, _, why in cases:
            self.assertTrue(why.strip(), f"{name} has no written reason")

    def test_every_verdict_states_its_evidence(self):
        _, cases = load()
        for name, item, context, _, _ in cases:
            verdict = classify(item, context)
            self.assertTrue(verdict.reasons, f"{name} produced a verdict with no evidence")


class Boundaries(unittest.TestCase):
    def test_active_days_boundary_is_exact(self):
        context = Context(window=WINDOW, rules=Rules(active_days=2))
        warm = strand([("2026-08-13", "a"), ("2026-08-13", "b")])
        cold = strand([("2026-08-12", "a"), ("2026-08-11", "b")])
        self.assertEqual("in-flight", classify(warm, context).name)
        self.assertNotEqual("in-flight", classify(cold, context).name)

    def test_threshold_change_moves_the_verdict(self):
        item = strand([("2026-08-11", "a"), ("2026-08-12", "b")])
        strict = Context(window=WINDOW, rules=Rules(active_days=2))
        loose = Context(window=WINDOW, rules=Rules(active_days=4))
        self.assertEqual("stalled", classify(item, strict).name)
        self.assertEqual("in-flight", classify(item, loose).name)

    def test_sustained_needs_distinct_days(self):
        rules = Rules()
        self.assertFalse(sustained(strand([("2026-08-09", "a"), ("2026-08-09", "b")]), rules))
        self.assertTrue(sustained(strand([("2026-08-09", "a"), ("2026-08-10", "b")]), rules))

    def test_provisional_commits_do_not_count_as_effort(self):
        item = strand([("2026-08-09", "wip: a"), ("2026-08-10", "WIP b")])
        self.assertFalse(sustained(item, Rules()))
        self.assertEqual("touched", classify(item, Context(window=WINDOW)).name)


class Markers(unittest.TestCase):
    def test_scaffold_subjects(self):
        for subject in ("initial commit", "Initial Commit", "scaffold weekback",
                        "chore: scaffold", "first commit", "add readme"):
            self.assertTrue(is_scaffold(subject), subject)

    def test_non_scaffold_subjects(self):
        for subject in ("initial commit of the parser rewrite is done",
                        "add readme section on retries", "init the pool lazily",
                        "scaffolding was removed"):
            self.assertFalse(is_scaffold(subject), subject)

    def test_provisional_subjects(self):
        for subject in ("wip: try it", "fixup! parse dates", "checkpoint",
                        "temp hack", "do not merge yet", "TODO finish this"):
            self.assertTrue(is_provisional(subject), subject)

    def test_non_provisional_subjects(self):
        for subject in ("add the temperature sensor", "wiping the cache on restart",
                        "rename the template directory"):
            self.assertFalse(is_provisional(subject), subject)


class Files(unittest.TestCase):
    def test_orphan_files_are_the_ones_touched_once(self):
        item = Strand(repo="r", branch="b", landed=False, commits=(
            Commit(sha="a" * 40, day="2026-08-09", subject="one", files=("a.py", "b.py")),
            Commit(sha="b" * 40, day="2026-08-10", subject="two", files=("a.py",)),
        ))
        self.assertEqual(["b.py"], orphan_files(item))


class VerdictShape(unittest.TestCase):
    def test_none_is_falsey_and_the_rest_are_not(self):
        self.assertFalse(Verdict("none"))
        self.assertTrue(Verdict("touched"))

    def test_rules_describe_themselves_with_their_numbers(self):
        text = " ".join(Rules(active_days=5).describe())
        self.assertIn("5", text)


if __name__ == "__main__":
    unittest.main()
