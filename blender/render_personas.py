# render_personas.py — صور الشخصيات لشاشة اختيار "جرّب بنفسك" (خلفية شفافة). ما بيحفظ الملف.
# blender -b Charecters.blend --python render_personas.py -- <out_dir>
import bpy, sys, os, math
from mathutils import Vector

out = sys.argv[sys.argv.index("--") + 1]
os.makedirs(out, exist_ok=True)
P = {
    "regular":    ["Customer_MAN_016"],
    "blind":      ["Customer_BLIND_015"],
    "wheelchair": ["Customer_WHEELCHAIR_007"],
    "family":     ["Customer_MAN_021", "Customer_CHILD_012", "Customer_WOMAN_017"],
    "group":      ["Customer_WOMAN_018", "Customer_MAN_022", "Customer_MAN_023", "Customer_WOMAN_019", "Customer_MAN_024"],
}
sc = bpy.context.scene
rigs = {o.name[:-4]: o for o in bpy.data.objects if o.type == 'ARMATURE' and o.name.endswith("_rig")}
home = {n: o.location.copy() for n, o in rigs.items()}

def tree(o):
    yield o
    for c in o.children: yield from tree(c)

for o in bpy.data.objects:
    if o.type in ('MESH', 'ARMATURE', 'EMPTY', 'CURVE'): o.hide_render = True

# إضاءة استوديو + كاميرا
sc.render.engine = 'BLENDER_EEVEE' if 'BLENDER_EEVEE' in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items] else 'BLENDER_WORKBENCH'
sc.render.film_transparent = True
sc.render.resolution_x, sc.render.resolution_y = 720, 960
w = bpy.data.worlds.new("PersonaWorld"); w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.75, 0.75, 0.78, 1); w.node_tree.nodes["Background"].inputs[1].default_value = 0.9
sc.world = w
def light(name, loc, energy, kind='AREA', size=3):
    d = bpy.data.lights.new(name, kind); d.energy = energy
    if kind == 'AREA': d.size = size
    o = bpy.data.objects.new(name, d); sc.collection.objects.link(o); o.location = loc
    o.rotation_euler = (Vector((0, -30, 1.0)) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
light("Key", (-2.5, -34, 3.5), 900); light("Fill", (3, -33, 2), 400); light("Rim", (0, -27, 3), 300)
cd = bpy.data.cameras.new("PCam"); cam = bpy.data.objects.new("PCam", cd); sc.collection.objects.link(cam); sc.camera = cam

for key, names in P.items():
    shown = []
    n = len(names); gap = 0.75
    for i, nm in enumerate(names):
        r = rigs.get(nm)
        if not r: continue
        r.location = Vector(((i - (n - 1) / 2) * gap, -30 + (0.25 if i % 2 else 0), 0))
        for o in tree(r): o.hide_render = False
        shown.append(r)
    bpy.context.view_layer.update()
    # كادر حسب حجمهم
    xs = [v for r in shown for o in tree(r) if o.type == 'MESH' for v in [(o.matrix_world @ Vector(c)) for c in o.bound_box]]
    lo = Vector((min(v.x for v in xs), min(v.y for v in xs), min(v.z for v in xs)))
    hi = Vector((max(v.x for v in xs), max(v.y for v in xs), max(v.z for v in xs)))
    c = (lo + hi) / 2; h = max(hi.z - lo.z, (hi.x - lo.x) * 0.75) * 1.15
    cd.lens = 70
    dist = h / (2 * math.tan(cd.angle_y / 2)) if hasattr(cd, "angle_y") else h * 2.2
    cam.location = Vector((c.x, lo.y - dist - 0.2, c.z + 0.15)); cam.rotation_euler = (Vector((c.x, c.y, c.z)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    sc.render.filepath = os.path.join(out, f"persona_{key}.png")
    bpy.ops.render.render(write_still=True)
    print("PERSONA", key, sc.render.filepath)
    for r in shown:
        r.location = home[r.name[:-4]]
        for o in tree(r): o.hide_render = True
