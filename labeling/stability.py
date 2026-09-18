"""Compatibility alias for urteil.stability."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.stability")
