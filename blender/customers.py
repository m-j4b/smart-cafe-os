# customers.py — Blender 5.x on Charecters.blend: fix canes (blind + elders), glasses, and add more customer variants.
import bpy, bmesh, math, os, random
from mathutils import Vector
from mathutils.kdtree import KDTree

SU = bpy.app.driver_namespace["SU"]          # helpers from staff_uniforms.py (islands, Adder, mat, ellipsoid_cap, duplicate, export)
islands, Adder, mat, ellipsoid_cap = SU["islands"], SU["Adder"], SU["mat"], SU["ellipsoid_cap"]

def info(o, bm):
    P = islands(bm); mats = [m.name for m in o.data.materials]
    by = {}
    for p in P: by.setdefault(p["mi"], []).append(p)
    def size(p): return p["hi"] - p["lo"]
    heads = [p for p in P if p["n"] == 200 and abs((p["lo"].x + p["hi"].x) / 2) < 0.03 and 0.15 < size(p).x < 0.34
             and abs(size(p).x - size(p).z) < 0.006 and abs(size(p).x - size(p).y) < 0.006]
    head = max(heads, key=lambda p: p["hi"].z); skin = head["mi"]
    sk = [p for p in by[skin] if p is not head and p["n"] == 200 and size(p).z < 0.14 and abs((p["lo"].x + p["hi"].x) / 2) > 0.1 and p["lo"].z > 0.2]
    hands = sorted(sk, key=lambda p: p["hi"].z)[:2]
    return P, mats, skin, head, hands

def append_geo(o, A):
    me = o.data; old = len(me.vertices)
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

def tube(A, p0, p1, r, m, seg=10):
    d = (p1 - p0); n = d.normalized()
    a = Vector((1, 0, 0)) if abs(n.x) < 0.9 else Vector((0, 1, 0))
    u = n.cross(a).normalized(); w = n.cross(u)
    V = []
    for p in (p0, p1):
        for k in range(seg):
            t = 2 * math.pi * k / seg; V.append(p + (u * math.cos(t) + w * math.sin(t)) * r)
    F = [[k, (k + 1) % seg, seg + (k + 1) % seg, seg + k] for k in range(seg)]
    F = [list(reversed(f)) for f in F] if (u.cross(w)).dot(n) < 0 else F
    F.append(list(range(seg))[::-1]); F.append([seg + k for k in range(seg)])
    A.add(V, F, m)

def fix_cane(o, kind):
    bm = bmesh.new(); bm.from_mesh(o.data)
    P, mats, skin, head, hands = info(o, bm)
    cane_mat = "M_ffffff" if kind == "blind" else "M_6b4226"
    kill = [v for p in P if mats[p["mi"]] == cane_mat and p["hi"].x > 0.28 for v in p["verts"]]
    hand = max(hands, key=lambda p: p["hi"].x)       # left hand (+X)
    hc = (hand["lo"] + hand["hi"]) / 2
    # glasses in front of the face
    hf = head["lo"].y
    for p in P:
        if mats[p["mi"]] in ("M_111111", "M_333333") and p["lo"].z > head["lo"].z and p["hi"].y > hf - 0.004:
            dy = (hf - 0.006) - p["hi"].y
            for v in p["verts"]: v.co.y += dy
    bmesh.ops.delete(bm, geom=kill, context='VERTS')
    bm.to_mesh(o.data); bm.free()
    A = Adder(o); A.grp = "arm_L"
    if kind == "blind":                      # white cane held in the hand, tip sweeping the floor in front
        top = hc + Vector((0.0, 0.0, 0.03)); tip = Vector((hc.x + 0.10, hc.y - 0.55, 0.012))
        d = tip - top
        white = bpy.data.materials["M_ffffff"]; red = mat("C_CaneRed", "#d12a2a"); blk = mat("C_CaneGrip", "#151515")
        tube(A, top - d.normalized() * 0.0, top + d * 0.13, 0.016, blk)
        tube(A, top + d * 0.13, top + d * 0.80, 0.011, white)
        tube(A, top + d * 0.80, top + d * 0.90, 0.0115, red)
        tube(A, top + d * 0.90, tip, 0.011, white)
        tube(A, tip - Vector((0, 0, 0.012)), tip + Vector((0, 0, 0.012)), 0.017, white)   # roller tip
    else:                                    # walking stick: crook in the hand, tip on the floor beside the foot
        wood = bpy.data.materials["M_6b4226"]
        top = hc + Vector((0, 0, 0.02)); tip = Vector((hc.x + 0.04, hc.y - 0.10, 0.0))
        tube(A, top, tip, 0.012, wood)
        tube(A, top + Vector((0, 0.03, 0)), top + Vector((0, -0.10, 0.0)), 0.012, wood)   # handle across the palm
        tube(A, tip, tip + Vector((0, 0, 0.03)), 0.015, mat("C_CaneRubber", "#1a1a1a"))
    append_geo(o, A)

def fix_glasses(o):
    bm = bmesh.new(); bm.from_mesh(o.data)
    P, mats, skin, head, hands = info(o, bm)
    hf = head["lo"].y; moved = 0
    for p in P:
        if mats[p["mi"]] in ("M_111111", "M_333333") and p["n"] == 224 and p["hi"].y > hf - 0.004:
            dy = (hf - 0.006) - p["hi"].y
            for v in p["verts"]: v.co.y += dy
            moved += 1
    bm.to_mesh(o.data); bm.free(); return moved

def fix_glasses_rot(o):
    """wheelchair meshes are stored lying down (object rotated 90 deg on Y): find head/glasses in the upright frame"""
    R = o.matrix_local.to_3x3(); bm = bmesh.new(); bm.from_mesh(o.data)
    P = islands(bm); mats = [m.name for m in o.data.materials]
    def up(p): return [R @ v.co for v in p["verts"]]
    W = []
    for p in P:
        q = up(p); W.append((p, Vector((min(v.x for v in q), min(v.y for v in q), min(v.z for v in q))), Vector((max(v.x for v in q), max(v.y for v in q), max(v.z for v in q)))))
    cand = [(p, lo, hi) for p, lo, hi in W if p["n"] == 200 and 0.15 < (hi.x - lo.x) < 0.34 and abs((hi.x - lo.x) - (hi.z - lo.z)) < 0.006 and abs((hi.x - lo.x) - (hi.y - lo.y)) < 0.006]
    head = max(cand, key=lambda t: t[2].z); hf = head[1].y
    for p, lo, hi in W:
        if mats[p["mi"]] in ("M_111111", "M_333333") and p["n"] == 224 and hi.y > hf - 0.004:
            dy = (hf - 0.006) - hi.y
            for v in p["verts"]: v.co.y += dy
    bm.to_mesh(o.data); bm.free()

# ---------------- new customer variants
SKIN = ["#f1c9a5", "#e0ac86", "#c68642", "#9a6540", "#7b4b2e", "#f6d7c0"]
HAIR = ["#1c1410", "#4a2e1a", "#a8742f", "#2b1d14", "#6b3f1d", "#d9c27a", "#8a8a8a"]
SHIRT = ["#2e86ab", "#e4572e", "#f2b134", "#7a5ea8", "#3cb371", "#d96c9b", "#ffffff", "#c0392b", "#16a085", "#f39c12", "#34495e", "#ecf0f1"]
PANTS = ["#3d4a66", "#4a4a4a", "#2b2b2b", "#6b5b45", "#1f3a5f", "#7f8c8d", "#5d4037"]
SHOES = ["#2b2b2b", "#d8d8d8", "#5a3a22", "#8b0000", "#1c1c1c"]

NEW = [  # (source, new name, extras)
    ("Customer_MAN_016", "Customer_MAN_025", ()), ("Customer_MAN_021", "Customer_MAN_026", ()),
    ("Customer_MAN_022", "Customer_MAN_027", ()), ("Customer_MAN_023", "Customer_MAN_028", ("backpack",)),
    ("Customer_MAN_024", "Customer_MAN_029", ("beanie",)),
    ("Customer_WOMAN_017", "Customer_WOMAN_030", ()), ("Customer_WOMAN_018", "Customer_WOMAN_031", ("backpack",)),
    ("Customer_WOMAN_019", "Customer_WOMAN_032", ()), ("Customer_WOMAN_020", "Customer_WOMAN_033", ("beanie",)),
    ("Customer_ELDER_010", "Customer_ELDER_034", ()),
    ("Customer_CHILD_012", "Customer_CHILD_035", ()), ("Customer_CHILD_014", "Customer_CHILD_036", ("beanie",)),
    ("Customer_BLIND_015", "Customer_BLIND_037", ()),
]

def recolor(o, rnd, extras):
    me = o.data
    bm = bmesh.new(); bm.from_mesh(me)
    P, mats, skin, head, hands = info(o, bm)
    cat = {}
    hc = (head["lo"] + head["hi"]) / 2
    for p in P:
        nm = mats[p["mi"]]; c = (p["lo"] + p["hi"]) / 2
        if p["mi"] == skin: continue
        if p["hi"].z < 0.13 and p["lo"].z < 0.02: cat.setdefault(p["mi"], "shoes")
        elif p["lo"].z > head["lo"].z - 0.05 and p["hi"].z >= head["hi"].z - 0.03 and p["n"] == 200: cat.setdefault(p["mi"], "hair")
        elif p["hi"].z < 0.92 and p["lo"].z > 0.02 and p["n"] == 200: cat.setdefault(p["mi"], "pants")
        elif abs(c.x) < 0.05 and p["n"] == 200 and p["hi"].z < head["lo"].z + 0.05 and (p["hi"].x - p["lo"].x) > 0.25: cat.setdefault(p["mi"], "shirt")
        elif p["n"] == 200 and abs(c.x) > 0.17 and p["lo"].z > 0.8 and p["hi"].z < head["lo"].z: cat.setdefault(p["mi"], "sleeve")
    bm.free()
    shirt = rnd.choice(SHIRT); sleeve = shirt if rnd.random() < 0.6 else rnd.choice(SHIRT)
    pick = {"shoes": rnd.choice(SHOES), "hair": rnd.choice(HAIR), "pants": rnd.choice(PANTS), "shirt": shirt, "sleeve": sleeve}
    for mi, c in cat.items():
        if mats[mi] in ("M_ffffff", "M_6b4226"): continue   # canes keep their colour
        me.materials[mi] = mat("CU_" + pick[c].lstrip('#'), pick[c])
    me.materials[skin] = mat("CU_" + (s := rnd.choice(SKIN)).lstrip('#'), s)
    A = Adder(o)
    if "beanie" in extras:
        hairs = [p for p in P if cat.get(p["mi"]) == "hair"] + [head]
        lo = Vector((min(p["lo"].x for p in hairs), min(p["lo"].y for p in hairs), min(p["lo"].z for p in hairs)))
        hi = Vector((max(p["hi"].x for p in hairs), max(p["hi"].y for p in hairs), max(p["hi"].z for p in hairs)))
        c = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hc.z + 0.02))
        bc = rnd.choice(SHIRT)
        A.grp = "head"; A.smooth = True
        ellipsoid_cap(A, c, (hi.x - lo.x) / 2 * 1.07 + 0.008, (hi.y - lo.y) / 2 * 1.07 + 0.008, hi.z - c.z + 0.02, hc.z + 0.045, mat("CU_" + bc.lstrip('#'), bc))
        SU["ring"](A, Vector((c.x, c.y, 0)), (hi.x - lo.x) / 2 * 1.09 + 0.008, (hi.y - lo.y) / 2 * 1.09 + 0.008, hc.z + 0.03, hc.z + 0.07, mat("CU_" + bc.lstrip('#'), bc), 24)
    if "backpack" in extras:
        mids = [p for p in P if p["n"] == 200 and abs((p["lo"].x + p["hi"].x) / 2) < 0.04 and p["lo"].z < head["lo"].z - 0.2 and p["hi"].z > head["lo"].z - 0.15 and p["hi"].z < head["lo"].z + 0.1]
        torso = max(mids, key=lambda p: p["hi"].x - p["lo"].x)
        tl, th = torso["lo"], torso["hi"]; w = (th.x - tl.x) * 0.36; bc = rnd.choice(["#2c3e50", "#c0392b", "#27ae60", "#8e44ad", "#d35400"])
        y0 = th.y - 0.01; y1 = y0 + 0.12; z0 = tl.z + 0.12; z1 = th.z - 0.08
        V = [Vector((x, y, z)) for x in (-w, w) for y in (y0, y1) for z in (z0, z1)]
        F = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
        A.grp = "body"; A.smooth = False; A.add(V, F, mat("CU_bag_" + bc.lstrip('#'), bc))
        for sx in (-1, 1):   # straps over the shoulders
            x = sx * w * 0.7
            tube(A, Vector((x, y0 + 0.01, z1)), Vector((x, tl.y - 0.012, th.z - 0.05)), 0.012, mat("CU_bag_" + bc.lstrip('#'), bc), 6)
            tube(A, Vector((x, tl.y - 0.012, th.z - 0.05)), Vector((x, tl.y - 0.012, tl.z + 0.25)), 0.012, mat("CU_bag_" + bc.lstrip('#'), bc), 6)
    if A.v: append_geo(o, A)
    return cat

def run_customers():
    for n, k in (("Customer_ELDER_009", "elder"), ("Customer_ELDER_010", "elder"), ("Customer_ELDER_011", "elder"), ("Customer_BLIND_015", "blind")):
        o = bpy.data.objects[n]
        if not o.get("cane_fixed"): fix_cane(o, k); o["cane_fixed"] = 1
    for n in ("Customer_MAN_022", "Customer_WHEELCHAIR_007"):
        o = bpy.data.objects[n]
        if not o.get("glasses_fixed"): fix_glasses(o) if "WHEEL" not in n else fix_glasses_rot(o); o["glasses_fixed"] = 1
    rnd = random.Random(37); made = []
    for i, (src, new, extras) in enumerate(NEW):
        if new in bpy.data.objects: continue
        m2 = SU["duplicate"](src, new)
        a2 = m2.parent; a2.location = (1.8 * (i % 8), 6.6 + 2.2 * (i // 8), 0)
        recolor(m2, rnd, extras); made.append(new)
    return made
