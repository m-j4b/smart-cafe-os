# add_knees.py — adds shin_L / shin_R bones (knee joint) to every walking character so they can sit
# with knees bent 90°. Lower leg + shoe vertices move from leg_X to shin_X. Wheelchair users are skipped.
import bpy, bmesh
from mathutils import Vector

def islands_of(me, vids):
    vids = set(vids); bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    seen = set(); out = []
    for v0 in vids:
        if v0 in seen: continue
        st = [bm.verts[v0]]; comp = []; seen.add(v0)
        while st:
            v = st.pop(); comp.append(v.index)
            for e in v.link_edges:
                w = e.other_vert(v)
                if w.index not in seen and w.index in vids: seen.add(w.index); st.append(w)
        out.append(comp)
    bm.free(); return out

def add_knees(o):
    a = o.parent; me = o.data
    if "WHEELCHAIR" in o.name or "shin_L" in a.data.bones: return None
    res = {}
    for side in ("L", "R"):
        g = o.vertex_groups.get("leg_" + side)
        if g is None: continue
        vids = [v.index for v in me.vertices if any(x.group == g.index and x.weight > 0 for x in v.groups)]
        comps = islands_of(me, vids)
        boxes = []
        for c in comps:
            zs = [me.vertices[i].co.z for i in c]; boxes.append((min(zs), max(zs), c))
        # lower leg = tall island whose top is the lowest (above the shoe)
        lows = [b for b in boxes if b[1] - b[0] > 0.15 and b[1] > 0.2]
        hip = a.data.bones["leg_" + side].head_local.z
        knee = min(b[1] for b in lows) if lows else hip * 0.53
        if knee > hip - 0.1: knee = hip * 0.53
        res[side] = (knee, g, vids)
    if not res: return None
    bpy.context.view_layer.objects.active = a
    a.hide_set(False); a.select_set(True)
    win = bpy.context.window_manager.windows[0]
    area = next((ar for ar in win.screen.areas if ar.type == 'VIEW_3D'), win.screen.areas[0])
    ov = dict(window=win, area=area, region=next(r for r in area.regions if r.type == 'WINDOW'), active_object=a, object=a, selected_objects=[a], view_layer=bpy.context.view_layer)
    with bpy.context.temp_override(**ov): bpy.ops.object.mode_set(mode='EDIT')
    eb = a.data.edit_bones
    for side, (knee, g, vids) in res.items():
        leg = eb["leg_" + side]; foot = leg.tail.copy()
        k = Vector((leg.head.x, leg.head.y, knee))
        leg.tail = k
        sh = eb.new("shin_" + side); sh.head = k; sh.tail = Vector((foot.x, foot.y, min(foot.z, 0.06)))
        sh.parent = leg; sh.use_connect = True; sh.roll = leg.roll
    with bpy.context.temp_override(**ov): bpy.ops.object.mode_set(mode='OBJECT')
    for side, (knee, g, vids) in res.items():
        sg = o.vertex_groups.get("shin_" + side) or o.vertex_groups.new(name="shin_" + side)
        move = [i for i in vids if me.vertices[i].co.z < knee - 0.005]
        for i in move:
            w = next(x.weight for x in me.vertices[i].groups if x.group == g.index)
            sg.add([i], w, 'REPLACE'); g.remove([i])
    return {s: round(v[0], 3) for s, v in res.items()}

def run():
    if bpy.context.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
    out = {}
    for o in sorted([o for o in bpy.data.objects if o.type == 'MESH' and o.parent and o.parent.type == 'ARMATURE'
                     and o.name.startswith(("Staff_", "Customer_"))], key=lambda o: o.name):
        r = add_knees(o)
        if r: out[o.name] = r
    return out
