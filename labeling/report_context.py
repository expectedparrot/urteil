"""Compatibility alias for urteil.report_context."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.report_context")
