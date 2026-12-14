"""Who did the work, as the cameras saw it (staff are told apart by uniform classes from YOLO, never by face).

The system knows WHAT happened (a drink was made at the bar, an order reached T5, T3 was cleaned). The cameras
decide WHO did it:
  - station work (drinks / kitchen plates / cashier): the staff member YOLO sees at that station's cameras
    around that moment (barista_cam for the bar, kitchen cams for the kitchen, counter_cam for the cashier);
  - table work (order delivered, order taken, bill, call, cleaning): the first staff member whose feet are seen
    at that table (its floor polygon from Unity's table_rois, a bit larger) shortly before or after the moment;
  - "tables served": pure vision: a staff member stayed at an occupied table for a moment (one per guest visit).
Nobody seen -> nothing is counted (the system record is still kept for the end-of-day comparison).

Every detection box of a staff member gets "staff_id" and "tag" (e.g. "H2 · 🍽️ 5 · 🪑 3") so the dashboard
draws the counter right above that person in the live camera.
"""
import threading
import time

from .table_vision import inside

CLASS_STAFF = {"staff_cashier": "C", "staff_hall_1": "H1", "staff_hall_2": "H2", "staff_hall_3": "H3",
               "staff_kitchen_1": "K1", "staff_kitchen_2": "K2"}
STATIONS = {"bar": {"barista_cam", "counter_cam"}, "kitchen": {"kitchen_cam", "kitchen_cam_2"},
            "counter": {"counter_cam"}}
STATION_OF = {"K1": "bar", "K2": "kitchen", "C": "counter"}
STATION_CLASS = {"bar": "staff_kitchen_", "kitchen": "staff_kitchen_", "counter": "staff_cashier"}
TABLE_KINDS = {"delivered", "orders_taken", "bills", "calls", "cleanings"}
STATION_KINDS = {"prepared", "remakes"}


def grow(poly, k):
    cx = sum(p[0] for p in poly) / len(poly)
    cy = sum(p[1] for p in poly) / len(poly)
    return [(cx + (x - cx) * (1 + k), cy + (y - cy) * (1 + k)) for x, y in poly]


class StaffVision:
    def __init__(self, tables, window_s=45.0, dwell_s=1.5, min_conf=0.5):
        self.tv = tables                    # TableVision: table polygons per camera + table states
        self.window, self.dwell, self.min_conf = window_s, dwell_s, min_conf
        self.lock = threading.Lock()
        self.on_credit = None               # fn(sid, kind, table, n): the board (host.vision_credit)
        self.head = None                    # fn(sid) -> short counter text for the tag
        self.reset()

    def reset(self):
        with getattr(self, "lock", threading.Lock()):
            self.at_table = {}              # table -> {sid: [first_ts, last_ts, counted]}
            self.at_station = {}            # station -> {sid: last_ts}
            self.seen = {}                  # sid -> (ts, camera)
            self.pending = []               # [{kind, table|station, n, until}] waiting for a camera sighting
            self.credited = 0
            self.missed = 0

    # ---------- one analysed camera picture ----------
    def update(self, camera, alias, boxes, ts=None):
        ts = ts or time.time()
        polys = (self.tv.rois.get(camera) or {}) if self.tv else {}
        with self.lock:
            for b in boxes:
                sid = CLASS_STAFF.get(b.get("name"))
                if not sid or float(b.get("conf", 1)) < self.min_conf:
                    continue
                b["staff_id"] = sid
                self.seen[sid] = (ts, camera)
                for st, aliases in STATIONS.items():
                    if alias in aliases and b["name"].startswith(STATION_CLASS[st]):
                        self.at_station.setdefault(st, {})[sid] = ts
                x0, y0, x1, y1 = b["bbox"]
                feet = ((x0 + x1) / 2, y1)
                for t, poly in polys.items():
                    if inside(feet, grow(poly, 0.3)):
                        v = self.at_table.setdefault(t, {}).get(sid)
                        if not v or ts - v[1] > 6:          # a new visit
                            v = [ts, ts, False]
                            self.at_table[t][sid] = v
                        v[1] = ts
                        if not v[2] and ts - v[0] >= self.dwell:
                            v[2] = True
                            self._visit(sid, t)
            self._resolve(ts)
        for b in boxes:
            sid = b.get("staff_id")
            if sid:
                b["tag"] = f"{sid} · {self.head(sid)}" if self.head else sid

    def _visit(self, sid, table):
        state = ((self.tv.last.get(table) or {}).get("state")) if self.tv else None
        if state == "Occupied" and sid.startswith("H"):
            self._credit(sid, "tables", table, 1)

    def _credit(self, sid, kind, table, n):
        self.credited += 1
        if self.on_credit:
            self.on_credit(sid, kind, table, n)

    # ---------- the system says something happened; the cameras say who ----------
    def attribute(self, expected_sid, kind, table=None, n=1, ts=None):
        ts = ts or time.time()
        with self.lock:
            if kind in STATION_KINDS or (kind in ("bills", "orders_taken") and expected_sid == "C"):
                st = STATION_OF.get(expected_sid, "bar")
                job = {"kind": kind, "station": st, "n": n, "expected": expected_sid, "from": ts - self.window,
                       "until": ts + self.window}
            elif kind in TABLE_KINDS and table:
                job = {"kind": kind, "table": table, "n": n, "expected": expected_sid, "from": ts - self.window,
                       "until": ts + self.window}
            else:
                return None                  # duties etc.: not something a camera can attribute
            sid = self._who(job)
            if sid:
                self._credit(sid, kind, table, n)
                return sid
            self.pending.append(job)
            return None

    def _who(self, job):
        if "station" in job:
            seen = self.at_station.get(job["station"]) or {}
            ok = {s: t for s, t in seen.items() if t >= job["from"]}
        else:
            seen = self.at_table.get(job["table"]) or {}
            ok = {s: v[1] for s, v in seen.items() if v[1] >= job["from"] and v[1] - v[0] >= 0.3}
            if job["kind"] != "cleanings":
                ok = {s: t for s, t in ok.items() if s.startswith("H") or s == job.get("expected")}
        if not ok:
            return None
        if job.get("expected") in ok:        # the camera confirms the person the system expected
            return job["expected"]
        return max(ok, key=ok.get)

    def _resolve(self, now):
        keep = []
        for job in self.pending:
            sid = self._who(job)
            if sid:
                self._credit(sid, job["kind"], job.get("table"), job["n"])
            elif now <= job["until"]:
                keep.append(job)
            else:
                self.missed += 1              # nobody seen doing it: not counted for anyone
        self.pending = keep

    def status(self):
        now = time.time()
        return {"credited": self.credited, "missed": self.missed, "pending": len(self.pending),
                "seen": {s: round(now - t, 1) for s, (t, _) in self.seen.items()}}
