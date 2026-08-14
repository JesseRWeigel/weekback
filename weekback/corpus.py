"""Load the labelled corpus of hand-written strands.

`fixtures/labelled.json` holds the answers, written down before the rules were tuned. It
is what stops a change to a threshold quietly redefining what finished means.
"""

from __future__ import annotations

import json
import os

from .classify import Context, Rules
from .model import Change, Commit, Strand, Window

DEFAULT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures", "labelled.json")


def load(path: str = DEFAULT_PATH) -> tuple[Window, list[tuple[str, Strand, Context, str, str]]]:
    with open(path, encoding="utf-8") as handle:
        blob = json.load(handle)
    window = Window(blob["window"]["start"], blob["window"]["end"])
    cases = []
    for index, case in enumerate(blob["cases"]):
        commits = tuple(
            Commit(sha=f"{index:02d}{n:02d}" + "0" * 36, day=day, subject=subject)
            for n, (day, subject) in enumerate(case.get("commits", []))
        )
        uncommitted = tuple(
            Change(status="??", path=path_, day=window.end)
            for path_ in case.get("uncommitted", [])
        )
        strand = Strand(
            repo="corpus", branch=case["name"],
            landed=case["landed"], commits=commits, uncommitted=uncommitted,
            merged_day=case.get("merged_day"), is_default=case.get("is_default", False),
        )
        context = Context(
            window=window, rules=Rules(),
            covered=case.get("covered", False),
            ok_in_window=case.get("ok_in_window", False),
            reverted=frozenset(case.get("reverted", [])),
            lone_strand=case.get("lone_strand", True),
        )
        cases.append((case["name"], strand, context, case["expect"], case["why"]))
    return window, cases
