# smart_watch.py — ساعة ذكية صغيرة للموظفين (الوكيل بيبعتلهم المهام عليها).
# تشغيل: blender -b --factory-startup --python smart_watch.py
# المحور: السوار بيلف حوالين Y (اتجاه الإيد)، الشاشة لجهة +Z. يونيتي بيركبها عالرسغ (SmartWatch.cs).
import bpy, bmesh, math, os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_BLEND = os.path.join(HERE, "props", "SmartWatch.blend")
OUT_FBX = r"F:\UserFiles\Desktop\Cafe_Unity_Sim\Cafe_Unity_Sim\Assets\Resources\SmartWatch.fbx"
OUT_PNG = r"F:\UserFiles\Desktop\Cafe_Unity_Sim\preview_smart_watch.png"
os.makedirs(os.path.dirname(OUT_BLEND), exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene

def mat(name, rgb, rough=0.5, emit=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1); b.inputs["Roughness"].default_value = rough
    if emit: b.inputs["Emission Color"].default_value = (*rgb, 1); b.inputs["Emission Strength"].default_value = emit
    m.diffuse_color = (*rgb, 1)
    return m

M_BAND = mat("Watch_Band", (0.05, 0.05, 0.06), 0.7)
M_CASE = mat("Watch_Case", (0.18, 0.18, 0.2), 0.3)
M_SCREEN = mat("Watch_Screen", (0.05, 0.35, 0.9), 0.2, 1.0)

def obj(name, bm, m):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(m)
    o = bpy.data.objects.new(name, me); sc.collection.objects.link(o); return o

# السوار: حلقة بيضاوية حوالين Y (عرض 2 سم)
R, W, T, SEG = 0.032, 0.020, 0.004, 20
bm = bmesh.new(); rings = []
for k, (r, y) in enumerate([(R, -W / 2), (R, W / 2), (R + T, W / 2), (R + T, -W / 2)]):
    ring = [bm.verts.new((r * math.cos(2 * math.pi * i / SEG) * 1.15, y, r * math.sin(2 * math.pi * i / SEG))) for i in range(SEG)]
    rings.append(ring)
for k in range(4):
    a, b = rings[k], rings[(k + 1) % 4]
    for i in range(SEG):
        j = (i + 1) % SEG
        bm.faces.new((a[i], a[j], b[j], b[i]))
band = obj("SmartWatch_Band", bm, M_BAND)

# العلبة فوق السوار (+Z)
bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0)
for v in bm.verts: v.co.x *= 0.036; v.co.y *= 0.042; v.co.z *= 0.010; v.co.z += R + T + 0.005
case = obj("SmartWatch_Case", bm, M_CASE)

# الشاشة (بتضوي لما توصل مهمة)
bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
for v in bm.verts: v.co.x *= 0.030; v.co.y *= 0.036; v.co.z = R + T + 0.0102
screen = obj("SmartWatch_Screen", bm, M_SCREEN)

root = bpy.data.objects.new("SmartWatch", None); sc.collection.objects.link(root)
for o in (band, case, screen): o.parent = root

bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
bpy.ops.export_scene.fbx(filepath=OUT_FBX, use_selection=False, object_types={'MESH', 'EMPTY'},
                         apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y',
                         mesh_smooth_type='FACE', add_leaf_bones=False, bake_anim=False)

cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam")); sc.collection.objects.link(cam)
cam.location = (0.0, -0.16, 0.16); cam.rotation_euler = (math.radians(45), 0, 0); cam.data.lens = 60; sc.camera = cam
sc.render.engine = 'BLENDER_WORKBENCH'; sc.display.shading.color_type = 'MATERIAL'
sc.render.resolution_x = sc.render.resolution_y = 400; sc.render.filepath = OUT_PNG
bpy.ops.render.render(write_still=True)
print("SMART_WATCH_OK", OUT_FBX)
