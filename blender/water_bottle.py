# water_bottle.py — عبوة مياه 500 مل (low-poly) لطاولات الكافيه. النادل بيحطها أول ما يقعد الزبون.
# تشغيل: blender -b --factory-startup --python water_bottle.py
# بيحفظ: Blender\props\WaterBottle.blend + Unity Assets\Resources\WaterBottle.fbx + معاينة PNG
import bpy, bmesh, math, os
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_BLEND = os.path.join(HERE, "props", "WaterBottle.blend")
OUT_FBX = r"F:\UserFiles\Desktop\Cafe_Unity_Sim\Cafe_Unity_Sim\Assets\Resources\WaterBottle.fbx"
OUT_PNG = r"F:\UserFiles\Desktop\Cafe_Unity_Sim\preview_water_bottle.png"
os.makedirs(os.path.dirname(OUT_BLEND), exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

def mat(name, rgb, rough=0.35, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Alpha"].default_value = alpha
    m.diffuse_color = (*rgb, 1)
    return m

M_PLASTIC = mat("Bottle_Plastic", (0.70, 0.86, 0.97), 0.15)
M_CAP = mat("Bottle_Cap", (0.08, 0.32, 0.75), 0.5)
M_LABEL = mat("Bottle_Label", (0.95, 0.97, 1.0), 0.6)
M_LABEL_BAND = mat("Bottle_LabelBand", (0.10, 0.45, 0.85), 0.6)

def lathe(name, profile, segs=16, material=None):
    """profile: [(r, z)] من تحت لفوق؛ بيلف حوالين Z"""
    bm = bmesh.new()
    rings = []
    for r, z in profile:
        ring = []
        for i in range(segs):
            a = 2 * math.pi * i / segs
            ring.append(bm.verts.new((r * math.cos(a), r * math.sin(a), z)))
        rings.append(ring)
    for k in range(len(rings) - 1):
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((rings[k][i], rings[k][j], rings[k + 1][j], rings[k + 1][i]))
    bm.faces.new(list(reversed(rings[0])))          # القاع
    bm.faces.new(rings[-1])                         # الغطا
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    for p in me.polygons: p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    if material: me.materials.append(material)
    return ob

R = 0.032
body = lathe("Bottle_Body", [
    (R * 0.80, 0.000), (R * 0.97, 0.004), (R, 0.012),
    (R, 0.045), (R * 0.93, 0.055), (R, 0.065),          # حزوز الإمساك
    (R, 0.135), (R * 0.97, 0.150), (R * 0.80, 0.172),
    (R * 0.50, 0.190), (0.0135, 0.198), (0.0135, 0.205)], 18, M_PLASTIC)
label = lathe("Bottle_Label", [(R * 1.012, 0.075), (R * 1.012, 0.128)], 18, M_LABEL)
band = lathe("Bottle_LabelBand", [(R * 1.016, 0.092), (R * 1.016, 0.110)], 18, M_LABEL_BAND)
cap = lathe("Bottle_Cap", [(0.0150, 0.203), (0.0152, 0.206), (0.0152, 0.221), (0.0140, 0.223)], 14, M_CAP)

# دمج بقطعة وحدة (أخف ليونيتي) مع الحفاظ على المواد
bpy.ops.object.select_all(action='DESELECT')
for o in (body, label, band, cap): o.select_set(True)
bpy.context.view_layer.objects.active = body
bpy.ops.object.join()
body.name = "WaterBottle"
body.data.name = "WaterBottle"

bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
bpy.ops.export_scene.fbx(filepath=OUT_FBX, use_selection=False, object_types={'MESH'},
                         apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y',
                         mesh_smooth_type='FACE', add_leaf_bones=False, bake_anim=False)

# معاينة
cam_data = bpy.data.cameras.new("Cam"); cam = bpy.data.objects.new("Cam", cam_data); scene.collection.objects.link(cam)
cam.location = (0.32, -0.32, 0.22); cam.rotation_euler = (math.radians(78), 0, math.radians(45))
cam_data.lens = 70
scene.camera = cam
light = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", 'SUN')); light.rotation_euler = (math.radians(45), 0, math.radians(30)); scene.collection.objects.link(light)
light.data.energy = 3
scene.world = bpy.data.worlds.new("W"); scene.world.color = (0.9, 0.9, 0.9)
scene.render.engine = 'BLENDER_WORKBENCH'
scene.display.shading.color_type = 'MATERIAL'
scene.display.shading.light = 'STUDIO'
scene.render.resolution_x = scene.render.resolution_y = 480
scene.render.filepath = OUT_PNG
bpy.ops.render.render(write_still=True)
tris = sum(len(p.vertices) - 2 for p in body.data.polygons)
print("WATER_BOTTLE_OK", OUT_FBX, "tris", tris, "height", round(max(v.co.z for v in body.data.vertices), 3))
