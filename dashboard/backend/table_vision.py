"""Table states from the cameras (not random, not from the simulation's own bookkeeping).

Unity sends, once per connection, where every table sits in every camera picture (`table_rois`:
the table's floor footprint incl. chairs, as a 4-point polygon in 0..1 image coordinates).
YOLO runs on every camera in turn (live_vision.py). For each table we use the 2 cameras that see it
biggest and fully in frame; a person belongs to a table when the bottom-centre of the person's box
(the feet) is inside the table's polygon.

Stabilising rules (agreed spec, section 2 + config):
  vote over the last `vote_frames` analyses, ignore boxes under `min_confidence`,
  Clean -> Occupied        customers seen at the table for `occupied_min_seconds`
  Occupied -> Needs Cleaning   no customers for `empty_min_seconds` (party left, dishes stay), counted from the
                           moment they sat down; `unseen_min_seconds` when the cameras never caught them yet
  Needs Cleaning -> Clean  a staff member worked at the empty table for `clean_staff_seconds`
"Spill Alert" and "Left Behind" are raised by their own detectors / events and never overwritten here.
Seconds are real seconds (the Unity day runs fast, 1 real second = several café minutes).
"""
import os
import time
from collections import deque

CFG = {
    "vote_frames": int(os.getenv("CAFE_VISION_VOTE_FRAMES", "5")),
    "min_confidence": float(os.getenv("CAFE_VISION_MIN_CONF", "0.5")),
    "occupied_min_seconds": float(os.getenv("CAFE_VISION_OCCUPIED_S", "4")),
    "empty_min_seconds": float(os.getenv("CAFE_VISION_EMPTY_S", "6")),
    "unseen_min_seconds": float(os.getenv("CAFE_VISION_UNSEEN_S", "20")),   # just seated, cameras did not catch them yet
    "clean_staff_seconds": float(os.getenv("CAFE_VISION_CLEAN_S", "3")),
    "camera_max_age_seconds": 10.0,
    "cameras_per_table": 2,
}
LOCKED = {"Spill Alert", "Left Behind"}
# tables model (yolo/Tables: bag, chair, cup, spill, table): what is left on a table
OBJECTS = {"cup": "cup", "bag": "bag", "handbag": "bag", "backpack": "bag", "unattended_bag": "bag", "spill": "spill"}


def is_customer(name):
    return name.startswith("customer_") or name == "person"


def is_staff(name):
    return name.startswith("staff_")


def inside(pt, poly):
    """Point in polygon (ray casting)."""
    x, y = pt
    ok = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1:
            ok = not ok
    return ok


def area(poly):
    return abs(sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
                   for i in range(len(poly)))) / 2


class TableVision:
    def __init__(self, cfg=None):
        self.cfg = {**CFG, **(cfg or {})}
        self.rois = {}          # camera -> {table: polygon}
        self.best = {}          # table -> [camera, ...]
        self.scene = lambda: {}  # app: table -> (state, guests, ts) from the 3D scene, to check the cameras against
        self.obs = {}           # table -> {camera: (ts, customers, staff, conf)}
        self.votes = {}         # table -> deque of bool (customers seen)
        self.since = {}         # table -> {"occ": ts|None, "empty": ts|None, "staff": ts|None}
        self.cams = {}          # camera -> {"ts", "customers", "staff", "violations", "boxes"}
        self.last = {}          # table -> vision verdict shown on the dashboard
        self.objq = {}          # table -> deque of {cup, bag, spill} counts (tables model)

    # ---------- geometry from Unity ----------
    def set_rois(self, cameras):
        """cameras: [{"camera": name, "alias": ..., "tables": {"T1": [[x,y],...]}}] (y down, 0..1)."""
        self.rois = {}
        for c in cameras or []:
            polys = {}
            for t, pts in (c.get("tables") or {}).items():
                try:
                    poly = [(float(p[0]), float(p[1])) for p in pts]
                except (TypeError, ValueError, IndexError):
                    continue
                if len(poly) >= 3:
                    polys[str(t).upper()] = poly
            if polys and c.get("camera"):
                self.rois[c["camera"]] = polys
        ranked = {}
        for cam, polys in self.rois.items():
            for t, poly in polys.items():
                full = all(0 <= x <= 1 and 0 <= y <= 1 for x, y in poly)
                a = area(poly)
                if a > 0.002:
                    ranked.setdefault(t, []).append((full, a, cam))
        self.best = {t: [c for _, _, c in sorted(v, reverse=True)[: self.cfg["cameras_per_table"]]]
                     for t, v in ranked.items()}
        return {"cameras": len(self.rois), "tables": len(self.best)}

    @property
    def ready(self):
        return bool(self.best)

    # ---------- one analysed camera picture ----------
    def update(self, camera, boxes, ts=None):
        ts = ts or time.time()
        minc = self.cfg["min_confidence"]
        good = [b for b in boxes if float(b.get("conf", 0)) >= minc]
        self.cams[camera] = {
            "ts": ts, "customers": sum(is_customer(b["name"]) for b in good),
            "staff": sum(is_staff(b["name"]) for b in good),
            "violations": sum(b["name"] in ("staff_no_uniform", "staff_violator", "bare_hand") for b in good),
            "wheelchair": sum(b["name"] == "customer_wheelchair" for b in good),
        }
        polys = self.rois.get(camera) or {}
        for t, cams in self.best.items():
            if camera not in cams or t not in polys:
                continue
            cust = staff = 0
            conf = 0.0
            things = {"cup": 0, "bag": 0, "spill": 0}
            for b in good:
                x0, y0, x1, y1 = b["bbox"]
                feet = ((x0 + x1) / 2, y1 - 0.02 * (y1 - y0))
                if inside(feet, polys[t]):
                    if is_customer(b["name"]):
                        cust += 1; conf = max(conf, float(b["conf"]))
                    elif is_staff(b["name"]):
                        staff += 1
                obj = OBJECTS.get(b["name"])
                if obj and inside(((x0 + x1) / 2, (y0 + y1) / 2), polys[t]):     # tables model: things on/at the table
                    things[obj] += 1
            self.obs.setdefault(t, {})[camera] = (ts, cust, staff, conf, things)

    # ---------- decide (called ~2x per second) ----------
    def decide(self, current_states, now=None):
        """current_states: {table: state on the dashboard}. Returns [(table, new_state, guests, info)]."""
        now = now or time.time()
        c = self.cfg
        changes = []
        # the 3D window closed or froze: the last pictures say nothing about who left since then
        live = now - max((v["ts"] for v in self.cams.values()), default=0) <= 5
        for t, cams in self.best.items():
            fresh = [v for cam, v in (self.obs.get(t) or {}).items()
                     if cam in cams and now - v[0] <= c["camera_max_age_seconds"]]
            if not fresh:
                continue
            cust = max(v[1] for v in fresh)
            staff = max(v[2] for v in fresh)
            conf = max(v[3] for v in fresh)
            things = {k: max((v[4].get(k, 0) if len(v) > 4 else 0) for v in fresh) for k in ("cup", "bag", "spill")}
            oq = self.objq.setdefault(t, deque(maxlen=c["vote_frames"]))
            vq = self.votes.setdefault(t, deque(maxlen=c["vote_frames"]))
            newest = max(v[0] for v in fresh)
            s = self.since.setdefault(t, {"occ": None, "empty": None, "staff": None, "seen": 0})
            if newest > s["seen"]:               # one vote per new analysis, not per tick
                s["seen"] = newest
                vq.append(cust > 0)
                oq.append(things)
            cups = sum(1 for x in oq if x["cup"]) * 2 > len(oq) if oq else False
            bag_votes = sum(1 for x in oq if x["bag"])
            occupied = sum(vq) * 2 > len(vq) if vq else False
            state = current_states.get(t)
            if state != s.get("was"):            # a new visit: the time the table stood empty BEFORE it does not count
                s["was"] = state
                if state == "Occupied":
                    s["empty"], s["saw"] = None, False
            if occupied:
                s["saw"] = True
            s["occ"] = (s["occ"] or now) if occupied else None
            s["empty"] = (s["empty"] or now) if not occupied else None
            s["staff"] = (s["staff"] or now) if (staff and not cust) else None
            if state == "Occupied":
                s["visit"] = True                  # people really sat here: cups / a bag left after them mean something
            after_visit = s.get("visit") or now < s.get("visit_until", 0)
            sc = (self.scene() or {}).get(t)
            scene_free = bool(sc and now - sc[2] <= 10 and sc[0] in ("Clean", "Needs Cleaning") and not sc[1])
            scene_busy = bool(sc and now - sc[2] <= 15 and sc[1])    # guests hidden from the cameras are still there
            self.last[t] = {"customers": cust, "staff": staff, "occupied_vote": f"{sum(vq)}/{len(vq)}",
                            "conf": round(conf, 2), "cameras": cams, "state": state, "cups": things["cup"],
                            "bag": things["bag"], "spill": sum(1 for x in oq if x["spill"]) * 2 > len(oq) if oq else False,
                            "ts": newest}
            spill_votes = sum(1 for x in oq if x["spill"])
            # the 3D café knows every puddle it drew: one it does not have is a wrong detection, or old pictures of one
            # that was just cleaned (believing it made Unity draw a new puddle, again and again)
            no_spill = bool(sc and now - sc[2] <= 15 and sc[0] != "Spill Alert")
            if state not in ("Spill Alert", None) and not no_spill and len(oq) >= c["vote_frames"] and spill_votes * 2 > len(oq):
                changes.append((t, "Spill Alert", cust, {"reason": "spill_seen"}))     # the camera sees a puddle
                continue
            if state in LOCKED or state is None:
                continue
            if occupied and cust and state != "Occupied" and now - s["occ"] >= c["occupied_min_seconds"] * (3 if scene_free else 1):
                if scene_free and conf < 0.8:
                    self.last[t]["doubt"] = "الكاميرا شافت شخص بس المشهد بيقول الطاولة فاضية: ما انعدّت"
                    continue                       # a weak detection the scene contradicts (a chair, a passer-by)
                changes.append((t, "Occupied", cust, {"conf": round(conf, 2), "reason": "customers_seen"}))
            elif state == "Occupied" and not occupied and live and not scene_busy and \
                    now - s["empty"] >= (c["empty_min_seconds"] if s.get("saw") else max(c["empty_min_seconds"], c["unseen_min_seconds"])):
                changes.append((t, "Needs Cleaning", 0, {"reason": "party_left"}))
            elif state == "Needs Cleaning" and s["staff"] and now - s["staff"] >= c["clean_staff_seconds"] and not cups:
                s["visit"], s["visit_until"] = False, now + 180     # a bag/cup seen just after cleaning still counts
                changes.append((t, "Clean", 0, {"reason": "staff_cleaned"}))      # and no cup left on it
            elif state == "Clean" and not occupied and cups and len(oq) >= c["vote_frames"] and after_visit \
                    and not scene_free:
                changes.append((t, "Needs Cleaning", 0, {"reason": "cups_left"}))  # dishes left after real guests
            elif state in ("Clean", "Needs Cleaning") and not occupied and len(oq) >= c["vote_frames"] \
                    and bag_votes == len(oq) and after_visit:
                changes.append((t, "Left Behind", 0, {"reason": "bag_left"}))      # a bag stayed on an empty table
        return changes

    def summary(self, now=None):
        now = now or time.time()
        return {"type": "vision_summary", "ready": self.ready,
                "cameras": {cam: {**v, "age": round(now - v["ts"], 1)} for cam, v in self.cams.items()},
                "tables": self.last, "rules": {k: self.cfg[k] for k in ("vote_frames", "min_confidence",
                                                                       "occupied_min_seconds", "empty_min_seconds",
                                                                       "clean_staff_seconds")}}
