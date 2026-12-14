# round2_display_baristacam.py (14 Dec): ثلاجة عرض فيها منتجات المنيو الحقيقية + يافطات أهدى + كاميرا 14 على الباريستا
# تشغيل: blender -b Cafe_v2.blend --python round2_display_baristacam.py   (بيحفظ). بيتشغّل أكثر من مرة بدون تكرار.
import bpy, bmesh, math, os
from mathutils import Vector

SC = bpy.context.scene
def coll(n):
    c = bpy.data.collections.get(n)
    if not c: c = bpy.data.collections.new(n); SC.collection.children.link(c)
    return c
def mat(name, rgb, alpha=None, emit=None, metal=0.0, rough=0.5):
    m = bpy.data.materials.get(name)
    if not m:
        m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1); b.inputs["Metallic"].default_value = metal; b.inputs["Roughness"].default_value = rough
    if alpha is not None: b.inputs["Alpha"].default_value = alpha
    if emit: b.inputs["Emission Color"].default_value = (*emit, 1); b.inputs["Emission Strength"].default_value = 1.5
    m.diffuse_color = (*rgb, alpha if alpha is not None else 1)
    return m
def kill(prefixes):
    for o in [o for o in bpy.data.objects if o.name.startswith(prefixes)]: bpy.data.objects.remove(o, do_unlink=True)
def boxes(name, c, bxs, material):
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    for x0, x1, y0, y1, z0, z1 in bxs:
        r = bmesh.ops.create_cube(bm, size=1.0)
        for v in r["verts"]:
            v.co = Vector(((x0 + x1) / 2 + v.co.x * (x1 - x0), (y0 + y1) / 2 + v.co.y * (y1 - y0), (z0 + z1) / 2 + v.co.z * (z1 - z0)))
    bm.to_mesh(me); bm.free(); me.materials.append(material)
    o = bpy.data.objects.new(name, me); c.objects.link(o); return o

BAR = coll("Bar")
STEEL = bpy.data.materials.get("M_Steel") or mat("M_Steel", (0.7, 0.7, 0.72), metal=0.8, rough=0.3)
GLASS = mat("M_DisplayGlass", (0.85, 0.92, 0.95), alpha=0.12, rough=0.05)
LED = mat("M_DisplayLED", (1.0, 0.92, 0.75), emit=(1.0, 0.9, 0.7))
WOODB = bpy.data.materials.get("M_CounterWood") or mat("M_CounterWood", (0.35, 0.2, 0.1))
TAG = mat("M_PriceTag", (0.95, 0.95, 0.92))
DARK = mat("M_SignDark", (0.12, 0.12, 0.13), rough=0.6)

# ---------------- 1) ثلاجة العرض: نشيل القديم (قزاز صلب + قناني + اسطوانات) ونعمل خزانة مرتبة
kill(("Bar_Display_", "Disp_"))
X0, X1, Y0, Y1 = 9.46, 10.06, 11.65, 12.25
boxes("Disp_Base", BAR, [(X0, X1, Y0, Y1, 1.05, 1.16)], WOODB)
boxes("Disp_Frame", BAR, [(X0, X0 + 0.02, Y0, Y0 + 0.02, 1.16, 1.82), (X1 - 0.02, X1, Y0, Y0 + 0.02, 1.16, 1.82),
                          (X0, X0 + 0.02, Y1 - 0.02, Y1, 1.16, 1.82), (X1 - 0.02, X1, Y1 - 0.02, Y1, 1.16, 1.82)], STEEL)
boxes("Disp_Top", BAR, [(X0, X1, Y0, Y1, 1.82, 1.85)], STEEL)
boxes("Disp_LED", BAR, [(X0 + 0.05, X1 - 0.05, Y0 + 0.05, Y0 + 0.08, 1.805, 1.82), (X0 + 0.05, X1 - 0.05, Y0 + 0.05, Y0 + 0.08, 1.475, 1.485)], LED)
boxes("Disp_Shelf", BAR, [(X0 + 0.02, X1 - 0.02, Y0 + 0.02, Y1 - 0.02, 1.47, 1.475)], GLASS)
# ألواح قزاز رقيقة (قدّام + جوانب)، والخلف مفتوح للباريستا
boxes("Disp_Glass", BAR, [(X0 + 0.02, X1 - 0.02, Y0, Y0 + 0.008, 1.16, 1.82), (X0, X0 + 0.008, Y0 + 0.02, Y1 - 0.02, 1.16, 1.82),
                          (X1 - 0.008, X1, Y0 + 0.02, Y1 - 0.02, 1.16, 1.82)], GLASS)

# المنتجات الحقيقية من Menu_Unified.blend (نفس موديلات المنيو)
ROWS = {  # (z سطح الرف, [صف قدّام], [صف ورا])
    1.16: (["cheesecake_std_cold", "chocolate_cake_std_room", "red_velvet_cake"], ["tiramisu", "kunafa_nabulsia_std_warm", "brownie_std_warm"]),
    1.475: (["donut", "croissant_cheese_std_warm", "muffin_chocolate_std_room"], ["croissant_zaatar_std_warm", "cupcakes", "cookie_choc_chip_std_room"]),
}
need = sorted({n for f, b in ROWS.values() for n in f + b})
mpath = os.path.join(os.path.dirname(bpy.data.filepath), "Menu_Unified.blend")
with bpy.data.libraries.load(mpath, link=False) as (src, dst):
    dst.objects = [n for n in need if n in src.objects]
lib = {o.name.split(".")[0]: o for o in dst.objects if o}
cols = [X0 + 0.115, (X0 + X1) / 2, X1 - 0.115]
tags = []
for z, (front, back) in ROWS.items():
    for row, y in ((front, Y0 + 0.17), (back, Y1 - 0.17)):
        for i, n in enumerate(row):
            s = lib.get(n)
            if not s: continue
            o = s.copy(); o.data = s.data; o.name = "Disp_Item_" + n; o.parent = None
            bb = [Vector(c) for c in s.bound_box]
            size = max(max(v.x for v in bb) - min(v.x for v in bb), max(v.y for v in bb) - min(v.y for v in bb))
            k = min(1.0, 0.165 / max(size, 1e-3)) * (s.scale.x or 1)
            o.scale = (k, k, k); o.rotation_euler = s.rotation_euler
            BAR.objects.link(o); bpy.context.view_layer.update()
            wb = [o.matrix_world @ Vector(c) for c in o.bound_box]
            cx = (min(v.x for v in wb) + max(v.x for v in wb)) / 2; cy = (min(v.y for v in wb) + max(v.y for v in wb)) / 2; mz = min(v.z for v in wb)
            o.location += Vector((cols[i] - cx, y - cy, z + 0.002 - mz))
            if row is front: tags.append((cols[i] - 0.03, cols[i] + 0.03, Y0 + 0.03, Y0 + 0.035, z + 0.005, z + 0.04))
for o in dst.objects:
    if o and o.users_collection == (): bpy.data.objects.remove(o, do_unlink=True)
boxes("Disp_PriceTags", BAR, tags, TAG)

# ---------------- 2) يافطات أهدى (مش مضيئة وأصغر)
SIGNW = bpy.data.materials.get("M_SignWhite")
def restyle(name, scale, material, backing=None):
    o = bpy.data.objects.get(name)
    if not o: return
    o.scale = (scale, scale, scale)
    o.data.materials.clear(); o.data.materials.append(material)
restyle("Sign_Pass", 0.6, DARK)
restyle("Sign_Pass_Kitchen", 0.6, DARK)
kill(("Pass_SignBoard",))
boxes("Pass_SignBoard", BAR, [(9.75, 10.6, 13.38, 13.395, 2.24, 2.46)], mat("M_SignBoard", (0.85, 0.75, 0.55)))
p = bpy.data.objects.get("Sign_Pass")
if p: p.location.y = 13.37

# ---------------- 3) كاميرا 14: منطقة الباريستا (من سقف الصالة، قدّام الكاونتر)
CAMS = coll("Cameras")
kill(("Cam_Barista", "CCTV_Barista"))
src = bpy.data.objects.get("Cam_Cashier")
cd = src.data.copy() if src else bpy.data.cameras.new("Cam_Barista")
cd.name = "Cam_Barista"; cd.sensor_fit = 'VERTICAL'; cd.sensor_height = 24.0
cd.lens = 12.0 / math.tan(math.radians(60 / 2))            # vFOV 58
cam = bpy.data.objects.new("Cam_Barista", cd); CAMS.objects.link(cam)
cpos, ctgt = Vector((8.7, 10.3, 2.85)), Vector((8.8, 12.9, 1.0))   # من سقف الصالة قدّام الكاونتر: الباريستا من قدّام + البار الخلفي
cam.location = cpos; cam.rotation_euler = (ctgt - cpos).to_track_quat('-Z', 'Y').to_euler()
d = (ctgt - cpos).normalized(); bc = cpos - d * 0.12
boxes("CCTV_Barista", CAMS, [(bc.x - 0.06, bc.x + 0.06, bc.y - 0.06, bc.y + 0.06, bc.z - 0.06, min(2.98, bc.z + 0.06))],
      bpy.data.materials.get("M_Ceiling") or mat("M_Ceiling", (0.9, 0.9, 0.9)))

bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
print("DONE round2", len([o for o in bpy.data.objects if o.name.startswith("Disp_Item_")]), "items")
