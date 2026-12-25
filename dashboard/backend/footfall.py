"""Realistic customer flow + the data the agent learns peaks from.

1. Demand model (the "real world" of the simulation): groups arriving per hour depend on the hour AND the day of
   the week (Jordan: Thursday night and Friday are the busy days, Friday noon prayer is quiet, mornings are calm).
   Each sim day has a date; a fresh day after a closed one moves the calendar forward.
2. Footfall log: every group that walks in (door camera event from Unity or from the demo) is written to
   data/footfall.jsonl with its date, weekday and hour. Nothing about the person is stored.
3. Analysis (the agent's own statistics, no AI): averages per weekday x hour, then peak / quiet windows by
   z-score, busiest days, staff and offer suggestions, and a weekly Markdown report.

The agent only sees the log, never the model: it has to discover the peaks from what the cameras counted.
"""
import json
import math
import os
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
LOG_PATH = Path(os.getenv("CAFE_FOOTFALL_LOG", DATA_DIR / "footfall.jsonl"))
CAL_PATH = Path(os.getenv("CAFE_SIM_CALENDAR", DATA_DIR / "sim_calendar.json"))

OPEN_H, CLOSE_H = 7, 23
WEEKDAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]     # date.weekday() order
WEEK_ORDER = [6, 0, 1, 2, 3, 4, 5]          # the Jordanian week: Sunday .. Saturday

# groups per hour on an ordinary weekday (14 tables, a visit lasts 35-70 min)
BASE_HOURLY = {7: 0.6, 8: 1.4, 9: 1.8, 10: 2.0, 11: 2.2, 12: 2.6, 13: 3.0, 14: 2.6, 15: 1.8, 16: 2.2, 17: 3.0,
               18: 3.8, 19: 5.0, 20: 5.6, 21: 4.6, 22: 2.0}
DAY_FACTOR = {0: 0.80, 1: 0.85, 2: 0.95, 3: 1.20, 4: 1.25, 5: 1.05, 6: 0.85}     # Mon..Sun
SHAPE = {   # weekday -> hour -> extra factor
    3: {18: 1.2, 19: 1.4, 20: 1.5, 21: 1.6, 22: 2.0},                         # Thursday night out
    4: {7: 0.2, 8: 0.3, 9: 0.6, 10: 1.7, 11: 1.9, 12: 0.35, 13: 0.5,           # Friday: brunch, prayer, evening
        17: 1.2, 18: 1.3, 19: 1.4, 20: 1.4, 21: 1.3},
    5: {10: 1.3, 11: 1.3, 15: 1.4, 16: 1.4, 17: 1.3},                         # Saturday family afternoon
}


def arrival_curve(d: date):
    """Expected groups per hour (24 values) for that date. Same date -> same curve (seeded)."""
    rng = random.Random(d.toordinal())
    day_noise = rng.uniform(0.88, 1.12)          # weather, events...
    wd = d.weekday()
    out = [0.0] * 24
    for h, base in BASE_HOURLY.items():
        out[h] = round(base * DAY_FACTOR[wd] * SHAPE.get(wd, {}).get(h, 1.0) * day_noise * rng.uniform(0.9, 1.1), 2)
    return out


def group_size(rng, hour, wd):
    """Mornings: people alone or in twos; evenings and weekends: bigger groups."""
    if hour < 10:
        w = [55, 35, 7, 3]
    elif hour >= 18 or wd in (3, 4):
        w = [15, 35, 25, 25]
    else:
        w = [30, 40, 18, 12]
    return rng.choices([1, 2, 3, 4], weights=w)[0]


class Calendar:
    """The simulated date. A new day after a closed one moves forward by one day."""
    def __init__(self, path=CAL_PATH):
        self.path = path
        self.state = {"date": date.today().isoformat(), "closed": False}
        try:
            self.state.update(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            pass

    @property
    def date(self):
        return date.fromisoformat(self.state["date"])

    def info(self):
        d = self.date
        return {"date": d.isoformat(), "weekday": d.weekday(), "weekday_ar": WEEKDAYS_AR[d.weekday()]}

    def open_day(self):
        if self.state.get("closed"):
            self.state["date"] = (self.date + timedelta(days=1)).isoformat()
        self.state["closed"] = False
        self._save()
        return self.info()

    def close_day(self):
        self.state["closed"] = True
        self._save()

    def set(self, d: date):
        self.state = {"date": d.isoformat(), "closed": False}
        self._save()

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.state), encoding="utf-8")
        except Exception:
            pass


class Footfall:
    def __init__(self, path=LOG_PATH):
        self.path = path
        self.rows = []
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.rows.append(json.loads(line))
        except FileNotFoundError:
            pass

    def _write_all(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows), encoding="utf-8")

    def reset_date(self, d: date):
        """A day that is played again replaces its old counts."""
        n = len(self.rows)
        self.rows = [r for r in self.rows if r["date"] != d.isoformat()]
        if len(self.rows) != n:
            self._write_all()

    def record(self, d: date, clock_min, guests, source, wheelchair=False):
        r = {"date": d.isoformat(), "weekday": d.weekday(), "hour": int(clock_min // 60), "min": int(clock_min),
             "guests": int(guests), "source": source, "wheelchair": bool(wheelchair),
             "ts": datetime.now().isoformat(timespec="seconds")}
        self.rows.append(r)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        except Exception:
            pass
        return r

    def simulate_history(self, until: date, days: int, seed=7):
        """Fast-forward the demand model for past days (source 'fast_sim'), for demos without waiting weeks."""
        rng = random.Random(seed)
        start = until - timedelta(days=days)
        dates = {start + timedelta(days=i) for i in range(days)}
        self.rows = [r for r in self.rows if date.fromisoformat(r["date"]) not in dates]
        for i in range(days):
            d = start + timedelta(days=i)
            curve = arrival_curve(d)
            for m in range(OPEN_H * 60, CLOSE_H * 60 - 30):
                if rng.random() < curve[m // 60] / 60:
                    self.rows.append({"date": d.isoformat(), "weekday": d.weekday(), "hour": m // 60, "min": m,
                                      "guests": group_size(rng, m // 60, d.weekday()), "source": "fast_sim",
                                      "wheelchair": rng.random() < 0.04, "ts": datetime.now().isoformat(timespec="seconds")})
        self.rows.sort(key=lambda r: (r["date"], r["min"]))
        self._write_all()
        return {"days": days, "from": start.isoformat(), "to": (until - timedelta(days=1)).isoformat(),
                "groups": sum(1 for r in self.rows if date.fromisoformat(r["date"]) in dates)}

    # ---------------- analysis (the agent's statistics) ----------------
    def analyze(self, until: date | None = None, days: int = 28, today: date | None = None):
        """Average groups per weekday x hour over the last `days` days that have data (today excluded)."""
        rows = [r for r in self.rows if (until is None or r["date"] <= until.isoformat())
                and r.get("source") != "order"]     # old rows from a bug: an order on a "free" table logged new guests every tick
        if today is not None:
            rows = [r for r in rows if r["date"] != today.isoformat()]
        dates = sorted({r["date"] for r in rows})[-days:]
        keep = set(dates)
        rows = [r for r in rows if r["date"] in keep]
        if not rows:
            return {"days": 0, "ready": False}
        days_per_wd = defaultdict(set)
        for dd in dates:
            days_per_wd[date.fromisoformat(dd).weekday()].add(dd)
        groups = defaultdict(float)
        guests = defaultdict(float)
        per_day = defaultdict(lambda: [0, 0])
        for r in rows:
            groups[(r["weekday"], r["hour"])] += 1
            guests[(r["weekday"], r["hour"])] += r["guests"]
            per_day[r["date"]][0] += 1
            per_day[r["date"]][1] += r["guests"]
        hours = list(range(OPEN_H, CLOSE_H))
        avg = {wd: {h: round(groups[(wd, h)] / len(days_per_wd[wd]), 2) for h in hours} for wd in days_per_wd}
        avg_guests = {wd: {h: round(guests[(wd, h)] / len(days_per_wd[wd]), 2) for h in hours} for wd in days_per_wd}
        cells = [v for wd in avg for v in avg[wd].values()]
        mu = sum(cells) / len(cells)
        sd = math.sqrt(sum((v - mu) ** 2 for v in cells) / len(cells)) or 1.0
        peak_cut, quiet_cut = mu + 0.8 * sd, max(0.0, mu - 0.6 * sd)

        def smooth(wd, h):           # 1-2-1 moving average: one noisy hour does not make a window
            v = [avg[wd].get(x) for x in (h - 1, h, h + 1)]
            w = [(1, v[0]), (2, v[1]), (1, v[2])]
            w = [(k, x) for k, x in w if x is not None]
            return sum(k * x for k, x in w) / sum(k for k, _ in w)

        def windows(wd, test):
            out = []
            for h in hours:
                if test(smooth(wd, h)):
                    if out and h - out[-1][1] <= 1:          # join windows with at most one hour between them
                        out[-1][1], out[-1][2] = h + 1, max(out[-1][2], avg[wd][h])
                    else:
                        out.append([h, h + 1, avg[wd][h]])
            return [{"from": f"{a:02d}:00", "to": f"{b:02d}:00", "max_groups_per_hour": round(m, 1)} for a, b, m in out]

        day_tot = {wd: round(sum(avg_guests[wd].values()), 1) for wd in avg}
        mean_day = sum(day_tot.values()) / len(day_tot)
        ranking = sorted(day_tot, key=lambda wd: -day_tot[wd])
        by_day = {}
        for wd in WEEK_ORDER:
            if wd not in avg:
                continue
            busiest = max(hours, key=lambda h: avg[wd][h])
            by_day[WEEKDAYS_AR[wd]] = {
                "weekday": wd, "samples": len(days_per_wd[wd]), "avg_guests": day_tot[wd],
                "avg_groups": round(sum(avg[wd].values()), 1), "busiest_hour": f"{busiest:02d}:00",
                "peaks": windows(wd, lambda v: v >= peak_cut), "quiet": windows(wd, lambda v: v <= quiet_cut and v < mu * 0.5),
                "staff_hall_at_peak": max(2, math.ceil(max(avg[wd].values()) / 3.0)),
            }
        overall_h = {h: round(sum(avg[wd][h] for wd in avg) / len(avg), 2) for h in hours}
        top_hours = sorted(hours, key=lambda h: -overall_h[h])[:3]
        totals = [per_day[d] for d in dates]
        return {
            "ready": len(dates) >= 7 and len(avg) >= 5, "days": len(dates), "from": dates[0], "to": dates[-1],
            "sources": sorted({r["source"] for r in rows}),
            "mean_groups_per_hour": round(mu, 2), "peak_threshold": round(peak_cut, 2), "quiet_threshold": round(quiet_cut, 2),
            "peak_days": [WEEKDAYS_AR[wd] for wd in ranking if day_tot[wd] >= mean_day * 1.1],
            "quiet_days": [WEEKDAYS_AR[wd] for wd in ranking[::-1] if day_tot[wd] <= mean_day * 0.9],
            "day_ranking": [{"day": WEEKDAYS_AR[wd], "avg_guests": day_tot[wd]} for wd in ranking],
            "top_hours": [f"{h:02d}:00" for h in top_hours], "by_day": by_day,
            "heat": {WEEKDAYS_AR[wd]: [avg[wd][h] for h in hours] for wd in WEEK_ORDER if wd in avg}, "hours": hours,
            "total_guests": sum(t[1] for t in totals), "total_groups": sum(t[0] for t in totals),
            "avg_guests_per_day": round(sum(t[1] for t in totals) / len(totals), 1),
        }

    def forecast(self, d: date, analysis=None):
        """What the agent expects for date d, from its own averages for that weekday."""
        a = analysis or self.analyze(until=d - timedelta(days=1))
        day = (a.get("by_day") or {}).get(WEEKDAYS_AR[d.weekday()])
        if not day:
            return None
        return {"date": d.isoformat(), "weekday_ar": WEEKDAYS_AR[d.weekday()], "expected_guests": day["avg_guests"],
                "peaks": day["peaks"], "quiet": day["quiet"], "staff_hall_at_peak": day["staff_hall_at_peak"],
                "busy_day": WEEKDAYS_AR[d.weekday()] in a.get("peak_days", []), "samples": day["samples"]}

    def day_summary(self, d: date):
        rows = [r for r in self.rows if r["date"] == d.isoformat()]
        per_h = defaultdict(int)
        for r in rows:
            per_h[r["hour"]] += r["guests"]
        busiest = max(per_h, key=per_h.get) if per_h else None
        return {"date": d.isoformat(), "weekday_ar": WEEKDAYS_AR[d.weekday()], "groups": len(rows),
                "guests": sum(r["guests"] for r in rows), "busiest_hour": f"{busiest:02d}:00" if busiest is not None else None,
                "per_hour": dict(sorted(per_h.items()))}


def weekly_markdown(a, week_rows=None):
    """Weekly customer report: numbers from the footfall log, conclusions from the agent's rules."""
    if not a.get("days"):
        return "## الزبائن هذا الأسبوع\n- لا توجد بيانات زبائن بعد.\n"
    lines = ["## الزبائن والذروة (من عدّاد كاميرا الباب)",
             f"- الفترة: {a['from']} → {a['to']} ({a['days']} يوم) · مصدر البيانات: {', '.join(a['sources'])}",
             f"- إجمالي الزبائن: {a['total_guests']} ({a['total_groups']} مجموعة) · المعدل اليومي: {a['avg_guests_per_day']} زبون",
             f"- أيام الذروة: {'، '.join(a['peak_days']) or '-'} · الأيام الهادئة: {'، '.join(a['quiet_days']) or '-'}",
             f"- أكثر الساعات ازدحاماً (كل الأيام): {'، '.join(a['top_hours'])}", "",
             "| اليوم | معدل الزبائن | أزحم ساعة | فترات الذروة | فترات الهدوء | موظفي صالة وقت الذروة |",
             "|---|---|---|---|---|---|"]
    for name, d in a["by_day"].items():
        pk = "، ".join(f"{w['from']}-{w['to']}" for w in d["peaks"]) or "-"
        qt = "، ".join(f"{w['from']}-{w['to']}" for w in d["quiet"]) or "-"
        lines.append(f"| {name} | {d['avg_guests']} | {d['busiest_hour']} | {pk} | {qt} | {d['staff_hall_at_peak']} |")
    lines += ["", "### توصيات الوكيل"]
    for name in a["peak_days"][:3]:
        d = a["by_day"][name]
        if d["peaks"]:
            win = "، ".join(f"{w['from']}-{w['to']}" for w in d["peaks"])
            lines.append(f"- {name} ({win}): {d['staff_hall_at_peak']} موظفين صالة، وتجهيز المخزون قبلها بيوم.")
    quiet = [(n, d["quiet"][0]) for n, d in a["by_day"].items() if d["quiet"]]
    for n, w in quiet[:2]:
        lines.append(f"- {n} {w['from']}-{w['to']} هادئ: مناسب لعرض (Happy hour) أو للتنظيف العميق والاستلام من المورّد.")
    lines.append("- التوصيات للمدير فقط: لا تغيير على جدول الموظفين أو الأسعار بدون موافقته.")
    return "\n".join(lines) + "\n"
