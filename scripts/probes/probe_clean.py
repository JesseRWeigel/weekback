"""Probe: standard library only. The prover must accept this one."""
import hashlib
import json
import subprocess

digest = hashlib.sha256(json.dumps({"ok": True}).encode()).hexdigest()
print(subprocess.list2cmdline(["git", "log"]), digest)
