"""Screen capture for the LYNE game window."""

from __future__ import annotations

import ctypes
from typing import Optional, Tuple

import numpy as np

import mss


_sct = None


def enable_dpi_awareness() -> None:
    """Make the process DPI aware so window/client coordinates are physical."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def grab(rect: Tuple[int, int, int, int]) -> Optional[np.ndarray]:
    """Capture a screen rectangle and return BGR pixels, or None."""
    global _sct
    x, y, width, height = rect
    if width <= 0 or height <= 0:
        return None

    if _sct is None:
        _sct = mss.mss()

    monitor = {"left": x, "top": y, "width": width, "height": height}
    shot = _sct.grab(monitor)
    img = np.asarray(shot)[:, :, :3]
    return np.ascontiguousarray(img)
