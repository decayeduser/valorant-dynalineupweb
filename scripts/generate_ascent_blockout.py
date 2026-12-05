#!/usr/bin/env python3
"""
Generates a stylized low-poly Ascent A-Site inspired blockout map bundle:
  - assets/maps/ascent/visual.glb     (stylized PBR flat-shaded visual mesh + skyline landmarks)
  - assets/maps/ascent/collision.glb  (clean COL_PLAYABLE / COL_SOLID / COL_SKYBOX physics mesh)
  - assets/maps/ascent/manifest.json  (canonical bounds, minimap transform, eye heights)
  - assets/maps/ascent/spots.json     (20 predefined repeatable standing anchor spots)
  - assets/maps/ascent/minimap.svg    (exact coordinate-synced top-down tactical minimap)

Coordinate system: Right-handed glTF 2.0 Y-up, 1 unit = 1 meter.
Zero external dependencies (Python 3.10+ stdlib only).
"""

from __future__ import annotations

import json
import math
import shutil
import struct
from pathlib import Path
from typing import Dict, List, Tuple

Vec3 = Tuple[float, float, float]

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "assets" / "maps" / "ascent"
WEB_PUBLIC_DIR = ROOT / "apps" / "web" / "public" / "maps" / "ascent"

WORLD_MIN_X = -28.0
WORLD_MAX_X = 28.0
WORLD_MIN_Z = -26.0
WORLD_MAX_Z = 26.0
SKYBOX_Y = 24.0


def sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def normalize(v: Vec3) -> Vec3:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if length < 1e-10:
        return (0.0, 1.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


class MeshBucket:
    def __init__(self, name: str, material_name: str):
        self.name = name
        self.material_name = material_name
        self.positions: List[Vec3] = []
        self.normals: List[Vec3] = []
        self.indices: List[int] = []

    def add_tri(self, a: Vec3, b: Vec3, c: Vec3, expected_normal: Vec3 | None = None) -> None:
        n = normalize(cross(sub(b, a), sub(c, a)))
        if expected_normal is not None and dot(n, expected_normal) < 0.0:
            b, c = c, b
            n = (-n[0], -n[1], -n[2])
        base = len(self.positions)
        self.positions.extend([a, b, c])
        self.normals.extend([n, n, n])
        self.indices.extend([base, base + 1, base + 2])

    def add_quad(self, v0: Vec3, v1: Vec3, v2: Vec3, v3: Vec3, expected_normal: Vec3) -> None:
        n = cross(sub(v1, v0), sub(v2, v0))
        if dot(n, expected_normal) < 0.0:
            v1, v3 = v3, v1
        self.add_tri(v0, v1, v2, expected_normal)
        self.add_tri(v0, v2, v3, expected_normal)

    def add_box(self, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> None:
        x0, x1 = min(x0, x1), max(x0, x1)
        y0, y1 = min(y0, y1), max(y0, y1)
        z0, z1 = min(z0, z1), max(z0, z1)
        # +Y top
        self.add_quad((x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0), (0, 1, 0))
        # -Y bottom
        self.add_quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (0, -1, 0))
        # +X east
        self.add_quad((x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (1, 0, 0))
        # -X west
        self.add_quad((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0), (-1, 0, 0))
        # +Z south
        self.add_quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (0, 0, 1))
        # -Z north
        self.add_quad((x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (0, 0, -1))

    def add_box_inward(self, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> None:
        """Inward-facing enclosure used for skybox/clip ceiling collision."""
        # Top ceiling facing -Y
        self.add_quad((x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1), (0, -1, 0))
        # Perimeter walls facing inward
        self.add_quad((x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0), (-1, 0, 0))
        self.add_quad((x0, y0, z1), (x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (1, 0, 0))
        self.add_quad((x1, y0, z1), (x0, y0, z1), (x0, y1, z1), (x1, y1, z1), (0, 0, -1))
        self.add_quad((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (0, 0, 1))

    def add_gable_roof(
        self,
        x0: float,
        z0: float,
        x1: float,
        z1: float,
        y_base: float,
        y_peak: float,
        ridge_along: str = "z",
    ) -> None:
        x0, x1 = min(x0, x1), max(x0, x1)
        z0, z1 = min(z0, z1), max(z0, z1)
        if ridge_along == "z":
            xm = 0.5 * (x0 + x1)
            # West slope
            self.add_quad(
                (x0, y_base, z0), (x0, y_base, z1), (xm, y_peak, z1), (xm, y_peak, z0),
                normalize((-(y_peak - y_base), xm - x0, 0.0)),
            )
            # East slope
            self.add_quad(
                (x1, y_base, z1), (x1, y_base, z0), (xm, y_peak, z0), (xm, y_peak, z1),
                normalize((y_peak - y_base, x1 - xm, 0.0)),
            )
            # South & North gable triangles
            self.add_tri((x0, y_base, z1), (x1, y_base, z1), (xm, y_peak, z1), (0, 0, 1))
            self.add_tri((x1, y_base, z0), (x0, y_base, z0), (xm, y_peak, z0), (0, 0, -1))
            # Underside
            self.add_quad((x0, y_base, z0), (x1, y_base, z0), (x1, y_base, z1), (x0, y_base, z1), (0, -1, 0))
        else:
            zm = 0.5 * (z0 + z1)
            # North slope
            self.add_quad(
                (x1, y_base, z0), (x0, y_base, z0), (x0, y_peak, zm), (x1, y_peak, zm),
                normalize((0.0, zm - z0, -(y_peak - y_base))),
            )
            # South slope
            self.add_quad(
                (x0, y_base, z1), (x1, y_base, z1), (x1, y_peak, zm), (x0, y_peak, zm),
                normalize((0.0, z1 - zm, y_peak - y_base)),
            )
            self.add_tri((x0, y_base, z0), (x0, y_base, z1), (x0, y_peak, zm), (-1, 0, 0))
            self.add_tri((x1, y_base, z1), (x1, y_base, z0), (x1, y_peak, zm), (1, 0, 0))
            self.add_quad((x0, y_base, z0), (x1, y_base, z0), (x1, y_base, z1), (x0, y_base, z1), (0, -1, 0))

    def add_pyramid(
        self, x0: float, z0: float, x1: float, z1: float, y_base: float, y_tip: float
    ) -> None:
        xm = 0.5 * (x0 + x1)
        zm = 0.5 * (z0 + z1)
        tip = (xm, y_tip, zm)
        self.add_tri((x0, y_base, z1), (x1, y_base, z1), tip, normalize((0, z1 - zm, y_tip - y_base)))
        self.add_tri((x1, y_base, z0), (x0, y_base, z0), tip, normalize((0, zm - z0, -(y_tip - y_base))))
        self.add_tri((x1, y_base, z1), (x1, y_base, z0), tip, normalize((y_tip - y_base, x1 - xm, 0)))
        self.add_tri((x0, y_base, z0), (x0, y_base, z1), tip, normalize((-(y_tip - y_base), xm - x0, 0)))
        self.add_quad((x0, y_base, z0), (x1, y_base, z0), (x1, y_base, z1), (x0, y_base, z1), (0, -1, 0))

    def add_ramp_z(
        self, x0: float, x1: float, z_low: float, y_low: float, z_high: float, y_high: float, y_bottom: float
    ) -> None:
        """Axis-aligned ramp rising along Z from (z_low, y_low) to (z_high, y_high)."""
        v0 = (x0, y_low, z_low)
        v1 = (x1, y_low, z_low)
        v2 = (x1, y_high, z_high)
        v3 = (x0, y_high, z_high)
        slope_n = normalize((0.0, abs(z_high - z_low), -(y_high - y_low) if z_high > z_low else (y_high - y_low)))
        self.add_quad(v0, v1, v2, v3, slope_n)
        # Back vertical face
        back_n = (0.0, 0.0, 1.0 if z_high > z_low else -1.0)
        self.add_quad((x0, y_bottom, z_high), (x1, y_bottom, z_high), v2, v3, back_n)
        # Side triangles
        self.add_tri((x0, y_bottom, z_low), (x0, y_bottom, z_high), v3, (-1, 0, 0))
        self.add_tri((x1, y_bottom, z_high), (x1, y_bottom, z_low), v2, (1, 0, 0))
        if y_low > y_bottom + 1e-4:
            self.add_tri((x0, y_bottom, z_low), v3, v0, (-1, 0, 0))
            self.add_tri((x1, y_bottom, z_low), v1, v2, (1, 0, 0))
        # Bottom
        self.add_quad((x0, y_bottom, z_low), (x1, y_bottom, z_low), (x1, y_bottom, z_high), (x0, y_bottom, z_high), (0, -1, 0))

    def add_angled_wall(
        self, x0: float, z0: float, x1: float, z1: float, thickness: float, y0: float, y1: float
    ) -> None:
        dx = x1 - x0
        dz = z1 - z0
        length = math.hypot(dx, dz)
        nx = -dz / length
        nz = dx / length
        ht = thickness * 0.5
        a0 = (x0 + nx * ht, y0, z0 + nz * ht)
        b0 = (x1 + nx * ht, y0, z1 + nz * ht)
        c0 = (x1 - nx * ht, y0, z1 - nz * ht)
        d0 = (x0 - nx * ht, y0, z0 - nz * ht)
        a1 = (a0[0], y1, a0[2])
        b1 = (b0[0], y1, b0[2])
        c1 = (c0[0], y1, c0[2])
        d1 = (d0[0], y1, d0[2])
        self.add_quad(a1, b1, c1, d1, (0, 1, 0))
        self.add_quad(d0, c0, b0, a0, (0, -1, 0))
        self.add_quad(a0, b0, b1, a1, (nx, 0, nz))
        self.add_quad(c0, d0, d1, c1, (-nx, 0, -nz))
        tx, tz = dx / length, dz / length
        self.add_quad(b0, c0, c1, b1, (tx, 0, tz))
        self.add_quad(d0, a0, a1, d1, (-tx, 0, -tz))


def write_glb(
    path: Path,
    buckets: List[MeshBucket],
    materials: Dict[str, Tuple[float, float, float, float, float, float]],
) -> Tuple[int, int]:
    """Writes a valid glTF 2.0 binary (.glb). materials maps name -> (r,g,b,a,rough,metal)."""
    active = [b for b in buckets if len(b.indices) > 0]
    mat_list: List[dict] = []
    mat_index: Dict[str, int] = {}
    for b in active:
        if b.material_name not in mat_index:
            r, g, b_c, a, rough, metal = materials[b.material_name]
            mat_index[b.material_name] = len(mat_list)
            m = {
                "name": b.material_name,
                "pbrMetallicRoughness": {
                    "baseColorFactor": [r, g, b_c, a],
                    "roughnessFactor": rough,
                    "metallicFactor": metal,
                },
            }
            if a < 1.0:
                m["alphaMode"] = "BLEND"
            mat_list.append(m)

    bin_chunks = bytearray()
    buffer_views: List[dict] = []
    accessors: List[dict] = []
    meshes: List[dict] = []
    nodes: List[dict] = []

    def append_bytes(data: bytes, target: int) -> int:
        while len(bin_chunks) % 4 != 0:
            bin_chunks.append(0)
        offset = len(bin_chunks)
        bin_chunks.extend(data)
        idx = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": offset,
                "byteLength": len(data),
                "target": target,
            }
        )
        return idx

    total_tris = 0
    total_verts = 0

    for b in active:
        pos_bytes = bytearray()
        min_p = [float("inf"), float("inf"), float("inf")]
        max_p = [float("-inf"), float("-inf"), float("-inf")]
        for x, y, z in b.positions:
            pos_bytes.extend(struct.pack("<fff", x, y, z))
            min_p[0] = min(min_p[0], x)
            min_p[1] = min(min_p[1], y)
            min_p[2] = min(min_p[2], z)
            max_p[0] = max(max_p[0], x)
            max_p[1] = max(max_p[1], y)
            max_p[2] = max(max_p[2], z)

        norm_bytes = bytearray()
        for nx, ny, nz in b.normals:
            norm_bytes.extend(struct.pack("<fff", nx, ny, nz))

        idx_bytes = bytearray()
        for i in b.indices:
            idx_bytes.extend(struct.pack("<I", i))

        bv_pos = append_bytes(bytes(pos_bytes), 34962)
        bv_norm = append_bytes(bytes(norm_bytes), 34962)
        bv_idx = append_bytes(bytes(idx_bytes), 34963)

        acc_pos = len(accessors)
        accessors.append(
            {
                "bufferView": bv_pos,
                "componentType": 5126,
                "count": len(b.positions),
                "type": "VEC3",
                "min": min_p,
                "max": max_p,
            }
        )
        acc_norm = len(accessors)
        accessors.append(
            {
                "bufferView": bv_norm,
                "componentType": 5126,
                "count": len(b.normals),
                "type": "VEC3",
            }
        )
        acc_idx = len(accessors)
        accessors.append(
            {
                "bufferView": bv_idx,
                "componentType": 5125,
                "count": len(b.indices),
                "type": "SCALAR",
                "min": [0],
                "max": [len(b.positions) - 1],
            }
        )

        mesh_idx = len(meshes)
        meshes.append(
            {
                "name": b.name,
                "primitives": [
                    {
                        "attributes": {"POSITION": acc_pos, "NORMAL": acc_norm},
                        "indices": acc_idx,
                        "material": mat_index[b.material_name],
                        "mode": 4,
                    }
                ],
            }
        )
        nodes.append({"name": b.name, "mesh": mesh_idx})
        total_tris += len(b.indices) // 3
        total_verts += len(b.positions)

    while len(bin_chunks) % 4 != 0:
        bin_chunks.append(0)

    gltf_doc = {
        "asset": {
            "version": "2.0",
            "generator": "dvalolineup-blockout-generator/1.0",
        },
        "scene": 0,
        "scenes": [{"name": "AscentBlockout", "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": mat_list,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_chunks)}],
    }

    json_bytes = json.dumps(gltf_doc, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_length = 12 + 8 + len(json_bytes) + 8 + len(bin_chunks)
    header = struct.pack("<4sII", b"glTF", 2, total_length)
    json_header = struct.pack("<II", len(json_bytes), 0x4E4F534A)
    bin_header = struct.pack("<II", len(bin_chunks), 0x004E4942)

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(header)
        f.write(json_header)
        f.write(json_bytes)
        f.write(bin_header)
        f.write(bin_chunks)

    return total_verts, total_tris


def build_ascent_blockout() -> None:
    # Linear-ish stylized low-poly palette (Italian sandstone courtyard, slate floor, terracotta roofs, radianite teal crates)
    vis_materials: Dict[str, Tuple[float, float, float, float, float, float]] = {
        "mat_floor_stone": (0.20, 0.23, 0.27, 1.0, 0.90, 0.04),
        "mat_floor_site": (0.29, 0.30, 0.28, 1.0, 0.88, 0.05),
        "mat_floor_elev": (0.25, 0.27, 0.31, 1.0, 0.85, 0.05),
        "mat_wall_sandstone": (0.64, 0.56, 0.45, 1.0, 0.92, 0.02),
        "mat_wall_warm": (0.56, 0.44, 0.35, 1.0, 0.90, 0.02),
        "mat_wall_stone": (0.37, 0.39, 0.42, 1.0, 0.90, 0.04),
        "mat_roof_terracotta": (0.61, 0.25, 0.17, 1.0, 0.84, 0.05),
        "mat_crate_teal": (0.12, 0.40, 0.44, 1.0, 0.62, 0.22),
        "mat_gen_metal": (0.26, 0.31, 0.36, 1.0, 0.55, 0.42),
        "mat_wood_beam": (0.27, 0.18, 0.12, 1.0, 0.85, 0.04),
        "mat_accent_gold": (0.76, 0.58, 0.26, 1.0, 0.48, 0.35),
        "mat_site_border": (0.82, 0.26, 0.28, 1.0, 0.72, 0.08),
    }

    col_materials: Dict[str, Tuple[float, float, float, float, float, float]] = {
        "COL_PLAYABLE": (0.25, 0.65, 0.45, 1.0, 0.9, 0.0),
        "COL_SOLID": (0.65, 0.55, 0.45, 1.0, 0.9, 0.0),
        "COL_SKYBOX": (0.30, 0.55, 0.95, 0.15, 0.9, 0.0),
    }

    v_floor = MeshBucket("VIS_floor_stone", "mat_floor_stone")
    v_site = MeshBucket("VIS_floor_site", "mat_floor_site")
    v_elev = MeshBucket("VIS_floor_elev", "mat_floor_elev")
    v_sand = MeshBucket("VIS_wall_sandstone", "mat_wall_sandstone")
    v_warm = MeshBucket("VIS_wall_warm", "mat_wall_warm")
    v_stone = MeshBucket("VIS_wall_stone", "mat_wall_stone")
    v_roof = MeshBucket("VIS_roof_terracotta", "mat_roof_terracotta")
    v_crate = MeshBucket("VIS_crate_teal", "mat_crate_teal")
    v_gen = MeshBucket("VIS_gen_metal", "mat_gen_metal")
    v_wood = MeshBucket("VIS_wood_beam", "mat_wood_beam")
    v_gold = MeshBucket("VIS_accent_gold", "mat_accent_gold")
    v_border = MeshBucket("VIS_site_border", "mat_site_border")

    c_playable = MeshBucket("COL_PLAYABLE_floors", "COL_PLAYABLE")
    c_solid = MeshBucket("COL_SOLID_structure", "COL_SOLID")
    c_skybox = MeshBucket("COL_SKYBOX_bounds", "COL_SKYBOX")

    svg_rects: List[Tuple[float, float, float, float, str, str, float]] = []
    svg_polys: List[Tuple[List[Tuple[float, float]], str, str]] = []
    svg_labels: List[Tuple[float, float, str, str]] = []

    def add_struct_box(
        x0: float,
        y0: float,
        z0: float,
        x1: float,
        y1: float,
        z1: float,
        vis_bucket: MeshBucket,
        col_bucket: MeshBucket | None = c_solid,
        svg_fill: str | None = None,
        svg_stroke: str = "none",
        svg_opacity: float = 1.0,
    ) -> None:
        vis_bucket.add_box(x0, y0, z0, x1, y1, z1)
        if col_bucket is not None:
            col_bucket.add_box(x0, y0, z0, x1, y1, z1)
        if svg_fill is not None:
            svg_rects.append((min(x0, x1), min(z0, z1), max(x0, x1), max(z0, z1), svg_fill, svg_stroke, svg_opacity))

    # ── 1. Base Floors ────────────────────────────────────────────────────────
    # Main courtyard ground (y = 0)
    add_struct_box(-28, -0.5, -26, 28, 0.0, 26, v_floor, c_playable)

    # A Site highlighted stone apron & plant zone
    add_struct_box(-10.5, 0.0, -9.5, 11.5, 0.04, 7.5, v_site, c_playable, "#24303c", "#38495a", 1.0)
    # Plant zone boundary frame (visual trim only)
    for bx0, bz0, bx1, bz1 in [
        (-6.2, -5.2, 7.2, -5.0),
        (-6.2, 5.6, 7.2, 5.8),
        (-6.2, -5.2, -6.0, 5.8),
        (7.0, -5.2, 7.2, 5.8),
    ]:
        v_border.add_box(bx0, 0.04, bz0, bx1, 0.07, bz1)
    svg_rects.append((-6.1, -5.1, 7.1, 5.7, "rgba(255,70,85,0.12)", "#ff4655", 1.0))

    # A Lobby / A Main floor zone
    svg_rects.append((-7.0, 7.5, 15.5, 24.0, "#1c242e", "#2d3947", 1.0))
    # CT Spawn floor zone
    svg_rects.append((8.0, -24.0, 25.5, -10.0, "#1c242e", "#2d3947", 1.0))
    # Garden & Tree zone
    svg_rects.append((-24.0, -16.0, -10.5, -1.0, "#1f2a35", "#2d3947", 1.0))

    # Catwalk elevated deck (West lane, y = 0.6)
    add_struct_box(-25.0, 0.0, -1.0, -14.0, 0.6, 17.5, v_elev, c_playable, "#283442", "#3b4c61", 1.0)
    # Catwalk ramp down to A Lobby south
    v_elev.add_ramp_z(-22.0, -14.5, 21.0, 0.0, 17.5, 0.6, 0.0)
    c_playable.add_ramp_z(-22.0, -14.5, 21.0, 0.0, 17.5, 0.6, 0.0)
    # Catwalk ramp down into Garden north
    v_elev.add_ramp_z(-22.0, -15.5, -4.0, 0.0, -1.0, 0.6, 0.0)
    c_playable.add_ramp_z(-22.0, -15.5, -4.0, 0.0, -1.0, 0.6, 0.0)

    # ── 2. Outer Perimeter Retaining Walls ────────────────────────────────────
    add_struct_box(-28.0, 0.0, -26.0, 28.0, 6.2, -24.6, v_stone, c_solid, "#475569")   # North
    add_struct_box(-28.0, 0.0, 24.6, 28.0, 5.2, 26.0, v_stone, c_solid, "#475569")     # South
    add_struct_box(-28.0, 0.0, -24.6, -26.5, 6.0, 24.6, v_stone, c_solid, "#475569")   # West
    add_struct_box(26.5, 0.0, -24.6, 28.0, 6.4, 24.6, v_stone, c_solid, "#475569")     # East

    # ── 3. A Site Iconic Cover (Generator, Dice, Default Crates, Back-Site) ──
    # Generator (central metal/stone housing near north-west of plant pad)
    add_struct_box(-3.2, 0.0, -2.4, 0.6, 2.7, 1.2, v_gen, c_solid, "#526273", "#94a3b8")
    # Generator top playable cap & control silhouette (visual detail)
    c_playable.add_box(-3.2, 2.68, -2.4, 0.6, 2.72, 1.2)
    v_gold.add_box(-2.6, 2.7, -1.8, -0.2, 3.05, 0.4)
    v_wood.add_box(-3.35, 0.8, -1.8, -3.2, 2.1, -0.5)

    # Dice (south-east of plant pad, iconic tall stone block for 1-bounce & default cover)
    add_struct_box(3.4, 0.0, 1.6, 6.2, 2.55, 4.4, v_sand, c_solid, "#8c7a62", "#cbd5e1")
    v_stone.add_box(3.3, 2.45, 1.5, 6.3, 2.65, 4.5)  # cornice rim

    # Green Radianite double-box stack near A Site center-north
    add_struct_box(2.2, 0.0, -6.2, 4.1, 1.45, -4.3, v_crate, c_solid, "#1f6f78", "#5eead4")
    add_struct_box(2.4, 1.45, -6.0, 3.9, 2.75, -4.5, v_crate, c_solid, "#195a63", "#5eead4")

    # Small Radianite crate tucked behind Generator (Default plant spot cover)
    add_struct_box(-4.8, 0.0, -1.8, -3.2, 1.35, -0.3, v_crate, c_solid, "#1f6f78", "#5eead4")

    # Low Back-Site cover box
    add_struct_box(-2.0, 0.0, -9.2, 0.4, 1.55, -7.2, v_crate, c_solid, "#1f6f78", "#5eead4")

    # ── 4. North Back-Site Tall Wall & Clocktower Landmark ────────────────────
    # Long high Back-Site wall (prime Sova 1-bounce recon wall!)
    # Leaves a 4.5m CT archway opening on x = 6.5..11.0
    add_struct_box(-11.5, 0.0, -11.2, 6.5, 6.8, -9.8, v_sand, c_solid, "#9a8468")
    # Sandstone pilasters / landmark bands (visual only)
    for px in (-10.0, -5.0, 0.0, 5.0):
        v_warm.add_box(px - 0.35, 0.0, -9.8, px + 0.35, 6.9, -9.55)
    v_stone.add_box(-11.7, 6.7, -11.4, 6.7, 7.1, -9.5)  # top coping beam

    # Back-Site angled turret bounce wall (near north-west corner behind gen)
    v_warm.add_angled_wall(-11.2, -9.8, -8.4, -12.6, 1.1, 0.0, 6.8)
    c_solid.add_angled_wall(-11.2, -9.8, -8.4, -12.6, 1.1, 0.0, 6.8)

    # CT Archway lintel (x = 6.5..11.5, passage y = 0..3.8)
    add_struct_box(6.5, 3.8, -11.4, 11.8, 6.8, -9.8, v_sand, c_solid, "#786855", "none", 0.55)
    v_roof.add_gable_roof(-11.8, -12.0, 12.0, -9.5, 6.8, 8.6, ridge_along="x")
    c_solid.add_gable_roof(-11.8, -12.0, 12.0, -9.5, 6.8, 8.6, ridge_along="x")

    # Iconic Belltower / Clocktower Skyline Landmark (North-East, x = 5.5..11.5, z = -22..-16)
    add_struct_box(5.5, 0.0, -22.0, 11.5, 13.8, -16.0, v_warm, c_solid, "#7c5e49", "#cbd5e1")
    v_stone.add_box(5.1, 9.5, -22.4, 11.9, 10.1, -15.6)
    v_stone.add_box(5.1, 13.5, -22.4, 11.9, 14.1, -15.6)
    # Clock dial accent & corner pillars
    v_gold.add_box(7.3, 11.0, -16.0, 9.7, 12.9, -15.75)
    v_gold.add_box(5.25, 11.0, -20.2, 5.5, 12.9, -17.8)
    v_roof.add_pyramid(5.0, -22.5, 12.0, -15.5, 14.1, 18.4)
    c_solid.add_pyramid(5.0, -22.5, 12.0, -15.5, 14.1, 18.4)
    # Finial needle landmark (visual aim cue)
    v_gold.add_box(8.35, 18.2, -19.15, 8.65, 20.3, -18.85)
    v_gold.add_box(7.7, 19.3, -19.1, 9.3, 19.55, -18.9)

    # Secondary west turret landmark behind Garden
    add_struct_box(-23.5, 0.0, -23.0, -18.0, 11.2, -17.8, v_sand, c_solid, "#8c7a62")
    v_roof.add_pyramid(-24.0, -23.5, -17.5, -17.3, 11.2, 14.6)
    c_solid.add_pyramid(-24.0, -23.5, -17.5, -17.3, 11.2, 14.6)

    # ── 5. East Side: Heaven (Rafters) & Hell Underneath ──────────────────────
    # Heaven floor deck (y = 3.2..3.6), open Hell underneath (y = 0..3.2)
    add_struct_box(11.6, 3.2, -9.8, 22.0, 3.6, 4.6, v_elev, c_playable, "#38485c", "#64748b", 0.65)
    # Support columns separating Hell from A Site
    add_struct_box(11.6, 0.0, -9.8, 12.9, 3.2, -8.5, v_stone, c_solid, "#64748b")
    add_struct_box(11.6, 0.0, -1.8, 12.9, 3.2, -0.5, v_stone, c_solid, "#64748b")
    # South Hell wall sealing behind Wine
    add_struct_box(11.6, 0.0, 3.6, 22.0, 3.6, 4.9, v_sand, c_solid, "#9a8468")
    # Back East Heaven wall
    add_struct_box(20.8, 0.0, -11.5, 22.2, 7.6, 4.9, v_sand, c_solid, "#9a8468")

    # Heaven railing parapet & framed window looking West over A Site
    add_struct_box(11.6, 3.6, -9.8, 12.4, 4.55, -0.4, v_stone, c_solid)   # low chest railing
    add_struct_box(11.6, 3.6, -0.4, 12.4, 7.5, 4.8, v_sand, c_solid)      # solid south heaven wall (great bounce face!)
    add_struct_box(11.6, 6.4, -9.8, 12.4, 7.5, -0.4, v_sand, c_solid)     # window header lintel
    # Angled wooden shutters / overhang rafters on Heaven (aim landmarks!)
    for rz in (-9.0, -6.5, -4.0, -1.5, 1.0, 3.5):
        v_wood.add_box(10.6, 7.15, rz - 0.16, 12.2, 7.45, rz + 0.16)
    # Heaven sloped terracotta roof
    v_roof.add_gable_roof(11.3, -10.2, 22.6, 5.2, 7.5, 10.1, ridge_along="z")
    c_solid.add_gable_roof(11.3, -10.2, 22.6, 5.2, 7.5, 10.1, ridge_along="z")

    # Ramp/stairs from CT Spawn up to Heaven
    v_elev.add_ramp_z(16.0, 20.6, -18.5, 0.0, -9.8, 3.6, 0.0)
    c_playable.add_ramp_z(16.0, 20.6, -18.5, 0.0, -9.8, 3.6, 0.0)
    # CT Ticket box
    add_struct_box(13.0, 0.0, -16.8, 15.2, 1.9, -14.6, v_crate, c_solid, "#1f6f78", "#5eead4")

    # ── 6. West Side: Tree Room & Garden ──────────────────────────────────────
    # East Tree wall facing A Site (doorway gap z = -6.8..-3.4, y = 0..3.3)
    add_struct_box(-12.2, 0.0, -11.2, -10.8, 5.0, -6.8, v_warm, c_solid, "#8c6d56")
    add_struct_box(-12.2, 0.0, -3.4, -10.8, 5.0, 1.8, v_warm, c_solid, "#8c6d56")
    add_struct_box(-12.2, 3.3, -6.8, -10.8, 5.0, -3.4, v_warm, c_solid)  # doorway lintel
    # North & South Tree walls (doorway to Garden on West x = -19.5)
    add_struct_box(-20.0, 0.0, -11.2, -10.8, 5.0, -9.9, v_warm, c_solid, "#8c6d56")
    add_struct_box(-16.0, 0.0, 0.5, -10.8, 5.0, 1.8, v_warm, c_solid, "#8c6d56")
    # Tree roof with ridge & decorative chimney landmark
    v_roof.add_gable_roof(-20.4, -11.5, -10.4, 2.2, 5.0, 7.1, ridge_along="z")
    c_solid.add_gable_roof(-20.4, -11.5, -10.4, 2.2, 5.0, 7.1, ridge_along="z")
    add_struct_box(-18.8, 6.2, -9.6, -17.4, 9.2, -8.2, v_stone, c_solid)
    v_wood.add_box(-10.4, 4.7, -5.3, -9.3, 5.0, -4.9)  # protruding awning beam

    # Tree switch box
    add_struct_box(-13.8, 0.0, -9.7, -12.3, 1.4, -8.3, v_gen, c_solid, "#526273")

    # ── 7. South Side: A Main, Wine & A Lobby ─────────────────────────────────
    # Front wall separating A Site from A Main (wide open entrance x = 0.2..6.8, y = 0..3.9)
    add_struct_box(-11.5, 0.0, 7.4, 0.2, 5.0, 8.8, v_sand, c_solid, "#9a8468")
    add_struct_box(6.8, 0.0, 7.4, 16.5, 5.0, 8.8, v_sand, c_solid, "#9a8468")
    add_struct_box(0.2, 3.9, 7.4, 6.8, 5.0, 8.8, v_sand, c_solid, "#786855", "none", 0.55)  # A Main entrance lintel
    # Low protruding timber signposts over A Main arch (visual cues)
    v_wood.add_box(1.2, 5.0, 7.8, 1.55, 6.4, 8.15)
    v_wood.add_box(5.45, 5.0, 7.8, 5.8, 6.4, 8.15)
    v_gold.add_box(1.0, 6.1, 7.85, 6.0, 6.45, 8.1)

    # A Main partial roof (leaves A Lobby open sky at z > 14.5 so high arcs clear cleanly!)
    add_struct_box(-2.8, 4.8, 8.8, 8.4, 5.3, 14.0, v_stone, c_solid, "#475569", "none", 0.32)

    # A Main West dividing wall (separates A Main from Catwalk/Tiles)
    add_struct_box(-5.2, 0.0, 8.8, -3.8, 4.8, 18.2, v_warm, c_solid, "#8c6d56")
    # A Main Bike crate & Orb cubby cover
    add_struct_box(-3.8, 0.0, 12.2, -1.6, 1.75, 14.2, v_crate, c_solid, "#1f6f78", "#5eead4")

    # Wine alcove (East of A Main entrance, x = 8.2..16.2, z = 8.8..15.2)
    add_struct_box(15.2, 0.0, 4.8, 16.6, 5.2, 16.0, v_sand, c_solid, "#9a8468")
    add_struct_box(8.8, 0.0, 14.8, 16.6, 4.8, 16.2, v_sand, c_solid, "#9a8468")
    # Wine angled bounce wall (makes 1- and 2-bounce arrows into A Main & Site extra rewarding)
    v_warm.add_angled_wall(15.2, 14.8, 12.4, 12.0, 0.8, 0.0, 4.8)
    c_solid.add_angled_wall(15.2, 14.8, 12.4, 12.0, 0.8, 0.0, 4.8)
    svg_polys.append(([(15.2, 14.8), (12.4, 12.0), (13.0, 11.4), (15.8, 14.2)], "#8c6d56", "none"))

    # A Lobby fountain / Gelato cover box (open sky above!)
    add_struct_box(1.5, 0.0, 18.8, 4.3, 1.65, 21.4, v_stone, c_solid, "#64748b", "#cbd5e1")
    add_struct_box(-11.2, 0.0, 14.5, -8.4, 2.2, 17.0, v_crate, c_solid, "#1f6f78", "#5eead4")
    # Mid courtyard pillar on Catwalk flank
    add_struct_box(-13.8, 0.0, 4.5, -12.0, 5.6, 6.3, v_sand, c_solid, "#9a8468")
    v_roof.add_pyramid(-14.2, 4.1, -11.6, 6.7, 5.6, 7.1)
    c_solid.add_pyramid(-14.2, 4.1, -11.6, 6.7, 5.6, 7.1)

    # Visual-only stylized cornice & arch bands on south perimeter tower (skyline cues for defenders!)
    add_struct_box(17.5, 0.0, 18.5, 23.0, 10.6, 23.5, v_sand, c_solid, "#8c7a62")
    v_roof.add_gable_roof(17.1, 18.1, 23.4, 23.9, 10.6, 13.4, ridge_along="x")
    c_solid.add_gable_roof(17.1, 18.1, 23.4, 23.9, 10.6, 13.4, ridge_along="x")

    # ── 8. Invisible Skybox Clip Ceiling & Outer Perimeter (collision ONLY) ───
    c_skybox.add_box_inward(WORLD_MIN_X - 0.5, -1.0, WORLD_MIN_Z - 0.5, WORLD_MAX_X + 0.5, SKYBOX_Y, WORLD_MAX_Z + 0.5)

    # ── 9. Write GLB files ────────────────────────────────────────────────────
    vis_buckets = [
        v_floor, v_site, v_elev, v_sand, v_warm, v_stone,
        v_roof, v_crate, v_gen, v_wood, v_gold, v_border,
    ]
    col_buckets = [c_playable, c_solid, c_skybox]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    vv, vt = write_glb(OUT_DIR / "visual.glb", vis_buckets, vis_materials)
    cv, ct = write_glb(OUT_DIR / "collision.glb", col_buckets, col_materials)

    # ── 10. Predefined Repeatable Standing Spots (20 anchors) ─────────────────
    spots = [
        # Attack anchors
        {
            "id": "ascent-atk-lobby-fountain",
            "map_slug": "ascent",
            "slug": "lobby-fountain",
            "label": "A Lobby Fountain Corner",
            "zone": "A Lobby",
            "side": "attack",
            "position": [1.1, 0.0, 21.6],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Wedge against the SW corner of the A Lobby stone fountain block. Open sky over A Main.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-lobby-back-wall",
            "map_slug": "ascent",
            "slug": "lobby-back-wall",
            "label": "A Lobby Back Wall",
            "zone": "A Lobby",
            "side": "attack",
            "position": [7.5, 0.0, 23.4],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Tuck straight back against the south retaining wall opposite the A Main lane.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-lobby-gelato",
            "map_slug": "ascent",
            "slug": "lobby-gelato",
            "label": "Gelato Box Corner",
            "zone": "A Lobby",
            "side": "attack",
            "position": [-7.9, 0.0, 17.2],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Post-plant safe anchor pinned to the SE corner of Gelato crate.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-main-bike",
            "map_slug": "ascent",
            "slug": "main-bike",
            "label": "A Main Bike Crate",
            "zone": "A Main",
            "side": "attack",
            "position": [-1.1, 0.0, 14.5],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Flush against the back-right corner of the Radianite crate just outside the A Main overhang.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-main-back",
            "map_slug": "ascent",
            "slug": "main-back",
            "label": "A Main Open Pocket",
            "zone": "A Main",
            "side": "attack",
            "position": [3.5, 0.0, 16.0],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Center-lane open-sky anchor behind the A Main overhang for high arcs and direct doorway shots.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-main-orb",
            "map_slug": "ascent",
            "slug": "main-orb",
            "label": "A Main Orb Cubby",
            "zone": "A Main",
            "side": "attack",
            "position": [-3.1, 0.0, 9.6],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": False,
            "notes": "Under roof overhang — suited for low-arc bank shots and Sova doorway bounces.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-main-entry-right",
            "map_slug": "ascent",
            "slug": "main-entry-right",
            "label": "A Main Choke Right",
            "zone": "A Main",
            "side": "attack",
            "position": [6.1, 0.0, 9.7],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": False,
            "notes": "Right doorframe of A Main facing Generator and Back-Site bounce wall.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-wine-corner",
            "map_slug": "ascent",
            "slug": "wine-corner",
            "label": "Wine Deep Pocket",
            "zone": "Wine",
            "side": "attack",
            "position": [10.0, 0.0, 14.0],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Safe Wine corner facing the A Main entrance and open sky.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-wine-front",
            "map_slug": "ascent",
            "slug": "wine-front",
            "label": "Wine Front Wall",
            "zone": "Wine",
            "side": "attack",
            "position": [11.2, 0.0, 9.6],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Pressed against the north Wine wall for high post-plant mollies over site.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-cat-south",
            "map_slug": "ascent",
            "slug": "cat-south",
            "label": "Catwalk South Corner",
            "zone": "Catwalk",
            "side": "attack",
            "position": [-15.2, 0.6, 15.8],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Elevated Catwalk lip ideal for cross-site clears into Dice, Gen, and Heaven.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-cat-pillar",
            "map_slug": "ascent",
            "slug": "cat-pillar",
            "label": "Catwalk Pillar Anchor",
            "zone": "Catwalk",
            "side": "attack",
            "position": [-15.2, 0.6, 5.4],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Pinned directly behind the west courtyard pillar looking toward A Site skyline.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-atk-tiles-wall",
            "map_slug": "ascent",
            "slug": "tiles-wall",
            "label": "Tiles Connector Wall",
            "zone": "A Lobby",
            "side": "attack",
            "position": [-6.0, 0.0, 11.2],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Against the west side of the A Main dividing wall under clear sky.",
            "ref_image_url": None,
        },
        # Defense anchors
        {
            "id": "ascent-def-heaven-window",
            "map_slug": "ascent",
            "slug": "heaven-window",
            "label": "Heaven Window Right",
            "zone": "Heaven",
            "side": "defense",
            "position": [13.2, 3.6, -1.2],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": False,
            "notes": "Tucked on the south frame of the Heaven railing overlooking A Site and A Main choke.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-def-heaven-back",
            "map_slug": "ascent",
            "slug": "heaven-back",
            "label": "Heaven Back Corner",
            "zone": "Heaven",
            "side": "defense",
            "position": [19.8, 3.6, -8.6],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": False,
            "notes": "Safe retake anchor deep inside Heaven along the east wall.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-def-ct-ticket",
            "map_slug": "ascent",
            "slug": "ct-ticket",
            "label": "CT Ticket Crate",
            "zone": "CT Spawn",
            "side": "defense",
            "position": [12.3, 0.0, -16.2],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Open-sky retake spot flush against the west face of CT Ticket box.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-def-ct-arch",
            "map_slug": "ascent",
            "slug": "ct-arch",
            "label": "CT Spawn Back Arch",
            "zone": "CT Spawn",
            "side": "defense",
            "position": [22.8, 0.0, -21.8],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Deep defender anchor for early round A Main info darts over Heaven roof.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-def-hell-corner",
            "map_slug": "ascent",
            "slug": "hell-corner",
            "label": "Hell Deep Corner",
            "zone": "Hell",
            "side": "defense",
            "position": [19.5, 0.0, 2.6],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": False,
            "notes": "Under Heaven deck — bounce-only clearing angles into Default & Dice.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-def-backsite",
            "map_slug": "ascent",
            "slug": "backsite-corner",
            "label": "Back Site Corner",
            "zone": "A Site",
            "side": "both",
            "position": [-7.4, 0.0, -8.9],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Safe anchor in the NW corner of A Site tucked behind Generator.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-def-tree-switch",
            "map_slug": "ascent",
            "slug": "tree-switch",
            "label": "Tree Switch Box",
            "zone": "Tree",
            "side": "both",
            "position": [-13.2, 0.0, -7.5],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": False,
            "notes": "Inside Tree doorway facing A Site and Heaven window.",
            "ref_image_url": None,
        },
        {
            "id": "ascent-def-garden-back",
            "map_slug": "ascent",
            "slug": "garden-back",
            "label": "Garden Open Wall",
            "zone": "Garden",
            "side": "defense",
            "position": [-24.5, 0.0, -12.8],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": True,
            "notes": "Open sky outside Tree for safe retake arrows and mollies over the Tree roof.",
            "ref_image_url": None,
        },
    ]

    # ── 11. Manifest JSON ─────────────────────────────────────────────────────
    minimap_w = 560
    minimap_h = 520
    manifest = {
        "slug": "ascent",
        "name": "Ascent — A Site",
        "subtitle": "Starter stylized low-poly blockout (A Lobby, A Main, Wine, Site, Heaven, Hell, Tree, CT)",
        "version": "1.0.0",
        "visual_glb_url": "/assets/maps/ascent/visual.glb",
        "collision_glb_file": "collision.glb",
        "minimap_url": "/assets/maps/ascent/minimap.svg",
        "minimap_transform": {
            "min_x": WORLD_MIN_X,
            "max_x": WORLD_MAX_X,
            "min_z": WORLD_MIN_Z,
            "max_z": WORLD_MAX_Z,
            "width": minimap_w,
            "height": minimap_h,
        },
        "bounds": {
            "min": [WORLD_MIN_X, -0.5, WORLD_MIN_Z],
            "max": [WORLD_MAX_X, SKYBOX_Y, WORLD_MAX_Z],
        },
        "default_eye_height_stand": 1.50,
        "default_eye_height_crouch": 1.05,
        "is_published": True,
    }

    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUT_DIR / "spots.json").write_text(json.dumps(spots, indent=2) + "\n", encoding="utf-8")

    # ── 12. Coordinate-Synced Tactical SVG Minimap ────────────────────────────
    def wx(x: float) -> float:
        return (x - WORLD_MIN_X) / (WORLD_MAX_X - WORLD_MIN_X) * minimap_w

    def wz(z: float) -> float:
        return (z - WORLD_MIN_Z) / (WORLD_MAX_Z - WORLD_MIN_Z) * minimap_h

    svg_labels.extend([
        (0.5, -0.5, "A SITE", "#ff4655"),
        (-1.3, -0.6, "GEN", "#cbd5e1"),
        (4.8, 3.1, "DICE", "#e2e8f0"),
        (16.8, -2.5, "HEAVEN / HELL", "#93c5fd"),
        (17.5, -20.5, "CT SPAWN", "#93c5fd"),
        (8.5, -19.0, "TOWER", "#fbbf24"),
        (-15.5, -5.2, "TREE", "#cbd5e1"),
        (-22.8, -8.5, "GARDEN", "#94a3b8"),
        (-19.5, 8.5, "CATWALK", "#94a3b8"),
        (2.8, 12.0, "A MAIN", "#fca5a5"),
        (12.2, 11.8, "WINE", "#fca5a5"),
        (2.8, 21.0, "A LOBBY", "#fca5a5"),
        (-8.8, 19.2, "GELATO", "#94a3b8"),
    ])

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {minimap_w} {minimap_h}" width="{minimap_w}" height="{minimap_h}">',
        '  <rect width="100%" height="100%" fill="#0d131b"/>',
        '  <g stroke="#1b2634" stroke-width="1">',
    ]
    for gx in range(-24, 28, 4):
        px = wx(gx)
        lines.append(f'    <line x1="{px:.1f}" y1="0" x2="{px:.1f}" y2="{minimap_h}"/>')
    for gz in range(-24, 26, 4):
        pz = wz(gz)
        lines.append(f'    <line x1="0" y1="{pz:.1f}" x2="{minimap_w}" y2="{pz:.1f}"/>')
    lines.append("  </g>")

    for x0, z0, x1, z1, fill, stroke, opacity in svg_rects:
        rx, ry = wx(x0), wz(z0)
        rw, rh = wx(x1) - rx, wz(z1) - ry
        lines.append(
            f'  <rect x="{rx:.1f}" y="{ry:.1f}" width="{rw:.1f}" height="{rh:.1f}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.2" fill-opacity="{opacity:.2f}"/>'
        )
    for pts, fill, stroke in svg_polys:
        pstr = " ".join(f"{wx(px):.1f},{wz(pz):.1f}" for px, pz in pts)
        lines.append(f'  <polygon points="{pstr}" fill="{fill}" stroke="{stroke}"/>')

    lines.append('  <g font-family="ui-monospace, SFMono-Regular, monospace" font-weight="700" text-anchor="middle">')
    for lx, lz, text, color in svg_labels:
        fs = 13 if text == "A SITE" else 9.5
        lines.append(
            f'    <text x="{wx(lx):.1f}" y="{wz(lz):.1f}" fill="{color}" font-size="{fs}" '
            f'letter-spacing="0.8" opacity="0.85">{text}</text>'
        )
    lines.append("  </g>")
    # Subtle compass rose
    lines.append('  <text x="24" y="24" fill="#64748b" font-family="monospace" font-size="11" font-weight="700">N ▲</text>')
    lines.append("</svg>\n")
    (OUT_DIR / "minimap.svg").write_text("\n".join(lines), encoding="utf-8")

    # Mirror static preview assets into apps/web/public/maps/ascent for zero-config fallback
    WEB_PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(OUT_DIR / "visual.glb", WEB_PUBLIC_DIR / "visual.glb")
    shutil.copy2(OUT_DIR / "minimap.svg", WEB_PUBLIC_DIR / "minimap.svg")

    print(f"Generated visual.glb:    {vv} vertices, {vt} triangles ({(OUT_DIR / 'visual.glb').stat().st_size} bytes)")
    print(f"Generated collision.glb: {cv} vertices, {ct} triangles ({(OUT_DIR / 'collision.glb').stat().st_size} bytes)")
    print(f"Generated {len(spots)} standing spots and minimap.svg in {OUT_DIR}")


if __name__ == "__main__":
    build_ascent_blockout()
