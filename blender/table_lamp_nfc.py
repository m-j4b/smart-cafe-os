# table_lamp_nfc.py — على كل طاولة: لمبة صغيرة ديكور (Lamp_T<n> + Lamp_T<n>_Glow = نفس LED الأردوينو)
# + ستاند NFC صغير (NFC_Sign_T<n>). خفيف (أقل من 1000 مثلث للطاولة). بينعاد تشغيله بأمان.
import bpy, bmesh, math, re
from mathutils import Vector, Matrix

TOP = 0.742
col = bpy.data.collections.get("TableDecor")
if not col:
    col = bpy.data.collections.new("TableDecor"); bpy.context.scene.collection.children.link(col)

# امسح النسخة القديمة
for o in list(bpy.data.objects):
    if re.match(r'^(Lamp_T\d+|NFC_Sign_T\d+)', o.name):
        bpy.data.objects.remove(o, do_unlink=True)

def mat(name, rgb, emit=0.0, rough=0.5, metal=0.0, alpha=1.0):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    m.diffuse_color = (*rgb, alpha)
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emit > 0:
        b.inputs["Emission Color"].default_value = (*rgb, 1); b.inputs["Emission Strength"].default_value = emit
    if alpha < 1:
        b.inputs["Alpha"].default_value = alpha
        try: m.surface_render_method = 'BLENDED'
        except Exception: pass
    return m

M_BRASS = mat("Decor_LampBrass", (0.55, 0.4, 0.18), rough=0.35, metal=0.9)
M_GLOW  = mat("Decor_LampGlow", (0.4, 1.0, 0.45), emit=3.0, rough=0.2)
M_ACRYL = mat("Decor_NFC_Acrylic", (0.08, 0.08, 0.09), rough=0.25)
M_WHITE = mat("Decor_NFC_White", (0.95, 0.95, 0.95), rough=0.4)
M_BLUE  = mat("Decor_NFC_Blue", (0.1, 0.45, 0.95), emit=0.6, rough=0.4)

def mesh_obj(name, build, material, parent=None, loc=(0, 0, 0)):
    me = bpy.data.meshes.new(name); bm = bmesh.new(); build(bm); bm.to_mesh(me); bm.free()
    me.materials.append(material)
    for p in me.polygons: p.use_smooth = True
    o = bpy.data.objects.new(name, me); col.objects.link(o)
    o.location = loc
    if parent: o.parent = parent
    return o

def cyl(r, h, z0, seg=16):
    def f(bm):
        bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r, radius2=r, depth=h,
                              matrix=Matrix.Translation((0, 0, z0 + h / 2)))
    return f

def lamp_base(bm):
    bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=0.045, radius2=0.038, depth=0.014, matrix=Matrix.Translation((0, 0, 0.007)))
    bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.007, radius2=0.007, depth=0.06, matrix=Matrix.Translation((0, 0, 0.044)))
    bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=0.02, radius2=0.03, depth=0.012, matrix=Matrix.Translation((0, 0, 0.078)))   # كاسة تحت الكرة

def glow(bm):
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=10, radius=0.034, matrix=Matrix.Diagonal((1, 1, 1.25, 1)) @ Matrix.Translation((0, 0, 0)))

def box(sx, sy, sz, z0=0.0):
    def f(bm):
        bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, 0, z0 + sz / 2)) @ Matrix.Diagonal((sx, sy, sz, 1)))
    return f

def nfc_card(bm):
    # ستاند خيمة صغيرة: لوحين مايلين (عرض 7 سم، طول 9 سم)
    for s in (-1, 1):
        r = bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, s * 0.012, 0.044)) @ Matrix.Rotation(math.radians(-s * 14), 4, 'X') @ Matrix.Diagonal((0.07, 0.003, 0.09, 1)))

tables = sorted([o for o in bpy.data.objects if re.match(r'^MK_T\d+$', o.name)], key=lambda o: int(o.name[4:]))
n = 0
for mk in tables:
    tid = mk.name[3:]                      # T3
    c = mk.matrix_world.translation
    # الطاولات المستطيلة (Table_Tn أو Table_Tn_1/2): نشوف اتجاهها عشان نحط الستاند عالطول
    tabs = [o for o in bpy.data.objects if o.type == 'MESH' and re.match(rf'^Table_{tid}(_\d+)?$', o.name)]
    long_x = True
    if tabs:
        d = tabs[0].dimensions; rot = tabs[0].matrix_world.to_euler().z
        long_x = (d.x >= d.y) == (abs(math.sin(rot)) < 0.7)
    off = Vector((0.15, 0, 0)) if long_x else Vector((0, 0.15, 0))
    root = bpy.data.objects.new(f"Lamp_{tid}", None); col.objects.link(root)
    root.empty_display_size = 0.05; root.location = (c.x, c.y, TOP)
    mesh_obj(f"Lamp_{tid}_Base", lamp_base, M_BRASS, root)
    mesh_obj(f"Lamp_{tid}_Glow", glow, M_GLOW, root, (0, 0, 0.115))
    sign = bpy.data.objects.new(f"NFC_Sign_{tid}", None); col.objects.link(sign)
    sign.empty_display_size = 0.04; sign.location = (c.x + off.x, c.y + off.y, TOP)
    sign.rotation_euler = (0, 0, 0 if long_x else math.radians(90))
    mesh_obj(f"NFC_Sign_{tid}_Stand", nfc_card, M_ACRYL, sign)
    # وجهين: مربع أبيض + رمز NFC أزرق (3 أقواس = 3 مستطيلات صغيرة) على كل جهة
    for s in (-1, 1):
        face = bpy.data.objects.new(f"NFC_Sign_{tid}_Face{'A' if s > 0 else 'B'}", None); col.objects.link(face)
        face.parent = sign; face.location = (0, s * 0.0135, 0.044); face.rotation_euler = (math.radians(-s * 14), 0, 0)
        mesh_obj(f"NFC_Sign_{tid}_Label{'A' if s > 0 else 'B'}", box(0.055, 0.0015, 0.055, -0.03), M_WHITE, face, (0, s * 0.0012, 0))
        for i, w in enumerate((0.012, 0.022, 0.032)):
            mesh_obj(f"NFC_Sign_{tid}_Wave{i}{'A' if s > 0 else 'B'}", box(0.004, 0.0015, w, -w / 2 + 0.0), M_BLUE, face, (-0.012 + i * 0.011, s * 0.0024, 0.0))
    n += 1

bpy.ops.wm.save_mainfile()
print("TABLE DECOR", n, "tables")
