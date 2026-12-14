# spill_models.py — انسكاب قهوة واقعي: بقعة غير منتظمة لامعة + نقاط + كاسة ورق مقلوبة (فيها خط قهوة طالع منها).
# blender -b --factory-startup --python spill_models.py
# بيصدّر: Resources/SpillPuddle.fbx (بقعة الأرض) + Resources/KnockedCup.fbx (كاسة عالجنب + سيلان صغير) + معاينة
import bpy, bmesh, math, os, random
from mathutils import Vector, noise

random.seed(7)
HERE = os.path.dirname(os.path.abspath(__file__))
RES = r"F:\UserFiles\Desktop\Cafe_Unity_Sim\Cafe_Unity_Sim\Assets\Resources"
OUT_BLEND = os.path.join(HERE, "props", "Spill.blend")
OUT_PNG = r"F:\UserFiles\Desktop\Cafe_Unity_Sim\preview_spill.png"
os.makedirs(os.path.dirname(OUT_BLEND), exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene

def mat(name, rgb, rough):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1); b.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*rgb, 1); m.roughness = rough
    return m

M_COFFEE = mat("Spill_Coffee", (0.20, 0.10, 0.035), 0.08)      # قهوة: غامق ولامع
M_CUP = mat("Spill_CupPaper", (0.95, 0.94, 0.90), 0.6)
M_SLEEVE = mat("Spill_CupSleeve", (0.55, 0.38, 0.22), 0.8)
M_LID = mat("Spill_CupLid", (0.12, 0.12, 0.13), 0.4)

def blob(bm, cx, cy, r, segs=40, rough=0.45, z=0.0, h=0.003, seed=0.0):
    """بقعة غير منتظمة بحافة مدوّرة (سماكة h)"""
    top, bot = [], []
    for i in range(segs):
        a = 2 * math.pi * i / segs
        n = noise.noise(Vector((math.cos(a) * 1.6 + seed, math.sin(a) * 1.6 + seed, seed)))
        k = 1 + rough * n + 0.18 * math.sin(3 * a + seed) + 0.1 * math.sin(5 * a + 2 * seed)
        x, y = cx + r * k * math.cos(a), cy + r * k * math.sin(a)
        top.append(bm.verts.new((x, y, z + h))); bot.append(bm.verts.new((x, y, z)))
    c = bm.verts.new((cx, cy, z + h * 1.4))           # نص البقعة منفوخ شوي (توتر سطحي)
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((c, top[i], top[j]))
        bm.faces.new((top[i], bot[i], bot[j], top[j]))

def mesh_obj(name, bm, mats):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    for p in me.polygons: p.use_smooth = True
    for m in mats: me.materials.append(m)
    o = bpy.data.objects.new(name, me); sc.collection.objects.link(o); return o

# ---------- بقعة الأرض: وحدة كبيرة + 2 أصغر ملزقين + نقاط متناثرة
bm = bmesh.new()
blob(bm, 0, 0, 0.24, 48, 0.5, seed=1.3)
blob(bm, 0.22, 0.10, 0.10, 28, 0.4, seed=4.1)
blob(bm, -0.18, -0.14, 0.08, 24, 0.4, seed=7.7)
for k in range(9):
    a = random.uniform(0, 2 * math.pi); d = random.uniform(0.36, 0.62)
    blob(bm, d * math.cos(a), d * math.sin(a), random.uniform(0.012, 0.035), 12, 0.3, seed=k * 3.1, h=0.002)
puddle = mesh_obj("SpillPuddle", bm, [M_COFFEE])

# ---------- كاسة ورق 12oz مقلوبة على جنبها + سيلان من تمها
def cup_profile():
    return [(0.028, 0.0), (0.030, 0.004), (0.037, 0.06), (0.040, 0.105), (0.043, 0.112)]

def lathe(bm, prof, segs, mi_list):
    rings = []
    for r, z in prof:
        rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / segs), r * math.sin(2 * math.pi * i / segs), z)) for i in range(segs)])
    faces = []
    for k in range(len(rings) - 1):
        for i in range(segs):
            j = (i + 1) % segs
            f = bm.faces.new((rings[k][i], rings[k][j], rings[k + 1][j], rings[k + 1][i])); f.material_index = mi_list[k]; faces.append(f)
    f = bm.faces.new(list(reversed(rings[0]))); f.material_index = 0
    return rings

bm = bmesh.new()
lathe(bm, cup_profile(), 20, [0, 1, 1, 0])          # ورق / كم كرتون بالنص / ورق
lid = [(0.043, 0.112), (0.044, 0.118), (0.036, 0.124), (0.0, 0.126)]
rings = []
for r, z in lid:
    rings.append([bm.verts.new((max(r, 1e-4) * math.cos(2 * math.pi * i / 20), max(r, 1e-4) * math.sin(2 * math.pi * i / 20), z)) for i in range(20)])
for k in range(len(rings) - 1):
    for i in range(20):
        j = (i + 1) % 20
        f = bm.faces.new((rings[k][i], rings[k][j], rings[k + 1][j], rings[k + 1][i])); f.material_index = 2
# الكاسة على جنبها: لفها 90° حوالين X وارفعها لتقعد عالسطح
bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=__import__("mathutils").Matrix.Rotation(math.radians(-90), 3, 'X'))
for v in bm.verts: v.co.z += 0.040
cup_bm = bm
cup = mesh_obj("KnockedCup", cup_bm, [M_CUP, M_SLEEVE, M_LID])
# سيلان قهوة من تم الكاسة عالطاولة
bm = bmesh.new()
blob(bm, 0.0, 0.20, 0.07, 32, 0.45, seed=2.2, h=0.002)
blob(bm, 0.0, 0.13, 0.03, 16, 0.3, seed=5.5, h=0.002)
trickle = mesh_obj("KnockedCup_Spill", bm, [M_COFFEE])
trickle.parent = cup

bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)

def export(objs, path):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs: o.select_set(True)
    bpy.ops.export_scene.fbx(filepath=path, use_selection=True, object_types={'MESH'},
                             apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y',
                             mesh_smooth_type='FACE', add_leaf_bones=False, bake_anim=False)
export([puddle], os.path.join(RES, "SpillPuddle.fbx"))
export([cup, trickle], os.path.join(RES, "KnockedCup.fbx"))

# معاينة: البقعة عالأرض والكاسة جنبها
cup.location = (0.55, -0.15, 0)
fl = bpy.data.meshes.new("Floor"); bmf = bmesh.new(); bmesh.ops.create_grid(bmf, x_segments=1, y_segments=1, size=1.5); bmf.to_mesh(fl); bmf.free()
fo = bpy.data.objects.new("Floor", fl); sc.collection.objects.link(fo); fl.materials.append(mat("Floor", (0.62, 0.5, 0.38), 0.7)); fo.location.z = -0.0005
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); sc.collection.objects.link(cam)
cam.location = (0.9, -1.3, 1.0); cam.rotation_euler = (Vector((0.1, 0, 0)) - cam.location).to_track_quat('-Z', 'Y').to_euler(); sc.camera = cam
L = bpy.data.lights.new("Sun", 'SUN'); L.energy = 4; lo = bpy.data.objects.new("Sun", L); lo.rotation_euler = (math.radians(40), math.radians(15), math.radians(30)); sc.collection.objects.link(lo)
w = bpy.data.worlds.new("W"); w.color = (0.6, 0.6, 0.65); sc.world = w
sc.render.engine = 'BLENDER_WORKBENCH'; sc.display.shading.color_type = 'MATERIAL'; sc.display.shading.show_specular_highlight = True
sc.render.resolution_x, sc.render.resolution_y = 640, 420; sc.render.filepath = OUT_PNG
bpy.ops.render.render(write_still=True)
print("SPILL_OK", len(puddle.data.polygons), len(cup.data.polygons))
