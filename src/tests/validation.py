"""Shared solution validation for offline and stress tests."""

from __future__ import annotations


def validate_solution(board, solution):
    groups = board.colored_groups()
    assert set(solution) == set(groups), "solution colours mismatch"

    used_edges = set()
    for color, cells in groups.items():
        path = solution[color]
        ids = [c.id for c in path]
        group_ids = {c.id for c in cells}
        colored_ids = [c.id for c in path if not c.is_neutral]
        assert len(colored_ids) == len(set(colored_ids)), "repeated coloured cell in path"
        assert group_ids.issubset(set(ids)), "path does not cover colour"
        assert all(
            board.by_id[i].is_neutral for i in set(ids) - group_ids
        ), "path visits a foreign colour"
        assert path[0].is_goal and path[-1].is_goal, "path must start/end at goals"
        assert path[0].color == color and path[-1].color == color
        for a, b in zip(path, path[1:]):
            assert abs(a.row - b.row) <= 1 and abs(a.col - b.col) <= 1
            assert (a.row, a.col) != (b.row, b.col)
            edge = frozenset((a.id, b.id))
            assert edge not in used_edges, "edge reused"
            used_edges.add(edge)
            if abs(a.row - b.row) == 1 and abs(a.col - b.col) == 1:
                c = board.by_rc.get((a.row, b.col))
                d = board.by_rc.get((b.row, a.col))
                if c and d:
                    assert frozenset((c.id, d.id)) not in used_edges, "crossing"

    usage = {}
    for path in solution.values():
        for cell in path:
            if cell.is_neutral:
                usage[cell.id] = usage.get(cell.id, 0) + 1
    for cell in board.cells:
        if not cell.is_neutral:
            continue
        n = usage.get(cell.id, 0)
        assert n <= cell.capacity, "octagon over capacity"
        assert n == cell.capacity, "octagon not full"

    return True
