# staff_uniforms.py — Blender 5.x, runs on Charecters.blend (6 rigged Staff_STAFF_00x).
# Fixes cap / apron / hands / glasses and gives each role its own uniform with ID marks
# (shirt colour, cap or hairnet, apron, armband colour, back number, blue gloves).
# Also makes violator copies (no hairnet / no gloves / no uniform) for agent scenarios.
import bpy, bmesh, math, os
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

# Unity folder found relative to this .blend (repo: ../unity/..., Desktop: ../../Cafe_Unity_Sim/...), or $CAFE_UNITY_ASSETS
_HERE = os.path.dirname(bpy.data.filepath) or os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("CAFE_UNITY_ASSETS") or next((p for p in (os.path.normpath(os.path.join(_HERE, r)) for r in (
    "../unity/Cafe_Unity_Sim/Assets/Unity_Assets", "../../Cafe_Unity_Sim/Cafe_Unity_Sim/Assets/Unity_Assets")) if os.path.isdir(p)),
    os.path.join(_HERE, "unity_export"))

def mat(name, hexcol, rough=0.6):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    h = hexcol.lstrip('#'); c = [int(h[i:i+2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    m.diffuse_color = (*c, 1); m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    if b: b.inputs["Base Color"].default_value = (*c, 1); b.inputs["Roughness"].default_value = rough
    return m

M = dict(
    cash_shirt=mat("U_Cashier_Shirt", "#7a1f2b"), cash_cap=mat("U_Cashier_Cap", "#7a1f2b"),
    hall_shirt=mat("U_Hall_Shirt", "#1f2a44"), hall_cap=mat("U_Hall_Cap", "#1f2a44"),
    kit_shirt=mat("U_Kitchen_Jacket", "#f2f2f2"), kit_apron=mat("U_Kitchen_Apron", "#8a8f96"),
    apron_black=mat("U_Apron_Black", "#1c1c1c"), apron_beige=mat("U_Apron_Beige", "#c8a46a"),
    brim=mat("U_Brim_Black", "#141414"), hairnet=mat("U_Hairnet", "#8fd3f4", 0.8),
    hairnet_band=mat("U_Hairnet_Band", "#3f8fc0"), glove=mat("U_Glove_Nitrile", "#2f6fd6", 0.35),
    white=mat("U_Mark_White", "#ffffff"), black=mat("U_Mark_Black", "#101010"),
    band_y=mat("U_Band_Yellow", "#f2c230"), band_r=mat("U_Band_Red", "#d63a3a"),
    band_g=mat("U_Band_Green", "#2fa84f"), band_o=mat("U_Band_Orange", "#f07c1e"),
    band_p=mat("U_Band_Purple", "#8e44ad"), band_gold=mat("U_Band_Gold", "#d4af37"),
)

# role table: file -> uniform spec
SPECS = {
    "Staff_STAFF_001": dict(role="cashier", text="C",  icon="cup",       band="band_gold"),
    "Staff_STAFF_002": dict(role="hall",    text="1",  icon="bean",      band="band_y"),
    "Staff_STAFF_003": dict(role="hall",    text="2",  icon="donut",     band="band_r"),
    "Staff_STAFF_006": dict(role="hall",    text="3",  icon="cupcake",   band="band_g"),
    "Staff_STAFF_004": dict(role="kitchen", text="K1", icon="croissant", band="band_o"),
    "Staff_STAFF_005": dict(role="kitchen", text="K2", icon="cookie",    band="band_p"),
}
VIOL = {  # new copy name: (source, what is missing)
    "Staff_VIOL_K1_NoHairnet": ("Staff_STAFF_004", {"hairnet"}),
    "Staff_VIOL_K2_NoGloves":  ("Staff_STAFF_005", {"gloves"}),
    "Staff_VIOL_H1_NoGloves":  ("Staff_STAFF_002", {"gloves"}),
    "Staff_VIOL_H2_NoUniform": ("Staff_STAFF_003", {"uniform"}),
}

def islands(bm):
    seen = set(); out = []
    for f0 in bm.faces:
        if f0.index in seen: continue
        st = [f0]; fs = []; seen.add(f0.index)
        while st:
            f = st.pop(); fs.append(f)
            for e in f.edges:
                for g in e.link_faces:
                    if g.index not in seen: seen.add(g.index); st.append(g)
        vs = list({v for f in fs for v in f.verts})
        lo = Vector((min(v.co.x for v in vs), min(v.co.y for v in vs), min(v.co.z for v in vs)))
        hi = Vector((max(v.co.x for v in vs), max(v.co.y for v in vs), max(v.co.z for v in vs)))
        out.append(dict(faces=fs, verts=vs, lo=lo, hi=hi, n=len(fs), mi=fs[0].material_index))
    return out

def classify(o, bm):
    mats = [m.name for m in o.data.materials]
    P = islands(bm)
    cnt = {}
    for p in P: cnt[p["mi"]] = cnt.get(p["mi"], 0) + p["n"]
    # skin = material with 5 x 200-face islands (head, 2 forearms, 2 hands)
    by = {}
    for p in P: by.setdefault(p["mi"], []).append(p)
    skin_mi = max(by, key=lambda k: sum(1 for p in by[k] if p["n"] == 200 and p["hi"].z > 0.55))
    sk = sorted(by[skin_mi], key=lambda p: p["hi"].z)
    head = sk[-1]; hands = sk[:2]; fore = sk[2:4]
    hc = (head["lo"] + head["hi"]) / 2; hr = (head["hi"].x - head["lo"].x) / 2
    C = dict(head=head, hands=hands, fore=fore, skin_mi=skin_mi, hc=hc, hr=hr,
             cap=[], cap_extra=[], straps=[], apron=[], junk=[], glasses=[], hair=[], torso=None, sleeves=[])
    shirt_mi = None
    for p in P:
        if p is head or p in hands or p in fore: continue
        c = (p["lo"] + p["hi"]) / 2; nm = mats[p["mi"]]
        if nm == "M_333333": C["glasses"].append(p); continue
        if nm == "M_222222" and p["lo"].z > 1.0: continue          # eyes
        if p["hi"].z < 0.6: continue                                 # legs/shoes
        if nm == "M_256448": C["cap_extra"].append(p); continue      # brim
        if p["n"] == 6 and nm == "M_3a2f28": C["straps"].append(p); continue
        if p["n"] == 200 and nm == "M_3a2f28": C["apron"].append(p); continue
        if nm == "M_2f7d5a":
            if p["lo"].z > head["lo"].z: C["cap"].append(p)
            elif abs(c.x) < 0.05: C["torso"] = p
            else: C["sleeves"].append(p)
            continue
        if p["n"] <= 22 and p["lo"].z > hc.z: C["cap_extra"].append(p); continue   # cap button
        if c.z < hc.z - 0.05 and abs(c.x) < 0.08 and p["hi"].z < head["lo"].z: C["junk"].append(p); continue
        if p["hi"].z < head["lo"].z: continue                         # thighs etc.
        C["hair"].append(p)
    return C

def bvh_of(islist):
    vs = []; fs = []; idx = {}
    for p in islist:
        for f in p["faces"]:
            ids = []
            for v in f.verts:
                if v.index not in idx: idx[v.index] = len(vs); vs.append(v.co.copy())
                ids.append(idx[v.index])
            fs.append(ids)
    return BVHTree.FromPolygons(vs, fs)

class Adder:
    """collects new geometry, then appends it to the mesh with weights copied from nearest old vertex"""
    def __init__(s, o): s.o = o; s.v = []; s.f = []; s.m = []; s.g = []; s.grp = None; s.sm = []; s.smooth = False
    def mi(s, m):
        mats = s.o.data.materials
        if m.name not in [x.name for x in mats]: mats.append(m)
        return [x.name for x in mats].index(m.name)
    def add(s, verts, faces, m):
        b = len(s.v); s.v += verts; s.g += [s.grp] * len(verts); k = s.mi(m)
        for f in faces: s.f.append([b + i for i in f]); s.m.append(k); s.sm.append(s.smooth)

def grid_surface(A, bvh, xs, zs, front, off, m, hang=True, thick=0.004):
    """shell that follows the body surface: front=-1 casts from -Y (front), +1 from back"""
    rows = []
    for x in xs:
        col = []; last = None
        for z in reversed(zs):  # top -> bottom
            org = Vector((x, front * 1.0, z)); d = Vector((0, -front, 0))
            h = bvh.ray_cast(org, d, 2.0)
            y = None
            if h[0] is not None: y = h[0].y + front * off
            if y is None or (hang and last is not None and front * y < front * last):
                y = last if last is not None else front * 0.12
            col.append(y); last = y
        rows.append(list(reversed(col)))
    nx, nz = len(xs), len(zs)
    V = []
    for layer in (0, 1):
        for i, x in enumerate(xs):
            for j, z in enumerate(zs):
                V.append(Vector((x, rows[i][j] - front * thick * layer, z)))
    F = []
    def vid(l, i, j): return l * nx * nz + i * nz + j
    for i in range(nx - 1):
        for j in range(nz - 1):
            q = [vid(0, i, j), vid(0, i + 1, j), vid(0, i + 1, j + 1), vid(0, i, j + 1)]
            if front > 0: q.reverse()
            F.append(q); F.append([q2 + nx * nz for q2 in reversed(q)])
    for i in range(nx - 1):      # top & bottom rims
        for j in (0, nz - 1):
            F.append([vid(0, i, j), vid(0, i + 1, j), vid(1, i + 1, j), vid(1, i, j)])
    for j in range(nz - 1):      # side rims
        for i in (0, nx - 1):
            F.append([vid(0, i, j), vid(0, i, j + 1), vid(1, i, j + 1), vid(1, i, j)])
    A.add(V, F, m)
    front_faces = [f for f in F[:2 * (nx - 1) * (nz - 1):2]]
    return BVHTree.FromPolygons(V, front_faces)

def ring(A, c, rx, ry, z0, z1, m, seg=16):
    V = []; F = []
    for z in (z0, z1):
        for k in range(seg):
            a = 2 * math.pi * k / seg; V.append(Vector((c.x + rx * math.cos(a), c.y + ry * math.sin(a), z)))
    for k in range(seg):
        n = (k + 1) % seg; F.append([k, n, seg + n, seg + k])
    A.add(V, F, m)

def ellipsoid_cap(A, c, ax, ay, az, zcut, m, seg=24, rings=10):
    V = []; F = []
    t0 = math.acos(max(-1, min(1, (zcut - c.z) / az)))
    for r in range(rings + 1):
        t = t0 * r / rings
        for k in range(seg):
            a = 2 * math.pi * k / seg
            V.append(Vector((c.x + ax * math.sin(t) * math.cos(a), c.y + ay * math.sin(t) * math.sin(a), c.z + az * math.cos(t))))
    for r in range(rings):
        for k in range(seg):
            n = (k + 1) % seg; F.append([r * seg + k, (r + 1) * seg + k, (r + 1) * seg + n, r * seg + n])
    A.add(V, F, m)
    return V

def text_mesh(s, size):
    cu = bpy.data.curves.new("tmp_txt", 'FONT'); cu.body = s; cu.size = size; cu.align_x = 'CENTER'; cu.align_y = 'CENTER'
    ob = bpy.data.objects.new("tmp_txt", cu); bpy.context.scene.collection.objects.link(ob)
    dg = bpy.context.evaluated_depsgraph_get(); me = ob.evaluated_get(dg).to_mesh()
    V = [v.co.copy() for v in me.vertices]; F = [list(p.vertices) for p in me.polygons]
    ob.evaluated_get(dg).to_mesh_clear(); bpy.data.objects.remove(ob); bpy.data.curves.remove(cu)
    return V, F

def back_text(A, bvh, s, cx, cz, size, m, side=+1):
    V, F = text_mesh(s, size); out = []
    for v in V:
        x = cx + v.x * (-1 if side > 0 else 1); z = cz + v.y
        h = bvh.ray_cast(Vector((x, side * 1.0, z)), Vector((0, -side, 0)), 2.0)
        y = (h[0].y if h[0] else side * 0.1) + side * 0.006
        out.append(Vector((x, y, z)))
    A.add(out, F, m)


# ---------------------------------------------------------------- cafe icons (flat, projected on the clothes)
IC = dict(
    badge_cream=mat("I_Badge_Cream", "#f4ead5"), badge_gold=mat("I_Badge_Gold", "#d4af37"), badge_dark=mat("I_Badge_Dark", "#2b2b2b"), badge_brown=mat("I_Badge_Brown", "#3b2314"),
    white=mat("I_White", "#ffffff"), coffee=mat("I_Coffee", "#6b3e1f"), crema=mat("I_Crema", "#e9c99a"),
    dough=mat("I_Dough", "#d49a5a"), pink=mat("I_Pink", "#ef6fa3"), blue=mat("I_Blue", "#3a8fd6"), blue_d=mat("I_BlueDark", "#2a6aa6"),
    cream=mat("I_Frosting", "#f7b6cf"), red=mat("I_Red", "#d62e2e"), gold=mat("I_Golden", "#e3a23b"), gold_d=mat("I_GoldenDark", "#b8741f"),
    cookie=mat("I_Cookie", "#c98a4b"), choc=mat("I_Choc", "#3b2314"), yellow=mat("I_Yellow", "#f2d13a"), green=mat("I_Green", "#3cb371"),
    grey=mat("I_Grey", "#bfbfbf"),
)

def _circle(cx, cy, r, n=18): return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]
def _ellipse(cx, cy, rx, ry, rot=0.0, n=18):
    c, s_ = math.cos(rot), math.sin(rot); out = []
    for k in range(n):
        a = 2 * math.pi * k / n; x, y = rx * math.cos(a), ry * math.sin(a)
        out.append((cx + x * c - y * s_, cy + x * s_ + y * c))
    return out
def _fan(pts):
    cx = sum(p[0] for p in pts) / len(pts); cy = sum(p[1] for p in pts) / len(pts)
    return [((cx, cy), pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
def _arc(cx, cy, r0f, r1f, a0, a1, n=16):
    """strip between radius r0f(t) and r1f(t), t in [0,1], angle a0->a1 (CCW)"""
    tris = []
    for k in range(n):
        t0, t1 = k / n, (k + 1) / n
        A0 = a0 + (a1 - a0) * t0; A1 = a0 + (a1 - a0) * t1
        i0 = (cx + r0f(t0) * math.cos(A0), cy + r0f(t0) * math.sin(A0)); o0 = (cx + r1f(t0) * math.cos(A0), cy + r1f(t0) * math.sin(A0))
        i1 = (cx + r0f(t1) * math.cos(A1), cy + r0f(t1) * math.sin(A1)); o1 = (cx + r1f(t1) * math.cos(A1), cy + r1f(t1) * math.sin(A1))
        tris += [(i0, o0, o1), (i0, o1, i1)]
    return tris

def icon_shapes(name):
    """list of (material key, triangles, layer). units: badge radius 0.62"""
    L = []
    if name == "cup":
        L.append(("badge_gold", _fan(_circle(0, 0, 0.62, 24)), 0))
        L.append(("white", _fan(_ellipse(0, -0.40, 0.46, 0.07)), 1))
        L.append(("white", _fan([(-0.27, -0.36), (0.27, -0.36), (0.33, 0.20), (-0.33, 0.20)]), 1))
        L.append(("white", _arc(0.34, -0.06, lambda t: 0.09, lambda t: 0.16, -math.pi / 2, math.pi / 2, 10), 1))
        L.append(("coffee", _fan(_ellipse(0, 0.20, 0.31, 0.065)), 2))
        L.append(("grey", _fan(_ellipse(-0.10, 0.38, 0.05, 0.10, 0.3)), 1))
        L.append(("grey", _fan(_ellipse(0.10, 0.40, 0.05, 0.10, -0.3)), 1))
    elif name == "bean":
        L.append(("badge_cream", _fan(_circle(0, 0, 0.62, 24)), 0))
        L.append(("coffee", _fan(_ellipse(0, 0, 0.30, 0.46, 0.45, 22)), 1))
        L.append(("crema", _fan(_ellipse(0.02, 0.0, 0.035, 0.36, 0.45, 10)), 2))
    elif name == "donut":
        L.append(("badge_cream", _fan(_circle(0, 0, 0.62, 24)), 0))
        L.append(("dough", _arc(0, 0, lambda t: 0.16, lambda t: 0.48, 0, 2 * math.pi, 24), 1))
        L.append(("pink", _arc(0, 0, lambda t: 0.20, lambda t: 0.43, 0, 2 * math.pi, 24), 2))
        for k, key in enumerate(["yellow", "blue", "green", "white", "yellow", "blue", "green"]):
            a = 2 * math.pi * k / 7 + 0.3; r = 0.31
            L.append((key, _fan(_ellipse(r * math.cos(a), r * math.sin(a), 0.045, 0.015, a + 1.2, 6)), 3))
    elif name == "cupcake":
        L.append(("badge_cream", _fan(_circle(0, 0, 0.62, 24)), 0))
        L.append(("blue", _fan([(-0.24, -0.46), (0.24, -0.46), (0.32, -0.06), (-0.32, -0.06)]), 1))
        for x in (-0.14, 0.0, 0.14):
            L.append(("blue_d", _fan([(x * 0.8 - 0.02, -0.44), (x * 0.8 + 0.02, -0.44), (x + 0.02, -0.08), (x - 0.02, -0.08)]), 2))
        L.append(("cream", _fan(_ellipse(0, 0.04, 0.38, 0.15, 0, 20)), 2))
        L.append(("cream", _fan(_ellipse(0, 0.20, 0.25, 0.12, 0, 18)), 3))
        L.append(("cream", _fan(_ellipse(0, 0.33, 0.13, 0.08, 0, 14)), 4))
        L.append(("red", _fan(_circle(0, 0.46, 0.075, 12)), 5))
    elif name == "croissant":
        L.append(("badge_dark", _fan(_circle(0, 0, 0.62, 24)), 0))
        thick = lambda t: 0.07 + 0.22 * math.sin(math.pi * t)
        L.append(("gold", _arc(0, -0.12, lambda t: 0.46 - thick(t), lambda t: 0.46, math.radians(15), math.radians(165), 20), 1))
        for a in (55, 90, 125):
            A0 = math.radians(a)
            L.append(("gold_d", _arc(0, -0.12, lambda t: 0.20, lambda t: 0.45, A0 - 0.03, A0 + 0.03, 1), 2))
    elif name == "cookie":
        L.append(("badge_dark", _fan(_circle(0, 0, 0.62, 24)), 0))
        L.append(("cookie", _fan(_circle(0, 0, 0.46, 22)), 1))
        for (x, y) in [(-0.2, 0.18), (0.15, 0.22), (0.0, -0.02), (-0.22, -0.18), (0.2, -0.15), (0.05, -0.30)]:
            L.append(("choc", _fan(_circle(x, y, 0.06, 8)), 2))
    return L

def _subdiv(tri, k=3):
    a, b, c = [Vector((p[0], p[1])) for p in tri]; P = {}
    for i in range(k + 1):
        for j in range(k + 1 - i): P[i, j] = a + (b - a) * (i / k) + (c - a) * (j / k)
    out = []
    for i in range(k):
        for j in range(k - i):
            out.append((P[i, j], P[i + 1, j], P[i, j + 1]))
            if i + j < k - 1: out.append((P[i + 1, j], P[i + 1, j + 1], P[i, j + 1]))
    return out

def place_icon(A, bvh, name, cx, cz, S, side, off):
    """side=+1 back (seen from behind), -1 front. projects every vertex on the surface (bvh) + off"""
    for key, tris, layer in icon_shapes(name):
        V = []; F = []
        for tri in tris:
            for t in _subdiv(tri, 3 if layer == 0 else 2):
                ids = []
                for p in t:
                    x = cx + (-p.x if side > 0 else p.x) * S; z = cz + p.y * S
                    h = bvh.ray_cast(Vector((x, side * 1.0, z)), Vector((0, -side, 0)), 2.0)
                    y = (h[0].y if h[0] else side * 0.1) + side * (off + 0.0016 * layer)
                    ids.append(len(V)); V.append(Vector((x, y, z)))
                F.append(ids)
        A.add(V, F, IC[key])

def build(o, spec, missing=()):
    me = o.data
    bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    C = classify(o, bm)
    role = spec["role"]; nouni = "uniform" in missing
    hc, hr = C["head"], C["hr"]
    hcen = C["hc"]
    torso = C["torso"]; tl, th = torso["lo"], torso["hi"]
    bvh_t = bvh_of([torso])
    mats = me.materials
    def setm(p, m):
        k = Adder(o).mi(m)
        for f in p["faces"]: f.material_index = k
    # 1) delete junk rings / badges on chest+back, old apron & straps (rebuilt below)
    kill = set()
    for p in C["junk"] + C["apron"] + C["straps"]: kill |= set(p["verts"])
    # 2) cap: hall/cashier keep it (raised + 5% bigger), kitchen + no-uniform drop it
    keep_cap = role in ("cashier", "hall") and not nouni
    capv = set(v for p in C["cap"] + C["cap_extra"] for v in p["verts"])
    if not keep_cap: kill |= capv
    else:
        hair_top = max([p["hi"].z for p in C["hair"]] + [hc["hi"].z])
        cap_top = max(p["hi"].z for p in C["cap"])
        base = min(p["lo"].z for p in C["cap"])
        piv = Vector((hcen.x, hcen.y, base))
        for v in capv: v.co = piv + (v.co - piv) * 1.05
        dz = (hair_top + 0.012) - (piv.z + (cap_top - base) * 1.05)
        for v in capv: v.co.z += dz
        cm = M["cash_cap" if role == "cashier" else "hall_cap"]
        for p in C["cap"]: setm(p, cm)
        for p in C["cap_extra"]: setm(p, M["brim"] if p["n"] > 22 else M["white"])
    # 3) glasses forward so they sit on the nose, not inside the face
    for p in C["glasses"]:
        dy = (hc["lo"].y - 0.006) - p["hi"].y
        for v in p["verts"]: v.co.y += dy
    # 4) shirt colour
    shirt = None if nouni else M[{"cashier": "cash_shirt", "hall": "hall_shirt", "kitchen": "kit_shirt"}[role]]
    if shirt:
        setm(torso, shirt)
        for p in C["sleeves"]: setm(p, shirt)
    # 5) gloves = nitrile blue hands
    gloves = "gloves" not in missing
    if gloves:
        for p in C["hands"]: setm(p, M["glove"])
    bmesh.ops.delete(bm, geom=list(kill), context='VERTS')
    bm.to_mesh(me); bm.free()

    A = Adder(o)
    hw = (th.x - tl.x) / 2
    if not nouni:
        # apron 1 cm in front of the torso, conformed to it
        if role == "kitchen":
            am, ztop, zbot = M["kit_apron"], th.z - 0.17, tl.z - 0.30
        elif role == "cashier":
            am, ztop, zbot = M["apron_black"], th.z - 0.17, tl.z - 0.20
        else:
            am, ztop, zbot = M["apron_beige"], tl.z + 0.20, tl.z - 0.22   # waiter waist apron
        bvh_all = bvh_t; A.grp = "body"; A.smooth = True
        xs = [(-0.72 + 1.44 * i / 10) * hw for i in range(11)]
        zs = [zbot + (ztop - zbot) * j / 14 for j in range(15)]
        bvh_apron = grid_surface(A, bvh_all, xs, zs, -1, 0.010, am)
        if role != "hall":   # neck straps
            for sx in (-1, 1):
                xs2 = [sx * 0.55 * hw + d for d in (-0.012, 0.012)]
                zs2 = [ztop + (th.z - 0.03 - ztop) * j / 6 for j in range(7)]
                grid_surface(A, bvh_t, xs2, zs2, -1, 0.010, am, hang=False)
        else:                # waist tie
            zs3 = [ztop - 0.03, ztop]
            grid_surface(A, bvh_t, [(-0.95 + 0.19 * i) * hw for i in range(11)], zs3, -1, 0.010, am, hang=False)
        A.grp = None; A.smooth = False
        # ID: armband on both upper sleeves + big number on the back
        for p in C["sleeves"]:
            c = (p["lo"] + p["hi"]) / 2; rx = (p["hi"].x - p["lo"].x) / 2 * 1.08; ry = (p["hi"].y - p["lo"].y) / 2 * 1.08
            ring(A, c, rx, ry, p["hi"].z - 0.11, p["hi"].z - 0.06, M[spec["band"]])
        tm = M["black"] if role == "kitchen" else M["white"]; A.grp = "body"
        # ID = cafe icon (no letters/numbers): big on the back, and on the front (on the bib apron if there is one)
        S = min(0.19, 0.85 * hw / 0.62)
        place_icon(A, bvh_t, spec["icon"], 0.0, tl.z + 0.40 * (th.z - tl.z), S, +1, 0.006)
        if role == "hall": place_icon(A, bvh_t, spec["icon"], 0.0, th.z - 0.17, 0.13, -1, 0.006)
        else:              place_icon(A, bvh_apron, spec["icon"], 0.0, ztop - 0.11, 0.15, -1, 0.003)
        if role == "kitchen":
            for sx in (-1, 1):  # chef jacket buttons
                for k in range(3):
                    z = th.z - 0.10 - k * 0.07
                    h = bvh_t.ray_cast(Vector((sx * 0.06, -1, z)), Vector((0, 1, 0)), 2)
                    if h[0] and z > th.z - 0.17:
                        ring(A, Vector((sx * 0.06, h[0].y - 0.006, 0)), 0.011, 0.004, z - 0.011, z + 0.011, M["black"], 8)
            A.grp = "head"; A.smooth = True
            if "hairnet" not in missing:
                his = C["hair"] + [hc]
                lo = Vector((min(p["lo"].x for p in his), min(p["lo"].y for p in his), min(p["lo"].z for p in his)))
                hi = Vector((max(p["hi"].x for p in his), max(p["hi"].y for p in his), max(p["hi"].z for p in his)))
                c = Vector(((lo.x + hi.x) / 2, (C["hair"][0]["lo"].y + C["hair"][0]["hi"].y) / 2 if C["hair"] else hcen.y, hcen.z))
                ax = (hi.x - lo.x) / 2 * 1.06 + 0.006; ay = max(c.y - lo.y, hi.y - c.y) * 1.04 + 0.006
                az = hi.z - c.z + 0.014
                zc = hcen.z + 0.01
                ellipsoid_cap(A, c, ax, ay, az, zc, M["hairnet"])
                ring(A, Vector((c.x, c.y, 0)), ax * 1.005, ay * 1.005, zc - 0.012, zc + 0.006, M["hairnet_band"], 24)
    A.grp = None; A.smooth = False
    if gloves:
        for p in C["hands"]:
            c = (p["lo"] + p["hi"]) / 2; rx = (p["hi"].x - p["lo"].x) / 2 * 1.05; ry = (p["hi"].y - p["lo"].y) / 2 * 1.05
            ring(A, c, rx, ry, p["hi"].z - 0.01, p["hi"].z + 0.035, M["glove"])

    # append new geometry with weights from the nearest old vertex
    old = len(me.vertices)
    kd = KDTree(old)
    for v in me.vertices: kd.insert(v.co, v.index)
    kd.balance()
    groups = {v.index: [(g.group, g.weight) for g in v.groups] for v in me.vertices}
    bm = bmesh.new(); bm.from_mesh(me)
    nv = [bm.verts.new(c) for c in A.v]; bm.verts.ensure_lookup_table()
    for f, k, sm in zip(A.f, A.m, A.sm):
        try:
            nf = bm.faces.new([nv[i] for i in f]); nf.material_index = k; nf.smooth = sm
        except ValueError: pass
    bm.to_mesh(me); bm.free()
    for i, c in enumerate(A.v):
        if A.g[i]: o.vertex_groups[A.g[i]].add([old + i], 1.0, 'REPLACE'); continue
        _, src, _ = kd.find(c)
        for g, w in groups[src]: o.vertex_groups[g].add([old + i], w, 'REPLACE')
    me.update()
    return C

def duplicate(src_name, new_name):
    m = bpy.data.objects[src_name]; a = m.parent
    a2 = a.copy(); a2.data = a.data.copy(); a2.name = new_name + "_rig"
    m2 = m.copy(); m2.data = m.data.copy(); m2.name = new_name; m2.data.name = new_name
    for col in a.users_collection: col.objects.link(a2); col.objects.link(m2)
    m2.parent = a2
    for md in m2.modifiers:
        if md.type == 'ARMATURE': md.object = a2
    a2.location.y -= 2.2
    return m2

def export(o):
    a = o.parent; loc = a.location.copy(); a.location = (0, 0, 0)
    bpy.ops.object.select_all(action='DESELECT'); a.select_set(True); o.select_set(True)
    bpy.context.view_layer.objects.active = a
    bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, o.name + ".fbx"), use_selection=True,
        object_types={'ARMATURE', 'MESH'}, apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y',
        add_leaf_bones=False, bake_anim=False, path_mode='COPY', embed_textures=True, mesh_smooth_type='FACE')
    a.location = loc

def run(do_export=False):
    if bpy.context.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
    jobs = []
    for vn, (src, miss) in VIOL.items():
        if vn not in bpy.data.objects: duplicate(src, vn)
        jobs.append((vn, SPECS[src], miss))
    jobs = [(n, s, ()) for n, s in SPECS.items()] + jobs
    for n, s, miss in jobs:
        build(bpy.data.objects[n], s, miss)
        if do_export: export(bpy.data.objects[n])
    return [j[0] for j in jobs]

BACKUP = os.path.join(_HERE, "Charecters_backup_before_uniforms.blend")
def restore_from_backup():
    """put the original (pre-uniform) meshes back so run() can be repeated safely"""
    src = {n: n for n in SPECS}; src.update({k: v[0] for k, v in VIOL.items()})
    for n in src:
        if n not in bpy.data.objects: duplicate(src[n], n)
    # backup mesh names = names of the source meshes in the backup file
    with bpy.data.libraries.load(BACKUP, link=False) as (fr, to):
        objs = [n for n in fr.objects if n in set(src.values())]
        to.objects = objs
    srcmesh = {}
    for o in to.objects:
        base = o.name if o.name in src.values() else o.name.rsplit('.', 1)[0]
        srcmesh[base] = o.data
    for n, s in src.items():
        ob = bpy.data.objects[n]; old = ob.data
        new = srcmesh[s].copy(); ob.data = new
        if old.users == 0: bpy.data.meshes.remove(old)
        for i, m in enumerate(new.materials):
            if m and '.' in m.name and m.name.rsplit('.', 1)[0] in bpy.data.materials:
                new.materials[i] = bpy.data.materials[m.name.rsplit('.', 1)[0]]
        new.name = n
    for o in to.objects:
        d = o.data; bpy.data.objects.remove(o)
        if d.users == 0: bpy.data.meshes.remove(d)
    for m in [m for m in bpy.data.materials if m.users == 0 and '.' in m.name]: bpy.data.materials.remove(m)
    for a in [a for a in bpy.data.objects if a.users == 0]: bpy.data.objects.remove(a)
