"""Compatibility alias for urteil.scoring.io."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.scoring.io")
