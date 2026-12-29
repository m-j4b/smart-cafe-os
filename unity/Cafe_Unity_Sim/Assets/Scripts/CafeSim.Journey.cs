// CafeSim.Journey.cs — جزء من CafeSim (unity_sim/journey_contract.md):
//  1) رحلة "جرّب بنفسك": {"type":"journey","action":"start|view|enter|sit|nfc|leave", ...}
//     الزبون ما بيمشي لحاله: بيستنى كل خطوة من الداشبورد. الكاميرا: pov (journey_pov) أو cctv (أقرب كاميرا شايفته وبتلحقه).
//     بعد كل خطوة: event journey_step_done {journey_id, action}
//  2) {"type":"staff_stats","staff":[{"id":"K1","label":"☕ 42"}]} → رقم فوق راس كل موظف (StaffLabel)
//  3) agent_action جديدة: take_order {table, staff_id, stay_min} / remake_order {table, order_id, item_code} / stop_duty {staff_id}
//  4) event occupancy كل 20 ثانية: عدد الزباين القاعدين فعلاً + المارة برّا (ما بينحسبوا زباين)
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

public partial class CafeSim
{
    // ================================================================ 1) رحلة الزبون
    class Journey
    {
        public string id, persona, cmd;
        public List<CustomerAgent> group = new List<CustomerAgent>();
        public GameObject car; public Transform bay;
        public CafeTable table;
        public bool entered, seated, gone, ready;
        public readonly Queue<JourneyMsg> steps = new Queue<JourneyMsg>();
        public string view = "";
        public Coroutine follow;
        public CustomerAgent Leader => group.FirstOrDefault(g => g);
    }
    readonly Dictionary<string, Journey> journeys = new Dictionary<string, Journey>();
    Journey lastJourney;
    CameraRig rigCache;
    CameraRig Rig => rigCache ? rigCache : (rigCache = FindFirstObjectByType<CameraRig>());

    bool IsJourneyTable(CafeTable t) => t && journeys.Values.Any(j => j.table == t && !j.gone);

    // طلب "جرّب بنفسك": الوكيل بيقرر وقت التحضير ويبعت deliver_order. إذا ما وصل شي خلال وقت معقول، Unity بيحضّر ويوصّل لحاله
    IEnumerator JourneyOrderFallback(CafeTable t)
    {
        float t0 = Time.unscaledTime;
        while (waitingOrder.ContainsKey(t.id) && Time.unscaledTime - t0 < Mathf.Max(90f, fallbackServeSeconds)) yield return null;
        if (waitingOrder.ContainsKey(t.id) && IsJourneyTable(t)) DeliverOrder(t, "local");
    }

    void HandleJourney(string raw)
    {
        JourneyMsg m = null;
        try { m = JsonUtility.FromJson<JourneyMsg>(raw); } catch { }
        if (m == null)
        {   // persona جاي ككائن بدل نص
            try { var s = JsonUtility.FromJson<ServerMsg>(raw); m = new JourneyMsg { type = s.type, action = s.action, table = s.table, command_id = s.command_id, persona = s.persona?.id, guests = s.persona != null ? s.persona.guests : 1, journey_id = s.id }; } catch { }
        }
        if (m == null || string.IsNullOrEmpty(m.action)) return;
        m.raw = raw;
        if (!string.IsNullOrEmpty(m.command_id) && net) net.Ack(m.command_id);
        string key = string.IsNullOrEmpty(m.journey_id) ? (lastJourney != null ? lastJourney.id : "J") : m.journey_id;

        if (m.action == "start")
        {
            if (journeys.TryGetValue(key, out var old)) EndJourney(old);
            var j = new Journey { id = key, persona = string.IsNullOrEmpty(m.persona) ? "regular" : m.persona, cmd = m.command_id };
            journeys[key] = lastJourney = j;
            StartCoroutine(JourneyRunner(j, m));
            return;
        }
        if (!journeys.TryGetValue(key, out var jj)) jj = lastJourney;
        if (jj == null || jj.gone)
        {   // "start" ضاعت (أو الداشبورد بلّش من خطوة بالنص): بنعمل الزبون هلق وبنكمّل الخطوة بعدها
            if (m.action == "view" && (jj == null || jj.gone)) { Debug.Log("[Cafe] journey view: no guest yet"); return; }
            jj = new Journey { id = key, persona = string.IsNullOrEmpty(m.persona) ? "regular" : m.persona, cmd = m.command_id };
            journeys[key] = lastJourney = jj;
            StartCoroutine(JourneyRunner(jj, new JourneyMsg { action = "start", journey_id = key, persona = jj.persona, guests = m.guests }));
        }
        if (m.action == "view") { SetJourneyView(jj, m.mode); StepDone(jj, m); return; }   // الكاميرا فورية حتى لو هو ماشي
        jj.steps.Enqueue(m);
    }

    void StepDone(Journey j, JourneyMsg m)
    {
        Ev("journey_step_done", j.table ? j.table.id : null, m.command_id, new J().S("journey_id", j.id).S("action", m.action));
        if (!string.IsNullOrEmpty(m.command_id) && net) net.Done(m.command_id);
    }

    IEnumerator JourneyRunner(Journey j, JourneyMsg start)
    {
        // --- start: المجموعة بتيجي بسيارة (إذا في موقف فاضي) أو بتوقف عالرصيف قدّام الكافيه
        var kinds = PersonaKinds(j.persona, start.guests);
        int guests = kinds.Length;
        float cc = carChance; carChance = j.persona.Contains("blind") ? -1f : 1.1f;   // الكفيف بيجي مشي
        var bay = CityLife.I && CityLife.I.Ready ? PickBay() : null;
        carChance = cc;
        if (bay) { j.bay = bay; yield return CarArrival(bay, c => j.car = c); }
        Vector3 at = j.car ? BehindCar(bay) : SidewalkSpot();
        for (int i = 0; i < guests; i++)
        {
            var g = SpawnKind(kinds[i], at + Random.insideUnitSphere.With(y: 0) * 0.45f);
            g.personaId = j.persona; g.name = "JourneyGuest_" + j.id + "_" + i;
            j.group.Add(g);
        }
        if (j.car) StartCoroutine(CarDeparture(j.car, bay, j.group));     // بتطلع بس لما يركبوا كلهم
        j.ready = true;
        SetJourneyView(j, j.view == "pov" ? "pov" : "cctv");   // الـ view ممكن وصل قبل ما ينزلوا من السيارة
        StepDone(j, start);

        // --- باقي الخطوات بالترتيب (كل وحدة بتستنى اللي قبلها تخلص)
        while (!j.gone)
        {
            if (j.group.All(g => !g)) { j.gone = true; break; }
            if (j.steps.Count == 0) { yield return null; continue; }
            var m = j.steps.Dequeue();
            switch (m.action)
            {
                case "enter": yield return JourneyEnter(j); break;
                case "sit": yield return JourneySit(j, m.table); break;
                case "nfc": yield return JourneyNfc(j); break;
                case "leave": yield return JourneyLeave(j, m.forget); break;
                // أزرار "جرّب بنفسك" بعد ما يقعد: الزبون بيعمل الحركة، والخادم/الوكيل بيبعت النادل (وإذا ما بعت، Unity بيبعته)
                case "call": case "call_waiter": case "call_staff":
                    if (j.table) { var ld = j.Leader; if (ld) StartCoroutine(ld.RaiseHand(2.5f)); StartCoroutine(CallFallback(j.table)); }
                    break;
                case "order": case "place_order": case "confirm_order":
                    if (j.table)
                    {
                        var sm = JsonUtility.FromJson<ServerMsg>(m.raw ?? "{}");
                        if (sm?.items != null && sm.items.Length > 0) tableOrders[j.table.id] = sm.items.ToList();
                        waitingOrder[j.table.id] = Time.unscaledTime;
                        StartCoroutine(JourneyOrderFallback(j.table));
                    }
                    break;
                case "bill": case "request_bill": case "pay":
                    if (j.table) { var ld = j.Leader; if (ld) StartCoroutine(ld.RaiseHand(1.5f)); }
                    break;
                default: Debug.Log("[Cafe] journey: unknown action " + m.action); break;
            }
            StepDone(j, m);
        }
        if (journeys.TryGetValue(j.id, out var cur) && cur == j) journeys.Remove(j.id);
    }

    // الشخصيات المختارة من "جرّب بنفسك": regular | blind | wheelchair | family (3 مع طفل) | group (5)
    static string[] PersonaKinds(string persona, int guests)
    {
        var p = (persona ?? "").ToLowerInvariant();
        if (p.Contains("blind") || p.Contains("كفيف")) return Fill(new[] { "blind" }, guests, 1);
        if (p.Contains("wheel") || p.Contains("مقعد")) return Fill(new[] { "wheel" }, guests, 1);
        if (p.Contains("family") || p.Contains("عائلة")) return Fill(new[] { "man", "woman", "child" }, guests, 3);
        if (p.Contains("group") || p.Contains("قروب") || p.Contains("friends")) return Fill(new[] { "man", "woman", "man", "woman", "man" }, guests, 5);
        if (p.Contains("couple")) return Fill(new[] { "man", "woman" }, guests, 2);
        if (p.Contains("elder")) return Fill(new[] { "elder" }, guests, 1);
        return Fill(new[] { "man" }, guests, 1);
    }

    static string[] Fill(string[] first, int guests, int dflt)
    {
        int n = Mathf.Clamp(guests > 0 ? guests : dflt, 1, 6);
        var r = new string[n];
        for (int i = 0; i < n; i++) r[i] = i < first.Length ? first[i] : (i % 2 == 0 ? "man" : "woman");
        return r;
    }

    CustomerAgent SpawnKind(string kind, Vector3 pos)
    {
        if (kind == "wheel") return SpawnCustomer(pos, wheelchairPrefabs.Count > 0);
        if (kind == "child") return SpawnCustomer(pos, false, true);
        string key = kind == "blind" ? "BLIND" : kind == "woman" ? "WOMAN" : kind == "elder" ? "ELDER" : "MAN";
        var list = customerPrefabs.Where(x => x && x.name.ToUpperInvariant().Contains("_" + key + "_")).ToList();
        if (list.Count == 0) return SpawnCustomer(pos);
        var prefab = list[Random.Range(0, list.Count)];
        var go = SpawnAgent(prefab, pos, false);
        var c = go.AddComponent<CustomerAgent>();
        c.category = kind == "blind" ? "blind" : kind == "elder" ? "elderly" : "regular";
        return c;
    }

    Vector3 SidewalkSpot() => CityLife.I && CityLife.I.Ready ? B(5.6f, -4.75f) : Door + (door ? -door.forward : Vector3.back) * 4f;

    IEnumerator JourneyEnter(Journey j)
    {
        if (j.entered) yield break;
        var path = j.bay ? CarToDoor(j.bay) : (CityLife.I && CityLife.I.Ready ? new[] { B(7f, -4.75f), B(7f, -1.6f), Door } : new[] { Door });
        var back = j.bay ? path.Reverse().Skip(1).Append(BehindCar(j.bay)).ToArray() : new[] { B(7f, -1.6f), SidewalkSpot() };
        foreach (var g in j.group) if (g) g.exitPath = back;
        var assist = DetectWheelchair(j.group, j.cmd, j.id);
        if (assist != null && !j.bay && path.Length > 1)
        {   // بيوقف برّا الباب لحد ما الموظف ييجي يستقبله
            yield return WalkGroup(j.group, path.Take(path.Length - 1).Append((Door - InDir * 0.9f).With(y: floorY)).ToArray());
            yield return WaitForHost(assist);
            yield return WalkGroup(j.group, new[] { path[path.Length - 1] });
        }
        else { yield return WalkGroup(j.group, path); if (assist != null) yield return WaitForHost(assist); }
        if (assist != null) StartCoroutine(Delayed(20f, MarkAssistDone(assist)));        j.entered = true;
        Ev("customer_entered", null, j.cmd, new J().N("guests", j.group.Count(g => g)).S("camera", "door_cam").S("journey_id", j.id));
    }

    IEnumerator JourneySit(Journey j, string tableId)
    {
        if (!j.entered) yield return JourneyEnter(j);
        var t = Table(tableId) ?? FreeTable();
        if (!t) { Debug.LogWarning("[Cafe] journey sit: no table " + tableId); yield break; }
        if (j.table == t && j.seated) yield break;
        if (j.seated) foreach (var g in j.group) if (g) { g.Stand(); if (j.table) j.table.guests.Remove(g); }   // غيّر طاولته
        if (!t.IsFree && !IsJourneyTable(t)) ClearTableSilently(t);
        j.table = t; t.SetState(TableState.Reserved); relocatedTo.Remove(t.id); waterServed.Remove(t.id);
        foreach (var g in j.group) if (g) g.table = t;
        int n = j.group.Count(g => g);
        yield return SitStaggered(j.group, t);
        t.SetState(TableState.Occupied);
        ServeWater(t, n, j.cmd);
        j.seated = true;
        Ev("guest_seated", t.id, j.cmd, new J().N("guests", n).Arr("needs", new string[0]).S("persona", j.persona).S("camera", "table_cam").S("journey_id", j.id));
    }

    // الجوال بينقر على تاغ الـ NFC بطرف الطاولة
    IEnumerator JourneyNfc(Journey j)
    {
        var g = j.Leader; var t = j.table;
        if (!g || !t) yield break;
        var tag = NfcTagPos(t, g.transform.position);
        var phone = Prop.Make("Phone", PrimitiveType.Cube, new Vector3(0.075f, 0.01f, 0.15f), new Color(0.05f, 0.05f, 0.07f));
        var screen = Prop.Make("PhoneScreen", PrimitiveType.Cube, new Vector3(0.065f, 0.002f, 0.13f), new Color(0.3f, 0.6f, 1f));
        screen.transform.SetParent(phone.transform, false); screen.transform.localPosition = new Vector3(0, 0.6f, 0); screen.transform.localScale = new Vector3(0.87f, 0.4f, 0.87f);
        Vector3 hand = g.transform.position + Vector3.up * 1.0f + g.transform.forward * 0.25f;
        if (g.anim) g.anim.reach = true;
        g.walker.FaceNow(tag);
        for (float k = 0; k < 1; k += Time.deltaTime / 0.6f) { phone.transform.position = Vector3.Lerp(hand, tag + Vector3.up * 0.03f, Mathf.SmoothStep(0, 1, k)); yield return null; }
        yield return new WaitForSeconds(0.8f);                                        // بيب: الجلسة انفتحت
        for (float k = 0; k < 1; k += Time.deltaTime / 0.5f) { phone.transform.position = Vector3.Lerp(tag + Vector3.up * 0.03f, hand, Mathf.SmoothStep(0, 1, k)); yield return null; }
        if (g.anim) g.anim.reach = false;
        Destroy(phone, 2.5f);
        g.walker.FaceNow(t.transform.position);
        Ev("nfc_tap", t.id, j.cmd, new J().S("journey_id", j.id).S("camera", "table_cam"));
    }

    // تاغ الـ NFC الحقيقي على الطاولة (من Blender: Table_NFC_*) أو طرف الطاولة جهة الزبون
    Vector3 NfcTagPos(CafeTable t, Vector3 guest)
    {
        var tag = t.GetComponentsInChildren<Transform>().FirstOrDefault(x => x.name.StartsWith("NFC") || x.name.Contains("_NFC"));
        if (tag) return tag.position;
        var dir = (guest - t.TopCenter).With(y: 0); if (dir.sqrMagnitude < 1e-3f) dir = Vector3.forward;
        return t.TopCenter + dir.normalized * 0.28f;
    }

    IEnumerator JourneyLeave(Journey j, string forget)
    {
        var t = j.table;
        if (t && !string.IsNullOrEmpty(forget))
        {
            bool phone = forget.Contains("جوال") || forget.Contains("موبايل") || forget.Contains("هاتف") || forget.ToLowerInvariant().Contains("phone");
            bool keys = forget.Contains("مفتاح") || forget.Contains("مفاتيح") || forget.ToLowerInvariant().Contains("key");
            var item = phone ? Prim(PrimitiveType.Cube, new Vector3(0.075f, 0.01f, 0.15f), new Color(0.05f, 0.05f, 0.07f), t.id + "_Phone")
                     : keys ? Prim(PrimitiveType.Cube, new Vector3(0.06f, 0.015f, 0.09f), new Color(0.75f, 0.72f, 0.6f), t.id + "_Keys")
                     : Prim(PrimitiveType.Cube, new Vector3(0.32f, 0.24f, 0.12f), new Color(0.1f, 0.1f, 0.12f), t.id + "_Handbag");
            item.transform.position = phone || keys ? t.TopCenter + Vector3.up * 0.01f + Random.insideUnitSphere.With(y: 0) * 0.15f
                                                    : t.SeatPos(0) + Vector3.up * (chairSeatHeight + 0.12f);
            if (t.leftItem) Destroy(t.leftItem);
            t.leftItem = item;
        }
        foreach (var g in j.group) if (g) StartCoroutine(g.Leave());
        yield return new WaitForSeconds(1.5f);
        if (t)
        {
            waitingOrder.Remove(t.id);
            Ev("guest_left", t.id, j.cmd, new J().S("camera", "table_cam").S("journey_id", j.id));
            if (t.leftItem && !string.IsNullOrEmpty(forget))
            {
                yield return new WaitForSeconds(1f);
                t.SetState(TableState.LeftBehind);
                Ev("item_left_behind", t.id, j.cmd, new J().S("object", forget).N("conf", 0.9f).S("camera", "table_cam").S("journey_id", j.id));
            }
            else t.SetState(TableState.NeedsCleaning);
            waitingClean[t.id] = Time.unscaledTime;
            StartCoroutine(CleanFallback(t));
        }
        j.seated = false;
        // الكاميرا بتضل تلحقهم لبرّا؛ لما يختفوا الرحلة بتخلص
        float until = Time.time + 120f;
        while (j.group.Any(g => g) && Time.time < until) yield return null;
        EndJourney(j);
    }

    void EndJourney(Journey j)
    {
        j.gone = true;
        var rig = Rig;
        if (rig && rig.Pov)
        {
            var pc = rig.Pov.GetComponent<JourneyPovCam>(); if (pc && pc.target && j.group.Any(g => g && g.transform == pc.target)) pc.target = null;
            if (rig.cams.Count > 0 && rig.cams[rig.Active] == rig.Pov && j.view == "pov") rig.SwitchTo(null, "table_cam");
        }
    }

    // ---------- الكاميرا: pov = عين الزبون، cctv = أقرب كاميرا مراقبة شايفته (وبتلحقه)
    void SetJourneyView(Journey j, string mode)
    {
        j.view = mode == "pov" ? "pov" : "cctv";
        var rig = Rig; if (!rig) return;
        if (j.view == "pov")
        {
            if (!rig.Pov) return;
            var pc = rig.Pov.GetComponent<JourneyPovCam>();
            if (!pc) pc = rig.Pov.gameObject.AddComponent<JourneyPovCam>();
            if (j.Leader) pc.Follow(j.Leader.transform);
            rig.SwitchTo(CameraRig.PovName);
        }
        else { if (j.follow != null) StopCoroutine(j.follow); j.follow = StartCoroutine(FollowCctv(j)); }
    }

    // ================================================================ 7) عبوة المياه: أول ما يقعدوا النادل بيجيب عبوة (سعر فتح الطاولة)
    //   Unity → {"type":"event","event":"water_served","table":"T3","item_code":"water_bottle","qty":1,"guests":2,"staff_id":"H1"}
    //   الخادم بيخصمها من المخزون وبيضيفها عالفاتورة. إذا الخادم بعت agent_action "serve_water" ما بنكرر.
    readonly HashSet<string> waterServed = new HashSet<string>();
    static GameObject bottlePrefab; static bool bottleLoaded;

    public static GameObject MakeWaterBottle()
    {
        if (!bottleLoaded) { bottlePrefab = Resources.Load<GameObject>("WaterBottle"); bottleLoaded = true; }
        GameObject b;
        if (bottlePrefab)
        {   // الموديل جاي من بليندر بدوران خاص (كان ينام عالطاولة لما الموظف يحطه): بنحطه جوّا أب، والأب بس هو اللي بيلف
            b = new GameObject("WaterBottle");
            var m = Instantiate(bottlePrefab, b.transform, false); foreach (var c in m.GetComponentsInChildren<Collider>()) Destroy(c);
            var rs = m.GetComponentsInChildren<Renderer>();
            if (rs.Length > 0)
            {
                var bb = rs[0].bounds; foreach (var r in rs) bb.Encapsulate(r.bounds);
                // إذا الطول أفقي (العرض أكبر من الارتفاع): نوقّفه
                if (bb.size.y < Mathf.Max(bb.size.x, bb.size.z)) { m.transform.localRotation = (bb.size.x > bb.size.z ? Quaternion.Euler(0, 0, 90) : Quaternion.Euler(90, 0, 0)) * m.transform.localRotation; bb = rs[0].bounds; foreach (var r in rs) bb.Encapsulate(r.bounds); }
                m.transform.localPosition -= new Vector3(bb.center.x, bb.min.y, bb.center.z) - b.transform.position;   // القاعدة على الأرض والمركز بالنص
            }
        }
        else
        {   // احتياط لو الموديل مش موجود
            b = new GameObject("WaterBottle");
            var body = GameObject.CreatePrimitive(PrimitiveType.Cylinder); Destroy(body.GetComponent<Collider>());
            body.transform.SetParent(b.transform, false); body.transform.localScale = new Vector3(0.065f, 0.1f, 0.065f); body.transform.localPosition = Vector3.up * 0.1f;
            body.GetComponent<Renderer>().material = MakeMat(new Color(0.75f, 0.9f, 1f));
        }
        b.name = "WaterBottle";
        return b;
    }

    void ServeWater(CafeTable t, int guests, string cmd)
    {
        if (!t || waterServed.Contains(t.id)) return;
        if (net && net.Connected) { StartCoroutine(WaterIfServerSilent(t, guests, cmd)); return; }   // الخادم بيقرر: بيبعت serve_water، وإذا سكت بنجيبها إحنا
        waterServed.Add(t.id);
        var w = Staff(StaffRole.Waiter);
        if (w) w.EnqueueUrgent(WaterTask(w, t, Mathf.Clamp(guests, 1, 4), guests, cmd));   // قنينة لكل زبون
    }

    IEnumerator WaterIfServerSilent(CafeTable t, int guests, string cmd)
    {
        float until = Time.unscaledTime + 15f;
        while (Time.unscaledTime < until && !waterServed.Contains(t.id)) yield return null;
        if (waterServed.Contains(t.id) || t.guests.Count(g => g && !g.leaving) == 0) yield break;
        waterServed.Add(t.id);
        var w = Staff(StaffRole.Waiter);
        if (w) w.EnqueueUrgent(WaterTask(w, t, Mathf.Clamp(guests, 1, 4), guests, cmd));
    }

    IEnumerator WaterTask(StaffAgent w, CafeTable t, int qty, int guests, string cmd)
    {
        yield return w.GoTo(PassSlot(w));                             // من التلاجة/الشباك
        w.walker.FaceNow(PassTop.With(y: floorY));
        yield return new WaitForSeconds(0.6f);
        var bottles = new List<GameObject>();
        for (int i = 0; i < qty; i++) { var b = MakeWaterBottle(); w.Carry(b); b.transform.localPosition = new Vector3((i - (qty - 1) / 2f) * 0.1f, 0, 0); bottles.Add(b); }
        if (t.guests.Count(g => g && !g.leaving) == 0) { foreach (var b in bottles) Destroy(b); w.DropCarry(); waterServed.Remove(t.id); yield break; }
        yield return w.GoTo(t.ServicePos);
        if (t.guests.Count(g => g && !g.leaving) == 0)          // طلعوا وهو جاي: بيرجّع المي (ما بيضل قناني على طاولة فاضية)
        { foreach (var b in bottles) if (b) Destroy(b); w.DropCarry(); if (w.anim) w.anim.carrying = false; waterServed.Remove(t.id); yield break; }
        w.walker.FaceNow(t.transform.position);
        for (int i = 0; i < bottles.Count; i++)
        {
            var at = Vector3.Lerp(t.TopCenter, t.ItemPos(i), 0.45f).With(y: t.TopCenter.y + 0.005f);   // قدّام كل زبون
            w.PutDown(bottles[i], at); t.items.Add(bottles[i]);
            yield return new WaitForSeconds(0.3f);
        }
        if (w.anim) w.anim.carrying = false;
        Ev("water_served", t.id, cmd, new J().S("item_code", "water_bottle").N("qty", qty).N("guests", guests).S("staff_id", w.staffId).S("camera", "table_cam"));
    }

    // ================================================================ 8) "استدعي النادل": النادل فعلاً بيمشي للطاولة (حتى لو بنص شغلة)
    IEnumerator AnswerCallTask(StaffAgent w, CafeTable t)
    {
        callPending.Remove(t.id);
        yield return w.GoTo(t.ServicePos);
        w.walker.FaceNow(t.transform.position);
        Ev("call_answered", t.id, dayCmdId, new J().S("staff_id", w.staffId).S("camera", "table_cam"));
        var guest = t.guests.FirstOrDefault(g => g && !g.leaving);
        if (guest) StartCoroutine(guest.RaiseHand(0.8f));
        if (w.anim) w.anim.reach = true;
        yield return new WaitForSeconds(1.2f);
        if (w.anim) { w.anim.reach = false; w.anim.raiseHand = true; }      // بيسمع وبيأشر
        yield return new WaitForSeconds(1.5f);
        if (w.anim) w.anim.raiseHand = false;
    }

    public void ChoreInterrupted(StaffAgent s)
    {
        var ch = s.CurrentChore;
        Ev("task_stopped", null, dayCmdId, new J().S("task_id", ch?.task_id).S("action", ch?.action).S("staff_id", s.staffId).S("reason", "guest_needs_service"));
    }

    // لو الخادم ما بعت answer_call خلال 12 ثانية (مثلاً مش متصل)، أقرب نادل بيروح لحاله
    readonly HashSet<string> callPending = new HashSet<string>();
    IEnumerator CallFallback(CafeTable t)
    {
        callPending.Add(t.id);
        float t0 = Time.unscaledTime;
        while (callPending.Contains(t.id) && Time.unscaledTime - t0 < 12f) yield return null;
        if (!callPending.Contains(t.id)) yield break;
        var w = Staff(StaffRole.Waiter);
        if (w) w.EnqueueUrgent(AnswerCallTask(w, t));
    }

    // ================================================================ 6) زبون لحاله على طاولة كبيرة: النادل بيحكي معه وبينقله لطاولة أصغر
    //   {"type":"agent_action","action":"talk_to_guest","table":"T8","staff_id":"H1","seconds":20}   → النادل بيوقف ويحكي (الأسئلة والأجوبة بالداشبورد)
    //   {"type":"agent_action","action":"end_talk","table":"T8"}                                      → خلص الحكي
    //   {"type":"agent_action","action":"relocate_guest","table":"T8","to_table":"T3","staff_id":"H1"} → بيمشي معه للطاولة الجديدة وبيقعده
    //   Unity: talk_started / talk_done / guest_relocated {from, to, guests}
    readonly Dictionary<string, bool> talking = new Dictionary<string, bool>();
    readonly Dictionary<string, string> relocatedTo = new Dictionary<string, string>();

    CafeTable GroupTable(List<CustomerAgent> group, CafeTable t)
    {
        var g = group?.FirstOrDefault(x => x && x.table);
        return g ? g.table : t;
    }

    IEnumerator TalkTask(StaffAgent w, CafeTable t, ServerMsg m)
    {
        yield return w.GoTo(t.ServicePos);
        w.walker.FaceNow(t.transform.position);
        Ev("talk_started", t.id, dayCmdId, new J().S("staff_id", w.staffId).S("camera", "table_cam"));
        float max = m.seconds > 0 ? m.seconds : 25f, t0 = Time.time;
        var guest = t.guests.FirstOrDefault(g => g && !g.leaving);
        int k = 0;
        while (talking.ContainsKey(t.id) && Time.time - t0 < max)
        {   // حكي: إيد النادل بتتحرك، والزبون بيرد بإيده كل شوي
            if (w.anim) w.anim.reach = (k % 2 == 0);
            if (guest && k % 3 == 1) StartCoroutine(guest.RaiseHand(0.8f));
            k++;
            yield return new WaitForSeconds(1.3f);
        }
        if (w.anim) w.anim.reach = false;
        talking.Remove(t.id);
        Ev("talk_done", t.id, dayCmdId, new J().S("staff_id", w.staffId));
    }

    IEnumerator RelocateTask(StaffAgent w, CafeTable from, CafeTable to, ServerMsg m)
    {
        var group = from.guests.Where(g => g && !g.leaving).ToList();
        if (group.Count == 0) yield break;
        if (!to || (!to.IsFree && to.state != TableState.Reserved))
            to = tables.Where(x => x && x != from && x.IsFree && x.SeatCount >= group.Count).OrderBy(x => x.SeatCount).ThenBy(x => Vector3.Distance(x.transform.position, from.transform.position)).FirstOrDefault();
        if (!to) { Debug.Log("[Cafe] relocate_guest: no smaller free table"); yield break; }
        to.SetState(TableState.Reserved);
        talking.Remove(from.id);
        // النادل بيوصل، بيحكي جملتين، وبيأشر عالطاولة الجديدة
        yield return w.GoTo(from.ServicePos);
        w.walker.FaceNow(from.transform.position);
        if (w.anim) w.anim.reach = true;
        yield return new WaitForSeconds(1.5f);
        if (w.anim) { w.anim.reach = false; w.anim.raiseHand = true; }
        w.walker.FaceNow(to.transform.position);
        yield return new WaitForSeconds(1.2f);
        if (w.anim) w.anim.raiseHand = false;
        // أغراضهم على الطاولة: النادل بيحملها معه
        var stuff = from.items.Where(x => x).ToList(); from.items.Clear();
        for (int i = 0; i < stuff.Count; i++) { w.Carry(stuff[i]); stuff[i].transform.localPosition = new Vector3((i % 3 - 1) * 0.12f, 0, (i / 3) * 0.12f); }
        // نقل الطلبات والحكم لرقم الطاولة الجديد
        if (waitingOrder.TryGetValue(from.id, out var wo)) { waitingOrder.Remove(from.id); waitingOrder[to.id] = wo; }
        if (tableOrders.TryGetValue(from.id, out var to2)) { tableOrders.Remove(from.id); tableOrders[to.id] = to2; }
        if (manual.TryGetValue(from.id, out var mf)) { manual.Remove(from.id); manual[to.id] = mf; }
        foreach (var j in journeys.Values) if (j.table == from) j.table = to;
        relocatedTo[from.id] = to.id;
        foreach (var g in group) { g.Stand(); from.guests.Remove(g); g.table = to; }
        int done = 0;
        StartCoroutine(Then(w.GoTo(to.ServicePos), () => done++));
        yield return new WaitForSeconds(0.6f);                       // الزبون بيمشي ورا النادل
        foreach (var g in group) StartCoroutine(Then(g.GoSit(to), () => done++));
        float until = Time.time + 40f;
        while (done < group.Count + 1 && Time.time < until) yield return null;
        w.walker.FaceNow(to.transform.position);
        for (int i = 0; i < stuff.Count; i++) { w.PutDown(stuff[i], to.ItemPos(i)); to.items.Add(stuff[i]); yield return new WaitForSeconds(0.2f); }
        if (w.anim) w.anim.carrying = false;
        to.SetState(TableState.Occupied);
        from.SetState(TableState.Free);
        Ev("guest_relocated", from.id, dayCmdId, new J().S("from", from.id).S("to", to.id).N("guests", group.Count).S("staff_id", w.staffId).S("camera", "table_cam"));
    }

    // help_bar / help_kitchen: الويتر بيوقف عند الشباك من جهة الصالة ويرتب/يجهز (صحون، كاسات) — ما بيدخل ورا الكاونتر ولا المطبخ
    IEnumerator HelpAtPass(StaffAgent w, ServerMsg m)
    {
        w.CurrentChore = new StaffAgent.ChoreInfo { task_id = m.task_id, action = m.action };
        Ev("task_started", null, dayCmdId, new J().S("task_id", m.task_id).S("action", m.action).S("staff_id", w.staffId));
        yield return w.GoTo(PassSlot(w));
        w.walker.FaceNow(PassTop.With(y: floorY));
        float until = Time.time + SimSec(m.minutes > 0 ? m.minutes : 3f);
        while (Time.time < until) yield return w.Handle(Random.Range(1.2f, 2.2f));
        w.CurrentChore = null;
        Ev("task_done", null, dayCmdId, new J().S("task_id", m.task_id).S("action", m.action).S("staff_id", w.staffId).S("camera", "counter_cam"));
    }

    public void AttachPovToJourney()
    {
        var j = lastJourney != null && !lastJourney.gone ? lastJourney : journeys.Values.FirstOrDefault(x => !x.gone);
        var rig = Rig; if (j == null || !rig || !rig.Pov) return;
        j.view = "pov";
        if (j.follow != null) { StopCoroutine(j.follow); j.follow = null; }
        var pc = rig.Pov.GetComponent<JourneyPovCam>(); if (!pc) pc = rig.Pov.gameObject.AddComponent<JourneyPovCam>();
        if (j.Leader && pc.target != j.Leader.transform) pc.Follow(j.Leader.transform);
    }

    IEnumerator FollowCctv(Journey j)
    {
        var rig = Rig; if (!rig) yield break;
        while (!j.ready && !j.gone) yield return null;
        int mine = -1;
        while (!j.gone && j.view == "cctv")
        {
            var g = j.Leader; if (!g) break;
            if (mine >= 0 && rig.Active != mine) break;                     // حدا بدّل الكاميرا يدوي: منوقف اللحاق
            int best = BestCctvFor(rig, g.transform.position + Vector3.up * 1.2f, mine);
            if (best >= 0 && best != rig.Active) rig.Show(best);
            mine = rig.Active;
            yield return new WaitForSecondsRealtime(1f);
        }
    }

    // أقرب كاميرا الزبون جوّا كادرها (مش مخفي ورا حيط). الكاميرا الحالية بتضل إذا لسا شايفته
    static int BestCctvFor(CameraRig rig, Vector3 p, int current)
    {
        int best = -1; float bestD = float.MaxValue;
        for (int i = 0; i < rig.cams.Count; i++)
        {
            var c = rig.cams[i];
            if (!c || CameraRig.IsPov(c)) continue;
            var v = c.WorldToViewportPoint(p);
            if (v.z <= 0.3f || v.x < 0.06f || v.x > 0.94f || v.y < 0.06f || v.y > 0.94f) continue;
            if (Physics.Linecast(c.transform.position, p, out var hit) && Vector3.Distance(hit.point, p) > 0.8f && !hit.transform.GetComponentInParent<CustomerAgent>()) continue;
            if (i == current) return i;
            if (v.z < bestD) { bestD = v.z; best = i; }
        }
        return best;
    }

    // ================================================================ 2) الأرقام فوق الموظفين
    void HandleStaffStats(string raw)
    {
        StaffStatsMsg m = null;
        try { m = JsonUtility.FromJson<StaffStatsMsg>(raw); } catch { }
        if (m?.staff == null) return;
        foreach (var st in m.staff)
        {
            if (st == null || string.IsNullOrEmpty(st.id)) continue;
            var s = staff.FirstOrDefault(x => x && x.staffId == st.id);
            if (s) StaffLabel.Set(s, string.IsNullOrEmpty(st.label) ? st.head.ToString("0") : st.label);
        }
    }

    // كل موظف صالة إله مكان عند الشباك (ما بيتزاحموا وما بيندفعوا للحيط)
    Vector3 PassSlot(StaffAgent w)
    {
        int i = w && w.staffId.Length == 2 && char.IsDigit(w.staffId[1]) ? w.staffId[1] - '1' : 1;
        return (PassHallSide + Right * (Mathf.Clamp(i, 0, 2) - 1) * 0.5f).With(y: floorY);
    }

    // ================================================================ لمبات الطاولات (lamp_contract.md)
    bool lampMsgsSeen;
    float lastLampMsgAt = -999f;
    public bool LampsFromServer => net && net.Connected && Time.unscaledTime - lastLampMsgAt < 30f;

    void HandleLamps(string type, string raw)
    {
        LampMsg m = null;
        try { m = JsonUtility.FromJson<LampMsg>(raw); } catch { }
        if (m == null) return;
        lampMsgsSeen = true; lastLampMsgAt = Time.unscaledTime;
        if (type == "table_lamps") { if (m.lamps != null) foreach (var l in m.lamps) { NoteServerLamp(l); ApplyLamp(l); } }
        else { var one = new LampLine { table = m.table, state = m.state, hex = m.hex, pattern = m.pattern, rgb = m.rgb }; NoteServerLamp(one); ApplyLamp(one); }
    }

    void ApplyLamp(LampLine l)
    {
        var t = l != null ? Table(l.table) : null; if (!t) return;
        Color c = Color.white;
        if (l.rgb != null && l.rgb.Length >= 3) c = new Color(l.rgb[0] / 255f, l.rgb[1] / 255f, l.rgb[2] / 255f);
        else if (!string.IsNullOrEmpty(l.hex)) ColorUtility.TryParseHtmlString(l.hex, out c);
        // الخادم فاكرها وسخة بس هي فعلاً فاضية ونظيفة بالمشهد: بنصحّح الخادم (table_cleaned) وبنضوي أخضر
        if (l.state == "dirty" && t.state == TableState.Free && t.guests.Count == 0 && t.items.Count == 0 && !waitingClean.ContainsKey(t.id))
        {
            if (!lampSync.TryGetValue(t.id, out var last) || Time.unscaledTime - last > 60f)
            {
                lampSync[t.id] = Time.unscaledTime;
                Ev("table_cleaned", t.id, dayCmdId, new J().S("camera", "table_cam").S("reason", "state_sync"));
            }
            // اللون بيضل متل الموقع لحد ما الخادم يرد بالحالة الجديدة (ما بنلوّن من عندنا)
        }
        t.SetLamp(c, l.pattern, l.state);
    }
    readonly Dictionary<string, float> lampSync = new Dictionary<string, float>();

    // ================================================================ 3) أوامر الوكيل الجديدة
    /// الموظف اللي سمّاه الوكيل (staff_id) أو الأقل شغل من الدور
    StaffAgent PickStaff(ServerMsg m, StaffRole r, params StaffRole[] alt)
    {
        var s = !string.IsNullOrEmpty(m.staff_id) ? staff.FirstOrDefault(x => x && x.staffId == m.staff_id) : null;
        if (s && s.role != r && !alt.Contains(s.role)) s = null;   // الوكيل سمّى موظف من منطقة ثانية (مثلاً K2 لتوصيل طلب): بياخذها موظف الدور الصح
        return s ? s : Staff(r, alt);
    }

    // take_order: الويتر بيوقف عند الطاولة stay_min دقيقة (دفتر بإيده) لحد ما يخلصوا طلبهم، وبيرجع
    IEnumerator TakeOrderTask(StaffAgent w, CafeTable t, float stayMin, string taskId)
    {
        Ev("task_started", t.id, dayCmdId, new J().S("task_id", taskId).S("action", "take_order").S("staff_id", w.staffId));
        yield return w.GoTo(t.ServicePos);
        w.walker.FaceNow(t.transform.position);
        var pad = Prop.Make("Notepad", PrimitiveType.Cube, new Vector3(0.1f, 0.012f, 0.15f), new Color(0.95f, 0.95f, 0.9f));
        w.Carry(pad, false);
        pad.transform.localPosition = new Vector3(0.05f, 0.05f, -0.05f); pad.transform.localRotation = Quaternion.Euler(-35f, 0, 0);
        var leader = t.guests.FirstOrDefault(g => g && !g.leaving);
        if (leader) StartCoroutine(leader.RaiseHand(1.2f));
        float until = SimSec(Mathf.Clamp(stayMin > 0 ? stayMin : 2f, 0.3f, 20f)), tt = 0;
        while (tt < until && t.guests.Any(g => g && !g.leaving))
        {   // بيكتب: الإيد بتتحرك شوي
            if (w.anim) w.anim.reach = Mathf.Repeat(tt, 2.2f) < 1.4f;
            if (!dayPaused) tt += Time.deltaTime;
            yield return null;
        }
        if (w.anim) w.anim.reach = false;
        w.DropCarry();
        Ev("task_done", t.id, dayCmdId, new J().S("task_id", taskId).S("action", "take_order").S("staff_id", w.staffId).S("camera", "table_cam"));
    }

    // remake_order: الباريستا (أو الطباخ للأكل) بيعمل الصنف من جديد وبيحطه عالشباك؛ deliver_order remake:true بيوصله
    void RemakeOrder(ServerMsg m, CafeTable t)
    {
        if (!t) return;
        var code = !string.IsNullOrEmpty(m.item_code) ? m.item_code : OrderOf(t).FirstOrDefault()?.item_code ?? "americano_m_hot";
        if (preparing.Contains(t.id)) return;
        if (atPass.TryGetValue(t.id, out var old)) { foreach (var o in old) if (o) Destroy(o); atPass.Remove(t.id); }
        var cook = !string.IsNullOrEmpty(m.staff_id) ? staff.FirstOrDefault(x => x && x.staffId == m.staff_id) : null;
        if (!cook) cook = staff.FirstOrDefault(x => x && x.staffId == (IsDrink(code) ? "K1" : "K2"));
        if (!cook) cook = Staff(StaffRole.Kitchen, StaffRole.Barista);
        preparing.Add(t.id);
        remakeTables.Add(t.id);
        cook.Enqueue(PrepTask(cook, t, new List<MenuLine> { new MenuLine { item_code = code, qty = 1 } }));
        Ev("task_started", t.id, dayCmdId, new J().S("task_id", m.task_id).S("action", "remake_order").S("staff_id", cook.staffId).S("order_id", m.order_id).S("item_code", code));
    }
    readonly HashSet<string> remakeTables = new HashSet<string>();

    // بعد تسليم البديل: الويتر بيرجّع الصنف الغلط عالشباك
    IEnumerator TakeBackWrong(StaffAgent w, CafeTable t, int keepNewest)
    {
        var wrong = t.items.Where(x => x && x.name != "BillFolder").Take(Mathf.Max(0, t.items.Count - keepNewest)).LastOrDefault();
        if (!wrong) yield break;
        t.items.Remove(wrong);
        w.Carry(wrong);
        yield return new WaitForSeconds(0.3f);
        yield return w.GoTo(PassSlot(w));
        w.walker.FaceNow(PassTop.With(y: floorY));
        w.PutDown(wrong, PassTop + Right * 0.45f);
        Destroy(wrong, 3f);
        Ev("wrong_item_returned", t.id, dayCmdId, new J().S("staff_id", w.staffId).S("camera", "counter_cam"));
    }

    // stop_duty: يوقف المهمة الحالية (لو مهمة هدوء) ويرجع يخدم
    void StopDuty(ServerMsg m)
    {
        var list = string.IsNullOrEmpty(m.staff_id) ? staff.Where(x => x && x.OnChore).ToList() : staff.Where(x => x && x.staffId == m.staff_id).ToList();
        foreach (var s in list)
        {
            if (!s.OnChore) continue;
            var ch = s.CurrentChore;
            s.StopDuty();
            if (s.role != StaffRole.Kitchen)
            {   // كان بالمستودع/المطبخ: يطلع للصالة أول
                if (Vector3.Distance(s.transform.position, B(1.6f, 14.9f)) < 2.6f) s.Enqueue(LeaveStorage(s));
                else if (InKitchen(s.transform.position) && kitchenDoorOut) s.Enqueue(KitchenGo(s, kitchenDoorOut.position));
            }
            Ev("task_stopped", null, dayCmdId, new J().S("task_id", ch?.task_id ?? m.task_id).S("action", ch?.action).S("staff_id", s.staffId));
        }
    }

    // ================================================================ 5) حالة الطاولات الكاملة (unity_state): عند الاتصال، كل 10 ثواني، وأول ما تتغير طاولة
    // {"type":"unity_state","reason":"change","clock":"14:35","day_running":true,
    //  "tables":[{"table":"T1","state":"occupied","guests":2,"seated":2,"seats":4,"persona":"regular","journey_id":null,"items":3}]}
    static string StateName(TableState s) => s switch
    {
        TableState.Free => "free", TableState.Occupied => "occupied", TableState.NeedsCleaning => "dirty",
        TableState.Spill => "spill", TableState.Reserved => "reserved", TableState.LeftBehind => "lost", _ => "free"
    };

    string lastStateSig = "";
    void SendUnityState(string reason)
    {
        if (!net) return;
        var sb = new System.Text.StringBuilder("[");
        var sig = new System.Text.StringBuilder();
        bool first = true;
        foreach (var t in tables)
        {
            if (!t) continue;
            int seated = t.guests.Count(g => g && !g.leaving && g.walker && g.walker.Seated);
            int guests = t.guests.Count(g => g && !g.leaving);
            var j = journeys.Values.FirstOrDefault(x => x.table == t && !x.gone);
            var persona = t.guests.FirstOrDefault(g => g)?.personaId;
            if (!first) sb.Append(','); first = false;
            sb.Append(new J().S("table", t.id).S("state", StateName(t.state)).N("guests", guests).N("seated", seated)
                .N("seats", t.SeatCount).S("persona", guests > 0 ? persona : null).S("journey_id", j?.id).N("items", t.items.Count(x => x)).ToString());
            sig.Append(t.id).Append(StateName(t.state)).Append(seated).Append(guests).Append(';');
        }
        sb.Append(']');
        lastStateSig = sig.ToString();
        net.Send(new J().S("type", "unity_state").S("reason", reason).S("clock", ClockText()).B("day_running", dayRunning)
            .N("cars", lastCars = CarsParked()).Raw("tables", sb.ToString()).ToString());
    }

    // سيارات واقفة بالموقف هلأ (الموظفين والزباين)، مش اللي لسا بالطريق
    int lastCars = -1;
    int CarsParked() => parked.Count(g => g) + bayCar.Count(kv => kv.Key && kv.Value && Vector3.Distance(kv.Value.transform.position, kv.Key.position) < 3f);

    string ClockText() { int m = Mathf.FloorToInt(clockMin); return $"{(m / 60) % 24:00}:{m % 60:00}"; }

    IEnumerator StateSyncLoop()
    {
        float lastFull = 0;
        while (true)
        {
            yield return new WaitForSecondsRealtime(1f);
            if (!(net && net.Connected)) continue;
            var sig = new System.Text.StringBuilder();
            foreach (var t in tables) if (t) sig.Append(t.id).Append(StateName(t.state)).Append(t.guests.Count(g => g && !g.leaving && g.walker && g.walker.Seated)).Append(t.guests.Count(g => g && !g.leaving)).Append(';');
            if (sig.ToString() != lastStateSig || CarsParked() != lastCars) { SendUnityState("change"); lastFull = Time.unscaledTime; }
            else if (Time.unscaledTime - lastFull > 10f) { SendUnityState("periodic"); lastFull = Time.unscaledTime; }
        }
    }

    // ================================================================ 4) عدد الناس الحقيقي (للداشبورد): زبون = قاعد على طاولة بس
    IEnumerator OccupancyLoop()
    {
        while (true)
        {
            yield return new WaitForSecondsRealtime(20f);
            if (!(net && net.Connected)) continue;
            int seated = 0, tablesBusy = 0;
            foreach (var t in tables) { if (!t) continue; int n = t.guests.Count(g => g && !g.leaving && g.walker && g.walker.Seated); seated += n; if (n > 0) tablesBusy++; }
            int walking = FindObjectsByType<CustomerAgent>(FindObjectsSortMode.None).Count(c => c && !(c.walker && c.walker.Seated));
            int pedestrians = Walker.All.Count(w => w && w.name.StartsWith("Pedestrian"));
            Ev("occupancy", null, dayCmdId, new J().N("seated_customers", seated).N("tables_occupied", tablesBusy)
                .N("customers_walking", walking).N("pedestrians_outside", pedestrians).S("rule", "customer = seated at a table"));
        }
    }
}
