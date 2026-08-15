#!/usr/bin/env python3
"""Scan every tracked file for anything that should not be public.

This project reads other people's repositories, session logs and run records, so the thing
most likely to leak from it is not a key but a path: `/home/<somebody>/Projects/...` names
a person, their machine and the private work on it. That pattern is in the list below and
is one of the two planted controls.

A scanner that opens no files is silent in exactly the same way as a clean tree, so this
one plants both a credential and a home directory path in a temporary file and fails
unless it finds each of them. It also fails when almost nothing is tracked, because before
the first commit `git ls-files` returns nothing at all and a scan over zero files passes
without ever opening one.

The patterns are assembled from fragments at runtime so this file does not match its own
pattern list. A file containing a NUL byte is a failure rather than a skip: git and grep
classify such a file as binary and every text scan then walks straight past it, which has
hidden a real token in this fleet before.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Assembled, never written whole. A literal here would be found in this file on every run.
PATTERNS = [
    ("aws access key", re.compile("AKIA" + r"[0-9A-Z]{16}")),
    ("openai style key", re.compile("sk" + "-" + r"[A-Za-z0-9]{20,}")),
    ("github token", re.compile("gh" + "[pousr]" + "_" + r"[A-Za-z0-9]{30,}")),
    ("private key block", re.compile("-----BEGIN " + r"[A-Z ]*PRIVATE KEY-----")),
    ("bearer header", re.compile(r"[Aa]uthorization:\s*[Bb]earer\s+[A-Za-z0-9._\-]{16,}")),
    ("password assignment",
     re.compile(r"(?i)\b(password|passwd|secret)\s*[=:]\s*['\"][^'\"]{6,}")),
    ("home directory path", re.compile(r"/" + "home" + r"/[a-z][a-z0-9_.-]+/")),
    ("macos home path", re.compile(r"/" + "Users" + r"/[a-z][a-z0-9_.-]+/")),
    ("windows profile path", re.compile(r"(?i)[A-Z]:\\\\?Users\\\\?[a-z][a-z0-9_.-]+")),
    ("encoded session directory",
     re.compile(r"-" + "home" + r"-[a-z][a-z0-9]*-[A-Za-z0-9-]{3,}")),
]

# This repository tracks no binaries at all. Anything binary is refused, because a scanner
# that skips what it cannot read reports clean on the files most worth reading.
ALLOWED_BINARY: set[str] = set()


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                         check=False)
    return [line for line in out.stdout.splitlines() if line.strip()]


def scan_text(name: str, text: str) -> list[str]:
    findings = []
    for label, pattern in PATTERNS:
        for match in pattern.finditer(text):
            findings.append(f"{name}: {label}: {match.group(0)[:48]}")
    return findings


def scan_file(path: str, name: str) -> tuple[list[str], bool]:
    extension = os.path.splitext(name)[1].lower()
    try:
        with open(path, "rb") as handle:
            blob = handle.read()
    except OSError as exc:
        return [f"{name}: could not be read: {exc}"], False
    if b"\x00" in blob:
        if extension in ALLOWED_BINARY:
            return [], False
        return [f"{name}: contains a NUL byte, so every text scan skips it silently"], False
    return scan_text(name, blob.decode("utf-8", errors="replace")), True


def main() -> int:
    files = tracked_files()
    problems: list[str] = []
    read = 0

    if len(files) < 10:
        print(f"FAIL only {len(files)} tracked file(s). A scan over nothing passes trivially.")
        return 1

    for name in files:
        findings, opened = scan_file(os.path.join(ROOT, name), name)
        read += 1 if opened else 0
        problems.extend(findings)

    # The controls. If the scanner cannot find these it cannot find a real one either.
    with tempfile.TemporaryDirectory() as tmp:
        planted = os.path.join(tmp, "control.txt")
        with open(planted, "w", encoding="utf-8") as handle:
            handle.write("api_key = " + "AKIA" + "1234567890ABCDEF" + "\n")
            handle.write("cache lives in " + "/home" + "/someone/Projects/thing/out\n")
        found, _ = scan_file(planted, "control.txt")
        labels = {line.split(": ")[1] for line in found}
        for wanted in ("aws access key", "home directory path"):
            if wanted not in labels:
                print(f"FAIL the planted {wanted} was not detected, so this scan proves "
                      f"nothing about the files it just read")
                return 1

    print(f"  read {read} of {len(files)} tracked files, both planted controls detected")
    if problems:
        for message in problems:
            print(f"  FAIL {message}")
        print(f"PRIVACY SCAN FAILED with {len(problems)} finding(s)")
        return 1
    print("PRIVACY SCAN PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
