// SmartWatch.cs — ساعة ذكية على رسغ كل موظف (الموديل من بليندر: Resources/SmartWatch.fbx).
// الوكيل لما يبعت مهمة للموظف: الشاشة بتضوي وبترجف، والموظف بيرفع إيده يطّلع عالساعة لحظة.
using System.Collections;
using System.Collections.Generic;
using UnityEngine;

public class SmartWatch : MonoBehaviour
{
    static GameObject prefab; static bool loaded;
    Renderer screen; Material screenMat;
    Color idleCol = new Color(0.05f, 0.25f, 0.6f);
    StaffAgent owner;
    float flashUntil;
    Vector3 baseScale;

    /// بيركّب الساعة على رسغ الإيد اليسار (arm_L) لموديل الموظف
    public static SmartWatch Attach(StaffAgent s, GameObject model = null)
    {
        if (!s) return null;
        var existing = s.GetComponentInChildren<SmartWatch>(); if (existing) { if (model) DestroyImmediate(existing.gameObject); else return existing; }
        var smr = PickSkin(model ? model : s.gameObject); if (!smr || !smr.sharedMesh) return null;
        var bones = smr.bones; var bind = smr.sharedMesh.bindposes;
        int arm = -1;
        for (int b = 0; b < bones.Length; b++) if (bones[b] && (bones[b].name == "arm_L" || bones[b].name == "arm.L")) arm = b;
        if (arm < 0 || arm >= bind.Length) return null;
        var bone = bones[arm];

        // الرسغ: نقاط الإيد (وزنها لعظمة الإيد) بفضاء الموديل؛ أبعد نقطة = أطراف الأصابع، الرسغ عند ~78% من الكتف
        var mesh = smr.sharedMesh;
        Vector3 shoulder = bind[arm].inverse.MultiplyPoint3x4(Vector3.zero);
        Vector3 tip = shoulder; float far = 0;
        List<Vector3> armPts = new List<Vector3>();
        if (mesh.isReadable)
        {
            var v = mesh.vertices; var w = mesh.boneWeights;
            for (int i = 0; i < v.Length && i < w.Length; i++)
            {
                if (!(w[i].boneIndex0 == arm && w[i].weight0 > 0.5f)) continue;
                armPts.Add(v[i]);
                float d = (v[i] - shoulder).sqrMagnitude; if (d > far) { far = d; tip = v[i]; }
            }
        }
        if (armPts.Count < 10) return null;
        Vector3 axis = (tip - shoulder).normalized;
        float len = (tip - shoulder).magnitude;
        Vector3 wrist = shoulder + axis * len * 0.78f;
        // نص قطر الرسغ من نقاط حوالين هالمقطع
        float rSum = 0; int rN = 0;
        foreach (var p in armPts)
        {
            float along = Vector3.Dot(p - shoulder, axis);
            if (Mathf.Abs(along - len * 0.78f) < len * 0.04f) { rSum += Vector3.Cross(p - wrist, axis).magnitude; rN++; }
        }
        float radius = rN > 0 ? rSum / rN : 0.03f;
        // الشاشة لبرّا (بعيد عن الجسم) وشوي لفوق
        Vector3 centerModel = smr.sharedMesh.bounds.center;
        Vector3 outDir = Vector3.ProjectOnPlane(wrist - new Vector3(centerModel.x, wrist.y, centerModel.z), axis);
        outDir = (outDir.normalized + Vector3.ProjectOnPlane(Vector3.up, axis).normalized * 0.6f).normalized;

        // من فضاء الموديل للعالم (بالوضعية الحالية): عبر العظمة
        Vector3 Pt(Vector3 m) => bone.TransformPoint(bind[arm].MultiplyPoint3x4(m));
        Vector3 Dir(Vector3 m) => bone.TransformDirection(bind[arm].MultiplyVector(m)).normalized;
        Vector3 wWrist = Pt(wrist), wAxis = Dir(axis), wOut = Dir(outDir);
        float wRadius = (Pt(wrist + outDir * radius) - wWrist).magnitude;

        if (!loaded) { prefab = Resources.Load<GameObject>("SmartWatch"); loaded = true; }
        GameObject go;
        if (prefab) go = Instantiate(prefab);
        else
        {
            go = new GameObject("SmartWatch");
            var c = GameObject.CreatePrimitive(PrimitiveType.Cube); Destroy(c.GetComponent<Collider>());
            c.name = "SmartWatch_Screen"; c.transform.SetParent(go.transform, false); c.transform.localScale = new Vector3(0.035f, 0.01f, 0.04f); c.transform.localPosition = Vector3.up * 0.037f;
        }
        go.name = "SmartWatch";
        foreach (var col in go.GetComponentsInChildren<Collider>()) Destroy(col);
        go.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
        go.transform.localScale = Vector3.one;

        // محاور الموديل نفسه (بدون افتراض عن تحويل FBX): "فوق" = من السوار للشاشة، "محور السوار" = أقصر بُعد للسوار
        Renderer band = null, scr = null;
        foreach (var r in go.GetComponentsInChildren<Renderer>())
        {
            if (r.name.Contains("Screen")) scr = r; else if (r.name.Contains("Band")) band = r;
        }
        Vector3 mUp = Vector3.up, mAxis = Vector3.forward; float mR = 0.032f;
        if (band && scr)
        {
            mUp = (scr.bounds.center - band.bounds.center).normalized;
            var e = band.bounds.extents;
            var cands = new[] { Vector3.right, Vector3.up, Vector3.forward };
            float best = float.MaxValue;
            foreach (var a in cands)
            {
                if (Mathf.Abs(Vector3.Dot(a, mUp)) > 0.7f) continue;
                float ext = Mathf.Abs(Vector3.Dot(e, a));
                if (ext < best) { best = ext; mAxis = a; }
            }
            mR = Mathf.Abs(Vector3.Dot(e, mUp));          // نص قطر السوار (بمحور الشاشة)
        }
        // دوّر: محور السوار → محور الإيد، فوق → لبرّا
        var from = Quaternion.LookRotation(mAxis, mUp);
        var to = Quaternion.LookRotation(wAxis, Vector3.ProjectOnPlane(wOut, wAxis));
        float k = Mathf.Clamp(wRadius * 1.08f / Mathf.Max(0.005f, mR), 0.5f, 3f);
        go.transform.localScale = Vector3.one * k;
        go.transform.rotation = to * Quaternion.Inverse(from);
        go.transform.position = wWrist;
        go.transform.SetParent(bone, true);

        var sw = go.AddComponent<SmartWatch>();
        sw.owner = s; sw.screen = scr; sw.baseScale = go.transform.localScale;
        if (scr) { sw.screenMat = scr.material; sw.screenMat.EnableKeyword("_EMISSION"); sw.SetScreen(sw.idleCol); }
        return sw;
    }

    static SkinnedMeshRenderer PickSkin(GameObject g)
    {
        SkinnedMeshRenderer best = null; int n = 0;
        foreach (var smr in g.GetComponentsInChildren<SkinnedMeshRenderer>(true))
            if (smr.sharedMesh && smr.sharedMesh.vertexCount > n) { n = smr.sharedMesh.vertexCount; best = smr; }
        return best;
    }

    void SetScreen(Color c)
    {
        if (!screenMat) return;
        screenMat.color = c;
        if (screenMat.HasProperty("_EmissionColor")) screenMat.SetColor("_EmissionColor", c * 1.5f);
    }

    /// وصلت مهمة/تنبيه من الوكيل: الشاشة بتضوي برتقالي وبترجف، والموظف بيطّلع عالساعة
    public void Ping(bool urgent)
    {
        flashUntil = Time.time + 2.5f;
        if (owner && owner.anim && !owner.anim.carrying && !owner.anim.mop && !owner.anim.wipe) StartCoroutine(Glance());
    }

    /// الموظف أكّد المهمة (watch_ack): علامة ✓ خضرا عالشاشة
    float tickUntil; bool tickDone;
    public void Tick(bool done) { tickUntil = Time.time + 2f; tickDone = done; flashUntil = 0; }

    IEnumerator Glance()
    {
        owner.anim.reach = true;                // بيرفع الإيد قدّامه شوي ويطّلع
        yield return new WaitForSeconds(0.9f);
        if (owner && owner.anim) owner.anim.reach = false;
    }

    void Update()
    {
        bool on = Time.time < flashUntil;
        if (Time.time < tickUntil) { SetScreen(tickDone ? new Color(0.1f, 0.9f, 0.3f) : new Color(0.1f, 0.75f, 0.9f)); transform.localScale = baseScale; return; }
        if (on)
        {
            bool blink = Mathf.Repeat(Time.time * 4f, 1f) < 0.6f;
            SetScreen(blink ? new Color(1f, 0.55f, 0.05f) : new Color(0.3f, 0.15f, 0.02f));
            transform.localScale = baseScale * (1f + Mathf.Sin(Time.time * 60f) * 0.02f);   // رجفة
        }
        else if (screenMat && screenMat.color != idleCol) { SetScreen(idleCol); transform.localScale = baseScale; }
    }
}
