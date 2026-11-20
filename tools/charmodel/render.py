"""Render characters from several angles, export STL + SVG line art, and run
humanoid sanity checks.

  .venv/bin/python render.py                      # every character in characters/
  .venv/bin/python render.py wren calder:2_chibi  # character[:style variant]

Shaded PNGs come from a tiny numpy z-buffer (no GPU, no Blender), so the
check runs anywhere build123d installs.
"""
import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import build123d as b

import kit

OUT = Path(__file__).parent / "out"
SIZE = 440
# (label, azimuth deg around Z; 0 = looking at the face, elevation deg)
VIEWS = [("front", 0, 5), ("3/4 front", 40, 12), ("side", 90, 5),
         ("3/4 back", 140, 12), ("back", 180, 5), ("above", 25, 55)]
LIGHT = np.array([-0.4, -0.7, 0.6]); LIGHT /= np.linalg.norm(LIGHT)


def camera(az, el):
    """Rotation taking world coords to camera coords (x right, y up, z toward viewer)."""
    a, e = math.radians(az), math.radians(el)
    # Viewer sits at direction v from the model (character faces -Y).
    v = np.array([math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)])
    right = np.cross([0, 0, 1], v); right /= np.linalg.norm(right)
    up = np.cross(v, right)
    return np.stack([right, up, v])


def tessellate(parts, H, tess):
    tris, cols = [], []
    lin, ang = tess
    for _, s, c in parts:
        verts, faces = s.tessellate(H * lin, ang)
        V = np.array([[v.X, v.Y, v.Z] for v in verts])
        F = np.array(faces)
        tris.append(V[F]); cols.append(np.tile(c, (len(F), 1)))
    return np.concatenate(tris), np.concatenate(cols)


def raster(tris, cols, R, H, W=None, Hpx=None, bg=0.93, fill=0.86):
    W = W or SIZE; Hpx = Hpx or SIZE
    P = tris @ R.T                                      # (n,3,3) camera space
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    lam = np.clip(n @ LIGHT, 0, 1)
    shade = cols * (0.38 + 0.62 * lam[:, None])
    scale = min(W, Hpx) * fill / (H * 1.15) if W == Hpx else Hpx * fill / H
    cx, cy = W / 2, Hpx * 0.5
    xy = np.empty_like(P[:, :, :2])
    # Centre on the bounding box: the vertex mean sits low (dense meshes in boots and hands) and cut off feet.
    flat = tris.reshape(-1, 3) @ R.T
    zc = (flat.min(0) + flat.max(0)) / 2
    xy[..., 0] = cx + (P[..., 0] - zc[0]) * scale
    xy[..., 1] = cy - (P[..., 1] - zc[1]) * scale
    depth = P[..., 2]
    zbuf = np.full((Hpx, W), -np.inf); img = np.ones((Hpx, W, 3)) * np.array(bg)
    for i in range(len(P)):
        x, y, d = xy[i, :, 0], xy[i, :, 1], depth[i]
        x0, x1 = max(int(x.min()), 0), min(int(x.max()) + 1, W - 1)
        y0, y1 = max(int(y.min()), 0), min(int(y.max()) + 1, Hpx - 1)
        if x0 > x1 or y0 > y1:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-9:
            continue
        w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        w2 = 1 - w0 - w1
        m = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not m.any():
            continue
        z = w0 * d[0] + w1 * d[1] + w2 * d[2]
        sub = zbuf[y0:y1 + 1, x0:x1 + 1]
        m &= z > sub
        sub[m] = z[m]
        img[y0:y1 + 1, x0:x1 + 1][m] = shade[i]
    # Toon outline where depth jumps (silhouette and part overlaps).
    zb = np.where(np.isfinite(zbuf), zbuf, -1e6)
    edge = np.zeros_like(zb, bool)
    thr = H * 0.02
    edge[:, 1:] |= np.abs(np.diff(zb, axis=1)) > thr
    edge[1:, :] |= np.abs(np.diff(zb, axis=0)) > thr
    img[edge] *= 0.25
    def project(pts):
        q = np.asarray(pts) @ R.T
        return np.stack([cx + (q[:, 0] - zc[0]) * scale, cy - (q[:, 1] - zc[1]) * scale, q[:, 2]], 1)
    return (np.clip(img, 0, 1) ** (1 / 1.4) * 255).astype(np.uint8), np.isfinite(zbuf), project


def checks(name, parts, p, masks):
    """Mechanical humanoid checks. Returns list of (check, ok, detail)."""
    H = p["height"]; res = []
    bb = b.Compound([s for _, s, _ in parts]).bounding_box()
    by = {n: s for n, s, _ in parts}
    res.append(("stands on floor", abs(bb.min.Z) < 1e-3, f"min z {bb.min.Z:.2f}"))
    head = by["head"].bounding_box()
    headh = head.size.Z
    measured = (head.max.Z) / headh  # top of skull / head height (hat excluded)
    res.append(("head count", abs(measured - p["heads"]) / p["heads"] < 0.12,
                f"{measured:.2f} heads, wanted {p['heads']}"))
    symmetric = all(abs(v) == 0 for v in (p["arm_flex"][0] - p["arm_flex"][1], p["leg_stride"][0] - p["leg_stride"][1]))
    if symmetric:
        res.append(("left/right symmetry", abs(bb.min.X + bb.max.X) < H * 0.01,
                    f"x span {bb.min.X:.1f}..{bb.max.X:.1f}"))
    # Two of each limb on the correct side.
    for lim in ("hand", "foot", "eye", "ear"):
        L, Rr = by[f"{lim}1"].center(), by[f"{lim}-1"].center()
        res.append((f"{lim}s left+right", L.X > 0 > Rr.X, f"x {L.X:.1f} / {Rr.X:.1f}"))
    res.append(("head above shoulders", head.min.Z > by["upperarm1"].bounding_box().max.Z - headh * 0.3, ""))
    res.append(("face faces -Y", by["nose"].center().Y < by["head"].center().Y - head.size.Y * 0.3, ""))
    # Arm length: hanging fingertips reach mid-thigh on realistic bodies (~0.38 H).
    if p["heads"] >= 6:
        for i, sx in enumerate((1, -1)):
            if p["arm_flex"][i] < 10 and p["elbow"][i] <= 20:
                tip = by[f"hand{sx}"].bounding_box().min.Z / H
                res.append((f"fingertips mid-thigh ({sx})", 0.33 <= tip <= 0.44, f"{tip:.2f} H"))
    # Every part is attached: BFS over touching parts starting at the torso.
    names = list(by); bbs = {n: by[n].bounding_box() for n in names}
    seen, todo = {"waistcoat"}, ["waistcoat"]
    while todo:
        cur = todo.pop()
        for n in names:
            if n in seen:
                continue
            a, c = bbs[cur], bbs[n]
            amx, amn, cmx, cmn = tuple(a.max), tuple(a.min), tuple(c.max), tuple(c.min)
            if any(amx[k] < cmn[k] - 0.5 or cmx[k] < amn[k] - 0.5 for k in range(3)):
                continue
            if by[cur].distance_to(by[n]) < H * 0.004:
                seen.add(n); todo.append(n)
    loose = sorted(set(names) - seen)
    res.append(("all parts connected", not loose, ", ".join(loose)))
    # Silhouettes: a person is wider than deep from the front, and one blob.
    w = lambda m: np.ptp(np.where(m.any(0))[0])
    fw, sd = w(masks["front"]), w(masks["side"])
    res.append(("front wider than side", fw > sd * 1.05 or p["arm_flex"][1] > 30, f"{fw}px vs {sd}px"))
    return res


def svg(name, parts, H):
    comp = b.Compound([s for _, s, _ in parts])
    ex = b.ExportSVG(margin=5, line_weight=0.35)
    ex.add_layer("v", line_weight=0.35)
    for k, (az, el) in enumerate([(0, 0), (90, 0), (40, 15), (180, 0)]):
        a, e = math.radians(az), math.radians(el)
        org = (1000 * math.sin(a) * math.cos(e), -1000 * math.cos(a) * math.cos(e), H / 2 + 1000 * math.sin(e))
        vis, _hid = comp.project_to_viewport(org, (0, 0, 1), look_at=(0, 0, H / 2))
        ex.add_shape([edge.moved(b.Location((k * H * 0.75, 0, 0))) for edge in vis], layer="v")
    ex.write(OUT / f"{name}.svg")


def run(name):
    t0 = time.time()
    spec = kit.load(name)
    parts, p, _ = kit.build(spec)
    H = p["height"]
    name = name.replace(":", "_")
    # Tessellate before STL export: the STL mesher caches a much finer mesh on the shapes.
    tris, cols = tessellate(parts, H, spec.get("tess") or (0.002, 0.3))
    b.export_stl(b.Compound([s for _, s, _ in parts]), str(OUT / f"{name}.stl"))
    tiles, masks = [], {}
    for label, az, el in VIEWS:
        img, mask, _ = raster(tris, cols, camera(az, el), H)
        masks[label] = mask
        tiles.append((label, Image.fromarray(img)))
    sheet = Image.new("RGB", (SIZE * len(tiles), SIZE + 26), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    for i, (label, im) in enumerate(tiles):
        sheet.paste(im, (i * SIZE, 26))
        d.text((i * SIZE + 8, 6), f"{name}  {label}", fill=(0, 0, 0))
    sheet.save(OUT / f"{name}_views.png")
    tiles[1][1].save(OUT / f"{name}_hero.png")
    try:
        svg(name, parts, H)
        svg_ok = True
    except Exception as e:  # SVG is a bonus output; report rather than abort
        svg_ok = repr(e)
    res = checks(name, parts, p, masks)
    return dict(name=name, parts=len(parts), tris=len(tris), secs=round(time.time() - t0, 1),
                svg=svg_ok, checks=[(c, bool(ok), d) for c, ok, d in res])


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    names = sys.argv[1:] or sorted(f.stem for f in (Path(__file__).parent / "characters").glob("*.json"))
    with Pool(min(4, len(names))) as pool:
        results = pool.map(run, names)
    fails = 0
    for r in results:
        bad = [c for c in r["checks"] if not c[1]]
        fails += len(bad)
        print(f"{r['name']}: {r['parts']} parts, {r['tris']} tris, {r['secs']}s, svg={r['svg']}, "
              f"{len(r['checks']) - len(bad)}/{len(r['checks'])} checks ok")
        for c in bad:
            print("   FAIL", c[0], c[2])
    (OUT / "report.json").write_text(json.dumps(results, indent=1))
    # Contact sheet of the 3/4 views for all variants.
    names = [n.replace(":", "_") for n in names]
    heroes = [Image.open(OUT / f"{n}_hero.png") for n in names]
    grid = Image.new("RGB", (SIZE * 4, SIZE * ((len(heroes) + 3) // 4)), (255, 255, 255))
    for i, im in enumerate(heroes):
        grid.paste(im, ((i % 4) * SIZE, (i // 4) * SIZE))
        ImageDraw.Draw(grid).text(((i % 4) * SIZE + 8, (i // 4) * SIZE + 6), names[i], fill=(0, 0, 0))
    grid.save(OUT / "contact.png")
    sys.exit(1 if fails else 0)
