"""Deprecated import alias for Urteil."""
import warnings

from urteil import __version__  # noqa: F401

warnings.warn("Use `urteil` instead of `labeling`.", DeprecationWarning, stacklevel=2)
