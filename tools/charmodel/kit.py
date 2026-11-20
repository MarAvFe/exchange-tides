"""Character kit: a parametric build123d body plus swappable props.

A character is a JSON file (characters/*.json):
  body        overrides of BODY (proportions, pose, style knobs)
  palette     colour per role, "#rrggbb" or [r, g, b] in 0..1
  props       one choice per slot: hat, hair, beard, coat, legwear
  accessories list of extras: belt, sash, cravat, epaulettes, earrings, spyglass

To add a new look, write a function and register it in PROPS / ACCESSORIES.
Props read the body's anchors (self.a) so they follow any proportion or pose.

Axes: Z up, character faces -Y, X is the character's left. Units: cm.
"""
import json
import math
from pathlib import Path

import build123d as b

HERE = Path(__file__).parent

BODY = dict(
    height=180.0,
    heads=7.5,          # total height / head height; the main stylisation knob
    shoulder=0.15,      # half shoulder width / body height (feet to chin); 0.15 ~ 46 cm on a 180 cm man
    hip=0.06,           # half hip spacing / body height
    depth=0.55,         # torso depth / torso width
    waist_k=0.60,       # torso half-widths as fractions of shoulder half-width;
    hip_k=0.62,         #   lower waist_k / raise hip_k for an hourglass build
    limb=1.0,           # limb thickness multiplier
    eye=1.0,            # eye size multiplier (cartoon styles go up)
    arm_abd=(12, 12),   # arm abduction in degrees, (left, right)
    arm_flex=(0, 0),    # forward raise of upper arm
    elbow=(10, 10),     # extra forward bend of forearm
    leg_stride=(0, 0),  # forward swing of each leg in degrees
    knee=(0, 0),        # extra backward bend of shin
    block=False,        # wooden-toy look: rounded boxes instead of ellipsoids
    coat_flare=1.25,
)

# Fallback colours; a character's palette overrides any of them.
PALETTE = dict(
    coat=(0.10, 0.15, 0.30), sleeve=None, vest=(0.92, 0.88, 0.78), legs=(0.92, 0.88, 0.78),
    boots=(0.12, 0.09, 0.08), skin=(0.94, 0.75, 0.60), hair=(0.86, 0.70, 0.40),
    hat=(0.08, 0.10, 0.18), trim=(0.85, 0.66, 0.22), cuff=None, dark=(0.06, 0.05, 0.05),
    belt=(0.35, 0.22, 0.12), cravat=(0.96, 0.96, 0.94), accent=(0.60, 0.12, 0.10),
    brass=(0.70, 0.55, 0.25),
)


def color(v):
    if isinstance(v, str):
        v = v.lstrip("#")
        return tuple(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return tuple(v)


class Builder:
    def __init__(self, p, palette):
        self.p = p
        self.c = {k: color(v) for k, v in palette.items() if v is not None}
        self.c.setdefault("sleeve", self.c["coat"])
        self.c.setdefault("cuff", self.c["trim"])
        self.parts = []
        self.a = {}   # anchors shared with props

    # ---- primitive helpers -------------------------------------------------
    def add(self, name, shape, role):
        self.parts.append((name, shape, self.c[role]))
        return shape

    def ell(self, c, rx, ry, rz):
        if self.p["block"]:
            r = min(rx, ry, rz) * 0.45
            s = b.Box(2 * rx, 2 * ry, 2 * rz)
            s = b.fillet(s.edges(), radius=r)
        else:
            s = b.scale(b.Sphere(1), by=(rx, ry, rz))
        return s.moved(b.Location(c))

    def limb(self, p0, p1, r0, r1, caps=True):
        p0, p1 = b.Vector(*p0), b.Vector(*p1)
        d = p1 - p0
        L = d.length
        plane = b.Plane(origin=p0, z_dir=d.normalized())
        if self.p["block"]:
            w = (r0 + r1)
            s = b.Box(w, w, L, align=(b.Align.CENTER, b.Align.CENTER, b.Align.MIN))
            s = b.fillet(s.edges().filter_by(b.Axis.Z), radius=w * 0.3)
            s = plane.location * s
        else:
            s = (b.Solid.make_cylinder(r0, L, plane) if abs(r0 - r1) < 1e-6
                 else b.Solid.make_cone(r0, r1, L, plane))
            if caps:
                s = s + b.Sphere(r0).moved(b.Location(p0)) + b.Sphere(r1).moved(b.Location(p1))
        return s

    def ring(self, z, rx, ry):
        if self.p["block"]:
            return b.Plane.XY.offset(z) * b.RectangleRounded(2 * rx, 2 * ry, min(rx, ry) * 0.5)
        return b.Plane.XY.offset(z) * b.Ellipse(rx, ry)

    def front_y(self, x, zz):
        """Approximate front surface of the torso at (x, z), for things stuck onto it."""
        a = self.a
        t = (zz - a["z"]["waist"]) / (a["z"]["chest"] - a["z"]["waist"])
        rx = a["sw"] * (a["secs"][1][1] / a["sw"] + (a["secs"][2][1] - a["secs"][1][1]) / a["sw"] * t)
        ry = rx * a["dep"] * 1.25
        return -ry * math.sqrt(max(0.0, 1 - (x / rx) ** 2))

    # ---- the body ------------------------------------------------------------
    def body(self):
        p, a = self.p, self.a
        H = p["height"]
        hh = H / p["heads"]
        B = H - hh
        z = dict(ankle=0.06 * B, knee=0.31 * B, crotch=0.53 * B, waist=0.68 * B,
                 chest=0.83 * B, shoulder=0.94 * B, chin=B)
        sw = max(p["shoulder"] * B, hh * 0.55)   # chibi bodies would otherwise be narrower than the head
        dep = p["depth"]
        lt = p["limb"] * B * 0.034
        secs = [(z["crotch"], sw * p["hip_k"]), (z["waist"], sw * p["waist_k"]), (z["chest"], sw * 0.80),
                (z["shoulder"], sw * 0.86)]
        a.update(H=H, hh=hh, B=B, z=z, sw=sw, dep=dep, lt=lt, secs=secs)

        # Shirt / waistcoat layer; it stops below the shoulder line so a coat can cover it without z-fighting.
        self.add("waistcoat", b.loft([self.ring(zz, rx * 0.9, rx * dep * 1.2) for zz, rx in secs[:3]]), "vest")

        nr = hh * 0.17
        a["nr"] = nr
        self.add("neck", self.limb((0, 0, z["shoulder"] - hh * 0.1), (0, 0, z["chin"] + hh * 0.2), nr, nr * 0.95, caps=False), "skin")

        # Adult ratios: upper arm ~0.19 H, forearm ~0.15 H, hand ~0.11 H, so fingertips reach mid-thigh (~0.38 H).
        # Expressed per body height B so stylised head counts keep arms proportional to the body.
        ua, fa = 0.215 * B, 0.17 * B
        a["arms"] = {}
        for i, sx in enumerate((1, -1)):
            S = b.Vector(sx * sw * 0.88, 0, z["shoulder"] - lt * 0.6)
            ab = math.radians(p["arm_abd"][i]); f = math.radians(p["arm_flex"][i])
            d1 = b.Vector(sx * math.sin(ab) * math.cos(f), -math.sin(f), -math.cos(ab) * math.cos(f))
            E = S + d1 * ua
            f2 = f + math.radians(p["elbow"][i])
            d2 = b.Vector(sx * math.sin(ab) * math.cos(f2), -math.sin(f2), -math.cos(ab) * math.cos(f2))
            W = E + d2 * fa
            self.add(f"upperarm{sx}", self.limb(S, E, lt * 1.15, lt * 0.95), "sleeve")
            self.add(f"forearm{sx}", self.limb(E, W, lt * 0.95, lt * 0.8), "sleeve")
            hand_c = W + d2 * (lt * 1.65)
            self.add(f"hand{sx}", self.ell(tuple(hand_c), lt * 0.8, lt * 0.5, lt * 1.75), "skin")
            a["arms"][sx] = dict(S=S, E=E, W=W, d2=d2, hand=hand_c, fa=fa)

        hw = p["hip"] * B
        a["legs"] = {}
        for i, sx in enumerate((1, -1)):
            Hp = b.Vector(sx * hw, 0, z["crotch"] + lt)
            st = math.radians(p["leg_stride"][i])
            d1 = b.Vector(sx * 0.03, -math.sin(st), -math.cos(st))
            K = Hp + d1.normalized() * (Hp.Z - z["knee"]) * (1 / math.cos(st))
            st2 = st - math.radians(p["knee"][i])
            d2 = b.Vector(0, -math.sin(st2), -math.cos(st2))
            A = K + d2 * (z["knee"] - z["ankle"])
            self.add(f"thigh{sx}", self.limb(Hp, K, lt * 1.45, lt * 1.05), "legs")
            a["legs"][sx] = dict(Hp=Hp, K=K, A=A, d2=d2)

        hz = z["chin"] + hh * 0.5
        rx, ry, rz = hh * 0.36, hh * 0.42, hh * 0.5
        a.update(hz=hz, rx=rx, ry=ry, rz=rz)
        self.add("head", self.ell((0, 0, hz), rx, ry, rz), "skin")
        self.add("jaw", self.ell((0, -ry * 0.25, hz - rz * 0.45), rx * 0.75, ry * 0.7, rz * 0.45), "skin")
        self.add("nose", self.ell((0, -ry * 0.98, hz - rz * 0.12), rx * 0.13, ry * 0.18, rz * 0.2), "skin")
        er = hh * 0.045 * p["eye"]
        a["eyes"], a["ears"] = {}, {}
        for sx in (-1, 1):
            ex = sx * rx * 0.42
            ey = -ry * math.sqrt(max(0.0, 1 - (ex / rx) ** 2)) * 0.97
            self.add(f"eye{sx}", self.ell((ex, ey, hz + rz * 0.05), er, er * 0.7, er * 1.15), "dark")
            self.add(f"ear{sx}", self.ell((sx * rx * 0.97, ry * 0.05, hz - rz * 0.05), rx * 0.12, ry * 0.2, rz * 0.24), "skin")
            a["eyes"][sx] = b.Vector(ex, ey, hz + rz * 0.05)
            a["ears"][sx] = b.Vector(sx * rx * 0.97, ry * 0.05, hz - rz * 0.05)
        a["nose"] = b.Vector(0, -ry * 0.98, hz - rz * 0.12)

    def finish(self):
        # Rest the lowest point on the floor (strided legs lift the ankles).
        zmin = min(s.bounding_box().min.Z for _, s, _ in self.parts)
        self.parts = [(n, s.moved(b.Location((0, 0, -zmin))), c) for n, s, c in self.parts]
        self.a["floor_shift"] = -zmin
        return self.parts


# ---- props: coats -------------------------------------------------------------

def _torso_shell(k, open_w):
    a, p = k.a, k.p
    z, sw, dep, secs = a["z"], a["sw"], a["dep"], a["secs"]
    coat = b.loft([k.ring(zz, rx, rx * dep * 1.25) for zz, rx in secs])
    open_front = b.Box(sw * open_w, sw, z["shoulder"] - z["waist"] + 1,
                       align=(b.Align.CENTER, b.Align.MAX, b.Align.MIN)).moved(
        b.Location((0, -secs[2][1] * dep * 0.55, z["waist"] - 1)))
    return coat - open_front


def _skirt(k, bottom, flare):
    a = k.a
    z, sw, dep = a["z"], a["sw"], a["dep"]
    skirt = b.loft([k.ring(z["waist"], sw * 0.63, sw * 0.63 * dep * 1.3),
                    k.ring(z["crotch"], sw * 0.66 * flare * 0.9, sw * 0.66 * dep * 1.4 * flare),
                    k.ring(bottom, sw * 0.68 * flare, sw * 0.70 * dep * 1.5 * flare)])
    shell = b.loft([k.ring(z["waist"] + 0.01, sw * 0.58, sw * 0.58 * dep * 1.2),
                    k.ring(z["crotch"], sw * 0.62 * flare * 0.9, sw * 0.62 * dep * 1.3 * flare),
                    k.ring(bottom - 0.01, sw * 0.64 * flare, sw * 0.65 * dep * 1.4 * flare)])
    slit = b.Box(sw * 0.7, sw * 2, z["waist"] - bottom + 2,
                 align=(b.Align.CENTER, b.Align.MAX, b.Align.MIN)).moved(b.Location((0, 0, bottom - 1)))
    # Solid, not hollow: a thin shell let the thighs poke through as specks.
    # Only the slit's front half is cut, so legs show there against the coat's lining.
    del shell
    return skirt - slit


def _cuffs(k):
    lt = k.a["lt"]
    for sx, arm in k.a["arms"].items():
        W, d2 = arm["W"], arm["d2"]
        k.add(f"cuff{sx}", k.limb(W - d2 * (arm["fa"] * 0.16), W, lt * 1.05, lt * 1.1, caps=False), "cuff")


def _buttons(k, n=4):
    a = k.a
    z, sw, B = a["z"], a["sw"], a["B"]
    for i in range(n):
        zz = z["waist"] + (z["chest"] - z["waist"]) * (0.15 + i * 0.27)
        t = (zz - z["waist"]) / (z["chest"] - z["waist"])
        rx = sw * (0.60 + 0.20 * t)
        ry = rx * a["dep"] * 1.25
        for sx in (-1, 1):
            x = sx * sw * 0.36
            y = -ry * math.sqrt(max(0.0, 1 - (x / rx) ** 2))
            k.add(f"button{i}{sx}", b.Sphere(B * 0.009).moved(b.Location((x, y, zz))), "trim")


def coat_frock(k):
    """Knee-length naval frock coat, double row of buttons, contrasting cuffs."""
    z = k.a["z"]
    k.add("coat_torso", _torso_shell(k, 0.55), "coat")
    _cuffs(k)
    _buttons(k)
    k.add("coat_skirt", _skirt(k, z["knee"] + (z["crotch"] - z["knee"]) * 0.2, k.p["coat_flare"]), "coat")


def coat_long(k):
    """Mid-shin travelling coat, no buttons, contrasting lapel strips."""
    a = k.a
    z, sw, B = a["z"], a["sw"], a["B"]
    k.add("coat_torso", _torso_shell(k, 0.62), "coat")
    _cuffs(k)
    k.add("coat_skirt", _skirt(k, z["knee"] - (z["knee"] - z["ankle"]) * 0.35, k.p["coat_flare"]), "coat")
    for sx in (-1, 1):
        x0, x1 = sx * sw * 0.33, sx * sw * 0.31
        top = b.Vector(x0, k.front_y(x0, z["shoulder"] - B * 0.02), z["shoulder"] - B * 0.02)
        bot = b.Vector(x1, k.front_y(x1, z["waist"]), z["waist"])
        k.add(f"lapel{sx}", k.limb(top, bot, B * 0.018, B * 0.015), "cuff")


def coat_jacket(k):
    """Hip-length open jacket: no skirt, wide front opening shows the shirt."""
    k.add("coat_torso", _torso_shell(k, 0.75), "coat")
    _cuffs(k)


# ---- props: hats, hair, beards, legwear --------------------------------------

def hat_tricorne(k):
    a = k.a
    hh, hz, rx, ry, rz = a["hh"], a["hz"], a["rx"], a["ry"], a["rz"]
    top = hz + rz * 0.55
    R = hh * 0.95
    tri = b.RegularPolygon(R, 3, rotation=-90)        # one corner points forward (-Y)
    tri = b.fillet(tri.vertices(), radius=R * 0.28)
    brim = b.Plane.XY.offset(top) * tri
    k.add("hat_brim", b.extrude(brim, amount=hh * 0.03), "hat")
    wall = b.extrude(brim, amount=hh * 0.2) - b.extrude(b.Plane.XY.offset(top) * b.offset(tri, amount=-hh * 0.05), amount=hh * 0.3)
    k.add("hat_wall", wall, "hat")
    k.add("hat_trim", b.extrude(b.Plane.XY.offset(top + hh * 0.2) * tri, amount=hh * 0.02)
          - b.extrude(b.Plane.XY.offset(top + hh * 0.19) * b.offset(tri, amount=-hh * 0.035), amount=hh * 0.05), "trim")
    crown = k.ell((0, R * 0.05, top), rx * 1.05, ry * 0.97, hh * 0.42)
    crown = crown - b.Box(4 * R, 4 * R, 4 * R, align=(b.Align.CENTER, b.Align.CENTER, b.Align.MAX)).moved(b.Location((0, 0, top)))
    k.add("hat_crown", crown, "hat")
    # Front corner of a 0.28R-filleted triangle sits at 0.72R from the centre.
    k.add("cockade", k.ell((0, -R * 0.70, top + hh * 0.11), hh * 0.08, hh * 0.04, hh * 0.08), "trim")


def hat_headwrap(k):
    """Cloth wrap over the whole skull, cut above the brow, knotted at the back."""
    a = k.a
    hh, hz, rx, ry, rz = a["hh"], a["hz"], a["rx"], a["ry"], a["rz"]
    wrap = k.ell((0, ry * 0.1, hz + rz * 0.3), rx * 1.18, ry * 1.12, rz * 0.85)
    brow = b.Box(4 * rx, 4 * ry, 4 * rz, align=(b.Align.CENTER, b.Align.MAX, b.Align.MAX)).moved(
        b.Location((0, -ry * 0.2, hz + rz * 0.18)))
    k.add("hat_wrap", wrap - brow, "hat")
    k.add("hat_fold", k.ell((rx * 0.25, -ry * 0.55, hz + rz * 0.55), rx * 0.55, ry * 0.45, rz * 0.3), "hat")
    knot = b.Vector(0, ry * 1.12, hz + rz * 0.25)
    k.add("hat_knot", k.ell(tuple(knot), rx * 0.3, ry * 0.2, rz * 0.25), "hat")
    k.add("hat_tail", k.limb(knot, knot + b.Vector(rx * 0.15, ry * 0.15, -hh * 0.6), hh * 0.08, hh * 0.05), "hat")


def hat_none(k):
    pass


def _hair_cap(k):
    a = k.a
    k.add("hair", k.ell((0, a["ry"] * 0.22, a["hz"] + a["rz"] * 0.12), a["rx"] * 1.08, a["ry"] * 0.95, a["rz"] * 0.92), "hair")


def hair_queue(k):
    """Hair tied back in a queue with a dark ribbon (18th-century naval)."""
    a = k.a
    hh, hz, ry, rz = a["hh"], a["hz"], a["ry"], a["rz"]
    _hair_cap(k)
    q0 = b.Vector(0, ry * 0.95, hz - rz * 0.1)
    q1 = b.Vector(0, ry * 0.9, a["z"]["chin"] - hh * 0.25)
    k.add("queue", k.limb(q0, q1, hh * 0.07, hh * 0.05), "hair")
    k.add("ribbon", k.limb(q0 + (q1 - q0) * 0.15, q0 + (q1 - q0) * 0.35, hh * 0.085, hh * 0.085, caps=False), "dark")


def hair_long(k):
    """Long loose hair: a mass down the back plus locks behind the ears."""
    a = k.a
    hz, rx, ry, rz = a["hz"], a["rx"], a["ry"], a["rz"]
    _hair_cap(k)
    k.add("hair_back", k.ell((0, ry * 0.5, hz - rz * 0.6), rx * 1.15, ry * 0.6, rz * 1.4), "hair")
    for sx in (-1, 1):
        k.add(f"hair_lock{sx}", k.ell((sx * rx * 1.05, ry * 0.45, hz - rz * 0.5), rx * 0.28, ry * 0.45, rz * 1.1), "hair")


def hair_none(k):
    pass


def beard_full(k):
    a = k.a
    hz, rx, ry, rz = a["hz"], a["rx"], a["ry"], a["rz"]
    beard = k.ell((0, -ry * 0.3, hz - rz * 0.6), rx * 0.85, ry * 0.75, rz * 0.5)
    beard = beard - b.Box(4 * rx, 4 * ry, 4 * rz, align=(b.Align.CENTER, b.Align.CENTER, b.Align.MIN)).moved(
        b.Location((0, 0, hz - rz * 0.3)))
    k.add("beard", beard, "hair")
    k.add("moustache", k.ell((0, -ry * 0.92, hz - rz * 0.3), rx * 0.38, ry * 0.14, rz * 0.09), "hair")


def beard_none(k):
    pass


def legwear_tall_boots(k):
    a = k.a
    lt, z, B = a["lt"], a["z"], a["B"]
    for sx, leg in a["legs"].items():
        K, A, d2 = leg["K"], leg["A"], leg["d2"]
        k.add(f"boot{sx}", k.limb(K + d2 * (-lt * 0.4), A, lt * 1.2, lt * 0.9), "boots")
        k.add(f"bootcuff{sx}", k.limb(K + d2 * (-lt * 0.6), K + d2 * (lt * 0.9), lt * 1.35, lt * 1.3, caps=False), "boots")
        fl = B * 0.075
        k.add(f"foot{sx}", k.ell((A.X, A.Y - fl * 0.45, A.Z - z["ankle"] * 0.45), lt * 1.0, fl, z["ankle"] * 0.6), "boots")


# ---- accessories ----------------------------------------------------------------

def acc_belt(k, role="belt", height=0.03):
    a = k.a
    z, sw, B, dep = a["z"], a["sw"], a["B"], a["dep"]
    w = sw * max(0.62, a["secs"][1][1] / sw + 0.02)
    k.add("belt", b.extrude(k.ring(z["waist"] - B * 0.012, w, w * dep * 1.27), amount=B * height), role)
    if role == "belt":
        k.add("buckle", b.Box(B * 0.04, B * 0.01, B * 0.034).moved(
            b.Location((0, -w * dep * 1.27, z["waist"] + B * 0.003))), "trim")


def acc_sash(k):
    acc_belt(k, role="accent", height=0.055)


def acc_cravat(k):
    a = k.a
    nr, z, hh = a["nr"], a["z"], a["hh"]
    k.add("cravat", k.ell((0, -nr * 0.9, z["shoulder"] - hh * 0.02), nr * 1.15, nr * 0.7, hh * 0.22), "cravat")


def acc_epaulettes(k):
    a = k.a
    for sx in (-1, 1):
        k.add(f"epaulette{sx}", k.ell((sx * a["sw"] * 0.86, 0, a["z"]["shoulder"] + a["B"] * 0.01),
                                      a["sw"] * 0.22, a["sw"] * 0.20, a["B"] * 0.022), "trim")


def acc_earrings(k):
    a = k.a
    for sx in (-1, 1):
        k.add(f"earring{sx}", b.Sphere(a["hh"] * 0.05).moved(
            b.Location((sx * a["rx"] * 0.97, 0, a["hz"] - a["rz"] * 0.38))), "trim")


def acc_spyglass(k):
    arm, lt = k.a["arms"][-1], k.a["lt"]
    hand_c, d2 = arm["hand"], arm["d2"]
    g0 = hand_c + b.Vector(0, lt * 2.5, 0)
    g1 = hand_c + b.Vector(0, -lt * 6, 0) + d2 * (-lt * 0.5)
    k.add("spyglass", k.limb(g0, g1, lt * 0.35, lt * 0.5, caps=False), "brass")


PROPS = {
    "coat": {"frock": coat_frock, "long": coat_long, "jacket": coat_jacket},
    "hat": {"tricorne": hat_tricorne, "headwrap": hat_headwrap, "none": hat_none},
    "hair": {"queue": hair_queue, "long": hair_long, "none": hair_none},
    "beard": {"full": beard_full, "none": beard_none},
    "legwear": {"tall_boots": legwear_tall_boots},
}
ACCESSORIES = {"belt": acc_belt, "sash": acc_sash, "cravat": acc_cravat, "epaulettes": acc_epaulettes,
               "earrings": acc_earrings, "spyglass": acc_spyglass}
DEFAULT_PROPS = {"coat": "frock", "hat": "none", "hair": "none", "beard": "none", "legwear": "tall_boots"}


def load(name):
    """'wren' or 'wren:2_chibi' (character plus a style variant from variants.json)."""
    char, _, variant = name.partition(":")
    spec = json.loads((HERE / "characters" / f"{char}.json").read_text())
    if variant:
        v = json.loads((HERE / "variants.json").read_text())[variant]
        spec["body"] = {**spec.get("body", {}), **v.get("body", {})}
        spec["accessories"] = spec.get("accessories", []) + v.get("add_accessories", [])
        spec["tess"] = v.get("tess")
    return spec


def build(spec):
    p = {**BODY, **spec.get("body", {})}
    k = Builder(p, {**PALETTE, **spec.get("palette", {})})
    k.body()
    props = {**DEFAULT_PROPS, **spec.get("props", {})}
    for slot in ("coat", "legwear", "beard", "hair", "hat"):
        PROPS[slot][props[slot]](k)
    for acc in spec.get("accessories", []):
        ACCESSORIES[acc](k)
    return k.finish(), p, k.a
