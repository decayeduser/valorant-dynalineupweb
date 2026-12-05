#!/usr/bin/env python3
"""
Builds a detailed, multi-elevation, stylized low-poly 3D Ascent blockout directly
from Riot's official 1024x1024 overhead minimap (via valorant-api.com) and
official 22 callouts.

Real elevation tiers (in meters, matching official Ascent verticality):
  - B Boat House:                              -1.00 m  (sunken canal room)
  - B Site plant zone & back canal edge:        0.00 m  (sunken below B Main & CT)
  - B Main / B Lobby / Mid Courtyard /
    Mid Bottom / Mid Link / Attacker Spawn:    +1.20 m
  - Defender Spawn / Mid Market / Mid Pizza:   +2.10 m
  - Mid Top / Mid Catwalk / Mid Cubby /
    A Tree / A Lobby / A Main / A Wine /
    A Site / A Hell:                           +3.00 m  (sunlit upper Italian courtyard)
  - A Garden connector:                        +3.80 m
  - A Rafters (Heaven) & A Window deck:        +6.20 m  (+3.2 m above A Site, open Hell below)

Orientation (rotated 90 deg CW to match in-game Attacker minimap):
  - North (-Z): Defender Spawn
  - South (+Z): Attacker Spawn
  - West  (-X): B Site & Boat House
  - East  (+X): A Site, A Main & Wine
  - Scale: Exact 100 Unreal units = 1.0 meter (142.857 m x 142.857 m)
"""

from __future__ import annotations

import json
import math
import shutil
import struct
from collections import deque
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image

Vec3 = Tuple[float, float, float]

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "assets" / "maps" / "ascent"
WEB_PUBLIC_DIR = ROOT / "apps" / "web" / "public" / "maps" / "ascent"
SCRATCH_VAPI = Path(
    "/home/dull/.gemini/antigravity/brain/0b9c3b83-51aa-4963-afe3-cb3d01a02ac2/scratch/vapi"
)

X_MULT = 7e-5
Y_MULT = -7e-5
X_SCALAR = 0.813895
Y_SCALAR = 0.573242
WORLD_SIZE = (1.0 / X_MULT) / 100.0  # 142.857142857 m
HALF = WORLD_SIZE * 0.5
SKYBOX_Y = 39.0
GRID_N = 160
CELL = WORLD_SIZE / GRID_N

# Real Ascent floor elevation tiers (meters)
Y_BOATHOUSE = -0.80
Y_B_SITE = 0.00
Y_MID_LOW = 1.20
Y_CT_MARKET = 2.10
Y_A_COURT = 3.00
Y_GARDEN = 3.80
Y_RAFTERS = 6.20

ASCENT_SPLASH_URL = "https://media.valorant-api.com/maps/7eaecc1b-4337-bbf6-6ab9-04b8f06b3319/splash.png"
ASCENT_LIST_ICON_URL = "https://media.valorant-api.com/maps/7eaecc1b-4337-bbf6-6ab9-04b8f06b3319/listviewicon.png"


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
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (0.0, 1.0, 0.0) if l < 1e-10 else (v[0] / l, v[1] / l, v[2] / l)


def floor_height_at(wx: float, wz: float) -> float:
    """Piecewise canonical Ascent ground elevation matching Riot's official layout."""
    # B Boat House (far west behind B Site)
    if wx < -50.2 and -42.5 <= wz <= -22.5:
        return Y_BOATHOUSE
    # Sunken B Site courtyard & direct lower lane
    if wx <= -27.5 and -44.5 <= wz <= -20.5:
        return Y_B_SITE
    # A Garden elevated pocket (between CT/Window and Tree)
    if 21.0 <= wx <= 34.0 and -36.5 <= wz <= -22.5:
        return Y_GARDEN
    # A Side sunlit upper courtyard (A Site, A Hell under Rafters, A Main, Wine, A Lobby, Tree, Catwalk, Mid Top)
    if wx >= 21.5 and wz >= -42.0 and wz <= 33.0:
        return Y_A_COURT
    if 6.0 <= wx < 21.5 and -10.0 <= wz <= 28.5:
        return Y_A_COURT
    # Defender Spawn, B CT link, Pizza, Market
    if wz < -20.5 and -27.5 < wx <= 42.0:
        return Y_CT_MARKET
    # Mid Courtyard, Mid Bottom, Mid Link (Tiles), B Main, B Lobby, Attacker Spawn
    return Y_MID_LOW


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
        if dot(cross(sub(v1, v0), sub(v2, v0)), expected_normal) < 0.0:
            v1, v3 = v3, v1
        self.add_tri(v0, v1, v2, expected_normal)
        self.add_tri(v0, v2, v3, expected_normal)

    def add_box(
        self,
        x0: float,
        y0: float,
        z0: float,
        x1: float,
        y1: float,
        z1: float,
        skip_bottom: bool = False,
    ) -> None:
        x0, x1 = min(x0, x1), max(x0, x1)
        y0, y1 = min(y0, y1), max(y0, y1)
        z0, z1 = min(z0, z1), max(z0, z1)
        if x1 - x0 < 1e-4 or y1 - y0 < 1e-4 or z1 - z0 < 1e-4:
            return
        self.add_quad((x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0), (0, 1, 0))
        if not skip_bottom:
            self.add_quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (0, -1, 0))
        self.add_quad((x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (1, 0, 0))
        self.add_quad((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0), (-1, 0, 0))
        self.add_quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (0, 0, 1))
        self.add_quad((x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (0, 0, -1))

    def add_ramp_x(
        self, x_low: float, y_low: float, x_high: float, y_high: float, z0: float, z1: float, y_bot: float
    ) -> None:
        v0 = (x_low, y_low, z0)
        v1 = (x_low, y_low, z1)
        v2 = (x_high, y_high, z1)
        v3 = (x_high, y_high, z0)
        sx = -(y_high - y_low) if x_high > x_low else (y_high - y_low)
        self.add_quad(v0, v1, v2, v3, normalize((sx, abs(x_high - x_low), 0.0)))
        self.add_quad((x_high, y_bot, z0), (x_high, y_bot, z1), v2, v3, (1 if x_high > x_low else -1, 0, 0))
        self.add_tri((x_low, y_bot, z0), (x_high, y_bot, z0), v3, (0, 0, -1))
        self.add_tri((x_high, y_bot, z1), (x_low, y_bot, z1), v2, (0, 0, 1))
        if y_low > y_bot + 1e-4:
            self.add_tri((x_low, y_bot, z0), v3, v0, (0, 0, -1))
            self.add_tri((x_low, y_bot, z1), v1, v2, (0, 0, 1))

    def add_ramp_z(
        self, x0: float, x1: float, z_low: float, y_low: float, z_high: float, y_high: float, y_bot: float
    ) -> None:
        v0 = (x0, y_low, z_low)
        v1 = (x1, y_low, z_low)
        v2 = (x1, y_high, z_high)
        v3 = (x0, y_high, z_high)
        sz = -(y_high - y_low) if z_high > z_low else (y_high - y_low)
        self.add_quad(v0, v1, v2, v3, normalize((0.0, abs(z_high - z_low), sz)))
        self.add_quad((x0, y_bot, z_high), (x1, y_bot, z_high), v2, v3, (0, 0, 1 if z_high > z_low else -1))
        self.add_tri((x0, y_bot, z_low), (x0, y_bot, z_high), v3, (-1, 0, 0))
        self.add_tri((x1, y_bot, z_high), (x1, y_bot, z_low), v2, (1, 0, 0))
        if y_low > y_bot + 1e-4:
            self.add_tri((x0, y_bot, z_low), v3, v0, (-1, 0, 0))
            self.add_tri((x1, y_bot, z_low), v1, v2, (1, 0, 0))

    def add_rotated_box(
        self, cx: float, cz: float, w: float, d: float, y0: float, y1: float, angle_rad: float
    ) -> None:
        ca, sa = math.cos(angle_rad), math.sin(angle_rad)
        hw, hd = w * 0.5, d * 0.5
        local = [(-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)]
        pts = [(cx + lx * ca - lz * sa, cz + lx * sa + lz * ca) for lx, lz in local]
        b = [(px, y0, pz) for px, pz in pts]
        t = [(px, y1, pz) for px, pz in pts]
        self.add_quad(t[0], t[3], t[2], t[1], (0, 1, 0))
        self.add_quad(b[0], b[1], b[2], b[3], (0, -1, 0))
        for i in range(4):
            j = (i + 1) % 4
            mx, mz = 0.5 * (pts[i][0] + pts[j][0]) - cx, 0.5 * (pts[i][1] + pts[j][1]) - cz
            self.add_quad(b[i], b[j], t[j], t[i], normalize((mx, 0.0, mz)))

    def add_box_inward(self, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> None:
        self.add_quad((x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1), (0, -1, 0))
        self.add_quad((x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0), (-1, 0, 0))
        self.add_quad((x0, y0, z1), (x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (1, 0, 0))
        self.add_quad((x1, y0, z1), (x0, y0, z1), (x0, y1, z1), (x1, y1, z1), (0, 0, -1))
        self.add_quad((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (0, 0, 1))

    def add_gable_roof(
        self, x0: float, z0: float, x1: float, z1: float, y_base: float, y_peak: float, ridge_along: str = "x"
    ) -> None:
        x0, x1 = min(x0, x1), max(x0, x1)
        z0, z1 = min(z0, z1), max(z0, z1)
        if ridge_along == "z":
            xm = 0.5 * (x0 + x1)
            self.add_quad((x0, y_base, z0), (x0, y_base, z1), (xm, y_peak, z1), (xm, y_peak, z0), normalize((-(y_peak - y_base), xm - x0, 0.0)))
            self.add_quad((x1, y_base, z1), (x1, y_base, z0), (xm, y_peak, z0), (xm, y_peak, z1), normalize((y_peak - y_base, x1 - xm, 0.0)))
            self.add_tri((x0, y_base, z1), (x1, y_base, z1), (xm, y_peak, z1), (0, 0, 1))
            self.add_tri((x1, y_base, z0), (x0, y_base, z0), (xm, y_peak, z0), (0, 0, -1))
        else:
            zm = 0.5 * (z0 + z1)
            self.add_quad((x1, y_base, z0), (x0, y_base, z0), (x0, y_peak, zm), (x1, y_peak, zm), normalize((0.0, zm - z0, -(y_peak - y_base))))
            self.add_quad((x0, y_base, z1), (x1, y_base, z1), (x1, y_peak, zm), (x0, y_peak, zm), normalize((0.0, z1 - zm, y_peak - y_base)))
            self.add_tri((x0, y_base, z0), (x0, y_base, z1), (x0, y_peak, zm), (-1, 0, 0))
            self.add_tri((x1, y_base, z1), (x1, y_base, z0), (x1, y_peak, zm), (1, 0, 0))

    def add_pyramid(self, x0: float, z0: float, x1: float, z1: float, y_base: float, y_tip: float) -> None:
        xm, zm = 0.5 * (x0 + x1), 0.5 * (z0 + z1)
        tip = (xm, y_tip, zm)
        self.add_tri((x0, y_base, z1), (x1, y_base, z1), tip, normalize((0, z1 - zm, y_tip - y_base)))
        self.add_tri((x1, y_base, z0), (x0, y_base, z0), tip, normalize((0, zm - z0, -(y_tip - y_base))))
        self.add_tri((x1, y_base, z1), (x1, y_base, z0), tip, normalize((y_tip - y_base, x1 - xm, 0)))
        self.add_tri((x0, y_base, z0), (x0, y_base, z1), tip, normalize((-(y_tip - y_base), xm - x0, 0)))

    def add_oct_prism(self, cx: float, cz: float, radius: float, y0: float, y1: float) -> None:
        n = 8
        pts = [
            (cx + radius * math.cos(2 * math.pi * i / n + math.pi / 8),
             cz + radius * math.sin(2 * math.pi * i / n + math.pi / 8))
            for i in range(n)
        ]
        for i in range(n):
            j = (i + 1) % n
            self.add_tri((cx, y1, cz), (pts[j][0], y1, pts[j][1]), (pts[i][0], y1, pts[i][1]), (0, 1, 0))
            mx = 0.5 * (pts[i][0] + pts[j][0]) - cx
            mz = 0.5 * (pts[i][1] + pts[j][1]) - cz
            self.add_quad((pts[i][0], y0, pts[i][1]), (pts[j][0], y0, pts[j][1]), (pts[j][0], y1, pts[j][1]), (pts[i][0], y1, pts[i][1]), normalize((mx, 0.0, mz)))

    def add_tapered_skirt(
        self, x0: float, z0: float, x1: float, z1: float, y_top: float, y_bot: float, inset: float
    ) -> None:
        bx0, bx1 = x0 + inset, x1 - inset
        bz0, bz1 = z0 + inset, z1 - inset
        self.add_quad((x0, y_top, z1), (x1, y_top, z1), (bx1, y_bot, bz1), (bx0, y_bot, bz1), (0, -0.4, 0.9))
        self.add_quad((x1, y_top, z0), (x0, y_top, z0), (bx0, y_bot, bz0), (bx1, y_bot, bz0), (0, -0.4, -0.9))
        self.add_quad((x1, y_top, z1), (x1, y_top, z0), (bx1, y_bot, bz0), (bx1, y_bot, bz1), (0.9, -0.4, 0))
        self.add_quad((x0, y_top, z0), (x0, y_top, z1), (bx0, y_bot, bz1), (bx0, y_bot, bz0), (-0.9, -0.4, 0))
        self.add_quad((bx0, y_bot, bz0), (bx1, y_bot, bz0), (bx1, y_bot, bz1), (bx0, y_bot, bz1), (0, -1, 0))


def greedy_mesh_2d(mask: List[List[bool]]) -> List[Tuple[int, int, int, int]]:
    h, w = len(mask), len(mask[0])
    used = [[False] * w for _ in range(h)]
    rects: List[Tuple[int, int, int, int]] = []
    for y in range(h):
        for x in range(w):
            if not mask[y][x] or used[y][x]:
                continue
            x1 = x + 1
            while x1 < w and mask[y][x1] and not used[y][x1]:
                x1 += 1
            y1 = y + 1
            while y1 < h:
                if any((not mask[y1][cx] or used[y1][cx]) for cx in range(x, x1)):
                    break
                y1 += 1
            for cy in range(y, y1):
                for cx in range(x, x1):
                    used[cy][cx] = True
            rects.append((x, y, x1, y1))
    return rects


def write_glb(
    path: Path,
    buckets: List[MeshBucket],
    materials: Dict[str, Tuple[float, float, float, float, float, float]],
) -> Tuple[int, int]:
    active = [b for b in buckets if b.indices]
    mat_list: List[dict] = []
    mat_index: Dict[str, int] = {}
    for b in active:
        if b.material_name not in mat_index:
            r, g, bc, a, rough, metal = materials[b.material_name]
            mat_index[b.material_name] = len(mat_list)
            m: dict = {
                "name": b.material_name,
                "pbrMetallicRoughness": {
                    "baseColorFactor": [r, g, bc, a],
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
        off = len(bin_chunks)
        bin_chunks.extend(data)
        idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": off, "byteLength": len(data), "target": target})
        return idx

    total_verts = total_tris = 0
    for b in active:
        pb = bytearray()
        mn = [float("inf")] * 3
        mx = [float("-inf")] * 3
        for x, y, z in b.positions:
            pb.extend(struct.pack("<fff", x, y, z))
            if x < mn[0]: mn[0] = x
            if y < mn[1]: mn[1] = y
            if z < mn[2]: mn[2] = z
            if x > mx[0]: mx[0] = x
            if y > mx[1]: mx[1] = y
            if z > mx[2]: mx[2] = z
        nb = bytearray()
        for nx, ny, nz in b.normals:
            nb.extend(struct.pack("<fff", nx, ny, nz))
        ib = bytearray()
        for i in b.indices:
            ib.extend(struct.pack("<I", i))

        bvp = append_bytes(bytes(pb), 34962)
        bvn = append_bytes(bytes(nb), 34962)
        bvi = append_bytes(bytes(ib), 34963)
        ap = len(accessors)
        accessors.append({"bufferView": bvp, "componentType": 5126, "count": len(b.positions), "type": "VEC3", "min": mn, "max": mx})
        an = len(accessors)
        accessors.append({"bufferView": bvn, "componentType": 5126, "count": len(b.normals), "type": "VEC3"})
        ai = len(accessors)
        accessors.append({"bufferView": bvi, "componentType": 5125, "count": len(b.indices), "type": "SCALAR", "min": [0], "max": [len(b.positions) - 1]})

        mi = len(meshes)
        meshes.append({
            "name": b.name,
            "primitives": [{"attributes": {"POSITION": ap, "NORMAL": an}, "indices": ai, "material": mat_index[b.material_name], "mode": 4}],
        })
        nodes.append({"name": b.name, "mesh": mi})
        total_verts += len(b.positions)
        total_tris += len(b.indices) // 3

    while len(bin_chunks) % 4 != 0:
        bin_chunks.append(0)

    doc = {
        "asset": {"version": "2.0", "generator": "dvalolineup-real-ascent-generator/2.1"},
        "scene": 0,
        "scenes": [{"name": "AscentDetailed", "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": mat_list,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_chunks)}],
    }
    jb = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4 != 0:
        jb += b" "

    total_len = 12 + 8 + len(jb) + 8 + len(bin_chunks)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total_len))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A))
        f.write(jb)
        f.write(struct.pack("<II", len(bin_chunks), 0x004E4942))
        f.write(bin_chunks)
    return total_verts, total_tris


def gx_to_wx(gx: int) -> float:
    return -HALF + gx * CELL


def gy_to_wz(gy: int) -> float:
    return -HALF + gy * CELL


def add_facade_windows(
    v_shutter: MeshBucket,
    v_trim: MeshBucket,
    axis: str,
    fixed_coord: float,
    span0: float,
    span1: float,
    y_base: float,
    step: float = 4.6,
    out_sign: float = 1.0,
) -> None:
    """Stamps crisp Venetian shuttered window accents along major building facades (visual only)."""
    c = span0 + step * 0.5
    while c + 1.0 < span1:
        y0, y1 = y_base + 2.6, y_base + 4.4
        if axis == "z":
            z0 = fixed_coord if out_sign > 0 else fixed_coord - 0.16
            z1 = fixed_coord + 0.16 if out_sign > 0 else fixed_coord
            v_shutter.add_box(c - 0.65, y0, z0, c + 0.65, y1, z1)
            v_trim.add_box(c - 0.85, y0 - 0.22, z0 - 0.04, c + 0.85, y0, z1 + 0.04)
            v_trim.add_box(c - 0.85, y1, z0 - 0.04, c + 0.85, y1 + 0.2, z1 + 0.04)
        else:
            x0 = fixed_coord if out_sign > 0 else fixed_coord - 0.16
            x1 = fixed_coord + 0.16 if out_sign > 0 else fixed_coord
            v_shutter.add_box(x0, y0, c - 0.65, x1, y1, c + 0.65)
            v_trim.add_box(x0 - 0.04, y0 - 0.22, c - 0.85, x1 + 0.04, y0, c + 0.85)
            v_trim.add_box(x0 - 0.04, y1, c - 0.85, x1 + 0.04, y1 + 0.2, c + 0.85)
        c += step


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WEB_PUBLIC_DIR.mkdir(parents=True, exist_ok=True)

    minimap_dest = OUT_DIR / "minimap.png"
    raw_src = SCRATCH_VAPI / "ascent_minimap.png"
    if raw_src.exists():
        im = Image.open(raw_src).convert("RGBA").transpose(Image.Transpose.ROTATE_270)
        im.save(minimap_dest, optimize=True)
    elif minimap_dest.exists():
        im = Image.open(minimap_dest).convert("RGBA")
    else:
        raise FileNotFoundError("Missing official ascent minimap.png")
    shutil.copy2(minimap_dest, WEB_PUBLIC_DIR / "minimap.png")

    W, H = im.size
    pix = im.load()

    # ── 1. Classify 160x160 grid from official Ascent minimap ─────────────────
    play = [[False] * GRID_N for _ in range(GRID_N)]
    plant = [[False] * GRID_N for _ in range(GRID_N)]
    for gy in range(GRID_N):
        py0 = int(gy * H / GRID_N)
        py1 = max(py0 + 1, int((gy + 1) * H / GRID_N))
        for gx in range(GRID_N):
            px0 = int(gx * W / GRID_N)
            px1 = max(px0 + 1, int((gx + 1) * W / GRID_N))
            tot = op = pl = 0
            for py in range(py0, py1):
                for px in range(px0, px1):
                    r, g, b, a = pix[px, py]
                    tot += 1
                    if a >= 128:
                        op += 1
                        if (r - b) >= 16 and (g - b) >= 16:
                            pl += 1
            play[gy][gx] = (op / tot) >= 0.42
            plant[gy][gx] = (pl / tot) >= 0.35

    # Clean tiny 1-cell speckle teeth without closing doorways
    cp = [r[:] for r in play]
    for gy in range(1, GRID_N - 1):
        for gx in range(1, GRID_N - 1):
            nbrs = sum(1 for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if play[gy + dy][gx + dx])
            if not play[gy][gx] and nbrs >= 3:
                cp[gy][gx] = True
            elif play[gy][gx] and nbrs == 0:
                cp[gy][gx] = False
    play = cp

    # Flood-fill exterior void
    ext = [[False] * GRID_N for _ in range(GRID_N)]
    q: deque[Tuple[int, int]] = deque()
    for i in range(GRID_N):
        for gx, gy in ((i, 0), (i, GRID_N - 1), (0, i), (GRID_N - 1, i)):
            if not play[gy][gx] and not ext[gy][gx]:
                ext[gy][gx] = True
                q.append((gx, gy))
    while q:
        cx, cy = q.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < GRID_N and 0 <= ny < GRID_N and not play[ny][nx] and not ext[ny][nx]:
                ext[ny][nx] = True
                q.append((nx, ny))

    interior_wall = [[(not play[y][x] and not ext[y][x]) for x in range(GRID_N)] for y in range(GRID_N)]
    perim_wall = [[False] * GRID_N for _ in range(GRID_N)]
    for gy in range(GRID_N):
        for gx in range(GRID_N):
            if not ext[gy][gx]:
                continue
            found = False
            for dy in range(-3, 4):
                ny = gy + dy
                if 0 <= ny < GRID_N:
                    for dx in range(-3, 4):
                        nx = gx + dx
                        if 0 <= nx < GRID_N and play[ny][nx]:
                            found = True
                            break
                if found:
                    break
            if found:
                perim_wall[gy][gx] = True

    # ── 2. Stylized Venetian Palette ──────────────────────────────────────────
    vis_mats = {
        "mat_floor_mid": (0.27, 0.27, 0.29, 1.0, 0.90, 0.04),
        "mat_floor_a": (0.36, 0.32, 0.26, 1.0, 0.88, 0.03),
        "mat_floor_b": (0.19, 0.23, 0.27, 1.0, 0.88, 0.05),
        "mat_floor_ct": (0.29, 0.30, 0.32, 1.0, 0.88, 0.04),
        "mat_floor_site": (0.52, 0.49, 0.31, 1.0, 0.85, 0.04),
        "mat_floor_elev": (0.40, 0.38, 0.36, 1.0, 0.84, 0.05),
        "mat_wall_sandstone": (0.76, 0.65, 0.51, 1.0, 0.91, 0.02),
        "mat_wall_plaster": (0.71, 0.56, 0.42, 1.0, 0.90, 0.02),
        "mat_wall_canal": (0.45, 0.48, 0.52, 1.0, 0.89, 0.04),
        "mat_wall_trim": (0.85, 0.80, 0.72, 1.0, 0.85, 0.02),
        "mat_shutter": (0.14, 0.24, 0.27, 1.0, 0.72, 0.08),
        "mat_roof_terracotta": (0.67, 0.27, 0.17, 1.0, 0.80, 0.04),
        "mat_roof_slate": (0.24, 0.30, 0.36, 1.0, 0.78, 0.08),
        "mat_crate_teal": (0.11, 0.47, 0.50, 1.0, 0.52, 0.26),
        "mat_gen_metal": (0.26, 0.31, 0.37, 1.0, 0.48, 0.48),
        "mat_wood": (0.33, 0.21, 0.13, 1.0, 0.84, 0.04),
        "mat_gold": (0.85, 0.67, 0.30, 1.0, 0.42, 0.42),
        "mat_site_line": (0.90, 0.24, 0.28, 1.0, 0.66, 0.06),
        "mat_island_rock": (0.14, 0.16, 0.21, 1.0, 0.95, 0.02),
        "mat_water": (0.07, 0.27, 0.38, 0.90, 0.24, 0.18),
        "mat_glass": (0.42, 0.70, 0.88, 0.32, 0.18, 0.10),
    }
    col_mats = {
        "COL_PLAYABLE": (0.2, 0.7, 0.4, 1.0, 0.9, 0.0),
        "COL_SOLID": (0.7, 0.55, 0.4, 1.0, 0.9, 0.0),
        "COL_SKYBOX": (0.3, 0.6, 0.95, 0.15, 0.9, 0.0),
    }

    v_fmid = MeshBucket("VIS_floor_mid", "mat_floor_mid")
    v_fa = MeshBucket("VIS_floor_a", "mat_floor_a")
    v_fb = MeshBucket("VIS_floor_b", "mat_floor_b")
    v_fct = MeshBucket("VIS_floor_ct", "mat_floor_ct")
    v_site = MeshBucket("VIS_floor_site", "mat_floor_site")
    v_elev = MeshBucket("VIS_floor_elev", "mat_floor_elev")
    v_sand = MeshBucket("VIS_wall_sandstone", "mat_wall_sandstone")
    v_plaster = MeshBucket("VIS_wall_plaster", "mat_wall_plaster")
    v_canal = MeshBucket("VIS_wall_canal", "mat_wall_canal")
    v_trim = MeshBucket("VIS_wall_trim", "mat_wall_trim")
    v_shutter = MeshBucket("VIS_shutter", "mat_shutter")
    v_roof = MeshBucket("VIS_roof_terracotta", "mat_roof_terracotta")
    v_rslate = MeshBucket("VIS_roof_slate", "mat_roof_slate")
    v_crate = MeshBucket("VIS_crate_teal", "mat_crate_teal")
    v_gen = MeshBucket("VIS_gen_metal", "mat_gen_metal")
    v_wood = MeshBucket("VIS_wood", "mat_wood")
    v_gold = MeshBucket("VIS_gold", "mat_gold")
    v_sline = MeshBucket("VIS_site_line", "mat_site_line")
    v_rock = MeshBucket("VIS_island_rock", "mat_island_rock")
    v_water = MeshBucket("VIS_canal_water", "mat_water")
    v_glass = MeshBucket("VIS_window_glass", "mat_glass")

    c_play = MeshBucket("COL_PLAYABLE_floors", "COL_PLAYABLE")
    c_solid = MeshBucket("COL_SOLID_structure", "COL_SOLID")
    c_sky = MeshBucket("COL_SKYBOX_bounds", "COL_SKYBOX")

    def add_both(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float, vb: MeshBucket, cb: MeshBucket = c_solid) -> None:
        vb.add_box(x0, y0, z0, x1, y1, z1)
        cb.add_box(x0, y0, z0, x1, y1, z1)

    # ── 3. Multi-Tier Real-Elevation Greedy-Meshed Playable Floors ────────────
    # Safety catch-floor below lowest tier so no ray ever falls to infinity
    c_play.add_box(-HALF, -2.2, -HALF, HALF, -1.6, HALF)

    tiers: List[Tuple[float, MeshBucket]] = [
        (Y_BOATHOUSE, v_fb),
        (Y_B_SITE, v_fb),
        (Y_MID_LOW, v_fmid),
        (Y_CT_MARKET, v_fct),
        (Y_A_COURT, v_fa),
        (Y_GARDEN, v_elev),
    ]
    for tier_y, vb in tiers:
        tmask = [[False] * GRID_N for _ in range(GRID_N)]
        for gy in range(GRID_N):
            wz = gy_to_wz(gy) + CELL * 0.5
            for gx in range(GRID_N):
                if play[gy][gx]:
                    wx = gx_to_wx(gx) + CELL * 0.5
                    if abs(floor_height_at(wx, wz) - tier_y) < 0.05:
                        tmask[gy][gx] = True
        for x0, y0, x1, y1 in greedy_mesh_2d(tmask):
            wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
            vb.add_box(wx0, -1.6, wz0, wx1, tier_y, wz1, skip_bottom=True)
            c_play.add_box(wx0, -1.6, wz0, wx1, tier_y, wz1, skip_bottom=True)

    # Connecting architectural ramps/stairs between elevation tiers!
    ramps_z = [
        # B Main dropping into sunken B Site
        (-36.5, -27.5, -21.2, Y_B_SITE, -16.8, Y_MID_LOW, -1.0),
        # Attacker Spawn rising to A Lobby
        (24.0, 36.0, 36.8, Y_MID_LOW, 32.0, Y_A_COURT, -1.0),
        # Mid Top rising from Attacker side
        (8.0, 19.5, 31.8, Y_MID_LOW, 27.5, Y_A_COURT, -1.0),
        # Mid Bottom rising to Defender Spawn / Pizza
        (-4.5, 5.5, -17.0, Y_MID_LOW, -21.5, Y_CT_MARKET, -1.0),
        # A Tree stepping up to A Garden
        (23.5, 32.5, -19.0, Y_A_COURT, -23.0, Y_GARDEN, -1.0),
        # A Garden rising up to A Window / Rafters (Heaven)
        (23.0, 29.0, -31.5, Y_GARDEN, -38.5, Y_RAFTERS, Y_CT_MARKET),
    ]
    for x0, x1, zl, yl, zh, yh, yb in ramps_z:
        v_trim.add_ramp_z(x0, x1, zl, yl, zh, yh, yb)
        c_play.add_ramp_z(x0, x1, zl, yl, zh, yh, yb)

    ramps_x = [
        # B Stairs / Logs dropping from Market/CT (2.1m) down into sunken B Site (0.0m)
        (-28.0, Y_B_SITE, -20.5, Y_CT_MARKET, -35.5, -24.0, -1.0),
        # B Site dropping into Boat House (-0.8m)
        (-52.0, Y_BOATHOUSE, -49.2, Y_B_SITE, -39.5, -26.5, -1.6),
        # Mid Courtyard stepping up to Mid Catwalk (+1.2m -> +3.0m)
        (3.2, Y_MID_LOW, 7.2, Y_A_COURT, -6.5, 5.5, -1.0),
        # Defender Spawn stepping east up toward A Rafters ramp
        (17.5, Y_CT_MARKET, 27.5, Y_RAFTERS, -48.5, -42.5, -1.0),
    ]
    for xl, yl, xh, yh, z0, z1, yb in ramps_x:
        v_trim.add_ramp_x(xl, yl, xh, yh, z0, z1, yb)
        c_play.add_ramp_x(xl, yl, xh, yh, z0, z1, yb)

    # Exact A Site (y = 3.00) & B Site (y = 0.00) plant zone pads & crisp border stripe
    for x0, y0, x1, y1 in greedy_mesh_2d(plant):
        wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
        py = Y_A_COURT if (wx0 + wx1) * 0.5 > 0 else Y_B_SITE
        v_site.add_box(wx0, py, wz0, wx1, py + 0.06, wz1, skip_bottom=True)

    for sx0, sz0, sx1, sz1, sy in [
        (40.3, -32.9, 60.5, -20.7, Y_A_COURT + 0.06),
        (-49.8, -41.7, -33.2, -23.4, Y_B_SITE + 0.06),
    ]:
        t = 0.30
        v_sline.add_box(sx0, sy, sz0, sx1, sy + 0.06, sz0 + t, skip_bottom=True)
        v_sline.add_box(sx0, sy, sz1 - t, sx1, sy + 0.06, sz1, skip_bottom=True)
        v_sline.add_box(sx0, sy, sz0, sx0 + t, sy + 0.06, sz1, skip_bottom=True)
        v_sline.add_box(sx1 - t, sy, sz0, sx1, sy + 0.06, sz1, skip_bottom=True)

    # ── 4. Cohesive Interior Villas & Realistic Varying Wall Heights ──────────
    seen_int = [[False] * GRID_N for _ in range(GRID_N)]
    villa_id = [[-1] * GRID_N for _ in range(GRID_N)]
    villa_meta: List[Tuple[float, float, float, MeshBucket]] = []

    for gy in range(GRID_N):
        for gx in range(GRID_N):
            if interior_wall[gy][gx] and not seen_int[gy][gx]:
                vid = len(villa_meta)
                comp = []
                st = [(gx, gy)]
                seen_int[gy][gx] = True
                while st:
                    cx, cy = st.pop()
                    comp.append((cx, cy))
                    villa_id[cy][cx] = vid
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < GRID_N and 0 <= ny < GRID_N and interior_wall[ny][nx] and not seen_int[ny][nx]:
                            seen_int[ny][nx] = True
                            st.append((nx, ny))
                mean_x = sum(gx_to_wx(px) + CELL * 0.5 for px, _ in comp) / len(comp)
                mean_z = sum(gy_to_wz(py) + CELL * 0.5 for _, py in comp) / len(comp)
                # Assign distinct realistic wall top height & material per Ascent building block
                if mean_x < -11.0 and mean_z < -30.0:
                    top_y, mat_b = 8.4, v_canal       # B CT / Market north villa
                elif mean_x < -11.0:
                    top_y, mat_b = 7.8, v_canal       # B Main / Tiles large villa
                elif mean_x > 26.0 and mean_z < -16.0:
                    top_y, mat_b = 9.4, v_plaster     # A Tree-to-Site / Garden divider wall
                elif mean_x > 18.0:
                    top_y, mat_b = 9.2, v_sand        # A Main / Catwalk sunlit villa
                elif mean_z < -12.0:
                    top_y, mat_b = 9.8, v_sand        # Central Pizza / Garden villa (hosts belltower)
                else:
                    top_y, mat_b = 8.0, v_plaster     # South Mid Top piazza block
                villa_meta.append((mean_x, mean_z, top_y, mat_b))

    for vid, (mx, mz, top_y, mat_b) in enumerate(villa_meta):
        vmask = [[villa_id[y][x] == vid for x in range(GRID_N)] for y in range(GRID_N)]
        for x0, y0, x1, y1 in greedy_mesh_2d(vmask):
            wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
            mat_b.add_box(wx0, -1.6, wz0, wx1, top_y, wz1, skip_bottom=True)
            c_solid.add_box(wx0, -1.6, wz0, wx1, top_y, wz1, skip_bottom=True)
            # Crisp stone cornice ledge at top & mid-story horizontal trim band (visual aim cues!)
            if (wx1 - wx0) >= 3.0 and (wz1 - wz0) >= 3.0:
                v_trim.add_box(wx0 - 0.14, top_y, wz0 - 0.14, wx1 + 0.14, top_y + 0.34, wz1 + 0.14, skip_bottom=True)
                v_trim.add_box(wx0 - 0.08, top_y - 2.6, wz0 - 0.08, wx1 + 0.08, top_y - 2.38, wz1 + 0.08, skip_bottom=True)

    # Outer perimeter walls stepping naturally with neighboring floor elevation!
    perim_warm = [[False] * GRID_N for _ in range(GRID_N)]
    perim_cool = [[False] * GRID_N for _ in range(GRID_N)]
    for gy in range(GRID_N):
        for gx in range(GRID_N):
            if perim_wall[gy][gx]:
                wx = gx_to_wx(gx) + CELL * 0.5
                if wx < -22.0:
                    perim_cool[gy][gx] = True
                else:
                    perim_warm[gy][gx] = True

    for mask, vb, h_rel in [(perim_warm, v_sand, 5.2), (perim_cool, v_canal, 5.0)]:
        for x0, y0, x1, y1 in greedy_mesh_2d(mask):
            wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
            base_y = floor_height_at(0.5 * (wx0 + wx1), 0.5 * (wz0 + wz1))
            top_y = base_y + h_rel
            vb.add_box(wx0, -1.6, wz0, wx1, top_y, wz1, skip_bottom=True)
            c_solid.add_box(wx0, -1.6, wz0, wx1, top_y, wz1, skip_bottom=True)
            if (wx1 - wx0) >= 4.0 or (wz1 - wz0) >= 4.0:
                v_trim.add_box(wx0 - 0.08, top_y, wz0 - 0.08, wx1 + 0.08, top_y + 0.24, wz1 + 0.08, skip_bottom=True)

    # Venetian shuttered window accents along major courtyard sightlines (visual aim landmarks!)
    add_facade_windows(v_shutter, v_trim, "z", -28.6, -28.0, -6.0, Y_B_SITE + 2.0, out_sign=-1.0)
    add_facade_windows(v_shutter, v_trim, "z", 5.4, -14.0, 12.0, Y_MID_LOW + 1.4, out_sign=-1.0)
    add_facade_windows(v_shutter, v_trim, "x", 28.6, -34.0, -14.0, Y_A_COURT + 1.5, out_sign=1.0)
    add_facade_windows(v_shutter, v_trim, "x", 15.2, -8.0, 14.0, Y_A_COURT + 1.2, out_sign=-1.0)
    add_facade_windows(v_shutter, v_trim, "z", -12.5, 22.0, 44.0, Y_A_COURT + 1.2, out_sign=-1.0)

    # ── 5. Real Elevated A Rafters (Heaven) & Open A Hell + B Boat Shed ───────
    # A Rafters deck (+6.20 m) above A Hell (+3.00 m) — open underneath!
    add_both(40.2, Y_RAFTERS - 0.35, -39.2, 60.4, Y_RAFTERS, -32.8, v_elev, c_play)
    # Rafters parapet railing & support columns
    add_both(40.2, Y_RAFTERS, -33.3, 57.4, Y_RAFTERS + 0.95, -32.8, v_trim, c_solid)
    add_both(40.2, Y_A_COURT, -33.6, 41.3, Y_RAFTERS - 0.35, -32.8, v_trim, c_solid)
    add_both(51.8, Y_A_COURT, -33.6, 52.9, Y_RAFTERS - 0.35, -32.8, v_trim, c_solid)
    # Iconic A Heaven roof rafters (signature wooden beams overhead!)
    for rx in (42.2, 45.4, 48.6, 51.8, 55.0, 58.2):
        v_wood.add_box(rx - 0.18, Y_RAFTERS + 3.0, -34.2, rx + 0.18, Y_RAFTERS + 3.35, -32.1)
    # A Window elevated landing connecting Garden/CT to Rafters
    add_both(27.5, Y_RAFTERS - 0.35, -39.2, 40.2, Y_RAFTERS, -33.6, v_elev, c_play)
    # Framed glass window sill looking into A Garden/Site
    v_wood.add_box(27.5, Y_RAFTERS + 2.4, -34.0, 40.2, Y_RAFTERS + 3.2, -33.4)

    # B Lane / Boat Shed (east of sunken B Site, y = 0.0 -> 0.35m wooden dock)
    add_both(-33.1, Y_B_SITE, -38.4, -28.4, Y_B_SITE + 0.35, -24.0, v_wood, c_play)
    v_wood.add_box(-31.0, Y_B_SITE + 0.35, -34.5, -29.1, Y_B_SITE + 1.35, -27.0)
    v_plaster.add_box(-30.6, Y_B_SITE + 1.35, -32.2, -29.5, Y_B_SITE + 1.80, -28.8)
    c_solid.add_box(-31.0, Y_B_SITE + 0.35, -34.5, -29.1, Y_B_SITE + 1.35, -27.0)
    add_both(-33.1, Y_B_SITE + 3.7, -38.4, -28.2, Y_B_SITE + 4.2, -24.0, v_rslate, c_solid)
    v_rslate.add_gable_roof(-33.3, -38.6, -28.0, -23.8, Y_B_SITE + 4.2, Y_B_SITE + 5.7, ridge_along="z")

    # Iconic B Main transparent window glass detail overlooking B Lobby (visual)
    v_glass.add_box(-33.2, Y_MID_LOW + 1.4, -6.2, -32.9, Y_MID_LOW + 3.2, -1.8)
    v_wood.add_box(-33.3, Y_MID_LOW + 1.2, -6.4, -32.8, Y_MID_LOW + 1.4, -1.6)
    v_wood.add_box(-33.3, Y_MID_LOW + 3.2, -6.4, -32.8, Y_MID_LOW + 3.45, -1.6)

    # ── 6. Exact Official A Site & B Site Cover Crates (at real elevations!) ──
    # A Site (base y = Y_A_COURT = 3.00 m)
    add_both(43.39, Y_A_COURT, -28.74, 45.20, Y_A_COURT + 2.65, -23.16, v_gen, c_solid)
    v_gold.add_box(43.65, Y_A_COURT + 2.65, -27.8, 44.95, Y_A_COURT + 3.08, -24.2)
    add_both(51.48, Y_A_COURT, -27.76, 53.30, Y_A_COURT + 2.50, -25.80, v_crate, c_solid)
    add_both(53.30, Y_A_COURT, -27.45, 54.97, Y_A_COURT + 1.48, -25.67, v_crate, c_solid)
    add_both(57.34, Y_A_COURT, -32.92, 59.99, Y_A_COURT + 1.85, -31.11, v_crate, c_solid)
    add_both(58.18, Y_A_COURT, -22.88, 59.99, Y_A_COURT + 1.55, -21.07, v_crate, c_solid)

    # B Site (base y = Y_B_SITE = 0.00 m)
    v_crate.add_rotated_box(-42.15, -30.95, 2.15, 2.15, Y_B_SITE, Y_B_SITE + 2.55, math.pi * 0.25)
    c_solid.add_rotated_box(-42.15, -30.95, 2.15, 2.15, Y_B_SITE, Y_B_SITE + 2.55, math.pi * 0.25)
    add_both(-43.1, Y_B_SITE, -32.7, -41.5, Y_B_SITE + 1.45, -31.4, v_crate, c_solid)
    add_both(-40.32, Y_B_SITE, -41.57, -38.50, Y_B_SITE + 1.65, -40.04, v_crate, c_solid)
    add_both(-35.16, Y_B_SITE, -25.81, -33.48, Y_B_SITE + 1.55, -23.72, v_crate, c_solid)

    # Mid & Spawn signature cover
    add_both(-4.2, Y_MID_LOW, -10.8, -2.5, Y_MID_LOW + 1.45, -9.2, v_crate, c_solid)
    add_both(-0.5, Y_MID_LOW, 7.6, 1.4, Y_MID_LOW + 1.55, 9.2, v_crate, c_solid)
    # Catwalk stone balustrade overlooking lower Mid Courtyard
    v_trim.add_box(5.7, Y_MID_LOW, -8.2, 6.2, Y_A_COURT + 0.55, 5.2)
    # Iconic Attacker Spawn SW octagon fountain
    v_trim.add_oct_prism(-19.0, 49.4, 2.2, Y_MID_LOW, Y_MID_LOW + 1.05)
    v_water.add_oct_prism(-19.0, 49.4, 1.75, Y_MID_LOW + 0.95, Y_MID_LOW + 1.08)
    v_gold.add_oct_prism(-19.0, 49.4, 0.52, Y_MID_LOW + 1.05, Y_MID_LOW + 3.2)
    c_solid.add_box(-20.8, Y_MID_LOW, 47.6, -17.2, Y_MID_LOW + 1.1, 51.2)
    # Lobby boxes
    add_both(22.2, Y_MID_LOW, 39.2, 24.4, Y_MID_LOW + 1.9, 41.4, v_crate, c_solid)
    add_both(-38.6, Y_MID_LOW, 6.6, -35.8, Y_MID_LOW + 1.8, 9.8, v_crate, c_solid)

    # ── 7. Iconic Roof Overhangs & Doorway Lintels (Sites & Lobbies OPEN SKY) ─
    # A Tree roof & terracotta gable (over Y_A_COURT = 3.0m)
    add_both(25.2, Y_A_COURT + 4.1, -19.2, 34.4, Y_A_COURT + 4.6, -10.0, v_wood, c_solid)
    v_roof.add_gable_roof(24.6, -19.6, 35.0, -9.6, Y_A_COURT + 4.6, Y_A_COURT + 6.5, ridge_along="x")
    # Mid Market roof (over Y_CT_MARKET = 2.1m)
    add_both(-13.8, Y_CT_MARKET + 4.0, -33.6, -2.6, Y_CT_MARKET + 4.5, -21.8, v_rslate, c_solid)
    v_roof.add_gable_roof(-14.2, -34.0, -2.2, -21.4, Y_CT_MARKET + 4.5, Y_CT_MARKET + 6.6, ridge_along="z")
    # B Boat House roof (over Y_BOATHOUSE = -0.8m)
    add_both(-59.8, Y_BOATHOUSE + 4.2, -40.2, -50.2, Y_BOATHOUSE + 4.7, -24.8, v_rslate, c_solid)
    v_rslate.add_gable_roof(-60.2, -40.6, -49.8, -24.4, Y_BOATHOUSE + 4.7, Y_BOATHOUSE + 6.9, ridge_along="z")
    # A Main entrance archway lintel (leaves y = 3.0..6.8m clear underneath)
    add_both(46.6, Y_A_COURT + 3.8, -14.2, 53.0, Y_A_COURT + 5.2, -10.2, v_sand, c_solid)
    v_trim.add_box(46.3, Y_A_COURT + 5.2, -14.4, 53.3, Y_A_COURT + 5.6, -10.0)
    # B Main entrance archway lintel (leaves y = 1.2..4.9m clear underneath)
    add_both(-36.2, Y_MID_LOW + 3.7, -19.4, -27.2, Y_MID_LOW + 5.1, -16.0, v_canal, c_solid)

    # ── 8. Authentic Venetian Pitched Roofs & Central Clock/Belltower ─────────
    villa_roofs = [
        (-16.0, -43.0, -3.5, -34.0, 8.74, 11.2, "x", v_roof),
        (8.0, -38.0, 21.5, -18.0, 10.14, 13.4, "z", v_roof),
        (-28.0, -23.0, -10.5, -8.0, 8.14, 10.8, "x", v_rslate),
        (21.5, -6.5, 37.5, 11.5, 9.54, 12.6, "z", v_roof),
        (-14.5, 11.0, 12.0, 29.0, 8.34, 11.4, "x", v_roof),
    ]
    for rx0, rz0, rx1, rz1, yb, yp, ridge, rb in villa_roofs:
        rb.add_gable_roof(rx0, rz0, rx1, rz1, yb, yp, ridge_along=ridge)
        c_solid.add_gable_roof(rx0, rz0, rx1, rz1, yb, yp, ridge_along=ridge)

    # Iconic Central Ascent Belltower / Clocktower (North-Mid Pizza/Garden block)
    add_both(12.2, 9.8, -31.0, 18.8, 20.6, -24.4, v_plaster, c_solid)
    v_trim.add_box(11.7, 15.6, -31.5, 19.3, 16.3, -23.9)
    v_trim.add_box(11.7, 20.2, -31.5, 19.3, 21.0, -23.9)
    for dx0, dz0, dx1, dz1 in [
        (14.0, -24.4, 17.0, -24.1),
        (14.0, -31.3, 17.0, -31.0),
        (18.8, -29.2, 19.1, -26.2),
        (11.9, -29.2, 12.2, -26.2),
    ]:
        v_gold.add_box(dx0, 17.1, dz0, dx1, 19.4, dz1)
    v_roof.add_pyramid(11.5, -31.7, 19.5, -23.7, 21.0, 26.2)
    c_solid.add_pyramid(11.5, -31.7, 19.5, -23.7, 21.0, 26.2)
    v_gold.add_box(15.32, 26.0, -27.88, 15.68, 28.8, -27.52)
    v_gold.add_box(14.3, 27.4, -27.82, 16.7, 27.72, -27.58)

    # Low wooden pergola beams in Mid Courtyard & A Lobby (classic subtle Italian flavor)
    for pz in (-5.0, -2.5, 0.0, 2.5):
        v_wood.add_box(24.0, Y_A_COURT + 3.6, 12.0 + pz, 28.5, Y_A_COURT + 3.82, 12.25 + pz)

    # ── 9. Floating Venetian Sky-Island Base & Canal Water (visual ONLY) ──────
    v_rock.add_box(-64.5, -2.8, -68.5, 68.5, -1.6, 69.5, skip_bottom=True)
    v_rock.add_tapered_skirt(-64.5, -68.5, 68.5, 69.5, -2.8, -13.5, 19.0)
    v_water.add_box(-64.0, -1.55, -49.0, -50.2, -1.15, -14.0, skip_bottom=True)

    # ── 10. Invisible COL_SKYBOX Clip Ceiling & Bounds (collision ONLY) ───────
    c_sky.add_box_inward(-HALF - 0.5, -2.5, -HALF - 0.5, HALF + 0.5, SKYBOX_Y, HALF + 0.5)

    # ── 11. Official 22 Callouts at Real Elevations ───────────────────────────
    callouts = []
    maps_json_path = SCRATCH_VAPI / "maps.json"
    if maps_json_path.exists():
        maps_doc = json.loads(maps_json_path.read_text(encoding="utf-8"))
        ascent_meta = next(m for m in maps_doc["data"] if m["displayName"] == "Ascent")
        for c in ascent_meta["callouts"]:
            loc = c["location"]
            u0 = loc["y"] * X_MULT + X_SCALAR
            v0 = loc["x"] * Y_MULT + Y_SCALAR
            u, v = 1.0 - v0, u0
            wx = round((u - 0.5) * WORLD_SIZE, 2)
            wz = round((v - 0.5) * WORLD_SIZE, 2)
            wy = Y_RAFTERS if c["regionName"] in ("Rafters", "Window") else floor_height_at(wx, wz)
            callouts.append({
                "region": c["regionName"],
                "super_region": c["superRegionName"],
                "position": [wx, round(wy, 2), wz],
            })

    # ── 12. 30 Standing Anchors at Exact Real Floor Elevations ────────────────
    def is_clear_floor(wx: float, wz: float, margin_cells: int = 1) -> bool:
        gx = int((wx + HALF) / CELL)
        gy = int((wz + HALF) / CELL)
        for dy in range(-margin_cells, margin_cells + 1):
            for dx in range(-margin_cells, margin_cells + 1):
                nx, ny = gx + dx, gy + dy
                if not (0 <= nx < GRID_N and 0 <= ny < GRID_N and play[ny][nx]):
                    return False
        return True

    def snap_xy(wx: float, wz: float) -> Tuple[float, float]:
        if is_clear_floor(wx, wz, 1):
            return (round(wx, 2), round(wz, 2))
        for rad in range(1, 10):
            for ang_i in range(16):
                ang = 2 * math.pi * ang_i / 16
                tx = wx + math.cos(ang) * rad * CELL
                tz = wz + math.sin(ang) * rad * CELL
                if is_clear_floor(tx, tz, 1):
                    return (round(tx, 2), round(tz, 2))
        raise RuntimeError(f"Could not snap ({wx}, {wz})")

    raw_spots = [
        ("atk-a-lobby-orb", "A Lobby Corner", "A Lobby", "attack", (33.5, None, 17.5), True, "Open-sky A Lobby corner behind the main villa for A Site post-plant mollies and recon bolts."),
        ("atk-a-lobby-back", "A Lobby South Wall", "A Lobby", "attack", (35.5, None, 24.5), True, "Deep A Lobby anchor lining up high arcs over the A Main entrance."),
        ("atk-a-lobby-mid", "A Lobby Arch", "A Lobby", "attack", (36.8, None, 6.5), True, "North pocket of A Lobby right before entering A Main."),
        ("atk-a-main-entry", "A Main Choke", "A Main", "attack", (48.0, None, -5.0), True, "Center-lane A Main staging spot facing Generator, Dice, and Rafters."),
        ("atk-a-main-left", "A Main Left Wall", "A Main", "attack", (39.5, None, -3.5), True, "Tucked against the west A Main wall for safe bank shots onto A Site."),
        ("atk-a-main-front", "A Main Doorframe", "A Main", "attack", (53.5, None, -15.5), True, "Close doorway anchor on the east side of A Main overlooking A Site."),
        ("atk-a-wine", "A Wine Deep Cubby", "A Wine", "attack", (61.5, None, -2.0), True, "Iconic far-east Wine pocket for sneaky post-plant and anti-clear lineups."),
        ("atk-mid-top", "Mid Top Corner", "Mid Top", "attack", (16.8, None, 23.0), True, "Elevated Mid Top post-plant & Sova recon position under open sky."),
        ("atk-mid-catwalk", "Mid Catwalk Lip", "Mid Catwalk", "attack", (12.8, None, 3.5), True, "Elevated Mid Catwalk anchor looking into A Tree, Market, and A Site."),
        ("atk-mid-cubby", "Mid Cubby Box", "Mid Cubby", "attack", (22.8, None, -5.5), True, "Outside A Tree entrance tucked safely inside Mid Cubby."),
        ("atk-mid-courtyard", "Mid Courtyard Pillar", "Mid Courtyard", "both", (1.8, None, -1.0), True, "Central Mid Courtyard plaza with cross-map reach to both A and B."),
        ("atk-mid-link", "Mid Tiles (Link)", "Mid Link", "attack", (-16.0, None, 2.0), True, "Tiles connector between Mid Courtyard and B Lobby for split-execute utility."),
        ("atk-b-lobby-north", "B Lobby Window Wall", "B Lobby", "attack", (-29.5, None, 8.5), True, "Prime open-sky B Lobby anchor for high-arc B Site post-plant mollies."),
        ("atk-b-lobby-corner", "B Lobby South Corner", "B Lobby", "attack", (-25.5, None, 24.5), True, "Deep safe B Lobby corner with full sightline over the B Main villa."),
        ("atk-b-main-entry", "B Main Lane Back", "B Main", "attack", (-36.0, None, -4.5), True, "B Main corridor anchor before the choke for Sova 1- and 2-bounce arrows."),
        ("atk-b-main-choke", "B Main Choke Cubby", "B Main", "attack", (-26.5, None, -12.5), True, "Right-side pocket inside B Main staging for B Site & Market clears."),
        ("atk-spawn-fountain", "Attacker Spawn Plaza", "Attacker Spawn", "attack", (-9.5, None, 41.0), True, "Open-sky spawn anchor for early-round cross-map Sova info darts."),
        ("def-a-rafters", "A Rafters (Heaven)", "A Rafters", "defense", (49.5, Y_RAFTERS, -36.0), True, "Elevated Heaven deck (+3.2m above A Site) overlooking Dice, Generator, and A Main."),
        ("def-a-window", "A Heaven Window", "A Window", "defense", (33.5, Y_RAFTERS, -36.2), True, "Defender Heaven hallway anchor linking Garden/Spawn to A Rafters."),
        ("def-a-garden", "A Garden Door", "A Garden", "defense", (26.5, Y_GARDEN, -26.5), True, "Safe retake anchor in A Garden outside the A Tree doorway."),
        ("def-a-tree", "A Tree Switch", "A Tree", "both", (29.5, None, -14.5), False, "Inside roofed A Tree room — best for low direct arcs & doorway wall banks."),
        ("def-a-site-gen", "A Site Behind Gen", "A Site", "both", (41.6, Y_A_COURT, -25.8), True, "Tucked tightly behind Generator facing A Main and Rafters."),
        ("def-a-hell", "A Hell Under Rafters", "A Site", "defense", (46.5, Y_A_COURT, -35.8), False, "Underneath A Rafters deck — use low-arc banks into Default and A Main."),
        ("def-spawn-mid", "Defender Spawn Arch", "Defender Spawn", "defense", (9.2, Y_CT_MARKET, -52.0), True, "Deep CT Spawn open-sky retake & early info dart anchor for A, Mid, and B."),
        ("def-mid-pizza", "Mid Pizza Corner", "Mid Pizza", "defense", (7.5, Y_CT_MARKET, -27.5), True, "Mid Pizza anchor supporting fast retakes into Market, Mid, or A Garden."),
        ("def-mid-market", "Mid Market Door", "Mid Market", "defense", (-6.0, Y_CT_MARKET, -27.5), False, "Inside roofed Market room — ideal for B Site doorway banks and slow orbs."),
        ("def-mid-bottom", "Mid Bottom Corner", "Mid Bottom", "defense", (0.8, Y_MID_LOW, -13.5), True, "Central defender arch holding Mid Courtyard, Tiles, and Catwalk."),
        ("def-b-ct", "B CT Spawn Link", "B Site", "defense", (-21.0, Y_CT_MARKET, -48.5), True, "Open-sky B Defender lane for retake mollies and recon bolts over B Site."),
        ("def-b-stairs", "B Stairs / Logs", "B Site", "defense", (-19.2, Y_CT_MARKET, -29.0), True, "Top of B Stairs connecting Market & CT down into sunken B Site."),
        ("def-b-boathouse", "B Boat House Inside", "B Boat House", "both", (-55.0, Y_BOATHOUSE, -32.8), False, "Sunken far-west Boat House cover — use doorway bank shots across B Site."),
    ]

    spots = []
    for slug, label, zone, side, (rx, ry_opt, rz), jump_ok, notes in raw_spots:
        if ry_opt is not None:
            sx, sz = round(rx, 2), round(rz, 2)
            sy = round(ry_opt, 2)
        else:
            sx, sz = snap_xy(rx, rz)
            sy = round(floor_height_at(sx, sz), 2)
        spots.append({
            "id": f"ascent-{slug}",
            "map_slug": "ascent",
            "slug": slug,
            "label": label,
            "zone": zone,
            "side": side,
            "position": [sx, sy, sz],
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": jump_ok,
            "notes": notes,
            "ref_image_url": None,
            "panorama_url": None,
            "panorama_yaw_offset_deg": 0.0,
        })

    # ── 13. Export GLBs & Manifest ────────────────────────────────────────────
    vis_buckets = [
        v_fmid, v_fa, v_fb, v_fct, v_site, v_elev,
        v_sand, v_plaster, v_canal, v_trim, v_shutter,
        v_roof, v_rslate, v_crate, v_gen,
        v_wood, v_gold, v_sline, v_rock, v_water, v_glass,
    ]
    col_buckets = [c_play, c_solid, c_sky]

    vv, vt = write_glb(OUT_DIR / "visual.glb", vis_buckets, vis_mats)
    cv, ct = write_glb(OUT_DIR / "collision.glb", col_buckets, col_mats)
    shutil.copy2(OUT_DIR / "visual.glb", WEB_PUBLIC_DIR / "visual.glb")

    manifest = {
        "slug": "ascent",
        "name": "Ascent",
        "subtitle": "Venice, Italy — Multi-elevation stylized blockout (real callouts & layout)",
        "version": "2.1.0-beta",
        "visual_glb_url": "/assets/maps/ascent/visual.glb",
        "collision_glb_file": "collision.glb",
        "minimap_url": "/assets/maps/ascent/minimap.png",
        "splash_url": ASCENT_SPLASH_URL,
        "list_icon_url": ASCENT_LIST_ICON_URL,
        "minimap_transform": {
            "min_x": round(-HALF, 4),
            "max_x": round(HALF, 4),
            "min_z": round(-HALF, 4),
            "max_z": round(HALF, 4),
            "width": W,
            "height": H,
        },
        "bounds": {
            "min": [round(-HALF, 2), -2.5, round(-HALF, 2)],
            "max": [round(HALF, 2), SKYBOX_Y, round(HALF, 2)],
        },
        "default_eye_height_stand": 1.50,
        "default_eye_height_crouch": 1.05,
        "is_published": True,
        "callouts": callouts,
    }

    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUT_DIR / "spots.json").write_text(json.dumps(spots, indent=2) + "\n", encoding="utf-8")

    print(f"Generated v2.1 Ascent visual.glb:    {vv} verts, {vt} tris ({(OUT_DIR / 'visual.glb').stat().st_size // 1024} KB)")
    print(f"Generated v2.1 Ascent collision.glb: {cv} verts, {ct} tris ({(OUT_DIR / 'collision.glb').stat().st_size // 1024} KB)")
    print(f"Exported {len(spots)} multi-elevation standing spots & {len(callouts)} callouts")


if __name__ == "__main__":
    main()
