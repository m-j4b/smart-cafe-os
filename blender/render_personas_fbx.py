# render_personas_fbx.py — صور شاشة "جرّب بنفسك" من نفس موديلات يونيتي (FBX) بالزبط، بإضاءة استوديو ناعمة وزاوية 3/4.
# blender -b --factory-startup --python render_personas_fbx.py -- <out_dir>
import bpy, sys, os, math
from mathutils import Vector

out = sys.argv[sys.argv.index("--") + 1]
os.makedirs(out, exist_ok=True)
SRC = r"F:\UserFiles\Desktop\Cafe_Unity_Sim\Cafe_Unity_Sim\Assets\Unity_Assets"
P = {
    "regular":    ["Customer_MAN_022"],
    "blind":      ["Customer_BLIND_015"],
    "wheelchair": ["Customer_WHEELCHAIR_007"],
    "family":     ["Customer_MAN_021", "Customer_CHILD_012", "Customer_WOMAN_017"],
    "group":      ["Customer_WOMAN_018", "Customer_MAN_022", "Customer_MAN_023", "Customer_WOMAN_019", "Customer_MAN_024"],
}

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items]
sc.render.engine = 'CYCLES'
sc.cycles.samples = 64; sc.cycles.use_denoising = True
try:
    bpy.context.preferences.addons['cycles'].preferences.compute_device_type = 'CUDA'; bpy.context.preferences.addons['cycles'].preferences.get_devices(); sc.cycles.device = 'GPU'
except Exception: pass
sc.render.film_transparent = True
sc.render.resolution_x, sc.render.resolution_y = 900, 1000
sc.view_settings.view_transform = 'AgX' if 'AgX' in [i.identifier for i in sc.view_settings.bl_rna.properties['view_transform'].enum_items] else 'Filmic'
sc.view_settings.look = 'None'
try:
    sc.eevee.use_shadows = True
    sc.eevee.use_raytracing = True
except Exception: pass

w = bpy.data.worlds.new("W"); w.use_nodes = True
bg = w.node_tree.nodes["Background"]; bg.inputs[0].default_value = (0.82, 0.86, 0.95, 1); bg.inputs[1].default_value = 0.55
sc.world = w

def light(name, loc, energy, size, color=(1, 1, 1), target=(0, 0, 0.9)):
    d = bpy.data.lights.new(name, 'AREA'); d.energy = energy; d.size = size; d.color = color
    o = bpy.data.objects.new(name, d); sc.collection.objects.link(o); o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
light("Key", (-2.2, -3.0, 3.0), 650, 2.5, (1.0, 0.95, 0.88))
light("Fill", (2.8, -2.4, 1.6), 260, 3.0, (0.85, 0.9, 1.0))
light("Rim", (0.5, 2.8, 2.8), 500, 1.5, (0.9, 0.95, 1.0))

# ظل ناعم تحت الأرجل (shadow catcher) بدل ما يطيروا بالهوا
bpy.ops.mesh.primitive_plane_add(size=12, location=(0, 0, 0))
floor = bpy.context.active_object; floor.name = "ShadowCatcher"
floor.is_shadow_catcher = True

cd = bpy.data.cameras.new("PCam"); cd.lens = 60
cam = bpy.data.objects.new("PCam", cd); sc.collection.objects.link(cam); sc.camera = cam

def import_fbx(name):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=os.path.join(SRC, name + ".fbx"), automatic_bone_orientation=True)
    objs = [o for o in bpy.data.objects if o not in before]
    roots = [o for o in objs if o.parent is None]
    return objs, roots

for key, names in P.items():
    groups = []
    n = len(names)
    for i, nm in enumerate(names):
        objs, roots = import_fbx(nm)
        # صف بشكل قوس خفيف، كل واحد لافف شوي للكاميرا
        x = (i - (n - 1) / 2) * 0.62
        y = abs(i - (n - 1) / 2) * 0.22
        for r in roots:
            r.location.x += x; r.location.y += y
            r.rotation_euler.z += math.radians(20 - (i - (n - 1) / 2) * 5)   # وجّهم للكاميرا
        groups.append(objs)
    bpy.context.view_layer.update()
    meshes = [o for g in groups for o in g if o.type == 'MESH']
    for m in meshes:
        for s in m.material_slots:
            if s.material and s.material.use_nodes:
                b = s.material.node_tree.nodes.get("Principled BSDF")
                if b: b.inputs["Roughness"].default_value = max(0.45, b.inputs["Roughness"].default_value)
    pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    # الأرجل عالأرض
    for g in groups:
        for o in g:
            if o.parent is None: o.location.z -= lo.z
    hi.z -= lo.z; lo.z = 0
    c = (lo + hi) / 2
    h = max(hi.z - lo.z, (hi.x - lo.x) * 0.9) * 1.12
    dist = h / (2 * math.tan(cd.angle_y / 2))
    yaw = math.radians(22)                                    # زاوية 3/4
    cam.location = Vector((c.x + math.sin(yaw) * dist, c.y - math.cos(yaw) * dist, c.z + h * 0.12))
    cam.rotation_euler = (Vector((c.x, c.y, c.z)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    sc.render.filepath = os.path.join(out, f"persona_{key}.png")
    bpy.ops.render.render(write_still=True)
    print("PERSONA", key, sc.render.filepath)
    for g in groups:
        for o in g: bpy.data.objects.remove(o, do_unlink=True)
