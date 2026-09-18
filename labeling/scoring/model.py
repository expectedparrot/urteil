"""Compatibility alias for urteil.scoring.model."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.scoring.model")
