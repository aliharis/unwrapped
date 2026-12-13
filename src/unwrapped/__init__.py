"""Local-first music listening analytics."""

from __future__ import annotations

import logging

__all__ = ["__version__"]

__version__ = "0.1.0"

logging.getLogger("unwrapped").addHandler(logging.NullHandler())
