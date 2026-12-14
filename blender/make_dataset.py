# make_dataset.py — synthetic YOLO dataset for the cafe characters.
# Run (background, opens the cafe as the base scene):
#   blender -b Cafe_v2.blend --python make_dataset.py -- --count 4000 --out <folder> --seed 1
# Appends every Staff_/Customer_ character from Charecters.blend, then for each image:
#   picks a camera (CCTV camera with jitter, or a random view), drops 1-7 characters on free floor,
#   randomises pose, clothes/skin/hair colours, staff violations and lighting (day / evening / night),
#   renders with EEVEE and writes YOLO labels from the projected visible vertices.
import bpy, bmesh, sys, os, math, random, json, time
from mathutils import Vector, Euler
from bpy_extras.object_utils import world_to_camera_view
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def arg(name, default):
    return type(default)(argv[argv.index(name) + 1]) if name in argv else default
_HERE = os.path.dirname(bpy.data.filepath) or os.path.dirname(os.path.abspath(__file__))   # folder of Cafe_v2.blend
COUNT = arg("--count", 4000); OUT = arg("--out", os.path.normpath(os.path.join(_HERE, "..", "dataset", "generated"))); SEED = arg("--seed", 1)
START = arg("--start", 0); CHARS = arg("--chars", os.path.join(_HERE, "Charecters.blend"))
RES_X, RES_Y = arg("--w", 800), arg("--h", 450)
rnd = random.Random(SEED + START)

CLASSES = ["customer_regular", "customer_child", "customer_elderly", "customer_wheelchair", "customer_blind",
           "staff_cashier", "staff_hall_1", "staff_hall_2", "staff_hall_3", "staff_kitchen_1", "staff_kitchen_2",
           "staff_no_uniform", "hairnet", "gloves", "bare_hand"]
STAFF_CLASS = {"Staff_STAFF_001": 5, "Staff_STAFF_002": 6, "Staff_STAFF_003": 7, "Staff_STAFF_006": 8,
               "Staff_STAFF_004": 9, "Staff_STAFF_005": 10, "Staff_VIOL_K1_NoHairnet": 9, "Staff_VIOL_K2_NoGloves": 10,
               "Staff_VIOL_H1_NoGloves": 6, "Staff_VIOL_H2_NoUniform": 11}

for sub in ("images/train", "images/val", "labels/train", "labels/val"):
    os.makedirs(os.path.join(OUT, sub), exist_ok=True)

sc = bpy.context.scene
# ------------------------------------------------------------------ append characters
with bpy.data.libraries.load(CHARS, link=False) as (fr, to):
    to.objects = [n for n in fr.objects if (n.startswith("Staff_") or n.startswith("Customer_"))]
col = bpy.data.collections.new("DS_Characters"); sc.collection.children.link(col)
for o in to.objects:
    if o is None: continue
    col.objects.link(o)
chars = [o for o in to.objects if o and o.type == 'MESH' and o.parent and o.parent.type == 'ARMATURE']
print("characters:", len(chars), flush=True)

def mat(name, rgb, rough=0.6):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True; b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1); b.inputs["Roughness"].default_value = rough
    return m
def hexrgb(h):
    h = h.lstrip('#'); c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c)
INVIS = mat("DS_Invisible", (1, 1, 1))
INVIS.node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = 0.0
for attr, val in (("surface_render_method", 'DITHERED'), ("blend_method", 'CLIP'), ("use_transparent_shadow", True)):
    try: setattr(INVIS, attr, val)
    except Exception: pass

SKINS = [hexrgb(h) for h in ["#f6d7c0", "#f1c9a5", "#e0ac86", "#c68642", "#9a6540", "#7b4b2e", "#5a3a22", "#3b2414"]]
HAIRS = [hexrgb(h) for h in ["#0f0b08", "#1c1410", "#4a2e1a", "#6b3f1d", "#a8742f", "#d9c27a", "#8a8a8a", "#e6e6e6", "#7a2e1a"]]
CLOTH = [hexrgb(h) for h in ["#2e86ab", "#e4572e", "#f2b134", "#7a5ea8", "#3cb371", "#d96c9b", "#ffffff", "#c0392b", "#16a085",
                             "#f39c12", "#34495e", "#ecf0f1", "#111111", "#556b2f", "#8b4513", "#ff69b4", "#4682b4", "#bdb76b",
                             "#800000", "#2f4f4f", "#dcdcdc", "#9acd32", "#483d8b", "#ff7f50", "#1f2a44", "#7a1f2b"]]
POOL = {"skin": [mat(f"DS_skin{i}", c, 0.5) for i, c in enumerate(SKINS)],
        "hair": [mat(f"DS_hair{i}", c, 0.7) for i, c in enumerate(HAIRS)],
        "cloth": [mat(f"DS_cloth{i}", c, 0.8) for i, c in enumerate(CLOTH)]}

# ------------------------------------------------------------------ analyse characters once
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
        out.append(dict(faces=fs, verts={v.index for f in fs for v in f.verts}, mi=fs[0].material_index, n=len(fs)))
    return out

INFO = {}
for o in chars:
    me = o.data; R = o.matrix_local.to_3x3()        # wheelchair meshes are stored rotated
    co = [R @ v.co for v in me.vertices]
    bm = bmesh.new(); bm.from_mesh(me); P = islands(bm); bm.free()
    mats = [m.name if m else "" for m in me.materials]
    for p in P:
        xs = [co[i].x for i in p["verts"]]; ys = [co[i].y for i in p["verts"]]; zs = [co[i].z for i in p["verts"]]
        p["lo"] = Vector((min(xs), min(ys), min(zs))); p["hi"] = Vector((max(xs), max(ys), max(zs)))
    sz = lambda p: p["hi"] - p["lo"]
    heads = [p for p in P if p["n"] == 200 and abs((p["lo"].x + p["hi"].x) / 2) < 0.03 and 0.15 < sz(p).x < 0.34
             and abs(sz(p).x - sz(p).z) < 0.006 and abs(sz(p).x - sz(p).y) < 0.006]
    head = max(heads, key=lambda p: p["hi"].z) if heads else None
    skin_mi = head["mi"] if head else None
    hands = []
    if head:
        cand = [p for p in P if p["n"] == 200 and p is not head and sz(p).z < 0.14 and abs((p["lo"].x + p["hi"].x) / 2) > 0.1
                and p["lo"].z > 0.2 and (p["mi"] == skin_mi or mats[p["mi"]].startswith("U_Glove"))]
        hands = sorted(cand, key=lambda p: p["hi"].z)[:2]
    cat = {}
    for p in P:
        if head is None or p["mi"] == skin_mi: continue
        nm = mats[p["mi"]]
        if nm.startswith(("U_", "I_", "M_ffffff", "M_6b4226", "C_")): continue
        c = (p["lo"] + p["hi"]) / 2
        if p["hi"].z < 0.13 and p["lo"].z < 0.02: cat.setdefault(p["mi"], "cloth")
        elif p["lo"].z > head["lo"].z - 0.05 and p["hi"].z >= head["hi"].z - 0.03: cat.setdefault(p["mi"], "hair")
        elif p["n"] == 200 and p["lo"].z > 0.02 and p["hi"].z < head["lo"].z + 0.05: cat.setdefault(p["mi"], "cloth")
    uniform = [i for i, n in enumerate(mats) if n.startswith(("U_Apron", "U_Kitchen_Apron", "I_", "U_Band_", "U_Cashier_Cap",
                                                              "U_Hall_Cap", "U_Brim", "U_Mark_"))]
    shirts = [i for i, n in enumerate(mats) if n.startswith(("U_Cashier_Shirt", "U_Hall_Shirt", "U_Kitchen_Jacket"))]
    hairnet = [i for i, n in enumerate(mats) if n.startswith("U_Hairnet")]
    glove = [i for i, n in enumerate(mats) if n.startswith("U_Glove")]
    hairnet_v = sorted({v for p in P if mats[p["mi"]].startswith("U_Hairnet") for v in p["verts"]})
    INFO[o.name] = dict(skin=skin_mi, cat=cat, uniform=uniform, shirts=shirts, hairnet=hairnet, glove=glove,
                        hands=[sorted(h["verts"]) for h in hands], hands_glove=[mats[h["mi"]].startswith("U_Glove") for h in hands],
                        hairnet_v=hairnet_v, all_v=list(range(0, len(me.vertices), 4)))
print("analysed", flush=True)

def kind(o):
    n = o.name
    if n.startswith("Staff_"): return "staff"
    for k in ("CHILD", "ELDER", "WHEELCHAIR", "BLIND"):
        if k in n: return k
    return "regular"
CUST_CLASS = {"regular": 0, "CHILD": 1, "ELDER": 2, "WHEELCHAIR": 3, "BLIND": 4}
pools = {"staff": [o for o in chars if kind(o) == "staff"]}
for k in CUST_CLASS: pools[k] = [o for o in chars if kind(o) == k]
print({k: len(v) for k, v in pools.items()}, flush=True)

PARK = Vector((0, 0, -50))
def park_all():
    for o in chars:
        o.parent.location = PARK + Vector((rnd.uniform(-5, 5), rnd.uniform(-5, 5), 0)); o.hide_render = True; o.parent.hide_render = True

def reset_look(o):
    for s in o.material_slots: s.link = 'OBJECT'; s.material = o.data.materials[s.slot_index]

# ------------------------------------------------------------------ scene, lights, camera
for ob in list(sc.objects):     # CCTV housings/poles would sit right in front of our lens
    if ob.name.startswith(("CCTV_",)): ob.hide_render = True; ob.hide_viewport = True

def build_static():
    V = []; T = []
    d = bpy.context.evaluated_depsgraph_get()
    for ob in sc.objects:
        if ob.type != 'MESH' or ob.hide_render or ob.name in INFO or (ob.parent and ob.parent.name.endswith("_rig")): continue
        if col in ob.users_collection: continue
        if "glass" in ob.name.lower() or "glaz" in ob.name.lower() or any(m and "glass" in m.name.lower() for m in ob.data.materials): continue   # see-through
        ev = ob.evaluated_get(d); me = ev.to_mesh(); mw = ev.matrix_world
        me.calc_loop_triangles(); b = len(V)
        V += [mw @ v.co for v in me.vertices]; T += [[b + i for i in t.vertices] for t in me.loop_triangles]
        ev.to_mesh_clear()
    print("static tris", len(T), flush=True)
    return BVHTree.FromPolygons(V, T)
STATIC = build_static()
cafe_cams = [o for o in sc.objects if o.type == 'CAMERA' and o.name.startswith("Cam_")]
cafe_lights = [o for o in sc.objects if o.type == 'LIGHT']
base_energy = {l.name: l.data.energy for l in cafe_lights}
for l in cafe_lights:
    if l.data.type != 'SUN':
        try: l.data.use_shadow = False      # 14 ceiling lights with shadows = very slow; the sun keeps its shadow
        except Exception: pass
sun_d = bpy.data.lights.new("DS_Sun", 'SUN'); sun = bpy.data.objects.new("DS_Sun", sun_d); sc.collection.objects.link(sun)
cam_d = bpy.data.cameras.new("DS_Cam"); cam = bpy.data.objects.new("DS_Cam", cam_d); sc.collection.objects.link(cam)
sc.camera = cam; cam_d.clip_start = 0.05; cam_d.clip_end = 80; cam_d.sensor_fit = 'HORIZONTAL'
if sc.world is None: sc.world = bpy.data.worlds.new("DS_World")
sc.world.use_nodes = True
bg = sc.world.node_tree.nodes.get("Background") or sc.world.node_tree.nodes.new("ShaderNodeBackground")

sc.render.engine = 'BLENDER_EEVEE' if 'BLENDER_EEVEE' in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items] else 'BLENDER_EEVEE_NEXT'
try: sc.eevee.taa_render_samples = arg("--samples", 6)
except Exception: pass
for attr, val in (("use_raytracing", False), ("use_shadows", True), ("shadow_ray_count", 1), ("shadow_step_count", 4)):
    try: setattr(sc.eevee, attr, val)
    except Exception: pass
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = RES_X, RES_Y, 100
sc.render.image_settings.file_format = 'JPEG'; sc.render.image_settings.quality = 90
sc.view_settings.view_transform = 'Filmic' if 'Filmic' in [i.identifier for i in sc.view_settings.bl_rna.properties['view_transform'].enum_items] else 'AgX'

def lighting():
    mode = rnd.choices(["day", "evening", "night"], [0.4, 0.3, 0.3])[0]
    el = math.radians({"day": rnd.uniform(25, 75), "evening": rnd.uniform(2, 14), "night": -10}[mode])
    az = rnd.uniform(0, 2 * math.pi)
    sun.rotation_euler = Euler((math.pi / 2 - el, 0, az))
    if mode == "day":
        sun_d.energy = rnd.uniform(2.5, 6); sun_d.color = (1, rnd.uniform(0.92, 1), rnd.uniform(0.85, 1))
        bg.inputs[0].default_value = (0.45, 0.6, 0.9, 1); bg.inputs[1].default_value = rnd.uniform(0.5, 1.3)
        lamp = rnd.uniform(0, 0.6) if rnd.random() < 0.4 else 0.0
    elif mode == "evening":
        sun_d.energy = rnd.uniform(0.8, 2.5); sun_d.color = (1, rnd.uniform(0.55, 0.75), rnd.uniform(0.3, 0.5))
        bg.inputs[0].default_value = (0.6, 0.35, 0.3, 1); bg.inputs[1].default_value = rnd.uniform(0.12, 0.35)
        lamp = rnd.uniform(0.7, 1.3)
    else:
        sun_d.energy = 0.0
        bg.inputs[0].default_value = (0.05, 0.07, 0.15, 1); bg.inputs[1].default_value = rnd.uniform(0.01, 0.08)
        lamp = rnd.uniform(0.6, 1.4)
    warm = (1, rnd.uniform(0.75, 0.9), rnd.uniform(0.55, 0.75))
    for l in cafe_lights:
        on = lamp > 0 and rnd.random() > 0.08
        l.data.energy = base_energy[l.name] * lamp * rnd.uniform(0.8, 1.2) if on else 0.0
        if l.data.type == 'POINT': l.data.color = warm
    try: sc.view_settings.exposure = rnd.uniform(-0.6, 0.5) + (0.4 if mode == "night" else 0)
    except Exception: pass
    return mode

_DG = [None]
def dg():
    if _DG[0] is None: _DG[0] = bpy.context.evaluated_depsgraph_get()
    return _DG[0]
def ray(o, d, dist=50):
    loc, nor, idx, dd = STATIC.ray_cast(o, d.normalized(), dist)
    return (loc, None) if loc is not None else (None, None)

def floor_ok(p):
    for dx, dy in ((0, 0), (0.25, 0), (-0.25, 0), (0, 0.25), (0, -0.25)):
        loc, ob = ray(Vector((p.x + dx, p.y + dy, 1.9)), Vector((0, 0, -1)), 3)
        if loc is None or loc.z > 0.06 or loc.z < -0.3 or (ob and ob.name in names_now): return None
        if dx == 0 and dy == 0: z = loc.z
    return z

def cam_pixel_ray(u, v):
    fr = cam_d.view_frame(scene=sc)   # tr, br, bl, tl (camera space)
    tr, br, bl, tl = fr
    top = tl.lerp(tr, u); bot = bl.lerp(br, u); p = bot.lerp(top, v)
    w = cam.matrix_world
    return w.translation.copy(), (w @ p - w.translation).normalized()

def set_camera():
    cam_d.lens_unit = 'FOV'
    if cafe_cams and rnd.random() < 0.6:
        c = rnd.choice(cafe_cams)
        cam.location = c.matrix_world.translation + Vector((rnd.uniform(-0.4, 0.4), rnd.uniform(-0.4, 0.4), rnd.uniform(-0.3, 0.1)))
        e = c.matrix_world.to_euler()
        cam.rotation_euler = Euler((e.x + math.radians(rnd.uniform(-7, 7)), e.y, e.z + math.radians(rnd.uniform(-12, 12))))
        cam_d.angle = math.radians(rnd.uniform(70, 105))
        return "cctv"
    # random view inside the cafe
    for _ in range(30):
        t = Vector((rnd.uniform(0.6, 13.4), rnd.uniform(-5, 15.5), 0))
        if floor_ok(t) is None: continue
        d = rnd.uniform(2.5, 7); a = rnd.uniform(0, 2 * math.pi); h = rnd.uniform(1.0, 2.9)
        pos = t + Vector((math.cos(a) * d, math.sin(a) * d, h))
        tgt = t + Vector((0, 0, rnd.uniform(0.6, 1.1)))
        loc, ob = ray(tgt, pos - tgt, (pos - tgt).length)
        if loc is not None: pos = tgt + (loc - tgt) * 0.85
        if (pos - tgt).length < 1.6: continue
        cam.location = pos
        cam.rotation_euler = (tgt - pos).to_track_quat('-Z', 'Y').to_euler()
        cam.rotation_euler.y += math.radians(rnd.uniform(-3, 3))
        cam_d.angle = math.radians(rnd.uniform(55, 90))
        return "random"
    return None

def random_pose(o):
    a = o.parent
    if "WHEELCHAIR" in o.name: return
    walk = rnd.random() < 0.6; s = rnd.uniform(-1, 1)
    for pb in a.pose.bones:
        pb.rotation_mode = 'XYZ'; pb.rotation_euler = (0, 0, 0)
        if pb.name == "arm_L": pb.rotation_euler = (math.radians((25 * s if walk else rnd.uniform(-60, 30))), 0, math.radians(rnd.uniform(-8, 15)))
        if pb.name == "arm_R": pb.rotation_euler = (math.radians((-25 * s if walk else rnd.uniform(-60, 30))), 0, math.radians(rnd.uniform(-15, 8)))
        if pb.name == "leg_L": pb.rotation_euler = (math.radians(-22 * s if walk else rnd.uniform(-8, 8)), 0, 0)
        if pb.name == "leg_R": pb.rotation_euler = (math.radians(22 * s if walk else rnd.uniform(-8, 8)), 0, 0)
        if pb.name == "head": pb.rotation_euler = (math.radians(rnd.uniform(-12, 12)), 0, math.radians(rnd.uniform(-35, 35)))
        if pb.name == "body": pb.rotation_euler = (math.radians(rnd.uniform(-5, 8)), 0, math.radians(rnd.uniform(-10, 10)))

def dress(o):
    """random colours + random violations; returns (class id, gloves on?, hairnet on?)"""
    I = INFO[o.name]; reset_look(o); sl = o.material_slots
    if I["skin"] is not None: sl[I["skin"]].material = rnd.choice(POOL["skin"])
    for mi, c in I["cat"].items():
        if c == "hair": sl[mi].material = rnd.choice(POOL["hair"])
        elif kind(o) != "staff": sl[mi].material = rnd.choice(POOL["cloth"])
    cls = STAFF_CLASS.get(o.name, CUST_CLASS.get(kind(o), 0))
    gloves = bool(I["glove"]); net = bool(I["hairnet"])
    if kind(o) == "staff":
        if gloves and rnd.random() < 0.18:
            for i in I["glove"]: sl[i].material = sl[I["skin"]].material
            gloves = False
        if net and rnd.random() < 0.2:
            for i in I["hairnet"]: sl[i].material = INVIS
            net = False
        if cls != 11 and rnd.random() < 0.07:        # personal clothes instead of the uniform
            for i in I["uniform"]: sl[i].material = INVIS
            for i in I["shirts"]: sl[i].material = rnd.choice(POOL["cloth"])
            if rnd.random() < 0.5:
                for i in I["hairnet"]: sl[i].material = INVIS
                net = False
            cls = 11
    return cls, gloves, net

names_now = set()
def place(n_people):
    placed = []; names_now.clear()
    want = []
    for _ in range(n_people):
        k = rnd.choices(["staff", "regular", "CHILD", "ELDER", "WHEELCHAIR", "BLIND"], [0.42, 0.22, 0.09, 0.09, 0.09, 0.09])[0]
        cand = [o for o in pools[k] if o.name not in names_now and o not in want]
        if k == "staff":    # violator models only ~20% of the time (random violations are added in dress())
            viol = rnd.random() < 0.2
            cand = [o for o in cand if ("VIOL" in o.name) == viol] or cand
        if cand: want.append(rnd.choice(cand))
    pts = []
    for o in want:
        for _ in range(40):
            u, v = rnd.uniform(0.04, 0.96), rnd.uniform(0.04, 0.8)
            org, d = cam_pixel_ray(u, v)
            loc, ob = ray(org, d, 14)
            if loc is None or loc.z > 0.06 or (loc - org).length < 1.0: continue
            if any((loc - p).length < 0.75 for p in pts): continue
            z = floor_ok(loc)
            if z is None: continue
            a = o.parent; a.location = Vector((loc.x, loc.y, z)); a.rotation_euler = (0, 0, rnd.uniform(0, 2 * math.pi))
            s = rnd.uniform(0.92, 1.08); a.scale = (s, s, s)
            o.hide_render = False; a.hide_render = False
            pts.append(loc); placed.append(o); names_now.add(o.name)
            break
    return placed

CUR = {}
def snapshot(people):
    """world-space vertices + a BVH per placed character (for occlusion between people)"""
    CUR.clear(); d = dg()
    for o in people:
        ev = o.evaluated_get(d); me = ev.to_mesh(); mw = ev.matrix_world; me.calc_loop_triangles()
        W = [mw @ v.co for v in me.vertices]
        CUR[o.name] = (W, BVHTree.FromPolygons(W, [list(t.vertices) for t in me.loop_triangles]))
        ev.to_mesh_clear()

def bbox(o, vids, origin, check):
    """2D bbox (normalised, y down) from vertices that the camera can see"""
    W = CUR[o.name][0]; others = [b for n, (_, b) in CUR.items() if n != o.name]
    xs = []; ys = []; seen = 0; tot = 0
    for i in vids:
        if i >= len(W): continue
        w = W[i]; tot += 1
        p = world_to_camera_view(sc, cam, w)
        if p.z <= 0 or not (-0.02 <= p.x <= 1.02 and -0.02 <= p.y <= 1.02): continue
        if check:
            d = w - origin; L = d.length; dn = d / L
            h = STATIC.ray_cast(origin, dn, L)
            if h[0] is not None and h[3] < L - 0.03: continue
            if any((lambda r: r[0] is not None and r[3] < L - 0.03)(b.ray_cast(origin, dn, L)) for b in others): continue
        seen += 1; xs.append(min(max(p.x, 0), 1)); ys.append(min(max(1 - p.y, 0), 1))
    if not xs: return None, 0
    return (min(xs), min(ys), max(xs), max(ys)), seen / max(tot, 1)

# ------------------------------------------------------------------ main loop
park_all()
stats = {c: 0 for c in CLASSES}; t0 = time.time(); made = 0; modes = {}
prog = os.path.join(OUT, f"progress_{START}.json")
i = START; tries = 0
while made < COUNT:
    tries += 1
    if tries > COUNT * 20: print("too many failed tries", flush=True); break
    park_all()
    for o in chars: reset_look(o)
    if set_camera() is None: print("no camera", flush=True); continue
    bpy.context.view_layer.update()      # camera matrix_world must be current before casting rays through it
    mode = lighting(); modes[mode] = modes.get(mode, 0) + 1
    n = 0 if rnd.random() < 0.04 else rnd.choices([1, 2, 3, 4, 5, 6, 7], [1, 2, 3, 3, 3, 2, 1])[0]
    people = place(n) if n else []
    if n and not people: print("nobody placed", flush=True); continue
    labels = []
    org = cam.matrix_world.translation.copy()
    for o in people:
        cls, gloves, net = dress(o); random_pose(o)
    bpy.context.view_layer.update(); _DG[0] = bpy.context.evaluated_depsgraph_get()
    snapshot(people)
    for o in people:
        I = INFO[o.name]
        cls = STAFF_CLASS.get(o.name, CUST_CLASS.get(kind(o), 0))
        # class may have been changed by dress(): read it back from the slots
        if kind(o) == "staff" and I["uniform"] and o.material_slots[I["uniform"][0]].material == INVIS: cls = 11
        b, vis = bbox(o, I["all_v"], org, True)
        if "--debug" in argv: print("  person", o.name, "vis", round(vis, 2), b and [round(x, 3) for x in b], flush=True)
        if b is None or vis < 0.12 or (b[2] - b[0]) * RES_X < 6 or (b[3] - b[1]) * RES_Y < 12: continue
        labels.append((cls, b))
        if I["hairnet_v"] and o.material_slots[I["hairnet"][0]].material != INVIS:
            hb, hv = bbox(o, I["hairnet_v"][::2], org, True)
            if hb and hv > 0.25 and (hb[2] - hb[0]) * RES_X >= 4: labels.append((12, hb))
        for hv_ids in I["hands"]:
            gl = bool(I["glove"]) and o.material_slots[I["glove"][0]].material.name.startswith("U_Glove")
            hb, hv = bbox(o, hv_ids[::2], org, True)
            if hb and hv > 0.3 and (hb[2] - hb[0]) * RES_X >= 4 and (hb[3] - hb[1]) * RES_Y >= 4:
                labels.append((13 if gl else 14, hb))
    split = "val" if rnd.random() < 0.12 else "train"
    name = f"cafe_{i:05d}"
    sc.render.filepath = os.path.join(OUT, "images", split, name + ".jpg")
    tr = time.time()
    if "--norender" not in argv: bpy.ops.render.render(write_still=True)
    if "--debug" in argv: print("DBG", made, "people", [o.name for o in people], "labels", [(CLASSES[c], round((b[2]-b[0])*RES_X), round((b[3]-b[1])*RES_Y)) for c, b in labels], flush=True)
    if made < 3: print(f"render {time.time() - tr:.1f}s, people {len(people)}, labels {len(labels)}", flush=True)
    with open(os.path.join(OUT, "labels", split, name + ".txt"), "w") as f:
        for c, (x0, y0, x1, y1) in labels:
            f.write(f"{c} {(x0 + x1) / 2:.6f} {(y0 + y1) / 2:.6f} {x1 - x0:.6f} {y1 - y0:.6f}\n"); stats[CLASSES[c]] += 1
    made += 1; i += 1
    if made % 10 == 0 or made == COUNT:
        el = time.time() - t0
        json.dump(dict(done=made, total=COUNT, sec_per_img=round(el / made, 2), eta_min=round(el / made * (COUNT - made) / 60, 1),
                       boxes=stats, lighting=modes), open(prog, "w"), indent=1)
        print(f"{made}/{COUNT}  {el / made:.2f}s/img", flush=True)

with open(os.path.join(OUT, "data.yaml"), "w") as f:
    f.write(f"path: {OUT}\ntrain: images/train\nval: images/val\nnc: {len(CLASSES)}\nnames:\n")
    for k, c in enumerate(CLASSES): f.write(f"  {k}: {c}\n")
with open(os.path.join(OUT, "classes.txt"), "w") as f: f.write("\n".join(CLASSES) + "\n")
print("DONE", made, stats)
