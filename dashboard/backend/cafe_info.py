"""The café's own facts for guests (data/cafe_info.xlsx, owner-editable): hours, reservations, wifi, parking,
accessibility, payment, policies. Peak times are not typed by hand: they come live from the agent's footfall
statistics. Used by the menu assistant (and the costs sheet by the agent's books)."""
import os
import re
from pathlib import Path

PATH = Path(os.getenv("CAFE_INFO_XLSX", Path(__file__).resolve().parent.parent / "data" / "cafe_info.xlsx"))
WEEKDAY_AR = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def _norm(s):
    s = str(s or "").lower()
    s = re.sub("[إأآا]", "ا", s)
    return s.replace("ة", "ه").replace("ى", "ي")


class CafeInfo:
    def __init__(self, footfall=None):
        self.footfall = footfall
        self.info, self.hours, self.cost = [], [], {}
        self.load()

    def load(self):
        try:
            from openpyxl import load_workbook
            wb = load_workbook(PATH, read_only=True, data_only=True)
            self.info = [{"key": r[0], "ar": r[1], "en": r[2], "words": [_norm(w.strip()) for w in str(r[3] or "").split(",") if w.strip()]}
                         for r in wb["Info"].iter_rows(min_row=2, values_only=True) if r and r[0]]
            self.hours = [{"day": r[0], "open": r[1], "close": r[2]} for r in wb["Hours"].iter_rows(min_row=2, values_only=True) if r and r[0]]
            self.cost = {r[0]: r[1] for r in wb["Costs"].iter_rows(min_row=2, values_only=True) if r and r[0]}
        except Exception:
            pass

    def costs(self):
        return dict(self.cost)

    def peak_text(self):
        """From the agent's own door-camera statistics, not a fixed sentence."""
        a = None
        try:
            a = self.footfall.analyze() if self.footfall else None
        except Exception:
            a = None
        if not a or not a.get("ready"):
            return "عادةً أزحم وقت المسا من 7 لـ 10، وخصوصاً الخميس والجمعة. الصبح والظهر أهدى."
        parts = []
        if a.get("peak_days"):
            parts.append("أزحم الأيام: " + "، ".join(a["peak_days"][:3]))
        if a.get("top_hours"):
            parts.append("أزحم الساعات: " + "، ".join(a["top_hours"][:3]))
        if a.get("quiet_days"):
            parts.append("أهدى الأيام: " + "، ".join(a["quiet_days"][:2]))
        return (" · ".join(parts) + f" (من عدّاد الباب لآخر {a.get('days', 0)} يوم)") if parts else \
            "عادةً أزحم وقت المسا من 7 لـ 10، وخصوصاً الخميس والجمعة. الصبح والظهر أهدى."

    def answer(self, text):
        """Best matching fact for a guest question, or None when it is about the menu."""
        t = _norm(text)
        best, score = None, 0
        for row in self.info:
            s = sum(len(w) for w in row["words"] if w and w in t)
            if s > score:
                best, score = row, s
        if not best or score < 2:
            return None
        ar = self.peak_text() if best["ar"] == "LIVE_PEAK" else best["ar"]
        return {"key": best["key"], "ar": ar}

    def facts(self):
        return [{"key": r["key"], "ar": self.peak_text() if r["ar"] == "LIVE_PEAK" else r["ar"]} for r in self.info]
