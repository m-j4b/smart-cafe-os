# make_vehicles.py — clean low-poly vehicles at real size (metres). Front of every vehicle = -Y (same as characters),
# origin = ground under the middle of the wheels (0,0,0). Run inside Blender (Vehicles.blend), then export().
import bpy, bmesh, math, os
from mathutils import Matrix

# Unity folder found relative to this .blend (repo: ../unity/..., Desktop: ../../Cafe_Unity_Sim/...), or $CAFE_UNITY_ASSETS
_HERE = os.path.dirname(bpy.data.filepath) or os.path.dirname(os.path.abspath(__file__))
UNITY_ASSETS = os.environ.get("CAFE_UNITY_ASSETS") or next((p for p in (os.path.normpath(os.path.join(_HERE, r)) for r in (
    "../unity/Cafe_Unity_Sim/Assets/Unity_Assets", "../../Cafe_Unity_Sim/Cafe_Unity_Sim/Assets/Unity_Assets")) if os.path.isdir(p)),
    os.path.join(_HERE, "unity_export"))
OUT = os.path.join(UNITY_ASSETS, "Vehicles")
MATS = {}
def mat(name, col, rough=0.4, metal=0.0, alpha=1.0, emit=0.0):
    if name in MATS: return MATS[name]
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*col, 1); b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal; b.inputs["Alpha"].default_value = alpha
    if emit:
        b.inputs["Emission Color"].default_value = (*col, 1); b.inputs["Emission Strength"].default_value = emit
    m.diffuse_color = (*col, alpha); MATS[name] = m; return m

GLASS = mat("Car_Glass", (0.05, 0.08, 0.1), 0.05, 0.0)
TIRE = mat("Car_Tire", (0.03, 0.03, 0.03), 0.8)
RIM = mat("Car_Rim", (0.75, 0.76, 0.78), 0.25, 1.0)
TRIM = mat("Car_Trim_Black", (0.02, 0.02, 0.02), 0.5)
HEAD = mat("Car_Headlight", (1.0, 0.97, 0.88), 0.1, 0, 1, 2.0)
TAIL = mat("Car_Taillight", (0.8, 0.02, 0.02), 0.2, 0, 1, 1.5)
PLATE = mat("Car_Plate", (0.95, 0.95, 0.92), 0.5)
CHROME = mat("Car_Chrome", (0.85, 0.85, 0.87), 0.15, 1.0)

def link(o, coll):
    coll.objects.link(o); return o

def side_prism(name, prof, x0, x1, m, coll, bevel=0.0):
    """profile = [(y, z)...] (side view), extruded across the car from x0 to x1"""
    bm = bmesh.new()
    L = [bm.verts.new((x0, y, z)) for y, z in prof]; R = [bm.verts.new((x1, y, z)) for y, z in prof]
    bm.faces.new(L[::-1]); bm.faces.new(R)
    n = len(prof)
    for i in range(n):
        j = (i + 1) % n; bm.faces.new((L[i], L[j], R[j], R[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if bevel > 0:
        edges = [e for e in bm.edges if abs(e.verts[0].co.x - e.verts[1].co.x) > 1e-4 or True]
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=2, affect='EDGES', profile=0.5, clamp_overlap=True)
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(m)
    for p in me.polygons: p.use_smooth = False
    return link(bpy.data.objects.new(name, me), coll)

def box(name, x0, y0, z0, x1, y1, z1, m, coll, bevel=0.0):
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts: v.co.x = (x0 + x1) / 2 + v.co.x * (x1 - x0); v.co.y = (y0 + y1) / 2 + v.co.y * (y1 - y0); v.co.z = (z0 + z1) / 2 + v.co.z * (z1 - z0)
    if bevel > 0: bmesh.ops.bevel(bm, geom=bm.edges, offset=bevel, segments=2, affect='EDGES', profile=0.5, clamp_overlap=True)
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(m)
    return link(bpy.data.objects.new(name, me), coll)

def wheel(name, x, y, r, w, coll, side):
    """tyre + rim, axis along X. side=-1 left (-X), +1 right"""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=r, radius2=r, depth=w)
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(TIRE)
    for p in me.polygons: p.use_smooth = True
    o = link(bpy.data.objects.new(name, me), coll); o.rotation_euler = (0, math.pi / 2, 0); o.location = (x, y, r)
    bm = bmesh.new(); bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=r * 0.62, radius2=r * 0.62, depth=0.02)
    me2 = bpy.data.meshes.new(name + "_rim"); bm.to_mesh(me2); bm.free(); me2.materials.append(RIM)
    o2 = link(bpy.data.objects.new(name + "_rim", me2), coll); o2.rotation_euler = (0, math.pi / 2, 0); o2.location = (x + side * (w / 2 + 0.003), y, r)
    return [o, o2]

def text_mesh(name, txt, size, loc, rot, m, coll, extrude=0.004):
    cu = bpy.data.curves.new(name, 'FONT'); cu.body = txt; cu.size = size; cu.extrude = extrude; cu.align_x = 'CENTER'; cu.align_y = 'CENTER'
    o = bpy.data.objects.new(name, cu); coll.objects.link(o); o.location = loc; o.rotation_euler = rot
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get(); me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    me.materials.clear(); me.materials.append(m)
    o2 = bpy.data.objects.new(name + "_m", me); coll.objects.link(o2); o2.matrix_world = o.matrix_world
    bpy.data.objects.remove(o); bpy.data.curves.remove(cu)
    return o2

def join(name, parts, coll):
    for o in bpy.context.selected_objects: o.select_set(False)
    for o in parts: o.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    with bpy.context.temp_override(active_object=parts[0], selected_editable_objects=parts, selected_objects=parts):
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        bpy.ops.object.join()
    o = parts[0]; o.name = name; o.data.name = name
    # origin = ground, centre between the wheels
    vs = [v.co for v in o.data.vertices]
    cx = (min(v.x for v in vs) + max(v.x for v in vs)) / 2; cy = (min(v.y for v in vs) + max(v.y for v in vs)) / 2; mz = min(v.z for v in vs)
    o.data.transform(Matrix.Translation((-cx, -cy, -mz))); o.location = (0, 0, 0)
    return o

def car(name, color, kind="sedan", metal=0.6):
    coll = bpy.data.collections.new(name); bpy.context.scene.collection.children.link(coll)
    paint = mat("Paint_" + name, color, 0.25, metal)
    if kind == "sedan":   L, W, H, WB, R = 4.60, 1.80, 1.45, 2.70, 0.32
    elif kind == "suv":   L, W, H, WB, R = 4.70, 1.90, 1.70, 2.80, 0.37
    else:                 L, W, H, WB, R = 4.10, 1.76, 1.50, 2.55, 0.31   # hatch
    f, b = -L / 2, L / 2                      # front (-Y), back (+Y)
    clr = 0.24 if kind != "suv" else 0.30     # ground clearance
    belt = clr + (0.62 if kind != "suv" else 0.75)
    hw = W / 2 - 0.03
    lower = [(f, clr + 0.10), (f + 0.05, clr + 0.03), (f + 0.35, clr), (b - 0.35, clr), (b - 0.05, clr + 0.03), (b, clr + 0.12),
             (b, belt - 0.06), (b - 0.15, belt), (f + 0.75, belt - 0.03), (f + 0.08, belt - 0.12), (f, belt - 0.2)]
    P = [side_prism("body", lower, -hw, hw, paint, coll, 0.03)]
    # greenhouse (cabin): glass, slightly narrower
    if kind == "sedan":   cab = [(f + 1.30, belt), (b - 0.95, belt), (b - 1.30, H - 0.02), (f + 2.00, H - 0.02)]
    elif kind == "suv":   cab = [(f + 1.20, belt), (b - 0.15, belt), (b - 0.30, H - 0.02), (f + 1.85, H - 0.02)]
    else:                 cab = [(f + 1.15, belt), (b - 0.12, belt), (b - 0.30, H - 0.02), (f + 1.85, H - 0.02)]
    cw = hw - 0.10
    P.append(side_prism("cabin_glass", cab, -cw, cw, GLASS, coll, 0.02))
    # roof + pillars in body colour
    ry0, ry1 = cab[3][0], cab[2][0]
    P.append(box("roof", -cw - 0.01, ry0 - 0.02, H - 0.05, cw + 0.01, ry1 + 0.02, H, paint, coll, 0.02))
    for (y0, z0), (y1, z1) in ((cab[0], cab[3]), (cab[1], cab[2])):   # A- and C-pillars (two sides)
        for s in (-1, 1):
            pr = [(y0 - 0.04, z0), (y0 + 0.08, z0), (y1 + 0.08 * (1 if y1 > y0 else -1) * 0 + 0.06, z1), (y1 - 0.06, z1)]
            P.append(side_prism("pillar", pr, s * cw - 0.035, s * cw + 0.035, paint, coll))
    bp = f + (cab[0][0] - f + (cab[3][0] - f)) / 2 + 0.55
    for s in (-1, 1): P.append(box("b_pillar", s * cw - 0.03, bp - 0.04, belt, s * cw + 0.03, bp + 0.04, H - 0.04, TRIM, coll))
    # lights, grille, bumpers, mirrors, plates, handles
    for s in (-1, 1):
        P.append(box("headlight", s * (hw - 0.38) - 0.22, f - 0.01, belt - 0.24, s * (hw - 0.38) + 0.22, f + 0.12, belt - 0.12, HEAD, coll, 0.01))
        P.append(box("taillight", s * (hw - 0.30) - 0.2, b - 0.1, belt - 0.2, s * (hw - 0.30) + 0.2, b + 0.01, belt - 0.07, TAIL, coll, 0.01))
        P.append(box("mirror", s * (hw + 0.02) - 0.09, cab[0][0] + 0.05, belt + 0.02, s * (hw + 0.10) + 0.0, cab[0][0] + 0.17, belt + 0.14, paint, coll, 0.01))
        for hy in (bp - 0.45, bp + 0.35):
            P.append(box("handle", s * (hw + 0.005) - 0.01, hy - 0.1, belt - 0.12, s * (hw + 0.015), hy + 0.1, belt - 0.09, CHROME, coll))
    P.append(box("grille", -0.42, f - 0.015, clr + 0.22, 0.42, f + 0.05, belt - 0.26, TRIM, coll, 0.01))
    P.append(box("bumper_f", -hw + 0.05, f - 0.03, clr + 0.02, hw - 0.05, f + 0.15, clr + 0.18, TRIM, coll, 0.02))
    P.append(box("bumper_b", -hw + 0.05, b - 0.15, clr + 0.02, hw - 0.05, b + 0.03, clr + 0.18, TRIM, coll, 0.02))
    P.append(box("plate_f", -0.26, f - 0.045, clr + 0.07, 0.26, f - 0.03, clr + 0.18, PLATE, coll))
    P.append(box("plate_b", -0.26, b + 0.03, clr + 0.22, 0.26, b + 0.045, clr + 0.33, PLATE, coll))
    for s in (-1, 1):
        for y in (-WB / 2, WB / 2):
            P += wheel("wheel", s * (hw - 0.07), y, R, 0.21, coll, s)
    return join(name, P, coll)

def van(name):
    coll = bpy.data.collections.new(name); bpy.context.scene.collection.children.link(coll)
    white = mat("Paint_Van_White", (0.93, 0.94, 0.95), 0.3, 0.2)
    green = mat("Van_Logo_Green", (0.1, 0.55, 0.25), 0.4)
    L, W, H, WB, R = 5.40, 2.00, 2.55, 3.40, 0.36
    f, b = -L / 2, L / 2; clr = 0.20; hw = W / 2
    side = [(f, clr + 0.12), (f + 0.08, clr), (b - 0.05, clr), (b, clr + 0.05), (b, H - 0.03), (b - 0.05, H), (f + 1.25, H), (f + 0.95, H - 0.18),
            (f + 0.35, 1.30), (f + 0.05, 1.05), (f, 0.75)]
    P = [side_prism("van_body", side, -hw, hw, white, coll, 0.04)]
    # windscreen + side cab windows
    P.append(side_prism("windscreen", [(f + 0.36, 1.33), (f + 0.94, H - 0.22), (f + 1.00, H - 0.26), (f + 0.43, 1.32)], -hw + 0.12, hw - 0.12, GLASS, coll))
    for s in (-1, 1):
        P.append(side_prism("cab_window", [(f + 0.55, 1.35), (f + 1.45, 1.35), (f + 1.45, 2.05), (f + 1.0, 2.15), (f + 0.75, 1.75)], s * hw - 0.012, s * hw + 0.012, GLASS, coll))
        # sliding door seam + cab door seam
        for y in (f + 1.55, f + 2.75):
            P.append(box("seam", s * (hw + 0.004) - 0.004, y - 0.01, clr + 0.15, s * (hw + 0.006), y + 0.01, H - 0.25, TRIM, coll))
        P.append(box("rail", s * (hw + 0.004) - 0.005, f + 1.55, 2.0, s * (hw + 0.02), b - 0.5, 2.04, TRIM, coll))
        P.append(box("mirror", s * (hw + 0.02) - 0.08, f + 0.55, 1.45, s * (hw + 0.2), f + 0.65, 1.75, TRIM, coll, 0.01))
        P.append(box("headlight", s * (hw - 0.35) - 0.22, f - 0.01, 0.80, s * (hw - 0.35) + 0.22, f + 0.12, 0.95, HEAD, coll, 0.01))
        P.append(box("taillight", s * (hw - 0.08) - 0.07, b - 0.05, 0.6, s * (hw - 0.08) + 0.07, b + 0.01, 1.35, TAIL, coll, 0.01))
        # logo on both sides: leaf disc + text
        x = s * (hw + 0.012)
        rot = (math.pi / 2, 0, (math.pi / 2) if s > 0 else (-math.pi / 2))
        P.append(text_mesh("logo_txt", "FRESH SUPPLIES", 0.30, (x, 0.65, 1.55), rot, green, coll))
        P.append(text_mesh("logo_txt2", "Cafe Delivery", 0.18, (x, 0.65, 1.20), rot, green, coll))
        bm = bmesh.new(); bmesh.ops.create_circle(bm, cap_ends=True, segments=24, radius=0.28)
        me = bpy.data.meshes.new("leaf"); bm.to_mesh(me); bm.free(); me.materials.append(green)
        lf = link(bpy.data.objects.new("leaf", me), coll); lf.location = (x, -0.95 if s > 0 else -0.95, 1.40); lf.rotation_euler = (0, math.pi / 2, 0); lf.scale = (1.0, 0.55, 1.0)
        P.append(lf)
    # rear doors seam + logo on back
    P.append(box("rear_seam", -0.01, b, clr + 0.2, 0.01, b + 0.01, H - 0.1, TRIM, coll))
    P.append(text_mesh("logo_back", "FRESH SUPPLIES", 0.16, (0, b + 0.012, 1.75), (math.pi / 2, 0, math.pi), green, coll))
    P.append(box("grille", -0.55, f - 0.015, 0.45, 0.55, f + 0.05, 0.72, TRIM, coll, 0.01))
    P.append(box("bumper_f", -hw + 0.03, f - 0.04, clr + 0.02, hw - 0.03, f + 0.15, clr + 0.26, TRIM, coll, 0.02))
    P.append(box("bumper_b", -hw + 0.03, b - 0.12, clr + 0.02, hw - 0.03, b + 0.04, clr + 0.22, TRIM, coll, 0.02))
    P.append(box("step", -0.6, b + 0.02, clr + 0.05, 0.6, b + 0.2, clr + 0.12, TRIM, coll))
    P.append(box("plate_f", -0.26, f - 0.055, clr + 0.08, 0.26, f - 0.04, clr + 0.19, PLATE, coll))
    P.append(box("plate_b", -0.26, b + 0.04, clr + 0.25, 0.26, b + 0.055, clr + 0.36, PLATE, coll))
    for s in (-1, 1):
        for y in (-WB / 2 + 0.25, WB / 2 + 0.25):
            P += wheel("wheel", s * (hw - 0.09), y, R, 0.22, coll, s)
    return join(name, P, coll)

def build():
    for o in list(bpy.data.objects):
        if o.type in ('MESH', 'FONT'): bpy.data.objects.remove(o)
    for c in list(bpy.data.collections):
        if c.name.startswith("Car_") or c.name.startswith("Van_"): bpy.data.collections.remove(c)
    cars = [car("Car_Sedan_White", (0.92, 0.92, 0.9), "sedan", 0.3),
            car("Car_SUV_Black", (0.03, 0.03, 0.035), "suv", 0.7),
            car("Car_Hatch_SilverBlue", (0.35, 0.47, 0.62), "hatch", 0.8),
            van("Van_Delivery")]
    for i, o in enumerate(cars): o.location = (i * 3.0, 0, 0)
    return cars

def export(objs):
    os.makedirs(OUT, exist_ok=True)
    res = {}
    for o in objs:
        loc = o.location.copy(); o.location = (0, 0, 0)
        for x in bpy.context.selected_objects: x.select_set(False)
        o.select_set(True); bpy.context.view_layer.objects.active = o
        bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, o.name + ".fbx"), use_selection=True, object_types={'MESH'},
                                 apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y', path_mode='COPY',
                                 embed_textures=True, mesh_smooth_type='FACE')
        o.location = loc
        d = o.dimensions; res[o.name] = (round(d.x, 2), round(d.y, 2), round(d.z, 2), len(o.data.polygons))
    return res
