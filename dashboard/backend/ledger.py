"""The café's books, kept by the agent: one row per closed day (money, guests, service, waste), one row per staff
member per day (performance), rolled up by week and by month. Saved to data/ledger.json and to an Excel workbook
(data/reports.xlsx: Daily, Weekly, Monthly, Finance, Staff) that the owner can open.

Costs the agent cannot see (wages, rent, utilities) come from the owner's sheet data/cafe_info.xlsx ("Costs").
Days filled by the fast simulation (footfall history) are marked "محاكاة سريعة" and estimated from real days."""
import json
import os
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
LEDGER = Path(os.getenv("CAFE_LEDGER", DATA / "ledger.json"))
XLSX = Path(os.getenv("CAFE_REPORTS_XLSX", DATA / "reports.xlsx"))
WEEKDAY_AR = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
DEFAULT_COSTS = {"wage_per_staff_day": 15.0, "staff_count": 6, "rent_per_day": 25.0, "utilities_per_day": 9.0,
                 "card_fee_pct": 1.5}


def _now():
    return datetime.now().isoformat(timespec="seconds")


class Ledger:
    def __init__(self, costs_fn=None):
        self.costs_fn = costs_fn or (lambda: {})
        self.lock = threading.Lock()
        self.days, self.staff = [], []
        try:
            s = json.loads(LEDGER.read_text(encoding="utf-8"))
            self.days, self.staff = s.get("days", []), s.get("staff", [])
        except Exception:
            pass

    def costs(self):
        c = dict(DEFAULT_COSTS)
        try:
            c.update({k: float(v) for k, v in (self.costs_fn() or {}).items() if v is not None})
        except Exception:
            pass
        return c

    # ------------------------------------------------------------ one closed day
    def close_day(self, day, data, pantry=None, procurement=None, watches=None, desk=None, partial=False):
        """Called by the day at closing time (or from the dashboard for "today so far")."""
        today = day.today.isoformat()
        since = day.started_real or ""
        orders = [o for o in data.get_orders(None, True) if (o.get("created_at") or "") >= since and o["status"] != "rejected"]
        water_o = [o for o in orders if o.get("source") == "table_open"]
        orders = [o for o in orders if o.get("source") != "table_open"]          # the water bottle is not an order
        revenue = round(sum(float(o.get("total_jod") or 0) for o in orders + water_o if o["status"] == "approved"), 2)
        water = round(float(day.stats.get("water_jod", 0)), 2)
        cogs = 0.0
        if pantry is not None:
            try:
                cogs = sum(q * pantry.ing[c]["unit_cost"] for c, q in pantry.used_today.items() if c in pantry.ing)
            except Exception:
                cogs = 0.0
        purchases = 0.0
        if procurement is not None:
            for p in procurement.list():
                if p["status"] == "received" and (p.get("deliver_date") == today or p.get("sim_date") == today):
                    purchases += float(p.get("total_cost_jod") or 0)
        c = self.costs()
        s = day.stats
        waste, comp = float(s.get("waste_jod", 0)), float(s.get("comp_jod", 0))
        frac = 1.0
        if partial:                                   # today so far: only the hours already worked
            try:
                from .day_sim import CLOSE_MIN, OPEN_MIN
                frac = min(1.0, max(0.05, (day.clock - OPEN_MIN) / (CLOSE_MIN - OPEN_MIN)))
            except Exception:
                frac = 1.0
        idle = not orders and not water_o and not s.get("guests") and not s.get("groups")
        if idle:                                      # nothing happened (yet): no fixed costs, no fake loss
            frac = 0.0
        wages = c["wage_per_staff_day"] * c["staff_count"] * frac
        fixed = (c["rent_per_day"] + c["utilities_per_day"]) * frac
        fees = revenue * c["card_fee_pct"] / 100
        gross = revenue - cogs
        net = gross - waste - comp - wages - fixed - fees
        waits = s.get("wait_min") or []
        row = {"date": today, "weekday": day.today.weekday(), "weekday_ar": WEEKDAY_AR[day.today.weekday()],
               "source": "اليوم لحد هلأ" if partial else ("تخطي سريع" if getattr(day, "turbo", False) else "يوم حقيقي بالمحاكاة"),
               "groups": s.get("groups", 0), "guests": s.get("guests", 0), "orders": len(orders),
               "avg_ticket_jod": round(revenue / len(orders), 2) if orders else 0,
               "revenue_jod": revenue, "water_jod": water, "cogs_jod": round(cogs, 2), "gross_profit_jod": round(gross, 2),
               "waste_jod": round(waste, 2), "compensation_jod": round(comp, 2), "wages_jod": round(wages, 2),
               "rent_utilities_jod": round(fixed, 2), "card_fees_jod": round(fees, 2), "net_profit_jod": round(net, 2),
               "margin_pct": round(100 * net / revenue, 1) if revenue else 0, "purchases_jod": round(purchases, 2),
               "avg_wait_min": round(sum(waits) / len(waits), 1) if waits else None, "walkouts": s.get("walkouts", 0),
               "wrong_orders": s.get("wrong_orders", 0), "spills": s.get("spills", 0), "upsell_jod": round(s.get("upsell_jod", 0), 2),
               "batched": s.get("batched", 0), "closed_at": _now()}
        staff_rows = []
        wsum = {}
        if watches is not None:
            try:
                wsum = {x["staff_id"]: x for x in watches.summary([x for x in day.host.staff])["staff"]}
            except Exception:
                wsum = {}
        for b in day.host.board():
            st = day.host.staff.get(b["id"], {})
            w = wsum.get(b["id"], {})
            cam = any(int(b.get(k) or 0) for k in ("prepared", "delivered", "orders_taken", "cleanings", "bills"))
            if not cam and st.get("sys"):                 # no cameras today: the system's own record of who did what
                b = {**b, **st["sys"]}
            staff_rows.append({"date": today, "staff_id": b["id"], "role": b["role"], "label_ar": b["label_ar"],
                               "prepared": b.get("prepared", 0), "delivered": b.get("delivered", 0),
                               "orders_taken": b.get("orders_taken", 0), "cleanings": b.get("cleanings", 0),
                               "bills": b.get("bills", 0), "calls": b.get("calls", 0), "duties": b.get("duties", 0),
                               "remakes": b.get("remakes", 0), "tables_served": b.get("tables_served", 0),
                               "breaks": st.get("breaks", 0), "watch_cards": w.get("today", 0),
                               "avg_ack_min": w.get("avg_ack_min"),
                               "source": "الكاميرا (يولو) + ساعة الموظف" if cam else "سجل النظام + ساعة الموظف"})
        if idle:
            row["source"] = "بدون نشاط"
            return row                                # not booked: an empty day never shows as a loss
        with self.lock:
            self.days = [d for d in self.days if d["date"] != today] + [row]
            self.days.sort(key=lambda d: d["date"])
            self.staff = [r for r in self.staff if r["date"] != today] + staff_rows
            self._save()
        return row

    # ------------------------------------------------------------ fast-sim history
    def fill_from_footfall(self, footfall_rows):
        """Past days the fast simulation made (guests only): money and staff estimated from real days."""
        real = [d for d in self.days if d["source"] != "محاكاة سريعة" and d["guests"]]
        per_guest = (sum(d["revenue_jod"] for d in real) / sum(d["guests"] for d in real)) if real else 3.1
        cogs_share = (sum(d["cogs_jod"] for d in real) / max(1, sum(d["revenue_jod"] for d in real))) if real else 0.32
        by_day = defaultdict(lambda: [0, 0])
        for r in footfall_rows:
            if r.get("source") == "fast_sim":
                by_day[r["date"]][0] += 1
                by_day[r["date"]][1] += int(r.get("guests") or 1)
        c = self.costs()
        added = 0
        with self.lock:
            have = {d["date"] for d in self.days if d["source"] != "محاكاة سريعة"}
            self.days = [d for d in self.days if d["source"] != "محاكاة سريعة" or d["date"] not in by_day]
            for ds, (groups, guests) in by_day.items():
                if ds in have:
                    continue
                dd = date.fromisoformat(ds)
                rev = round(guests * per_guest, 2)
                cogs = round(rev * cogs_share, 2)
                waste = round(rev * 0.012, 2)
                wages = c["wage_per_staff_day"] * c["staff_count"]
                fixed = c["rent_per_day"] + c["utilities_per_day"]
                fees = rev * c["card_fee_pct"] / 100
                net = rev - cogs - waste - wages - fixed - fees
                self.days.append({"date": ds, "weekday": dd.weekday(), "weekday_ar": WEEKDAY_AR[dd.weekday()],
                                  "source": "محاكاة سريعة", "groups": groups, "guests": guests,
                                  "orders": round(groups * 1.25), "avg_ticket_jod": round(rev / max(1, groups * 1.25), 2),
                                  "revenue_jod": rev, "water_jod": 0, "cogs_jod": cogs, "gross_profit_jod": round(rev - cogs, 2),
                                  "waste_jod": waste, "compensation_jod": 0, "wages_jod": wages, "rent_utilities_jod": fixed,
                                  "card_fees_jod": round(fees, 2), "net_profit_jod": round(net, 2),
                                  "margin_pct": round(100 * net / rev, 1) if rev else 0, "purchases_jod": round(cogs * 1.05, 2),
                                  "avg_wait_min": None, "walkouts": 0, "wrong_orders": 0, "spills": 0, "upsell_jod": 0,
                                  "batched": 0, "closed_at": _now()})
                added += 1
            self.days.sort(key=lambda d: d["date"])
            self._save()
        return added

    # ------------------------------------------------------------ roll-ups
    SUM = ("groups", "guests", "orders", "revenue_jod", "water_jod", "cogs_jod", "gross_profit_jod", "waste_jod",
           "compensation_jod", "wages_jod", "rent_utilities_jod", "card_fees_jod", "net_profit_jod", "purchases_jod",
           "walkouts", "wrong_orders", "spills", "upsell_jod")

    def _roll(self, key_fn, label_fn):
        groups = defaultdict(list)
        for d in self.days:
            groups[key_fn(date.fromisoformat(d["date"]))].append(d)
        out = []
        for k in sorted(groups):
            rows = groups[k]
            r = {"period": label_fn(k), "days": len(rows),
                 "real_days": sum(1 for x in rows if x["source"] != "محاكاة سريعة")}
            for f in self.SUM:
                r[f] = round(sum(float(x.get(f) or 0) for x in rows), 2)
            r["margin_pct"] = round(100 * r["net_profit_jod"] / r["revenue_jod"], 1) if r["revenue_jod"] else 0
            best = max(rows, key=lambda x: x["revenue_jod"])
            r["best_day"] = f"{best['weekday_ar']} {best['date']}"
            r["avg_guests_day"] = round(r["guests"] / len(rows), 1)
            out.append(r)
        return out

    def weekly(self):
        def wk(d):
            s = d - timedelta(days=(d.weekday() - 5) % 7)            # Jordan week starts Saturday
            return s.isoformat()
        return self._roll(wk, lambda k: f"أسبوع {k}")

    def monthly(self):
        return self._roll(lambda d: d.strftime("%Y-%m"), lambda k: f"شهر {k}")

    def staff_summary(self, days=30):
        keep = {d["date"] for d in self.days[-days:]}
        agg = {}
        for r in self.staff:
            if r["date"] not in keep:
                continue
            a = agg.setdefault(r["staff_id"], {"staff_id": r["staff_id"], "label_ar": r["label_ar"], "role": r["role"],
                                               "days": 0, "acks": []})
            a["days"] += 1
            for k in ("prepared", "delivered", "orders_taken", "cleanings", "bills", "calls", "duties", "remakes",
                      "tables_served", "breaks", "watch_cards"):
                a[k] = a.get(k, 0) + int(r.get(k) or 0)
            if r.get("avg_ack_min") is not None:
                a["acks"].append(r["avg_ack_min"])
        out = []
        for a in agg.values():
            acks = a.pop("acks")
            a["avg_ack_min"] = round(sum(acks) / len(acks), 1) if acks else None
            out.append(a)
        return sorted(out, key=lambda a: a["staff_id"])

    def notes(self):
        """What the agent reads from its own books (plain Arabic, numbers only from the rows)."""
        out = []
        real = [d for d in self.days if d["source"] != "محاكاة سريعة"]
        if len(self.days) >= 7:
            last7 = self.days[-7:]
            best = max(last7, key=lambda d: d["net_profit_jod"])
            worst = min(last7, key=lambda d: d["net_profit_jod"])
            out.append(f"📈 أحسن يوم بآخر أسبوع: {best['weekday_ar']} ({best['net_profit_jod']:.0f} د.أ صافي)، "
                       f"وأضعفهم {worst['weekday_ar']} ({worst['net_profit_jod']:.0f} د.أ)")
        if real:
            w = sum(d["waste_jod"] for d in real)
            r = sum(d["revenue_jod"] for d in real) or 1
            out.append(f"🗑️ الهدر {100 * w / r:.1f}% من المبيعات" + (" (ضمن المقبول)" if w / r < 0.03 else " (عالي: بدها مراجعة الطلبيات)"))
        m = self.monthly()
        if m:
            out.append(f"🗓️ {m[-1]['period']}: مبيعات {m[-1]['revenue_jod']:.0f} د.أ · صافي {m[-1]['net_profit_jod']:.0f} د.أ · هامش {m[-1]['margin_pct']}%")
        return out

    def view(self):
        return {"days": self.days[-31:][::-1], "weekly": self.weekly()[-8:][::-1], "monthly": self.monthly()[-6:][::-1],
                "staff": self.staff_summary(), "notes": self.notes(), "costs": self.costs(),
                "xlsx": XLSX.exists(), "updated": max((d["closed_at"] for d in self.days), default=None)}

    # ------------------------------------------------------------ period reports (markdown, written by the agent)
    def write_period_md(self, kind, ref: date, out_dir: Path):
        """Weekly (Saturday-Friday) or monthly money and staff report from the books, numbers only from the rows."""
        if kind == "week":
            start = ref - timedelta(days=(ref.weekday() - 5) % 7)
            end = start + timedelta(days=6)
            title, name = f"التقرير الأسبوعي {start} ← {end}", f"report_week_finance_{start}.md"
        else:
            start = ref.replace(day=1)
            end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            title, name = f"التقرير الشهري {start:%Y-%m}", f"report_month_{start:%Y-%m}.md"
        rows = [d for d in self.days if start.isoformat() <= d["date"] <= end.isoformat()]
        if not rows:
            return None
        tot = {f: round(sum(float(r.get(f) or 0) for r in rows), 2) for f in self.SUM}
        margin = round(100 * tot["net_profit_jod"] / tot["revenue_jod"], 1) if tot["revenue_jod"] else 0
        best = max(rows, key=lambda r: r["revenue_jod"])
        lines = [f"# {title}", "", f"كتبه وكيل الوردية من سجلات الكافيه ({len(rows)} يوم، منها "
                 f"{sum(1 for r in rows if r['source'] != 'محاكاة سريعة')} يوم حقيقي بالمحاكاة).", "",
                 "## المال", "", "| البند | د.أ |", "|---|---|",
                 f"| المبيعات | {tot['revenue_jod']:.2f} |", f"| تكلفة المواد | {tot['cogs_jod']:.2f} |",
                 f"| الربح الإجمالي | {tot['gross_profit_jod']:.2f} |", f"| الهدر | {tot['waste_jod']:.2f} |",
                 f"| التعويضات | {tot['compensation_jod']:.2f} |", f"| الرواتب | {tot['wages_jod']:.2f} |",
                 f"| الإيجار والخدمات | {tot['rent_utilities_jod']:.2f} |", f"| رسوم البطاقات | {tot['card_fees_jod']:.2f} |",
                 f"| **صافي الربح** | **{tot['net_profit_jod']:.2f}** ({margin}%) |",
                 f"| مشتريات استلمت | {tot['purchases_jod']:.2f} |", "",
                 "## الزباين والخدمة", "",
                 f"- {tot['guests']:.0f} زبون، {tot['orders']:.0f} طلب، أحسن يوم {best['weekday_ar']} {best['date']} ({best['revenue_jod']:.0f} د.أ)",
                 f"- {tot['walkouts']:.0f} طلعوا زعلانين · {tot['wrong_orders']:.0f} طلب غلط · {tot['spills']:.0f} انسكاب",
                 "", "## أداء الموظفين", "", "| الموظف | حضّر | نزّل | نظّف | فواتير | سرعة الرد عالساعة |", "|---|---|---|---|---|---|"]
        keep = {r["date"] for r in rows}
        agg = {}
        for r in self.staff:
            if r["date"] in keep:
                a = agg.setdefault(r["staff_id"], {"prepared": 0, "delivered": 0, "cleanings": 0, "bills": 0, "acks": []})
                for k in ("prepared", "delivered", "cleanings", "bills"):
                    a[k] += int(r.get(k) or 0)
                if r.get("avg_ack_min") is not None:
                    a["acks"].append(r["avg_ack_min"])
        for sid, a in sorted(agg.items()):
            ack = f"{sum(a['acks']) / len(a['acks']):.1f} د" if a["acks"] else "-"
            lines.append(f"| {sid} | {a['prepared']} | {a['delivered']} | {a['cleanings']} | {a['bills']} | {ack} |")
        if not agg:
            lines.append("| - | لسا ما في أيام حقيقية بهالفترة | | | | |")
        lines += ["", "## ملاحظات الوكيل", ""] + [f"- {n}" for n in self.notes()]
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / name).write_text("\n".join(lines), encoding="utf-8")
        return name

    # ------------------------------------------------------------ save
    def _save(self):
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        LEDGER.write_text(json.dumps({"days": self.days, "staff": self.staff}, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            self.write_xlsx()
        except Exception:
            pass

    COLS_AR = {"date": "التاريخ", "weekday_ar": "اليوم", "source": "المصدر", "period": "الفترة", "days": "أيام",
               "real_days": "أيام حقيقية", "groups": "مجموعات", "guests": "زباين", "orders": "طلبات",
               "avg_ticket_jod": "معدل الفاتورة", "revenue_jod": "المبيعات", "water_jod": "مي (فتح طاولة)",
               "cogs_jod": "تكلفة المواد", "gross_profit_jod": "الربح الإجمالي", "waste_jod": "الهدر",
               "compensation_jod": "تعويضات", "wages_jod": "رواتب", "rent_utilities_jod": "إيجار وخدمات",
               "card_fees_jod": "رسوم بطاقات", "net_profit_jod": "صافي الربح", "margin_pct": "الهامش %",
               "purchases_jod": "مشتريات استلمت", "avg_wait_min": "معدل الانتظار (د)", "walkouts": "طلعوا زعلانين",
               "wrong_orders": "طلبات غلط", "spills": "انسكابات", "upsell_jod": "مبيعات إضافية (اقتراحات)",
               "batched": "تجميع تحضير", "best_day": "أحسن يوم", "avg_guests_day": "زباين/يوم",
               "staff_id": "الموظف", "label_ar": "الدور", "role": "role", "prepared": "حضّر", "delivered": "نزّل طلبات",
               "orders_taken": "أخذ طلبات", "cleanings": "نظّف", "bills": "فواتير", "calls": "نداءات",
               "duties": "مهام وقت الهدوء", "remakes": "إعادة تحضير", "tables_served": "طاولات خدمها",
               "breaks": "بريكات", "watch_cards": "تنبيهات الساعة", "avg_ack_min": "سرعة الرد عالساعة (د)"}

    def write_xlsx(self):
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        wb = Workbook()
        sheets = [
            ("Daily", "يومي", self.days, ["date", "weekday_ar", "source", "groups", "guests", "orders", "avg_ticket_jod",
                                          "revenue_jod", "net_profit_jod", "margin_pct", "avg_wait_min", "walkouts",
                                          "wrong_orders", "spills"]),
            ("Weekly", "أسبوعي", self.weekly(), ["period", "days", "real_days", "guests", "orders", "revenue_jod",
                                                 "cogs_jod", "waste_jod", "net_profit_jod", "margin_pct", "best_day", "avg_guests_day"]),
            ("Monthly", "شهري", self.monthly(), ["period", "days", "real_days", "guests", "orders", "revenue_jod",
                                                 "cogs_jod", "waste_jod", "compensation_jod", "wages_jod", "net_profit_jod",
                                                 "margin_pct", "best_day"]),
            ("Finance", "مالي", self.days, ["date", "source", "revenue_jod", "water_jod", "cogs_jod", "gross_profit_jod",
                                            "waste_jod", "compensation_jod", "wages_jod", "rent_utilities_jod",
                                            "card_fees_jod", "net_profit_jod", "purchases_jod", "upsell_jod"]),
            ("Staff", "أداء الموظفين", self.staff, ["date", "staff_id", "label_ar", "prepared", "delivered", "orders_taken",
                                                    "cleanings", "bills", "calls", "duties", "remakes", "tables_served",
                                                    "breaks", "watch_cards", "avg_ack_min"]),
        ]
        head = PatternFill("solid", fgColor="3B2A20")
        for i, (name, ar, rows, cols) in enumerate(sheets):
            ws = wb.active if i == 0 else wb.create_sheet()
            ws.title = name
            ws.sheet_view.rightToLeft = True
            ws.append([self.COLS_AR.get(c, c) for c in cols])
            for cell in ws[1]:
                cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
                cell.alignment = Alignment(horizontal="center", wrap_text=True)
            for r in rows:
                ws.append([r.get(c) for c in cols])
            for j, c in enumerate(cols, 1):
                ws.column_dimensions[ws.cell(1, j).column_letter].width = 16 if c != "source" else 20
            ws.freeze_panes = "A2"
        XLSX.parent.mkdir(parents=True, exist_ok=True)
        tmp = XLSX.with_suffix(".tmp.xlsx")
        wb.save(tmp)
        os.replace(tmp, XLSX)
