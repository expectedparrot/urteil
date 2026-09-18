"""Compatibility alias for urteil.spec."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.spec")
