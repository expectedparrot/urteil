"""Compatibility alias for urteil.scoring.fit."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.scoring.fit")
