# تصدير الكافيه كامل (مجسمات + MK_* + كاميرات + أضواء + نصوص) لـ Unity
import bpy, os
# Unity folder found relative to this .blend (repo: ../unity/..., Desktop: ../../Cafe_Unity_Sim/...), or $CAFE_UNITY_ASSETS
_HERE = os.path.dirname(bpy.data.filepath) or os.path.dirname(os.path.abspath(__file__))
UNITY_ASSETS = os.environ.get("CAFE_UNITY_ASSETS") or next((p for p in (os.path.normpath(os.path.join(_HERE, r)) for r in (
    "../unity/Cafe_Unity_Sim/Assets/Unity_Assets", "../../Cafe_Unity_Sim/Cafe_Unity_Sim/Assets/Unity_Assets")) if os.path.isdir(p)),
    os.path.join(_HERE, "unity_export"))
os.makedirs(UNITY_ASSETS, exist_ok=True)
OUT = os.path.join(UNITY_ASSETS, "Cafe_Environment.fbx")
bpy.ops.export_scene.fbx(filepath=OUT, use_selection=False, object_types={'MESH', 'EMPTY', 'CAMERA', 'LIGHT', 'OTHER'},
                         use_mesh_modifiers=True, apply_unit_scale=True, apply_scale_options='FBX_SCALE_ALL',
                         bake_anim=False, path_mode='COPY', embed_textures=True, add_leaf_bones=False)
print("EXPORTED", OUT)
