#!/usr/bin/env python3
"""
Builds a full-map, stylized low-poly 3D Ascent blockout directly from Riot's
official overhead minimap (via valorant-api.com) and official 22 callouts.

Orientation (rotated 90 deg CW to match in-game Attacker-side minimap):
  - North (-Z): Defender Spawn
  - South (+Z): Attacker Spawn
  - West  (-X): B Site & Boat House
  - East  (+X): A Site, A Main & Wine
  - Scale: Exact 100 Unreal units = 1.0 meter (142.857 m x 142.857 m total canvas)

Outputs:
  - assets/maps/ascent/visual.glb
  - assets/maps/ascent/collision.glb
  - assets/maps/ascent/minimap.png
  - assets/maps/ascent/manifest.json
  - assets/maps/ascent/spots.json
  (plus mirrors visual.glb & minimap.png to apps/web/public/maps/ascent/)
"""

from __future__ import annotations

import json
import math
import shutil
import struct
from collections import deque
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw

Vec3 = Tuple[float, float, float]

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "assets" / "maps" / "ascent"
WEB_PUBLIC_DIR = ROOT / "apps" / "web" / "public" / "maps" / "ascent"
SCRATCH_VAPI = Path(
    "/home/dull/.gemini/antigravity/brain/0b9c3b83-51aa-4963-afe3-cb3d01a02ac2/scratch/vapi"
)

# Official valorant-api.com Ascent transform constants (100 uu = 1 meter)
X_MULT = 7e-5
Y_MULT = -7e-5
X_SCALAR = 0.813895
Y_SCALAR = 0.573242
WORLD_SIZE = (1.0 / X_MULT) / 100.0  # 142.857142857 m
HALF = WORLD_SIZE * 0.5              # 71.428571428 m
SKYBOX_Y = 36.0
GRID_N = 160                         # 0.8929 m per grid cell (keeps every narrow doorway open)
CELL = WORLD_SIZE / GRID_N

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
            ex, ez = pts[j][0] - pts[i][0], pts[j][1] - pts[i][1]
            # outward normal for CW/CCW check via center vector
            mx, mz = 0.5 * (pts[i][0] + pts[j][0]) - cx, 0.5 * (pts[i][1] + pts[j][1]) - cz
            n = normalize((mx, 0.0, mz))
            if abs(ex) + abs(ez) > 1e-4:
                self.add_quad(b[i], b[j], t[j], t[i], n)

    def add_box_inward(self, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> None:
        self.add_quad((x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1), (0, -1, 0))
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
        ridge_along: str = "x",
    ) -> None:
        x0, x1 = min(x0, x1), max(x0, x1)
        z0, z1 = min(z0, z1), max(z0, z1)
        if ridge_along == "z":
            xm = 0.5 * (x0 + x1)
            self.add_quad(
                (x0, y_base, z0), (x0, y_base, z1), (xm, y_peak, z1), (xm, y_peak, z0),
                normalize((-(y_peak - y_base), xm - x0, 0.0)),
            )
            self.add_quad(
                (x1, y_base, z1), (x1, y_base, z0), (xm, y_peak, z0), (xm, y_peak, z1),
                normalize((y_peak - y_base, x1 - xm, 0.0)),
            )
            self.add_tri((x0, y_base, z1), (x1, y_base, z1), (xm, y_peak, z1), (0, 0, 1))
            self.add_tri((x1, y_base, z0), (x0, y_base, z0), (xm, y_peak, z0), (0, 0, -1))
        else:
            zm = 0.5 * (z0 + z1)
            self.add_quad(
                (x1, y_base, z0), (x0, y_base, z0), (x0, y_peak, zm), (x1, y_peak, zm),
                normalize((0.0, zm - z0, -(y_peak - y_base))),
            )
            self.add_quad(
                (x0, y_base, z1), (x1, y_base, z1), (x1, y_peak, zm), (x0, y_peak, zm),
                normalize((0.0, z1 - zm, y_peak - y_base)),
            )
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
            self.add_quad(
                (pts[i][0], y0, pts[i][1]),
                (pts[j][0], y0, pts[j][1]),
                (pts[j][0], y1, pts[j][1]),
                (pts[i][0], y1, pts[i][1]),
                normalize((mx, 0.0, mz)),
            )

    def add_tapered_skirt(
        self, x0: float, z0: float, x1: float, z1: float, y_top: float, y_bot: float, inset: float
    ) -> None:
        bx0, bx1 = x0 + inset, x1 - inset
        bz0, bz1 = z0 + inset, z1 - inset
        if bx1 <= bx0:
            mx = 0.5 * (x0 + x1)
            bx0, bx1 = mx - 0.5, mx + 0.5
        if bz1 <= bz0:
            mz = 0.5 * (z0 + z1)
            bz0, bz1 = mz - 0.5, mz + 0.5
        self.add_quad((x0, y_top, z1), (x1, y_top, z1), (bx1, y_bot, bz1), (bx0, y_bot, bz1), (0, -0.4, 0.9))
        self.add_quad((x1, y_top, z0), (x0, y_top, z0), (bx0, y_bot, bz0), (bx1, y_bot, bz0), (0, -0.4, -0.9))
        self.add_quad((x1, y_top, z1), (x1, y_top, z0), (bx1, y_bot, bz0), (bx1, y_bot, bz1), (0.9, -0.4, 0))
        self.add_quad((x0, y_top, z0), (x0, y_top, z1), (bx0, y_bot, bz1), (bx0, y_bot, bz0), (-0.9, -0.4, 0))
        self.add_quad((bx0, y_bot, bz0), (bx1, y_bot, bz0), (bx1, y_bot, bz1), (bx0, y_bot, bz1), (0, -1, 0))


def greedy_mesh_2d(mask: List[List[bool]]) -> List[Tuple[int, int, int, int]]:
    """Merges True cells in a 2D boolean grid into maximal non-overlapping rectangles (x0, y0, x1, y1)."""
    h = len(mask)
    w = len(mask[0])
    used = [[False] * w for _ in range(h)]
    rects: List[Tuple[int, int, int, int]] = []
    for y in range(h):
        for x in range(w):
            if not mask[y][x] or used[y][x]:
                continue
            # Expand width
            x1 = x + 1
            while x1 < w and mask[y][x1] and not used[y][x1]:
                x1 += 1
            # Expand height while whole row [x, x1) matches
            y1 = y + 1
            while y1 < h:
                ok = True
                for cx in range(x, x1):
                    if not mask[y1][cx] or used[y1][cx]:
                        ok = False
                        break
                if not ok:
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
        "asset": {"version": "2.0", "generator": "dvalolineup-real-ascent-generator/2.0"},
        "scene": 0,
        "scenes": [{"name": "AscentFull", "nodes": list(range(len(nodes)))}],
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


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WEB_PUBLIC_DIR.mkdir(parents=True, exist_ok=True)

    # Load rotated official Ascent minimap PNG (from repo if already saved, else scratch cache)
    minimap_dest = OUT_DIR / "minimap.png"
    raw_src = SCRATCH_VAPI / "ascent_minimap.png"
    if raw_src.exists():
        im = Image.open(raw_src).convert("RGBA").transpose(Image.Transpose.ROTATE_270)
        im.save(minimap_dest, optimize=True)
    elif minimap_dest.exists():
        im = Image.open(minimap_dest).convert("RGBA")
    else:
        raise FileNotFoundError("Missing official ascent_minimap.png source")

    shutil.copy2(minimap_dest, WEB_PUBLIC_DIR / "minimap.png")

    W, H = im.size
    pix = im.load()

    # ── 1. Classify 160x160 grid directly from official Ascent minimap ────────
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

    # Remove tiny 1-cell isolated noise speckles on diagonal borders while preserving narrow doors
    cleaned_play = [row[:] for row in play]
    for gy in range(1, GRID_N - 1):
        for gx in range(1, GRID_N - 1):
            nbrs = sum(
                1
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                if play[gy + dy][gx + dx]
            )
            if not play[gy][gx] and nbrs == 4:
                cleaned_play[gy][gx] = True
            elif play[gy][gx] and nbrs == 0:
                cleaned_play[gy][gx] = False
    play = cleaned_play

    # Flood-fill exterior void from image edges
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

    # Interior villas = all non-playable cells enclosed by playable lanes
    interior_wall = [[(not play[y][x] and not ext[y][x]) for x in range(GRID_N)] for y in range(GRID_N)]

    # Perimeter walls = exterior void cells within 3 cells (~2.7m) of any playable cell
    perim_wall = [[False] * GRID_N for _ in range(GRID_N)]
    pad = 3
    for gy in range(GRID_N):
        for gx in range(GRID_N):
            if not ext[gy][gx]:
                continue
            found = False
            for dy in range(-pad, pad + 1):
                ny = gy + dy
                if ny < 0 or ny >= GRID_N:
                    continue
                for dx in range(-pad, pad + 1):
                    nx = gx + dx
                    if 0 <= nx < GRID_N and play[ny][nx]:
                        found = True
                        break
                if found:
                    break
            if found:
                perim_wall[gy][gx] = True

    # Partition playable floor subtly into visual zones: A sunny courtyard, Mid piazza, B canal stone
    floor_a = [[False] * GRID_N for _ in range(GRID_N)]
    floor_b = [[False] * GRID_N for _ in range(GRID_N)]
    floor_mid = [[False] * GRID_N for _ in range(GRID_N)]
    for gy in range(GRID_N):
        for gx in range(GRID_N):
            if not play[gy][gx]:
                continue
            wx = gx_to_wx(gx) + CELL * 0.5
            if wx >= 22.0:
                floor_a[gy][gx] = True
            elif wx <= -20.0:
                floor_b[gy][gx] = True
            else:
                floor_mid[gy][gx] = True

    # Partition interior villas by connected-component centroid so each building has ONE cohesive material
    wall_int_a = [[False] * GRID_N for _ in range(GRID_N)]
    wall_int_b = [[False] * GRID_N for _ in range(GRID_N)]
    wall_perim_warm = [[False] * GRID_N for _ in range(GRID_N)]
    wall_perim_cool = [[False] * GRID_N for _ in range(GRID_N)]

    seen_int = [[False] * GRID_N for _ in range(GRID_N)]
    for gy in range(GRID_N):
        for gx in range(GRID_N):
            if interior_wall[gy][gx] and not seen_int[gy][gx]:
                comp = []
                st = [(gx, gy)]
                seen_int[gy][gx] = True
                while st:
                    cx, cy = st.pop()
                    comp.append((cx, cy))
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < GRID_N and 0 <= ny < GRID_N and interior_wall[ny][nx] and not seen_int[ny][nx]:
                            seen_int[ny][nx] = True
                            st.append((nx, ny))
                mean_wx = sum(gx_to_wx(px) + CELL * 0.5 for px, _ in comp) / len(comp)
                target = wall_int_b if mean_wx < -12.0 else wall_int_a
                for px, py in comp:
                    target[py][px] = True

    for gy in range(GRID_N):
        for gx in range(GRID_N):
            if perim_wall[gy][gx]:
                wx = gx_to_wx(gx) + CELL * 0.5
                if wx < -24.0:
                    wall_perim_cool[gy][gx] = True
                else:
                    wall_perim_warm[gy][gx] = True

    # ── 2. Materials (Stylized Venetian Ascent low-poly palette) ──────────────
    vis_mats = {
        "mat_floor_mid": (0.24, 0.25, 0.27, 1.0, 0.90, 0.04),
        "mat_floor_a": (0.31, 0.29, 0.25, 1.0, 0.89, 0.03),
        "mat_floor_b": (0.19, 0.22, 0.26, 1.0, 0.88, 0.05),
        "mat_floor_site": (0.50, 0.47, 0.30, 1.0, 0.86, 0.04),
        "mat_floor_elev": (0.34, 0.35, 0.38, 1.0, 0.84, 0.06),
        "mat_wall_sandstone": (0.71, 0.61, 0.48, 1.0, 0.92, 0.02),
        "mat_wall_ochre": (0.65, 0.49, 0.36, 1.0, 0.91, 0.02),
        "mat_wall_canal": (0.45, 0.47, 0.50, 1.0, 0.90, 0.04),
        "mat_wall_perim": (0.56, 0.50, 0.42, 1.0, 0.92, 0.02),
        "mat_roof_terracotta": (0.64, 0.26, 0.17, 1.0, 0.82, 0.04),
        "mat_roof_slate": (0.25, 0.30, 0.36, 1.0, 0.80, 0.08),
        "mat_crate_teal": (0.11, 0.45, 0.48, 1.0, 0.56, 0.24),
        "mat_gen_metal": (0.25, 0.30, 0.35, 1.0, 0.50, 0.45),
        "mat_wood": (0.31, 0.20, 0.12, 1.0, 0.84, 0.04),
        "mat_gold": (0.82, 0.64, 0.28, 1.0, 0.44, 0.40),
        "mat_site_line": (0.88, 0.24, 0.28, 1.0, 0.68, 0.06),
        "mat_island_rock": (0.14, 0.16, 0.20, 1.0, 0.95, 0.02),
        "mat_water": (0.08, 0.24, 0.34, 0.88, 0.28, 0.15),
    }
    col_mats = {
        "COL_PLAYABLE": (0.2, 0.7, 0.4, 1.0, 0.9, 0.0),
        "COL_SOLID": (0.7, 0.55, 0.4, 1.0, 0.9, 0.0),
        "COL_SKYBOX": (0.3, 0.6, 0.95, 0.15, 0.9, 0.0),
    }

    v_fmid = MeshBucket("VIS_floor_mid", "mat_floor_mid")
    v_fa = MeshBucket("VIS_floor_a", "mat_floor_a")
    v_fb = MeshBucket("VIS_floor_b", "mat_floor_b")
    v_site = MeshBucket("VIS_floor_site", "mat_floor_site")
    v_elev = MeshBucket("VIS_floor_elev", "mat_floor_elev")
    v_sand = MeshBucket("VIS_wall_sandstone", "mat_wall_sandstone")
    v_ochre = MeshBucket("VIS_wall_ochre", "mat_wall_ochre")
    v_canal = MeshBucket("VIS_wall_canal", "mat_wall_canal")
    v_perim = MeshBucket("VIS_wall_perim", "mat_wall_perim")
    v_roof = MeshBucket("VIS_roof_terracotta", "mat_roof_terracotta")
    v_rslate = MeshBucket("VIS_roof_slate", "mat_roof_slate")
    v_crate = MeshBucket("VIS_crate_teal", "mat_crate_teal")
    v_gen = MeshBucket("VIS_gen_metal", "mat_gen_metal")
    v_wood = MeshBucket("VIS_wood", "mat_wood")
    v_gold = MeshBucket("VIS_gold", "mat_gold")
    v_sline = MeshBucket("VIS_site_line", "mat_site_line")
    v_rock = MeshBucket("VIS_island_rock", "mat_island_rock")
    v_water = MeshBucket("VIS_canal_water", "mat_water")

    c_play = MeshBucket("COL_PLAYABLE_floors", "COL_PLAYABLE")
    c_solid = MeshBucket("COL_SOLID_structure", "COL_SOLID")
    c_sky = MeshBucket("COL_SKYBOX_bounds", "COL_SKYBOX")

    # ── 3. Greedy-Meshed Exact Playable Floors ────────────────────────────────
    # Single clean bottom floor collision slab covering full map base (prevents micro-seams!)
    c_play.add_box(-HALF, -0.6, -HALF, HALF, 0.0, HALF)

    for mask, bucket in [(floor_mid, v_fmid), (floor_a, v_fa), (floor_b, v_fb)]:
        for x0, y0, x1, y1 in greedy_mesh_2d(mask):
            bucket.add_box(gx_to_wx(x0), -0.55, gy_to_wz(y0), gx_to_wx(x1), 0.0, gy_to_wz(y1), skip_bottom=True)

    # Exact A Site & B Site spike plant zones (olive-gold stone pad + crisp crimson edge border)
    for x0, y0, x1, y1 in greedy_mesh_2d(plant):
        wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
        v_site.add_box(wx0, 0.0, wz0, wx1, 0.06, wz1, skip_bottom=True)

    # Crisp perimeter stripe around A Site & B Site plant footprints
    for sx0, sz0, sx1, sz1 in [
        (40.3, -32.9, 60.5, -20.7),   # A Site
        (-49.8, -41.7, -33.2, -23.4), # B Site
    ]:
        t = 0.28
        v_sline.add_box(sx0, 0.06, sz0, sx1, 0.11, sz0 + t, skip_bottom=True)
        v_sline.add_box(sx0, 0.06, sz1 - t, sx1, 0.11, sz1, skip_bottom=True)
        v_sline.add_box(sx0, 0.06, sz0, sx0 + t, 0.11, sz1, skip_bottom=True)
        v_sline.add_box(sx1 - t, 0.06, sz0, sx1, 0.11, sz1, skip_bottom=True)

    # ── 4. Greedy-Meshed Real Walls (Interior Villas + Outer Perimeter) ───────
    # Keep collision.glb lean by merging full wall mask across interior + perimeter cleanly
    H_INT_A = 6.6
    H_INT_B = 6.2
    H_PERIM = 5.4

    for x0, y0, x1, y1 in greedy_mesh_2d(wall_int_a):
        wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
        v_sand.add_box(wx0, 0.0, wz0, wx1, H_INT_A, wz1, skip_bottom=True)
        c_solid.add_box(wx0, 0.0, wz0, wx1, H_INT_A, wz1, skip_bottom=True)
        if (wx1 - wx0) >= 3.5 and (wz1 - wz0) >= 3.5:
            v_ochre.add_box(wx0 - 0.1, H_INT_A, wz0 - 0.1, wx1 + 0.1, H_INT_A + 0.35, wz1 + 0.1, skip_bottom=True)

    for x0, y0, x1, y1 in greedy_mesh_2d(wall_int_b):
        wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
        v_canal.add_box(wx0, 0.0, wz0, wx1, H_INT_B, wz1, skip_bottom=True)
        c_solid.add_box(wx0, 0.0, wz0, wx1, H_INT_B, wz1, skip_bottom=True)
        if (wx1 - wx0) >= 3.5 and (wz1 - wz0) >= 3.5:
            v_rslate.add_box(wx0 - 0.1, H_INT_B, wz0 - 0.1, wx1 + 0.1, H_INT_B + 0.35, wz1 + 0.1, skip_bottom=True)

    for x0, y0, x1, y1 in greedy_mesh_2d(wall_perim_warm):
        wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
        v_perim.add_box(wx0, 0.0, wz0, wx1, H_PERIM, wz1, skip_bottom=True)
        c_solid.add_box(wx0, 0.0, wz0, wx1, H_PERIM, wz1, skip_bottom=True)

    for x0, y0, x1, y1 in greedy_mesh_2d(wall_perim_cool):
        wx0, wz0, wx1, wz1 = gx_to_wx(x0), gy_to_wz(y0), gx_to_wx(x1), gy_to_wz(y1)
        v_canal.add_box(wx0, 0.0, wz0, wx1, H_PERIM, wz1, skip_bottom=True)
        c_solid.add_box(wx0, 0.0, wz0, wx1, H_PERIM, wz1, skip_bottom=True)

    # ── 5. Real Elevated Decks (A Rafters/Heaven, B Shed Boat Deck, Catwalk) ──
    def add_both(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float, vb: MeshBucket, cb: MeshBucket = c_solid) -> None:
        vb.add_box(x0, y0, z0, x1, y1, z1)
        cb.add_box(x0, y0, z0, x1, y1, z1)

    # A Rafters (Heaven) deck at y = 3.2 m north of A Site, with open Hell underneath (y = 0..2.85)!
    add_both(40.2, 2.85, -39.2, 60.4, 3.20, -32.8, v_elev, c_play)
    # Rafters front low parapet railing + support pillars separating Hell
    add_both(40.2, 3.20, -33.3, 57.5, 4.10, -32.8, v_perim, c_solid)
    add_both(40.2, 0.0, -33.6, 41.3, 2.85, -32.8, v_perim, c_solid)
    add_both(51.8, 0.0, -33.6, 52.9, 2.85, -32.8, v_perim, c_solid)
    # Rafters wooden rafters overhang (skyline visual cue looking from A Main / A Lobby)
    for rx in (42.5, 46.0, 49.5, 53.0, 56.5, 59.2):
        v_wood.add_box(rx - 0.18, 6.2, -33.8, rx + 0.18, 6.55, -32.2)

    # A Window elevated landing connecting Garden/CT to Rafters
    add_both(27.5, 2.85, -39.2, 40.2, 3.20, -33.6, v_elev, c_play)

    # B Lane / Boat Shed deck (right/east side of B Site plant pad, matching official minimap boat!)
    add_both(-33.1, 0.0, -38.4, -28.4, 0.35, -24.0, v_wood, c_play)
    # Iconic low-poly wooden gondola/boat resting inside B Shed
    v_wood.add_box(-30.9, 0.35, -34.2, -29.2, 1.35, -27.2)
    v_ochre.add_box(-30.6, 1.35, -32.0, -29.5, 1.75, -29.0)
    c_solid.add_box(-30.9, 0.35, -34.2, -29.2, 1.35, -27.2)
    # B Shed roof beams & open side pillars (leaves B Lane traversable & shootable)
    add_both(-33.1, 3.6, -38.4, -28.2, 4.1, -24.0, v_rslate, c_solid)
    v_rslate.add_gable_roof(-33.3, -38.6, -28.0, -23.8, 4.1, 5.6, ridge_along="z")

    # ── 6. Exact Official A Site & B Site Cover Crates ────────────────────────
    # A Site Generator (long dark-steel transformer housing at exact minimap bbox)
    add_both(43.39, 0.0, -28.74, 45.20, 2.65, -23.16, v_gen, c_solid)
    v_gold.add_box(43.65, 2.65, -27.8, 44.95, 3.05, -24.2)
    # A Site Dice / double Radianite crate stack (center of A Site)
    add_both(51.48, 0.0, -27.76, 53.30, 2.50, -25.80, v_crate, c_solid)
    add_both(53.30, 0.0, -27.45, 54.97, 1.48, -25.67, v_crate, c_solid)
    # A Site back-right Rafters corner crate
    add_both(57.34, 0.0, -32.92, 59.99, 1.85, -31.11, v_crate, c_solid)
    # A Site front-right crate
    add_both(58.18, 0.0, -22.88, 59.99, 1.55, -21.07, v_crate, c_solid)

    # B Site central iconic diamond Radianite crate stack
    v_crate.add_rotated_box(-42.15, -30.95, 2.15, 2.15, 0.0, 2.55, math.pi * 0.25)
    c_solid.add_rotated_box(-42.15, -30.95, 2.15, 2.15, 0.0, 2.55, math.pi * 0.25)
    add_both(-43.1, 0.0, -32.7, -41.5, 1.45, -31.4, v_crate, c_solid)
    # B Site north back-site crate (near CT/Boathouse)
    add_both(-40.32, 0.0, -41.57, -38.50, 1.65, -40.04, v_crate, c_solid)
    # B Site south-east corner crate near B Main lane
    add_both(-35.16, 0.0, -25.81, -33.48, 1.55, -23.72, v_crate, c_solid)

    # Mid & Spawn signature props
    # Mid Courtyard stone plaza accent ring & low crate
    add_both(-4.2, 0.0, -10.8, -2.5, 1.45, -9.2, v_crate, c_solid)
    add_both(-0.5, 0.0, 7.6, 1.4, 1.55, 9.2, v_crate, c_solid)
    # Mid Catwalk parapet wall accent
    v_sand.add_box(5.6, 0.0, -4.0, 6.2, 0.9, 4.5)
    # Iconic south-west Attacker Spawn octagon fountain landmark (visible on official minimap!)
    v_ochre.add_oct_prism(-19.0, 49.4, 2.1, 0.0, 1.1)
    v_gold.add_oct_prism(-19.0, 49.4, 0.55, 1.1, 3.2)
    c_solid.add_box(-20.8, 0.0, 47.6, -17.2, 1.1, 51.2)
    # B Lobby box & Attacker A-side box
    add_both(22.2, 0.0, 39.2, 24.4, 1.9, 41.4, v_crate, c_solid)
    add_both(-38.6, 0.0, 6.6, -35.8, 1.8, 9.8, v_crate, c_solid)

    # ── 7. Iconic Roof Overhangs & Doorway Lintels (Sites & Lobbies OPEN SKY) ─
    # A Tree roof (leaves doors open y=0..3.4m)
    add_both(25.2, 4.2, -19.2, 34.4, 4.7, -10.0, v_wood, c_solid)
    v_roof.add_gable_roof(24.8, -19.6, 34.8, -9.6, 4.7, 6.7, ridge_along="x")
    # Mid Market roof (classic enclosed interior connecting Mid -> B Site)
    add_both(-13.8, 4.2, -33.6, -2.6, 4.7, -21.8, v_rslate, c_solid)
    v_roof.add_gable_roof(-14.2, -34.0, -2.2, -21.4, 4.7, 6.9, ridge_along="z")
    # B Boat House roof (far west behind B Site)
    add_both(-59.8, 4.0, -40.2, -50.2, 4.5, -24.8, v_rslate, c_solid)
    v_rslate.add_gable_roof(-60.2, -40.6, -49.8, -24.4, 4.5, 6.8, ridge_along="z")
    # A Main choke archway lintel (y = 3.8..5.6m — low arcs/bounces pass under, high arcs soar over!)
    add_both(46.6, 3.8, -14.2, 53.0, 5.4, -10.2, v_sand, c_solid)
    v_gold.add_box(46.4, 5.4, -12.6, 53.2, 5.8, -12.1)
    # B Main choke archway lintel
    add_both(-36.2, 3.7, -19.4, -27.2, 5.2, -16.0, v_canal, c_solid)

    # ── 8. Iconic Venetian Roofs & Skyline Aim Landmarks (on solid villas!) ───
    villa_roofs = [
        # (x0, z0, x1, z1, y_base, y_peak, ridge, bucket)
        (-16.0, -43.0, -3.5, -34.0, H_INT_B + 0.35, H_INT_B + 3.0, "x", v_roof),   # B CT villa
        (8.0, -38.0, 21.5, -18.0, H_INT_A + 0.35, H_INT_A + 3.6, "z", v_roof),     # Central Pizza/Garden villa
        (-28.0, -23.0, -10.5, -8.0, H_INT_B + 0.35, H_INT_B + 3.2, "x", v_rslate), # B Main / Link villa
        (21.5, -6.5, 37.5, 11.5, H_INT_A + 0.35, H_INT_A + 3.4, "z", v_roof),      # A Main / Catwalk villa
        (-14.5, 11.0, 12.0, 29.0, H_INT_A + 0.35, H_INT_A + 3.8, "x", v_roof),     # South Mid Top piazza villa
    ]
    for rx0, rz0, rx1, rz1, yb, yp, ridge, rb in villa_roofs:
        rb.add_gable_roof(rx0, rz0, rx1, rz1, yb, yp, ridge_along=ridge)
        c_solid.add_gable_roof(rx0, rz0, rx1, rz1, yb, yp, ridge_along=ridge)

    # Central Iconic Ascent Belltower / Clocktower (visible from A, Mid, and B Aim Views!)
    add_both(12.2, H_INT_A, -31.0, 18.8, 17.8, -24.4, v_ochre, c_solid)
    v_sand.add_box(11.7, 13.0, -31.5, 19.3, 13.7, -23.9)
    v_sand.add_box(11.7, 17.4, -31.5, 19.3, 18.2, -23.9)
    # 4-sided gold clock dials
    v_gold.add_box(14.0, 14.4, -24.4, 17.0, 16.7, -24.1)
    v_gold.add_box(14.0, 14.4, -31.3, 17.0, 16.7, -31.0)
    v_gold.add_box(18.8, 14.4, -29.2, 19.1, 16.7, -26.2)
    v_gold.add_box(11.9, 14.4, -29.2, 12.2, 16.7, -26.2)
    v_roof.add_pyramid(11.5, -31.7, 19.5, -23.7, 18.2, 23.6)
    c_solid.add_pyramid(11.5, -31.7, 19.5, -23.7, 18.2, 23.6)
    v_gold.add_box(15.32, 23.4, -27.88, 15.68, 26.2, -27.52)  # spire needle
    v_gold.add_box(14.3, 24.8, -27.82, 16.7, 25.12, -27.58)  # crossbeam cue

    # A-Side Villa Belfry landmark (A Main / Catwalk block)
    add_both(27.0, H_INT_A, 0.5, 32.5, 13.2, 6.0, v_sand, c_solid)
    v_roof.add_pyramid(26.5, 0.0, 33.0, 6.5, 13.2, 16.8)
    c_solid.add_pyramid(26.5, 0.0, 33.0, 6.5, 13.2, 16.8)

    # B-Side Canal Watchtower landmark (B Main / Mid Link block)
    add_both(-23.5, H_INT_B, -18.5, -18.0, 12.8, -13.0, v_canal, c_solid)
    v_rslate.add_pyramid(-24.0, -19.0, -17.5, -12.5, 12.8, 16.4)
    c_solid.add_pyramid(-24.0, -19.0, -17.5, -12.5, 12.8, 16.4)

    # South Piazza Turret (between Mid & Attacker Spawn — landmark for defenders)
    add_both(-4.5, H_INT_A, 17.5, 1.5, 12.2, 23.5, v_ochre, c_solid)
    v_roof.add_pyramid(-5.0, 17.0, 2.0, 24.0, 12.2, 15.6)
    c_solid.add_pyramid(-5.0, 17.0, 2.0, 24.0, 12.2, 15.6)

    # ── 9. Floating Venetian Sky-Island Base (visual ONLY — 0 collision tris) ─
    v_rock.add_box(-64.0, -1.6, -68.0, 68.0, -0.55, 69.0, skip_bottom=True)
    v_rock.add_tapered_skirt(-64.0, -68.0, 68.0, 69.0, -1.6, -11.5, 18.0)
    # Shimmering Venetian canal strip visible along B Boathouse west edge
    v_water.add_box(-63.5, -0.52, -48.0, -50.0, -0.18, -14.0, skip_bottom=True)

    # ── 10. Invisible Skybox Clip Ceiling & Outer Bounds (collision ONLY) ─────
    c_sky.add_box_inward(-HALF - 0.5, -1.5, -HALF - 0.5, HALF + 0.5, SKYBOX_Y, HALF + 0.5)

    # ── 11. Official 22 Callouts (exact rotated world positions) ──────────────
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
            wy = 3.2 if c["regionName"] in ("Rafters", "Window") else 0.0
            callouts.append({
                "region": c["regionName"],
                "super_region": c["superRegionName"],
                "position": [wx, wy, wz],
            })

    # ── 12. 30 Real Repeatable Standing Anchors (auto-verified open floor!) ───
    def is_clear_floor(wx: float, wz: float, margin_cells: int = 1) -> bool:
        gx = int((wx + HALF) / CELL)
        gy = int((wz + HALF) / CELL)
        for dy in range(-margin_cells, margin_cells + 1):
            for dx in range(-margin_cells, margin_cells + 1):
                nx, ny = gx + dx, gy + dy
                if not (0 <= nx < GRID_N and 0 <= ny < GRID_N and play[ny][nx]):
                    return False
        return True

    def snap_to_open_floor(wx: float, wz: float, y: float) -> Tuple[float, float, float]:
        if is_clear_floor(wx, wz, 1):
            return (round(wx, 2), y, round(wz, 2))
        for rad in range(1, 10):
            for ang_i in range(16):
                ang = 2 * math.pi * ang_i / 16
                tx = wx + math.cos(ang) * rad * CELL
                tz = wz + math.sin(ang) * rad * CELL
                if is_clear_floor(tx, tz, 1):
                    return (round(tx, 2), y, round(tz, 2))
        raise RuntimeError(f"Could not find open floor near ({wx}, {wz})")

    raw_spots = [
        # ── A Side Attack ──
        ("atk-a-lobby-orb", "A Lobby Corner", "A Lobby", "attack", (33.5, 0.0, 17.5), True, "Open-sky A Lobby corner behind the main villa for A Site post-plant mollies and recon bolts."),
        ("atk-a-lobby-back", "A Lobby South Wall", "A Lobby", "attack", (35.5, 0.0, 24.5), True, "Deep A Lobby anchor lining up high arcs over the A Main entrance."),
        ("atk-a-lobby-mid", "A Lobby Arch", "A Lobby", "attack", (36.8, 0.0, 6.5), True, "North pocket of A Lobby right before entering A Main."),
        ("atk-a-main-entry", "A Main Choke", "A Main", "attack", (48.0, 0.0, -5.0), True, "Center-lane A Main staging spot facing Generator, Dice, and Rafters."),
        ("atk-a-main-left", "A Main Left Wall", "A Main", "attack", (39.5, 0.0, -3.5), True, "Tucked against the west A Main wall for safe bank shots onto A Site."),
        ("atk-a-main-front", "A Main Doorframe", "A Main", "attack", (53.5, 0.0, -14.5), True, "Close doorway anchor on the east side of A Main overlooking A Site."),
        ("atk-a-wine", "A Wine Deep Cubby", "A Wine", "attack", (61.5, 0.0, -2.0), True, "Iconic far-east Wine pocket for sneaky post-plant and anti-clear lineups."),
        # ── Mid Attack / Both ──
        ("atk-mid-top", "Mid Top Corner", "Mid Top", "attack", (16.8, 0.0, 23.0), True, "Classic Mid Top post-plant & Sova recon position under open sky."),
        ("atk-mid-catwalk", "Mid Catwalk Lip", "Mid Catwalk", "attack", (12.8, 0.0, 3.5), True, "Elevated Mid Catwalk anchor looking into A Tree, Market, and A Site."),
        ("atk-mid-cubby", "Mid Cubby Box", "Mid Cubby", "attack", (22.8, 0.0, -5.5), True, "Outside A Tree entrance tucked safely inside Mid Cubby."),
        ("atk-mid-courtyard", "Mid Courtyard Pillar", "Mid Courtyard", "both", (1.8, 0.0, -1.0), True, "Central Mid Courtyard plaza with cross-map reach to both A and B."),
        ("atk-mid-link", "Mid Tiles (Link)", "Mid Link", "attack", (-16.0, 0.0, 2.0), True, "Tiles connector between Mid Courtyard and B Lobby for split-execute utility."),
        # ── B Side Attack ──
        ("atk-b-lobby-north", "B Lobby Window Wall", "B Lobby", "attack", (-29.5, 0.0, 8.5), True, "Prime open-sky B Lobby anchor for high-arc B Site post-plant mollies."),
        ("atk-b-lobby-corner", "B Lobby South Corner", "B Lobby", "attack", (-25.5, 0.0, 24.5), True, "Deep safe B Lobby corner with full sightline over the B Main villa."),
        ("atk-b-main-entry", "B Main Lane Back", "B Main", "attack", (-36.0, 0.0, -4.5), True, "B Main corridor anchor before the choke for Sova 1- and 2-bounce arrows."),
        ("atk-b-main-choke", "B Main Choke Cubby", "B Main", "attack", (-26.5, 0.0, -12.5), True, "Right-side pocket inside B Main staging for B Site & Market clears."),
        ("atk-spawn-fountain", "Attacker Spawn Plaza", "Attacker Spawn", "attack", (-9.5, 0.0, 41.0), True, "Open-sky spawn anchor for early-round cross-map Sova info darts."),
        # ── A Side Defense ──
        ("def-a-rafters", "A Rafters (Heaven)", "A Rafters", "defense", (49.5, 3.2, -36.0), True, "Elevated Heaven deck overlooking A Site, Dice, Generator, and A Main."),
        ("def-a-window", "A Heaven Window", "A Window", "defense", (32.0, 3.2, -36.2), True, "Defender Heaven hallway anchor linking Garden/Spawn to A Rafters."),
        ("def-a-garden", "A Garden Door", "A Garden", "defense", (26.5, 0.0, -29.5), True, "Safe retake anchor in A Garden outside the A Tree doorway."),
        ("def-a-tree", "A Tree Switch", "A Tree", "both", (29.5, 0.0, -14.5), False, "Inside roofed A Tree room — best for low direct arcs & doorway wall banks."),
        ("def-a-site-gen", "A Site Behind Gen", "A Site", "both", (41.6, 0.0, -25.8), True, "Tucked tightly behind Generator facing A Main and Rafters."),
        ("def-a-hell", "A Hell Under Rafters", "A Site", "defense", (46.5, 0.0, -35.8), False, "Underneath A Rafters deck — use low-arc banks into Default and A Main."),
        # ── Mid & Spawn Defense ──
        ("def-spawn-mid", "Defender Spawn Arch", "Defender Spawn", "defense", (9.2, 0.0, -52.0), True, "Deep CT Spawn open-sky retake & early info dart anchor for A, Mid, and B."),
        ("def-mid-pizza", "Mid Pizza Corner", "Mid Pizza", "defense", (7.5, 0.0, -27.5), True, "Mid Pizza anchor supporting fast retakes into Market, Mid, or A Garden."),
        ("def-mid-market", "Mid Market Door", "Mid Market", "defense", (-6.0, 0.0, -27.5), False, "Inside roofed Market room — ideal for B Site doorway banks and slow orbs."),
        ("def-mid-bottom", "Mid Bottom Corner", "Mid Bottom", "defense", (0.8, 0.0, -15.5), True, "Central defender arch holding Mid Courtyard, Tiles, and Catwalk."),
        # ── B Side Defense ──
        ("def-b-ct", "B CT Spawn Link", "B Site", "defense", (-21.0, 0.0, -48.5), True, "Open-sky B Defender lane for retake mollies and recon bolts over B Site."),
        ("def-b-stairs", "B Stairs / Logs", "B Site", "defense", (-21.5, 0.0, -29.0), True, "Elevated defender lane connecting B CT and Market toward B Site."),
        ("def-b-boathouse", "B Boat House Inside", "B Boat House", "both", (-55.0, 0.0, -32.8), False, "Far-west enclosed Boathouse cover — use doorway bank shots across B Site."),
    ]

    spots = []
    for slug, label, zone, side, (rx, ry, rz), jump_ok, notes in raw_spots:
        if ry > 1.0 or zone == "B Boat House":
            pos = [round(rx, 2), ry, round(rz, 2)]
        else:
            sx, sy, sz = snap_to_open_floor(rx, rz, ry)
            pos = [sx, sy, sz]
        spots.append({
            "id": f"ascent-{slug}",
            "map_slug": "ascent",
            "slug": slug,
            "label": label,
            "zone": zone,
            "side": side,
            "position": pos,
            "eye_height_stand": 1.50,
            "eye_height_crouch": 1.05,
            "supports_jump": jump_ok,
            "notes": notes,
            "ref_image_url": None,
        })

    # ── 13. Export GLBs & Manifest ────────────────────────────────────────────
    vis_buckets = [
        v_fmid, v_fa, v_fb, v_site, v_elev,
        v_sand, v_ochre, v_canal, v_perim,
        v_roof, v_rslate, v_crate, v_gen,
        v_wood, v_gold, v_sline, v_rock, v_water,
    ]
    col_buckets = [c_play, c_solid, c_sky]

    vv, vt = write_glb(OUT_DIR / "visual.glb", vis_buckets, vis_mats)
    cv, ct = write_glb(OUT_DIR / "collision.glb", col_buckets, col_mats)
    shutil.copy2(OUT_DIR / "visual.glb", WEB_PUBLIC_DIR / "visual.glb")

    manifest = {
        "slug": "ascent",
        "name": "Ascent",
        "subtitle": "Venice, Italy — Full real-layout low-poly blockout (A Site, Mid, B Site)",
        "version": "2.0.0-beta",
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
            "min": [round(-HALF, 2), -1.0, round(-HALF, 2)],
            "max": [round(HALF, 2), SKYBOX_Y, round(HALF, 2)],
        },
        "default_eye_height_stand": 1.50,
        "default_eye_height_crouch": 1.05,
        "is_published": True,
        "callouts": callouts,
    }

    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUT_DIR / "spots.json").write_text(json.dumps(spots, indent=2) + "\n", encoding="utf-8")

    # ── 14. Save Top-Down Visual Verification Image to scratch/ ───────────────
    if SCRATCH_VAPI.exists():
        dbg = Image.new("RGB", (640, 640), (10, 15, 22))
        dr = ImageDraw.Draw(dbg)
        s = 640.0 / GRID_N
        for gy in range(GRID_N):
            for gx in range(GRID_N):
                c = None
                if plant[gy][gx]:
                    c = (152, 146, 98)
                elif play[gy][gx]:
                    c = (68, 76, 86)
                elif wall_int_a[gy][gx]:
                    c = (182, 156, 122)
                elif wall_int_b[gy][gx]:
                    c = (118, 124, 134)
                elif perim_wall[gy][gx]:
                    c = (138, 124, 106)
                if c:
                    dr.rectangle([gx * s, gy * s, (gx + 1) * s, (gy + 1) * s], fill=c)
        for sp in spots:
            px = (sp["position"][0] + HALF) / WORLD_SIZE * 640
            py = (sp["position"][2] + HALF) / WORLD_SIZE * 640
            col = (255, 80, 90) if sp["side"] == "attack" else (70, 180, 255) if sp["side"] == "defense" else (240, 240, 240)
            dr.ellipse([px - 4, py - 4, px + 4, py + 4], fill=col, outline=(8, 12, 18))
        dbg.save(SCRATCH_VAPI / "ascent_3d_verify.png")

    print(f"Generated FULL Ascent visual.glb:    {vv} verts, {vt} tris ({(OUT_DIR / 'visual.glb').stat().st_size // 1024} KB)")
    print(f"Generated FULL Ascent collision.glb: {cv} verts, {ct} tris ({(OUT_DIR / 'collision.glb').stat().st_size // 1024} KB)")
    print(f"Exported {len(spots)} standing spots, {len(callouts)} official callouts, and minimap.png")


if __name__ == "__main__":
    main()
