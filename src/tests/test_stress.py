"""Stress validation on the hard/*.png screenshots.

Run with:
    ./.venv/Scripts/python.exe tests/test_stress.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
for path in (ROOT, TESTS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from formatting import format_duration  # noqa: E402
from recognizer import recognize  # noqa: E402
from solver import SolveStatus, solve_board  # noqa: E402
from validation import validate_solution  # noqa: E402

IMAGES = ROOT / "images"
HARD = IMAGES / "hard"


def main():
    files = HARD.glob("*.png")
    if not files:
        print("No stress puzzles found.")
        return

    solved_count = 0
    for path in files:
        img = cv2.imread(str(path))
        assert img is not None, f"cannot read {path}"
        board = recognize(img)
        assert board is not None, f"{path.name}: no board recognized"
        assert board.is_plausible(), f"{path.name}: implausible board"

        started = time.perf_counter()
        result = solve_board(board)
        elapsed_ms = int(round((time.perf_counter() - started) * 1000))
        assert result.status is SolveStatus.SOLVED and result.solution is not None, (
            f"{path.name}: {result.status.value}"
        )
        validate_solution(board, result.solution)
        solved_count += 1
        print(
            f"OK {path.name:14s} {board.cols}x{board.rows} "
            f"{format_duration(elapsed_ms)}"
        )

    print(f"\nAll checks passed ({solved_count} stress puzzles solved and validated).")


if __name__ == "__main__":
    main()
