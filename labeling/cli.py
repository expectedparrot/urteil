"""Compatibility alias for urteil.cli."""
import sys
from importlib import import_module

if __name__ == "__main__":
    from urteil.compat import main
    raise SystemExit(main())
sys.modules[__name__] = import_module("urteil.cli")
