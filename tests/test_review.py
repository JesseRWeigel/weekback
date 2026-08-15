"""The review and the report, end to end over the git fixture."""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures"))

import make_repos  # noqa: E402

from weekback.cli import main  # noqa: E402
from weekback.classify import Rules  # noqa: E402
from weekback.collect import collect  # noqa: E402
from weekback.model import Window  # noqa: E402
from weekback.report import render  # noqa: E402
from weekback.review import review  # noqa: E402

WINDOW = Window("2026-08-08", "2026-08-14")

# The answer for the fixture, written down here rather than read out of the output.
EXPECTED = {
    ("alpha", "feature/export"): "done",
    ("alpha", "feature/retry"): "stalled",
    ("alpha", "feature/audit"): "stalled",
    ("alpha", "spike/websocket"): "touched",
    ("alpha", "feature/polish"): "in-flight",
    ("alpha", "(working tree)"): "touched",
    ("beta", "main"): "touched",
    ("gamma", "main"): "done",
    ("delta", "main"): "touched",
    ("epsilon", "main"): "touched",
}


class Fixture(unittest.TestCase):
    root = ""
    data: dict = {}

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="weekback-review-")
        make_repos.build(cls.root)
        collection = collect(
            [os.path.join(cls.root, "repos")], WINDOW,
            records_path=os.path.join(cls.root, "records.jsonl"),
            sessions_root=os.path.join(cls.root, "sessions"),
            pr_path=os.path.join(cls.root, "prs.json"))
        cls.data = review(collection, Rules())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)


class Verdicts(Fixture):
    def test_every_strand_gets_the_verdict_written_down_for_it(self):
        got = {(e["repo"], e["branch"]): e["verdict"] for e in self.data["strands"]}
        self.assertEqual(EXPECTED, got)

    def test_the_counts_add_up(self):
        counts = self.data["counts"]
        self.assertEqual(len(self.data["strands"]), sum(counts.values()))
        self.assertEqual({"done": 2, "stalled": 2, "touched": 5, "in-flight": 1}, counts)

    def test_the_reverted_repository_says_why(self):
        entry = next(e for e in self.data["strands"] if e["repo"] == "epsilon")
        self.assertTrue(any("reverted" in r for r in entry["reasons"]))

    def test_the_uncorroborated_repository_says_why(self):
        entry = next(e for e in self.data["strands"]
                     if e["repo"] == "beta" and e["branch"] == "main")
        self.assertTrue(any("no successful run" in r for r in entry["reasons"]))

    def test_the_scaffold_says_why(self):
        entry = next(e for e in self.data["strands"] if e["repo"] == "delta")
        self.assertTrue(any("create the project" in r for r in entry["reasons"]))

    def test_sessions_in_repositories_with_no_commits_are_separated_out(self):
        talked = self.data["sessions_without_commits"]
        self.assertEqual(2, len(talked))
        self.assertEqual({"(unmatched)"}, {t["repo"] for t in talked})

    def test_a_repository_that_could_not_be_read_would_be_reported(self):
        self.assertEqual([], self.data["unreadable"])


class Rendering(Fixture):
    def test_every_heading_is_present_with_its_count(self):
        text = render(self.data)
        for heading, count in (("Done", 2), ("Stalled", 2),
                               ("Touched, never finished", 5), ("Still in flight", 1)):
            self.assertIn(f"## {heading} ({count})", text)

    def test_the_report_prints_the_criteria_it_applied(self):
        text = render(self.data)
        self.assertIn("## How this was decided", text)
        self.assertIn("2 days before the window closes", text)

    def test_the_report_carries_the_evidence_and_not_only_the_verdict(self):
        text = render(self.data)
        self.assertIn("`add CSV export`", text)
        self.assertIn("pull request #14 still open", text)
        self.assertIn("touched once and never again", text)

    def test_no_absolute_path_reaches_the_report(self):
        text = render(self.data) + json.dumps(self.data)
        self.assertNotIn(self.root, text)
        self.assertNotIn("/home/", text)
        self.assertNotIn("/tmp/", text)

    def test_an_empty_week_still_renders_every_section(self):
        empty = review(collect([os.path.join(self.root, "repos")],
                               Window("2026-01-01", "2026-01-07")))
        text = render(empty)
        self.assertIn("## Done (0)", text)
        self.assertIn("- nothing", text)


class CommandLine(Fixture):
    def _run(self, *args):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(list(args))
        return code, buffer.getvalue()

    def test_markdown_output(self):
        code, text = self._run("review", os.path.join(self.root, "repos"),
                               "--end", "2026-08-14")
        self.assertEqual(0, code)
        self.assertIn("# Week of 2026-08-08 to 2026-08-14", text)

    def test_json_output_is_the_same_data(self):
        code, text = self._run("review", os.path.join(self.root, "repos"),
                               "--end", "2026-08-14", "--format", "json")
        self.assertEqual(0, code)
        blob = json.loads(text)
        self.assertEqual(10, len(blob["strands"]))

    def test_thresholds_can_be_moved_from_the_command_line(self):
        _, text = self._run("review", os.path.join(self.root, "repos"),
                            "--end", "2026-08-14", "--active-days", "7",
                            "--format", "json")
        blob = json.loads(text)
        self.assertEqual(0, blob["counts"]["stalled"])
        self.assertGreater(blob["counts"]["in-flight"], 1)

    def test_the_rules_subcommand_prints_the_criteria(self):
        code, text = self._run("rules")
        self.assertEqual(0, code)
        self.assertIn("sustained", text)

    def test_an_unreadable_root_exits_nonzero(self):
        buffer, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(buffer), redirect_stderr(errors):
            code = main(["review", os.path.join(self.root, "no-such-directory")])
        self.assertEqual(2, code)
        self.assertIn("weekback:", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
