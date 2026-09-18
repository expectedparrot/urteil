"""Compatibility alias for urteil.variant_provenance."""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("urteil.variant_provenance")
