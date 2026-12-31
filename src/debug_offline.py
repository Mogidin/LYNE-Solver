"""Offline harness: recognize + solve screenshot files, optionally render.

Usage:
    python debug_offline.py images/B25.png [more.png ...]
"""

from __future__ import annotations

import os
import sys
import time

import cv2

import config
from recognizer import recognize
from solver import solve_board


def draw_solution(img, board, solution):
    out = img.copy()
    width = max(config.OVERLAY_MIN_WIDTH, int(board.pitch * config.OVERLAY_LINE_FRAC))
    for path in solution.values():
        color = path[0].color
        bgr = (color[2], color[1], color[0])
        pts = [(int(round(c.cx)), int(round(c.cy))) for c in path]
        for a, b in zip(pts, pts[1:]):
            cv2.line(out, a, b, bgr, width, cv2.LINE_AA)
    for cell in board.cells:
        cv2.circle(out, (int(cell.cx), int(cell.cy)), 4, (0, 255, 0), -1)
    return out


def main(paths):
    for path in paths:
        img = cv2.imread(path)
        if img is None:
            print(f"{path}: cannot read")
            continue
        t0 = time.perf_counter()
        board = recognize(img)
        dt = (time.perf_counter() - t0) * 1000
        print(f"==== {path}  recognize={dt:.0f}ms")
        if board is None:
            print("  no board")
            continue
        print(f"  grid {board.cols}x{board.rows} pitch={board.pitch:.0f}")
        print(board.describe())

        t1 = time.perf_counter()
        result = solve_board(board)
        dt = (time.perf_counter() - t1) * 1000
        if not result.ok or result.solution is None:
            print(
                f"  NO SOLUTION ({dt:.0f}ms, {result.nodes} nodes, "
                f"{result.status.value})"
            )
            continue
        solution = result.solution
        print(f"  solved in {dt:.0f}ms ({result.nodes} nodes)")
        for route in solution.values():
            seq = " ".join(f"({c.col},{c.row})" for c in route)
            print(f"    {route[0].display_symbol}: {seq}")

        out = draw_solution(img, board, solution)
        out_path = "_out_" + os.path.basename(path)
        if cv2.imwrite(out_path, out):
            print(f"  wrote {out_path}")
        else:
            print(f"  FAILED to write {out_path}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["images/B25.png"])
