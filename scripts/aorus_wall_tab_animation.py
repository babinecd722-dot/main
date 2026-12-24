#!/usr/bin/env python3
"""Generate, validate, and install the native Telegram-style Wall tab Lottie animations.

Creates:
- patches/assets/animations/TabWall.json        (512x512 @ 60fps, Interface 2.0 & Classic)
- patches/assets/max/lottie/AorusMaxTabWall.json (40x40  @ 60fps, MAX interface)

Design language:
- Pure monochrome filled vector silhouettes ([0, 0, 0, 1], zero track mattes, zero strokes)
  so LottieComponent (Interface 2.0) and AnimatedStickerNode (Classic & MAX) tint them
  cleanly across all themes and RGB ink modes.
- Optical weight matches native TabChats (289x250 in 512x512) and MAX AorusMaxTabChats
  (29x29 in 40x40).
- Multi-layered native Telegram choreography (42 frames @ 60fps = 0.70s):
  1. Grounded squash-and-stretch hop on the house root.
  2. Staggered playful roof + chimney lift and hat-tip tilt with snug settle.
  3. Subtle counter-tilt on the house body with arched doorway cutout.
  4. Two tiny chimney smoke puffs that emerge during the hop, drift up-right, and
     dissolve cleanly before the final frame (frame 0 == frame 42).
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STANDARD_ASSET = ROOT / "patches/assets/animations/TabWall.json"
MAX_ASSET = ROOT / "patches/assets/max/lottie/AorusMaxTabWall.json"

# Kappa constant for circular arcs using cubic Beziers.
_KAPPA = 0.5522847498


def _r(val: float) -> float:
    return round(float(val), 3)


def _rounded_poly_path(points: list[tuple[float, float]], radii: list[float]) -> dict[str, Any]:
    """Build a closed Lottie Bezier path from polygon vertices with per-vertex corner radii."""
    assert len(points) == len(radii) and len(points) >= 3
    n = len(points)
    v: list[list[float]] = []
    i_t: list[list[float]] = []
    o_t: list[list[float]] = []

    for idx in range(n):
        p_prev = points[(idx - 1) % n]
        p_curr = points[idx]
        p_next = points[(idx + 1) % n]
        rad = radii[idx]

        v1x, v1y = p_prev[0] - p_curr[0], p_prev[1] - p_curr[1]
        v2x, v2y = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
        len1 = math.hypot(v1x, v1y)
        len2 = math.hypot(v2x, v2y)
        if rad <= 0.001 or len1 <= 1e-6 or len2 <= 1e-6:
            v.append([_r(p_curr[0]), _r(p_curr[1])])
            i_t.append([0.0, 0.0])
            o_t.append([0.0, 0.0])
            continue

        u1x, u1y = v1x / len1, v1y / len1
        u2x, u2y = v2x / len2, v2y / len2
        dot = max(-0.9999, min(0.9999, u1x * u2x + u1y * u2y))
        half_angle = math.acos(dot) * 0.5
        tan_half = math.tan(half_angle)
        if tan_half <= 1e-6:
            v.append([_r(p_curr[0]), _r(p_curr[1])])
            i_t.append([0.0, 0.0])
            o_t.append([0.0, 0.0])
            continue

        dist = min(rad / tan_half, len1 * 0.45, len2 * 0.45)
        eff_r = dist * tan_half
        # Cubic Bezier handle length for circular arc of sweep (pi - 2 * half_angle)
        sweep = math.pi - 2.0 * half_angle
        handle = (4.0 / 3.0) * math.tan(sweep / 4.0) * eff_r

        p_in = (p_curr[0] + u1x * dist, p_curr[1] + u1y * dist)
        p_out = (p_curr[0] + u2x * dist, p_curr[1] + u2y * dist)

        # Tangent entering p_in is straight from previous segment (in-tangent = 0),
        # leaving p_in curves toward p_curr along -u1.
        v.append([_r(p_in[0]), _r(p_in[1])])
        i_t.append([0.0, 0.0])
        o_t.append([_r(-u1x * handle), _r(-u1y * handle)])

        # Entering p_out curves from p_curr along -u2, leaving straight to next segment.
        v.append([_r(p_out[0]), _r(p_out[1])])
        i_t.append([_r(-u2x * handle), _r(-u2y * handle)])
        o_t.append([0.0, 0.0])

    return {"i": i_t, "o": o_t, "v": v, "c": True}


def _circle_path(cx: float, cy: float, radius: float) -> dict[str, Any]:
    k = radius * _KAPPA
    v = [
        [_r(cx), _r(cy - radius)],
        [_r(cx + radius), _r(cy)],
        [_r(cx), _r(cy + radius)],
        [_r(cx - radius), _r(cy)],
    ]
    i_t = [
        [_r(-k), 0.0],
        [0.0, _r(-k)],
        [_r(k), 0.0],
        [0.0, _r(k)],
    ]
    o_t = [
        [_r(k), 0.0],
        [0.0, _r(k)],
        [_r(-k), 0.0],
        [0.0, _r(-k)],
    ]
    return {"i": i_t, "o": o_t, "v": v, "c": True}


def _walls_with_doorway_path(scale: float) -> dict[str, Any]:
    """Filled house body with a softly arched doorway carved directly out of the bottom edge.

    Coordinates are relative to the icon center (0, 0) in 512x512 units, multiplied by `scale`.
    """
    s = scale
    # Pentagon top sits snugly under the roof (overlapping the roof base so resting frame has zero gap),
    # while still looking clean and gabled when the roof lifts during the tap hop.
    # Clockwise outer contour with integrated semicircular-arched doorway cutout at the bottom center:
    w = 108.0 * s
    bottom_y = 124.0 * s
    eave_y = -18.0 * s
    peak_y = -104.0 * s
    door_w = 33.0 * s
    door_arch_y = 52.0 * s  # spring line of semicircular arch; crown is at y = +19*s for crystal clarity at 24pt
    door_r = door_w
    arch_k = door_r * _KAPPA
    corner_r = 25.0 * s
    corner_k = corner_r * _KAPPA
    foot_r = 8.0 * s
    foot_k = foot_r * _KAPPA
    peak_r = 14.0 * s

    # Top peak rounded with gentle tangents
    v = [
        # 0: Peak top
        [0.0, _r(peak_y)],
        # 1: Right upper eave
        [_r(w), _r(eave_y)],
        # 2: Right wall before bottom-right corner
        [_r(w), _r(bottom_y - corner_r)],
        # 3: Bottom-right after corner
        [_r(w - corner_r), _r(bottom_y)],
        # 4: Right doorway bottom corner (before curving up)
        [_r(door_w + foot_r), _r(bottom_y)],
        # 5: Right doorway vertical start
        [_r(door_w), _r(bottom_y - foot_r)],
        # 6: Right doorway arch spring
        [_r(door_w), _r(door_arch_y)],
        # 7: Doorway arch crown
        [0.0, _r(door_arch_y - door_r)],
        # 8: Left doorway arch spring
        [_r(-door_w), _r(door_arch_y)],
        # 9: Left doorway vertical end
        [_r(-door_w), _r(bottom_y - foot_r)],
        # 10: Left doorway bottom corner
        [_r(-door_w - foot_r), _r(bottom_y)],
        # 11: Bottom-left after corner
        [_r(-w + corner_r), _r(bottom_y)],
        # 12: Left wall before bottom-left corner
        [_r(-w), _r(bottom_y - corner_r)],
        # 13: Left upper eave
        [_r(-w), _r(eave_y)],
    ]
    i_t = [
        [_r(-peak_r), _r(peak_r * 0.82)],      # 0
        [0.0, 0.0],                             # 1
        [0.0, 0.0],                             # 2
        [_r(corner_k), 0.0],                    # 3
        [0.0, 0.0],                             # 4
        [0.0, _r(foot_k)],                      # 5
        [0.0, 0.0],                             # 6
        [_r(arch_k), 0.0],                      # 7
        [0.0, _r(-arch_k)],                     # 8
        [0.0, 0.0],                             # 9
        [_r(foot_k), 0.0],                      # 10
        [0.0, 0.0],                             # 11
        [0.0, _r(corner_k)],                    # 12
        [0.0, 0.0],                             # 13
    ]
    o_t = [
        [_r(peak_r), _r(peak_r * 0.82)],       # 0
        [0.0, 0.0],                             # 1
        [0.0, _r(corner_k)],                    # 2
        [0.0, 0.0],                             # 3
        [_r(-foot_k), 0.0],                     # 4
        [0.0, 0.0],                             # 5
        [0.0, _r(-arch_k)],                     # 6
        [_r(-arch_k), 0.0],                     # 7
        [0.0, 0.0],                             # 8
        [0.0, _r(foot_k)],                      # 9
        [0.0, 0.0],                             # 10
        [_r(-corner_k), 0.0],                   # 11
        [0.0, 0.0],                             # 12
        [0.0, 0.0],                             # 13
    ]
    return {"i": i_t, "o": o_t, "v": v, "c": True}


def _roof_chevron_path(scale: float) -> dict[str, Any]:
    """Thick rounded-tip gabled roof chevron that sits snugly over the walls."""
    s = scale
    pts = [
        (0.0 * s, -134.0 * s),     # outer apex
        (148.0 * s, -12.0 * s),    # right eave outer tip
        (126.0 * s, 14.0 * s),     # right eave inner tip
        (0.0 * s, -90.0 * s),      # inner apex (overlaps wall peak_y=-104 by 14u at rest)
        (-126.0 * s, 14.0 * s),    # left eave inner tip
        (-148.0 * s, -12.0 * s),   # left eave outer tip
    ]
    radii = [
        20.0 * s,
        15.0 * s,
        15.0 * s,
        10.0 * s,
        15.0 * s,
        15.0 * s,
    ]
    return _rounded_poly_path(pts, radii)


def _chimney_path(scale: float) -> dict[str, Any]:
    """Cozy rounded chimney rising cleanly from the right slope of the roof."""
    s = scale
    pts = [
        (58.0 * s, -114.0 * s),
        (95.0 * s, -114.0 * s),
        (95.0 * s, -44.0 * s),
        (58.0 * s, -68.0 * s),
    ]
    radii = [
        10.0 * s,
        10.0 * s,
        4.0 * s,
        4.0 * s,
    ]
    return _rounded_poly_path(pts, radii)


def _shape_group(name: str, paths: list[dict[str, Any]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for idx, path in enumerate(paths):
        items.append({
            "ind": idx,
            "ty": "sh",
            "ix": idx + 1,
            "ks": {"a": 0, "k": path, "ix": 2},
            "nm": f"Path {idx + 1}",
            "hd": False,
        })
    items.append({
        "ty": "fl",
        "c": {"a": 0, "k": [0, 0, 0, 1], "ix": 4},
        "o": {"a": 0, "k": 100, "ix": 5},
        "r": 1,
        "bm": 0,
        "nm": "Fill 1",
        "hd": False,
    })
    items.append({
        "ty": "tr",
        "p": {"a": 0, "k": [0, 0], "ix": 2},
        "a": {"a": 0, "k": [0, 0], "ix": 1},
        "s": {"a": 0, "k": [100, 100], "ix": 3},
        "r": {"a": 0, "k": 0, "ix": 6},
        "o": {"a": 0, "k": 100, "ix": 7},
        "sk": {"a": 0, "k": 0, "ix": 4},
        "sa": {"a": 0, "k": 0, "ix": 5},
        "nm": "Transform",
    })
    return {
        "ty": "gr",
        "it": items,
        "nm": name,
        "np": len(items),
        "cix": 2,
        "bm": 0,
        "ix": 1,
        "hd": False,
    }


def _kf_scalar(frames: list[tuple[int, float, tuple[float, float, float, float] | None]], ix: int) -> dict[str, Any]:
    """Build animated scalar property (rotation or opacity)."""
    kfs = []
    for idx, (t, val, ease) in enumerate(frames):
        entry: dict[str, Any] = {"t": t, "s": [_r(val)]}
        if idx < len(frames) - 1:
            ox, oy, ix_e, iy_e = ease or (0.33, 0.0, 0.67, 1.0)
            entry["o"] = {"x": [ox], "y": [oy]}
            entry["i"] = {"x": [ix_e], "y": [iy_e]}
        kfs.append(entry)
    return {"a": 1, "k": kfs, "ix": ix}


def _kf_scale(frames: list[tuple[int, float, float, tuple[float, float, float, float] | None]], ix: int = 6) -> dict[str, Any]:
    kfs = []
    for idx, (t, sx, sy, ease) in enumerate(frames):
        entry: dict[str, Any] = {"t": t, "s": [_r(sx), _r(sy), 100]}
        if idx < len(frames) - 1:
            ox, oy, ix_e, iy_e = ease or (0.33, 0.0, 0.67, 1.0)
            entry["o"] = {"x": [ox, ox, ox], "y": [oy, oy, oy]}
            entry["i"] = {"x": [ix_e, ix_e, ix_e], "y": [iy_e, iy_e, iy_e]}
        kfs.append(entry)
    return {"a": 1, "k": kfs, "ix": ix}


def _kf_pos(frames: list[tuple[int, float, float, tuple[float, float, float, float] | None]], ix: int = 2) -> dict[str, Any]:
    kfs = []
    for idx, (t, px, py, ease) in enumerate(frames):
        entry: dict[str, Any] = {"t": t, "s": [_r(px), _r(py), 0]}
        if idx < len(frames) - 1:
            ox, oy, ix_e, iy_e = ease or (0.33, 0.0, 0.67, 1.0)
            entry["o"] = {"x": ox, "y": oy}
            entry["i"] = {"x": ix_e, "y": iy_e}
            entry["to"] = [0, 0, 0]
            entry["ti"] = [0, 0, 0]
        kfs.append(entry)
    return {"a": 1, "k": kfs, "ix": ix}


def build_wall_lottie(canvas_size: int, art_scale: float, name: str, motion_scale: float = 1.0, y_bias: float = 0.0) -> dict[str, Any]:
    """Construct a complete Lottie JSON for the Wall tab icon.

    `art_scale` scales canonical 512x512 coordinates into `canvas_size`:
    - 1.00  for 512x512 native Telegram (296x258 icon, matching TabChats 289x250)
    - 0.088 for 40x40 MAX interface     (26.0x22.7 icon, matching MAX tabs with crisp headroom)
    """
    c = canvas_size * 0.5
    s = art_scale
    m = art_scale * motion_scale
    op = 42

    # Grounded baseline pivot at y = +118*s relative to icon center so squash-and-stretch
    # anchors on the house's feet rather than floating from the midpoint.
    pivot_y = 118.0 * s
    root_x = c
    root_y = c + pivot_y + y_bias

    # Native Telegram snappy eases (all X strictly within [0.0, 1.0]).
    e_in_out = (0.35, 0.0, 0.35, 1.0)
    e_snap_up = (0.25, 0.0, 0.25, 1.0)
    e_drop = (0.42, 0.0, 0.55, 1.0)
    e_settle = (0.30, 0.0, 0.30, 1.0)
    e_puff_out = (0.18, 0.0, 0.40, 1.0)

    # Layer 1: HouseRoot Null (squash-and-stretch grounded hop)
    root_layer = {
        "ddd": 0,
        "ind": 1,
        "ty": 3,
        "nm": "HouseRoot",
        "sr": 1,
        "ks": {
            "o": {"a": 0, "k": 0, "ix": 11},
            "r": _kf_scalar([
                (0, 0.0, e_in_out),
                (6, -2.0, e_snap_up),
                (15, 2.8, e_drop),
                (25, -1.3, e_settle),
                (33, 0.5, e_settle),
                (42, 0.0, None),
            ], ix=10),
            "p": _kf_pos([
                (0, root_x, root_y, e_in_out),
                (6, root_x, root_y + 9.0 * m, e_snap_up),
                (15, root_x, root_y - 28.0 * m, e_drop),
                (25, root_x, root_y + 6.0 * m, e_settle),
                (33, root_x, root_y - 3.0 * m, e_settle),
                (42, root_x, root_y, None),
            ], ix=2),
            "a": {"a": 0, "k": [0, 0, 0], "ix": 1},
            "s": _kf_scale([
                (0, 100.0, 100.0, e_in_out),
                (6, 110.0, 88.0, e_snap_up),
                (15, 93.0, 108.0, e_drop),
                (25, 105.5, 94.5, e_settle),
                (33, 98.5, 101.5, e_settle),
                (42, 100.0, 100.0, None),
            ], ix=6),
        },
        "ao": 0,
        "ip": 0,
        "op": op,
        "st": 0,
        "bm": 0,
    }

    # Layer 2: Smoke Puff 1 — launches cleanly ABOVE the chimney as the roof snaps back down (frames 17..35)
    # so it NEVER merges into a blob with the lifted chimney at peak height!
    chim_x = 77.0 * s
    chim_y = -138.0 * s - pivot_y
    puff1_layer = {
        "ddd": 0,
        "ind": 2,
        "ty": 4,
        "nm": "SmokePuff1",
        "parent": 1,
        "sr": 1,
        "ks": {
            "o": _kf_scalar([
                (0, 0.0, e_in_out),
                (16, 0.0, e_puff_out),
                (20, 100.0, e_in_out),
                (29, 85.0, e_in_out),
                (36, 0.0, e_in_out),
                (42, 0.0, None),
            ], ix=11),
            "r": {"a": 0, "k": 0, "ix": 10},
            "p": _kf_pos([
                (0, chim_x, chim_y, e_in_out),
                (16, chim_x + 2.0 * m, chim_y - 12.0 * m, e_puff_out),
                (23, chim_x + 14.0 * m, chim_y - 34.0 * m, e_in_out),
                (30, chim_x + 26.0 * m, chim_y - 52.0 * m, e_in_out),
                (36, chim_x + 34.0 * m, chim_y - 62.0 * m, e_in_out),
                (42, chim_x, chim_y, None),
            ], ix=2),
            "a": {"a": 0, "k": [0, 0, 0], "ix": 1},
            "s": _kf_scale([
                (0, 0.0, 0.0, e_in_out),
                (16, 0.0, 0.0, e_puff_out),
                (22, 112.0, 112.0, e_in_out),
                (30, 92.0, 92.0, e_in_out),
                (36, 18.0, 18.0, e_in_out),
                (42, 0.0, 0.0, None),
            ], ix=6),
        },
        "ao": 0,
        "shapes": [_shape_group("Puff1", [_circle_path(0.0, 0.0, 16.0 * s)])],
        "ip": 0,
        "op": op,
        "st": 0,
        "bm": 0,
    }

    # Layer 3: Smoke Puff 2 — smaller trailing puff (frames 20..39)
    puff2_layer = {
        "ddd": 0,
        "ind": 3,
        "ty": 4,
        "nm": "SmokePuff2",
        "parent": 1,
        "sr": 1,
        "ks": {
            "o": _kf_scalar([
                (0, 0.0, e_in_out),
                (20, 0.0, e_puff_out),
                (24, 100.0, e_in_out),
                (32, 82.0, e_in_out),
                (39, 0.0, e_in_out),
                (42, 0.0, None),
            ], ix=11),
            "r": {"a": 0, "k": 0, "ix": 10},
            "p": _kf_pos([
                (0, chim_x - 2.0 * s, chim_y + 4.0 * m, e_in_out),
                (20, chim_x - 2.0 * s, chim_y - 2.0 * m, e_puff_out),
                (27, chim_x + 6.0 * m, chim_y - 20.0 * m, e_in_out),
                (34, chim_x + 16.0 * m, chim_y - 36.0 * m, e_in_out),
                (39, chim_x + 22.0 * m, chim_y - 44.0 * m, e_in_out),
                (42, chim_x - 2.0 * s, chim_y + 4.0 * m, None),
            ], ix=2),
            "a": {"a": 0, "k": [0, 0, 0], "ix": 1},
            "s": _kf_scale([
                (0, 0.0, 0.0, e_in_out),
                (20, 0.0, 0.0, e_puff_out),
                (26, 110.0, 110.0, e_in_out),
                (33, 86.0, 86.0, e_in_out),
                (39, 15.0, 15.0, e_in_out),
                (42, 0.0, 0.0, None),
            ], ix=6),
        },
        "ao": 0,
        "shapes": [_shape_group("Puff2", [_circle_path(0.0, 0.0, 10.5 * s)])],
        "ip": 0,
        "op": op,
        "st": 0,
        "bm": 0,
    }

    # Layer 4: Roof + Chimney (pops up with a crisp, symmetric breathing gap & gentle hat-tip, then snaps home)
    roof_anchor_y = -70.0 * s
    roof_pos_y = -pivot_y + roof_anchor_y
    roof_layer = {
        "ddd": 0,
        "ind": 4,
        "ty": 4,
        "nm": "RoofAndChimney",
        "parent": 1,
        "sr": 1,
        "ks": {
            "o": {"a": 0, "k": 100, "ix": 11},
            "r": _kf_scalar([
                (0, 0.0, e_in_out),
                (6, 1.5, e_snap_up),
                (17, -6.0, e_drop),
                (27, 2.8, e_settle),
                (35, -0.8, e_settle),
                (42, 0.0, None),
            ], ix=10),
            "p": _kf_pos([
                (0, 0.0, roof_pos_y, e_in_out),
                (6, 0.0, roof_pos_y + 4.0 * m, e_snap_up),
                (17, -1.0 * m, roof_pos_y - 32.0 * m, e_drop),
                (27, 0.0, roof_pos_y + 2.0 * m, e_settle),
                (35, 0.0, roof_pos_y - 1.5 * m, e_settle),
                (42, 0.0, roof_pos_y, None),
            ], ix=2),
            "a": {"a": 0, "k": [0, _r(roof_anchor_y), 0], "ix": 1},
            "s": _kf_scale([
                (0, 100.0, 100.0, e_in_out),
                (6, 102.5, 97.5, e_snap_up),
                (17, 104.0, 104.0, e_drop),
                (27, 101.5, 98.5, e_settle),
                (42, 100.0, 100.0, None),
            ], ix=6),
        },
        "ao": 0,
        "shapes": [
            _shape_group("Roof", [_roof_chevron_path(s)]),
            _shape_group("Chimney", [_chimney_path(s)]),
        ],
        "ip": 0,
        "op": op,
        "st": 0,
        "bm": 0,
    }

    # Layer 5: House Walls + Arched Doorway (subtle counter-tilt against the roof)
    walls_layer = {
        "ddd": 0,
        "ind": 5,
        "ty": 4,
        "nm": "HouseWalls",
        "parent": 1,
        "sr": 1,
        "ks": {
            "o": {"a": 0, "k": 100, "ix": 11},
            "r": _kf_scalar([
                (0, 0.0, e_in_out),
                (15, 1.6, e_drop),
                (26, -1.0, e_settle),
                (42, 0.0, None),
            ], ix=10),
            "p": {"a": 0, "k": [0, 0, 0], "ix": 2},
            "a": {"a": 0, "k": [0, _r(pivot_y), 0], "ix": 1},
            "s": {"a": 0, "k": [100, 100, 100], "ix": 6},
        },
        "ao": 0,
        "shapes": [
            _shape_group("Walls", [_walls_with_doorway_path(s)]),
        ],
        "ip": 0,
        "op": op,
        "st": 0,
        "bm": 0,
    }

    return {
        "v": "5.7.4",
        "fr": 60,
        "ip": 0,
        "op": op,
        "w": canvas_size,
        "h": canvas_size,
        "nm": name,
        "ddd": 0,
        "assets": [],
        "layers": [root_layer, puff1_layer, puff2_layer, roof_layer, walls_layer],
        "markers": [],
    }


# ---------------------------------------------------------------------------
# Exact Lottie evaluator + validator + antialiased Pillow frame renderer
# ---------------------------------------------------------------------------

def _cubic_bezier_1d(t: float, p1: float, p2: float) -> float:
    u = 1.0 - t
    return 3.0 * u * u * t * p1 + 3.0 * u * t * t * p2 + t * t * t


def _solve_easing(u: float, ox: float, oy: float, ix: float, iy: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(20):
        mid = 0.5 * (lo + hi)
        if _cubic_bezier_1d(mid, ox, ix) < u:
            lo = mid
        else:
            hi = mid
    return _cubic_bezier_1d(0.5 * (lo + hi), oy, iy)


def _eval_prop(prop: dict[str, Any], frame: float) -> Any:
    if prop.get("a", 0) == 0:
        return prop["k"]
    kfs = prop["k"]
    if frame <= kfs[0]["t"]:
        return kfs[0]["s"]
    if frame >= kfs[-1]["t"]:
        return kfs[-1]["s"]
    for idx in range(len(kfs) - 1):
        k0, k1 = kfs[idx], kfs[idx + 1]
        if k0["t"] <= frame <= k1["t"]:
            dt = k1["t"] - k0["t"]
            u = 0.0 if dt == 0 else (frame - k0["t"]) / dt
            s0, s1 = k0["s"], k1["s"]
            ox = k0["o"]["x"]
            oy = k0["o"]["y"]
            ix = k0["i"]["x"]
            iy = k0["i"]["y"]
            if isinstance(ox, list):
                out = []
                for j in range(len(s0)):
                    e = _solve_easing(u, ox[min(j, len(ox) - 1)], oy[min(j, len(oy) - 1)],
                                      ix[min(j, len(ix) - 1)], iy[min(j, len(iy) - 1)])
                    out.append(s0[j] + (s1[j] - s0[j]) * e)
                return out
            else:
                e = _solve_easing(u, ox, oy, ix, iy)
                return [s0[j] + (s1[j] - s0[j]) * e for j in range(len(s0))]
    return kfs[-1]["s"]


def _mat_mul(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    # 2D affine matrix (a00, a01, a02, a10, a11, a12)
    return (
        a[0] * b[0] + a[1] * b[3],
        a[0] * b[1] + a[1] * b[4],
        a[0] * b[2] + a[1] * b[5] + a[2],
        a[3] * b[0] + a[4] * b[3],
        a[3] * b[1] + a[4] * b[4],
        a[3] * b[2] + a[4] * b[5] + a[5],
    )


def _ks_matrix(ks: dict[str, Any], frame: float) -> tuple[float, ...]:
    p = _eval_prop(ks.get("p", {"a": 0, "k": [0, 0, 0]}), frame)
    a = _eval_prop(ks.get("a", {"a": 0, "k": [0, 0, 0]}), frame)
    s = _eval_prop(ks.get("s", {"a": 0, "k": [100, 100, 100]}), frame)
    r = _eval_prop(ks.get("r", {"a": 0, "k": 0}), frame)
    if isinstance(r, list):
        r = r[0]
    rad = math.radians(r)
    cos_r, sin_r = math.cos(rad), math.sin(rad)
    sx, sy = s[0] / 100.0, s[1] / 100.0

    # T(p) * R(r) * S(s) * T(-a)
    m_tp = (1.0, 0.0, p[0], 0.0, 1.0, p[1])
    m_r = (cos_r, -sin_r, 0.0, sin_r, cos_r, 0.0)
    m_s = (sx, 0.0, 0.0, 0.0, sy, 0.0)
    m_ta = (1.0, 0.0, -a[0], 0.0, 1.0, -a[1])
    return _mat_mul(_mat_mul(_mat_mul(m_tp, m_r), m_s), m_ta)


def _sample_bezier_path(path_data: dict[str, Any], steps_per_seg: int = 16) -> list[tuple[float, float]]:
    verts = path_data["v"]
    ins = path_data["i"]
    outs = path_data["o"]
    closed = path_data.get("c", False)
    n = len(verts)
    seg_count = n if closed else n - 1
    poly: list[tuple[float, float]] = []
    for idx in range(seg_count):
        j = (idx + 1) % n
        p0 = verts[idx]
        p3 = verts[j]
        p1 = [p0[0] + outs[idx][0], p0[1] + outs[idx][1]]
        p2 = [p3[0] + ins[j][0], p3[1] + ins[j][1]]
        for k in range(steps_per_seg):
            t = k / steps_per_seg
            u = 1.0 - t
            x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
            y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
            poly.append((x, y))
    return poly


def _apply_mat(m: tuple[float, ...], pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    return [(m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]) for x, y in pts]


def _collect_frame_polygons(data: dict[str, Any], frame: float) -> list[tuple[list[tuple[float, float]], float]]:
    by_ind = {layer["ind"]: layer for layer in data["layers"]}
    cache: dict[int, tuple[float, ...]] = {}

    def layer_mat(ind: int) -> tuple[float, ...]:
        if ind in cache:
            return cache[ind]
        L = by_ind[ind]
        m = _ks_matrix(L["ks"], frame)
        if "parent" in L:
            m = _mat_mul(layer_mat(L["parent"]), m)
        cache[ind] = m
        return m

    result: list[tuple[list[tuple[float, float]], float]] = []
    for L in reversed(data["layers"]):
        if L.get("ty") != 4:
            continue
        if frame < L.get("ip", 0) or frame > L.get("op", data["op"]):
            continue
        o_val = _eval_prop(L["ks"].get("o", {"a": 0, "k": 100}), frame)
        opacity = (o_val[0] if isinstance(o_val, list) else o_val) / 100.0
        if opacity <= 0.005:
            continue
        m_layer = layer_mat(L["ind"])
        for grp in L.get("shapes", []):
            if grp.get("ty") != "gr":
                continue
            tr_item = next((it for it in grp.get("it", []) if it.get("ty") == "tr"), None)
            m_grp = _mat_mul(m_layer, _ks_matrix(tr_item, frame)) if tr_item else m_layer
            for it in grp.get("it", []):
                if it.get("ty") == "sh":
                    ks_sh = it["ks"]
                    path_obj = ks_sh["k"][0]["s"][0] if ks_sh.get("a") == 1 else ks_sh["k"]
                    pts = _sample_bezier_path(path_obj)
                    result.append((_apply_mat(m_grp, pts), opacity))
    return result


def validate_wall_lottie(data: dict[str, Any], expected_size: int) -> None:
    assert data["w"] == expected_size and data["h"] == expected_size, f"bad canvas size: {data['w']}x{data['h']}"
    assert data["fr"] == 60 and data["ip"] == 0 and data["op"] > 0
    for L in data["layers"]:
        assert "tt" not in L and "td" not in L, f"track matte forbidden on {L.get('nm')}"
        ks = L["ks"]
        for prop_name in ("p", "s", "r", "o"):
            prop = ks.get(prop_name)
            if not prop or prop.get("a") != 1:
                continue
            kfs = prop["k"]
            assert kfs[0]["s"] == kfs[-1]["s"], f"Layer {L['nm']}.{prop_name} start != end ({kfs[0]['s']} != {kfs[-1]['s']})"
            for kf in kfs[:-1]:
                for key in ("i", "o"):
                    xs = kf[key]["x"]
                    for x in (xs if isinstance(xs, list) else [xs]):
                        assert 0.0 <= x <= 1.0, f"easing x out of [0,1]: {x}"
    # Verify zero clipping across every single integer frame
    margin = expected_size * 0.02
    for f in range(0, data["op"] + 1):
        polys = _collect_frame_polygons(data, float(f))
        assert polys, f"empty frame {f}"
        for pts, op_alpha in polys:
            if op_alpha <= 0.01:
                continue
            for x, y in pts:
                assert margin <= x <= expected_size - margin, f"frame {f} x={x:.2f} clips canvas {expected_size}"
                assert margin <= y <= expected_size - margin, f"frame {f} y={y:.2f} clips canvas {expected_size}"


def render_preview_png(out_path: Path, scratch_dir: Path) -> None:
    from PIL import Image, ImageDraw

    tab_wall = json.loads(STANDARD_ASSET.read_text(encoding="utf-8"))
    max_wall = json.loads(MAX_ASSET.read_text(encoding="utf-8"))
    tab_chats_path = scratch_dir / "TabChats.json"
    tab_settings_path = scratch_dir / "TabSettings.json"
    max_chats_path = ROOT / "patches/assets/max/lottie/AorusMaxTabChats.json"

    def render_tile(data: dict[str, Any], frame: float, tile_px: int, color=(22, 24, 28), bg=(246, 247, 250)) -> Image.Image:
        ss = 4
        big = tile_px * ss
        img = Image.new("RGBA", (big, big), (*bg, 255))
        scale = big / float(data["w"])
        polys = _collect_frame_polygons(data, frame)
        for pts, alpha in polys:
            layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            draw = ImageDraw.Draw(layer)
            scaled = [(x * scale, y * scale) for x, y in pts]
            draw.polygon(scaled, fill=(color[0], color[1], color[2], int(round(alpha * 255))))
            img = Image.alpha_composite(img, layer)
        return img.resize((tile_px, tile_px), Image.Resampling.LANCZOS)

    tile = 140
    pad = 12
    cols = 6
    rows = 4
    sheet = Image.new("RGB", (cols * (tile + pad) + pad, rows * (tile + pad + 20) + pad), (232, 235, 242))
    draw = ImageDraw.Draw(sheet)

    def place(row: int, col: int, tile_img: Image.Image, label: str) -> None:
        x = pad + col * (tile + pad)
        y = pad + row * (tile + pad + 20)
        sheet.paste(tile_img.convert("RGB"), (x, y))
        draw.rectangle([x, y, x + tile - 1, y + tile - 1], outline=(205, 210, 220))
        draw.text((x + 4, y + tile + 3), label, fill=(40, 45, 55))

    # Row 0: Optical size comparison at rest (TabChats, TabSettings, TabWall f0, TabWall f42, MaxChats, MaxWall f0)
    if tab_chats_path.is_file():
        place(0, 0, render_tile(json.loads(tab_chats_path.read_text()), 0, tile), "TabChats f0")
    if tab_settings_path.is_file():
        place(0, 1, render_tile(json.loads(tab_settings_path.read_text()), 0, tile), "TabSettings f0")
    place(0, 2, render_tile(tab_wall, 0, tile, color=(0, 122, 255)), "TabWall f0")
    place(0, 3, render_tile(tab_wall, 42, tile, color=(0, 122, 255)), "TabWall f42")
    if max_chats_path.is_file():
        place(0, 4, render_tile(json.loads(max_chats_path.read_text()), 0, tile, color=(30, 30, 35)), "MaxChats f0")
    place(0, 5, render_tile(max_wall, 0, tile, color=(0, 122, 255)), "MaxWall f0")

    # Row 1 & 2: TabWall animation progression (12 frames)
    frames_std = [0, 4, 6, 10, 13, 15, 17, 21, 25, 29, 34, 42]
    for idx, f in enumerate(frames_std):
        r = 1 + idx // 6
        c = idx % 6
        place(r, c, render_tile(tab_wall, f, tile, color=(0, 122, 255)), f"TabWall f{f}")

    # Row 3: AorusMaxTabWall progression (6 keyframes on dark bg too!)
    frames_max = [0, 6, 15, 17, 25, 42]
    for c, f in enumerate(frames_max):
        place(3, c, render_tile(max_wall, f, tile, color=(255, 255, 255), bg=(24, 26, 32)), f"MaxWall f{f}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    print(f"Saved preview sheet to {out_path}")


def generate_assets() -> None:
    std = build_wall_lottie(512, 1.0, "TabWall", motion_scale=1.0, y_bias=0.0)
    mx = build_wall_lottie(40, 0.088, "AorusMaxTabWall", motion_scale=0.56, y_bias=1.2)
    validate_wall_lottie(std, 512)
    validate_wall_lottie(mx, 40)
    STANDARD_ASSET.parent.mkdir(parents=True, exist_ok=True)
    MAX_ASSET.parent.mkdir(parents=True, exist_ok=True)
    STANDARD_ASSET.write_text(json.dumps(std, separators=(",", ":")) + "\n", encoding="utf-8")
    MAX_ASSET.write_text(json.dumps(mx, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Generated {STANDARD_ASSET.relative_to(ROOT)} ({STANDARD_ASSET.stat().st_size} B) and {MAX_ASSET.relative_to(ROOT)} ({MAX_ASSET.stat().st_size} B)")


def install_wall_tab_animation(tg: Path) -> None:
    """Install TabWall.json into TelegramUI's bundled Animations directory."""
    if not STANDARD_ASSET.is_file():
        raise RuntimeError(f"WallTabAnimation: missing {STANDARD_ASSET}")
    validate_wall_lottie(json.loads(STANDARD_ASSET.read_text(encoding="utf-8")), 512)
    if MAX_ASSET.is_file():
        validate_wall_lottie(json.loads(MAX_ASSET.read_text(encoding="utf-8")), 40)
    dst_dir = tg / "submodules/TelegramUI/Resources/Animations"
    dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(STANDARD_ASSET, dst_dir / "TabWall.json")
    print("WallTabAnimation: installed TabWall.json into submodules/TelegramUI/Resources/Animations/")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", action="store_true", help="Regenerate TabWall.json and AorusMaxTabWall.json")
    parser.add_argument("--preview", type=Path, help="Render a PNG contact sheet for visual verification")
    parser.add_argument("--scratch", type=Path, default=Path("/tmp"), help="Directory containing TabChats.json/TabSettings.json")
    args = parser.parse_args()
    if args.generate or not STANDARD_ASSET.is_file() or not MAX_ASSET.is_file():
        generate_assets()
    if args.preview:
        render_preview_png(args.preview, args.scratch)


if __name__ == "__main__":
    main()
