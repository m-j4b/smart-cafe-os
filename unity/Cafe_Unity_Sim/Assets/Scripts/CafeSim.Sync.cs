// CafeSim.Sync.cs — الخادم هو مصدر الحقيقة لما نكون متصلين.
// الخادم بيبعت table_lamps (صورة كل الطاولات) كل 5 ث. إذا طاولة بالمشهد ضلّت مختلفة عن الخادم لفترة،
// بنعدّل المشهد ليطابق (زباين بيطلعوا / مجموعة بتقعد / تصير وسخة أو نظيفة). وكل التحكم من الداشبورد.
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

public partial class CafeSim
{
    // ---------- واجهة التطوير: بالمتصفح أو لما نكون متصلين بالداشبورد بنخفي الأزرار (F2 بيظهرها للتجربة)
    public static bool devToggle;
    public static bool ShowDevUi => devToggle || (!WebSock.Browser && !(I && I.net && I.net.Connected));

    // ---------- آخر حالة من الخادم لكل طاولة
    readonly Dictionary<string, string> srvLamp = new Dictionary<string, string>();
    readonly Dictionary<string, float> srvMismatchSince = new Dictionary<string, float>();
    readonly Dictionary<string, float> syncBusyUntil = new Dictionary<string, float>();
    bool srvDayRunning;
    public int syncFixes;
    public bool obeyServerTables = false;       // true = المشهد بيمشي ورا حالة الطاولات بالخادم (السلوك القديم)                       // كم مرة صحّحنا المشهد (للعرض)

    const float LocalGrace = 10f;               // بعد أي تغيير محلي: نستنى الخادم يلحق
    const float MismatchHold = 6f;              // لازم الاختلاف يضل هالقد قبل ما نصحّح

    static int SrvClass(string lamp)            // 0 = فاضية نظيفة, 1 = عليها زباين, 2 = وسخة, -1 = ما بنلمسها
    {
        switch (lamp)
        {
            case "free": return 0;
            case "occupied": case "call": case "bill": case "ready": case "problem": return 1;
            case "dirty": return 2;
            default: return -1;                 // spill / lost / reserved / paged / off: الوضع المحلي بيتعامل معها
        }
    }

    int LocalClass(CafeTable t)
    {
        if (t.guests.Any(g => g && !g.leaving)) return 1;
        if (t.state == TableState.NeedsCleaning) return 2;
        if (t.state == TableState.Free) return 0;
        return -1;                              // محجوزة / انسكاب / غرض منسي / مجموعة جاية: ما بنقارن
    }

    void NoteServerLamp(LampLine l)
    {
        if (WorldFresh) return;                 // world_state أدق من اللمبة
        if (l == null || string.IsNullOrEmpty(l.table) || string.IsNullOrEmpty(l.state)) return;
        srvLamp[l.table.ToUpperInvariant()] = l.state;
    }

    void OnWelcomeSync(ServerMsg m)
    {
        srvDayRunning = m.day_running;
        // يوم الخادم واقف ويومنا شغّال (من اتصال قديم): الخادم هو الصح
        if (!m.day_running && dayRunning && (WebSock.Browser || !autoStartDayOnPlay)) StartCoroutine(EndDay());
    }

    IEnumerator ServerSyncLoop()
    {
        var wait = new WaitForSecondsRealtime(2f);
        while (true)
        {
            yield return wait;
            // اللعبة هي الكافيه: السيستم بيشوف وبيقرر شغل الموظفين، بس ما بيحرّك زباين ولا بيطلّعهم.
            // (قبل: لما الكاميرا تغلط، كان يطلّع زباين وهم رايحين يقعدوا، أو يجيب زباين لطاولة فاضية)
            if (!obeyServerTables || !(net && net.Connected) || !dayRunning || !LampsFromServer || ffActive) { srvMismatchSince.Clear(); continue; }
            foreach (var t in tables)
            {
                if (!t || IsJourneyTable(t) || waitQueue.Any(w => w != null && w.table == t)) continue;
                if (!srvLamp.TryGetValue(t.id.ToUpperInvariant(), out var lamp)) continue;
                int want = SrvClass(lamp), have = LocalClass(t);
                if (want < 0 || have < 0 || want == have) { srvMismatchSince.Remove(t.id); continue; }
                float now = Time.unscaledTime;
                if (now - t.lastChange < LocalGrace) continue;
                if (syncBusyUntil.TryGetValue(t.id, out var busy) && now < busy) continue;
                if (!srvMismatchSince.TryGetValue(t.id, out var since)) { srvMismatchSince[t.id] = now; continue; }
                if (now - since < MismatchHold) continue;
                srvMismatchSince.Remove(t.id);
                syncBusyUntil[t.id] = now + 25f;
                syncFixes++;
                Debug.Log($"[Cafe] sync {t.id}: scene={have} server={lamp}");
                ApplyServerTable(t, want);
            }
        }
    }

    void ApplyServerTable(CafeTable t, int want)
    {
        switch (want)
        {
            case 0:     // فاضية: الزباين بيطلعوا بهدوء والطاولة نظيفة
            case 2:     // وسخة: الزباين بيطلعوا وبيضل الأغراض
                foreach (var g in t.guests.ToList()) if (g && !g.leaving) StartCoroutine(g.Leave());
                t.guests.Clear();
                waitingOrder.Remove(t.id);
                if (want == 0)
                {
                    t.ClearItems();
                    if (t.spill) Destroy(t.spill);
                    waitingClean.Remove(t.id);
                    t.SetState(TableState.Free);
                }
                else { t.SetState(TableState.NeedsCleaning); if (!waitingClean.ContainsKey(t.id)) { waitingClean[t.id] = Time.unscaledTime; StartCoroutine(CleanFallback(t)); } }
                break;
            case 1:     // عليها زباين بالخادم (طلب من المنيو / الداشبورد): مجموعة بتدخل وبتقعد
                if (t.state == TableState.NeedsCleaning) ClearTableSilently(t);
                StartCoroutine(GroupVisit(dayCmdId, t, null, srvGuests.TryGetValue(t.id.ToUpperInvariant(), out var sg) && sg > 0 ? sg : Random.Range(1, 3), null));
                break;
        }
    }

    // ---------- أوامر التحكم من الداشبورد (كل اللي كان بأزرار يونيتي)
    bool HandleControlCommand(string id, ServerMsg m)
    {
        var rig = FindFirstObjectByType<CameraRig>();
        string mode = (m.mode ?? "").ToLowerInvariant();
        switch (m.scenario)
        {
            case "set_time_of_day": case "time_of_day":
            {
                bool eve = mode == "evening" || mode == "night" || mode == "eve";
                if (rig) rig.SetEvening(eve, !dayRunning); else SetTimeOfDay(eve);
                break;
            }
            case "set_crowd": case "crowd":
            {
                bool pk = mode == "peak" || mode == "busy" || m.urgent;
                if (rig) rig.SetPeak(pk); else SetCrowd(pk);
                break;
            }
            case "switch_camera": case "set_camera":
                if (rig) rig.SwitchTo(m.camera, m.alias, m.index);
                break;
            case "show_dev_ui": devToggle = true; break;
            case "hide_dev_ui": devToggle = false; break;
            default: return false;
        }
        if (net) net.Done(id);
        return true;
    }

    // ---------- شريط حالة صغير بدل الأزرار
    void CompactHud(bool online)
    {
        int h = (int)(clockMin / 60), mi = (int)(clockMin % 60);
        string st = online
            ? $"● Live · controlled from the dashboard   {(!cafeOpen ? "cafe closed" : dayRunning ? (dayPaused ? "paused" : "day running") : "day not started")}  {worldDate} {h:00}:{mi:00}  x{speed}"
            : WebSock.Browser ? "○ Connecting to the cafe server…" : "○ Offline (" + (net ? net.LastError : "no client") + ")";
        if (Screen.width < 520)                     // الإطار الصغير بالداشبورد: سطر قصير
            st = online ? (dayRunning ? $"● Live {h:00}:{mi:00} x{speed}" : (!cafeOpen ? "● Live · closed" : "● Live · day not started")) : "○ Connecting…";
        float bw = Mathf.Min(470, Screen.width - 12);
        var ls = new GUIStyle(GUI.skin.label) { fontSize = Screen.width < 520 ? 11 : 13 };
        GUI.Box(new Rect(6, 6, bw, 22), "");
        GUI.Label(new Rect(12, 8, bw - 8, 20), st, ls);
        if (!WebSock.Browser && GUI.Button(new Rect(486, 10, 50, 26), "Dev")) devToggle = true;
    }

    // ---------- world_state: كل شي من الخادم (طاولات، زباين، لمبات، اليوم والساعة)
    float lastWorldAt = -999f;
    bool WorldFresh => net && net.Connected && Time.unscaledTime - lastWorldAt < 10f;
    readonly Dictionary<string, int> srvGuests = new Dictionary<string, int>();
    int dayMismatch;
    public bool cafeOpen = true;
    string worldDate = "";

    void HandleWorld(string raw)
    {
        WorldMsg w = null;
        try { w = JsonUtility.FromJson<WorldMsg>(raw); } catch { }
        if (w == null) return;
        lastWorldAt = Time.unscaledTime; lastLampMsgAt = Time.unscaledTime; lampMsgsSeen = true;
        cafeOpen = w.open;
        if (w.tables != null)
            foreach (var x in w.tables)
            {
                if (x == null || string.IsNullOrEmpty(x.table)) continue;
                string tid = x.table.ToUpperInvariant();
                if (!string.IsNullOrEmpty(x.state)) srvLamp[tid] = x.state;
                srvGuests[tid] = x.guests;
                if (!string.IsNullOrEmpty(x.lamp)) ApplyLamp(new LampLine { table = x.table, state = x.lamp, hex = x.lamp_hex });
            }
        var d = w.day;
        if (d == null) return;
        if (!string.IsNullOrEmpty(d.date)) worldDate = d.date;
        bool srvRun = w.open && (d.status == "running" || d.status == "paused");
        srvDayRunning = srvRun;
        // اليوم نفسه: إذا ضل مختلف رسالتين ورا بعض، بنمشي ورا الخادم
        if (srvRun != dayRunning) dayMismatch++; else dayMismatch = 0;
        if (dayMismatch >= 2)
        {
            dayMismatch = 0;
            if (srvRun) { StartDay(NewLocalId(), new ServerMsg { speed = d.speed > 0 ? d.speed : 2 }); }
            else StartCoroutine(EndDay());
        }
        if (!dayRunning) return;
        if (!string.IsNullOrEmpty(d.clock)) { float c = ParseClock(d.clock, clockMin); if (Mathf.Abs(c - clockMin) > 3f) clockMin = c; }
        if (d.status == "paused" && !dayPaused) { dayPaused = true; Time.timeScale = 0.0001f; }
        else if (d.status == "running" && dayPaused) { float keep = simMinPerSec; dayPaused = false; SetSpeed(speed, false); simMinPerSec = keep; }
        if (d.speed > 0 && Mathf.RoundToInt(d.speed) != speed && d.status == "running") SetSpeed(Mathf.RoundToInt(d.speed), d.sim_min_per_s <= 0);
        if (d.sim_min_per_s > 0) simMinPerSec = d.sim_min_per_s;
    }

    // ---------- تخطي أيام (الوكيل بيشغّل N أيام عالخادم): بنوقف ونعرض رسالة لحد done
    bool ffActive; int ffDays; float ffSince;

    bool HandleFastForward(string id, ServerMsg m)
    {
        if (m.scenario == "fast_forward")
        {
            if (m.status == "done") ffActive = false;
            else
            {
                ffActive = true; ffDays = Mathf.Max(1, m.days); ffSince = Time.unscaledTime;
                if (dayRunning) StartCoroutine(EndDay());
            }
            if (net) net.Done(id);
            return true;
        }
        if (ffActive && m.scenario != "start_normal_day") { if (net) net.Done(id); return true; }   // ما بنعمل شي لحد ما يخلص
        if (ffActive) ffActive = false;
        return false;
    }

    void FastForwardOverlay()
    {
        if (!ffActive) return;
        float ow = Mathf.Min(460, Screen.width - 10); var r = new Rect(Screen.width / 2f - ow / 2, Screen.height / 2f - 40, ow, 80);
        GUI.Box(r, ""); GUI.Box(r, "");
        int dots = (int)((Time.unscaledTime - ffSince) * 2) % 4;
        var st = new GUIStyle(GUI.skin.label) { alignment = TextAnchor.MiddleCenter, wordWrap = true, fontSize = Screen.width < 520 ? 13 : 20 };
        GUI.Label(r, $">> The agent is running {ffDays} work days{new string('.', dots)}", st);   // IMGUI ما بيكتب عربي
    }

    // يوم جديد من الخادم: كل الطاولات نظيفة وفاضية، بلا زباين من اليوم اللي قبل
    void ResetSceneForNewDay()
    {
        foreach (var t in tables) if (t && !IsJourneyTable(t)) ClearTableSilently(t);
        foreach (var w in waitQueue) if (w != null) foreach (var g in w.group) if (g) Destroy(g.gameObject);
        waitQueue.Clear();
        foreach (var c in FindObjectsByType<CustomerAgent>(FindObjectsSortMode.None))
            if (c && !tables.Any(t => t && IsJourneyTable(t) && t.guests.Contains(c))) Destroy(c.gameObject);
        srvMismatchSince.Clear(); syncBusyUntil.Clear(); waterServed.Clear();
    }
}