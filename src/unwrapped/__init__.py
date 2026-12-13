"""Local-first music listening analytics.

Import history, or construct :class:`Unwrapped`, and call the methods you need.
Library methods do not print to the terminal.
"""

from __future__ import annotations

import logging

from unwrapped.library import Unwrapped

__all__ = ["Unwrapped", "__version__"]

__version__ = "0.1.0"

logging.getLogger("unwrapped").addHandler(logging.NullHandler())
