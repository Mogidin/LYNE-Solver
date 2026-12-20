"""Board / cell data model shared by the recognizer, solver and overlay."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

RGB = Tuple[int, int, int]


@dataclass
class Cell:
    id: int
    row: int
    col: int
    kind: str          # 'triangle' | 'square' | 'diamond' | 'octagon'
    color: RGB         # representative RGB of the shape body
    capacity: int      # allowed traversals (octagon slots; 1 otherwise)
    is_goal: bool      # start / end marker (white inner)
    cx: float          # pixel anchor (shape centroid)
    cy: float

    @property
    def is_neutral(self) -> bool:
        return self.kind == "octagon"

    @property
    def display_symbol(self) -> str:
        symbol = self.kind[0].lower()
        if self.is_goal:
            symbol = symbol.upper()
        return symbol


@dataclass
class Board:
    cells: List[Cell]
    rows: int
    cols: int
    pitch: float

    by_id: Dict[int, Cell] = field(init=False)
    by_rc: Dict[Tuple[int, int], Cell] = field(init=False)

    def __post_init__(self) -> None:
        self.by_id = {c.id: c for c in self.cells}
        self.by_rc = {(c.row, c.col): c for c in self.cells}

    def adjacent(self, cell: Cell) -> List[Cell]:
        out: List[Cell] = []
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                other = self.by_rc.get((cell.row + dr, cell.col + dc))
                if other is not None:
                    out.append(other)
        return out

    def colored_groups(self) -> Dict[RGB, List[Cell]]:
        groups: Dict[RGB, List[Cell]] = {}
        for c in self.cells:
            if not c.is_neutral:
                groups.setdefault(c.color, []).append(c)
        return groups

    def is_plausible(self) -> bool:
        """Every colour must have exactly two goals and at least two cells."""
        groups = self.colored_groups()
        if not groups:
            return False
        for cells in groups.values():
            if len(cells) < 2:
                return False
            if sum(1 for c in cells if c.is_goal) != 2:
                return False
        return True

    def describe(self) -> str:
        lines = []
        for r in range(self.rows):
            row = []
            for c in range(self.cols):
                cell = self.by_rc.get((r, c))
                if cell is None:
                    row.append("   .   ")
                else:
                    tag = cell.display_symbol
                    if cell.is_neutral:
                        tag += str(cell.capacity)
                    row.append(f" {tag:^5s} ")
            lines.append("|".join(row))
        return "\n".join(lines)
