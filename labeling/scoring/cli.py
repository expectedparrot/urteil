"""Compatibility alias for urteil.scoring.cli."""
import sys
from importlib import import_module

if __name__ == "__main__":
    from urteil.scoring.cli import main
    raise SystemExit(main())
sys.modules[__name__] = import_module("urteil.scoring.cli")
