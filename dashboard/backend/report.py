"""End-of-day report.

build_report(): the numbers, computed from the live data (orders, approvals, stock). No AI involved.
summarize(): an Arabic manager's summary. Uses Claude when credentials exist; otherwise a plain
template from the same numbers, so the report always works (also offline / without a key).
The model only reads the numbers given to it and has no tools, so it cannot change any data.
"""
import json
from collections import Counter
from datetime import datetime

from .agent import MODEL, PRICES

SOURCE_AR = {"qr": "جلسة NFC على الطاولة", "waiter": "النادل على الطاولة", "agent": "الوكيل الذكي", "cashier": "الكاشير", "unity": "النادل على الطاولة"}


def _minutes(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60


def build_report(data, since=None, waits_min=None):
    """since: the day's start (ISO time), so the report shows today only, like the books (ledger.py).
    waits_min: the day's waits in café minutes (the simulation's clock, not wall-clock seconds)."""
    every = [o for o in data.get_orders(include_done=True) if not since or (o.get("created_at") or "") >= since]
    water = [o for o in every if o.get("source") == "table_open"]
    orders = [o for o in every if o.get("source") != "table_open"]   # water at seating is not an order
    approvals = data.get_approvals()
    if since:
        approvals = [a for a in approvals if (a.get("created_at") or "") >= since]
    menu = data.get_menu()

    served = [o for o in orders if o["status"] == "approved"]
    revenue = round(sum(o["total_jod"] for o in served + [w for w in water if w["status"] == "approved"]), 2)
    items = Counter()
    for o in served:
        for l in o["items"]:
            items[l["name_ar"] or l["name_en"]] += l["qty"]

    if waits_min:
        waits = list(waits_min)
    else:
        waits = [_minutes(o["created_at"], o["prep_history"]["ready"])
                 for o in served if "ready" in o.get("prep_history", {})]
    triggers = Counter(t["type"] for a in approvals for t in a["triggers"])
    allergen = [o for o in orders if any(t["type"] == "allergen" for t in o.get("flags") or [])]

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "orders": {
            "total": len(orders),
            "served": len(served),
            "rejected": sum(o["status"] == "rejected" for o in orders),
            "waiting_approval": sum(o["status"] == "pending" for o in orders),
            "picked_up": sum(o["prep_status"] == "picked_up" for o in orders),
            "by_source": {SOURCE_AR.get(k, k): v for k, v in Counter(o["source"] for o in orders).items()},
        },
        "revenue_jod": revenue,
        "avg_ticket_jod": round(revenue / len(served), 2) if served else 0,
        "date": None,
        "top_items": [{"name": n, "qty": q} for n, q in items.most_common(5)],
        "avg_minutes_to_ready": round(sum(waits) / len(waits), 1) if waits else None,
        "approvals": {
            "total": len(approvals),
            "approved": sum(a["status"] == "approved" for a in approvals),
            "rejected": sum(a["status"] == "rejected" for a in approvals),
            "pending": sum(a["status"] == "pending" for a in approvals),
            "by_reason": dict(triggers),
        },
        "allergen_checks": {
            "caught": len(allergen),
            "blocked": sum(o["status"] == "rejected" for o in allergen),
        },
        "stock_out": [m["name_ar"] or m["name_en"] for m in menu if m["stock_status"] == "OUT"],
        "stock_low": [{"name": m["name_ar"] or m["name_en"], "left": m["stock_qty"]}
                      for m in menu if m["stock_status"] == "LOW"],
    }


def _orders_ar(n):
    return "طلب واحد" if n == 1 else "طلبين" if n == 2 else f"{n} طلبات" if 3 <= n <= 10 else f"{n} طلب"


def _template(r):
    o, ap, al = r["orders"], r["approvals"], r["allergen_checks"]
    lines = [f"اليوم انطلب {_orders_ar(o['total'])}، انخدم منهم {o['served']} بإيراد {r['revenue_jod']:.2f} دينار "
             f"(متوسط الطلب {r['avg_ticket_jod']:.2f} دينار)."]
    if r["top_items"]:
        lines.append("الأكثر طلباً: " + "، ".join(f"{i['name']} ({i['qty']})" for i in r["top_items"][:3]) + ".")
    m = r["avg_minutes_to_ready"]
    if m is not None:
        lines.append("متوسط وقت التجهيز " + ("أقل من دقيقة." if m < 1 else f"{m:g} دقيقة."))
    if ap["total"]:
        lines.append(f"{_orders_ar(ap['total'])} احتاجت موافقة بشرية: {ap['approved']} انقبلت، {ap['rejected']} انرفضت، "
                     f"{ap['pending']} لسا بانتظار.")
    if al["caught"]:
        lines.append(f"النظام كشف {al['caught']} حالة حساسية قبل التحضير، وانمنع منها {al['blocked']}.")
    if r["stock_out"]:
        lines.append("نفد من المخزون: " + "، ".join(r["stock_out"]) + ". لازم ينطلب فوراً.")
    if r["stock_low"]:
        lines.append("قرب يخلص: " + "، ".join(f"{s['name']} ({s['left']})" for s in r["stock_low"][:6]) + ".")
    if o["waiting_approval"]:
        lines.append(f"تنبيه: في {_orders_ar(o['waiting_approval'])} لسا بانتظار الموافقة.")
    return "\n".join(lines)


PROMPT = """You are the operations assistant of Smart Café OS, a small café in Jordan.
Below are today's numbers as JSON. Write the manager's end-of-day summary in clear Jordanian-friendly Arabic.

Rules:
- Use only the numbers given. Never invent figures, items or causes.
- 4 short sections with these headings: «ملخص اليوم»، «المخزون»، «السلامة والحساسية»، «توصيات لبكرة».
- Under «توصيات لبكرة» give 2-4 concrete actions (what to reorder, which item to prepare more of, any process issue).
- Plain text, short lines, no tables, under 180 words.

<numbers>
{numbers}
</numbers>"""


def summarize(report, use_ai=True):
    if use_ai:
        import anthropic        # only here: importing it at the top made the server slow to start (see agent.py)
        try:
            client = anthropic.Anthropic()
            resp = client.messages.create(
                model=MODEL, max_tokens=4000,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": PROMPT.format(
                    numbers=json.dumps(report, ensure_ascii=False, indent=1))}],
            )
            text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
            if resp.stop_reason == "end_turn" and text:
                p_in, p_out = PRICES.get(resp.model, PRICES.get(MODEL, (0, 0)))
                cost = (resp.usage.input_tokens * p_in + resp.usage.output_tokens * p_out) / 1e6
                return {"text": text, "source": "ai", "model": resp.model, "estimated_cost_usd": round(cost, 5)}
        except (anthropic.APIError, TypeError):
            pass            # no key, no internet, rate limit...: fall back to the template below
    return {"text": _template(report), "source": "template", "model": None, "estimated_cost_usd": 0}
