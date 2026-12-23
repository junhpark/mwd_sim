"""The site and the rig of a scenario as a screen draws them (docs/PHASE5.md, design 4).

Pure functions of a scenario: the kind of site, the shape of the bench or of the
opening, every hole, the kind of rig and the lengths of its rods. The screen draws
what it is given; it does not work out a site from a pattern.

Coordinates are east-north-up in metres, directions are unit vectors
(docs/PHYSICS.md §1.1). Sizes under ``display`` and the sizes of an opening that a
pattern does not give are drawing values: they are not specifications of a machine or
of a mine, and nothing is computed from them.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from mwd_sim.config import Scenario
from mwd_sim.drilling.pattern import Hole, generate_holes
from mwd_sim.report.view import six

SITE_KINDS = ("bench", "drift", "fan")
# The rig that works a site of each kind: a surface drill rig, a face jumbo, a longhole rig.
RIG_KINDS = {"bench": "surface", "drift": "jumbo", "fan": "longhole"}

# Drawing sizes of a rig by kind: body (length, width, height), boom, and what the
# feed is longer than its stroke by.
_RIG_DISPLAY: dict[str, dict[str, Any]] = {
    "surface": {"body_m": (7.0, 3.4, 2.8), "boom_length_m": 0.0, "feed_margin_m": 1.6},
    "jumbo": {"body_m": (7.5, 2.2, 2.3), "boom_length_m": 4.0, "feed_margin_m": 1.2},
    "longhole": {"body_m": (6.0, 2.0, 2.1), "boom_length_m": 1.6, "feed_margin_m": 0.9},
}
# Drawing sizes of an opening where the pattern does not give them.
_FACE_SIDE_M = 0.75  # between the outer holes of a face and the walls
_FACE_ROOF_M = 0.6
_FACE_FLOOR_M = 1.0
_FAN_WIDTH_M = 4.5  # the drift that a fan is drilled from
_FAN_HEIGHT_M = 3.8
_OPEN_LENGTH_M = 18.0  # how much of the opening is drawn
_BENCH_GAP_M = 3.0  # between the first holes and the free face, where no burden is given
_STEEP_DEG = 45.0  # holes closer to the vertical than this are bench holes


def _vec(values: Any) -> list[float]:
    """Coordinates or components to a micrometre; no negative zero."""
    return [round(float(v), 6) + 0.0 for v in values]


def _unit(vector: np.ndarray, fallback: tuple[float, float, float]) -> np.ndarray:
    length = float(np.linalg.norm(vector))
    return vector / length if length > 1e-9 else np.asarray(fallback, dtype=float)


def _one_collar(holes: list[Hole]) -> bool:
    first = np.asarray(holes[0].collar_m)
    return len(holes) > 1 and all(np.allclose(hole.collar_m, first) for hole in holes)


def site_kind(pattern_type: str, holes: list[Hole]) -> str:
    """``bench``, ``drift`` or ``fan``: by the kind of pattern, and for a list of
    holes by their directions (several holes from one point are a fan, holes close to
    the vertical downward are bench holes, the others are holes of a face)."""
    known = {"bench_grid": "bench", "face_parallel": "drift", "fan": "fan"}
    if pattern_type in known:
        return known[pattern_type]
    if _one_collar(holes) and any(hole.direction != holes[0].direction for hole in holes):
        return "fan"
    steep = float(np.mean([hole.theta_deg for hole in holes])) < _STEEP_DEG
    return "bench" if steep else "drift"


def _bench(cfg: Scenario, holes: list[Hole]) -> dict[str, Any]:
    """The bench: its top, the level in front of it and the free face before the
    first row (a vertical plane; the normal points out of the rock)."""
    origin = cfg.geology.grid.origin_m
    collars = np.array([hole.collar_m for hole in holes])
    toes = np.array([hole.toe_m for hole in holes])
    top = float(collars[:, 2].max())
    floor = max(float(origin[2]), float(toes[:, 2].min()))
    gap = getattr(cfg.pattern, "burden_m", _BENCH_GAP_M)
    south = max(float(origin[1]), float(collars[:, 1].min()) - gap)
    middle = float(collars[:, 0].mean())
    return {
        "top_z_m": six(top),
        "floor_z_m": six(floor),
        "face": {"point_m": _vec((middle, south, top)), "normal": [0.0, -1.0, 0.0]},
    }


def _opening(
    axis: np.ndarray, centre: np.ndarray, width: float, floor: float, roof: float
) -> dict[str, Any]:
    across = np.array([axis[1], -axis[0], 0.0])  # to the right, looking along the axis
    return {
        "axis": _vec(axis),
        "across": _vec(across),
        "centre_m": _vec((centre[0], centre[1], floor)),
        "width_m": six(width),
        "floor_z_m": six(floor),
        "roof_z_m": six(roof),
        "length_m": _OPEN_LENGTH_M,
    }


def _drift(holes: list[Hole]) -> dict[str, Any]:
    """The drift before a face: it runs along the holes and ends at the face, which
    the collars lie on. The section is that of the collars with room around them."""
    directions = np.array([hole.direction for hole in holes])
    axis = _unit(directions.mean(axis=0) * (1.0, 1.0, 0.0), (1.0, 0.0, 0.0))
    across = np.array([axis[1], -axis[0], 0.0])
    collars = np.array([hole.collar_m for hole in holes])
    side = collars @ across
    along = float((collars @ axis).mean())
    middle = 0.5 * (float(side.min()) + float(side.max()))
    centre = along * axis + middle * across
    floor = float(collars[:, 2].min()) - _FACE_FLOOR_M
    roof = float(collars[:, 2].max()) + _FACE_ROOF_M
    width = float(side.max() - side.min()) + 2.0 * _FACE_SIDE_M
    face_point = (centre[0], centre[1], 0.5 * (floor + roof))
    return _opening(axis, centre, width, floor, roof) | {
        "face": {"point_m": _vec(face_point), "normal": _vec(-axis)}
    }


def _fan(holes: list[Hole]) -> dict[str, Any]:
    """The drift that a fan is drilled from: it runs across the plane of the fan, and
    the point of the fan is on its roof (or on its floor, for a fan that points down),
    so that every hole is in rock from its start."""
    directions = np.array([hole.direction for hole in holes])
    normal = np.zeros(3)
    for i in range(len(directions)):
        for j in range(i + 1, len(directions)):
            cross = np.cross(directions[i], directions[j])
            if np.linalg.norm(cross) > np.linalg.norm(normal):
                normal = cross
    mean = directions.mean(axis=0)
    flat = _unit(mean * (1.0, 1.0, 0.0), (1.0, 0.0, 0.0))
    axis = _unit(normal * (1.0, 1.0, 0.0), (flat[1], -flat[0], 0.0))
    if axis[0] < 0 or (axis[0] == 0 and axis[1] < 0):
        axis = -axis  # one of the two ways along the drift, always the same one
    pivot = np.asarray(holes[0].collar_m, dtype=float)
    upward = float(mean[2]) >= 0.0
    roof = float(pivot[2]) if upward else float(pivot[2]) + _FAN_HEIGHT_M
    floor = roof - _FAN_HEIGHT_M
    return _opening(axis, pivot, _FAN_WIDTH_M, floor, roof) | {"pivot_m": _vec(pivot)}


def site(cfg: Scenario, holes: list[Hole] | None = None) -> dict[str, Any]:
    """The site of a scenario: kind, the block of rock, the shape of the bench or of
    the opening, and all holes in pattern order."""
    if holes is None:
        holes = generate_holes(cfg.pattern, cfg.config_ids)
    kind = site_kind(cfg.pattern.type, holes)
    grid = cfg.geology.grid
    geometry = {"bench": lambda: _bench(cfg, holes), "drift": lambda: _drift(holes)}.get(
        kind, lambda: _fan(holes)
    )()
    return {
        "kind": kind,
        "bounds": {"origin_m": _vec(grid.origin_m), "size_m": _vec(grid.size_m)},
        "geometry": geometry,
        "holes": [
            {
                "hole_id": hole.hole_id,
                "index": hole.index,
                "collar_m": _vec(hole.collar_m),
                "direction": _vec(hole.direction),
                "length_m": six(hole.length_m),
                "theta_deg": six(hole.theta_deg),
                "az_deg": six(hole.az_deg),
            }
            for hole in holes
        ],
    }


def rig(cfg: Scenario, kind: str, holes: list[Hole] | None = None) -> dict[str, Any]:
    """The rig of the first equipment configuration for a site of ``kind``: what it
    is, how it drills, the lengths of its rods (None: the hole is drilled in one pass),
    how long a connection takes (None: no time) and the bit diameter. ``display`` holds
    drawing sizes only."""
    if holes is None:
        holes = generate_holes(cfg.pattern, cfg.config_ids)
    config = cfg.rig_configs()[0]
    string = config.actual.string
    rod = string.rod_length_m
    first = string.first_rod_length_m if string.first_rod_length_m is not None else rod
    change = cfg.effects.rod_change
    longest = max(hole.length_m for hole in holes)
    stroke = longest if rod is None else max(rod, first or rod)
    rig_kind = RIG_KINDS[kind]
    display = _RIG_DISPLAY[rig_kind]
    return {
        "kind": rig_kind,
        "method": config.method,
        "config_id": config.config_id,
        "rod_length_m": six(rod),
        "first_rod_length_m": six(first),
        "rod_change_s": six(change.time_s) if change.enabled and rod is not None else None,
        "bit_diameter_m": six(config.bit_d_m),
        "display": {
            "stroke_m": six(stroke),  # how far the head travels on the feed
            "feed_length_m": six(stroke + display["feed_margin_m"]),
            "body_m": list(display["body_m"]),
            "boom_length_m": display["boom_length_m"],
        },
    }


def describe(cfg: Scenario) -> dict[str, Any]:
    """``site`` and ``rig`` of a scenario."""
    holes = generate_holes(cfg.pattern, cfg.config_ids)
    described = site(cfg, holes)
    return {"site": described, "rig": rig(cfg, described["kind"], holes)}


def card_values(cfg: Scenario) -> dict[str, Any]:
    """What a site card says of its scenario: the kind of site and of rig, the method,
    the number of holes and their lengths."""
    holes = generate_holes(cfg.pattern, cfg.config_ids)
    kind = site_kind(cfg.pattern.type, holes)
    lengths = [hole.length_m for hole in holes]
    return {
        "name": cfg.name,
        "site_kind": kind,
        "rig_kind": RIG_KINDS[kind],
        "method": cfg.equipment[0].method,
        "holes": len(holes),
        "hole_length_m": [six(min(lengths)), six(max(lengths))],
    }


def rock_marks(
    dz_m: float, unit_id: np.ndarray, is_void: np.ndarray, unit_names: tuple[str, ...]
) -> list[dict[str, Any]]:
    """Where the rock along a hole changes (truth): every boundary between two units
    and every void, by depth, named as the truth events of a run name them. The rock
    is given step by step along the hole; step ``k`` is from ``k dz`` to ``(k+1) dz``."""
    unit = np.asarray(unit_id)
    void = np.asarray(is_void, dtype=bool)
    marks: list[dict[str, Any]] = []
    for k in np.flatnonzero(np.diff(unit) != 0) + 1:
        cause = f"{unit_names[int(unit[k - 1])]}>{unit_names[int(unit[k])]}"
        marks.append({"type": "unit_boundary", "md_m": six(k * dz_m), "cause": cause})
    edges = np.flatnonzero(np.diff(np.concatenate(([False], void, [False])).astype(int)))
    for first, after in zip(edges[::2], edges[1::2], strict=True):
        marks.append({"type": "void", "md_m": six(first * dz_m), "md_end_m": six(after * dz_m)})
    return sorted(marks, key=lambda mark: mark["md_m"])
