# storage_break.py — المستودع: شيل الطبلية والكراتين من نص الممر + زاوية استراحة للموظفين (مقعد خشب بمخدات + كاسات + لوحة)
# blender -b Cafe_v2.blend --python storage_break.py      (re-runnable)
import bpy, bmesh, math
from mathutils import Vector

before = len(bpy.data.objects)
import os
_bk = bpy.data.filepath.replace("Cafe_v2.blend", "Cafe_v2_backup_before_break.blend")
if not os.path.exists(_bk): bpy.ops.wm.save_as_mainfile(filepath=_bk, copy=True)

for n in ["Storage_Pallet"] + [f"Storage_Delivery_Box_{i}" for i in range(4)]:
    o = bpy.data.objects.get(n)
    if o: bpy.data.objects.remove(o, do_unlink=True)
for o in [o for o in bpy.data.objects if o.name.startswith(("Break_", "MK_BreakSeat"))]:
    bpy.data.objects.remove(o, do_unlink=True)

col = bpy.data.collections.get("Storage") or bpy.context.scene.collection
mk_col = bpy.data.collections.get("Markers") or bpy.context.scene.collection

def mat(name, rgb, rough=0.6):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    if b: b.inputs["Base Color"].default_value = (*rgb, 1); b.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*rgb, 1)
    return m

WOOD = mat("Break_Wood", (0.42, 0.26, 0.14), 0.55)
METAL = mat("Break_Metal", (0.15, 0.15, 0.16), 0.35)
CUSH = mat("Break_Cushion", (0.12, 0.42, 0.40), 0.85)
MUG = mat("Break_Mug", (0.92, 0.92, 0.9), 0.4)
SIGN = mat("Break_Sign", (0.95, 0.75, 0.2), 0.5)

def box(name, loc, size, m, bevel=0.0):
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts: v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
    if bevel: bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=2, affect='EDGES')
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(m)
    o = bpy.data.objects.new(name, me); o.location = loc; col.objects.link(o); return o

# مقعد طوله 1.3م لاصق بالرف الشمالي (واجهته 15.5)، الممر (Y 14.8) بيضل فاضي
CX, CY, SEAT = 2.1, 15.27, 0.45
box("Break_Bench_Seat", (CX, CY, SEAT - 0.025), (1.3, 0.40, 0.05), WOOD, 0.008)
for dx in (-0.58, 0.58):
    for dy in (-0.16, 0.16):
        box(f"Break_Bench_Leg_{dx:+.0f}_{dy:+.0f}".replace("+", "p").replace("-", "m"), (CX + dx, CY + dy, (SEAT - 0.05) / 2), (0.04, 0.04, SEAT - 0.05), METAL)
box("Break_Bench_Rail", (CX, CY, 0.12), (1.2, 0.03, 0.03), METAL)
box("Break_Cushion_1", (CX - 0.32, CY, SEAT + 0.03), (0.55, 0.36, 0.06), CUSH, 0.02)
box("Break_Cushion_2", (CX + 0.32, CY, SEAT + 0.03), (0.55, 0.36, 0.06), CUSH, 0.02)
# كاسة شاي عطرف المقعد
bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.04, depth=0.09, location=(CX + 0.6, CY + 0.08, SEAT + 0.045))
m = bpy.context.active_object; m.name = "Break_Mug"; m.data.materials.append(MUG)
for c in m.users_collection: c.objects.unlink(m)
col.objects.link(m)
# لوحة "استراحة الموظفين" عالحيط الشرقي فوق المقعد (عالرف)
box("Break_Sign", (CX, 15.49, 2.32), (0.5, 0.02, 0.16), SIGN, 0.005)
t = bpy.data.curves.new("Break_SignText", 'FONT'); t.body = "STAFF BREAK"; t.size = 0.07; t.align_x = 'CENTER'; t.align_y = 'CENTER'
to = bpy.data.objects.new("Break_SignText", t); to.location = (CX, 15.475, 2.32); to.rotation_euler = (math.radians(90), 0, 0)
t.materials.append(METAL); col.objects.link(to)

# أماكن القعدة (يونيتي: الموظف بيقعد هون ووجهه للممر -Y)
for i, dx in enumerate((-0.32, 0.32), 1):
    e = bpy.data.objects.new(f"MK_BreakSeat_{i}", None); e.location = (CX + dx, CY, 0); e.empty_display_size = 0.2
    mk_col.objects.link(e)

bpy.ops.wm.save_mainfile()
print("BREAK_OK", before, "->", len(bpy.data.objects))
