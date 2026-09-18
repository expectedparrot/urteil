"""Compatibility alias for urteil.manual_research."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.manual_research")
