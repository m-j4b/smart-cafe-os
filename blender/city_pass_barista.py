# city_pass_barista.py  (14 Dec)
# 1) شباك طلبات (Pass) بين المطبخ ومنطقة الكاشير  2) محطة باريستا جنب الكاشير
# 3) مدينة/شوارع حوالين الكافيه  4) كاميرا 13: Cam_StorageDoor على باب المستودع الخارجي
# تشغيل: blender -b Cafe_v2.blend --python city_pass_barista.py   (بيحفظ الملف). بيتشغّل أكثر من مرة بدون تكرار.
import bpy, bmesh, math, os, random
from mathutils import Vector, Matrix

random.seed(7)
SC = bpy.context.scene

def coll(name):
    c = bpy.data.collections.get(name)
    if not c:
        c = bpy.data.collections.new(name); SC.collection.children.link(c)
    return c

def mat(name, rgb, emit=None, alpha=None, rough=0.6, metal=0.0):
    m = bpy.data.materials.get(name)
    if m: return m
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1); b.inputs["Emission Strength"].default_value = 2.0
    if alpha is not None:
        b.inputs["Alpha"].default_value = alpha
    m.diffuse_color = (*rgb, alpha if alpha is not None else 1)
    return m

def M(name, rgb=(0.5, 0.5, 0.5), **k):
    return bpy.data.materials.get(name) or mat(name, rgb, **k)

def kill(prefixes):
    for o in [o for o in bpy.data.objects if o.name.startswith(prefixes)]:
        bpy.data.objects.remove(o, do_unlink=True)

def link(o, c):
    c.objects.link(o); return o

def boxes(name, c, bxs, material, mats=None):
    """بوكسات كثيرة بمجسم واحد. bxs: (x0,x1,y0,y1,z0,z1[,mat_index])"""
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    for b in bxs:
        x0, x1, y0, y1, z0, z1 = b[:6]
        r = bmesh.ops.create_cube(bm, size=1.0)
        for v in r["verts"]:
            v.co = Vector(((x0 + x1) / 2 + v.co.x * (x1 - x0), (y0 + y1) / 2 + v.co.y * (y1 - y0), (z0 + z1) / 2 + v.co.z * (z1 - z0)))
        if len(b) > 6:
            for f in {f for v in r["verts"] for f in v.link_faces}: f.material_index = b[6]
    bm.to_mesh(me); bm.free()
    for m in (mats or [material]): me.materials.append(m)
    return link(bpy.data.objects.new(name, me), c)

def cyls(name, c, items, material, seg=8):
    """اسطوانات: (x,y,z0,z1,r)"""
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    for x, y, z0, z1, r in items:
        res = bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r, radius2=r, depth=z1 - z0)
        bmesh.ops.translate(bm, verts=res["verts"], vec=Vector((x, y, (z0 + z1) / 2)))
    bm.to_mesh(me); bm.free(); me.materials.append(material)
    return link(bpy.data.objects.new(name, me), c)

def spheres(name, c, items, material):
    """كرات خفيفة (icosphere 1): (x,y,z,rx,ry,rz)"""
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    for x, y, z, rx, ry, rz in items:
        res = bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0)
        for v in res["verts"]: v.co = Vector((x + v.co.x * rx, y + v.co.y * ry, z + v.co.z * rz))
    bm.to_mesh(me); bm.free(); me.materials.append(material)
    return link(bpy.data.objects.new(name, me), c)

def text(name, c, body, loc, rot, size, material, extrude=0.01):
    cu = bpy.data.curves.new(name + "_c", 'FONT'); cu.body = body; cu.size = size; cu.extrude = extrude
    cu.align_x = 'CENTER'; cu.align_y = 'CENTER'
    t = bpy.data.objects.new(name + "_tmp", cu); SC.collection.objects.link(t)
    t.location = loc; t.rotation_euler = rot
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(t.evaluated_get(dg))
    o = bpy.data.objects.new(name, me); o.matrix_world = t.matrix_world.copy()
    bpy.data.objects.remove(t, do_unlink=True); bpy.data.curves.remove(cu)
    me.materials.clear(); me.materials.append(material)
    return link(o, c)

def empty(name, loc):
    o = bpy.data.objects.get(name) or bpy.data.objects.new(name, None)
    if not o.users_collection: coll("Markers").objects.link(o)
    o.location = loc; o.empty_display_size = 0.3
    return o

# ---------------------------------------------------------------- materials
STEEL = M("M_Steel", (0.7, 0.7, 0.72), metal=0.8, rough=0.3)
WALL = M("M_Wall", (0.85, 0.83, 0.8)); BLACK = M("M_Black", (0.03, 0.03, 0.03))
TRIM = M("M_Trim", (0.2, 0.2, 0.2)); WHITE = M("M_LineWhite", (0.95, 0.95, 0.95))
GLASSP = M("M_GlassPane", (0.6, 0.75, 0.8), alpha=0.3); WOOD = M("M_WarmWood", (0.45, 0.28, 0.15))
CWOOD = M("M_CounterWood", (0.35, 0.2, 0.1)); CTOP = M("M_CounterTop", (0.15, 0.15, 0.15))
YEL = M("M_Yellow", (0.95, 0.8, 0.1)); ASPH = M("M_Asphalt", (0.12, 0.12, 0.13))
SIDEW = M("M_Sidewalk", (0.62, 0.6, 0.57)); PLANT = M("M_Plant", (0.2, 0.45, 0.18))
HEAT = M("M_HeatLamp", (1.0, 0.45, 0.1), emit=(1.0, 0.4, 0.05))
GROUND = M("M_Ground", (0.42, 0.42, 0.4)); GRASS = M("M_Grass", (0.25, 0.42, 0.18))
BARK = M("M_Bark", (0.25, 0.16, 0.08)); LEAF = M("M_Leaves", (0.18, 0.38, 0.14))
WIN = M("M_Window", (0.12, 0.17, 0.22), rough=0.15, metal=0.3)
WIN_LIT = M("M_WindowLit", (0.9, 0.8, 0.55), emit=(1.0, 0.85, 0.5))
LAMPHEAD = M("M_StreetLamp", (1.0, 0.95, 0.8), emit=(1.0, 0.9, 0.7))
FACADES = [M("M_Facade_Brick", (0.55, 0.27, 0.18)), M("M_Facade_Cream", (0.86, 0.8, 0.66)),
           M("M_Facade_Grey", (0.55, 0.57, 0.6)), M("M_Facade_Sand", (0.76, 0.62, 0.45)),
           M("M_Facade_White", (0.9, 0.9, 0.88)), M("M_Facade_Teal", (0.3, 0.5, 0.52))]
AWN = [M("M_Awning_Red", (0.7, 0.1, 0.1)), M("M_Awning_Green", (0.1, 0.45, 0.25)),
       M("M_Awning_Blue", (0.12, 0.25, 0.6)), M("M_Awning_Orange", (0.9, 0.45, 0.1))]
SIGNW = M("M_SignWhite", (1, 1, 1), emit=(0.9, 0.9, 0.9))
SYR = [M("M_Syrup_Caramel", (0.7, 0.4, 0.1)), M("M_Syrup_Vanilla", (0.9, 0.85, 0.6)), M("M_Syrup_Hazel", (0.45, 0.25, 0.1)), M("M_Plant", (0.2, 0.45, 0.18))]
CUPP = M("M_PaperCup", (0.92, 0.9, 0.85))
TL_R = M("M_TL_Red", (1, 0.1, 0.05), emit=(1, 0.1, 0.05)); TL_G = M("M_TL_Green", (0.1, 1, 0.2), emit=(0.1, 1, 0.2))

# ================================================================ 1) شباك الطلبات (Pass) بالجدار بين الكاشير والمطبخ
# الجدار Y 13.4..13.6. الشباك X 9.5..10.85، ارتفاع 1.0..2.1 (جنب الباريستا وقبل باب المطبخ X 11)
PX0, PX1, PZ0, PZ1 = 9.5, 10.85, 1.0, 2.1
B = coll("Building"); BAR = coll("Bar")
w = bpy.data.objects.get("Wall_Kitchen_A")
if w:
    bpy.data.objects.remove(w, do_unlink=True)
kill(("Wall_Kitchen_A", "Pass_", "BarB_", "Sign_Pass", "Sign_Coffee"))
boxes("Wall_Kitchen_A1", B, [(0.0, PX0, 13.4, 13.6, 0, 3.0)], WALL)
boxes("Wall_Kitchen_A_PassSill", B, [(PX0, PX1, 13.4, 13.6, 0, PZ0)], WALL)
boxes("Wall_Kitchen_A_PassHead", B, [(PX0, PX1, 13.4, 13.6, PZ1, 3.0)], WALL)
boxes("Wall_Kitchen_A2", B, [(PX1, 11.0, 13.4, 13.6, 0, 3.0)], WALL)
boxes("Pass_Shelf", BAR, [(PX0, PX1, 13.1, 13.9, PZ0, PZ0 + 0.05)], STEEL)                 # رف ستانلس من الجهتين
boxes("Pass_Frame", BAR, [(PX0 - 0.05, PX0, 13.38, 13.62, PZ0, PZ1), (PX1, PX1 + 0.05, 13.38, 13.62, PZ0, PZ1),
                          (PX0 - 0.05, PX1 + 0.05, 13.38, 13.62, PZ1, PZ1 + 0.05)], STEEL)
boxes("Pass_HeatLamp", BAR, [(PX0 + 0.05, PX1 - 0.05, 13.42, 13.58, PZ1 - 0.18, PZ1 - 0.06)], STEEL)
boxes("Pass_HeatLamp_Glow", BAR, [(PX0 + 0.1, PX1 - 0.1, 13.45, 13.55, PZ1 - 0.19, PZ1 - 0.18)], HEAT)
boxes("Pass_TicketRail", BAR, [(PX0 + 0.05, PX1 - 0.05, 13.62, 13.66, PZ1 - 0.3, PZ1 - 0.26)], STEEL)
boxes("Pass_Tickets", BAR, [(PX0 + 0.15 + i * 0.3, PX0 + 0.25 + i * 0.3, 13.665, 13.67, PZ1 - 0.42, PZ1 - 0.27) for i in range(4)], WHITE)
boxes("Pass_Bell", BAR, [(PX0 + 0.1, PX0 + 0.18, 13.15, 13.23, PZ0 + 0.05, PZ0 + 0.1)], STEEL)
text("Sign_Pass", BAR, "PICK-UP", (10.17, 13.39, 2.35), (math.radians(90), 0, 0), 0.22, SIGNW)
text("Sign_Pass_Kitchen", BAR, "FOOD PASS", (10.17, 13.61, 2.35), (math.radians(90), 0, math.radians(180)), 0.2, SIGNW)
# أرضية: مكان استلام موظف الصالة (ممسحة سوداء) + خط أصفر
boxes("Pass_PickupMat", BAR, [(9.95, 10.75, 12.5, 13.3, 0.0, 0.006)], BLACK)
boxes("Pass_PickupLine", BAR, [(9.95, 10.75, 12.46, 12.5, 0.0, 0.007)], YEL)

# ================================================================ 2) محطة الباريستا (جنب الكاشير X 7) — X 7.8..9.45
# الماكينات على الكاونتر الأمامي (مطحنة 8.42-8.68، إسبريسو 8.72-9.42)؛ هون منضيف بار خلفي + أدوات
boxes("BarB_Back_Base", BAR, [(7.8, 9.45, 13.05, 13.4, 0, 0.9)], CWOOD)
boxes("BarB_Back_Top", BAR, [(7.78, 9.47, 13.02, 13.4, 0.9, 0.94)], CTOP)
boxes("BarB_MilkFridge_Door", BAR, [(8.6, 9.4, 13.03, 13.05, 0.08, 0.82)], GLASSP)
boxes("BarB_MilkFridge_Handle", BAR, [(8.62, 9.38, 13.0, 13.03, 0.74, 0.77)], STEEL)
cyls("BarB_MilkCartons", BAR, [(8.75 + i * 0.16, 13.22, 0.12, 0.38, 0.045) for i in range(4)], WHITE, seg=6)
# خلاط + جرّته، كاسات ورق، صواني حليب، سيرب
boxes("BarB_Blender_Base", BAR, [(7.9, 8.08, 13.12, 13.3, 0.94, 1.08)], BLACK)
cyls("BarB_Blender_Jar", BAR, [(7.99, 13.21, 1.08, 1.36, 0.07)], M("M_Glass", (0.8, 0.9, 1.0), alpha=0.3), seg=8)
cyls("BarB_CupStacks", BAR, [(8.2 + i * 0.11, 13.3, 0.94, 1.22 + 0.04 * i, 0.045) for i in range(3)], CUPP, seg=8)
cyls("BarB_MilkPitchers", BAR, [(8.6, 13.18, 0.94, 1.06, 0.045), (8.72, 13.18, 0.94, 1.06, 0.045)], STEEL, seg=8)
syr = [(8.9 + i * 0.09, 13.32, 0.94, 1.2, 0.03) for i in range(5)]
for i, s in enumerate(syr): cyls("BarB_Syrup_%d" % i, BAR, [s], SYR[i % len(SYR)], seg=6)
boxes("BarB_KnockBox", BAR, [(9.3, 9.43, 13.1, 13.25, 0.94, 1.04)], BLACK)
# عالكاونتر الأمامي جنب الإسبريسو: إبريق حليب على الصينية + عصا البخار
cyls("BarB_SteamWand", BAR, [(9.36, 12.27, 1.18, 1.36, 0.008)], STEEL, seg=6)
cyls("BarB_FrontPitcher", BAR, [(9.36, 12.27, 1.15, 1.25, 0.035)], STEEL, seg=8)
boxes("BarB_FloorMat", BAR, [(8.45, 9.45, 12.42, 12.98, 0.0, 0.006)], BLACK)
text("Sign_Coffee_Bar", BAR, "COFFEE BAR", (8.65, 13.39, 1.55), (math.radians(90), 0, 0), 0.16, M("M_EspressoRed", (0.6, 0.08, 0.06)))

# ---- علامات (Unity بيقرأها)
empty("MK_Barista", (8.95, 12.75, 0))
empty("MK_Pass", (10.17, 13.5, PZ0 + 0.05))
empty("MK_PassHall", (10.3, 12.85, 0))       # موظف الصالة بيستلم من هون (ورا الكاونتر، مدخله البوابة X 10.6)
empty("MK_PassBar", (9.7, 12.8, 0))          # الباريستا بيحط المشروب هون
empty("MK_PassKitchen", (10.17, 14.15, 0))   # الطباخ بيحط الأكل من جوّا المطبخ

# ================================================================ 3) المدينة حوالين الكافيه
CITY = coll("City")
kill(("City_",))
# أرض عامة + شارع رئيسي جنوب (Y -14..-6.2) + أرصفة
me = bpy.data.meshes.new("City_Ground"); bm = bmesh.new()
vs = [bm.verts.new(v) for v in ((-70, -50, -0.07), (70, -50, -0.07), (70, 55, -0.07), (-70, 55, -0.07))]; bm.faces.new(vs)
bm.to_mesh(me); bm.free(); me.materials.append(GROUND); link(bpy.data.objects.new("City_Ground", me), CITY)
boxes("City_Road_Main", CITY, [(-70, 70, -14.0, -6.2, -0.065, -0.055)], ASPH)
boxes("City_Road_North", CITY, [(-20.0, 30.0, 16.4, 21.0, -0.065, -0.055)], ASPH)                    # زقاق خلفي
boxes("City_Road_East", CITY, [(17.5, 22.0, -6.2, 21.0, -0.065, -0.055)], ASPH)                     # شارع جانبي شرق
boxes("City_RoadLines", CITY, [(x, x + 2.5, -10.17, -10.03, -0.055, -0.05) for x in range(-68, 68, 5) if not (4 <= x <= 9)], WHITE)
boxes("City_RoadEdgeLines", CITY, [(-70, 70, -6.45, -6.35, -0.055, -0.05), (-70, 70, -13.85, -13.75, -0.055, -0.05)], WHITE)
boxes("City_Crosswalk", CITY, [(5.0, 9.0, y, y + 0.45, -0.055, -0.05) for y in [-13.6 + i * 0.9 for i in range(8)]], WHITE)
boxes("City_Sidewalks", CITY, [
    (-70, -16.5, -6.2, -4.0, -0.05, 0.0), (14.0, 17.5, -6.2, -4.0, -0.05, 0.0), (22.0, 70, -6.2, -4.0, -0.05, 0.0),   # جنب الكافيه
    (-70, 70, -17.0, -14.0, -0.05, 0.0),                                                                               # الرصيف المقابل
    (14.2, 17.5, -4.0, 16.4, -0.05, 0.0),                                                                              # شرق الكافيه
    (-16.5, -2.5, 1.5, 4.0, -0.05, 0.0), (-4.5, -2.5, 4.0, 16.4, -0.05, 0.0),                                         # شمال الباركينق وجنب ممر التوريد
    (-0.2, 14.2, 16.2, 16.4, -0.05, 0.0)], SIDEW)
boxes("City_Curbs", CITY, [(-70, 70, -6.3, -6.2, -0.06, 0.08), (-70, 70, -14.1, -14.0, -0.06, 0.08)], M("M_Curb", (0.7, 0.7, 0.68)))
boxes("City_GrassStrips", CITY, [(-16.0, -5.0, 4.0, 5.0, -0.05, 0.01), (22.5, 26.0, -3.6, 16.0, -0.05, 0.01)], GRASS)

# مباني: صندوق + شبابيك على الواجهات المطلة + محل أرضي (زجاج + مظلة + يافطة)
SHOPS = ["BAKERY", "BOOKS", "PHARMACY", "FLOWERS", "MARKET", "BARBER", "OPTICS", "SHOES", "TOYS", "BANK", "GYM", "PIZZA", "HOTEL", "OFFICE", "LAUNDRY"]
bi = [0]
def building(x0, x1, y0, y1, floors, faces):
    i = bi[0]; bi[0] += 1
    h = floors * 3.2 + 0.4
    fm = FACADES[i % len(FACADES)]
    boxes("City_Bldg_%02d" % i, CITY, [(x0, x1, y0, y1, 0, h), (x0 - 0.1, x1 + 0.1, y0 - 0.1, y1 + 0.1, h, h + 0.3)], fm)
    wins, lit, shop, awn = [], [], [], []
    for f in faces:   # 'N' 'S' 'E' 'W' = الواجهة اللي بتطل
        if f in "NS":
            y = y1 + 0.02 if f == "N" else y0 - 0.04; a0, a1 = x0, x1
        else:
            x = x1 + 0.02 if f == "E" else x0 - 0.04; a0, a1 = y0, y1
        n = max(1, int((a1 - a0) / 2.2))
        step = (a1 - a0) / n
        for fl in range(1, floors):
            z = fl * 3.2 + 0.9
            for k in range(n):
                c0 = a0 + k * step + 0.5; c1 = a0 + (k + 1) * step - 0.5
                bx = (c0, c1, y, y + 0.02, z, z + 1.4) if f in "NS" else (x, x + 0.02, c0, c1, z, z + 1.4)
                (lit if random.random() < 0.18 else wins).append(bx)
        # محل أرضي
        s0, s1 = a0 + 0.6, a1 - 0.6
        shop.append((s0, s1, y, y + 0.02, 0.15, 2.6) if f in "NS" else (x, x + 0.02, s0, s1, 0.15, 2.6))
        d = 1.1
        if f == "N": awn.append((s0, s1, y1, y1 + d, 2.75, 2.95))
        elif f == "S": awn.append((s0, s1, y0 - d, y0, 2.75, 2.95))
        elif f == "E": awn.append((x1, x1 + d, s0, s1, 2.75, 2.95))
        else: awn.append((x0 - d, x0, s0, s1, 2.75, 2.95))
        name = SHOPS[i % len(SHOPS)]
        if f == "N": text("City_Sign_%02d%s" % (i, f), CITY, name, ((a0 + a1) / 2, y1 + 0.06, 3.3), (math.radians(90), 0, math.radians(180)), 0.55, SIGNW)
        elif f == "S": text("City_Sign_%02d%s" % (i, f), CITY, name, ((a0 + a1) / 2, y0 - 0.06, 3.3), (math.radians(90), 0, 0), 0.55, SIGNW)
        elif f == "E": text("City_Sign_%02d%s" % (i, f), CITY, name, (x1 + 0.06, (a0 + a1) / 2, 3.3), (math.radians(90), 0, math.radians(90)), 0.55, SIGNW)
        else: text("City_Sign_%02d%s" % (i, f), CITY, name, (x0 - 0.06, (a0 + a1) / 2, 3.3), (math.radians(90), 0, math.radians(-90)), 0.55, SIGNW)
    if wins: boxes("City_Bldg_%02d_Win" % i, CITY, wins, WIN)
    if lit: boxes("City_Bldg_%02d_WinLit" % i, CITY, lit, WIN_LIT)
    boxes("City_Bldg_%02d_Shop" % i, CITY, shop, WIN)
    boxes("City_Bldg_%02d_Awning" % i, CITY, awn, AWN[i % len(AWN)])

# صف المباني المقابل (جنوب الشارع) — بتطل شمال على الكافيه
x = -60.0
for wdt, fl in [(10, 4), (8, 3), (12, 5), (9, 3), (11, 4), (8, 2), (13, 6), (10, 3), (9, 4), (12, 3), (10, 5), (8, 3)]:
    building(x, x + wdt, -30.0, -17.5, fl, "N"); x += wdt + 0.6
# غرب الباركينق
building(-34.0, -20.0, -3.5, 8.0, 4, "ES")
building(-34.0, -20.0, 9.0, 22.0, 5, "E")
# جار الكافيه شمال الباركينق (غرب ممر التوريد)
building(-16.0, -4.8, 5.2, 15.8, 3, "SE")
# شمال (ورا الكافيه) بتطل جنوب
building(-20.0, -6.0, 21.5, 33.0, 4, "S"); building(-5.0, 6.0, 21.5, 31.0, 3, "S"); building(7.0, 17.0, 21.5, 34.0, 6, "S")
# شرق الكافيه بتطل غرب/جنوب
building(22.5, 34.0, 17.0, 30.0, 4, "W")
building(26.5, 40.0, -3.5, 7.0, 3, "WS"); building(26.5, 40.0, 8.0, 16.0, 5, "W")
building(41.0, 55.0, -3.5, 12.0, 4, "S")
building(-50.0, -36.0, -3.5, 12.0, 3, "S")

# شجر على الأرصفة (جذع + تاج) — مجسمين بس
trees = [(-60 + i * 8.5, -5.3) for i in range(15)] + [(-64 + i * 9.0, -15.5) for i in range(15)] + \
        [(15.8, 0.0), (15.8, 6.0), (15.8, 12.0), (-10.0, 4.5), (-14.5, 4.5), (24.2, 2.0), (24.2, 9.0), (24.2, 14.5)]
trees = [(tx, ty) for tx, ty in trees if not (-17.5 < tx < 15.0 and -6.5 < ty < -3.9)]     # بلاش قدام الكافيه والباركينق
cyls("City_TreeTrunks", CITY, [(tx, ty, 0, 2.4, 0.13) for tx, ty in trees], BARK, seg=6)
spheres("City_TreeCrowns", CITY, [(tx, ty, 3.2 + random.uniform(-0.2, 0.4), 1.5, 1.5, 1.3) for tx, ty in trees], LEAF)

# أعمدة إنارة
lamps = [(x, -6.0) for x in (-52, -40, -28, -19, 18, 30, 42, 54)] + [(x, -14.3) for x in (-58, -44, -30, -16, -2, 12, 26, 40, 54)] + [(14.8, 4.0), (14.8, 12.0), (-3.0, 7.0)]
cyls("City_LampPoles", CITY, [(lx, ly, 0, 5.0, 0.07) for lx, ly in lamps], TRIM, seg=6)
def lamp_dir(lx, ly):   # الذراع باتجاه الشارع
    if -10 < ly < -3: return (0, -1)
    if ly < -10: return (0, 1)
    return (1, 0) if lx > 0 else (-1, 0)
arms, heads = [], []
for lx, ly in lamps:
    dx, dy = lamp_dir(lx, ly)
    ex, ey = lx + dx * 0.9, ly + dy * 0.9
    arms.append((min(lx, ex) - 0.05, max(lx, ex) + 0.05, min(ly, ey) - 0.05, max(ly, ey) + 0.05, 4.9, 5.0))
    heads.append((ex - 0.18, ex + 0.18, ey - 0.18, ey + 0.18, 4.8, 4.9))
boxes("City_LampArms", CITY, arms, TRIM)
boxes("City_LampHeads", CITY, heads, LAMPHEAD)

# موقف باص مقابل الكافيه + مقاعد + إشارات مرور على ممر المشاة
boxes("City_BusStop", CITY, [(10.0, 14.0, -16.9, -16.8, 0, 2.4), (9.9, 14.1, -17.0, -15.5, 2.4, 2.5), (10.0, 10.08, -16.9, -15.7, 0, 2.4), (13.92, 14.0, -16.9, -15.7, 0, 2.4)], STEEL)
boxes("City_BusStop_Glass", CITY, [(10.1, 13.9, -16.8, -16.78, 0.3, 2.3)], GLASSP)
boxes("City_BusStop_Bench", CITY, [(10.5, 13.5, -16.75, -16.35, 0.42, 0.47), (10.6, 10.7, -16.7, -16.4, 0, 0.42), (13.3, 13.4, -16.7, -16.4, 0, 0.42)], WOOD)
boxes("City_BusStop_Sign", CITY, [(14.3, 14.36, -14.4, -14.34, 0, 2.6), (14.0, 14.66, -14.42, -14.4, 2.2, 2.7)], M("M_Awning_Blue"))
boxes("City_Benches", CITY, [(bx, bx + 1.6, -4.55, -4.2, 0.42, 0.47, 0) for bx in (-30, -45, 28, 45)] + [(bx, bx + 1.6, -4.25, -4.2, 0.47, 0.85, 0) for bx in (-30, -45, 28, 45)] +
      [(bx + 0.1, bx + 0.2, -4.5, -4.25, 0, 0.42, 1) for bx in (-30, -45, 28, 45)] + [(bx + 1.4, bx + 1.5, -4.5, -4.25, 0, 0.42, 1) for bx in (-30, -45, 28, 45)], WOOD, mats=[WOOD, TRIM])
boxes("City_TrafficLights", CITY, [(4.5, 4.6, -6.0, -5.9, 0, 2.9), (9.4, 9.5, -14.3, -14.2, 0, 2.9), (4.4, 4.7, -6.05, -5.85, 2.9, 3.6), (9.3, 9.6, -14.35, -14.15, 2.9, 3.6)], TRIM)
boxes("City_TrafficLights_Red", CITY, [(4.45, 4.65, -6.07, -6.05, 3.35, 3.5), (9.35, 9.55, -14.13, -14.11, 3.35, 3.5)], TL_R)
boxes("City_TrafficLights_Green", CITY, [(4.45, 4.65, -6.07, -6.05, 3.0, 3.15), (9.35, 9.55, -14.13, -14.11, 3.0, 3.15)], TL_G)
# حاويات ونباتات بأحواض قدام المحلات
boxes("City_Planters", CITY, [(px, px + 1.2, -17.0 + 0.1, -16.4, 0, 0.5) for px in (-50, -35, -20, 20, 35, 50)], M("M_Planter", (0.4, 0.3, 0.25)))
spheres("City_PlanterBushes", CITY, [(px + 0.6, -16.7, 0.7, 0.6, 0.35, 0.35) for px in (-50, -35, -20, 20, 35, 50)], PLANT)
boxes("City_Bins", CITY, [(-4.3, -3.7, 14.8, 15.6, 0, 1.2), (-4.3, -3.7, 15.7, 16.3, 0, 1.2)], M("M_Awning_Green"))   # حاويات جنب باب التوريد

# سيارات مصفوفة على الرصيف المقابل (من Vehicles.blend، ثابتة)
vpath = os.path.join(os.path.dirname(bpy.data.filepath), "Vehicles.blend")
if os.path.exists(vpath):
    with bpy.data.libraries.load(vpath, link=False) as (src, dst):
        dst.objects = [n for n in src.objects if n.startswith("Car_")]
    cars = [o for o in dst.objects if o]
    spots = [(-55, -13.0), (-38, -13.0), (-24, -13.0), (20, -13.0), (33, -13.0), (47, -13.0), (-26, -7.2), (38, -7.2)]
    for i, (cx, cy) in enumerate(spots):
        src_o = cars[i % len(cars)]
        o = src_o.copy(); o.data = src_o.data  # نفس الميش (خفيف)
        o.name = "City_ParkedCar_%d" % i
        o.location = (cx, cy, 0); o.rotation_euler = (0, 0, math.radians(90 if i % 2 else -90))
        CITY.objects.link(o)
    for o in cars: bpy.data.objects.remove(o, do_unlink=True)

# ================================================================ 4) كاميرا 13: باب المستودع الخارجي (المورد)
CAMS = coll("Cameras")
kill(("Cam_StorageDoor", "CCTV_StorageDoor", "CCTV_Pole_StorageDoor"))
src = bpy.data.objects.get("Cam_Storage")
cd = src.data.copy() if src else bpy.data.cameras.new("Cam_StorageDoor")
cd.name = "Cam_StorageDoor"; cd.sensor_fit = 'VERTICAL'; cd.sensor_height = 24.0
cd.lens = 12.0 / math.tan(math.radians(68 / 2))      # vFOV 68°
cam = bpy.data.objects.new("Cam_StorageDoor", cd); CAMS.objects.link(cam)
cpos, ctgt = Vector((-3.4, 11.6, 3.2)), Vector((-0.4, 14.6, 0.9))
cam.location = cpos; cam.rotation_euler = (ctgt - cpos).to_track_quat('-Z', 'Y').to_euler()
dv = (ctgt - cpos).normalized(); bc = cpos - dv * 0.16           # جسم الكاميرا ورا العدسة (مش حواليها)
boxes("CCTV_Pole_StorageDoor", CAMS, [(bc.x - 0.05, bc.x + 0.05, bc.y - 0.05, bc.y + 0.05, 0, bc.z - 0.06)], BLACK)
boxes("CCTV_StorageDoor", CAMS, [(bc.x - 0.06, bc.x + 0.06, bc.y - 0.06, bc.y + 0.06, bc.z - 0.06, bc.z + 0.06)], M("M_Ceiling", (0.9, 0.9, 0.9)))

bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
print("DONE city/pass/barista; objects:", len(bpy.data.objects))
