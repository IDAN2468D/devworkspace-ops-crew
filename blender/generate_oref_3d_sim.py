"""Generate the photorealistic Israel 3D Relief & Arrow 3 Interception scene (v2).

Designed for Blender 5.3+ with Cycles OPTIX GPU + OpenImageDenoise (falling back
safely to CUDA / CPU / EEVEE), real topographic elevation, Mediterranean Sea
ripples, satellite night city lights, multi-layer backlit smoke trails, and
exo-atmospheric interception FX.

Usage inside live Blender (Blender Lab MCP `execute_blender_code`):
    import sys
    sys.path.insert(0, r"C:\\Users\\kazam\\Desktop\\devworkspace-ops-crew\\blender")
    import generate_oref_3d_sim as sim
    sim.build_scene(
        save_path=r"C:\\Users\\kazam\\Desktop\\devworkspace-ops-crew\\blender\\oref_3d_interception.blend",
        export_glb=True,
        glb_dir=r"C:\\Users\\kazam\\Desktop\\devworkspace-ops-crew\\blender\\exports",
    )

Usage via CLI:
    blender --background --python blender/generate_oref_3d_sim.py -- --export-glb

Notes:
- NEVER calls `bpy.ops.wm.read_factory_settings()` so live MCP add-ons stay loaded.
- Directly sets `scene.render.engine = 'CYCLES'` (Blender 5.3 does not pre-list
  add-on engines inside `bl_rna.properties['engine'].enum_items`).
"""

from __future__ import annotations

import argparse
import math
import os
import random
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

# ---------------------------------------------------------------------------
# Scene constants (1 BU = 10 km, origin = Rishon LeZion)
# ---------------------------------------------------------------------------
FRAME_START = 1
FRAME_END = 240
FPS = 30

FRAME_ARROW3_LAUNCH = 35
FRAME_SEPARATION = 95
FRAME_INTERCEPT = 140
FRAME_HIDE_MISSILES = 141
FRAME_ALL_CLEAR_START = 145

INCOMING_HIT_FACTOR = 0.68

REF_LAT = 31.97
REF_LON = 34.79
KM_PER_DEG_LAT = 111.0
KM_PER_DEG_LON = 94.3
BU_PER_KM = 0.1  # 1 BU = 10 km

COLLECTION_NAMES = (
    "01_Map_Israel",
    "02_Incoming_Threat",
    "03_Arrow3_Interceptor",
    "04_Interception_FX",
    "05_Cameras_Lights",
)

# Accurate counter-clockwise outline of Israel in (lat, lon)
ISRAEL_OUTLINE_LATLON: tuple[tuple[float, float], ...] = (
    # Mediterranean coast (north -> south)
    (33.09, 35.10),  # Rosh HaNikra
    (32.92, 35.07),  # Nahariya / Acre
    (32.84, 35.06),  # Haifa Bay
    (32.83, 34.96),  # Mount Carmel cape
    (32.68, 34.93),  # Atlit
    (32.50, 34.89),  # Caesarea
    (32.33, 34.85),  # Netanya
    (32.08, 34.77),  # Tel Aviv
    (31.96, 34.73),  # Rishon LeZion coast
    (31.80, 34.64),  # Ashdod
    (31.59, 34.55),  # Ashkelon / Zikim
    # Gaza Strip eastern border notch
    (31.53, 34.57),  # Erez
    (31.46, 34.50),  # Nahal Oz
    (31.37, 34.42),  # Kissufim
    (31.22, 34.27),  # Kerem Shalom
    # Egypt border (NW -> Eilat)
    (30.88, 34.42),  # Nitzana
    (30.50, 34.57),  # Har Harif
    (30.12, 34.72),  # Paran ridge
    (29.49, 34.90),  # Eilat west (Taba)
    (29.54, 34.99),  # Eilat east
    # Arava Valley / Dead Sea / Jordan Valley (south -> north)
    (29.89, 35.06),  # Yotvata
    (30.37, 35.17),  # Paran
    (30.66, 35.24),  # Ein Yahav
    (31.02, 35.38),  # Sodom (south Dead Sea)
    (31.46, 35.42),  # Ein Gedi opposite
    (31.77, 35.51),  # North Dead Sea
    (31.88, 35.54),  # Jordan Valley south
    (32.36, 35.56),  # Mehola
    (32.50, 35.56),  # Beit She'an Valley
    (32.71, 35.57),  # South Kinneret / Yarmouk
    # Golan Heights shoulder
    (32.68, 35.67),  # Hammat Gader
    (32.85, 35.85),  # East Golan
    (33.11, 35.84),  # NE Golan
    (33.30, 35.78),  # Mount Hermon
    (33.24, 35.66),  # Banias / Dan
    # Upper Galilee finger & Lebanon border
    (33.28, 35.58),  # Metula
    (33.22, 35.54),  # Misgav Am
    (33.09, 35.47),  # Yiron / Avivim
    (33.07, 35.33),  # Biranit
    (33.09, 35.18),  # Hanita
)

# Regional Mediterranean shoreline (south Sinai -> Israel -> Lebanon/Syria)
COASTLINE_LATLON: tuple[tuple[float, float], ...] = (
    (29.00, 32.80),
    (30.50, 32.75),
    (31.12, 33.40),
    (31.28, 34.24),  # Rafah coast
    (31.50, 34.44),  # Gaza coast
    (31.59, 34.55),  # Zikim
    (31.80, 34.64),  # Ashdod
    (31.96, 34.73),  # Rishon LeZion
    (32.08, 34.77),  # Tel Aviv
    (32.33, 34.85),  # Netanya
    (32.50, 34.89),  # Caesarea
    (32.68, 34.93),  # Atlit
    (32.83, 34.96),  # Carmel Cape
    (32.84, 35.06),  # Haifa Bay
    (32.92, 35.07),  # Acre / Nahariya
    (33.09, 35.10),  # Rosh HaNikra
    (33.55, 35.37),  # Sidon
    (33.90, 35.50),  # Beirut
    (34.45, 35.82),  # Tripoli
    (35.30, 35.92),  # Latakia
)

KINNERET_LATLON: tuple[tuple[float, float], ...] = (
    (32.89, 35.58),
    (32.86, 35.53),
    (32.79, 35.53),
    (32.71, 35.56),
    (32.73, 35.63),
    (32.82, 35.65),
    (32.89, 35.63),
)

DEAD_SEA_LATLON: tuple[tuple[float, float], ...] = (
    (31.76, 35.46),
    (31.65, 35.41),
    (31.46, 35.38),
    (31.26, 35.38),
    (31.05, 35.36),
    (31.07, 35.44),
    (31.32, 35.46),
    (31.54, 35.48),
    (31.76, 35.52),
)

# (name, lat, lon, is_target, label_offset_xy, align_x)
CITIES: tuple[tuple[str, float, float, bool, tuple[float, float], str], ...] = (
    ("RISHON LEZION", 31.97, 34.79, True, (-3.6, -1.6), "RIGHT"),
    ("TEL AVIV", 32.08, 34.78, False, (-2.9, 1.4), "RIGHT"),
    ("JERUSALEM", 31.77, 35.21, False, (4.6, 0.1), "LEFT"),
    ("HAIFA", 32.80, 35.00, False, (-2.5, 0.3), "RIGHT"),
    ("BEER SHEVA", 31.25, 34.79, False, (6.8, -0.2), "LEFT"),
)

ARROW3_SITE_LATLON = (31.88, 34.69)

# Night city light clusters: (lat, lon, count, spread_deg_lat, spread_deg_lon, core_weight)
LIGHT_CLUSTERS: tuple[tuple[float, float, int, float, float, float], ...] = (
    (32.07, 34.79, 72, 0.14, 0.10, 1.0),   # Tel Aviv / Gush Dan metro
    (31.97, 34.80, 38, 0.09, 0.08, 0.9),   # Rishon LeZion / Holon / Rehovot
    (32.80, 35.02, 50, 0.13, 0.10, 0.85),  # Haifa Bay / Krayot
    (32.97, 35.09, 16, 0.07, 0.05, 0.6),   # Acre / Nahariya
    (31.77, 35.21, 56, 0.12, 0.11, 0.95),  # Jerusalem corridor
    (31.80, 34.65, 22, 0.06, 0.05, 0.7),   # Ashdod
    (31.67, 34.58, 16, 0.06, 0.05, 0.65),  # Ashkelon
    (32.33, 34.86, 22, 0.08, 0.05, 0.7),   # Netanya
    (32.44, 34.92, 16, 0.08, 0.06, 0.6),   # Hadera
    (31.25, 34.79, 34, 0.09, 0.09, 0.8),   # Beer Sheva
    (32.70, 35.30, 18, 0.08, 0.08, 0.6),   # Nazareth / Jezreel
    (32.79, 35.53, 10, 0.05, 0.04, 0.55),  # Tiberias
    (32.97, 35.50, 10, 0.06, 0.05, 0.55),  # Safed
    (33.21, 35.57, 8, 0.05, 0.04, 0.5),    # Kiryat Shmona
    (29.56, 34.95, 16, 0.05, 0.05, 0.75),  # Eilat
    # Subtle regional neighbor towns (Amman / southern Lebanon)
    (31.95, 35.92, 24, 0.16, 0.14, 0.50),  # Amman
)

HIGHWAY_PATHS_LATLON: tuple[tuple[tuple[float, float], ...], ...] = (
    ((32.80, 34.98), (32.44, 34.91), (32.33, 34.86), (32.08, 34.79), (31.97, 34.79), (31.80, 34.68)),
    ((32.02, 34.81), (31.91, 34.95), (31.82, 35.07), (31.78, 35.20)),  # Hwy 1
    ((32.52, 35.04), (32.22, 34.97), (31.97, 34.93), (31.65, 34.84), (31.26, 34.79)),  # Hwy 6 / 40
)

# ---------------------------------------------------------------------------
# Color, math & Blender 5.3 compatibility helpers
# ---------------------------------------------------------------------------


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_rgba(hex_str: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    s = hex_str.lstrip("#")
    return (
        _srgb_to_linear(int(s[0:2], 16) / 255.0),
        _srgb_to_linear(int(s[2:4], 16) / 255.0),
        _srgb_to_linear(int(s[4:6], 16) / 255.0),
        alpha,
    )


def latlon_to_bu(lat: float, lon: float, z: float = 0.0) -> Vector:
    x = (lon - REF_LON) * KM_PER_DEG_LON * BU_PER_KM
    y = (lat - REF_LAT) * KM_PER_DEG_LAT * BU_PER_KM
    return Vector((x, y, z))


def _point_in_poly(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) + 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def _interp_coast_x(y: float, coast_xy: list[tuple[float, float]]) -> float:
    if y <= coast_xy[0][1]:
        return coast_xy[0][0]
    if y >= coast_xy[-1][1]:
        return coast_xy[-1][0]
    for i in range(len(coast_xy) - 1):
        x0, y0 = coast_xy[i]
        x1, y1 = coast_xy[i + 1]
        if y0 <= y <= y1:
            t = (y - y0) / max(1e-6, y1 - y0)
            return x0 + t * (x1 - x0)
    return 0.0


def _fbm_ridge(x: float, y: float) -> float:
    """Fast deterministic trigonometric ridge noise for topographic micro-relief."""
    v = 0.0
    v += 0.50 * math.sin(x * 0.42 + math.cos(y * 0.37) * 1.4)
    v += 0.28 * math.cos(y * 0.78 - x * 0.35)
    v += 0.14 * math.sin(x * 1.35 + y * 1.12)
    v += 0.08 * math.cos(x * 2.4 - y * 2.1)
    return v


def _gauss2(x: float, y: float, cx: float, cy: float, sx: float, sy: float) -> float:
    dx = (x - cx) / sx
    dy = (y - cy) / sy
    return math.exp(-0.5 * (dx * dx + dy * dy))


_COAST_XY = [(p.x, p.y) for p in (latlon_to_bu(la, lo) for la, lo in COASTLINE_LATLON)]
_ISRAEL_XY = [(p.x, p.y) for p in (latlon_to_bu(la, lo) for la, lo in ISRAEL_OUTLINE_LATLON)]


def terrain_height(x: float, y: float) -> float:
    """Analytical topographic relief of Israel & Eastern Mediterranean (BU)."""
    # Gulf of Eilat / Aqaba cutout in the south
    if y < -26.8 and 0.6 < x < 3.4:
        return -0.34

    coast_x = _interp_coast_x(y, _COAST_XY)
    dx_land = x - coast_x
    if dx_land <= -0.15:
        return -0.35
    if dx_land < 0.75:
        shore_t = max(0.0, (dx_land + 0.15) / 0.90)
        shore_blend = shore_t * shore_t * (3.0 - 2.0 * shore_t)
    else:
        shore_blend = 1.0

    # Base elevation
    h = 0.14
    # Coastal plain stays gentle near shore
    h += 0.06 * min(1.0, max(0.0, dx_land / 2.2))

    # Mt. Hermon & Upper Galilee / Golan Heights
    h += 2.10 * _gauss2(x, y, 9.2, 14.8, 2.0, 2.1)
    h += 1.25 * _gauss2(x, y, 6.2, 12.2, 2.3, 2.4)
    h += 1.05 * _gauss2(x, y, 8.8, 10.6, 1.9, 2.6)
    h += 1.35 * _gauss2(x, y, 10.5, 17.5, 3.2, 3.8)  # Lebanon / Anti-Lebanon range

    # Mt. Carmel ridge
    h += 0.62 * _gauss2(x, y, 2.1, 8.6, 1.0, 1.5)

    # Central Samarian & Judean mountain spine
    h += 0.88 * _gauss2(x, y, 4.0, 3.6, 1.9, 3.2)
    h += 0.96 * _gauss2(x, y, 3.9, -2.0, 1.8, 3.5)
    h += 0.72 * _gauss2(x, y, 3.2, -5.8, 2.0, 2.6)

    # Negev highlands & Eilat granite mountains
    h += 0.70 * _gauss2(x, y, 0.2, -13.5, 3.4, 4.2)
    h += 1.05 * _gauss2(x, y, 0.4, -25.8, 2.2, 3.0)
    h += 0.85 * _gauss2(x, y, -4.5, -24.0, 5.2, 4.8)  # Sinai peaks

    # Jordanian Moab & Edom plateau east of the rift valley
    h += 1.35 * _gauss2(x, y, 11.2, -2.0, 3.8, 9.5)
    h += 1.45 * _gauss2(x, y, 10.5, -14.5, 4.2, 9.0)
    h += 1.15 * _gauss2(x, y, 12.8, 7.5, 4.8, 6.0)

    # Deep Syrian-African Rift: Jordan Valley, Kinneret, Dead Sea, Arava
    rift_center_x = 6.9 if y > 2.0 else (5.9 + (y + 2.0) * 0.14 if y > -10.0 else 4.8 + (y + 10.0) * 0.19)
    if -27.5 < y < 11.8:
        rift_d = abs(x - rift_center_x)
        rift_w = 1.45 if -10.5 < y < -2.0 else 1.15
        if rift_d < rift_w * 2.2:
            trough = math.exp(-0.5 * (rift_d / (rift_w * 0.65)) ** 2)
            depth = 1.12 if (-10.6 < y < -2.0 or 8.2 < y < 10.4) else 0.72
            h -= depth * trough

    # Crisp topographic ridge variation
    h += 0.13 * _fbm_ridge(x, y) * (0.45 + 0.55 * min(1.0, max(0.0, h)))

    # Clamp rift lakes slightly below water level so glossy water fills basins cleanly
    if 8.0 < y < 10.5 and 6.3 < x < 8.3:
        h = min(h, -0.16)
    if -10.8 < y < -2.0 and 4.9 < x < 7.2:
        h = min(h, -0.18)

    if _point_in_poly(x, y, _ISRAEL_XY):
        h += 0.05

    base_z = -0.35 + (h + 0.35) * shore_blend

    # Smoothstep edge envelope tapers ALL 4 mesh margins cleanly below sea level (zero boxy cliffs!)
    def _edge_taper(val: float, lo: float, hi: float, margin: float) -> float:
        if val <= lo or val >= hi:
            return 0.0
        t_lo = min(1.0, (val - lo) / margin)
        t_hi = min(1.0, (hi - val) / margin)
        t = min(t_lo, t_hi)
        return t * t * (3.0 - 2.0 * t)

    env = _edge_taper(x, -46.0, 56.0, 14.0) * _edge_taper(y, -46.0, 36.0, 12.0)
    return -0.35 + (base_z + 0.35) * env


def _max_terrain_z_box(x0: float, x1: float, y0: float, y1: float, step: float = 0.75) -> float:
    max_z = 0.15
    x = min(x0, x1)
    xe = max(x0, x1)
    while x <= xe + 1e-4:
        y = min(y0, y1)
        ye = max(y0, y1)
        while y <= ye + 1e-4:
            max_z = max(max_z, terrain_height(x, y))
            y += step
        x += step
    return max_z


def _ensure_use_nodes(datablock: Any) -> None:
    if bpy.app.version >= (5, 0, 0):
        return
    if hasattr(datablock, "use_nodes"):
        try:
            if not datablock.use_nodes:
                datablock.use_nodes = True
        except Exception:
            pass


def _find_input(node: Any, names: Iterable[str]) -> Any | None:
    for name in names:
        sock = node.inputs.get(name)
        if sock is not None:
            return sock
    return None


def _set_input(node: Any, names: Iterable[str], value: Any) -> Any | None:
    sock = _find_input(node, names)
    if sock is None:
        return None
    sock.default_value = value
    return sock


def _keyframe_socket(sock: Any, frame: int, value: Any) -> None:
    if sock is None:
        return
    sock.default_value = value
    sock.keyframe_insert(data_path="default_value", frame=frame)


def _iter_action_fcurves(action: Any) -> Iterable[Any]:
    if action is None:
        return
    if hasattr(action, "fcurves"):
        try:
            yield from action.fcurves
            return
        except Exception:
            pass
    layers = getattr(action, "layers", None)
    if layers is None:
        return
    for layer in layers:
        for strip in getattr(layer, "strips", ()):
            for channelbag in getattr(strip, "channelbags", ()):
                yield from getattr(channelbag, "fcurves", ())


def _set_interpolation(
    owner: Any,
    interp: str = "LINEAR",
    data_path_substr: str | None = None,
) -> None:
    anim = getattr(owner, "animation_data", None)
    action = getattr(anim, "action", None) if anim else None
    for fc in _iter_action_fcurves(action):
        if data_path_substr and data_path_substr not in fc.data_path:
            continue
        for kp in fc.keyframe_points:
            kp.interpolation = interp


def _link_to_collection(obj: bpy.types.Object, col: bpy.types.Collection) -> None:
    for existing in list(obj.users_collection):
        existing.objects.unlink(obj)
    col.objects.link(obj)


def _set_smooth(mesh: bpy.types.Mesh, smooth: bool = True) -> None:
    if len(mesh.polygons) > 0:
        mesh.polygons.foreach_set("use_smooth", [smooth] * len(mesh.polygons))
    mesh.update()


def _keyframe_visibility(obj: bpy.types.Object, frame: int, hidden: bool) -> None:
    obj.hide_viewport = hidden
    obj.hide_render = hidden
    obj.keyframe_insert(data_path="hide_viewport", frame=frame)
    obj.keyframe_insert(data_path="hide_render", frame=frame)
    _set_interpolation(obj, "CONSTANT", "hide_")


def _new_material(name: str) -> tuple[bpy.types.Material, Any, Any, Any]:
    mat = bpy.data.materials.new(name=name)
    _ensure_use_nodes(mat)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (460, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (120, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat, nt, bsdf, out


def _make_emission_material(
    name: str,
    hex_color: str,
    strength: float = 5.0,
    alpha: float = 1.0,
) -> tuple[bpy.types.Material, Any]:
    mat, _nt, bsdf, _out = _new_material(name)
    rgba = hex_rgba(hex_color, 1.0)
    _set_input(bsdf, ("Base Color",), rgba)
    _set_input(bsdf, ("Roughness",), 0.25)
    _set_input(bsdf, ("Emission Color", "Emission"), rgba)
    _set_input(bsdf, ("Emission Strength",), strength)
    _set_input(bsdf, ("Alpha",), alpha)
    return mat, bsdf


def _make_fading_emission_material(
    name: str,
    hex_color: str,
    strength: float = 5.0,
    alpha: float = 1.0,
) -> tuple[bpy.types.Material, dict[str, Any]]:
    mat = bpy.data.materials.new(name=name)
    _ensure_use_nodes(mat)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (440, 0)
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (220, 0)
    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    trans.location = (-40, 120)
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.location = (-40, -60)

    emit.inputs["Color"].default_value = hex_rgba(hex_color, 1.0)
    emit.inputs["Strength"].default_value = strength
    mix.inputs["Fac"].default_value = alpha

    nt.links.new(trans.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat, {
        "color": emit.inputs["Color"],
        "strength": emit.inputs["Strength"],
        "alpha": mix.inputs["Fac"],
    }


def _make_smoke_trail_material(
    name: str,
    core_hex: str,
    cool_hex: str,
    strength: float = 3.8,
    alpha: float = 0.52,
) -> tuple[bpy.types.Material, dict[str, Any]]:
    """Wispy procedural backlit smoke contrail sheath (Noise-modulated Emission + Alpha)."""
    mat = bpy.data.materials.new(name=name)
    _ensure_use_nodes(mat)
    nt = mat.node_tree
    nt.nodes.clear()

    tex = nt.nodes.new("ShaderNodeTexCoord")
    tex.location = (-780, 0)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-560, 0)
    noise.inputs["Scale"].default_value = 2.6
    noise.inputs["Detail"].default_value = 7.0
    noise.inputs["Roughness"].default_value = 0.72
    nt.links.new(tex.outputs["Object"], noise.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-340, 140)
    ramp.color_ramp.elements[0].position = 0.30
    ramp.color_ramp.elements[0].color = (0.05, 0.05, 0.05, 1.0)
    ramp.color_ramp.elements[1].position = 0.74
    ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])

    alpha_mul = nt.nodes.new("ShaderNodeMath")
    alpha_mul.operation = "MULTIPLY"
    alpha_mul.location = (-100, 160)
    alpha_mul.inputs[1].default_value = alpha
    nt.links.new(ramp.outputs["Color"], alpha_mul.inputs[0])

    col_ramp = nt.nodes.new("ShaderNodeValToRGB")
    col_ramp.location = (-340, -120)
    col_ramp.color_ramp.elements[0].position = 0.22
    col_ramp.color_ramp.elements[0].color = hex_rgba(cool_hex)
    col_ramp.color_ramp.elements[1].position = 0.76
    col_ramp.color_ramp.elements[1].color = hex_rgba(core_hex)
    nt.links.new(noise.outputs["Fac"], col_ramp.inputs["Fac"])

    emit = nt.nodes.new("ShaderNodeEmission")
    emit.location = (-60, -120)
    emit.inputs["Strength"].default_value = strength
    nt.links.new(col_ramp.outputs["Color"], emit.inputs["Color"])

    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    trans.location = (-60, 40)

    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (200, 20)
    nt.links.new(alpha_mul.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(trans.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (420, 20)
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    return mat, {
        "strength": emit.inputs["Strength"],
        "alpha": alpha_mul.inputs[1],
        "color_hot": col_ramp.color_ramp.elements[1],
    }


def _assign_material(obj: bpy.types.Object, mat: bpy.types.Material) -> None:
    if obj.data.materials:
        obj.data.materials[0] = mat
    else:
        obj.data.materials.append(mat)


def _build_mesh_from_bmesh(
    name: str,
    bm: bmesh.types.BMesh,
    col: bpy.types.Collection,
    mat: bpy.types.Material | None = None,
    smooth: bool = True,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    _set_smooth(mesh, smooth)
    obj = bpy.data.objects.new(name, mesh)
    _link_to_collection(obj, col)
    if mat is not None:
        _assign_material(obj, mat)
    return obj


def _add_extruded_polygon_mesh(
    name: str,
    points_xy: list[tuple[float, float]],
    z_bottom: float,
    height: float,
    col: bpy.types.Collection,
    mat: bpy.types.Material,
) -> bpy.types.Object:
    bm = bmesh.new()
    bottom_verts = [bm.verts.new((x, y, z_bottom)) for (x, y) in points_xy]
    face = bm.faces.new(bottom_verts)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    res = bmesh.ops.extrude_face_region(bm, geom=[face])
    top_verts = [el for el in res["geom"] if isinstance(el, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, verts=top_verts, vec=(0.0, 0.0, height))
    bmesh.ops.triangulate(
        bm,
        faces=[f for f in bm.faces if len(f.verts) > 4],
        quad_method="BEAUTY",
        ngon_method="EAR_CLIP",
    )
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _build_mesh_from_bmesh(name, bm, col, mat, smooth=True)


def _add_curve_object(
    name: str,
    p0: Vector,
    h0: Vector,
    h1: Vector,
    p1: Vector,
    col: bpy.types.Collection,
    resolution: int = 64,
    bevel_depth: float = 0.0,
    mat: bpy.types.Material | None = None,
) -> bpy.types.Object:
    curve_data = bpy.data.curves.new(name=name, type="CURVE")
    curve_data.dimensions = "3D"
    curve_data.resolution_u = resolution
    curve_data.render_resolution_u = resolution
    curve_data.bevel_depth = bevel_depth
    curve_data.bevel_resolution = 6
    if hasattr(curve_data, "use_fill_caps"):
        curve_data.use_fill_caps = True
    for attr in ("bevel_factor_mapping_end", "bevel_factor_mapping_start"):
        if hasattr(curve_data, attr):
            try:
                setattr(curve_data, attr, "SPLINE")
            except Exception:
                pass

    spline = curve_data.splines.new(type="BEZIER")
    spline.bezier_points.add(1)
    bp0, bp1 = spline.bezier_points[0], spline.bezier_points[1]
    bp0.co = p0
    bp0.handle_left_type = "FREE"
    bp0.handle_right_type = "FREE"
    bp0.handle_left = p0 - (h0 - p0)
    bp0.handle_right = h0

    bp1.co = p1
    bp1.handle_left_type = "FREE"
    bp1.handle_right_type = "FREE"
    bp1.handle_left = h1
    bp1.handle_right = p1 + (p1 - h1)

    obj = bpy.data.objects.new(name, curve_data)
    _link_to_collection(obj, col)
    if mat is not None:
        _assign_material(obj, mat)
    return obj


def _add_poly_ring(
    name: str,
    points: list[Vector],
    col: bpy.types.Collection,
    bevel_depth: float,
    mat: bpy.types.Material,
    cyclic: bool = True,
) -> bpy.types.Object:
    curve_data = bpy.data.curves.new(name=name, type="CURVE")
    curve_data.dimensions = "3D"
    curve_data.resolution_u = 16
    curve_data.bevel_depth = bevel_depth
    curve_data.bevel_resolution = 4
    spline = curve_data.splines.new(type="POLY")
    spline.points.add(len(points) - 1)
    for i, pt in enumerate(points):
        spline.points[i].co = (pt.x, pt.y, pt.z, 1.0)
    spline.use_cyclic_u = cyclic
    obj = bpy.data.objects.new(name, curve_data)
    _link_to_collection(obj, col)
    _assign_material(obj, mat)
    return obj


def _add_text_object(
    name: str,
    body: str,
    location: Vector,
    size: float,
    col: bpy.types.Collection,
    mat: bpy.types.Material,
    align_x: str = "CENTER",
    extrude: float = 0.0,
) -> bpy.types.Object:
    font_data = bpy.data.curves.new(name=name, type="FONT")
    font_data.body = body
    font_data.size = size
    font_data.extrude = extrude
    font_data.align_x = align_x
    font_data.align_y = "CENTER"
    font_data.space_character = 1.08
    obj = bpy.data.objects.new(name, font_data)
    obj.location = location
    _link_to_collection(obj, col)
    _assign_material(obj, mat)
    return obj


def _add_torus_mesh(
    name: str,
    major_radius: float,
    minor_radius: float,
    col: bpy.types.Collection,
    mat: bpy.types.Material,
    major_seg: int = 64,
    minor_seg: int = 16,
) -> bpy.types.Object:
    bm = bmesh.new()
    verts_grid = []
    for i in range(major_seg):
        theta = (2.0 * math.pi * i) / major_seg
        ct, st = math.cos(theta), math.sin(theta)
        ring = []
        for j in range(minor_seg):
            phi = (2.0 * math.pi * j) / minor_seg
            r = major_radius + minor_radius * math.cos(phi)
            z = minor_radius * math.sin(phi)
            ring.append(bm.verts.new((r * ct, r * st, z)))
        verts_grid.append(ring)
    for i in range(major_seg):
        i_next = (i + 1) % major_seg
        for j in range(minor_seg):
            j_next = (j + 1) % minor_seg
            bm.faces.new(
                (
                    verts_grid[i][j],
                    verts_grid[i_next][j],
                    verts_grid[i_next][j_next],
                    verts_grid[i][j_next],
                )
            )
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _build_mesh_from_bmesh(name, bm, col, mat, smooth=True)


def _add_radial_fade_mix(
    nt: Any,
    shader_out: Any,
    out_node: Any,
    r_min: float = 28.0,
    r_max: float = 52.0,
) -> None:
    tex = nt.nodes.new("ShaderNodeTexCoord")
    tex.location = (-860, -480)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-680, -480)
    nt.links.new(tex.outputs["Object"], sep.inputs["Vector"])

    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    comb.location = (-500, -480)
    nt.links.new(sep.outputs["X"], comb.inputs["X"])
    nt.links.new(sep.outputs["Y"], comb.inputs["Y"])

    vlen = nt.nodes.new("ShaderNodeVectorMath")
    vlen.operation = "LENGTH"
    vlen.location = (-320, -480)
    nt.links.new(comb.outputs["Vector"], vlen.inputs[0])

    fade = nt.nodes.new("ShaderNodeMapRange")
    fade.clamp = True
    fade.interpolation_type = "SMOOTHSTEP"
    fade.location = (-120, -480)
    fade.inputs["From Min"].default_value = r_min
    fade.inputs["From Max"].default_value = r_max
    fade.inputs["To Min"].default_value = 1.0
    fade.inputs["To Max"].default_value = 0.0
    nt.links.new(vlen.outputs["Value"], fade.inputs["Value"])

    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    trans.location = (180, -240)
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (400, -40)
    out_node.location = (640, -40)
    nt.links.new(fade.outputs["Result"], mix.inputs["Fac"])
    nt.links.new(trans.outputs["BSDF"], mix.inputs[1])
    nt.links.new(shader_out, mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out_node.inputs["Surface"])


# ---------------------------------------------------------------------------
# 1. Safe scene reset & timeline
# ---------------------------------------------------------------------------


def reset_scene() -> dict[str, bpy.types.Collection]:
    """Safely clear scene objects/data without calling read_factory_settings()."""
    scene = bpy.context.scene
    if bpy.context.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col, do_unlink=True)
    for pool in (
        bpy.data.meshes,
        bpy.data.curves,
        bpy.data.materials,
        bpy.data.lights,
        bpy.data.cameras,
        bpy.data.actions,
        bpy.data.node_groups,
    ):
        for item in list(pool):
            if item.users == 0:
                pool.remove(item, do_unlink=True)

    if hasattr(scene, "compositing_node_group"):
        try:
            scene.compositing_node_group = None
        except Exception:
            pass

    collections: dict[str, bpy.types.Collection] = {}
    for cname in COLLECTION_NAMES:
        col = bpy.data.collections.new(cname)
        scene.collection.children.link(col)
        collections[cname] = col
    return collections


def setup_timeline_units(
    width: int = 1280,
    height: int = 720,
    preview: bool = False,
) -> None:
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene.frame_start = FRAME_START
    scene.frame_end = FRAME_END
    scene.render.fps = FPS
    scene.render.resolution_x = 1280 if preview else width
    scene.render.resolution_y = 720 if preview else height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    scene.frame_set(FRAME_START)


# ---------------------------------------------------------------------------
# 2. Photorealistic 3D Relief Terrain, Sea & City Lights (`01_Map_Israel`)
# ---------------------------------------------------------------------------


def _build_terrain_material() -> bpy.types.Material:
    mat, nt, bsdf, out = _new_material("Mat_Israel_Tactical")
    _set_input(bsdf, ("Metallic",), 0.08)
    _set_input(bsdf, ("Roughness",), 0.86)
    _set_input(bsdf, ("Specular IOR Level", "Specular"), 0.28)

    tex = nt.nodes.new("ShaderNodeTexCoord")
    tex.location = (-1040, 120)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-840, 220)
    nt.links.new(tex.outputs["Object"], sep.inputs["Vector"])

    # Elevation color ramp: dark coastal slate -> moonlit desert rock -> alpine blue-grey
    elev_map = nt.nodes.new("ShaderNodeMapRange")
    elev_map.clamp = True
    elev_map.location = (-640, 220)
    elev_map.inputs["From Min"].default_value = -0.1
    elev_map.inputs["From Max"].default_value = 1.8
    nt.links.new(sep.outputs["Z"], elev_map.inputs["Value"])

    col_ramp = nt.nodes.new("ShaderNodeValToRGB")
    col_ramp.location = (-400, 240)
    e0 = col_ramp.color_ramp.elements[0]
    e0.position = 0.0
    e0.color = hex_rgba("#121A24")
    e1 = col_ramp.color_ramp.elements[1]
    e1.position = 0.48
    e1.color = hex_rgba("#2B2A2C")
    e2 = col_ramp.color_ramp.elements.new(0.88)
    e2.color = hex_rgba("#38485E")
    nt.links.new(elev_map.outputs["Result"], col_ramp.inputs["Fac"])

    # Subtle rock noise variation
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-840, -60)
    noise.inputs["Scale"].default_value = 4.5
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.65
    nt.links.new(tex.outputs["Object"], noise.inputs["Vector"])

    # Tint Israel gently cooler-slate so national silhouette subtly pops
    vc = nt.nodes.new("ShaderNodeVertexColor")
    vc.layer_name = "is_israel"
    vc.location = (-400, 460)

    mix_isr = nt.nodes.new("ShaderNodeMix")
    mix_isr.data_type = "RGBA"
    mix_isr.blend_type = "ADD"
    mix_isr.location = (-120, 280)
    mix_isr.inputs["Factor"].default_value = 0.25
    nt.links.new(col_ramp.outputs["Color"], mix_isr.inputs["A"])
    nt.links.new(vc.outputs["Color"], mix_isr.inputs["B"])
    nt.links.new(mix_isr.outputs["Result"], bsdf.inputs["Base Color"])

    # Subtle micro-relief rock bump
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-120, -40)
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.08
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    # Very subtle cool blue satellite emission inside Israel only
    _set_input(bsdf, ("Emission Color", "Emission"), hex_rgba("#1A486C"))
    em_mul = nt.nodes.new("ShaderNodeMath")
    em_mul.operation = "MULTIPLY"
    em_mul.location = (-120, 120)
    em_mul.inputs[1].default_value = 0.24
    nt.links.new(vc.outputs["Color"], em_mul.inputs[0])
    em_sock = _find_input(bsdf, ("Emission Strength",))
    if em_sock is not None:
        nt.links.new(em_mul.outputs["Value"], em_sock)

    _add_radial_fade_mix(nt, bsdf.outputs["BSDF"], out, r_min=28.0, r_max=52.0)
    return mat


def _build_mediterranean_sea_material() -> bpy.types.Material:
    mat, nt, bsdf, out = _new_material("Mat_Mediterranean_Sea")
    _set_input(bsdf, ("Base Color",), hex_rgba("#031320"))
    _set_input(bsdf, ("Metallic",), 0.14)
    _set_input(bsdf, ("Roughness",), 0.20)
    _set_input(bsdf, ("IOR",), 1.333)
    _set_input(bsdf, ("Specular IOR Level", "Specular"), 0.72)

    tex = nt.nodes.new("ShaderNodeTexCoord")
    tex.location = (-860, -80)

    wave_big = nt.nodes.new("ShaderNodeTexNoise")
    wave_big.location = (-600, 40)
    wave_big.inputs["Scale"].default_value = 5.5
    wave_big.inputs["Detail"].default_value = 6.0
    wave_big.inputs["Roughness"].default_value = 0.58
    nt.links.new(tex.outputs["Object"], wave_big.inputs["Vector"])

    wave_fine = nt.nodes.new("ShaderNodeTexNoise")
    wave_fine.location = (-600, -180)
    wave_fine.inputs["Scale"].default_value = 24.0
    wave_fine.inputs["Detail"].default_value = 5.0
    wave_fine.inputs["Roughness"].default_value = 0.62
    nt.links.new(tex.outputs["Object"], wave_fine.inputs["Vector"])

    mix_h = nt.nodes.new("ShaderNodeMath")
    mix_h.operation = "MULTIPLY_ADD"
    mix_h.location = (-340, -60)
    mix_h.inputs[1].default_value = 0.55
    nt.links.new(wave_big.outputs["Fac"], mix_h.inputs[0])
    nt.links.new(wave_fine.outputs["Fac"], mix_h.inputs[2])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-120, -60)
    bump.inputs["Strength"].default_value = 0.16
    bump.inputs["Distance"].default_value = 0.05
    nt.links.new(mix_h.outputs["Value"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _add_radial_fade_mix(nt, bsdf.outputs["BSDF"], out, r_min=28.0, r_max=52.0)
    return mat


def _build_terrain_relief_mesh(col: bpy.types.Collection, mat: bpy.types.Material) -> bpy.types.Object:
    nx, ny = 128, 104
    x_min, x_max = -46.0, 56.0
    y_min, y_max = -46.0, 36.0

    bm = bmesh.new()
    grid_verts: list[list[bmesh.types.BMVert]] = []
    is_israel_flags: list[bool] = []
    for iy in range(ny):
        y = y_min + (y_max - y_min) * (iy / (ny - 1))
        row: list[bmesh.types.BMVert] = []
        for ix in range(nx):
            x = x_min + (x_max - x_min) * (ix / (nx - 1))
            z = terrain_height(x, y)
            row.append(bm.verts.new((x, y, z)))
            is_israel_flags.append(_point_in_poly(x, y, _ISRAEL_XY))
        grid_verts.append(row)

    for iy in range(ny - 1):
        for ix in range(nx - 1):
            bm.faces.new(
                (
                    grid_verts[iy][ix],
                    grid_verts[iy][ix + 1],
                    grid_verts[iy + 1][ix + 1],
                    grid_verts[iy + 1][ix],
                )
            )
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = _build_mesh_from_bmesh("Map_Regional_Terrain", bm, col, mat, smooth=True)

    # Store Israel mask vertex color attribute for shader tinting & subtle glow
    mesh = obj.data
    vcol = mesh.color_attributes.new(name="is_israel", type="BYTE_COLOR", domain="CORNER")
    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            v_idx = mesh.loops[loop_idx].vertex_index
            flag = 1.0 if is_israel_flags[v_idx] else 0.0
            vcol.data[loop_idx].color = (flag * 0.14, flag * 0.42, flag * 0.65, 1.0)
    return obj


def _build_city_lights_mesh(col: bpy.types.Collection) -> bpy.types.Object:
    """Scatter ~460 delicate warm golden/amber satellite night light pips into ONE merged mesh."""
    mat_amber, _ = _make_emission_material("Mat_City_Lights_Amber", "#FFA726", strength=9.5)
    mat_core, _ = _make_emission_material("Mat_City_Lights_Core", "#FFD580", strength=11.5)

    rng = random.Random(2026)
    bm = bmesh.new()

    def _add_pip(lat: float, lon: float, radius: float, mat_idx: int) -> None:
        pos = latlon_to_bu(lat, lon)
        z = terrain_height(pos.x, pos.y)
        if z < 0.03:
            return
        ret = bmesh.ops.create_icosphere(
            bm,
            subdivisions=1,
            radius=radius,
            matrix=Matrix.Translation((pos.x, pos.y, z + 0.032)),
        )
        for f in set().union(*(v.link_faces for v in ret["verts"])):
            f.material_index = mat_idx

    for lat, lon, count, s_lat, s_lon, core_w in LIGHT_CLUSTERS:
        for _ in range(count):
            d_lat = rng.gauss(0.0, s_lat * 0.48)
            d_lon = rng.gauss(0.0, s_lon * 0.48)
            is_bright = rng.random() < (0.24 * core_w)
            rad = rng.uniform(0.026, 0.052) if is_bright else rng.uniform(0.018, 0.036)
            _add_pip(lat + d_lat, lon + d_lon, rad, 1 if is_bright else 0)

    # Connecting highway light filaments
    for path in HIGHWAY_PATHS_LATLON:
        for i in range(len(path) - 1):
            la0, lo0 = path[i]
            la1, lo1 = path[i + 1]
            steps = 11
            for s in range(steps):
                t = s / steps
                j_la = rng.uniform(-0.012, 0.012)
                j_lo = rng.uniform(-0.010, 0.010)
                _add_pip(la0 + (la1 - la0) * t + j_la, lo0 + (lo1 - lo0) * t + j_lo, 0.020, 0)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = _build_mesh_from_bmesh("Map_City_Lights", bm, col, smooth=True)
    obj.data.materials.append(mat_amber)
    obj.data.materials.append(mat_core)
    return obj


def build_israel_map(col: bpy.types.Collection) -> dict[str, Any]:
    mat_terrain = _build_terrain_material()
    mat_sea = _build_mediterranean_sea_material()
    mat_inland_water, _, bsdf_water, _ = _new_material("Mat_Inland_Water")
    _set_input(bsdf_water, ("Base Color",), hex_rgba("#062B3D"))
    _set_input(bsdf_water, ("Roughness",), 0.08)
    _set_input(bsdf_water, ("IOR",), 1.333)
    _set_input(bsdf_water, ("Specular IOR Level", "Specular"), 0.85)
    _set_input(bsdf_water, ("Emission Color", "Emission"), hex_rgba("#0E7490"))
    _set_input(bsdf_water, ("Emission Strength",), 0.55)

    mat_border, _ = _make_emission_material("Mat_Israel_Border", "#38BDF8", strength=3.0)
    mat_ring_radar, _ = _make_emission_material("Mat_Radar_Ring", "#1E6091", strength=0.95)
    mat_city_cyan, _ = _make_emission_material("Mat_City_Beacon", "#5CE1FF", strength=6.5)
    mat_city_label, _ = _make_emission_material("Mat_City_Label", "#D7F3FF", strength=2.6)
    mat_target_label, _ = _make_emission_material("Mat_Target_Label", "#FFE4E4", strength=2.9)
    mat_hud, _ = _make_emission_material("Mat_HUD_Label", "#93C5FD", strength=1.55)
    mat_leader, _ = _make_emission_material("Mat_Label_Leader", "#38BDF8", strength=1.35)

    # 1) Regional relief terrain (Israel + Jordan + Lebanon + Sinai)
    terrain_obj = _build_terrain_relief_mesh(col, mat_terrain)

    # 2) Glossy Mediterranean & Gulf of Eilat sea plane at Z = 0.0
    bm_sea = bmesh.new()
    bmesh.ops.create_grid(bm_sea, x_segments=1, y_segments=1, size=60.0)
    bmesh.ops.translate(bm_sea, verts=bm_sea.verts, vec=(4.0, -4.0, 0.0))
    sea_plane = _build_mesh_from_bmesh("Map_Mediterranean_Sea", bm_sea, col, mat_sea, smooth=False)

    # 3) Kinneret & Dead Sea glossy water inlays
    for water_name, latlon_pts, z_lvl in (
        ("Map_Kinneret", KINNERET_LATLON, 0.03),
        ("Map_DeadSea", DEAD_SEA_LATLON, 0.015),
    ):
        pts_xy = [(p.x, p.y) for p in (latlon_to_bu(la, lo) for la, lo in latlon_pts)]
        _add_extruded_polygon_mesh(water_name, pts_xy, z_lvl - 0.03, 0.04, col, mat_inland_water)

    # 4) Continuous glowing tactical border rim lifted cleanly above local terrain relief
    border_pts: list[Vector] = []
    n_b = len(_ISRAEL_XY)
    for i in range(n_b):
        x0, y0 = _ISRAEL_XY[i]
        x1, y1 = _ISRAEL_XY[(i + 1) % n_b]
        segs = max(3, int(math.hypot(x1 - x0, y1 - y0) / 0.65))
        for s in range(segs):
            t = s / segs
            xb, yb = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            local_top = _max_terrain_z_box(xb - 0.55, xb + 0.55, yb - 0.55, yb + 0.55, step=0.55)
            border_pts.append(Vector((xb, yb, max(0.08, local_top) + 0.14)))
    _add_poly_ring("Map_Israel_Border_Rim", border_pts, col, 0.042, mat_border, cyclic=True)

    # 5) Realistic satellite night city lights & highway filaments
    _build_city_lights_mesh(col)

    # 6) Delicate concentric radar range rings over central Israel
    center_xy = latlon_to_bu(32.02, 34.78, 0.09)
    for idx, radius in enumerate((4.5, 9.5, 15.0, 21.5, 29.0), start=1):
        seg = 96
        pts = [
            Vector(
                (
                    center_xy.x + radius * math.cos(2.0 * math.pi * k / seg),
                    center_xy.y + radius * math.sin(2.0 * math.pi * k / seg),
                    0.085,
                )
            )
            for k in range(seg)
        ]
        _add_poly_ring(f"Radar_Ring_{idx}", pts, col, 0.022 if idx % 2 == 0 else 0.015, mat_ring_radar)

    # 7) Target alert ring material (Red F1-140 -> Green F145-240 All Clear)
    mat_target, target_bsdf = _make_emission_material("Mat_Target_Alert_Ring", "#FF2A2A", strength=10.5)
    em_col_sock = _find_input(target_bsdf, ("Emission Color", "Emission"))
    base_col_sock = _find_input(target_bsdf, ("Base Color",))
    em_str_sock = _find_input(target_bsdf, ("Emission Strength",))
    red_rgba = hex_rgba("#FF2A2A")
    green_rgba = hex_rgba("#00E676")

    for frame, col_rgba, strength in (
        (FRAME_START, red_rgba, 9.5),
        (FRAME_INTERCEPT, red_rgba, 12.0),
        (FRAME_ALL_CLEAR_START, green_rgba, 10.5),
        (FRAME_END, green_rgba, 7.5),
    ):
        _keyframe_socket(em_col_sock, frame, col_rgba)
        _keyframe_socket(base_col_sock, frame, col_rgba)
        _keyframe_socket(em_str_sock, frame, strength)

    rishon_xy = latlon_to_bu(31.97, 34.79)
    rishon_max_z = _max_terrain_z_box(rishon_xy.x - 1.9, rishon_xy.x + 1.9, rishon_xy.y - 1.9, rishon_xy.y + 1.9, step=0.6)
    rishon_pos = Vector((rishon_xy.x, rishon_xy.y, max(0.24, rishon_max_z) + 0.18))
    target_ring = _add_torus_mesh(
        "Target_Alert_Ring_Rishon",
        major_radius=1.55,
        minor_radius=0.075,
        col=col,
        mat=mat_target,
    )
    target_ring.location = rishon_pos
    for frame in range(FRAME_START, FRAME_END + 1, 15):
        pulse = 1.0 + (0.28 if (frame // 15) % 2 == 1 else 0.0)
        if frame >= FRAME_ALL_CLEAR_START:
            pulse = 1.0 + (0.14 if (frame // 15) % 2 == 1 else 0.0)
        target_ring.scale = (pulse, pulse, 1.0)
        target_ring.keyframe_insert(data_path="scale", frame=frame)
    _set_interpolation(target_ring, "BEZIER", "scale")

    target_ring_inner = _add_torus_mesh(
        "Target_Alert_Ring_Inner",
        major_radius=0.82,
        minor_radius=0.042,
        col=col,
        mat=mat_target,
    )
    target_ring_inner.location = rishon_pos + Vector((0.0, 0.0, 0.02))

    # 8) City beacon pins, orbs, leader lines & crisp ASCII labels cleared above local hills
    for city_name, lat, lon, is_target, (dx, dy), align_x in CITIES:
        cxy = latlon_to_bu(lat, lon)
        cz = max(0.22, terrain_height(cxy.x, cxy.y))
        pos = Vector((cxy.x, cxy.y, cz))
        mat_beacon = mat_target if is_target else mat_city_cyan
        slug = city_name.replace(" ", "_")

        bm_cyl = bmesh.new()
        bmesh.ops.create_cone(
            bm_cyl,
            cap_ends=True,
            cap_tris=False,
            segments=18,
            radius1=0.22 if is_target else 0.14,
            radius2=0.08 if is_target else 0.06,
            depth=0.68 if is_target else 0.50,
        )
        bmesh.ops.translate(bm_cyl, verts=bm_cyl.verts, vec=(0.0, 0.0, 0.34 if is_target else 0.25))
        beacon = _build_mesh_from_bmesh(f"City_Beacon_{slug}", bm_cyl, col, mat_beacon, smooth=True)
        beacon.location = pos

        bm_orb = bmesh.new()
        bmesh.ops.create_uvsphere(bm_orb, u_segments=16, v_segments=12, radius=0.22 if is_target else 0.14)
        orb = _build_mesh_from_bmesh(f"City_Orb_{slug}", bm_orb, col, mat_beacon, smooth=True)
        orb.location = pos + Vector((0.0, 0.0, 0.74 if is_target else 0.55))

        span_x = len(city_name) * 0.78
        lx0 = pos.x + dx if align_x == "LEFT" else pos.x + dx - span_x
        lx1 = pos.x + dx + span_x if align_x == "LEFT" else pos.x + dx
        ly = pos.y + dy
        max_label_z = _max_terrain_z_box(lx0, lx1, ly - 0.9, ly + 0.9, step=0.7)
        label_z = max(0.55, max_label_z + 0.58)
        label_pos = Vector((pos.x + dx, ly, label_z))
        leader_end = label_pos + Vector((0.25 if align_x == "RIGHT" else -0.25, 0.0, -0.02))
        leader_mid_z = max(label_z, _max_terrain_z_box(pos.x, leader_end.x, pos.y - 0.4, leader_end.y + 0.4, step=0.7) + 0.42)
        _add_poly_ring(
            f"City_Leader_{slug}",
            [
                pos + Vector((0.0, 0.0, 0.30)),
                Vector(((pos.x + leader_end.x) * 0.5, (pos.y + leader_end.y) * 0.5, leader_mid_z)),
                leader_end,
            ],
            col,
            0.022,
            mat_target if is_target else mat_leader,
            cyclic=False,
        )
        _add_text_object(
            f"City_Label_{slug}",
            city_name,
            label_pos,
            size=1.32 if is_target else 1.04,
            col=col,
            mat=mat_target_label if is_target else mat_city_label,
            align_x=align_x,
            extrude=0.022,
        )

    hud_label = _add_text_object(
        "HUD_Disclaimer_Label",
        "SIMULATED TRAJECTORY - VISUALIZATION ONLY",
        Vector((-0.56, 0.30, -1.0)),
        size=0.0155,
        col=col,
        mat=mat_hud,
        align_x="LEFT",
        extrude=0.0,
    )

    return {
        "terrain": terrain_obj,
        "sea_plane": sea_plane,
        "rishon_pos": rishon_pos,
        "target_ring": target_ring,
        "hud_label": hud_label,
    }


# ---------------------------------------------------------------------------
# 3. Hero Multi-Part Incoming Ballistic Missile (`02_Incoming_Threat`)
# ---------------------------------------------------------------------------


def _build_exhaust_plume(
    name: str,
    parent: bpy.types.Object,
    col: bpy.types.Collection,
    offset_y: float,
    length: float,
    radius: float,
    inner_hex: str,
    outer_hex: str,
    strength: float,
    active_frames: tuple[int, int, int, int],
) -> tuple[bpy.types.Object, bpy.types.Object]:
    """Attach a dual-layer flame plume (inner hot core + translucent outer sheath)."""
    f_off0, f_on, f_dim, f_off1 = active_frames
    rot_back = Matrix.Rotation(math.radians(90.0), 4, "X")  # cone apex points -Y

    mat_in, in_socks = _make_fading_emission_material(f"Mat_{name}_In", inner_hex, strength=0.0, alpha=0.0)
    bm_in = bmesh.new()
    bmesh.ops.create_cone(
        bm_in, cap_ends=True, cap_tris=True, segments=16, radius1=radius * 0.55, radius2=0.01, depth=length * 0.72,
        matrix=Matrix.Translation((0.0, offset_y - length * 0.36, 0.0)) @ rot_back,
    )
    inner = _build_mesh_from_bmesh(f"{name}_Core", bm_in, col, mat_in, smooth=True)
    inner.parent = parent

    mat_out, out_socks = _make_fading_emission_material(f"Mat_{name}_Out", outer_hex, strength=0.0, alpha=0.0)
    bm_out = bmesh.new()
    bmesh.ops.create_cone(
        bm_out, cap_ends=True, cap_tris=True, segments=18, radius1=radius, radius2=0.02, depth=length,
        matrix=Matrix.Translation((0.0, offset_y - length * 0.50, 0.0)) @ rot_back,
    )
    outer = _build_mesh_from_bmesh(f"{name}_Sheath", bm_out, col, mat_out, smooth=True)
    outer.parent = parent

    for f, st_i, al_i, st_o, al_o in (
        (FRAME_START, 0.0, 0.0, 0.0, 0.0),
        (max(FRAME_START, f_off0), 0.0, 0.0, 0.0, 0.0),
        (f_on, strength * 1.4, 0.95, strength * 0.95, 0.60),
        (f_dim, strength * 0.85, 0.85, strength * 0.55, 0.42),
        (f_off1, 0.0, 0.0, 0.0, 0.0),
    ):
        _keyframe_socket(in_socks["strength"], f, st_i)
        _keyframe_socket(in_socks["alpha"], f, al_i)
        _keyframe_socket(out_socks["strength"], f, st_o)
        _keyframe_socket(out_socks["alpha"], f, al_o)

    return inner, outer


def _build_incoming_missile_mesh(col: bpy.types.Collection) -> bpy.types.Object:
    mat_body, _, bsdf_body, _ = _new_material("Mat_Incoming_Body")
    _set_input(bsdf_body, ("Base Color",), hex_rgba("#282F3A"))
    _set_input(bsdf_body, ("Metallic",), 0.82)
    _set_input(bsdf_body, ("Roughness",), 0.30)

    mat_band, _, bsdf_band, _ = _new_material("Mat_Incoming_Collar")
    _set_input(bsdf_band, ("Base Color",), hex_rgba("#141920"))
    _set_input(bsdf_band, ("Metallic",), 0.90)
    _set_input(bsdf_band, ("Roughness",), 0.25)

    mat_warhead, _ = _make_emission_material("Mat_Incoming_Warhead_Heat", "#FF6D2A", strength=4.2)
    mat_nozzle, _ = _make_emission_material("Mat_Incoming_Nozzle", "#FF4500", strength=16.0)

    bm = bmesh.new()
    rot_y = Matrix.Rotation(math.radians(-90.0), 4, "X")  # +Z -> +Y

    # Main fuselage
    ret_body = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=28, radius1=0.23, radius2=0.21, depth=1.95,
        matrix=Matrix.Translation((0.0, -0.40, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_body["verts"])):
        f.material_index = 0

    # Raised dark aerospace panel rings
    for ry in (-1.05, -0.25, 0.42):
        ret_ring = bmesh.ops.create_cone(
            bm, cap_ends=True, cap_tris=False, segments=28, radius1=0.242, radius2=0.242, depth=0.10,
            matrix=Matrix.Translation((0.0, ry, 0.0)) @ rot_y,
        )
        for f in set().union(*(v.link_faces for v in ret_ring["verts"])):
            f.material_index = 1

    # Ogive reentry nose cone
    rings = []
    segs, nose_steps = 28, 10
    for s in range(nose_steps + 1):
        t = s / nose_steps
        y = 0.57 + t * 1.22
        r = max(0.012, 0.21 * ((1.0 - t) ** 0.68))
        rings.append([bm.verts.new((r * math.cos(2 * math.pi * k / segs), y, r * math.sin(2 * math.pi * k / segs))) for k in range(segs)])
    for s in range(nose_steps):
        for k in range(segs):
            kn = (k + 1) % segs
            f = bm.faces.new((rings[s][k], rings[s][kn], rings[s + 1][kn], rings[s + 1][k]))
            f.material_index = 2 if s >= 4 else 1
    bm.faces.new(rings[-1]).material_index = 2

    # 4 beveled swept tail fins
    for i in range(4):
        rot_fin = Matrix.Rotation(math.radians(i * 90.0 + 45.0), 4, "Y")
        fin_verts = [
            Vector((0.21, -0.72, -0.025)), Vector((0.68, -1.32, -0.015)),
            Vector((0.68, -1.46, -0.015)), Vector((0.21, -1.38, -0.025)),
            Vector((0.21, -0.72, 0.025)), Vector((0.68, -1.32, 0.015)),
            Vector((0.68, -1.46, 0.015)), Vector((0.21, -1.38, 0.025)),
        ]
        v = [bm.verts.new(rot_fin @ p) for p in fin_verts]
        for fv in (
            (v[0], v[1], v[2], v[3]), (v[7], v[6], v[5], v[4]),
            (v[0], v[4], v[5], v[1]), (v[1], v[5], v[6], v[2]),
            (v[2], v[6], v[7], v[3]), (v[3], v[7], v[4], v[0]),
        ):
            bm.faces.new(fv).material_index = 1

    # Recessed glowing nozzle bell
    ret_noz = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=22, radius1=0.14, radius2=0.20, depth=0.26,
        matrix=Matrix.Translation((0.0, -1.48, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_noz["verts"])):
        f.material_index = 3

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = _build_mesh_from_bmesh("Incoming_Missile", bm, col, smooth=True)
    for m in (mat_body, mat_band, mat_warhead, mat_nozzle):
        obj.data.materials.append(m)
    return obj


def build_incoming_threat(col: bpy.types.Collection) -> dict[str, Any]:
    p0 = Vector((36.0, 16.0, 0.5))
    h0 = Vector((25.0, 12.0, 21.5))
    h1 = Vector((9.5, 3.0, 18.0))
    p1 = latlon_to_bu(31.97, 34.79, 0.25)

    path_incoming = _add_curve_object("Path_Incoming", p0, h0, h1, p1, col=col, resolution=64)
    path_incoming.hide_render = True

    missile = _build_incoming_missile_mesh(col)
    con = missile.constraints.new(type="FOLLOW_PATH")
    con.name = "Follow_Incoming_Path"
    con.target = path_incoming
    con.use_fixed_location = True
    con.use_curve_follow = True
    con.forward_axis = "FORWARD_Y"
    con.up_axis = "UP_Z"
    con.offset_factor = 0.0
    con.keyframe_insert(data_path="offset_factor", frame=FRAME_START)
    con.offset_factor = INCOMING_HIT_FACTOR
    con.keyframe_insert(data_path="offset_factor", frame=FRAME_INTERCEPT)
    _set_interpolation(missile, "LINEAR", "offset_factor")

    plume_in, plume_out = _build_exhaust_plume(
        "Incoming_Plume", missile, col,
        offset_y=-1.56, length=1.65, radius=0.22,
        inner_hex="#FFF2C2", outer_hex="#FF4500", strength=11.0,
        active_frames=(1, 2, 130, FRAME_HIDE_MISSILES),
    )

    for obj in (missile, plume_in, plume_out):
        _keyframe_visibility(obj, FRAME_START, False)
        _keyframe_visibility(obj, FRAME_INTERCEPT, False)
        _keyframe_visibility(obj, FRAME_HIDE_MISSILES, True)

    # Dual-layer rocket trail: hot narrow core + wider billowing smoke contrail
    mat_core, core_socks = _make_fading_emission_material("Mat_Trail_Incoming_Core", "#FF6D2A", strength=10.5, alpha=1.0)
    trail_core = _add_curve_object("Trail_Incoming", p0, h0, h1, p1, col=col, resolution=64, bevel_depth=0.042, mat=mat_core)

    mat_smoke, smoke_socks = _make_smoke_trail_material(
        "Mat_Trail_Incoming_Smoke", core_hex="#FF9457", cool_hex="#5A6F8C", strength=3.8, alpha=0.52
    )
    trail_smoke = _add_curve_object("Trail_Incoming_Smoke", p0, h0, h1, p1, col=col, resolution=64, bevel_depth=0.24, mat=mat_smoke)

    for tr in (trail_core, trail_smoke):
        tr.data.bevel_factor_start = 0.0
        tr.data.bevel_factor_end = 0.0
        tr.data.keyframe_insert(data_path="bevel_factor_end", frame=FRAME_START)
        tr.data.bevel_factor_end = INCOMING_HIT_FACTOR
        tr.data.keyframe_insert(data_path="bevel_factor_end", frame=FRAME_INTERCEPT)
        _set_interpolation(tr.data, "LINEAR", "bevel_factor_end")

    for frame, c_st, c_al, s_st, s_al in (
        (FRAME_START, 10.5, 1.0, 3.2, 0.46),
        (FRAME_INTERCEPT, 11.0, 1.0, 3.6, 0.48),
        (148, 6.2, 0.72, 2.2, 0.42),
        (165, 1.8, 0.30, 0.85, 0.30),
        (190, 0.35, 0.08, 0.25, 0.16),
        (225, 0.05, 0.01, 0.05, 0.04),
        (FRAME_END, 0.02, 0.005, 0.03, 0.02),
    ):
        _keyframe_socket(core_socks["strength"], frame, c_st)
        _keyframe_socket(core_socks["alpha"], frame, c_al)
        _keyframe_socket(smoke_socks["strength"], frame, s_st)
        _keyframe_socket(smoke_socks["alpha"], frame, s_al)

    bpy.context.scene.frame_set(FRAME_INTERCEPT)
    dg = bpy.context.evaluated_depsgraph_get()
    p_hit = missile.evaluated_get(dg).matrix_world.translation.copy()

    return {"missile": missile, "path": path_incoming, "trail": trail_core, "p_hit": p_hit}


# ---------------------------------------------------------------------------
# 4. Hero Two-Stage Arrow 3 Interceptor (`03_Arrow3_Interceptor`)
# ---------------------------------------------------------------------------


def _build_arrow3_kill_vehicle(col: bpy.types.Collection) -> bpy.types.Object:
    mat_kv, _, bsdf_kv, _ = _new_material("Mat_Arrow3_KV_Body")
    _set_input(bsdf_kv, ("Base Color",), hex_rgba("#D8E2EC"))
    _set_input(bsdf_kv, ("Metallic",), 0.72)
    _set_input(bsdf_kv, ("Roughness",), 0.22)

    mat_gold, _, bsdf_gold, _ = _new_material("Mat_Arrow3_Gold_Collar")
    _set_input(bsdf_gold, ("Base Color",), hex_rgba("#C8A24A"))
    _set_input(bsdf_gold, ("Metallic",), 0.94)
    _set_input(bsdf_gold, ("Roughness",), 0.20)

    mat_cyan, _ = _make_emission_material("Mat_Arrow3_Cyan_Band", "#00E5FF", strength=8.5)

    mat_dome, _, bsdf_dome, _ = _new_material("Mat_Arrow3_Seeker_Dome")
    _set_input(bsdf_dome, ("Base Color",), hex_rgba("#091C28"))
    _set_input(bsdf_dome, ("Metallic",), 0.92)
    _set_input(bsdf_dome, ("Roughness",), 0.06)
    _set_input(bsdf_dome, ("Emission Color", "Emission"), hex_rgba("#00B4D8"))
    _set_input(bsdf_dome, ("Emission Strength",), 1.6)

    bm = bmesh.new()
    rot_y = Matrix.Rotation(math.radians(-90.0), 4, "X")

    ret_body = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=20, radius1=0.19, radius2=0.155, depth=1.08,
        matrix=Matrix.Translation((0.0, -0.20, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_body["verts"])):
        f.material_index = 0

    ret_gold = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=20, radius1=0.165, radius2=0.155, depth=0.16,
        matrix=Matrix.Translation((0.0, 0.28, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_gold["verts"])):
        f.material_index = 1

    ret_band = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=20, radius1=0.205, radius2=0.195, depth=0.18,
        matrix=Matrix.Translation((0.0, -0.62, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_band["verts"])):
        f.material_index = 2

    ret_dome = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=20, radius1=0.152, radius2=0.045, depth=0.46,
        matrix=Matrix.Translation((0.0, 0.59, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_dome["verts"])):
        f.material_index = 3

    for i in range(4):
        rot_tab = Matrix.Rotation(math.radians(i * 90.0), 4, "Y")
        verts_tab = [
            Vector((0.17, -0.35, -0.025)), Vector((0.38, -0.56, -0.015)),
            Vector((0.38, -0.70, -0.015)), Vector((0.18, -0.72, -0.025)),
            Vector((0.17, -0.35, 0.025)), Vector((0.38, -0.56, 0.015)),
            Vector((0.38, -0.70, 0.015)), Vector((0.18, -0.72, 0.025)),
        ]
        v = [bm.verts.new(rot_tab @ p) for p in verts_tab]
        for fv in (
            (v[0], v[1], v[2], v[3]), (v[7], v[6], v[5], v[4]),
            (v[0], v[4], v[5], v[1]), (v[1], v[5], v[6], v[2]),
            (v[2], v[6], v[7], v[3]), (v[3], v[7], v[4], v[0]),
        ):
            bm.faces.new(fv).material_index = 1

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    kv = _build_mesh_from_bmesh("Arrow3_KillVehicle", bm, col, smooth=True)
    for m in (mat_kv, mat_gold, mat_cyan, mat_dome):
        kv.data.materials.append(m)
    return kv


def _build_arrow3_booster(col: bpy.types.Collection) -> bpy.types.Object:
    mat_boost, _, bsdf_boost, _ = _new_material("Mat_Arrow3_Booster_Body")
    _set_input(bsdf_boost, ("Base Color",), hex_rgba("#CBD5E1"))
    _set_input(bsdf_boost, ("Metallic",), 0.55)
    _set_input(bsdf_boost, ("Roughness",), 0.28)

    mat_dark, _, bsdf_dark, _ = _new_material("Mat_Arrow3_Booster_Bands")
    _set_input(bsdf_dark, ("Base Color",), hex_rgba("#1B222C"))
    _set_input(bsdf_dark, ("Metallic",), 0.85)
    _set_input(bsdf_dark, ("Roughness",), 0.30)

    mat_trim, _ = _make_emission_material("Mat_Arrow3_Booster_Trim", "#00E5FF", strength=5.0)
    mat_noz, _ = _make_emission_material("Mat_Arrow3_Booster_Nozzle", "#38BDF8", strength=11.0)

    bm = bmesh.new()
    rot_y = Matrix.Rotation(math.radians(-90.0), 4, "X")

    ret_cyl = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=28, radius1=0.28, radius2=0.24, depth=2.36,
        matrix=Matrix.Translation((0.0, -0.025, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_cyl["verts"])):
        f.material_index = 0

    for ry, r_b, dp in ((-0.75, 0.286, 0.16), (0.35, 0.264, 0.14), (0.98, 0.252, 0.20)):
        ret_b = bmesh.ops.create_cone(
            bm, cap_ends=True, cap_tris=False, segments=28, radius1=r_b, radius2=r_b * 0.99, depth=dp,
            matrix=Matrix.Translation((0.0, ry, 0.0)) @ rot_y,
        )
        for f in set().union(*(v.link_faces for v in ret_b["verts"])):
            f.material_index = 1

    # Umbilical raceway spine along +Z
    ret_umb = bmesh.ops.create_cube(
        bm, size=1.0,
        matrix=Matrix.Translation((0.0, -0.08, 0.27)) @ Matrix.Diagonal((0.07, 1.95, 0.06, 1.0)),
    )
    for f in set().union(*(v.link_faces for v in ret_umb["verts"])):
        f.material_index = 1

    ret_ring = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=28, radius1=0.258, radius2=0.238, depth=0.14,
        matrix=Matrix.Translation((0.0, 1.12, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_ring["verts"])):
        f.material_index = 2

    ret_noz = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=22, radius1=0.21, radius2=0.265, depth=0.28,
        matrix=Matrix.Translation((0.0, -1.29, 0.0)) @ rot_y,
    )
    for f in set().union(*(v.link_faces for v in ret_noz["verts"])):
        f.material_index = 3

    for i in range(4):
        rot_fin = Matrix.Rotation(math.radians(i * 90.0 + 45.0), 4, "Y")
        verts_fin = [
            Vector((0.25, -0.45, -0.025)), Vector((0.76, -1.08, -0.015)),
            Vector((0.76, -1.26, -0.015)), Vector((0.26, -1.20, -0.025)),
            Vector((0.25, -0.45, 0.025)), Vector((0.76, -1.08, 0.015)),
            Vector((0.76, -1.26, 0.015)), Vector((0.26, -1.20, 0.025)),
        ]
        v = [bm.verts.new(rot_fin @ p) for p in verts_fin]
        for fv in (
            (v[0], v[1], v[2], v[3]), (v[7], v[6], v[5], v[4]),
            (v[0], v[4], v[5], v[1]), (v[1], v[5], v[6], v[2]),
            (v[2], v[6], v[7], v[3]), (v[3], v[7], v[4], v[0]),
        ):
            bm.faces.new(fv).material_index = 1

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    booster = _build_mesh_from_bmesh("Arrow3_Booster", bm, col, smooth=True)
    for m in (mat_boost, mat_dark, mat_trim, mat_noz):
        booster.data.materials.append(m)
    return booster


def build_arrow3_interceptor(col: bpy.types.Collection, p_hit: Vector) -> dict[str, Any]:
    root = bpy.data.objects.new("Arrow3_Root", None)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = 1.0
    _link_to_collection(root, col)

    l_xy = latlon_to_bu(*ARROW3_SITE_LATLON)
    p_launch = Vector((l_xy.x, l_xy.y, max(0.20, terrain_height(l_xy.x, l_xy.y)) + 0.12))
    h0 = Vector((p_launch.x + 2.8, p_launch.y + 1.0, 8.6))
    h1 = Vector((p_hit.x - 4.0, p_hit.y - 1.7, p_hit.z - 0.5))
    p1 = p_hit.copy()

    path_arrow3 = _add_curve_object("Path_Arrow3", p_launch, h0, h1, p1, col=col, resolution=64)
    path_arrow3.hide_render = True
    path_arrow3.parent = root

    kv = _build_arrow3_kill_vehicle(col)
    kv.parent = root
    con = kv.constraints.new(type="FOLLOW_PATH")
    con.name = "Follow_Arrow3_Path"
    con.target = path_arrow3
    con.use_fixed_location = True
    con.use_curve_follow = True
    con.forward_axis = "FORWARD_Y"
    con.up_axis = "UP_Z"
    con.offset_factor = 0.0
    con.keyframe_insert(data_path="offset_factor", frame=FRAME_ARROW3_LAUNCH)
    con.offset_factor = 1.0
    con.keyframe_insert(data_path="offset_factor", frame=FRAME_INTERCEPT)
    _set_interpolation(kv, "LINEAR", "offset_factor")

    kv_plume_in, kv_plume_out = _build_exhaust_plume(
        "Arrow3_KV_Plume", kv, col,
        offset_y=-0.76, length=0.95, radius=0.14,
        inner_hex="#E8FCFF", outer_hex="#00E5FF", strength=12.0,
        active_frames=(FRAME_SEPARATION - 1, FRAME_SEPARATION + 1, 138, FRAME_HIDE_MISSILES),
    )

    for obj in (kv, kv_plume_in, kv_plume_out):
        _keyframe_visibility(obj, FRAME_START, True)
        _keyframe_visibility(obj, FRAME_ARROW3_LAUNCH - 1, True)
        _keyframe_visibility(obj, FRAME_ARROW3_LAUNCH, False)
        _keyframe_visibility(obj, FRAME_INTERCEPT, False)
        _keyframe_visibility(obj, FRAME_HIDE_MISSILES, True)

    booster = _build_arrow3_booster(col)
    booster.parent = root
    booster.rotation_mode = "XYZ"

    b_plume_in, b_plume_out = _build_exhaust_plume(
        "Arrow3_Booster_Plume", booster, col,
        offset_y=-1.42, length=1.85, radius=0.25,
        inner_hex="#FFFFFF", outer_hex="#38BDF8", strength=14.0,
        active_frames=(FRAME_ARROW3_LAUNCH - 1, FRAME_ARROW3_LAUNCH + 1, FRAME_SEPARATION - 1, FRAME_SEPARATION),
    )

    scene = bpy.context.scene
    kv_local_back = Vector((0.0, -1.96, 0.0))
    prev_booster_pos = None
    sep_vel = Vector((0.0, 0.0, 0.0))
    sep_pos = Vector((0.0, 0.0, 0.0))
    sep_eul = Euler((0.0, 0.0, 0.0), "XYZ")
    sep_point_world = Vector((0.0, 0.0, 0.0))

    for frame in range(FRAME_ARROW3_LAUNCH, FRAME_SEPARATION):
        scene.frame_set(frame)
        dg = bpy.context.evaluated_depsgraph_get()
        kv_mat = kv.evaluated_get(dg).matrix_world
        b_pos = kv_mat @ kv_local_back
        b_eul = kv_mat.to_euler("XYZ")
        if prev_booster_pos is not None:
            sep_vel = b_pos - prev_booster_pos
        prev_booster_pos = b_pos.copy()
        sep_pos = b_pos.copy()
        sep_eul = b_eul.copy()
        sep_point_world = kv_mat @ Vector((0.0, -0.82, 0.0))
        booster.location = b_pos
        booster.rotation_euler = b_eul
        booster.keyframe_insert(data_path="location", frame=frame)
        booster.keyframe_insert(data_path="rotation_euler", frame=frame)

    fwd_dir = sep_vel.normalized() if sep_vel.length > 1e-5 else Vector((0.5, 0.2, 0.8))
    eject_vel = sep_vel * 0.22 - fwd_dir * 0.16 + Vector((-0.05, -0.06, -0.06))
    gravity = Vector((0.0, 0.0, -0.011))
    cur_pos, cur_vel = sep_pos.copy(), eject_vel.copy()
    sep_gap_f98 = 0.0
    for frame in range(FRAME_SEPARATION, 159):
        cur_pos = cur_pos + cur_vel
        cur_vel = cur_vel + gravity
        dt = float(frame - FRAME_SEPARATION + 1)
        booster.location = cur_pos
        booster.rotation_euler = Euler(
            (sep_eul.x + dt * 0.062, sep_eul.y + dt * 0.028, sep_eul.z - dt * 0.036),
            "XYZ",
        )
        booster.keyframe_insert(data_path="location", frame=frame)
        booster.keyframe_insert(data_path="rotation_euler", frame=frame)
        if frame == 98:
            scene.frame_set(98)
            dg = bpy.context.evaluated_depsgraph_get()
            sep_gap_f98 = (kv.evaluated_get(dg).matrix_world.translation - cur_pos).length

    for obj in (booster, b_plume_in, b_plume_out):
        _keyframe_visibility(obj, FRAME_START, True)
        _keyframe_visibility(obj, FRAME_ARROW3_LAUNCH - 1, True)
        _keyframe_visibility(obj, FRAME_ARROW3_LAUNCH, False)
        _keyframe_visibility(obj, 158, False)
        _keyframe_visibility(obj, 159, True)

    # Delicate translucent separation gas ring + subtle puff
    mat_sep, sep_socks = _make_fading_emission_material("Mat_Arrow3_Sep_Flash", "#9CEFFF", strength=0.0, alpha=0.0)
    sep_puff = _add_torus_mesh("Arrow3_Sep_Ring", major_radius=0.45, minor_radius=0.022, col=col, mat=mat_sep)
    sep_puff.parent = root
    sep_puff.location = sep_point_world
    sep_puff.rotation_euler = sep_eul
    for f, sc, st, al in (
        (FRAME_SEPARATION - 1, 0.05, 0.0, 0.0),
        (FRAME_SEPARATION, 0.72, 6.5, 0.75),
        (98, 1.85, 3.8, 0.40),
        (103, 2.95, 0.0, 0.0),
    ):
        sep_puff.scale = (sc, sc, sc)
        sep_puff.keyframe_insert(data_path="scale", frame=f)
        _keyframe_socket(sep_socks["strength"], f, st)
        _keyframe_socket(sep_socks["alpha"], f, al)

    # Dual-layer Arrow 3 trail: bright cyan core + wispy backlit contrail sheath
    mat_core, core_socks = _make_fading_emission_material("Mat_Trail_Arrow3_Core", "#00E5FF", strength=12.0, alpha=1.0)
    trail_core = _add_curve_object("Trail_Arrow3", p_launch, h0, h1, p1, col=col, resolution=64, bevel_depth=0.042, mat=mat_core)
    trail_core.parent = root

    mat_smoke, smoke_socks = _make_smoke_trail_material(
        "Mat_Trail_Arrow3_Smoke", core_hex="#8CEEFF", cool_hex="#537294", strength=4.0, alpha=0.52
    )
    trail_smoke = _add_curve_object("Trail_Arrow3_Smoke", p_launch, h0, h1, p1, col=col, resolution=64, bevel_depth=0.23, mat=mat_smoke)
    trail_smoke.parent = root

    for tr in (trail_core, trail_smoke):
        tr.data.bevel_factor_start = 0.0
        tr.data.bevel_factor_end = 0.0
        tr.data.keyframe_insert(data_path="bevel_factor_end", frame=FRAME_START)
        tr.data.keyframe_insert(data_path="bevel_factor_end", frame=FRAME_ARROW3_LAUNCH)
        tr.data.bevel_factor_end = 1.0
        tr.data.keyframe_insert(data_path="bevel_factor_end", frame=FRAME_INTERCEPT)
        _set_interpolation(tr.data, "LINEAR", "bevel_factor_end")

    for frame, c_st, c_al, s_st, s_al in (
        (FRAME_START, 12.0, 1.0, 3.4, 0.44),
        (FRAME_INTERCEPT, 12.5, 1.0, 3.8, 0.46),
        (148, 6.8, 0.72, 2.4, 0.40),
        (165, 1.9, 0.30, 0.90, 0.28),
        (190, 0.35, 0.08, 0.25, 0.15),
        (225, 0.05, 0.01, 0.05, 0.04),
        (FRAME_END, 0.02, 0.005, 0.03, 0.02),
    ):
        _keyframe_socket(core_socks["strength"], frame, c_st)
        _keyframe_socket(core_socks["alpha"], frame, c_al)
        _keyframe_socket(smoke_socks["strength"], frame, s_st)
        _keyframe_socket(smoke_socks["alpha"], frame, s_al)

    return {
        "root": root,
        "kv": kv,
        "booster": booster,
        "path": path_arrow3,
        "trail": trail_core,
        "sep_gap_f98": sep_gap_f98,
    }


# ---------------------------------------------------------------------------
# 5. Cinema-Grade Exo-Atmospheric Interception FX (`04_Interception_FX`)
# ---------------------------------------------------------------------------


def _build_turbulent_core_material() -> tuple[bpy.types.Material, dict[str, Any]]:
    mat = bpy.data.materials.new(name="Mat_FX_Core_Plasma")
    _ensure_use_nodes(mat)
    nt = mat.node_tree
    nt.nodes.clear()

    tex = nt.nodes.new("ShaderNodeTexCoord")
    tex.location = (-860, 0)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-620, 40)
    noise.inputs["Scale"].default_value = 4.2
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.68
    nt.links.new(tex.outputs["Object"], noise.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-360, 80)
    e0 = ramp.color_ramp.elements[0]
    e0.position = 0.22
    e0.color = hex_rgba("#FF6D00")
    e1 = ramp.color_ramp.elements[1]
    e1.position = 0.78
    e1.color = hex_rgba("#E0F8FF")
    emid = ramp.color_ramp.elements.new(0.52)
    emid.color = hex_rgba("#FFC857")
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])

    emit = nt.nodes.new("ShaderNodeEmission")
    emit.location = (-60, 60)
    emit.inputs["Strength"].default_value = 0.0
    nt.links.new(ramp.outputs["Color"], emit.inputs["Color"])

    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    trans.location = (-60, -120)

    alpha_mul = nt.nodes.new("ShaderNodeMath")
    alpha_mul.operation = "MULTIPLY"
    alpha_mul.location = (-100, 260)
    alpha_mul.inputs[1].default_value = 0.0
    nt.links.new(noise.outputs["Fac"], alpha_mul.inputs[0])

    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (220, 20)
    nt.links.new(alpha_mul.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(trans.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (440, 20)
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    return mat, {
        "strength": emit.inputs["Strength"],
        "alpha": alpha_mul.inputs[1],
        "e_hot": e1,
        "e_mid": emid,
    }


def _build_smoke_puff_material() -> tuple[bpy.types.Material, dict[str, Any]]:
    """Soft feathered smoke wisp using LayerWeight Facing falloff (zero dark polygon blobs!)."""
    mat = bpy.data.materials.new(name="Mat_FX_Smoke_Puff")
    _ensure_use_nodes(mat)
    nt = mat.node_tree
    nt.nodes.clear()

    tex = nt.nodes.new("ShaderNodeTexCoord")
    tex.location = (-860, 120)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-640, 120)
    noise.inputs["Scale"].default_value = 3.2
    noise.inputs["Detail"].default_value = 6.0
    nt.links.new(tex.outputs["Object"], noise.inputs["Vector"])

    # Soft spherical edge falloff (1 at center -> 0 at grazing silhouette)
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.location = (-640, -140)
    lw.inputs["Blend"].default_value = 0.55

    inv_edge = nt.nodes.new("ShaderNodeMath")
    inv_edge.operation = "SUBTRACT"
    inv_edge.location = (-440, -140)
    inv_edge.inputs[0].default_value = 1.0
    nt.links.new(lw.outputs["Facing"], inv_edge.inputs[1])

    edge_pow = nt.nodes.new("ShaderNodeMath")
    edge_pow.operation = "POWER"
    edge_pow.location = (-260, -140)
    edge_pow.inputs[1].default_value = 2.8
    nt.links.new(inv_edge.outputs["Value"], edge_pow.inputs[0])

    mask = nt.nodes.new("ShaderNodeMath")
    mask.operation = "MULTIPLY"
    mask.location = (-100, 40)
    nt.links.new(noise.outputs["Fac"], mask.inputs[0])
    nt.links.new(edge_pow.outputs["Value"], mask.inputs[1])

    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.location = (60, 120)
    mul.inputs[1].default_value = 0.0
    nt.links.new(mask.outputs["Value"], mul.inputs[0])

    emit = nt.nodes.new("ShaderNodeEmission")
    emit.location = (60, -100)
    emit.inputs["Color"].default_value = hex_rgba("#FFB86C")
    emit.inputs["Strength"].default_value = 0.0

    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    trans.location = (60, -240)

    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.location = (280, -20)
    nt.links.new(mul.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(trans.outputs["BSDF"], mix.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix.inputs[2])

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (500, -20)
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    return mat, {"color": emit.inputs["Color"], "strength": emit.inputs["Strength"], "alpha": mul.inputs[1]}


def build_interception_fx(col: bpy.types.Collection, p_hit: Vector) -> dict[str, Any]:
    # 1) Blinding kinetic flash light casting real specular reflections on the Mediterranean & Dead Sea
    light_data = bpy.data.lights.new(name="FX_Flash_Light", type="POINT")
    light_data.color = hex_rgba("#D8F3FF")[:3]
    light_data.shadow_soft_size = 1.5
    light_data.energy = 0.0
    flash_light = bpy.data.objects.new(name="FX_Flash_Light", object_data=light_data)
    flash_light.location = p_hit
    _link_to_collection(flash_light, col)
    for frame, energy in (
        (FRAME_START, 0.0),
        (FRAME_INTERCEPT - 1, 0.0),
        (FRAME_INTERCEPT, 65000.0),
        (FRAME_INTERCEPT + 1, 120000.0),
        (146, 38000.0),
        (158, 9000.0),
        (172, 0.0),
    ):
        light_data.energy = energy
        light_data.keyframe_insert(data_path="energy", frame=frame)

    # 2) Turbulent plasma fireball core
    mat_core, core_socks = _build_turbulent_core_material()
    bm_core = bmesh.new()
    bmesh.ops.create_uvsphere(bm_core, u_segments=40, v_segments=28, radius=1.0)
    core = _build_mesh_from_bmesh("FX_Core_Flash", bm_core, col, mat_core, smooth=True)
    core.location = p_hit
    for frame, scale, st, al in (
        (FRAME_INTERCEPT - 1, 0.05, 0.0, 0.0),
        (FRAME_INTERCEPT, 0.56, 13.0, 1.0),
        (FRAME_INTERCEPT + 1, 0.92, 10.5, 0.95),
        (146, 1.85, 7.2, 0.72),
        (155, 2.55, 3.6, 0.42),
        (172, 3.40, 0.0, 0.0),
    ):
        core.scale = (scale, scale, scale)
        core.keyframe_insert(data_path="scale", frame=frame)
        _keyframe_socket(core_socks["strength"], frame, st)
        _keyframe_socket(core_socks["alpha"], frame, al)

    # 3) Dual shockwave rings (razor-thin inner + wider soft halo)
    tilt = Euler((math.radians(32.0), math.radians(-24.0), math.radians(15.0)), "XYZ")
    mat_sw_in, sw_in_socks = _make_fading_emission_material("Mat_FX_Shockwave_Inner", "#B8F6FF", strength=0.0, alpha=0.0)
    sw_in = _add_torus_mesh("FX_Shockwave_Ring", major_radius=1.0, minor_radius=0.022, col=col, mat=mat_sw_in)
    sw_in.location = p_hit
    sw_in.rotation_euler = tilt
    for frame, scale, st, al in (
        (FRAME_INTERCEPT - 1, 0.10, 0.0, 0.0),
        (FRAME_INTERCEPT, 0.95, 13.0, 0.92),
        (FRAME_INTERCEPT + 1, 2.15, 11.5, 0.85),
        (152, 4.10, 6.2, 0.42),
        (174, 5.90, 0.0, 0.0),
    ):
        sw_in.scale = (scale, scale, scale * 0.85)
        sw_in.keyframe_insert(data_path="scale", frame=frame)
        _keyframe_socket(sw_in_socks["strength"], frame, st)
        _keyframe_socket(sw_in_socks["alpha"], frame, al)

    mat_sw_out, sw_out_socks = _make_fading_emission_material("Mat_FX_Shockwave_Outer", "#38BDF8", strength=0.0, alpha=0.0)
    sw_out = _add_torus_mesh("FX_Shockwave_Halo", major_radius=1.0, minor_radius=0.095, col=col, mat=mat_sw_out)
    sw_out.location = p_hit
    sw_out.rotation_euler = tilt
    for frame, scale, st, al in (
        (FRAME_INTERCEPT - 1, 0.10, 0.0, 0.0),
        (FRAME_INTERCEPT, 0.85, 5.5, 0.35),
        (FRAME_INTERCEPT + 1, 1.90, 4.8, 0.30),
        (154, 4.45, 2.4, 0.16),
        (178, 6.40, 0.0, 0.0),
    ):
        sw_out.scale = (scale, scale, scale * 0.85)
        sw_out.keyframe_insert(data_path="scale", frame=frame)
        _keyframe_socket(sw_out_socks["strength"], frame, st)
        _keyframe_socket(sw_out_socks["alpha"], frame, al)

    # 4) 180 sharp white-gold sparks + 120 glowing orange-amber tumbling debris shards
    sparks_col = bpy.data.collections.new("FX_Sparks_Group")
    col.children.link(sparks_col)

    mat_spark, spark_socks = _make_fading_emission_material("Mat_FX_Sparks", "#FFF0B8", strength=0.0, alpha=0.0)
    mat_debris, debris_socks = _make_fading_emission_material("Mat_FX_Debris", "#FF7A28", strength=0.0, alpha=0.0)
    for frame, sp_st, sp_al, db_st, db_al in (
        (FRAME_INTERCEPT - 1, 0.0, 0.0, 0.0, 0.0),
        (FRAME_INTERCEPT, 14.5, 1.0, 11.0, 1.0),
        (FRAME_INTERCEPT + 1, 14.0, 1.0, 10.5, 1.0),
        (158, 9.0, 0.78, 7.0, 0.82),
        (195, 0.0, 0.0, 0.0, 0.0),
    ):
        _keyframe_socket(spark_socks["strength"], frame, sp_st)
        _keyframe_socket(spark_socks["alpha"], frame, sp_al)
        _keyframe_socket(debris_socks["strength"], frame, db_st)
        _keyframe_socket(debris_socks["alpha"], frame, db_al)

    bm_sp = bmesh.new()
    bmesh.ops.create_cone(bm_sp, cap_ends=True, cap_tris=True, segments=6, radius1=0.036, radius2=0.007, depth=1.0)
    spark_mesh = bpy.data.meshes.new("FX_Spark_Streak_Mesh")
    bm_sp.to_mesh(spark_mesh)
    bm_sp.free()
    _set_smooth(spark_mesh, True)
    spark_mesh.materials.append(mat_spark)

    bm_db = bmesh.new()
    bmesh.ops.create_icosphere(bm_db, subdivisions=1, radius=0.095, matrix=Matrix.Diagonal((1.4, 0.7, 0.55, 1.0)))
    debris_mesh = bpy.data.meshes.new("FX_Debris_Shard_Mesh")
    bm_db.to_mesh(debris_mesh)
    bm_db.free()
    _set_smooth(debris_mesh, False)
    debris_mesh.materials.append(mat_debris)

    rng = random.Random(42)
    z_axis = Vector((0.0, 0.0, 1.0))

    spark_count = 180
    for idx in range(spark_count):
        u = rng.uniform(-1.0, 1.0)
        theta = rng.uniform(0.0, 2.0 * math.pi)
        s = math.sqrt(max(0.0, 1.0 - u * u))
        direction = Vector((s * math.cos(theta), s * math.sin(theta), u)).normalized()

        r1 = rng.uniform(1.15, 3.85)
        r2 = r1 + rng.uniform(1.5, 3.4)
        r3 = r2 + rng.uniform(2.0, 3.8)
        r4 = r3 + rng.uniform(1.1, 2.6)
        sl = rng.uniform(0.42, 1.18)
        sw = rng.uniform(0.70, 1.25)

        obj = bpy.data.objects.new(f"FX_Spark_{idx:03d}", spark_mesh)
        _link_to_collection(obj, sparks_col)
        obj.rotation_mode = "QUATERNION"
        obj.rotation_quaternion = z_axis.rotation_difference(direction)
        for frame, dist, droop, sf in (
            (FRAME_INTERCEPT - 1, 0.0, 0.0, 0.001),
            (FRAME_INTERCEPT, r1 * 0.44, 0.0, 0.85),
            (FRAME_INTERCEPT + 1, r1, 0.03, 1.0),
            (146, r2, 0.16, 0.90),
            (162, r3, 0.65, 0.60),
            (195, r4, 1.65, 0.001),
        ):
            obj.location = p_hit + direction * dist + Vector((0.0, 0.0, -droop))
            obj.scale = (sw * sf, sw * sf, sl * sf)
            obj.keyframe_insert(data_path="location", frame=frame)
            obj.keyframe_insert(data_path="scale", frame=frame)

    debris_count = 120
    for idx in range(debris_count):
        u = rng.uniform(-1.0, 1.0)
        theta = rng.uniform(0.0, 2.0 * math.pi)
        s = math.sqrt(max(0.0, 1.0 - u * u))
        direction = Vector((s * math.cos(theta), s * math.sin(theta), u)).normalized()

        r1 = rng.uniform(0.85, 2.65)
        r2 = r1 + rng.uniform(1.1, 2.6)
        r3 = r2 + rng.uniform(1.6, 3.2)
        r4 = r3 + rng.uniform(0.8, 2.2)
        sc = rng.uniform(0.65, 1.45)

        obj = bpy.data.objects.new(f"FX_Debris_{idx:03d}", debris_mesh)
        _link_to_collection(obj, sparks_col)
        spin = Euler((rng.uniform(0, 6), rng.uniform(0, 6), rng.uniform(0, 6)), "XYZ")
        for frame, dist, droop, sf, rot_add in (
            (FRAME_INTERCEPT - 1, 0.0, 0.0, 0.001, 0.0),
            (FRAME_INTERCEPT, r1 * 0.45, 0.0, 0.9, 0.2),
            (FRAME_INTERCEPT + 1, r1, 0.06, 1.0, 0.6),
            (146, r2, 0.36, 0.95, 1.8),
            (165, r3, 1.75, 0.72, 4.2),
            (195, r4, 4.20, 0.001, 7.5),
        ):
            obj.location = p_hit + direction * dist + Vector((0.0, 0.0, -droop))
            obj.scale = (sc * sf, sc * sf, sc * sf)
            obj.rotation_euler = Euler((spin.x + rot_add, spin.y + rot_add * 0.7, spin.z - rot_add * 0.5), "XYZ")
            obj.keyframe_insert(data_path="location", frame=frame)
            obj.keyframe_insert(data_path="scale", frame=frame)
            obj.keyframe_insert(data_path="rotation_euler", frame=frame)

    # 5) 18 translucent expanding post-impact smoke puffs (fully cleared by F188)
    mat_smoke, sm_socks = _build_smoke_puff_material()
    for frame, col_hex, st, al in (
        (FRAME_INTERCEPT - 1, "#FFB86C", 0.0, 0.0),
        (FRAME_INTERCEPT + 1, "#FFB86C", 3.6, 0.42),
        (152, "#FF8C42", 1.9, 0.34),
        (170, "#4A6582", 0.35, 0.16),
        (188, "#4A6582", 0.0, 0.0),
    ):
        _keyframe_socket(sm_socks["color"], frame, hex_rgba(col_hex))
        _keyframe_socket(sm_socks["strength"], frame, st)
        _keyframe_socket(sm_socks["alpha"], frame, al)

    bm_sm = bmesh.new()
    bmesh.ops.create_uvsphere(bm_sm, u_segments=14, v_segments=10, radius=1.0)
    smoke_mesh = bpy.data.meshes.new("FX_Smoke_Puff_Mesh")
    bm_sm.to_mesh(smoke_mesh)
    bm_sm.free()
    _set_smooth(smoke_mesh, True)
    smoke_mesh.materials.append(mat_smoke)

    for idx in range(18):
        ang = rng.uniform(0.0, 2.0 * math.pi)
        el = rng.uniform(-0.7, 0.7)
        d = Vector((math.cos(ang) * math.cos(el), math.sin(ang) * math.cos(el), math.sin(el)))
        p_obj = bpy.data.objects.new(f"FX_Smoke_{idx:02d}", smoke_mesh)
        _link_to_collection(p_obj, sparks_col)
        base_r = rng.uniform(0.6, 1.5)
        for frame, dist, sc in (
            (FRAME_INTERCEPT - 1, 0.0, 0.01),
            (FRAME_INTERCEPT + 1, rng.uniform(0.4, 1.6), base_r * 0.65),
            (165, rng.uniform(1.8, 3.8), base_r * 1.35),
            (220, rng.uniform(3.0, 5.4), base_r * 1.95),
        ):
            p_obj.location = p_hit + d * dist
            p_obj.scale = (sc, sc, sc)
            p_obj.keyframe_insert(data_path="location", frame=frame)
            p_obj.keyframe_insert(data_path="scale", frame=frame)

    return {
        "flash_light": flash_light,
        "core": core,
        "spark_count": spark_count,
        "debris_count": debris_count,
    }


# ---------------------------------------------------------------------------
# 6. Orbital Night Sky, Moonlight, DOF, Compositor & Cycles OPTIX
# ---------------------------------------------------------------------------


def _setup_world() -> None:
    scene = bpy.context.scene
    world = scene.world or bpy.data.worlds.new("Oref_Orbital_World")
    scene.world = world
    _ensure_use_nodes(world)
    nt = world.node_tree
    nt.nodes.clear()

    tex = nt.nodes.new("ShaderNodeTexCoord")
    tex.location = (-1040, 0)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-840, 160)
    nt.links.new(tex.outputs["Generated"], sep.inputs["Vector"])

    # Note: Camera looks slightly downward from Z=+26..32, so backdrop rays sit near dir.z in [-0.38..+0.08]
    sky_map = nt.nodes.new("ShaderNodeMapRange")
    sky_map.clamp = True
    sky_map.location = (-640, 180)
    sky_map.inputs["From Min"].default_value = -0.45
    sky_map.inputs["From Max"].default_value = -0.04
    nt.links.new(sep.outputs["Z"], sky_map.inputs["Value"])

    sky_ramp = nt.nodes.new("ShaderNodeValToRGB")
    sky_ramp.location = (-400, 180)
    e0 = sky_ramp.color_ramp.elements[0]
    e0.position = 0.0
    e0.color = hex_rgba("#071426")
    e1 = sky_ramp.color_ramp.elements[1]
    e1.position = 1.0
    e1.color = hex_rgba("#01050D")
    nt.links.new(sky_map.outputs["Result"], sky_ramp.inputs["Fac"])

    # Dual-layer crisp Voronoi starfield sized to survive OpenImageDenoise cleanly
    def _star_layer(scale: float, thresh: float, power: float, strength: float, loc_y: float) -> Any:
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.location = (-800, loc_y)
        vor.inputs["Scale"].default_value = scale
        nt.links.new(tex.outputs["Generated"], vor.inputs["Vector"])

        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.clamp = True
        mr.location = (-600, loc_y)
        mr.inputs["From Min"].default_value = 0.0
        mr.inputs["From Max"].default_value = thresh
        mr.inputs["To Min"].default_value = 1.0
        mr.inputs["To Max"].default_value = 0.0
        nt.links.new(vor.outputs["Distance"], mr.inputs["Value"])

        pw = nt.nodes.new("ShaderNodeMath")
        pw.operation = "POWER"
        pw.location = (-420, loc_y)
        pw.inputs[1].default_value = power
        nt.links.new(mr.outputs["Result"], pw.inputs[0])

        sc = nt.nodes.new("ShaderNodeMath")
        sc.operation = "MULTIPLY"
        sc.location = (-240, loc_y)
        sc.inputs[1].default_value = strength
        nt.links.new(pw.outputs["Value"], sc.inputs[0])
        return sc.outputs["Value"]

    s_hero = _star_layer(scale=58.0, thresh=0.052, power=2.2, strength=8.5, loc_y=-120)
    s_fine = _star_layer(scale=140.0, thresh=0.044, power=2.0, strength=4.8, loc_y=-340)

    s_sum = nt.nodes.new("ShaderNodeMath")
    s_sum.operation = "ADD"
    s_sum.location = (-60, -220)
    nt.links.new(s_hero, s_sum.inputs[0])
    nt.links.new(s_fine, s_sum.inputs[1])

    # Keep stars strictly in the orbital backdrop behind arcs (dir.z > -0.36)
    horiz_gate = nt.nodes.new("ShaderNodeMapRange")
    horiz_gate.clamp = True
    horiz_gate.location = (-240, -520)
    horiz_gate.inputs["From Min"].default_value = -0.38
    horiz_gate.inputs["From Max"].default_value = -0.14
    nt.links.new(sep.outputs["Z"], horiz_gate.inputs["Value"])

    star_final = nt.nodes.new("ShaderNodeMath")
    star_final.operation = "MULTIPLY"
    star_final.location = (110, -220)
    nt.links.new(s_sum.outputs["Value"], star_final.inputs[0])
    nt.links.new(horiz_gate.outputs["Result"], star_final.inputs[1])

    star_col = nt.nodes.new("ShaderNodeMix")
    star_col.data_type = "RGBA"
    star_col.blend_type = "ADD"
    star_col.clamp_factor = False
    star_col.location = (140, 120)
    star_col.inputs["B"].default_value = hex_rgba("#DCEEFF")
    nt.links.new(star_final.outputs["Value"], star_col.inputs["Factor"])
    nt.links.new(sky_ramp.outputs["Color"], star_col.inputs["A"])

    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (340, 120)
    bg.inputs["Strength"].default_value = 1.15
    nt.links.new(star_col.outputs["Result"], bg.inputs["Color"])

    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (540, 120)
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def _configure_glare_node(glare: Any) -> None:
    for names, val in (
        (("Type",), "Fog Glow"),
        (("Quality",), "Medium"),
        (("Threshold",), 1.4),
        (("Size",), 0.65),
        (("Mix",), 0.0),
    ):
        sock = _find_input(glare, names)
        if sock is not None:
            try:
                sock.default_value = val
            except Exception:
                pass
    for attr, val in (
        ("glare_type", "FOG_GLOW"),
        ("quality", "MEDIUM"),
        ("threshold", 1.4),
        ("size", 6),
        ("mix", 0.0),
    ):
        if hasattr(glare, attr):
            try:
                setattr(glare, attr, val)
            except Exception:
                pass


def _setup_compositor(scene: bpy.types.Scene) -> str:
    if hasattr(scene, "compositing_node_group"):
        try:
            tree = bpy.data.node_groups.new("Oref_Compositor", "CompositorNodeTree")
            scene.compositing_node_group = tree
            if hasattr(tree, "interface"):
                tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
            rl = tree.nodes.new("CompositorNodeRLayers")
            rl.location = (-360, 0)
            glare = tree.nodes.new("CompositorNodeGlare")
            glare.location = (0, 0)
            _configure_glare_node(glare)
            out = tree.nodes.new("NodeGroupOutput")
            out.location = (320, 0)
            tree.links.new(rl.outputs["Image"], glare.inputs["Image"])
            tree.links.new(glare.outputs["Image"], out.inputs[0])
            return "5.x_compositing_node_group"
        except Exception as exc:
            print(f"[compositor] 5.x setup skipped ({exc})")
    return "disabled"


def _configure_render_engine(samples: int = 64) -> str:
    """Activate Cycles OPTIX GPU + OpenImageDenoise (dynamic add-on engine safe in 5.3)."""
    scene = bpy.context.scene
    try:
        scene.render.engine = "CYCLES"
        scene.cycles.samples = samples
        if hasattr(scene.cycles, "use_adaptive_sampling"):
            scene.cycles.use_adaptive_sampling = True
            scene.cycles.adaptive_threshold = 0.025
        if hasattr(scene.cycles, "max_bounces"):
            scene.cycles.max_bounces = 6
        if hasattr(scene.cycles, "transparent_max_bounces"):
            scene.cycles.transparent_max_bounces = 14
        if hasattr(scene.cycles, "use_denoising"):
            scene.cycles.use_denoising = True
            for attr, val in (
                ("denoiser", "OPENIMAGEDENOISE"),
                ("denoising_input_passes", "RGB_ALBEDO_NORMAL"),
                ("denoising_use_gpu", True),
            ):
                if hasattr(scene.cycles, attr):
                    try:
                        setattr(scene.cycles, attr, val)
                    except Exception:
                        pass

        prefs = bpy.context.preferences.addons["cycles"].preferences
        for backend in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = backend
                if hasattr(prefs, "refresh_devices"):
                    prefs.refresh_devices()
                else:
                    prefs.get_devices()
                gpus = [d for d in prefs.devices if d.type == backend]
                if gpus:
                    for d in prefs.devices:
                        d.use = d.type == backend
                    scene.cycles.device = "GPU"
                    return f"CYCLES_{backend}"
            except Exception:
                continue

        scene.cycles.device = "CPU"
        return "CYCLES_CPU"
    except Exception as exc:
        print(f"[render] Cycles unavailable ({exc}), falling back to EEVEE")
        scene.render.engine = "BLENDER_EEVEE"
        return scene.render.engine


def _configure_color_management() -> None:
    vs = bpy.context.scene.view_settings
    for transform in ("AgX", "Filmic", "Standard"):
        try:
            vs.view_transform = transform
            break
        except Exception:
            continue
    for look in ("AgX - Medium High Contrast", "Medium High Contrast", "None"):
        try:
            vs.look = look
            break
        except Exception:
            continue
    vs.exposure = 0.20


def build_camera_and_lighting(
    col: bpy.types.Collection,
    p_hit: Vector,
    samples: int = 64,
    hud_label: bpy.types.Object | None = None,
) -> dict[str, Any]:
    _setup_world()

    # Low-angle moonlight/earthshine SUN sculpting ridges, valleys & Dead Sea cliffs
    sun_data = bpy.data.lights.new(name="Moon_Rim_Sun", type="SUN")
    sun_data.color = hex_rgba("#7EB6FF")[:3]
    sun_data.energy = 0.85
    sun_data.angle = math.radians(2.2)
    sun_obj = bpy.data.objects.new(name="Moon_Rim_Sun", object_data=sun_data)
    sun_obj.rotation_euler = Euler((math.radians(68.0), math.radians(12.0), math.radians(-128.0)), "XYZ")
    _link_to_collection(sun_obj, col)

    # Subtle cool orbital fill sculpting dark terrain shadows
    fill_data = bpy.data.lights.new(name="Orbital_Fill_Area", type="AREA")
    fill_data.color = hex_rgba("#5288C9")[:3]
    fill_data.energy = 4200.0
    fill_data.size = 42.0
    fill_obj = bpy.data.objects.new(name="Orbital_Fill_Area", object_data=fill_data)
    fill_obj.location = Vector((-24.0, -22.0, 32.0))
    fill_obj.rotation_euler = Euler((math.radians(38.0), math.radians(-12.0), math.radians(-38.0)), "XYZ")
    _link_to_collection(fill_obj, col)

    # Smoothly animated target empty
    cam_target = bpy.data.objects.new("Cam_Target", None)
    cam_target.empty_display_type = "SPHERE"
    cam_target.empty_display_size = 0.8
    _link_to_collection(cam_target, col)

    for frame, pos in (
        (FRAME_START, Vector((5.0, -2.5, 4.0))),
        (65, Vector((4.5, -1.5, 5.2))),
        (98, Vector((4.5, 0.0, 6.5))),
        (FRAME_INTERCEPT, Vector((6.8, 1.8, 8.2))),
        (165, Vector((5.8, 0.4, 6.4))),
        (190, Vector((4.0, -2.0, 4.5))),
        (FRAME_END, Vector((3.5, -2.5, 4.0))),
    ):
        cam_target.location = pos
        cam_target.keyframe_insert(data_path="location", frame=frame)
    _set_interpolation(cam_target, "BEZIER", "location")

    cam_data = bpy.data.cameras.new(name="Main_Camera")
    cam_data.clip_start = 0.2
    cam_data.clip_end = 500.0
    cam_data.lens = 26.0
    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = cam_target
    cam_data.dof.aperture_fstop = 8.0
    cam_obj = bpy.data.objects.new(name="Main_Camera", object_data=cam_data)
    _link_to_collection(cam_obj, col)
    bpy.context.scene.camera = cam_obj

    track = cam_obj.constraints.new(type="TRACK_TO")
    track.target = cam_target
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    for frame, loc, lens in (
        (FRAME_START, Vector((-38.0, -45.0, 32.0)), 26.0),
        (65, Vector((-36.0, -42.0, 30.0)), 26.5),
        (98, Vector((-28.0, -35.0, 25.0)), 27.0),
        (FRAME_INTERCEPT, Vector((-29.0, -36.0, 26.0)), 27.0),
        (165, Vector((-33.0, -40.0, 28.0)), 27.0),
        (190, Vector((-36.0, -42.0, 30.0)), 26.5),
        (FRAME_END, Vector((-37.0, -43.0, 31.0)), 26.0),
    ):
        cam_obj.location = loc
        cam_obj.keyframe_insert(data_path="location", frame=frame)
        cam_data.lens = lens
        cam_data.keyframe_insert(data_path="lens", frame=frame)
    _set_interpolation(cam_obj, "BEZIER", "location")
    _set_interpolation(cam_data, "BEZIER", "lens")

    if hud_label is not None:
        hud_label.parent = cam_obj
        hud_label.matrix_parent_inverse = Matrix.Identity(4)
        hud_label.location = Vector((-0.56, 0.30, -1.0))
        hud_label.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
        hud_label.scale = Vector((1.0, 1.0, 1.0))

    _configure_color_management()
    comp_mode = _setup_compositor(bpy.context.scene)
    render_engine = _configure_render_engine(samples=samples)

    return {
        "camera": cam_obj,
        "cam_target": cam_target,
        "compositor_mode": comp_mode,
        "render_engine": render_engine,
    }


# ---------------------------------------------------------------------------
# 7. Clean offline .glb exports (< 5 MB)
# ---------------------------------------------------------------------------


def _run_gltf_export(filepath: str) -> None:
    kwargs: dict[str, Any] = {
        "filepath": filepath,
        "export_format": "GLB",
        "use_selection": True,
        "export_yup": True,
        "export_apply": True,
        "export_draco_mesh_compression_enable": False,
    }
    valid_props = {p.identifier for p in bpy.ops.export_scene.gltf.get_rna_type().properties}
    bpy.ops.export_scene.gltf(**{k: v for k, v in kwargs.items() if k in valid_props})


def _duplicate_clean_mesh(src_obj: bpy.types.Object, location: Vector, col: bpy.types.Collection) -> bpy.types.Object:
    copy_obj = src_obj.copy()
    copy_obj.data = src_obj.data.copy()
    copy_obj.animation_data_clear()
    copy_obj.constraints.clear()
    copy_obj.parent = None
    copy_obj.hide_viewport = False
    copy_obj.hide_render = False
    copy_obj.location = location
    copy_obj.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
    copy_obj.scale = (1.0, 1.0, 1.0)
    _link_to_collection(copy_obj, col)
    return copy_obj


def export_glb_assets(
    glb_dir: str,
    map_col: bpy.types.Collection,
    incoming_obj: bpy.types.Object,
    kv_obj: bpy.types.Object,
    booster_obj: bpy.types.Object,
) -> list[str]:
    out_dir = Path(glb_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []

    temp_col = bpy.data.collections.new("_Temp_GLB_Export")
    bpy.context.scene.collection.children.link(temp_col)
    try:
        bpy.ops.object.select_all(action="DESELECT")
        map_temp: list[bpy.types.Object] = []
        for obj in map_col.objects:
            if obj.type == "MESH":
                dup = obj.copy()
                dup.data = obj.data.copy()
                dup.animation_data_clear()
                dup.constraints.clear()
                dup.parent = None
                _link_to_collection(dup, temp_col)
                dup.select_set(True)
                map_temp.append(dup)
        if map_temp:
            bpy.context.view_layer.objects.active = map_temp[0]
            p_map = str(out_dir / "israel_map.glb")
            _run_gltf_export(p_map)
            exported.append(p_map)

        bpy.ops.object.select_all(action="DESELECT")
        inc_dup = _duplicate_clean_mesh(incoming_obj, Vector((0.0, 0.0, 0.0)), temp_col)
        inc_dup.select_set(True)
        bpy.context.view_layer.objects.active = inc_dup
        p_inc = str(out_dir / "incoming_missile.glb")
        _run_gltf_export(p_inc)
        exported.append(p_inc)

        bpy.ops.object.select_all(action="DESELECT")
        kv_dup = _duplicate_clean_mesh(kv_obj, Vector((0.0, 0.98, 0.0)), temp_col)
        boost_dup = _duplicate_clean_mesh(booster_obj, Vector((0.0, -0.98, 0.0)), temp_col)
        kv_dup.select_set(True)
        boost_dup.select_set(True)
        bpy.context.view_layer.objects.active = kv_dup
        p_a3 = str(out_dir / "arrow3_interceptor.glb")
        _run_gltf_export(p_a3)
        exported.append(p_a3)
    finally:
        for obj in list(temp_col.objects):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data and data.users == 0 and isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data, do_unlink=True)
        bpy.data.collections.remove(temp_col, do_unlink=True)

    return exported


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def build_scene(
    save_path: str | None = None,
    export_glb: bool = False,
    glb_dir: str | None = None,
    preview: bool = False,
    samples: int = 64,
    width: int = 1280,
    height: int = 720,
) -> dict[str, Any]:
    """Build the photorealistic Israel 3D Relief & Arrow 3 Interception scene (v2)."""
    cols = reset_scene()
    setup_timeline_units(width=width, height=height, preview=preview)

    map_info = build_israel_map(cols["01_Map_Israel"])
    incoming = build_incoming_threat(cols["02_Incoming_Threat"])
    p_hit = incoming["p_hit"]
    arrow3 = build_arrow3_interceptor(cols["03_Arrow3_Interceptor"], p_hit)
    fx = build_interception_fx(cols["04_Interception_FX"], p_hit)
    cam_info = build_camera_and_lighting(
        cols["05_Cameras_Lights"],
        p_hit,
        samples=samples,
        hud_label=map_info["hud_label"],
    )

    scene = bpy.context.scene
    scene.frame_set(FRAME_INTERCEPT)
    dg = bpy.context.evaluated_depsgraph_get()
    inc_pos_140 = incoming["missile"].evaluated_get(dg).matrix_world.translation.copy()
    a3_pos_140 = arrow3["kv"].evaluated_get(dg).matrix_world.translation.copy()
    dist_err = (inc_pos_140 - a3_pos_140).length

    scene.frame_set(FRAME_HIDE_MISSILES)
    inc_hidden_141 = bool(incoming["missile"].hide_render)
    a3_hidden_141 = bool(arrow3["kv"].hide_render)

    print(
        f"[Oref3D-v2] Blender {bpy.app.version_string} | Engine={cam_info['render_engine']} | "
        f"Compositor={cam_info['compositor_mode']}"
    )
    print(
        f"[Oref3D-v2] Frame {FRAME_INTERCEPT} P_hit: "
        f"incoming={tuple(round(v, 4) for v in inc_pos_140)} | "
        f"arrow3={tuple(round(v, 4) for v in a3_pos_140)} | "
        f"distance_error={dist_err:.6f} BU"
    )
    print(
        f"[Oref3D-v2] Frame 98 booster gap={arrow3['sep_gap_f98']:.4f} BU | "
        f"F141 hidden=(inc:{inc_hidden_141}, a3:{a3_hidden_141}) | "
        f"sparks={fx['spark_count']} debris={fx['debris_count']}"
    )

    exported_glbs: list[str] = []
    if export_glb:
        target_dir = glb_dir or str(Path(__file__).resolve().parent / "exports")
        exported_glbs = export_glb_assets(
            target_dir,
            cols["01_Map_Israel"],
            incoming["missile"],
            arrow3["kv"],
            arrow3["booster"],
        )
        print(f"[Oref3D-v2] Exported GLB assets: {exported_glbs}")

    scene.frame_set(65)

    saved_blend = None
    if save_path:
        save_p = Path(save_path)
        save_p.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(save_p))
        saved_blend = str(save_p)
        print(f"[Oref3D-v2] Saved .blend to {saved_blend}")

    return {
        "blender_version": bpy.app.version_string,
        "render_engine": cam_info["render_engine"],
        "compositor_mode": cam_info["compositor_mode"],
        "collections": list(COLLECTION_NAMES),
        "p_hit": tuple(p_hit),
        "distance_error": dist_err,
        "sep_gap_f98": arrow3["sep_gap_f98"],
        "f141_hidden": (inc_hidden_141, a3_hidden_141),
        "saved_blend": saved_blend,
        "exported_glbs": exported_glbs,
    }


def _parse_cli_args() -> argparse.Namespace:
    argv = sys.argv
    argv = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser(description="Build Israel 3D Relief & Arrow 3 scene (v2).")
    default_dir = os.path.dirname(os.path.abspath(__file__))
    parser.add_argument("--save-path", default=os.path.join(default_dir, "oref_3d_interception.blend"))
    parser.add_argument("--export-glb", action="store_true")
    parser.add_argument("--glb-dir", default=os.path.join(default_dir, "exports"))
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--samples", type=int, default=64)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = _parse_cli_args()
    build_scene(
        save_path=args.save_path,
        export_glb=args.export_glb,
        glb_dir=args.glb_dir,
        preview=args.preview,
        samples=args.samples,
        width=args.width,
        height=args.height,
    )
