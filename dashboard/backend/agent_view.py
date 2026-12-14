"""One clear picture of the agent for the judges (dashboard "🧠 الوكيل"): what it watches, what it decided and why,
what it controls, what waits for the manager, and where it is in its loop (observe -> plan -> act -> verify).
Pure read: it only collects what the other parts already know."""
from datetime import datetime

from .shift_agent import TOOL_INFO
from .watch import ACTION_AR

LEVEL = {"ok": 0, "warn": 1, "bad": 2}


def _tool_ar(name):
    if name in TOOL_INFO:
        return TOOL_INFO[name][0]
    if name in ACTION_AR:
        return ACTION_AR[name][1]
    return name or "مراقبة"


def _age_s(ts):
    try:
        return max(0, int((datetime.now() - datetime.fromisoformat(str(ts)[:19])).total_seconds()))
    except Exception:
        return None


def overview(data, day, shift, vision_hub, pantry, procurement, watches, lamps, hub, desk):
    tables = data.get_tables()
    if watches:
        watches.sync()
    running = day.running
    # ------------------------------------------------ 1) what it watches now
    sens = []
    vs = vision_hub.status()
    live = vision_hub.vision_live()
    cams = vs["analysis"]["cameras_analysed"]
    sens.append({"icon": "📷", "name": "الكاميرات (يولو)", "level": "ok" if live else "warn",
                 "text": (f"{cams} كاميرا بتتحلل، {vs['analysis']['tables_mapped']} طاولة مربوطة بالكاميرات" if live else
                          "الكاميرات مش متصلة هلأ: الوكيل بيعتمد على أحداث المقهى (يونيتي/النظام)")})
    st = {}
    for t in tables:
        st[t["state"]] = st.get(t["state"], 0) + 1
    occ = st.get("Occupied", 0)
    dirty = st.get("Needs Cleaning", 0)
    spill = st.get("Spill Alert", 0)
    sens.append({"icon": "🪑", "name": "الطاولات", "level": "bad" if spill else "warn" if dirty >= 3 else "ok",
                 "text": f"{occ} مشغولة · {st.get('Clean', 0)} فاضية · {dirty} بدها تنظيف" + (f" · {spill} انسكاب" if spill else "")})
    if running:
        k = day.kitchen_load()
        bq, kq = k["stations"]["bar"]["queue_min"], k["stations"]["kitchen"]["queue_min"]
        sens.append({"icon": "☕", "name": "الطلبات والبار والمطبخ", "level": "bad" if max(bq, kq) >= 12 else "warn" if max(bq, kq) >= 6 else "ok",
                     "text": f"{k['open_orders']} طلب مفتوح · دور البار {bq:.0f} د · المطبخ {kq:.0f} د"
                             + (f" · معدل الانتظار {k['avg_wait_min']} د" if k.get("avg_wait_min") else "")})
    else:
        sens.append({"icon": "☕", "name": "الطلبات والبار والمطبخ", "level": "ok", "text": "الكافيه مسكّر هلأ"})
    try:
        ps = pantry.view(procurement)["summary"]
        sens.append({"icon": "📦", "name": "المخزون", "level": "bad" if ps["OUT"] + ps["CRITICAL"] else "warn" if ps["LOW"] else "ok",
                     "text": f"نفد {ps['OUT']} · حرج {ps['CRITICAL']} · منخفض {ps['LOW']} · متوفر {ps['OK']}"})
    except Exception:
        pass
    host = day.host
    unseen = len(watches.unseen_for(2)) if watches else 0
    on_break = sum(1 for s in host.staff.values() if s.get("status") == "on_break")
    busy = sum(1 for sid, v in (day.staff_busy or {}).items() if v and v[0] > day.clock) if running else 0
    sens.append({"icon": "🧑‍🍳", "name": "الموظفين", "level": "warn" if unseen else "ok",
                 "text": f"{len(host.staff)} بالوردية · {busy} مشغول بمهمة · {on_break} ببريك"
                         + (f" · {unseen} تنبيه ما انشاف" if unseen else "")})
    waiting = len(host.waiting()) if hasattr(host, "waiting") else 0
    holding = sum(1 for r in host.reservations.values() if r.get("status") in ("holding", "booked"))
    sens.append({"icon": "🚪", "name": "الزبائن والحجوزات", "level": "warn" if waiting >= 3 else "ok",
                 "text": f"{len(day.parties)} مجموعة قاعدة · {waiting} بانتظار طاولة · {holding} حجز"})

    # ------------------------------------------------ 2) decisions: saw -> decided (why) -> tool -> result (checked)
    feed = []
    for r in list(hub.reactions)[:120]:
        if r.get("event") != "agent_action":
            continue
        lines = r.get("lines") or []
        tool = r.get("tool")
        card = None
        if watches and r.get("staff_id"):
            card = next((c for c in watches.cards if c["staff_id"] == r["staff_id"] and c["action"] == tool
                         and (not r.get("table") or c.get("table") == r.get("table"))), None)
        verify = None
        if card:
            verify = {"sent": f"وصلت ساعة {card['staff_id']}", "acked": f"{card['staff_id']} شافها 👀",
                      "done": f"{card['staff_id']} خلّصها ✓"}[card["status"]]
        feed.append({"ts": r["ts"], "clock": r.get("clock") or "", "title": (r.get("title_ar") or "").replace("🤖 ", ""),
                     "why": lines[0] if lines else "", "more": lines[1:3], "tool": _tool_ar(tool) if tool else "قرار ومتابعة",
                     "target": " ".join(x for x in (r.get("table"), r.get("staff_id")) if x), "ok": r.get("kind") != "error",
                     "verify": verify, "kind": r.get("kind")})
    for run in list(shift.runs)[:12]:
        for s in run.get("steps") or []:
            inp = s.get("input") or {}
            feed.append({"ts": run.get("ts") or "", "clock": run.get("clock") or "", "title": _tool_ar(s.get("tool")),
                         "why": s.get("why") or "", "more": [x for x in (inp.get("reason_ar"), inp.get("text_ar"), inp.get("note_ar")) if x][:1],
                         "tool": _tool_ar(s.get("tool")), "target": " ".join(str(inp[k]) for k in ("table", "staff", "staff_id") if inp.get(k) and inp.get(k) != "ANY"),
                         "ok": bool(s.get("ok")), "verify": "تم التنفيذ ✓" if s.get("ok") else "ما زبط، بيعيد المحاولة",
                         "kind": "info"})
    feed.sort(key=lambda x: x["ts"], reverse=True)
    feed = feed[:14]

    # ------------------------------------------------ 3) what it controls
    try:
        lv = lamps.view()
        ard = lv.get("arduino") or {}
        lit = sum(1 for l in lv["lamps"] if l.get("state") not in ("off", "free"))
        lamp_txt = f"{len(lv['lamps'])} لمبة · {lit} بتأشر على حالة · أردوينو {'متصل ✓' if ard.get('connected') else 'مش موصول'}"
    except Exception:
        lamp_txt = "-"
    ws = watches.stats if watches else {"sent": 0, "acked": 0, "done": 0}
    orders = [o for o in data.get_orders() if o.get("source") != "table_open"]
    ready = sum(1 for o in orders if o.get("prep_status") in ("ready", "almost_ready"))
    pos = procurement.list() if procurement else []
    drafts = [p for p in pos if p["status"] == "draft"]
    ordered = [p for p in pos if p["status"] in ("ordered", "delayed")]
    m = shift.metrics()
    controls = [
        {"icon": "⌚", "name": "ساعات الموظفين", "text": f"{ws['sent']} تعليمة · {ws['acked']} انشافت · {ws['done']} خلصت", "who": "لحاله"},
        {"icon": "🧑‍🍳", "name": "توزيع المهام على الموظفين", "text": f"{m.get('tasks_sent', 0)} مهمة · {m.get('tasks_done', 0)} خلصت", "who": "لحاله"},
        {"icon": "☕", "name": "ترتيب البار والمطبخ", "text": f"{day.stats.get('batched', 0)} صنف جمّعه مع طاولة ثانية · وفّر {day.stats.get('batch_saved_min', 0):.0f} د", "who": "لحاله"},
        {"icon": "📟", "name": "بيجر الزبون والوقت المتوقع", "text": f"{len(orders)} طلب مفتوح · {ready} قرب يجهز/جاهز", "who": "لحاله"},
        {"icon": "💡", "name": "لمبات الطاولات (أردوينو)", "text": lamp_txt, "who": "لحاله"},
        {"icon": "🎮", "name": "الموظفين بالمحاكاة (يونيتي)", "text": "متصل ✓" if hub.unity else "مش متصل (الوكيل شغال عالسيرفر)", "who": "لحاله"},
        {"icon": "🛒", "name": "طلبيات الشراء", "text": f"{len(drafts)} مسودة · {len(ordered)} بالطريق", "who": "بموافقتك"},
        {"icon": "🏷️", "name": "العروض والخصومات", "text": f"{sum(1 for o in shift.offers.values() if o.get('status') == 'active')} عرض شغال (خصم صغير لحاله، كبير بموافقتك)", "who": "بموافقتك"},
        {"icon": "📄", "name": "التقارير", "text": f"{len(shift.reports)} تقرير", "who": "لحاله"},
    ]

    # ------------------------------------------------ 4) waiting for the manager
    aps = []
    seen_po = set()
    for a in shift.approvals.values():
        if a.get("status") != "pending":
            continue
        if a.get("po_id"):
            seen_po.add(a["po_id"])
        aps.append({"id": a["id"], "kind": a.get("kind"), "what": a.get("title_ar"), "why": a.get("reason_ar") or "",
                    "details": (a.get("details") or [])[:4], "url": f"/api/shift/approvals/{a['id']}", "body": "decision"})
    for p in drafts:
        if p["po_id"] in seen_po:
            continue
        aps.append({"id": p["po_id"], "kind": "purchase_order",
                    "what": f"طلبية {p['po_id']} من {p.get('supplier')} · {p['total_cost_jod']:.2f} د.أ",
                    "why": p.get("note") or "", "details": [f"{l.get('name_ar') or l.get('name_en')} {l.get('qty_label') or l.get('qty')}" for l in p["items"][:4]],
                    "url": f"/api/purchase_orders/{p['po_id']}", "body": "po"})

    # ------------------------------------------------ 5) the loop
    last = (shift.runs[0] if shift.runs else {}) or {}
    age = _age_s(last.get("ts")) if last else None
    phase = "act" if shift.busy else ("verify" if age is not None and age < 6 else "observe")
    loop = [
        {"key": "observe", "icon": "👁️", "name": "يراقب", "n": m.get("events_seen", 0), "text": "كاميرات، طلبات، مخزون، موظفين"},
        {"key": "plan", "icon": "🧠", "name": "يقرر", "n": len(shift.objectives), "text": "أولويات حسب الخطر والسبب"},
        {"key": "act", "icon": "⚡", "name": "ينفّذ", "n": m.get("actions", 0) + sum(1 for f in feed if f["tool"]), "text": "ساعات، لمبات، مهام، بيجر"},
        {"key": "verify", "icon": "✅", "name": "يتأكد", "n": ws["done"] + m.get("tasks_done", 0), "text": "الموظف رد؟ الكاميرا شافت؟"},
    ]
    return {"running": running, "clock": day.status()["clock"], "sensors": sens, "feed": feed, "controls": controls,
            "approvals": aps, "loop": loop, "phase": phase, "last_cycle_s": age,
            "summary": {"hot": sum(1 for s in sens if s["level"] != "ok"), "approvals": len(aps)}}
