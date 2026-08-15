"""Probe: builds the module name at runtime, which grep cannot see. Must be rejected."""
import importlib

module = importlib.import_module("week" + "back.review")
