"""Solved-board detection based on the colours of the recognized cells."""

from __future__ import annotations

from typing import Optional

import numpy as np

import config


class SolvedWatcher:
    def __init__(
        self,
        radius_frac: float = config.SOLVED_CELL_RADIUS_FRAC,
        color_tol: int = config.SOLVED_COLOR_TOL,
        min_frac: float = config.SOLVED_CELL_MIN_FRAC,
        stable_ticks: int = config.SOLVED_STABLE_TICKS,
    ):
        self.radius_frac = radius_frac
        self.color_tol = int(color_tol)
        self.min_frac = min_frac
        self.stable_ticks = stable_ticks
        self._board = None
        self._groups = []
        self._count = 0

    def reset(self, board=None) -> None:
        self._board = board
        self._groups = (
            list(board.colored_groups().values()) if board is not None else []
        )
        self._count = 0

    def update(self, img_bgr: np.ndarray, exclude_mask=None) -> bool:
        if self._board is None:
            self._count = 0
            return False
        present = self._colors_present(img_bgr, exclude_mask)
        if present is None:
            self._count = 0
            return False
        if present:
            self._count = 0
            return False
        self._count += 1
        return self._count >= self.stable_ticks

    def _colors_present(
        self, img_bgr: np.ndarray, exclude_mask
    ) -> Optional[bool]:
        board = self._board
        h, w = img_bgr.shape[:2]
        radius = max(4, int(round(board.pitch * self.radius_frac)))
        for cells in self._groups:
            targets = [c for c in cells if not c.is_goal] or cells
            for cell in targets:
                cx = int(round(cell.cx))
                cy = int(round(cell.cy))
                x0 = max(0, cx - radius)
                x1 = min(w, cx + radius + 1)
                y0 = max(0, cy - radius)
                y1 = min(h, cy + radius + 1)
                if x1 <= x0 or y1 <= y0:
                    return None
                patch = img_bgr[y0:y1, x0:x1].astype(np.int16)
                target = np.array(
                    (cell.color[2], cell.color[1], cell.color[0]),
                    dtype=np.int16,
                )
                match = np.max(np.abs(patch - target), axis=2) <= self.color_tol
                if exclude_mask is not None:
                    valid = exclude_mask[y0:y1, x0:x1] == 0
                else:
                    valid = np.ones(patch.shape[:2], dtype=bool)
                if not valid.any():
                    return None
                frac = float(np.count_nonzero(match & valid)) / float(
                    np.count_nonzero(valid)
                )
                if frac >= self.min_frac:
                    return True
        return False
