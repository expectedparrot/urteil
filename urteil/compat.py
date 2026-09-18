"""Legacy Labeling console entry point."""
import sys

from .cli import main as urteil_main


def main(argv=None):
    print("Labeling is now Urteil; use `urteil`.", file=sys.stderr)
    return urteil_main(argv)
