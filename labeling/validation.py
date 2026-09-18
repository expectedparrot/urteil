"""Compatibility alias for urteil.validation."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.validation")
