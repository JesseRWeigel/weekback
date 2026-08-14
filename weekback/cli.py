"""Command line entry point."""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys

from .classify import Rules
from .collect import collect
from .gitio import NotARepo
from .model import Window
from .report import render
from .review import review


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="weekback",
        description="Reconstruct a week from git, run logs, pull requests and session titles.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("review", help="write the week's review")
    run.add_argument("roots", nargs="+",
                     help="repositories, or directories containing repositories")
    run.add_argument("--end", default="", help="last day of the window, YYYY-MM-DD "
                                               "(default: today)")
    run.add_argument("--days", type=int, default=7, help="window length in days")
    run.add_argument("--records", default="", help="run log in JSON lines")
    run.add_argument("--sessions", default="", help="directory of coding session logs")
    run.add_argument("--pr-json", default="", help="pull requests exported from gh")
    run.add_argument("--format", choices=("md", "json"), default="md")
    run.add_argument("--active-days", type=int, default=Rules.active_days)
    run.add_argument("--sustained-commits", type=int, default=Rules.sustained_commits)
    run.add_argument("--sustained-days", type=int, default=Rules.sustained_days)

    sub.add_parser("rules", help="print the criteria and exit")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    rules = Rules(
        active_days=getattr(args, "active_days", Rules.active_days),
        sustained_commits=getattr(args, "sustained_commits", Rules.sustained_commits),
        sustained_days=getattr(args, "sustained_days", Rules.sustained_days),
    )

    if args.command == "rules":
        for line in rules.describe():
            print(f"- {line}")
        return 0

    end = args.end or _dt.date.today().isoformat()
    window = Window.ending(end, args.days)
    try:
        collection = collect(args.roots, window, records_path=args.records,
                             sessions_root=args.sessions, pr_path=args.pr_json)
    except NotARepo as exc:
        print(f"weekback: {exc}", file=sys.stderr)
        return 2

    data = review(collection, rules)
    if args.format == "json":
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(render(data), end="")

    # A repository that could not be read is a failure. Reporting a week that silently
    # dropped one is worse than reporting no week at all.
    return 1 if data["unreadable"] else 0


if __name__ == "__main__":
    sys.exit(main())
