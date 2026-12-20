"""Shared exclusion-mask helpers for the overlay and solved watcher."""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

import config
from puzzle import Board, Cell


Rect = Tuple[int, int, int, int]


def build_overlay_mask(
    shape: Tuple[int, int],
    board: Board,
    solution: Optional[Dict[tuple, List[Cell]]],
    extra_rects: Sequence[Rect] = (),
) -> np.ndarray:
    mask = np.zeros(shape, dtype=np.uint8)
    if board is None or solution is None:
        return mask

    h, w = shape
    width = max(
        config.OVERLAY_MIN_WIDTH,
        int(board.pitch * config.OVERLAY_LINE_FRAC),
    ) + 6
    for path in solution.values():
        points = [(int(round(c.cx)), int(round(c.cy))) for c in path]
        for a, b in zip(points, points[1:]):
            cv2.line(mask, a, b, 255, width)

    for px, py, pw, ph in extra_rects:
        x0 = max(0, px)
        y0 = max(0, py)
        x1 = min(w, px + pw)
        y1 = min(h, py + ph)
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = 255
    return mask
