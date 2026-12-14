// GloveFix.cs — القفازات الزرقاء (U_Glove*) كانت بعض نقاطها مربوطة بعظمة الجسم بدل الإيد،
// فلما الإيد تتحرك بيطلع "خط أزرق" مشدود. هون كل نقاط القفاز بتنربط 100% بعظمة إيدها (arm_L / arm_R).
using System.Collections.Generic;
using UnityEngine;

public static class GloveFix
{
    static readonly Dictionary<Mesh, Mesh> done = new Dictionary<Mesh, Mesh>();

    public static void Apply(GameObject model)
    {
        if (!model) return;
        foreach (var smr in model.GetComponentsInChildren<SkinnedMeshRenderer>(true))
        {
            var src = smr.sharedMesh; if (!src || !src.isReadable) continue;
            var mats = smr.sharedMaterials;
            var glove = new List<int>();
            for (int i = 0; i < mats.Length && i < src.subMeshCount; i++)
                if (mats[i] && mats[i].name.StartsWith("U_Glove")) glove.Add(i);
            if (glove.Count == 0) continue;
            if (done.TryGetValue(src, out var fixedMesh)) { smr.sharedMesh = fixedMesh; continue; }

            var bones = smr.bones; var bind = src.bindposes;
            int armL = -1, armR = -1;
            for (int b = 0; b < bones.Length; b++)
            {
                if (!bones[b]) continue;
                var n = bones[b].name;
                if (n == "arm_L" || n == "arm.L") armL = b;
                else if (n == "arm_R" || n == "arm.R") armR = b;
            }
            if (armL < 0 || armR < 0 || bind.Length <= Mathf.Max(armL, armR)) continue;
            // مكان كل عظمة بفضاء الموديل (من الـ bindpose)
            Vector3 pL = bind[armL].inverse.MultiplyPoint3x4(Vector3.zero), pR = bind[armR].inverse.MultiplyPoint3x4(Vector3.zero);

            var mesh = Object.Instantiate(src); mesh.name = src.name + "_gloveFix";
            var verts = mesh.vertices; var w = mesh.boneWeights;
            if (w == null || w.Length != verts.Length) continue;
            var touched = new HashSet<int>();
            foreach (var sm in glove)
                foreach (var idx in mesh.GetTriangles(sm)) touched.Add(idx);
            foreach (var v in touched)
            {
                // الجهة: العظمة اللي وزنها أكبر بين الإيدين، وإذا ولا وحدة: الأقرب
                float wl = Weight(w[v], armL), wr = Weight(w[v], armR);
                int bone = wl > wr ? armL : wr > wl ? armR : ((verts[v] - pL).sqrMagnitude < (verts[v] - pR).sqrMagnitude ? armL : armR);
                w[v] = new BoneWeight { boneIndex0 = bone, weight0 = 1f };
            }
            mesh.boneWeights = w;
            done[src] = mesh;
            smr.sharedMesh = mesh;
        }
    }

    static float Weight(BoneWeight b, int i) =>
        (b.boneIndex0 == i ? b.weight0 : 0) + (b.boneIndex1 == i ? b.weight1 : 0) + (b.boneIndex2 == i ? b.weight2 : 0) + (b.boneIndex3 == i ? b.weight3 : 0);
}
