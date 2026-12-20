"""Screen-image -> Board recognition.

The recognizer is theme independent.  It segments pixels that differ from
the dominant background palette, filters them into shape-sized blobs,
classifies each blob by geometry (extent, aspect, solidity) and then snaps
the blob centroids onto a regular lattice.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

import config
from puzzle import Board, Cell


Rect = Tuple[int, int, int, int]
_BODY_STRIP_ROWS = 256


# ---------------------------------------------------------------- public api
def recognize(
    img_bgr: np.ndarray,
    exclude_rects: Sequence[Rect] = (),
) -> Optional[Board]:
    """Return a Board for the given BGR screenshot, or None."""
    blobs = _detect_blobs(img_bgr, exclude_rects)
    if len(blobs) < 2:
        return None
    board = _assemble(blobs)
    if board is None or not board.is_plausible():
        return None
    return board


# -------------------------------------------------------------- blob finding
def _clamp_rect(
    rect: Rect, width: int, height: int
) -> Optional[Tuple[int, int, int, int]]:
    x, y, w, h = rect
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(width, x + w)
    y1 = min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def _pack_bgr(pixels: np.ndarray) -> np.ndarray:
    p = pixels.astype(np.uint32)
    return (p[:, 0] << 16) | (p[:, 1] << 8) | p[:, 2]


def _unpack_bgr(values: np.ndarray) -> np.ndarray:
    values = values.astype(np.uint32)
    return np.stack(
        ((values >> 16) & 255, (values >> 8) & 255, values & 255), axis=1
    ).astype(np.int16)


def _background_palette(
    img_bgr: np.ndarray, exclude_rects: Sequence[Rect] = ()
) -> np.ndarray:
    h, w = img_bgr.shape[:2]
    short = max(1, min(h, w))
    inset = min(
        max(config.BG_PALETTE_INSET_MIN, int(round(config.BG_PALETTE_INSET_FRAC * short))),
        short // 4,
    )
    band = min(
        max(config.BG_PALETTE_BAND_MIN, int(round(config.BG_PALETTE_BAND_FRAC * short))),
        max(1, short // 3),
    )
    regions = [
        (inset, inset + band, 0, w),
        (h - inset - band, h - inset, 0, w),
        (inset, h - inset, inset, inset + band),
        (inset, h - inset, w - inset - band, w - inset),
    ]

    valid = None
    if exclude_rects:
        valid = np.ones((h, w), dtype=bool)
        for rect in exclude_rects:
            clamped = _clamp_rect(rect, w, h)
            if clamped is not None:
                x0, y0, x1, y1 = clamped
                valid[y0:y1, x0:x1] = False

    parts = []
    for y0, y1, x0, x1 in regions:
        if y1 <= y0 or x1 <= x0:
            continue
        strip = img_bgr[y0:y1, x0:x1]
        if valid is not None:
            strip = strip[valid[y0:y1, x0:x1]]
        if strip.size:
            parts.append(strip.reshape(-1, 3))

    if parts:
        pixels = np.concatenate(parts, axis=0)
    else:
        pixels = img_bgr.reshape(-1, 3)

    values, counts = np.unique(_pack_bgr(pixels), return_counts=True)
    order = np.argsort(-counts)
    return _unpack_bgr(values[order[:2]])


def _min_sq_distance(pixels: np.ndarray, palette: np.ndarray) -> np.ndarray:
    best = None
    for bg in palette:
        diff = pixels - bg
        sq = diff[..., 0].astype(np.int32)
        sq *= sq
        for ch in (1, 2):
            t = diff[..., ch].astype(np.int32)
            t *= t
            sq += t
        if best is None:
            best = sq
        else:
            np.minimum(best, sq, out=best)
    return best


def _detect_blobs(
    img_bgr: np.ndarray, exclude_rects: Sequence[Rect] = ()
) -> List[dict]:
    h, w = img_bgr.shape[:2]
    total = h * w

    palette = _background_palette(img_bgr, exclude_rects)
    limit = float(config.BG_DIST_MIN) ** 2
    body = np.empty((h, w), dtype=np.uint8)
    for y0 in range(0, h, _BODY_STRIP_ROWS):
        y1 = min(h, y0 + _BODY_STRIP_ROWS)
        pixels = img_bgr[y0:y1].astype(np.int16)
        best = _min_sq_distance(pixels, palette)
        body[y0:y1] = (best > limit).astype(np.uint8)
    for rect in exclude_rects:
        clamped = _clamp_rect(rect, w, h)
        if clamped is not None:
            x0, y0, x1, y1 = clamped
            body[y0:y1, x0:x1] = 0

    num, labels, stats, centroids = cv2.connectedComponentsWithStats(body, 8)

    blobs: List[dict] = []
    for i in range(1, num):
        x, y, bw, bh, area = stats[i]
        if area < config.MIN_AREA_FRAC * total:
            continue
        if area > 0.35 * total:            # window frame / whole background
            continue
        if x <= 2 or y <= 2 or x + bw >= w - 2 or y + bh >= h - 2:
            continue
        if min(bw, bh) < config.MIN_DIM_FRAC * min(w, h):
            continue

        comp = (labels[y:y + bh, x:x + bw] == i).astype(np.uint8)
        contour = _largest_contour(comp)
        if contour is None:
            continue
        hull = cv2.convexHull(contour)
        hull_area = cv2.contourArea(hull)
        if hull_area <= 0:
            continue
        solidity = cv2.contourArea(contour) / hull_area
        if solidity < config.MIN_SOLIDITY:
            continue

        extent = area / float(bw * bh)
        aspect = bw / float(bh)
        kind = _classify(extent, aspect)

        sub = img_bgr[y:y + bh, x:x + bw]
        white_frac = _white_fraction(sub, area)
        is_goal = kind != "octagon" and (
            config.GOAL_WHITE_FRAC_LO < white_frac < config.GOAL_WHITE_FRAC_HI
        )

        if kind == "octagon":
            capacity = _count_slots(comp)
        else:
            capacity = 1

        color = _body_color(sub, comp)

        blobs.append(
            dict(
                kind=kind,
                color=color,
                capacity=capacity,
                is_goal=is_goal,
                cx=float(centroids[i][0]),
                cy=float(centroids[i][1]),
                area=int(area),
            )
        )
    return blobs


def _largest_contour(mask: np.ndarray):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    return max(contours, key=cv2.contourArea)


def _classify(extent: float, aspect: float) -> str:
    if extent > config.EXTENT_SQUARE:
        return "square"
    if extent > config.EXTENT_OCTAGON:
        return "octagon"
    if config.DIAMOND_ASPECT_LO < aspect < config.DIAMOND_ASPECT_HI:
        return "diamond"
    return "triangle"


def _white_fraction(sub_bgr: np.ndarray, area: int) -> float:
    white = sub_bgr.min(axis=2) > config.WHITE_MIN_CHANNEL
    return float(white.sum()) / max(1, area)


def _count_slots(comp: np.ndarray) -> int:
    contours, hierarchy = cv2.findContours(
        comp, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    if hierarchy is None:
        return 0
    hierarchy = hierarchy[0]
    slots = 0
    for idx, contour in enumerate(contours):
        if hierarchy[idx][3] == -1:        # outer contour
            continue
        if cv2.contourArea(contour) >= config.SLOT_MIN_AREA:
            slots += 1
    return max(1, slots)


def _body_color(sub_bgr: np.ndarray, comp: np.ndarray) -> Tuple[int, int, int]:
    pixels = sub_bgr[comp.astype(bool)]
    if pixels.size == 0:
        return (0, 0, 0)
    keep = pixels.min(axis=1) <= config.WHITE_MIN_CHANNEL
    if keep.any():
        pixels = pixels[keep]
    values, counts = np.unique(_pack_bgr(pixels), return_counts=True)
    b, g, r = _unpack_bgr(values[counts.argmax()].reshape(1))[0]
    return (int(r), int(g), int(b))


# --------------------------------------------------------------- grid layout
def _assemble(blobs: List[dict]) -> Optional[Board]:
    xs = [b["cx"] for b in blobs]
    ys = [b["cy"] for b in blobs]

    col_idx, col_means = _cluster(xs)
    row_idx, row_means = _cluster(ys)

    if not col_means or not row_means:
        return None

    rows = len(row_means)
    cols = len(col_means)

    _assign_group_colors(blobs)

    # One blob per lattice slot; on the rare duplicate keep the larger blob.
    slot_blobs: Dict[Tuple[int, int], dict] = {}
    for idx, b in enumerate(blobs):
        rc = (row_idx[idx], col_idx[idx])
        current = slot_blobs.get(rc)
        if current is None or b["area"] > current["area"]:
            slot_blobs[rc] = b

    cells: List[Cell] = []
    for new_id, ((r, c), b) in enumerate(sorted(slot_blobs.items())):
        cells.append(
            Cell(
                id=new_id,
                row=r,
                col=c,
                kind=b["kind"],
                color=b["color"],
                capacity=b["capacity"],
                is_goal=b["is_goal"],
                cx=b["cx"],
                cy=b["cy"],
            )
        )

    pitch = _pitch(col_means, row_means)
    return Board(cells=cells, rows=rows, cols=cols, pitch=pitch)


def _cluster(values: List[float]):
    if not values:
        return [], []
    order = sorted(range(len(values)), key=lambda i: values[i])
    sorted_vals = [values[i] for i in order]

    span = sorted_vals[-1] - sorted_vals[0]
    if span <= 0:
        return [0] * len(values), [float(sorted_vals[0])]

    eps = max(config.GRID_CLUSTER_MIN, config.GRID_CLUSTER_FRAC * span)
    groups: List[List[float]] = [[sorted_vals[0]]]
    for v in sorted_vals[1:]:
        if v - groups[-1][-1] > eps:
            groups.append([v])
        else:
            groups[-1].append(v)

    means = [sum(g) / len(g) for g in groups]
    indices = [0] * len(values)
    for pos, original_index in enumerate(order):
        v = sorted_vals[pos]
        indices[original_index] = min(
            range(len(means)), key=lambda gi: abs(means[gi] - v)
        )
    return indices, means


def _pitch(col_means: List[float], row_means: List[float]) -> float:
    diffs: List[float] = []
    for means in (sorted(col_means), sorted(row_means)):
        for a, b in zip(means, means[1:]):
            diffs.append(abs(b - a))
    if not diffs:
        return 0.0
    diffs.sort()
    return float(diffs[len(diffs) // 2])


def _hue(color: Tuple[int, int, int]) -> float:
    r, g, b = (v / 255.0 for v in color)
    mx, mn = max(r, g, b), min(r, g, b)
    delta = mx - mn
    if delta < 1e-6:
        return 0.0
    if mx == r:
        h = ((g - b) / delta) % 6
    elif mx == g:
        h = (b - r) / delta + 2
    else:
        h = (r - g) / delta + 4
    return h * 60.0


def _hue_dist(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def _assign_group_colors(blobs: List[dict]) -> None:
    """Group coloured blobs by exact colour and shape and give each one colour.

    Normal cells of a group share an exact flat RGB colour, while goal markers
    may use a brighter accent shade.  Normal blobs are clustered by exact
    (kind, RGB); goals are clustered the same way and then attached to the
    nearest matching normal cluster by accent hue.  Goal-only groups keep
    their own cluster.
    """
    normal_clusters: List[dict] = []
    for b in blobs:
        if b["kind"] == "octagon" or b["is_goal"]:
            continue
        key = (b["kind"], tuple(b["color"]))
        for cluster in normal_clusters:
            if cluster["key"] == key:
                cluster["members"].append(b)
                break
        else:
            normal_clusters.append({"key": key, "members": [b]})

    goal_clusters: List[dict] = []
    for b in blobs:
        if b["kind"] == "octagon" or not b["is_goal"]:
            continue
        key = (b["kind"], tuple(b["color"]))
        for cluster in goal_clusters:
            if cluster["key"] == key:
                cluster["members"].append(b)
                break
        else:
            goal_clusters.append({"key": key, "members": [b]})

    clusters = normal_clusters
    for goal_cluster in goal_clusters:
        goal_kind, goal_color = goal_cluster["key"]
        goal_hue = _hue(goal_color)
        best = None
        best_rank = None
        for cluster in normal_clusters:
            normal_kind, normal_color = cluster["key"]
            if normal_kind != goal_kind:
                continue
            goals_so_far = sum(1 for m in cluster["members"] if m["is_goal"])
            if goals_so_far + len(goal_cluster["members"]) > 2:
                continue
            exact = normal_color == goal_color
            dist = _hue_dist(goal_hue, _hue(normal_color))
            if not exact and dist > config.GOAL_HUE_MAX:
                continue
            rank = (0 if exact else 1, dist)
            if best_rank is None or rank < best_rank:
                best = cluster
                best_rank = rank
        if best is not None:
            best["members"].extend(goal_cluster["members"])
        else:
            clusters.append(
                {
                    "key": goal_cluster["key"],
                    "members": list(goal_cluster["members"]),
                }
            )

    for cluster in clusters:
        members = cluster["members"]
        # The normal (non-goal) shade is what the game draws solution lines in.
        pool = [b["color"] for b in members if not b["is_goal"]] or [
            b["color"] for b in members
        ]
        values, counts = np.unique(np.array(pool), axis=0, return_counts=True)
        rep = tuple(int(v) for v in values[counts.argmax()])
        for b in members:
            b["color"] = rep
