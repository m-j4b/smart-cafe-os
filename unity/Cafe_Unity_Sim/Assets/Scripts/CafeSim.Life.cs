// CafeSim.Life.cs — جزء من CafeSim: شغل الباريستا الفعلي، مهام الموظفين وقت الهدوء (بقرار الوكيل)،
// تنظيف وانسكاب واقعي، وزباين جايين بسيارة على الباركينق.
//
// مهام الوكيل الجديدة (نفس شكل agent_action):
//   {"type":"agent_action","action":"wipe_tables","table":"T3"?, "staff_id":"H2"?, "task_id":"TK-12"?}
//   action: wipe_tables | mop_floor (area: hall|counter|kitchen|entrance|table, أو table) | tidy_storage | restock_bar | prep_station | wipe_counter
//   Unity بيرد بحدث task_started ثم task_done (payload: task_id, action, staff_id, camera)
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

public partial class CafeSim
{
    static readonly HashSet<string> ChoreActions = new HashSet<string> { "wipe_tables", "mop_floor", "tidy_storage", "restock_bar", "prep_station", "wipe_counter" };

    // اتجاه +X تبع Blender داخل Unity (للمسافات الصغيرة حوالين محطة الباريستا)
    Vector3 BX => CityLife.I && CityLife.I.Blender(1, 0) != CityLife.I.Blender(0, 0)
        ? (CityLife.I.Blender(1, 0) - CityLife.I.Blender(0, 0)).normalized : -Right;
    Vector3 B(float x, float y) => CityLife.I ? CityLife.I.Blender(x, y).With(y: floorY) : C;

    // ================================================================ الباريستا (K1) بمحطته جنب الكاشير
    // مطحنة (Blender X 8.55) ← إسبريسو (9.05) ← لف للبار الخلفي (حليب/كاسات) ← رجوع للإسبريسو (بخار الحليب)
    IEnumerator BaristaWork(StaffAgent k, float seconds)
    {
        if (!barista) { yield return k.Work(seconds, true); yield break; }
        Vector3 b = barista.position, grinder = b - BX * 0.4f, machine = b + BX * 0.1f, back = b - BX * 0.25f;
        float part = Mathf.Max(0.6f, seconds / 4f);
        yield return k.walker.Follow(new[] { grinder }); k.walker.FaceNow(grinder + Fwd); yield return k.Handle(part * 0.8f);      // طحن
        yield return k.walker.Follow(new[] { machine }); k.walker.FaceNow(machine + Fwd); yield return k.Handle(part * 1.2f);      // تركيب الفلتر + شوت
        yield return k.walker.Follow(new[] { back });   k.walker.FaceNow(back - Fwd);     yield return k.Handle(part);           // كاسة + حليب من الثلاجة
        yield return k.walker.Follow(new[] { machine }); k.walker.FaceNow(machine + Fwd); yield return k.Work(part, true);         // بخار الحليب + صب
    }

    // الباريستا فاضي: بيمسح الكاونتر، بيرتب البار الخلفي، أو بيستنى عند الماكينة
    IEnumerator BaristaIdle(StaffAgent s)
    {
        if (InKitchen(s.transform.position)) yield return KitchenGo(s, s.home);
        if (!barista) { yield return new WaitForSeconds(1f); yield break; }
        Vector3 b = barista.position;
        float r = Random.value;
        if (r < 0.3f) { var p = b - BX * 0.6f; yield return s.walker.Follow(new[] { p }); yield return s.WipeAt(p + Fwd * 0.55f + Vector3.up * 1.06f, 2.5f); }
        else if (r < 0.55f) { var p = b - BX * 0.3f; yield return s.walker.Follow(new[] { p }); s.walker.FaceNow(p - Fwd); yield return s.Handle(2f); }
        else { yield return s.walker.Follow(new[] { b }); s.walker.FaceNow(b + Fwd); yield return new WaitForSeconds(Random.Range(1.5f, 3f)); }
    }

    // ================================================================ مهام الوكيل وقت الهدوء
    void HandleChore(ServerMsg m, CafeTable t)
    {
        // الوكيل ممكن يبعت المهمة بـ duty (مثلاً action:"duty"/"start_duty", duty:"mop_floor")
        if (!ChoreActions.Contains(m.action) && !string.IsNullOrEmpty(m.duty) && ChoreActions.Contains(m.duty)) m.action = m.duty;
        if (!ChoreActions.Contains(m.action)) { Debug.Log("[Cafe] agent_action ignored: " + m.action); return; }
        // كل موظف بمنطقته: المطبخ والمستودع = K2، البار = K1، الصالة = موظفين الصالة (H1-H3). الكاشير ما بيترك الكاونتر.
        string zone = m.action == "prep_station" || m.action == "tidy_storage" || m.action == "restock_bar" || (m.action == "mop_floor" && m.area == "kitchen") ? "K2"
                    : m.action == "wipe_counter" ? "K1" : "hall";
        var s = !string.IsNullOrEmpty(m.staff_id) ? staff.FirstOrDefault(x => x && x.staffId == m.staff_id) : null;
        if (s && !(zone == "hall" ? s.role == StaffRole.Waiter : s.staffId == zone))
        {
            Debug.Log($"[Cafe] {m.action}: {m.staff_id} isn't in that area, giving it to {(zone == "hall" ? "a hall waiter" : zone)}");
            s = null;
        }
        if (!s) s = zone != "hall" ? staff.FirstOrDefault(x => x && x.staffId == zone)
                 : staff.Where(x => x && x.role == StaffRole.Waiter && !x.onBreak).OrderBy(x => x.Load).FirstOrDefault();
        if (!s) s = zone == "hall" ? HallStaff() : Staff(StaffRole.Kitchen);
        if (!s) return;
        s.Enqueue(Chore(s, m, t));
    }

    // minutes (دقائق محاكاة): المهمة بتتكرر لحد ما يخلص الوقت (أو stop_duty)
    IEnumerator Chore(StaffAgent s, ServerMsg m, CafeTable t)
    {
        s.CurrentChore = new StaffAgent.ChoreInfo { task_id = m.task_id, action = m.action };
        Ev("task_started", t ? t.id : null, dayCmdId, new J().S("task_id", m.task_id).S("action", m.action).S("staff_id", s.staffId).N("minutes", m.minutes));
        float until = m.minutes > 0 ? Time.time + SimSec(m.minutes) : 0f;
        string cam = "table_cam";
        int reps = 0;
        do
        {
            var box = new string[1];
            yield return ChoreOnce(s, m, t, box);
            cam = box[0] ?? cam;
            reps++;
        } while (until > 0 && Time.time < until && reps < 6);
        s.CurrentChore = null;
        Ev("task_done", t ? t.id : null, dayCmdId, new J().S("task_id", m.task_id).S("action", m.action).S("staff_id", s.staffId).S("camera", cam));
    }

    IEnumerator ChoreOnce(StaffAgent s, ServerMsg m, CafeTable t, string[] camOut)
    {
        string cam = "table_cam";
        switch (m.action)
        {
            case "wipe_tables":
                var list = t ? new List<CafeTable> { t } : tables.Where(x => x && x.IsFree).OrderBy(_ => Random.value).Take(3).ToList();
                foreach (var tb in list)
                {
                    yield return s.GoTo(tb.ServicePos);
                    yield return s.WipeAt(tb.TopCenter, 2.5f);
                }
                break;
            case "mop_floor":
                yield return MopArea(s, m.area, t);
                cam = m.area == "kitchen" ? "kitchen_cam" : m.area == "entrance" ? "door_cam" : m.area == "counter" ? "counter_cam" : "table_cam";
                break;
            case "tidy_storage":
                yield return GoStorage(s);
                for (int i = 0; i < 3; i++)
                {   // ينقل صناديق بين الرفوف ويرتبها
                    var box = Prop.Make("StockBox", PrimitiveType.Cube, new Vector3(0.35f, 0.25f, 0.3f), new Color(0.6f, 0.45f, 0.28f));
                    s.walker.FaceNow(B(1.6f, 15.8f)); yield return s.Handle(1.2f);
                    s.Carry(box, false);
                    yield return s.walker.Follow(new[] { B(1.2f + i * 0.5f, 14.45f) });
                    s.walker.FaceNow(B(1.2f + i * 0.5f, 13.8f));
                    s.PutDown(box, B(1.2f + i * 0.5f, 13.85f) + Vector3.up * (0.75f + 0.0f));
                    yield return s.Handle(0.8f);
                    Destroy(box, 1f);
                }
                cam = "back_door_cam";
                yield return LeaveStorage(s);
                break;
            case "restock_bar":
                // K2 بيجيب الحليب من المستودع وبيحطه عالشباك من جوّا المطبخ، والباريستا K1 بياخذه للبار الخلفي
                yield return GoStorage(s);
                s.walker.FaceNow(B(1.6f, 15.8f)); yield return s.Handle(1.2f);
                var crate = Prop.Make("MilkCrate", PrimitiveType.Cube, new Vector3(0.4f, 0.28f, 0.32f), new Color(0.85f, 0.85f, 0.88f));
                s.Carry(crate, false);
                yield return s.walker.Follow(new[] { B(2.6f, 14.8f), B(4.0f, 14.8f) });
                yield return KitchenGo(s, PassStaffSide);
                s.walker.FaceNow(PassTop.With(y: floorY));
                var onPass = PassTop + Right * 0.45f;
                s.PutDown(crate, onPass);
                yield return new WaitForSeconds(0.5f);
                var k1 = staff.FirstOrDefault(x => x && x.staffId == "K1");
                if (k1 && barista) k1.Enqueue(TakeCrateToBar(k1, crate));
                else Destroy(crate, 20f);
                cam = "counter_cam";
                break;
            case "prep_station":
                yield return KitchenGo(s, kitchenWork ? kitchenWork.position : s.home);
                var prep = B(5.8f, 14.45f);
                yield return KitchenGo(s, prep);
                s.walker.FaceNow(B(5.8f, 13.9f));
                yield return s.Handle(3f);
                yield return s.WipeAt(B(5.8f, 13.92f) + Vector3.up * 0.9f, 2.5f);
                cam = "kitchen_cam";
                break;
            case "wipe_counter":
                if (barista) { var p = barista.position - BX * 0.8f; yield return s.GoTo(p); yield return s.WipeAt(p + Fwd * 0.55f + Vector3.up * 1.06f, 3f); }
                cam = "barista_cam";
                break;
        }
        camOut[0] = cam;
    }

    IEnumerator TakeCrateToBar(StaffAgent k1, GameObject crate)
    {
        yield return KitchenGo(k1, PassBarSide);
        k1.walker.FaceNow(PassTop.With(y: floorY));
        if (crate) k1.Carry(crate, false);
        var spot = barista.position - BX * 0.3f;
        yield return k1.walker.Follow(new[] { spot }); k1.walker.FaceNow(spot - Fwd);
        if (crate) k1.PutDown(crate, spot - Fwd * 0.45f + Vector3.up * 1.08f);
        yield return k1.Handle(1.5f);
        if (crate) Destroy(crate, 2f);
    }

    // موظف صالة (مش مطبخ): الأقل شغل، وإذا كلهم بالبريك فالأقل شغل منهم برضو
    StaffAgent HallStaff()
    {
        var hall = staff.Where(x => x && x.role == StaffRole.Waiter).ToList();
        var on = hall.Where(x => !x.onBreak).ToList();
        return (on.Count > 0 ? on : hall).OrderBy(x => x.Load).FirstOrDefault();
    }

    // مسح أرض: 3 بقع بالمنطقة + يافطة أرض مبلولة 15 ثانية
    IEnumerator MopArea(StaffAgent s, string area, CafeTable t)
    {
        Vector3[] spots;
        if (t) { var c = t.ServicePos; spots = new[] { c, c + Right * 0.8f, c - Right * 0.8f }; }
        else switch (area)
        {
            case "kitchen": spots = new[] { B(5.5f, 14.8f), B(8f, 14.8f), B(10.5f, 14.8f) }; break;
            case "counter": spots = new[] { PassHallSide, B(8.5f, 12.8f), B(6.5f, 12.8f) }; break;
            case "entrance": spots = new[] { B(7f, 1.2f), B(6.2f, 1.8f), B(7.8f, 1.8f) }; break;
            default: { var a = lanes.Count > 0 ? lanes[Random.Range(0, lanes.Count)].position : Door + Fwd * -4f; spots = new[] { a, a + Right * 1.2f, a - Right * 1.2f }; break; }
        }
        bool kitchenArea = area == "kitchen";
        if (kitchenArea) yield return KitchenGo(s, spots[0]); else yield return s.GoTo(spots[0]);
        var sign = Prop.WetFloorSign(spots[0] + Right * 0.6f);
        s.props.Add(sign);
        foreach (var p in spots)
        {
            if (kitchenArea) yield return KitchenGo(s, p - Right * 0.01f); else yield return s.walker.Follow(new[] { p });
            yield return s.MopAt(p + (Fwd * 0.7f), 3f);
        }
        s.props.Remove(sign); Destroy(sign, 15f);
        if (kitchenArea && s.role != StaffRole.Kitchen) yield return KitchenGo(s, kitchenDoorOut ? kitchenDoorOut.position : s.home);
    }

    // المستودع: من باب المطبخ ← المطبخ ← الباب الداخلي (Blender X 3.2) ← جوّا المستودع
    IEnumerator GoStorage(StaffAgent s)
    {
        if (!InKitchen(s.transform.position)) { yield return s.GoTo(kitchenDoorOut ? kitchenDoorOut.position : C); if (kitchenDoorIn) yield return s.walker.Follow(new[] { kitchenDoorIn.position }); }
        yield return s.walker.Follow(new[] { B(4.0f, 14.8f), B(2.6f, 14.8f), B(1.6f, 14.9f) });
    }

    IEnumerator LeaveStorage(StaffAgent s)
    {
        yield return s.walker.Follow(new[] { B(2.6f, 14.8f), B(4.0f, 14.8f) });
        if (s.role != StaffRole.Kitchen && kitchenDoorIn) yield return s.walker.Follow(new[] { kitchenDoorIn.position, kitchenDoorOut ? kitchenDoorOut.position : C });
    }

    // ================================================================ تنظيف وانسكاب أوضح
    // تنظيف طاولة: يلم الصحون عالصينية، يمسح بالفوطة، ويرجع الصحون لشباك الطلبات (المطبخ بيغسلها)
    IEnumerator CleanTaskLife(StaffAgent c, CafeTable t)
    {
        yield return c.GoTo(t.ServicePos);
        c.walker.FaceNow(t.transform.position);
        var dishes = t.items.Where(i => i).ToList(); t.items.Clear();
        for (int i = 0; i < dishes.Count; i++)
        {
            c.Carry(dishes[i]);
            dishes[i].transform.localRotation = Quaternion.identity;
            dishes[i].transform.localPosition = new Vector3((i % 3 - 1) * 0.12f, 0, (i / 3) * 0.12f - 0.06f);
            yield return new WaitForSeconds(0.15f);
        }
       yield return c.WipeAt(t.TopCenter, 2.8f);
        if (t.guests.Count == 0 && t.state != TableState.LeftBehind) t.SetState(TableState.Free);
        Ev("table_cleaned", t.id, dayCmdId, new J().S("camera", "table_cam"));
        if (dishes.Count > 0)
        {
            if (c.anim) c.anim.carrying = true;
            yield return c.GoTo(PassSlot(c));
            c.walker.FaceNow(PassTop.With(y: floorY));
            yield return c.Handle(0.6f);
            c.DropCarry();
        }
    }

    // انسكاب: يافطة أرض مبلولة، ممسحة على البقعة، فوطة عالطاولة، والكاسة المقلوبة بتنشال
    IEnumerator SpillTaskLife(StaffAgent c, CafeTable t)
    {
        if (!t.spill) yield break;
        var p = t.spill.transform.position;
        var stand = p + (p - t.transform.position).With(y: 0).normalized * 0.75f;
        yield return c.GoTo(stand);
        var sign = Prop.WetFloorSign(stand + Right * 0.5f);
        if (t.spill) StartCoroutine(ShrinkAway(t.spill, 3.3f));          // البقعة بتصغر وهو بيمسح
        yield return c.MopAt(p, 3.5f);
        if (t.spill) Destroy(t.spill);
        foreach (var d in spillDrops.Where(d => d)) Destroy(d);
        spillDrops.Clear();
        t.spill = null;
        var cup = t.items.FirstOrDefault(i => i && (i.name.Contains("KnockedCup") || (i.transform.eulerAngles.x > 45 && i.transform.eulerAngles.x < 135)));
        if (cup) { t.items.Remove(cup); c.Carry(cup, false); }
        yield return c.GoTo(t.ServicePos);
        yield return c.WipeAt(t.TopCenter, 2f);
        t.SetState(t.guests.Count > 0 ? TableState.Occupied : TableState.Free);
        Ev("spill_cleaned", t.id, dayCmdId, null);
        Destroy(sign, 10f);
        if (cup) { c.DropCarry(); }
    }

    // ================================================================ انسكاب واقعي (موديلات بليندر: Resources/SpillPuddle + KnockedCup)
    static readonly Dictionary<string, GameObject> resCache = new Dictionary<string, GameObject>();
    GameObject SpillModel(string res, string name)
    {
        if (!resCache.TryGetValue(res, out var pf)) resCache[res] = pf = Resources.Load<GameObject>(res);
        GameObject g;
        if (pf)
        {
            g = Instantiate(pf);
            foreach (var col in g.GetComponentsInChildren<Collider>()) Destroy(col);
            foreach (var r in g.GetComponentsInChildren<Renderer>())
                foreach (var m in r.materials)
                    if (m.name.Contains("Coffee") && m.HasProperty("_Glossiness")) { m.SetFloat("_Glossiness", 0.93f); if (m.HasProperty("_Metallic")) m.SetFloat("_Metallic", 0.05f); }   // القهوة لامعة
        }
        else g = Prim(PrimitiveType.Cylinder, res == "SpillPuddle" ? new Vector3(0.6f, 0.003f, 0.45f) : new Vector3(0.08f, 0.06f, 0.08f), new Color(0.3f, 0.17f, 0.06f), name);
        g.name = name;
        return g;
    }

    IEnumerator ShrinkAway(GameObject g, float seconds)
    {
        if (!g) yield break;
        var s0 = g.transform.localScale;
        for (float k = 0; k < 1 && g; k += Time.deltaTime / seconds) { g.transform.localScale = Vector3.Lerp(s0, s0 * 0.05f, k * k); yield return null; }
    }

    // انسكاب عالأرض بعيد عن الطاولات (ممر، قدّام الشباك، المدخل): الكاميرات بتشوفه، الوكيل بيقرر مين يمسحه
    //   Unity → {"event":"spill_detected","spill_id":"SP3","table":null,"area":"aisle","location_ar":"الممر","x":..,"z":..,"severity":"medium","camera":"table_cam"}
    //   الوكيل → {"type":"agent_action","action":"clean_spill","spill_id":"SP3","staff_id":"H2"}   → Unity: spill_cleaned {spill_id}
    public class FloorSpill { public string id, area, cmd; public GameObject puddle, cup, sign; public Vector3 pos; public bool cleaning; }
    readonly Dictionary<string, FloorSpill> floorSpills = new Dictionary<string, FloorSpill>();
    int spillSeq;

    FloorSpill MakeFloorSpill(string area, string cmd)
    {
        if (floorSpills.Count >= 3) return null;
        var opts = new List<(string area, string ar, Vector3 p, string cam)>();
        foreach (var l in lanes) if (l) opts.Add(("aisle", "الممر بين الطاولات", l.position, "table_cam"));
        opts.Add(("counter", "قدّام شباك الطلبات", PassHallSide - Fwd * 0.9f, "counter_cam"));
        opts.Add(("entrance", "عند المدخل", (Door + InDir * 1.6f).With(y: floorY), "door_cam"));
        var pick = opts.Where(o => area == null || o.area == area).OrderBy(_ => Random.value).FirstOrDefault();
        if (pick.ar == null) return null;
        var pos = (pick.p + new Vector3(Random.Range(-0.4f, 0.4f), 0, Random.Range(-0.4f, 0.4f))).With(y: floorY + 0.003f);
        var s = new FloorSpill { id = "SP" + (++spillSeq), area = pick.area, pos = pos, cmd = cmd ?? dayCmdId };
        s.puddle = SpillModel("SpillPuddle", "FloorSpill_" + s.id);
        s.puddle.transform.position = pos; s.puddle.transform.rotation = Quaternion.Euler(0, Random.Range(0, 360f), 0);
        s.puddle.transform.localScale *= Random.Range(0.7f, 1.25f);
        if (Random.value < 0.7f)
        {   // الكاسة اللي وقعت من زبون/صينية
            s.cup = SpillModel("KnockedCup", "FloorSpill_" + s.id + "_Cup");
            var off = Quaternion.Euler(0, Random.Range(0, 360f), 0) * Vector3.forward * 0.35f;
            s.cup.transform.position = pos + off; s.cup.transform.rotation = Quaternion.LookRotation(-off.normalized);
        }
        floorSpills[s.id] = s;
        Ev("spill_detected", null, s.cmd, new J().S("spill_id", s.id).S("area", s.area).S("location_ar", pick.ar)
            .N("x", Mathf.Round(pos.x * 100) / 100f).N("z", Mathf.Round(pos.z * 100) / 100f)
            .S("object", s.cup ? "coffee cup" : "liquid").S("severity", s.puddle.transform.localScale.x > 1.05f ? "high" : "medium").N("conf", 0.9f).S("camera", pick.cam));
        StartCoroutine(FloorSpillFallback(s));
        return s;
    }

    FloorSpill NearestFloorSpill(CafeTable t)
    {
        var free = floorSpills.Values.Where(s => !s.cleaning).ToList();
        if (free.Count == 0) return null;
        return t ? free.OrderBy(s => Vector3.Distance(s.pos, t.transform.position)).First() : free.First();
    }

    void CleanFloorSpill(FloorSpill s, ServerMsg m)
    {
        if (s == null || s.cleaning) return;
        s.cleaning = true;
        var c = m != null ? PickStaff(m, StaffRole.Cleaner, StaffRole.Waiter) : Staff(StaffRole.Cleaner, StaffRole.Waiter);
        if (c) c.EnqueueUrgent(FloorSpillTask(c, s));
    }

    // يافطة "أرض مبلولة" أول، بعدين الممسحة (البقعة بتصغر)، بيشيل الكاسة، وبيشيل اليافطة بعد ما تنشف
    IEnumerator FloorSpillTask(StaffAgent c, FloorSpill s)
    {
        var dir = (c.transform.position - s.pos).With(y: 0); if (dir.sqrMagnitude < 0.01f) dir = -Fwd;
        var stand = s.pos + dir.normalized * 0.8f;
        yield return c.GoTo(stand);
        c.walker.FaceNow(s.pos);
        s.sign = Prop.WetFloorSign(s.pos + Vector3.Cross(Vector3.up, dir.normalized) * 0.7f);
        Ev("task_started", null, s.cmd, new J().S("action", "clean_spill").S("spill_id", s.id).S("staff_id", c.staffId));
        if (s.cup) { c.Carry(s.cup, false); s.cup = null; }
        StartCoroutine(ShrinkAway(s.puddle, 4.5f));
        yield return c.MopAt(s.pos, 4.8f);
        if (s.puddle) Destroy(s.puddle);
        c.DropCarry();
        floorSpills.Remove(s.id);
        Ev("spill_cleaned", null, s.cmd, new J().S("spill_id", s.id).S("area", s.area).S("staff_id", c.staffId).S("camera", "table_cam"));
        var sign = s.sign; s.sign = null;
        if (sign) Destroy(sign, 20f);                                     // اليافطة بتضل لحد ما الأرض تنشف
    }

    IEnumerator FloorSpillFallback(FloorSpill s)
    {
        float t0 = Time.unscaledTime;
        while (floorSpills.ContainsKey(s.id) && !s.cleaning && Time.unscaledTime - t0 < fallbackCleanSeconds * 1.5f) yield return null;
        if (floorSpills.ContainsKey(s.id) && !s.cleaning) CleanFloorSpill(s, null);   // الوكيل ما قرر: أقرب موظف صالة
    }

    // انسكابات عشوائية باليوم: تقريباً وحدة كل ساعتين-ثلاث (أكثر بالذروة لما الصالة مليانة)
    IEnumerator RandomSpillLoop()
    {
        float lastClock = clockMin;
        while (true)
        {
            yield return new WaitForSeconds(1f);
            if (!dayRunning || dayPaused || !randomIncidents) { lastClock = clockMin; continue; }
            float dMin = clockMin - lastClock; lastClock = clockMin;
            if (dMin <= 0) continue;
            int busy = tables.Count(t => t && t.guests.Count > 0);
            float perMin = 1f / 150f * (0.5f + busy / 7f);
            if (Random.value < perMin * dMin) MakeFloorSpill(null, dayCmdId);
        }
    }

    readonly List<GameObject> spillDrops = new List<GameObject>();
    // بقعة غير منتظمة + نقاط حواليها
    void SpillDecor(CafeTable t, Vector3 center)
    {
        var col = new Color(0.33f, 0.19f, 0.07f);
        for (int i = 0; i < 4; i++)
        {
            var d = Prop.Make(t.id + "_SpillDrop", PrimitiveType.Cylinder, new Vector3(Random.Range(0.08f, 0.22f), 0.002f, Random.Range(0.06f, 0.18f)), col);
            d.transform.position = center + new Vector3(Random.Range(-0.45f, 0.45f), 0.004f, Random.Range(-0.35f, 0.35f));
            d.transform.rotation = Quaternion.Euler(0, Random.Range(0, 360f), 0);
            spillDrops.Add(d);
        }
    }

    // ================================================================ زباين بالسيارة
    Transform PickBay()
    {
        if (!CityLife.I || !CityLife.I.Ready || Random.value > carChance || carPrefabs.Count(c => c) == 0) return null;
        var taken = new HashSet<Transform>(bayCar.Where(kv => kv.Value).Select(kv => kv.Key));
        foreach (var g in parked) if (g) taken.Add(parkingBays.Where(b => b).OrderBy(b => Vector3.Distance(b.position, g.transform.position)).First());
        var free = parkingBays.Where(b => b && !taken.Contains(b) && !b.name.Contains("Accessible")).ToList();
        return free.Count > 0 ? free[Random.Range(0, free.Count)] : null;
    }

    // السيارة بتيجي من آخر الشارع، بتصف، والمجموعة بتنزل ورا السيارة
    IEnumerator CarArrival(Transform bay, System.Action<GameObject> got)
    {
        var cars = carPrefabs.Where(c => c).ToList();
        var start = CityLife.I.RoadStartWest();
        var car = CityLife.I.MakeCar(cars[Random.Range(0, cars.Count)], start, BX, "CustomerCar");
        bayCar[bay] = car; got(car);
        yield return CityLife.I.DriveIntoBay(car, bay, 9f);
        yield return new WaitForSeconds(0.6f);
    }

    Vector3 BehindCar(Transform bay) => (bay.position - bay.forward * 2.9f).With(y: floorY);

    // من ورا السيارة ← الرصيف ← مدخل التراس ← الباب
    Vector3[] CarToDoor(Transform bay)
    {
        var walkY = -4.75f;
        var sidewalkAtBay = bay.position - bay.forward * (bay.position - B(0, walkY)).ProjectOn(bay.forward).magnitude;
        return new[] { sidewalkAtBay.With(y: floorY), B(7f, walkY), B(7f, -1.6f), Door };
    }

    IEnumerator WalkGroup(List<CustomerAgent> group, Vector3[] path)
    {
        // ورا بعض (مش كتلة وحدة): كل واحد بيبلش بعد اللي قدّامه بشوي، وكل واحد بمسار جنب الثاني بسنتيمترات
        int done = 0, i = 0;
        foreach (var g in group)
        {
            if (!g) continue;
            float side = ((i % 2 == 0) ? 1 : -1) * 0.18f * ((i + 1) / 2);
            // آخر نقطة: طابور ورا بعض (كل واحد 55 سم ورا اللي قدّامه) بدل ما يوقفوا كلهم بنفس النقطة
            Vector3 lastDir = path.Length > 1 ? (path[path.Length - 1] - path[path.Length - 2]).With(y: 0).normalized : Vector3.zero;
            int idx = i;
            var pts = path.Select((p, k) => k == path.Length - 1 ? p - lastDir * 0.55f * idx : p + Vector3.right * side).ToArray();
            StartCoroutine(Then(Delayed(i * 0.75f, g.walker.Follow(pts)), () => done++));
            i++;
        }
        float until = Time.time + 60f;
        while (done < group.Count(g => g) && Time.time < until) yield return null;
    }

    static IEnumerator Delayed(float seconds, IEnumerator co) { if (seconds > 0) yield return new WaitForSeconds(seconds); yield return co; }

    // زباين ماشيين: بيطلعوا من طرف الرصيف (مش من نص الباب) ورا بعض
    List<CustomerAgent> SpawnOnSidewalk(int n, bool childLast = false)
    {
        var list = new List<CustomerAgent>();
        bool fromWest = Random.value < 0.5f;
        for (int i = 0; i < n; i++)
        {
            Vector3 p = CityLife.I && CityLife.I.Ready
                ? B((fromWest ? 2.2f - i * 0.8f : 11.8f + i * 0.8f), -4.75f + Random.Range(-0.15f, 0.15f))
                : Door - InDir * (3f + i * 0.8f);
            list.Add(SpawnCustomer(p.With(y: floorY), false, childLast && i == n - 1));
        }
        return list;
    }

    IEnumerator WalkToDoor(List<CustomerAgent> group)
    {
        if (CityLife.I && CityLife.I.Ready) yield return WalkGroup(group, new[] { B(7f, -4.75f), B(7f, -1.6f), (Door - InDir * 0.6f).With(y: floorY) });
    }

    // الباب: مجموعة وحدة بتفوت بنفس الوقت، والباقي بيستنوا دورهم بطابور برّا
    int doorUsers;
    IEnumerator DoorTurn(int people)
    {
        float until = Time.time + 45f;
        while (doorUsers >= 1 && Time.time < until) yield return null;
        doorUsers++;
        StartCoroutine(DoorRelease(people * 0.9f + 2.5f));
    }
    IEnumerator DoorRelease(float s) { yield return new WaitForSeconds(s); doorUsers = Mathf.Max(0, doorUsers - 1); }

    // طابور الانتظار (الصالة فل): خط واحد عالرصيف جنب الباب، كل شخص 60 سم ورا اللي قدّامه
    public Vector3 LineSpot(int n) => CityLife.I && CityLife.I.Ready
        ? B(7.7f + 0.6f * n, -3.95f)
        : (Door - InDir * (1.6f + 0.6f * n)).With(y: floorY);

    // بيقعدوا ورا بعض: كل واحد بيمشي بعد اللي قدّامه بثانية تقريباً، فما بيتكدّسوا بالباب
    IEnumerator SitStaggered(List<CustomerAgent> group, CafeTable t)
    {
        if (group.Any(g => g && Outside(g.transform.position))) yield return DoorTurn(group.Count(g => g));
        int done = 0, i = 0, n = group.Count(g => g);
        foreach (var g in group) if (g) StartCoroutine(Then(Delayed(i++ * 0.9f, g.GoSit(t)), () => done++));
        float until = Time.time + 90f;
        while (done < n && Time.time < until) yield return null;
    }

    IEnumerator CarDeparture(GameObject car, Transform bay, List<CustomerAgent> group)
    {
        float until = Time.time + 1800f;
        while (group.Any(g => g) && Time.time < until) yield return null;   // لحتى يركبوا كلهم
        yield return new WaitForSeconds(1f);
        if (car) yield return CityLife.I.DriveOutOfBay(car, bay, 9f);
        if (bay) bayCar.Remove(bay);
    }
}
