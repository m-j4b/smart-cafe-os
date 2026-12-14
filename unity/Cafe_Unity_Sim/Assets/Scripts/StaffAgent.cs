// StaffAgent.cs — موظف: عنده دور وطابور مهام بينفذها وحدة وحدة.
// الحمل: صينية تحت الأغراض، والتنزيل بيتحرك بنعومة من الإيد للمكان. أدوات: فوطة (مسح طاولة/كاونتر)، ممسحة (أرض)، صندوق (مستودع).
using System.Collections;
using System.Collections.Generic;
using UnityEngine;

public enum StaffRole { Barista, Waiter, Cleaner, Manager, Courier, Cashier, Kitchen }

public class StaffAgent : MonoBehaviour
{
    public StaffRole role;
    public Vector3 home;
    public string staffId = "S1";
    public string uniform = "ok";        // ok / no_hairnet / no_gloves / no_uniform (للسيناريوهات فقط)
    readonly Queue<IEnumerator> tasks = new Queue<IEnumerator>();
    public int Load => tasks.Count + (busy ? 1 : 0);
    public bool Busy => busy;
    bool busy;

    [HideInInspector] public Walker walker;
    [HideInInspector] public ProceduralWalk anim;
    public Transform hand;   // مكان الحمل قدّام الصدر
    public System.Func<IEnumerator> idle;   // شو يعمل وهو فاضي (موظف الصالة: دورية بين الطاولات)
    public float idleDelay = 1.5f;
    public bool onBreak;                    // بالبريك: ما بياخذ مهام (الوكيل وافق)
    GameObject tray;

    // مهمة وقت الهدوء الحالية (wipe_tables, mop_floor ...) — stop_duty بيوقفها
    public class ChoreInfo { public string task_id, action; }
    public ChoreInfo CurrentChore;
    public bool OnChore => CurrentChore != null;
    public readonly List<GameObject> props = new List<GameObject>();   // أدوات ظاهرة هلق (فوطة، ممسحة، يافطة)

    /// stop_duty: يوقف المهمة اللي بإيده فوراً، يشيل الأدوات، ويرجع لطابور المهام (الطلبات اللي بعدها بتضل)
    public void StopDuty()
    {
        StopAllCoroutines();
        foreach (var p in props) if (p) Destroy(p);
        props.Clear();
        DropCarry();
        if (anim) { anim.wipe = false; anim.mop = false; anim.reach = false; anim.raiseHand = false; }
        if (walker) walker.Halt();
        CurrentChore = null; busy = false;
        StartCoroutine(Worker());
    }

    void Awake()
    {
        walker = GetComponent<Walker>();
        anim = GetComponentInChildren<ProceduralWalk>();
        hand = new GameObject("Hand").transform;
        hand.SetParent(transform, false);
        hand.localPosition = new Vector3(0, 1.02f, 0.38f);
    }

    void Start() { StartCoroutine(Worker()); }

    public void Enqueue(IEnumerator task) { tasks.Enqueue(task); Watch(false); }
    SmartWatch watch; void Watch(bool urgent) { if (!watch) watch = GetComponentInChildren<SmartWatch>(); if (watch) watch.Ping(urgent); }

    /// زبون نادى / طلب جاهز / فاتورة: بتنحط أول الطابور، وإذا الموظف بنص شغلة هدوء (مسح، ممسحة) أو دورية بيوقفها ويروح فوراً
    public void EnqueueUrgent(IEnumerator task)
    {
        var rest = tasks.ToArray(); tasks.Clear();
        tasks.Enqueue(task);
        foreach (var t in rest) tasks.Enqueue(t);
        Watch(true);
        if (OnChore || !busy) { if (OnChore && CafeSim.I) CafeSim.I.ChoreInterrupted(this); StopDuty(); }
    }

    IEnumerator Worker()
    {
        float freeSince = Time.time;
        while (true)
        {
            if (tasks.Count > 0)
            {
                busy = true;
                yield return StartCoroutine(tasks.Dequeue());
                busy = false;
                if (tasks.Count == 0 && idle == null && (transform.position - home).sqrMagnitude > 0.05f)
                    yield return GoTo(home);
                freeSince = Time.time;
            }
            else if (idle != null && Time.time - freeSince > idleDelay)
            {
                yield return StartCoroutine(idle());   // خطوة دورية وحدة، بعدها بيشيك على المهام
            }
            yield return null;
        }
    }

    public IEnumerator GoTo(Vector3 target) => walker.Follow(CafeSim.I.Route(transform.position, target));

    // ---------------------------------------------------------------- حمل وتنزيل
    int Held { get { int n = 0; foreach (Transform c in hand) if (c.gameObject != tray) n++; return n; } }

    /// يحمل غرض. useTray = صينية تحته (أكل/مشروبات/صحون). شنطة أو فاتورة بدون صينية.
    public GameObject Carry(GameObject go, bool useTray = true)
    {
        if (!go) return null;
        if (useTray && !tray)
        {
            tray = Prop.Make("Tray", PrimitiveType.Cylinder, new Vector3(0.42f, 0.006f, 0.42f), new Color(0.12f, 0.12f, 0.13f));
            tray.transform.SetParent(hand, false); tray.transform.localPosition = new Vector3(0, -0.012f, 0.06f);
        }
        go.transform.SetParent(hand, false);
        go.transform.localPosition = Vector3.zero;
        if (anim) { anim.carrying = true; anim.carryOneHand = !useTray; }
        return go;
    }

    public void DropCarry()
    {
        for (int i = hand.childCount - 1; i >= 0; i--) Destroy(hand.GetChild(i).gameObject);
        tray = null;
        if (anim) anim.carrying = false;
    }

    /// تنزيل الغرض بنعومة (قوس صغير من الإيد للمكان) مع مدّ الإيد
    public void PutDown(GameObject go, Vector3 pos)
    {
        if (!go) return;
        go.transform.SetParent(null, true);
        var rot = Quaternion.Euler(0, Random.Range(0, 360f), 0);
        StartCoroutine(Slide(go.transform, pos, rot));
        if (Held == 0) { if (tray) Destroy(tray); tray = null; if (anim) anim.carrying = false; }
    }

    IEnumerator Slide(Transform t, Vector3 to, Quaternion rot)
    {
        if (anim) anim.reach = true;
        Vector3 from = t.position; Quaternion r0 = t.rotation;
        for (float k = 0; k < 1 && t; k += Time.deltaTime / 0.28f)
        {
            float e = Mathf.SmoothStep(0, 1, k);
            t.position = Vector3.Lerp(from, to, e) + Vector3.up * Mathf.Sin(e * Mathf.PI) * 0.06f;
            t.rotation = Quaternion.Slerp(r0, rot, e);
            yield return null;
        }
        if (t) { t.position = to; t.rotation = rot; }
        if (anim) anim.reach = false;
    }

    public IEnumerator Work(float seconds, bool wipe = false)
    {
        if (anim) anim.wipe = wipe;
        yield return new WaitForSeconds(seconds);
        if (anim) anim.wipe = false;
    }

    /// شغل بالإيدين قدّامه (تحضير، ترتيب رفوف) — الإيد ممدودة وبتتحرك
    public IEnumerator Handle(float seconds)
    {
        if (anim) anim.reach = true;
        yield return new WaitForSeconds(seconds);
        if (anim) anim.reach = false;
    }

    // ---------------------------------------------------------------- تنظيف
    /// مسح سطح (طاولة/كاونتر) بفوطة: الفوطة بتلف دواير على السطح والإيد بتتبعها
    public IEnumerator WipeAt(Vector3 surface, float seconds)
    {
        walker.FaceNow(surface);
        var cloth = Prop.Make("Cloth", PrimitiveType.Cube, new Vector3(0.2f, 0.012f, 0.14f), new Color(0.15f, 0.45f, 0.85f));
        props.Add(cloth);
        if (anim) anim.wipe = true;
        for (float t = 0; t < seconds; t += Time.deltaTime)
        {
            float a = t * 5f;
            cloth.transform.position = surface + new Vector3(Mathf.Cos(a) * 0.22f, 0.012f, Mathf.Sin(a) * 0.16f);
            cloth.transform.rotation = Quaternion.Euler(0, a * 20f, 0);
            yield return null;
        }
        if (anim) anim.wipe = false;
        props.Remove(cloth); Destroy(cloth);
    }

    /// مسح أرض بممسحة: العصا بإيديه والراس بيروح ويجي على الأرض
    public IEnumerator MopAt(Vector3 spot, float seconds)
    {
        walker.FaceNow(spot);
        var mop = Prop.Mop();
        props.Add(mop);
        if (anim) anim.mop = true;
        var dir = (spot - transform.position).With(y: 0);
        if (dir.magnitude > 0.75f) spot = transform.position + dir.normalized * 0.75f;      // راس الممسحة قريب من رجليه (مش بعيد)
        Vector3 side = Vector3.Cross(Vector3.up, dir.normalized);
        var stick = mop.transform.Find("MopStick");
        for (float t = 0; t < seconds; t += Time.deltaTime)
        {
            var head = spot + side * Mathf.Sin(t * 3.2f) * 0.35f; head.y = Walker.FloorY + 0.02f;
            var grip = hand.position;
            mop.transform.position = head;
            mop.transform.rotation = Quaternion.FromToRotation(Vector3.up, (grip - head).normalized);
            if (stick) { float L = Mathf.Clamp((grip - head).magnitude, 0.6f, 1.4f); stick.localScale = new Vector3(0.03f, L / 2f, 0.03f); stick.localPosition = new Vector3(0, L / 2f, 0); }   // العصا بتوصل للإيد بالضبط
            yield return null;
        }
        if (anim) anim.mop = false;
        props.Remove(mop); Destroy(mop);
    }
}

/// أدوات صغيرة بتنعمل وقت الحاجة (بدون موديلات إضافية)
public static class Prop
{
    public static GameObject Make(string name, PrimitiveType t, Vector3 scale, Color c)
    {
        var g = GameObject.CreatePrimitive(t);
        Object.Destroy(g.GetComponent<Collider>());
        g.name = name; g.transform.localScale = scale;
        g.GetComponent<Renderer>().material = CafeSim.MakeMat(c);
        return g;
    }

    /// ممسحة: راس (pivot عالأرض) + عصا 1.3 م لفوق
    public static GameObject Mop()
    {
        var root = new GameObject("Mop");
        var head = Make("MopHead", PrimitiveType.Cube, new Vector3(0.38f, 0.05f, 0.12f), new Color(0.85f, 0.85f, 0.8f));
        head.transform.SetParent(root.transform, false); head.transform.localPosition = new Vector3(0, 0.025f, 0);
        var stick = Make("MopStick", PrimitiveType.Cylinder, new Vector3(0.03f, 0.65f, 0.03f), new Color(0.72f, 0.72f, 0.75f));   // ألمنيوم (مش أزرق زي القفازات)
        stick.transform.SetParent(root.transform, false); stick.transform.localPosition = new Vector3(0, 0.67f, 0);
        return root;
    }

    /// يافطة "أرض مبلولة" صفرا (A-frame)
    public static GameObject WetFloorSign(Vector3 pos)
    {
        var root = new GameObject("WetFloorSign"); root.transform.position = pos.With(y: Walker.FloorY);
        for (int s = -1; s <= 1; s += 2)
        {
            var p = Make("Panel", PrimitiveType.Cube, new Vector3(0.3f, 0.6f, 0.01f), new Color(1f, 0.82f, 0.05f));
            p.transform.SetParent(root.transform, false);
            p.transform.localPosition = new Vector3(0, 0.29f, s * 0.08f); p.transform.localRotation = Quaternion.Euler(s * 15f, 0, 0);
        }
        return root;
    }
}
