"""LYNE puzzle solver.

Model
-----
* Coloured cells are grouped by RGB colour.  Each colour forms one path
  between its two goal cells that visits every cell of that colour once.
* Octagons are neutral cells with ``capacity`` = number of dots.  A path may
  pass through an octagon several times; each visit consumes one unit of
  capacity shared across all colours.  Every octagon must be used exactly
  ``capacity`` times in a valid solution.
* Every edge may be used once overall; crossing diagonal edges are mutually
  exclusive.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, FrozenSet, List, Optional, Tuple

from puzzle import Board, Cell


class SolveStatus(Enum):
    SOLVED = "solved"
    NO_SOLUTION = "no_solution"


@dataclass(frozen=True)
class SolveResult:
    status: SolveStatus
    solution: Optional[Dict[tuple, List[Cell]]] = None
    nodes: int = 0

    @property
    def ok(self) -> bool:
        return self.status is SolveStatus.SOLVED and self.solution is not None


class _AttemptLimitReached(Exception):
    pass


_PROBE_NODE_LIMIT = 256
_GROUP_ORDERS = ("desc", "asc")


@dataclass(frozen=True)
class _Strategy:
    group_order: str
    reverse_colors: FrozenSet[tuple]


def _ordered_group_items(groups, group_order: str):
    ordered = sorted(groups.items(), key=lambda kv: len(kv[1]))
    ordered.reverse()
    if group_order == "asc":
        ordered = sorted(ordered, key=lambda kv: len(kv[1]))
    return ordered


def _strategy_priority(
    strategy: _Strategy,
    sizes: Dict[tuple, int],
    min_size: int,
    max_size: int,
) -> tuple:
    flips = strategy.reverse_colors
    order_rank = 0 if strategy.group_order == "asc" else 1
    group_count = len(sizes)
    if group_count == 1:
        return (0 if flips else 1, 0, ())
    if group_count == 2:
        if not flips:
            return (0 if order_rank == 0 else 3, 0, ())
        if len(flips) == 1:
            color = next(iter(flips))
            if sizes[color] == max_size:
                return (1 if order_rank == 1 else 2, 0, ())
            return (4 if order_rank == 1 else 5, 0, ())
        return (6 if order_rank == 1 else 7, 0, ())

    if len(flips) == 1:
        color = next(iter(flips))
        if sizes[color] == min_size:
            return (0 if order_rank == 0 else 2, 0, ())
        return (4 + order_rank, sizes[color], ())
    if not flips:
        return (1 if order_rank == 0 else 3, 0, ())
    if len(flips) == group_count:
        return (6 + order_rank, 0, ())
    return (
        8 + order_rank,
        len(flips),
        tuple(sorted(sizes[color] for color in flips)),
    )


def _strategies(
    board: Board,
) -> Tuple[List[_Strategy], List[_Strategy]]:
    groups = board.colored_groups()
    colors = tuple(groups)
    if not colors:
        fallback = [_Strategy("desc", frozenset())]
        return fallback, fallback

    sizes = {color: len(groups[color]) for color in colors}
    min_size = min(sizes.values())
    max_size = max(sizes.values())
    if len(colors) <= 3:
        flip_sets = [
            frozenset(
                colors[index]
                for index in range(len(colors))
                if mask & (1 << index)
            )
            for mask in range(1 << len(colors))
        ]
    else:
        flip_sets = [frozenset(), frozenset(colors)]
        flip_sets.extend(frozenset((color,)) for color in colors)

    flip_sets = list(dict.fromkeys(flip_sets))
    seen = set()
    unique: List[_Strategy] = []
    for group_order in _GROUP_ORDERS:
        ordered_colors = tuple(
            color for color, _ in _ordered_group_items(groups, group_order)
        )
        for flips in flip_sets:
            key = tuple((color, color in flips) for color in ordered_colors)
            if key in seen:
                continue
            seen.add(key)
            unique.append(_Strategy(group_order, flips))

    probe = sorted(
        unique,
        key=lambda strategy: (
            0 if not strategy.reverse_colors else 1,
            _strategy_priority(strategy, sizes, min_size, max_size),
        ),
    )
    priority = sorted(
        unique,
        key=lambda strategy: _strategy_priority(
            strategy, sizes, min_size, max_size
        ),
    )
    return probe, priority


def _attempt_plan(board: Board) -> List[Tuple[_Strategy, Optional[int]]]:
    probe, priority = _strategies(board)
    attempts = [(strategy, _PROBE_NODE_LIMIT) for strategy in probe]
    group_count = len(board.colored_groups())
    if group_count <= 1:
        if len(priority) >= 2:
            attempts.extend(
                [
                    (priority[0], 16_384),
                    (priority[1], 32_768),
                    (priority[0], 131_072),
                    (priority[1], 131_072),
                ]
            )
        else:
            attempts.append((priority[0], 131_072))
    else:
        caps = (
            (32_768, 65_536, 65_536, 131_072)
            if group_count == 2
            else (131_072, 65_536, 65_536, 131_072)
        )
        attempts.extend(zip(priority, caps))
    attempts.append((priority[0], None))
    return attempts


@dataclass(frozen=True)
class _Group:
    color: tuple
    cell_ids: Tuple[int, ...]
    start_id: int
    end_id: int
    other_ids: Tuple[int, ...]


class Solver:
    def __init__(
        self,
        board: Board,
        group_order: str = "desc",
        *,
        reverse_colors: Optional[FrozenSet[tuple]] = None,
        _node_cap: Optional[int] = None,
    ):
        self.board = board
        self.group_order = group_order
        self._reverse_colors = reverse_colors or frozenset()
        self._node_cap = _node_cap
        self._nodes = 0

        self._size = 0
        self._groups: List[_Group] = []
        self._neutral: List[bool] = []
        self._neutral_ids: List[int] = []
        self._color: List[Optional[tuple]] = []
        self._adj: List[List[Tuple[int, int, int]]] = []
        self._edge_count = 0
        self._cap: List[int] = []
        self._used = bytearray()

        self._paths: List[List[int]] = []
        self.solution: Optional[Dict[tuple, List[Cell]]] = None

        self._group_indices: Dict[tuple, int] = {}
        self._group_masks: List[int] = []
        self._group_adj: List[
            List[Optional[List[Tuple[int, int, int]]]]
        ] = []

    # ------------------------------------------------------------------ api
    def solve(self) -> SolveResult:
        if not self.board.is_plausible():
            return SolveResult(SolveStatus.NO_SOLUTION)

        self._nodes = 0
        self.solution = None
        self._prepare()

        self._cap = [0] * self._size
        for cell in self.board.cells:
            self._cap[cell.id] = cell.capacity if cell.is_neutral else 1
        self._used = bytearray(self._edge_count)
        self._paths = [[] for _ in self._groups]

        if self._solve_group(0):
            return SolveResult(
                SolveStatus.SOLVED, self.solution, self._nodes
            )
        return SolveResult(SolveStatus.NO_SOLUTION, nodes=self._nodes)

    # ------------------------------------------------------------- internals
    def _prepare(self) -> None:
        cells = self.board.cells
        self._size = max((c.id for c in cells), default=-1) + 1

        self._neutral = [False] * self._size
        self._neutral_ids = []
        self._color: List[Optional[tuple]] = [None] * self._size
        for cell in cells:
            neutral = cell.is_neutral
            self._neutral[cell.id] = neutral
            if neutral:
                self._neutral_ids.append(cell.id)
            else:
                self._color[cell.id] = cell.color

        groups = self.board.colored_groups()
        ordered = _ordered_group_items(groups, self.group_order)
        self._groups = []
        for color, group_cells in ordered:
            goals = [c for c in group_cells if c.is_goal]
            if len(goals) < 2:
                self._groups = []
                return
            if color in self._reverse_colors:
                start, end = goals[1], goals[0]
            else:
                start, end = goals[0], goals[1]
            ids = tuple(c.id for c in group_cells)
            self._groups.append(
                _Group(
                    color=color,
                    cell_ids=ids,
                    start_id=start.id,
                    end_id=end.id,
                    other_ids=tuple(cid for cid in ids if cid != end.id),
                )
            )

        edge_ids: Dict[Tuple[int, int], int] = {}
        edges: List[Tuple[int, int]] = []
        for cell in cells:
            for other in self.board.adjacent(cell):
                key = (cell.id, other.id)
                if key[0] > key[1]:
                    key = (key[1], key[0])
                if key not in edge_ids:
                    edge_ids[key] = len(edges)
                    edges.append(key)

        cross_ids = [-1] * len(edges)
        for edge_id, (a_id, b_id) in enumerate(edges):
            cross_ids[edge_id] = self._cross_edge_id(
                self.board.by_id[a_id], self.board.by_id[b_id], edge_ids
            )

        self._adj = [[] for _ in range(self._size)]
        for cell in cells:
            for other in self.board.adjacent(cell):
                key = (cell.id, other.id)
                if key[0] > key[1]:
                    key = (key[1], key[0])
                edge_id = edge_ids[key]
                self._adj[cell.id].append(
                    (other.id, edge_id, cross_ids[edge_id])
                )
        self._edge_count = len(edges)

        self._group_indices = {
            group.color: index for index, group in enumerate(self._groups)
        }
        self._group_masks = []
        self._group_adj = []
        for group in self._groups:
            mask = 0
            for cell_id in group.cell_ids:
                mask |= 1 << cell_id
            self._group_masks.append(mask)

            group_ids = set(group.cell_ids)
            table: List[Optional[List[Tuple[int, int, int]]]] = [
                None
            ] * self._size
            for node_id in list(self._neutral_ids) + list(group.cell_ids):
                table[node_id] = [
                    (other_id, edge_id, cross_id)
                    for other_id, edge_id, cross_id in self._adj[node_id]
                    if self._neutral[other_id] or other_id in group_ids
                ]
            self._group_adj.append(table)

    def _solve_group(self, index: int) -> bool:
        if index >= len(self._groups):
            return all(self._cap[cid] == 0 for cid in self._neutral_ids)

        group = self._groups[index]
        self._cap[group.start_id] -= 1
        self._paths[index] = [group.start_id]
        if self._route(index, group.start_id, group):
            return True
        self._paths[index] = []
        self._cap[group.start_id] += 1
        return False

    def _route(
        self,
        group_index: int,
        cur_id: int,
        group: _Group,
    ) -> bool:
        self._nodes += 1
        if self._node_cap is not None and self._nodes > self._node_cap:
            raise _AttemptLimitReached

        if cur_id == group.end_id:
            if all(self._cap[cid] == 0 for cid in group.cell_ids):
                if self._solve_group(group_index + 1):
                    self._store_solution()
                    return True
            return False

        path = self._paths[group_index]
        for cand_id, edge_id in self._candidates(cur_id, group):
            self._used[edge_id] = 1
            self._cap[cand_id] -= 1
            path.append(cand_id)

            if (
                self._feasible(cand_id, group)
                and self._still_connected(cand_id, group)
                and self._route(group_index, cand_id, group)
            ):
                return True

            path.pop()
            self._cap[cand_id] += 1
            self._used[edge_id] = 0

        return False

    def _candidates(
        self,
        cur_id: int,
        group: _Group,
    ) -> List[Tuple[int, int]]:
        others_complete = True
        for cid in group.other_ids:
            if self._cap[cid] != 0:
                others_complete = False
                break

        out: List[Tuple[int, int]] = []
        used = self._used
        cap = self._cap
        neutral = self._neutral
        colors = self._color
        color = group.color
        for other_id, edge_id, cross_id in self._adj[cur_id]:
            if not neutral[other_id] and colors[other_id] != color:
                continue
            if cap[other_id] <= 0:
                continue
            if other_id == group.end_id and not others_complete:
                continue
            if used[edge_id] or (cross_id >= 0 and used[cross_id]):
                continue
            out.append((other_id, edge_id))

        out.sort(
            key=lambda item: -(
                self._cap[item[0]] + (1 if self._neutral[item[0]] else 0)
            )
        )
        return out

    def _available(
        self, node_id: int, cur_id: int, color: Optional[tuple]
    ) -> int:
        count = 0
        used = self._used
        cap = self._cap
        neutral = self._neutral
        colors = self._color
        for other_id, edge_id, cross_id in self._adj[node_id]:
            if color is not None and not neutral[other_id] and colors[other_id] != color:
                continue
            if other_id != cur_id and cap[other_id] <= 0:
                continue
            if used[edge_id] or (cross_id >= 0 and used[cross_id]):
                continue
            count += 1
        return count

    def _feasible(self, cur_id: int, group: _Group) -> bool:
        for cell_id in self._neutral_ids:
            remaining = self._cap[cell_id]
            if remaining < 0:
                return False
            need = 2 * remaining + (1 if cur_id == cell_id else 0)
            if need and self._available(cell_id, cur_id, None) < need:
                return False

        color = group.color
        for cell_id in group.cell_ids:
            if self._cap[cell_id] <= 0:
                continue
            need = 1 if cell_id == group.end_id else 2
            if self._available(cell_id, cur_id, color) < need:
                return False

        index = self._group_indices.get(group.color)
        if index is not None and index + 1 < len(self._groups):
            if not self._future_groups_connected(index + 1):
                return False
        return True

    def _still_connected(self, cur_id: int, group: _Group) -> bool:
        targets = 0
        for cid in group.cell_ids:
            if self._cap[cid] > 0:
                targets |= 1 << cid
        if not targets:
            return True

        used = self._used
        cap = self._cap
        neutral = self._neutral
        colors = self._color
        color = group.color
        seen = 1 << cur_id
        found = targets & seen
        if found == targets:
            return True
        stack = [cur_id]
        while stack:
            node_id = stack.pop()
            for other_id, edge_id, cross_id in self._adj[node_id]:
                bit = 1 << other_id
                if seen & bit:
                    continue
                if not neutral[other_id] and colors[other_id] != color:
                    continue
                if cap[other_id] <= 0:
                    continue
                if used[edge_id] or (cross_id >= 0 and used[cross_id]):
                    continue
                seen |= bit
                stack.append(other_id)
                if targets & bit:
                    found |= bit
                    if found == targets:
                        return True
        return found == targets

    def _future_groups_connected(self, start_index: int) -> bool:
        used = self._used
        cap = self._cap
        neutral = self._neutral
        for index in range(start_index, len(self._groups)):
            targets = self._group_masks[index]
            if targets == 0:
                continue
            start = (targets & -targets).bit_length() - 1
            seen = 1 << start
            found = targets & seen
            if found == targets:
                continue

            table = self._group_adj[index]
            stack = [start]
            while stack and found != targets:
                node_id = stack.pop()
                for other_id, edge_id, cross_id in table[node_id]:
                    bit = 1 << other_id
                    if seen & bit:
                        continue
                    if neutral[other_id] and cap[other_id] <= 0:
                        continue
                    if used[edge_id] or (cross_id >= 0 and used[cross_id]):
                        continue
                    seen |= bit
                    stack.append(other_id)
                    if targets & bit:
                        found |= bit
            if found != targets:
                return False
        return True

    def _cross_edge_id(
        self,
        a: Cell,
        b: Cell,
        edge_ids: Dict[Tuple[int, int], int],
    ) -> int:
        if abs(a.row - b.row) != 1 or abs(a.col - b.col) != 1:
            return -1
        c = self.board.by_rc.get((a.row, b.col))
        d = self.board.by_rc.get((b.row, a.col))
        if c is None or d is None:
            return -1
        key = (c.id, d.id)
        if key[0] > key[1]:
            key = (key[1], key[0])
        return edge_ids.get(key, -1)

    def _store_solution(self) -> None:
        by_id = self.board.by_id
        self.solution = {
            group.color: [by_id[i] for i in self._paths[index]]
            for index, group in enumerate(self._groups)
        }


def solve_board(board: Board) -> SolveResult:
    total_nodes = 0
    for strategy, phase_limit in _attempt_plan(board):
        solver = Solver(
            board,
            group_order=strategy.group_order,
            reverse_colors=strategy.reverse_colors,
            _node_cap=phase_limit,
        )
        try:
            result = solver.solve()
        except _AttemptLimitReached:
            total_nodes += solver._nodes
            continue

        total_nodes += result.nodes
        if result.ok:
            return SolveResult(
                SolveStatus.SOLVED, result.solution, total_nodes
            )
        return SolveResult(SolveStatus.NO_SOLUTION, nodes=total_nodes)

    raise RuntimeError("solver phase limits exhausted")
