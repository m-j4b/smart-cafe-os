// Walker.cs — يمشي الشخصية على نقاط (بدون NavMesh) مع تجنب تصادم بسيط (Avoidance):
// يبتعد عن الشخصيات الثانية وعن الطاولات (إلا الطاولة اللي رايح عليها)، ورجليه دايماً على الأرض (Y ثابت).
using System.Collections;
using System.Collections.Generic;
using UnityEngine;

public class Walker : MonoBehaviour
{
    public static readonly List<Walker> All = new List<Walker>();

    public float speed = 1.3f;
    public float turnSpeed = 540f;
    [Header("Avoidance")]
    public bool avoid = true;
    public float personRadius = 0.32f;      // نص قطر الشخص
    public float tableRadius = 0.62f;       // نص قطر الطاولة + كراسيها تقريباً
    public float avoidStrength = 1.4f;
    public float stuckSeconds = 4f;         // إذا ما تقدم هالمدة بيكمل للنقطة الجاية
    public bool Moving { get; private set; }
    public bool Seated;                      // زبون قاعد = عائق ثابت

    void OnEnable() { All.Add(this); }
    void OnDisable() { All.Remove(this); }

    public static float FloorY => CafeSim.I ? CafeSim.I.floorY : 0f;

    /// لما مهمة تنقطع بالنص (stop_duty): يوقف مكانه
    public void Halt() { Moving = false; gen++; }
    int gen;                                 // آخر أمر مشي هو اللي بيمشي (أمر جديد بيلغي القديم بدل ما يتصارعوا)

    public IEnumerator Follow(Vector3[] points)
    {
        Moving = true;
        int myGen = ++gen;
        for (int pi = 0; pi < points.Length; pi++)
        {
            var target = points[pi]; target.y = FloorY;
            bool last = pi == points.Length - 1;
            float bestDist = float.MaxValue, lastProgress = Time.time;
            while (true)
            {
                if (!this || gen != myGen) yield break;   // الشخص انمسح (طلع/تنظّف) والكوروتين لسا شغّال على CafeSim
                var pos = transform.position;
                Vector3 flat = target - pos; flat.y = 0;
                float dist = flat.magnitude;
                if (dist < (last ? 0.05f : 0.25f)) break;
                if (dist < bestDist - 0.05f) { bestDist = dist; lastProgress = Time.time; }
                else if (Time.time - lastProgress > stuckSeconds) break;   // عالق: كمّل

                Vector3 dir = flat / dist;
                Vector3 push = avoid ? Avoidance(pos, target, dist) : Vector3.zero;
                Vector3 move = dir + push * avoidStrength;
                float fw = Vector3.Dot(move, dir);
                if (fw < 0.15f) move += dir * (0.15f - fw);   // دايماً في تقدّم
                move.y = 0; move.Normalize();
                Face(move);
                float step = Mathf.Min(speed * Time.deltaTime, dist);
                pos += move * step; pos.y = FloorY;
                transform.position = pos;
                yield return null;
            }
        }
        var p = transform.position; p.y = FloorY; transform.position = p;
        Moving = false;
    }

    Vector3 Avoidance(Vector3 pos, Vector3 target, float distToTarget)
    {
        Vector3 push = Vector3.zero;
        float fade = Mathf.Clamp01((distToTarget - 0.25f) / 0.9f);   // قرب الهدف نخفف (عشان يوصل الكرسي/الطاولة)
        foreach (var w in All)
        {
            if (w == this || !w) continue;
            Vector3 d = pos - w.transform.position; d.y = 0;
            float r = personRadius + w.personRadius + 0.1f, m = d.magnitude;
            if (m < r && m > 1e-3f) push += d / m * (r - m) / r * (w.Seated ? 1.2f : 0.8f) * Mathf.Max(fade, 0.35f);
        }
        var sim = CafeSim.I;
        if (sim)
            foreach (var t in sim.tables)
            {
                if (!t) continue;
                Vector3 tp = t.transform.position;
                Vector3 tt = target - tp; tt.y = 0;
                if (tt.magnitude < tableRadius + 0.9f) continue;          // هاي طاولته: مسموح يقرب
                Vector3 d = pos - tp; d.y = 0;
                float r = tableRadius + personRadius, m = d.magnitude;
                if (m < r + 0.35f && m > 1e-3f)
                {
                    // ادفع للجنب (مماس) مش بس لورا، عشان يلف حوالين الطاولة
                    Vector3 away = d / m;
                    Vector3 side = Vector3.Cross(Vector3.up, away);
                    Vector3 toT = target - pos; toT.y = 0;
                    if (Vector3.Dot(side, toT) < 0) side = -side;
                    push += (away * 0.8f + side) * Mathf.Clamp01((r + 0.35f - m) / 0.35f) * fade;
                }
            }
        return push;
    }

    public void Face(Vector3 dir)
    {
        dir.y = 0;
        if (dir.sqrMagnitude < 1e-4f) return;
        var q = Quaternion.LookRotation(dir);
        transform.rotation = Quaternion.RotateTowards(transform.rotation, q, turnSpeed * Time.deltaTime);
    }

    public void FaceNow(Vector3 point)
    {
        var d = point - transform.position; d.y = 0;
        if (d.sqrMagnitude > 1e-4f) transform.rotation = Quaternion.LookRotation(d);
    }
}
