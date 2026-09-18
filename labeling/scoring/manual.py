"""Compatibility alias for urteil.scoring.manual."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.scoring.manual")
