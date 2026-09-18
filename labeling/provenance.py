"""Compatibility alias for urteil.provenance."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.provenance")
