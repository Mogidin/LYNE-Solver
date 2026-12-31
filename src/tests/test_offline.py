"""Offline validation on the bundled screenshots.

Run with:
    ./.venv/Scripts/python.exe tests/test_offline.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
for path in (ROOT, TESTS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from formatting import format_duration  # noqa: E402
from overlay_mask import build_overlay_mask  # noqa: E402
from recognizer import recognize  # noqa: E402
from solver import Solver, solve_board  # noqa: E402
from validation import validate_solution  # noqa: E402
from watcher import SolvedWatcher  # noqa: E402

IMAGES = ROOT / "images"
THEMES = IMAGES / "theme"


def main():
    files = IMAGES.glob("*.png")
    solved_count = 0
    for path in files:
        img = cv2.imread(str(path))
        assert img is not None, f"cannot read {path}"
        board = recognize(img)

        if path.stem in {"B25s", "B25x"}:
            assert board is None, f"{path.name} should not recognize as puzzle"
            continue

        assert board is not None, f"{path.name}: no board recognized"
        assert board.is_plausible(), f"{path.name}: implausible board"

        for kind, cells in board.groups_by_kind().items():
            assert all(c.kind == kind for c in cells), (
                f"{path.name}: mixed shape in group"
            )

        result = solve_board(board)
        assert result.ok and result.solution is not None, (
            f"{path.name}: no solution ({result.status.value})"
        )
        assert result.nodes > 0, f"{path.name}: nodes not reported"
        validate_solution(board, result.solution)
        solved_count += 1
        print(f"OK {path.name:10s} {board.cols}x{board.rows}")

    # Recognition spot-checks for the canonical board.
    b25 = recognize(cv2.imread(str(IMAGES / "B25.png")))
    assert b25.rows == 4 and b25.cols == 3
    assert sorted(c.capacity for c in b25.cells if c.is_neutral) == [2, 2, 2]
    assert sum(1 for c in b25.cells if c.is_goal) == 6
    # Direct Solver call must produce a fully validated solution too.
    direct_result = Solver(b25).solve()
    assert direct_result.ok and direct_result.solution is not None
    direct = direct_result.solution
    validate_solution(b25, direct)

    # All theme variants of the same level must produce the same board structure.
    def z20_signature(board):
        geometry = tuple(
            sorted(
                (c.row, c.col, c.kind, c.capacity, c.is_goal)
                for c in board.cells
            )
        )
        groups = tuple(
            sorted(
                (
                    tuple(sorted((c.row, c.col) for c in cells)),
                    tuple(sorted((c.row, c.col) for c in cells if c.is_goal)),
                )
                for cells in board.groups_by_kind().values()
            )
        )
        return geometry, groups

    signatures = set()
    theme_files = THEMES.glob("*.png")
    assert theme_files, "no theme screenshots found"
    for path in theme_files:
        name = path.stem
        img = cv2.imread(str(path))
        assert img is not None, f"cannot read {path}"
        board = recognize(img)
        assert board is not None, f"{name}: no board recognized"
        assert board.is_plausible(), f"{name}: implausible board"
        assert (board.rows, board.cols) == (4, 8)
        assert len(board.cells) == 32
        groups = board.groups_by_kind()
        assert sorted(len(cells) for cells in groups.values()) == [7, 7, 9]
        assert all(
            sum(1 for c in cells if c.is_goal) == 2
            for cells in groups.values()
        )
        octagons = [c for c in board.cells if c.is_neutral]
        assert len(octagons) == 9
        assert sorted(c.capacity for c in octagons) == [2, 2, 2, 2, 2, 3, 3, 3, 4]
        result = solve_board(board)
        assert result.ok and result.solution is not None, (
            f"{path.name}: no solution ({result.status.value})"
        )
        assert result.nodes > 0, f"{path.name}: nodes not reported"
        validate_solution(board, result.solution)
        signatures.add(z20_signature(board))
        solved_count += 1
        print(f"OK {path.name:10s} {board.cols}x{board.rows}")
    assert len(signatures) == 1, "themes recognized differently"

    # Cell-colour watcher separates unsolved, partial and fully solved boards.
    b25_img = cv2.imread(str(IMAGES / "B25.png"))
    b25s_img = cv2.imread(str(IMAGES / "B25s.png"))
    b25x_img = cv2.imread(str(IMAGES / "B25x.png"))
    b25_mask = build_overlay_mask(b25_img.shape[:2], b25, direct)
    watcher = SolvedWatcher()
    watcher.reset(b25)
    assert not watcher.update(b25_img)
    assert not watcher.update(b25s_img)
    assert not watcher.update(b25x_img)
    assert watcher.update(b25x_img)
    watcher.reset(b25)
    assert not watcher.update(b25_img, b25_mask)
    assert not watcher.update(b25x_img, b25_mask)
    assert watcher.update(b25x_img, b25_mask)

    # A fully masked target cell must not be treated as a missing colour.
    full_mask = np.full(b25_img.shape[:2], 255, dtype=np.uint8)
    watcher.reset(b25)
    assert not watcher.update(b25x_img, full_mask)
    assert not watcher.update(b25x_img, full_mask)

    # Panel pixels are excluded from both palette sampling and blob detection.
    panel_rect = (480, 8, 320, 64)
    panel_img = b25_img.copy()
    cv2.rectangle(
        panel_img,
        (panel_rect[0], panel_rect[1]),
        (panel_rect[0] + panel_rect[2] - 1, panel_rect[1] + panel_rect[3] - 1),
        (235, 235, 235),
        -1,
    )
    cv2.rectangle(
        panel_img,
        (panel_rect[0], panel_rect[1]),
        (panel_rect[0] + panel_rect[2] - 1, panel_rect[1] + panel_rect[3] - 1),
        (70, 70, 70),
        2,
    )
    masked = recognize(panel_img, exclude_rects=[panel_rect])
    assert masked is not None
    assert (masked.rows, masked.cols) == (b25.rows, b25.cols)
    assert z20_signature(masked) == z20_signature(b25)

    assert format_duration(594) == "594 ms"
    assert format_duration(1234) == "1.23 s"

    print(f"\nAll checks passed ({solved_count} puzzles solved and validated).")


if __name__ == "__main__":
    main()
