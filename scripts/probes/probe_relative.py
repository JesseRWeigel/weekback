"""Probe: a relative import, which names no package at all. Must be rejected."""
from ..weekback import report  # noqa: F401
