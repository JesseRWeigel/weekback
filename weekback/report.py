"""Render the review as markdown.

The tone is the deliverable. A weekly review that flatters the week is worth nothing, so
every heading names what it is, every entry carries the evidence that put it there, and
the criteria are printed at the bottom so a reader can disagree with the rules rather than
with the tool.
"""

from __future__ import annotations

from .classify import DONE, IN_FLIGHT, STALLED, TOUCHED

HEADINGS = [
    (DONE, "Done", "Landed on the default branch, and corroborated where a run log covers "
                   "the repository."),
    (STALLED, "Stalled", "Real work, unmerged, and cold by the end of the week."),
    (TOUCHED, "Touched, never finished", "Opened and left. This is the section the week "
                                        "usually forgets."),
    (IN_FLIGHT, "Still in flight", "Unmerged but still moving. Not judged."),
]


def _entry(entry: dict) -> list[str]:
    lines = [f"- **{entry['repo']} / {entry['branch']}**"]
    for reason in entry["reasons"]:
        lines.append(f"  - {reason}")
    if entry["subjects"]:
        shown = entry["subjects"][:4]
        for subject in shown:
            lines.append(f"  - `{subject}`")
        if len(entry["subjects"]) > len(shown):
            lines.append(f"  - and {len(entry['subjects']) - len(shown)} more commit(s)")
    if entry["orphan_files"]:
        shown = entry["orphan_files"][:4]
        more = len(entry["orphan_files"]) - len(shown)
        tail = f", and {more} more" if more > 0 else ""
        lines.append(f"  - touched once and never again: {', '.join(shown)}{tail}")
    return lines


def render(data: dict) -> str:
    window = data["window"]
    counts = data["counts"]
    totals = data["totals"]
    sources = data["sources"]

    out = [
        f"# Week of {window['start']} to {window['end']}",
        "",
        f"Reconstructed from primary sources: {totals['commits']} commit(s) across "
        f"{totals['repos_with_activity']} repositor(y/ies), {sources['records']} run "
        f"record(s), {sources['pull_requests']} pull request(s), {sources['sessions']} "
        f"session title(s). Nobody was asked what they did.",
        "",
        f"**{counts[DONE]} done, {counts[STALLED]} stalled, {counts[TOUCHED]} touched and "
        f"never finished, {counts[IN_FLIGHT]} still in flight.**",
        "",
    ]

    for name, heading, blurb in HEADINGS:
        entries = [e for e in data["strands"] if e["verdict"] == name]
        out.append(f"## {heading} ({len(entries)})")
        out.append("")
        out.append(blurb)
        out.append("")
        if not entries:
            out.append("- nothing")
            out.append("")
            continue
        for entry in entries:
            out.extend(_entry(entry))
        out.append("")

    talked = data["sessions_without_commits"]
    out.append(f"## Talked about, nothing landed ({len(talked)})")
    out.append("")
    if talked:
        out.append("Sessions in repositories with no commits at all this week.")
        out.append("")
        for item in talked:
            out.append(f"- {item['day']} {item['repo']}: {item['title']}")
    else:
        out.append("- nothing")
    out.append("")

    out.append("## How this was decided")
    out.append("")
    for line in data["criteria"]:
        out.append(f"- {line}")
    out.append("")

    if data["unreadable"]:
        out.append("## Could not be read")
        out.append("")
        out.append("These are failures and not skips. A repository that could not be read "
                   "is missing from every number above.")
        out.append("")
        for item in data["unreadable"]:
            out.append(f"- {item}")
        out.append("")

    return "\n".join(out).rstrip() + "\n"
