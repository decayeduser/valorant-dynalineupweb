#!/usr/bin/env python3
"""
Custom .glb Map Importer for DValoLineup
----------------------------------------
Drops a user-supplied, properly licensed fan-made or Blender-exported .glb model
into assets/maps/<slug>/ and mirrors visual.glb into apps/web/public/maps/<slug>/.

Also generates (or accepts a separate --collision .glb) a collision bundle with
an injected inward-facing COL_SKYBOX clip enclosure and bumps manifest.json's
version so browsers immediately bypass cached old models.

Usage example:
  python3 scripts/import_glb_map.py \
    --input ~/Downloads/my_ascent.glb \
    --slug ascent \
    --name "Ascent" \
    --scale 1.0 \
    --rotate-y 0 \
    --skybox-y 39.0 \
    --version 3.0.0-custom

After running:
  1. Validate:  cargo run --manifest-path apps/solver/Cargo.toml -- validate-map assets/maps/<slug>
  2. Upload updated assets/maps/<slug>/ to your solver server & click "Reload GLBs" in /admin
  3. Push apps/web/public/maps/<slug>/visual.glb to GitHub Pages
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import struct
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent


def parse_glb(path: Path) -> Tuple[dict, bytearray]:
    raw = path.read_bytes()
    if len(raw) < 20:
        raise ValueError(f"{path} is too small to be a valid .glb")
    magic, version, total_len = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF" or version != 2:
        raise ValueError(f"{path} is not a glTF 2.0 binary (.glb)")
    jlen, jtype = struct.unpack_from("<II", raw, 12)
    if jtype != 0x4E4F534A:
        raise ValueError("Missing JSON chunk in .glb")
    doc = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
    bin_off = 20 + jlen
    if bin_off + 8 <= len(raw):
        blen, btype = struct.unpack_from("<II", raw, bin_off)
        if btype != 0x004E4942:
            raise ValueError("Second chunk is not BIN")
        blob = bytearray(raw[bin_off + 8 : bin_off + 8 + blen])
    else:
        blob = bytearray()
    return doc, blob


def save_glb(path: Path, doc: dict, blob: bytearray) -> None:
    while len(blob) % 4 != 0:
        blob.append(0)
    if doc.get("buffers"):
        doc["buffers"][0]["byteLength"] = len(blob)
    jb = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    while len(jb) % 4 != 0:
        jb += b" "
    total_len = 12 + 8 + len(jb) + 8 + len(blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total_len))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A))
        f.write(jb)
        f.write(struct.pack("<II", len(blob), 0x004E4942))
        f.write(blob)


def wrap_root_transform(doc: dict, scale: float, rotate_y_deg: float, offset: List[float]) -> None:
    if abs(scale - 1.0) < 1e-6 and abs(rotate_y_deg) < 1e-6 and all(abs(o) < 1e-6 for o in offset):
        return
    scene_idx = doc.get("scene", 0)
    scene = doc["scenes"][scene_idx]
    children = scene.get("nodes", [])
    rad = math.radians(rotate_y_deg)
    root_node = {
        "name": "DVALO_IMPORT_ROOT",
        "children": children,
        "translation": offset,
        "rotation": [0.0, math.sin(rad * 0.5), 0.0, math.cos(rad * 0.5)],
        "scale": [scale, scale, scale],
    }
    nodes = doc.setdefault("nodes", [])
    new_idx = len(nodes)
    nodes.append(root_node)
    scene["nodes"] = [new_idx]


def compute_approx_bounds(doc: dict, scale: float, offset: List[float]) -> Tuple[List[float], List[float]]:
    mn = [float("inf")] * 3
    mx = [float("-inf")] * 3
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            p_acc = prim.get("attributes", {}).get("POSITION")
            if p_acc is None:
                continue
            acc = doc["accessors"][p_acc]
            if "min" in acc and "max" in acc:
                for i in range(3):
                    mn[i] = min(mn[i], acc["min"][i] * scale + offset[i])
                    mx[i] = max(mx[i], acc["max"][i] * scale + offset[i])
    if not all(math.isfinite(v) for v in mn + mx):
        return [-71.43, -2.5, -71.43], [71.43, 39.0, 71.43]
    return [round(v, 3) for v in mn], [round(v, 3) for v in mx]


def append_skybox_node(doc: dict, blob: bytearray, bmin: List[float], bmax: List[float], skybox_y: float) -> None:
    has_sky = any("COL_SKYBOX" in (n.get("name", "")).upper() for n in doc.get("nodes", []))
    if has_sky:
        return

    x0, y0, z0 = bmin[0] - 2.0, bmin[1] - 2.0, bmin[2] - 2.0
    x1, y1, z1 = bmax[0] + 2.0, max(skybox_y, bmax[1] + 4.0), bmax[2] + 2.0

    # Inward-facing ceiling & 4 perimeter clip walls
    quads = [
        ((x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1), (0, -1, 0)),
        ((x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0), (-1, 0, 0)),
        ((x0, y0, z1), (x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (1, 0, 0)),
        ((x1, y0, z1), (x0, y0, z1), (x0, y1, z1), (x1, y1, z1), (0, 0, -1)),
        ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (0, 0, 1)),
    ]
    positions = []
    normals = []
    indices = []
    for v0, v1, v2, v3, n in quads:
        base = len(positions)
        positions.extend([v0, v1, v2, v3])
        normals.extend([n, n, n, n])
        indices.extend([base, base + 1, base + 2, base, base + 2, base + 3])

    def add_view(data: bytes, target: int) -> int:
        while len(blob) % 4 != 0:
            blob.append(0)
        off = len(blob)
        blob.extend(data)
        bvs = doc.setdefault("bufferViews", [])
        idx = len(bvs)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(data), "target": target})
        return idx

    pb = b"".join(struct.pack("<fff", *p) for p in positions)
    nb = b"".join(struct.pack("<fff", *n) for n in normals)
    ib = b"".join(struct.pack("<I", i) for i in indices)

    bvp = add_view(pb, 34962)
    bvn = add_view(nb, 34962)
    bvi = add_view(ib, 34963)

    accs = doc.setdefault("accessors", [])
    ap = len(accs)
    accs.append({"bufferView": bvp, "componentType": 5126, "count": len(positions), "type": "VEC3", "min": [x0, y0, z0], "max": [x1, y1, z1]})
    an = len(accs)
    accs.append({"bufferView": bvn, "componentType": 5126, "count": len(normals), "type": "VEC3"})
    ai = len(accs)
    accs.append({"bufferView": bvi, "componentType": 5125, "count": len(indices), "type": "SCALAR", "min": [0], "max": [len(positions) - 1]})

    mats = doc.setdefault("materials", [])
    mat_idx = len(mats)
    mats.append({"name": "COL_SKYBOX", "pbrMetallicRoughness": {"baseColorFactor": [0.3, 0.6, 1.0, 0.1]}})

    meshes = doc.setdefault("meshes", [])
    mesh_idx = len(meshes)
    meshes.append({
        "name": "COL_SKYBOX_auto",
        "primitives": [{"attributes": {"POSITION": ap, "NORMAL": an}, "indices": ai, "material": mat_idx, "mode": 4}],
    })
    nodes = doc.setdefault("nodes", [])
    node_idx = len(nodes)
    nodes.append({"name": "COL_SKYBOX_auto", "mesh": mesh_idx})
    scene = doc["scenes"][doc.get("scene", 0)]
    scene.setdefault("nodes", []).append(node_idx)


def main() -> None:
    p = argparse.ArgumentParser(description="Import a custom licensed/Blender .glb map into DValoLineup")
    p.add_argument("--input", required=True, type=Path, help="Path to source visual .glb")
    p.add_argument("--collision", type=Path, default=None, help="Optional separate collision .glb (defaults to --input)")
    p.add_argument("--slug", required=True, help="Map slug, e.g. ascent, bind, haven")
    p.add_argument("--name", default=None, help="Display name (keeps existing manifest name if omitted)")
    p.add_argument("--scale", type=float, default=1.0, help="Uniform scale multiplier (e.g. 0.01 for Unreal cm -> m)")
    p.add_argument("--rotate-y", type=float, default=0.0, help="Y-axis rotation in degrees to align with minimap")
    p.add_argument("--offset", type=float, nargs=3, default=[0.0, 0.0, 0.0], metavar=("X", "Y", "Z"))
    p.add_argument("--skybox-y", type=float, default=39.0, help="Auto-injected invisible skybox ceiling height (m)")
    p.add_argument("--version", default="3.0.0-custom", help="Manifest version tag (busts browser GLB cache)")
    args = p.parse_args()

    out_dir = ROOT / "assets" / "maps" / args.slug
    pub_dir = ROOT / "apps" / "web" / "public" / "maps" / args.slug
    out_dir.mkdir(parents=True, exist_ok=True)
    pub_dir.mkdir(parents=True, exist_ok=True)

    # 1. Process visual.glb
    vdoc, vblob = parse_glb(args.input)
    wrap_root_transform(vdoc, args.scale, args.rotate_y, args.offset)
    save_glb(out_dir / "visual.glb", vdoc, vblob)
    shutil.copy2(out_dir / "visual.glb", pub_dir / "visual.glb")

    # 2. Process collision.glb (+ auto COL_SKYBOX if missing)
    col_src = args.collision or args.input
    cdoc, cblob = parse_glb(col_src)
    bmin, bmax = compute_approx_bounds(cdoc, args.scale, args.offset)
    wrap_root_transform(cdoc, args.scale, args.rotate_y, args.offset)
    append_skybox_node(cdoc, cblob, bmin, bmax, args.skybox_y)
    save_glb(out_dir / "collision.glb", cdoc, cblob)

    # 3. Update or create manifest.json
    manifest_path = out_dir / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["version"] = args.version
        if args.name:
            manifest["name"] = args.name
        manifest["bounds"] = {
            "min": [min(manifest["bounds"]["min"][i], bmin[i]) for i in range(3)],
            "max": [
                max(manifest["bounds"]["max"][0], bmax[0]),
                max(args.skybox_y, bmax[1] + 4.0),
                max(manifest["bounds"]["max"][2], bmax[2]),
            ],
        }
    else:
        manifest = {
            "slug": args.slug,
            "name": args.name or args.slug.title(),
            "subtitle": "Custom imported 3D map",
            "version": args.version,
            "visual_glb_url": f"/assets/maps/{args.slug}/visual.glb",
            "collision_glb_file": "collision.glb",
            "minimap_url": f"/assets/maps/{args.slug}/minimap.png",
            "minimap_transform": {
                "min_x": bmin[0],
                "max_x": bmax[0],
                "min_z": bmin[2],
                "max_z": bmax[2],
                "width": 1024,
                "height": 1024,
            },
            "bounds": {"min": bmin, "max": [bmax[0], max(args.skybox_y, bmax[1] + 4.0), bmax[2]]},
            "default_eye_height_stand": 1.50,
            "default_eye_height_crouch": 1.05,
            "is_published": True,
            "callouts": [],
        }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    spots_path = out_dir / "spots.json"
    if not spots_path.exists():
        spots_path.write_text("[]\n", encoding="utf-8")

    v_kb = (out_dir / "visual.glb").stat().st_size // 1024
    c_kb = (out_dir / "collision.glb").stat().st_size // 1024
    print(f"Imported map '{args.slug}' (version {args.version}):")
    print(f"  visual.glb:    {v_kb} KB (also mirrored to {pub_dir / 'visual.glb'})")
    print(f"  collision.glb: {c_kb} KB (COL_SKYBOX ensured at y={max(args.skybox_y, bmax[1] + 4.0):.1f}m)")
    print(f"  bounds:        min={bmin} max={bmax}")
    print(f"Next: solver validate-map assets/maps/{args.slug}")


if __name__ == "__main__":
    main()
