# ============================================================
#  Smart Café OS — محاكي المحل في Blender
#  بيعمل صور من "كاميرا" المحل + ملف الحقيقة (ground_truth.json):
#  كم طاولة، وين كل طاولة بالصورة، كم كرسي، ومين عليها ناس.
#  بعدها test_with_blender.py بيقارن شو شاف الذكاء الاصطناعي مع الحقيقة.
#
#  التشغيل:
#    - من داخل Blender: تبويب Scripting ← Open ← هالملف ← Run Script
#    - أو من الطرفية:   blender -b -P blender_cafe_sim.py
#
#  وضعين:
#    MODE = "generate": يبني محل عشوائي (أحسن بملف Blender فاضي)
#    MODE = "existing": يستخدم المحل اللي عملته بإيدك. سمّي الأشياء:
#        Table...  للطاولات،  Chair...  للكراسي،  Person...  للناس
#        (الأجزاء الداخلية لازم تكون children للطاولة/الكرسي/الشخص)
# ============================================================
import bpy, bmesh, json, math, os, random
from mathutils import Vector, Matrix
from bpy_extras.object_utils import world_to_camera_view

# ---------------- الإعدادات ----------------
MODE           = "generate"
OUT_DIR        = os.path.join(os.path.expanduser("~"), "Desktop", "cafe_sim")
N_SCENES       = 6          # كم صورة (كل صورة ترتيب مختلف) — للوضع generate
TABLES_MIN     = 3
TABLES_MAX     = 8
OCCUPIED_RATIO = 0.5        # نسبة الطاولات اللي عليها ناس
EXISTING_FRAMES = [1]       # للوضع existing: أي فريمات تنعمل (إذا في حركة)
RES_X, RES_Y   = 1280, 720
SAMPLES        = 32         # أعلى = أوضح وأبطأ
SEED           = 7
NEAR_TABLE_M   = 1.2        # كرسي/شخص أبعد من هيك عن الطاولة ما بينحسب إلها

# موديلات واقعية (اختياري) .glb / .gltf / .fbx / .obj — فاضي = أشكال بسيطة
# الأشكال البسيطة ممكن YOLO ما يتعرف عليها منيح؛ الموديلات الواقعية أدق بكتير.
ASSETS = {
    "table":  {"path": "", "height": 0.75, "yaw": 0},
    "chair":  {"path": "", "height": 0.90, "yaw": 0},
    "person": {"path": "", "height": 1.30, "yaw": 0},   # شخص قاعد
}

ROOM_COL, LAYOUT_COL = "CafeSim_Room", "CafeSim_Layout"
ROOM_W, ROOM_D, ROOM_H = 10.0, 8.0, 3.0
GRID = [(x, y) for x in (2.6, 4.9, 7.2, 9.0) for y in (2.4, 4.5, 6.6)]


# ---------------- أدوات عامة ----------------
def collection(name):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    return col


def clear_collection(name):
    col = bpy.data.collections.get(name)
    if col:
        for o in list(col.all_objects):
            bpy.data.objects.remove(o, do_unlink=True)


def material(name, rgb, rough=0.6):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    return m


def add_mesh(name, kind, size, loc, col, mat=None, parent=None, rot=(0, 0, 0)):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    if kind == "cube":
        bmesh.ops.create_cube(bm, size=1.0)
    elif kind == "cyl":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=0.5, radius2=0.5, depth=1.0)
    else:
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=0.5)
    bm.to_mesh(me)
    bm.free()
    if mat:
        me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    ob.scale, ob.location, ob.rotation_euler = size, loc, rot
    col.objects.link(ob)
    if parent:
        ob.parent = parent
    return ob


def add_empty(name, loc, yaw, col):
    ob = bpy.data.objects.new(name, None)
    ob.location, ob.rotation_euler = (*loc, 0), (0, 0, yaw)
    col.objects.link(ob)
    return ob


_LOADED = {}


def load_asset(kind):
    """يستورد الموديل مرة وحدة ويخليه جاهز للنسخ. يعيد (collection, scale) أو None."""
    a = ASSETS[kind]
    if not a["path"]:
        return None
    if kind in _LOADED:
        return _LOADED[kind]
    before = set(bpy.data.objects)
    ext = os.path.splitext(a["path"])[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=a["path"])
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=a["path"])
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=a["path"])
    else:
        raise ValueError(f"صيغة غير مدعومة: {a['path']}")
    new = [o for o in bpy.data.objects if o not in before]
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in new if o.type == "MESH" for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    col = bpy.data.collections.new(f"Asset_{kind}")       # مش مربوطة بالمشهد: بس للنسخ
    for o in new:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        col.objects.link(o)
    col.instance_offset = Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z))
    _LOADED[kind] = (col, a["height"] / max(mx.z - mn.z, 1e-6))
    return _LOADED[kind]


def place_asset(kind, parent):
    loaded = load_asset(kind)
    if loaded is None:
        return False
    col, s = loaded
    ob = bpy.data.objects.new(f"{parent.name}_model", None)
    ob.instance_type, ob.instance_collection = "COLLECTION", col
    ob.scale = (s, s, s)
    ob.rotation_euler = (0, 0, math.radians(ASSETS[kind]["yaw"]))
    parent.users_collection[0].objects.link(ob)
    ob.parent = parent
    return True


# ---------------- بناء المحل ----------------
def build_room():
    clear_collection(ROOM_COL)
    col = collection(ROOM_COL)
    add_mesh("Room_Floor", "cube", (ROOM_W, ROOM_D, 0.02), (ROOM_W / 2, ROOM_D / 2, -0.01), col,
             material("Sim_Floor", (0.45, 0.33, 0.24), 0.5))
    wall = material("Sim_Wall", (0.85, 0.82, 0.76), 0.9)
    add_mesh("Room_WallBack", "cube", (ROOM_W, 0.1, ROOM_H), (ROOM_W / 2, ROOM_D, ROOM_H / 2), col, wall)
    add_mesh("Room_WallSide", "cube", (0.1, ROOM_D, ROOM_H), (ROOM_W, ROOM_D / 2, ROOM_H / 2), col, wall)
    add_mesh("Room_Counter", "cube", (3.0, 0.7, 1.05), (ROOM_W - 2.2, ROOM_D - 0.6, 0.525), col,
             material("Sim_Counter", (0.2, 0.2, 0.22), 0.4))

    for i, (x, y) in enumerate([(3, 2.5), (7, 2.5), (3, 6), (7, 6)]):
        ld = bpy.data.lights.new(f"Room_Light{i}", "AREA")
        ld.energy, ld.size = 250, 1.5
        lo = bpy.data.objects.new(f"Room_Light{i}", ld)
        lo.location = (x, y, ROOM_H - 0.05)
        col.objects.link(lo)
    sd = bpy.data.lights.new("Room_Sun", "SUN")
    sd.energy = 2.0
    so = bpy.data.objects.new("Room_Sun", sd)
    so.rotation_euler = (math.radians(50), 0, math.radians(30))
    col.objects.link(so)

    cd = bpy.data.cameras.new("Room_Camera")
    cd.lens = 18
    cam = bpy.data.objects.new("Room_Camera", cd)
    col.objects.link(cam)
    target = bpy.data.objects.new("Room_CamTarget", None)
    target.location = (ROOM_W * 0.6, ROOM_D * 0.55, 0.3)
    col.objects.link(target)
    t = cam.constraints.new("TRACK_TO")
    t.target, t.track_axis, t.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"
    bpy.context.scene.camera = cam
    return cam


def build_table(name, pos, yaw, col, rng):
    root = add_empty(name, pos, yaw, col)
    if place_asset("table", root):
        return root
    wood = material("Sim_Wood", (0.36, 0.22, 0.12), 0.5)
    if rng.random() < 0.5:   # طاولة مدورة
        add_mesh(f"{name}_top", "cyl", (0.85, 0.85, 0.04), (0, 0, 0.74), col, wood, root)
        add_mesh(f"{name}_leg", "cyl", (0.08, 0.08, 0.72), (0, 0, 0.36), col, wood, root)
        add_mesh(f"{name}_base", "cyl", (0.5, 0.5, 0.03), (0, 0, 0.015), col, wood, root)
    else:                    # طاولة مربعة
        add_mesh(f"{name}_top", "cube", (0.85, 0.85, 0.04), (0, 0, 0.74), col, wood, root)
        for sx in (-1, 1):
            for sy in (-1, 1):
                add_mesh(f"{name}_leg", "cube", (0.05, 0.05, 0.72), (0.37 * sx, 0.37 * sy, 0.36), col, wood, root)
    return root


def build_chair(name, pos, yaw, col):
    root = add_empty(name, pos, yaw, col)       # الكرسي بيطلّع باتجاه +Y المحلي
    if place_asset("chair", root):
        return root
    m = material("Sim_Chair", (0.12, 0.12, 0.13), 0.5)
    add_mesh(f"{name}_seat", "cube", (0.45, 0.45, 0.05), (0, 0, 0.45), col, m, root)
    add_mesh(f"{name}_back", "cube", (0.45, 0.05, 0.45), (0, -0.2, 0.7), col, m, root)
    for sx in (-1, 1):
        for sy in (-1, 1):
            add_mesh(f"{name}_leg", "cube", (0.04, 0.04, 0.45), (0.19 * sx, 0.19 * sy, 0.225), col, m, root)
    return root


SHIRTS = [(0.6, 0.1, 0.1), (0.1, 0.25, 0.55), (0.15, 0.45, 0.2), (0.85, 0.85, 0.85), (0.1, 0.1, 0.1), (0.8, 0.55, 0.1)]
SKINS = [(0.87, 0.67, 0.53), (0.68, 0.47, 0.33), (0.45, 0.3, 0.2), (0.95, 0.78, 0.66)]


def build_person(name, pos, yaw, col, rng):
    root = add_empty(name, pos, yaw, col)        # قاعد على الكرسي، وجهه لـ +Y
    if place_asset("person", root):
        return root
    shirt = material(f"Sim_Shirt{rng.randrange(len(SHIRTS))}", rng.choice(SHIRTS), 0.8)
    skin = material(f"Sim_Skin{rng.randrange(len(SKINS))}", rng.choice(SKINS), 0.6)
    pants = material("Sim_Pants", (0.12, 0.14, 0.2), 0.8)
    add_mesh(f"{name}_thighs", "cube", (0.38, 0.45, 0.16), (0, 0.06, 0.56), col, pants, root)
    for sx in (-1, 1):
        add_mesh(f"{name}_shin", "cube", (0.13, 0.13, 0.47), (0.1 * sx, 0.27, 0.25), col, pants, root)
        add_mesh(f"{name}_upperarm", "cyl", (0.1, 0.1, 0.32), (0.25 * sx, -0.1, 0.98), col, shirt, root)
        add_mesh(f"{name}_forearm", "cube", (0.09, 0.32, 0.09), (0.24 * sx, 0.1, 0.8), col, skin, root)
    add_mesh(f"{name}_torso", "cyl", (0.42, 0.26, 0.6), (0, -0.12, 0.92), col, shirt, root)
    add_mesh(f"{name}_neck", "cyl", (0.1, 0.1, 0.1), (0, -0.12, 1.25), col, skin, root)
    add_mesh(f"{name}_head", "sphere", (0.2, 0.23, 0.26), (0, -0.1, 1.42), col, skin, root)
    return root


def build_layout(rng):
    clear_collection(LAYOUT_COL)
    col = collection(LAYOUT_COL)
    n = rng.randint(TABLES_MIN, min(TABLES_MAX, len(GRID)))
    for ti, (gx, gy) in enumerate(rng.sample(GRID, n), start=1):
        pos = (gx + rng.uniform(-0.25, 0.25), gy + rng.uniform(-0.25, 0.25))
        yaw = rng.choice([0, math.pi / 4]) + rng.uniform(-0.1, 0.1)
        build_table(f"Table_{ti:02d}", pos, yaw, col, rng)
        seats = rng.choice([2, 2, 3, 4, 4])
        dirs = [0, math.pi, math.pi / 2, -math.pi / 2][:seats]
        busy = rng.random() < OCCUPIED_RATIO
        n_people = rng.randint(1, seats) if busy else 0
        for ci, a in enumerate(dirs, start=1):
            ang = yaw + a
            d = Vector((math.cos(ang), math.sin(ang)))
            cpos = (pos[0] + d.x * 0.65, pos[1] + d.y * 0.65)
            cyaw = math.atan2(d.x, -d.y)          # الكرسي وجهه للطاولة
            build_chair(f"Chair_{ti:02d}_{ci}", cpos, cyaw, col)
            if ci <= n_people:
                build_person(f"Person_{ti:02d}_{ci}", cpos, cyaw, col, rng)


# ---------------- الحقيقة (ground truth) ----------------
def world_corners(obj):
    pts = []
    if obj.type == "MESH":
        pts += [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    if obj.instance_type == "COLLECTION" and obj.instance_collection:
        base = obj.matrix_world @ Matrix.Translation(-obj.instance_collection.instance_offset)
        for o in obj.instance_collection.all_objects:
            if o.type == "MESH":
                pts += [base @ o.matrix_world @ Vector(c) for c in o.bound_box]
    for ch in obj.children:
        pts += world_corners(ch)
    return pts


def roots(prefix):
    p = prefix.lower()
    return [o for o in bpy.context.scene.objects
            if o.name.lower().startswith(p) and not o.hide_render
            and not (o.parent and o.parent.name.lower().startswith(p))]


def bbox_2d(scene, cam, pts):
    """مربع الشي بالصورة (0-1، من فوق-يسار) أو None إذا مش ظاهر."""
    co = [world_to_camera_view(scene, cam, p) for p in pts]
    co = [c for c in co if c.z > 0]
    if not co:
        return None
    xs, ys = [c.x for c in co], [1 - c.y for c in co]
    x1, x2 = max(0.0, min(xs)), min(1.0, max(xs))
    y1, y2 = max(0.0, min(ys)), min(1.0, max(ys))
    if x2 - x1 < 0.005 or y2 - y1 < 0.005:
        return None
    return [round(v, 4) for v in (x1, y1, x2, y2)]


def ground_truth(scene, cam, image):
    bpy.context.view_layer.update()
    tables = roots("Table")
    centers = []
    for t in tables:
        pts = world_corners(t)
        centers.append(sum(pts, Vector()) / len(pts) if pts else t.matrix_world.translation)

    def nearest(obj):
        pts = world_corners(obj)
        c = sum(pts, Vector()) / len(pts) if pts else obj.matrix_world.translation
        dists = [((c.xy - tc.xy).length, i) for i, tc in enumerate(centers)]
        d, i = min(dists, default=(1e9, None))
        return i if d <= NEAR_TABLE_M else None

    seats, people = [0] * len(tables), [0] * len(tables)
    for ch in roots("Chair"):
        i = nearest(ch)
        if i is not None:
            seats[i] += 1
    for p in roots("Person"):
        i = nearest(p)
        if i is not None:
            people[i] += 1

    out = []
    for i, t in enumerate(tables):
        bb = bbox_2d(scene, cam, world_corners(t))
        out.append({"name": t.name, "bbox": bb, "visible": bb is not None,
                    "seats": seats[i], "people": people[i], "occupied": people[i] > 0})
    return {"image": image, "n_tables": sum(t["visible"] for t in out),
            "n_people": len(roots("Person")), "tables": out}


# ---------------- الريندر ----------------
def setup_render(scene):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = SAMPLES
    scene.cycles.device = "CPU"
    scene.render.resolution_x, scene.render.resolution_y = RES_X, RES_Y
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    if scene.world is None:
        scene.world = bpy.data.worlds.new("World")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.8, 0.8, 0.8, 1)
        bg.inputs["Strength"].default_value = 0.5


def render(scene, path):
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("🖼️ ", path)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    scene = bpy.context.scene
    setup_render(scene)
    results = []

    if MODE == "generate":
        # إخفاء أي شي مش من المحاكي (متل المكعب الافتراضي)
        ours = {ROOM_COL, LAYOUT_COL}
        for o in scene.objects:
            if not any(c.name in ours for c in o.users_collection):
                o.hide_render = True
        cam = build_room()
        for i in range(1, N_SCENES + 1):
            rng = random.Random(SEED + i)
            build_layout(rng)
            cam.location = (0.4 + rng.uniform(0, 0.4), 0.4 + rng.uniform(0, 0.4), ROOM_H - 0.2)
            name = f"scene_{i:02d}.png"
            render(scene, os.path.join(OUT_DIR, name))
            results.append(ground_truth(scene, cam, name))
    else:
        cam = scene.camera
        if cam is None:
            raise RuntimeError("ما في كاميرا بالمشهد. حط كاميرا واعملها Active Camera.")
        for f in EXISTING_FRAMES:
            scene.frame_set(f)
            name = f"frame_{f:04d}.png"
            render(scene, os.path.join(OUT_DIR, name))
            results.append(ground_truth(scene, cam, name))

    with open(os.path.join(OUT_DIR, "ground_truth.json"), "w", encoding="utf-8") as fh:
        json.dump({"mode": MODE, "resolution": [RES_X, RES_Y], "scenes": results}, fh,
                  ensure_ascii=False, indent=2)
    print(f"✅ خلص: {len(results)} صورة + ground_truth.json في {OUT_DIR}")
    for r in results:
        busy = sum(t["occupied"] for t in r["tables"] if t["visible"])
        print(f"   {r['image']}: {r['n_tables']} طاولة ظاهرة، {busy} عليها ناس")


main()
