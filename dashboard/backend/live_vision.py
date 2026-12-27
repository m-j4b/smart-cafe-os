"""Live camera stream from Unity + YOLO boxes (see unity_sim/vision_contract.md).

  Unity (VisionStreamer.cs)  --binary JPEG 12 fps-->  /ws/vision        (one producer)
  dashboard / judges pages   <--JPEG + detections--  /ws/vision/view   (any number of viewers)
  viewers --{"type":"switch_camera","alias":"kitchen_cam"}--> Unity

YOLO runs in a background thread on the newest frame only (old frames are skipped), so a slow CPU
lowers the box rate but never delays the video. Models (all found ones run on each frame):
  people: smart-cafe-os/yolo/best.pt (or the unzipped folder yolo/best/), $CAFE_YOLO_PEOPLE overrides
  tables: smart-cafe-os/yolo/tables.pt (or folder yolo/tables/), $CAFE_YOLO_TABLES overrides
If none is found, yolov8n.pt (COCO: person, cup, handbag...) is used. Without
`pip install ultralytics` the video still works, just without boxes.
"""
import asyncio
import json
import re
import os
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from .staff_vision import StaffVision
from .table_vision import TableVision, inside, is_customer, is_staff
from fastapi.responses import Response
from pydantic import BaseModel

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
ON_RENDER = os.getenv("RENDER") == "true"      # Render sets RENDER=true on every service it runs

# Views that are not CCTV (the guest's own eyes in "try it yourself", a free/debug camera): YOLO never runs on them
NOT_CCTV = re.compile(r"pov|journey|first.?person|player|guest.?view|free.?cam|debug", re.I)


def is_cctv(*names):
    return not any(n and NOT_CCTV.search(str(n)) for n in names)


# Camera groups shown as buttons (Arabic label -> Unity aliases, first one is the default)
CAMERA_GROUPS = [
    {"key": "hall", "ar": "الصالة", "aliases": ["table_cam", "table_cam_2", "table_cam_3", "table_cam_4"]},
    {"key": "door", "ar": "المدخل", "aliases": ["door_cam"]},
    {"key": "cashier", "ar": "الكاشير", "aliases": ["counter_cam"]},
    {"key": "kitchen", "ar": "المطبخ", "aliases": ["kitchen_cam", "kitchen_cam_2"]},
    {"key": "storage", "ar": "المستودع", "aliases": ["back_door_cam", "storage_door_cam"]},
    {"key": "barista", "ar": "الباريستا", "aliases": ["barista_cam"]},
    {"key": "outdoor", "ar": "الخارجية", "aliases": ["terrace_cam", "terrace_cam_2"]},
    {"key": "parking", "ar": "الباركينق", "aliases": ["parking_cam"]},
]

OUTSIDE_ALIASES = {"parking_cam", "storage_door_cam"}       # street side: never label people
TERRACE_ALIASES = {"terrace_cam", "terrace_cam_2"}             # people count only at the terrace tables
PERSON_NAMES = {"person", "pedestrian"}


def grow(poly, k):
    cx = sum(x for x, _ in poly) / len(poly)
    cy = sum(y for _, y in poly) / len(poly)
    return [(cx + (x - cx) * (1 + k), cy + (y - cy) * (1 + k)) for x, y in poly]


# Arabic names for the Unity dataset classes (YoloDatasetCapture.cs) + common COCO ones
CLASS_AR = {
    "customer_regular": "زبون", "customer_child": "طفل", "customer_elderly": "كبير سن", "customer_wheelchair": "كرسي متحرك",
    "customer_blind": "ضرير", "staff_cashier": "كاشير C", "staff_hall_1": "صالة H1", "staff_hall_2": "صالة H2",
    "staff_hall_3": "صالة H3", "staff_kitchen_1": "مطبخ K1", "staff_kitchen_2": "مطبخ K2", "staff_violator": "موظف مخالف",
    "staff_no_uniform": "موظف بدون زي", "hairnet": "هيرنيت", "gloves": "قفازات", "bare_hand": "يد بدون قفاز",
    "person": "شخص", "cup": "كوب", "handbag": "شنطة", "backpack": "شنطة ظهر", "chair": "كرسي", "dining table": "طاولة",
    "table": "طاولة", "table_empty": "طاولة فاضية", "table_occupied": "طاولة مشغولة", "table_dirty": "طاولة بدها تنظيف",
    "table_reserved": "طاولة محجوزة", "dirty_table": "طاولة بدها تنظيف", "empty_table": "طاولة فاضية",
    "occupied_table": "طاولة مشغولة", "spill": "انسكاب", "unattended_bag": "شنطة متروكة",
    "car": "سيارة", "truck": "شاحنة", "bottle": "قنينة", "cell phone": "موبايل",
}


REPO_DIR = DATA_DIR.parents[1]          # smart-cafe-os/
YOLO_DIR = REPO_DIR / "yolo"              # trained models live here (best.pt, tables.pt ...)
PACK_DIR = DATA_DIR / "models" / "_packed"

# Which file is which model. First existing path wins. A folder means an unzipped .pt
# (Windows "extract" of best.pt): it is zipped back automatically into data/models/_packed/.
MODEL_SLOTS = {
    "people": {"env": "CAFE_YOLO_PEOPLE", "ar": "الزبائن والموظفين",
               "paths": ["best.pt", "people.pt", "staff.pt", "best", "people", "staff"],
               "extra": [DATA_DIR / "models" / "cafe_yolo.pt"]},
    "tables": {"env": "CAFE_YOLO_TABLES", "ar": "الطاولات",
               "paths": ["tables.pt", "table.pt", "tables_best.pt", "tables", "table"],
               "extra": [DATA_DIR / "models" / "tables.pt"]},
}


def pack_folder(folder: Path) -> Path:
    """Zip an extracted torch checkpoint folder back into a loadable .pt (stored, no compression)."""
    import zipfile
    PACK_DIR.mkdir(parents=True, exist_ok=True)
    (PACK_DIR / ".gitignore").write_text("*\n")      # generated copies, keep them out of git
    out = PACK_DIR / f"{folder.name}.pt"
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    newest = max((p.stat().st_mtime for p in files), default=0)
    if out.exists() and out.stat().st_mtime >= newest:
        return out
    # torch expects data.pkl first and every entry under one top folder
    files.sort(key=lambda p: (p.name != "data.pkl", str(p)))
    tmp = out.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
        for p in files:   # fixed date: extracted files may carry 1980-00-00 stamps that zip rejects
            zi = zipfile.ZipInfo(f"{folder.name}/{p.relative_to(folder).as_posix()}", (1980, 1, 1, 0, 0, 0))
            z.writestr(zi, p.read_bytes(), zipfile.ZIP_STORED)
    tmp.replace(out)
    return out


def _usable(p: Path):
    if p.is_file() and p.suffix == ".pt":
        return p
    if p.is_dir() and (p / "data.pkl").exists():
        return pack_folder(p)
    return None


def find_models():
    """[(slot, path)] for every model to run. $CAFE_YOLO_MODEL keeps working as the people model."""
    found = []
    for slot, spec in MODEL_SLOTS.items():
        env = os.getenv(spec["env"]) or (os.getenv("CAFE_YOLO_MODEL") if slot == "people" else None)
        cands = [Path(env)] if env else [YOLO_DIR / n for n in spec["paths"]] + spec["extra"]
        for c in cands:
            try:
                u = _usable(c)
            except Exception as e:
                print(f"[vision] cannot use {c}: {e}")
                u = None
            if u:
                found.append((slot, u))
                break
    if not found:
        found.append(("coco", Path("yolov8n.pt")))   # generic fallback (downloads once)
    return found


ONNX_DIR = Path(__file__).resolve().parent.parent / "data" / "models"


class OnnxYolo:
    """A YOLO (v8/11) detector exported to ONNX, run with onnxruntime on the CPU: no torch, ~1/10 of the memory.
    Used on small servers (Render free plan) where ultralytics + torch don't fit."""

    def __init__(self, path, threads=1):
        import ast
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = so.inter_op_num_threads = max(1, threads)
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.enable_cpu_mem_arena = False                      # small server: give memory back after each frame
        self.sess = ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
        inp = self.sess.get_inputs()[0]
        self.inp = inp.name
        self.size = int(inp.shape[2]) if isinstance(inp.shape[2], int) else 640
        meta = self.sess.get_modelmeta().custom_metadata_map
        try:
            self.names = {int(k): v for k, v in ast.literal_eval(meta.get("names", "{}")).items()}
        except Exception:
            self.names = {}

    def predict(self, img_bgr, conf=0.35, iou=0.5):
        """-> [(x0, y0, x1, y1, conf, cls)] in the picture's own pixels."""
        import numpy as np
        from PIL import Image
        h, w = img_bgr.shape[:2]
        r = min(self.size / h, self.size / w)
        nw, nh = int(round(w * r)), int(round(h * r))
        px, py = (self.size - nw) // 2, (self.size - nh) // 2
        rgb = Image.fromarray(np.ascontiguousarray(img_bgr[:, :, ::-1])).resize((nw, nh), Image.BILINEAR)
        canvas = np.full((self.size, self.size, 3), 114, np.uint8)
        canvas[py:py + nh, px:px + nw] = np.asarray(rgb)
        x = canvas.transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        out = self.sess.run(None, {self.inp: x})[0][0]          # (4 + classes, anchors)
        scores = out[4:]
        cls = scores.argmax(0)
        sc = scores[cls, np.arange(scores.shape[1])]
        keep = sc >= conf
        if not keep.any():
            return []
        cx, cy, bw, bh = out[0, keep], out[1, keep], out[2, keep], out[3, keep]
        sc, cls = sc[keep], cls[keep]
        x0 = (cx - bw / 2 - px) / r; y0 = (cy - bh / 2 - py) / r
        x1 = (cx + bw / 2 - px) / r; y1 = (cy + bh / 2 - py) / r
        boxes = np.stack([x0, y0, x1, y1], 1).clip(0, [w, h, w, h])
        order = sc.argsort()[::-1][:300]
        picked = []
        while order.size:                                    # class-aware non-max suppression
            i = order[0]
            picked.append(i)
            rest = order[1:]
            xx0 = np.maximum(boxes[i, 0], boxes[rest, 0]); yy0 = np.maximum(boxes[i, 1], boxes[rest, 1])
            xx1 = np.minimum(boxes[i, 2], boxes[rest, 2]); yy1 = np.minimum(boxes[i, 3], boxes[rest, 3])
            inter = (xx1 - xx0).clip(0) * (yy1 - yy0).clip(0)
            area = lambda b: (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
            ov = inter / (area(boxes[[i]])[0] + area(boxes[rest]) - inter + 1e-9)
            order = rest[(ov < iou) | (cls[rest] != cls[i])]
        return [(*boxes[i].tolist(), float(sc[i]), int(cls[i])) for i in picked]


def find_onnx_models():
    """[(slot, path)] of the ONNX copies: data/models/people.onnx, data/models/tables.onnx."""
    out = []
    for slot in MODEL_SLOTS:
        env = os.getenv(f"CAFE_ONNX_{slot.upper()}")
        p = Path(env) if env else ONNX_DIR / f"{slot}.onnx"
        if p.is_file():
            out.append((slot, p))
    return out


PEOPLE_MIN = float(os.getenv("CAFE_PEOPLE_CONF", "0.5"))          # a person box needs at least this confidence
PEOPLE_SURE = float(os.getenv("CAFE_PEOPLE_SURE", "0.7"))        # from here a person on a chair is believed


def _iou(a, b):
    ix, iy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if ix <= 0 or iy <= 0:
        return 0.0
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9)


def drop_furniture_people(boxes):
    """The people model learned with white furniture and sometimes calls an empty dark chair a (mostly elderly)
    guest. Weak person boxes go, and so do the unsure ones that coincide with a chair or table of the tables model.
    CAFE_PEOPLE_FILTER=0 turns it off (for a people model trained on the dark furniture)."""
    if os.getenv("CAFE_PEOPLE_FILTER", "1") == "0":
        return boxes
    furniture = [b["bbox"] for b in boxes if b["model"] == "tables" and b["name"] in ("chair", "table")]
    out = []
    for b in boxes:
        if b["model"] == "people" and b["name"].startswith(("customer_", "staff_")):
            if b["conf"] < PEOPLE_MIN:
                continue
            if b["conf"] < PEOPLE_SURE and any(_iou(b["bbox"], f) >= 0.5 for f in furniture):
                continue
        out.append(b)
    return out


class YoloWorker:
    """Runs every found model on the newest frame and merges the boxes (each box has a `model`)."""

    def __init__(self):
        self.models = []               # [(slot, YOLO, names, file name)]
        self.error = ""
        self.conf = float(os.getenv("CAFE_YOLO_CONF", "0.35"))
        self.imgsz = int(os.getenv("CAFE_YOLO_IMGSZ", "640"))
        self.enabled = os.getenv("CAFE_YOLO", "1") != "0"
        if ON_RENDER and os.getenv("CAFE_YOLO_ON_RENDER", "0") != "1":
            # Render's free plan has 0.1 CPU: one YOLO pass took ~18 s there, starved the server and its health
            # check failed, so Render restarted it whenever /sim streamed. Off there unless explicitly forced.
            self.enabled = False
        self._latest = None            # (seq, camera, jpg) of the live (shown) camera
        self._pending = {}             # camera -> (seq, jpg): newest analysis frame of every other camera
        self._turn = 0
        self._lock = threading.Lock()
        self._event = threading.Event()
        self.on_result = None          # callback(dict) from the worker thread
        self.fps = 0.0
        self._thread = None
        self.max_fps = float(os.getenv("CAFE_YOLO_MAX_FPS", "0"))   # 0 = as fast as the CPU goes
        self._last_run = 0.0
        self._cool_until = 0.0
        self.duty = max(0.05, min(1.0, float(os.getenv("CAFE_YOLO_DUTY", "1"))))
        self.paused = lambda: False      # app: no YOLO while "skip days" runs

    @property
    def model_name(self):
        return " + ".join(f"{s}:{f}" for s, _, _, f in self.models)

    def info(self):
        return [{"slot": s, "file": f, "ar": MODEL_SLOTS.get(s, {}).get("ar", s), "classes": list(n.values())}
                for s, _, n, f in self.models]

    def start(self):
        if self._thread or not self.enabled:
            if not self.enabled:
                self.error = "YOLO off (CAFE_YOLO=0)"
            return
        self._thread = threading.Thread(target=self._run, name="yolo", daemon=True)
        self._thread.start()

    def submit(self, seq, camera, jpg):
        """Live frame of the camera on screen: boxes go to the viewers (and to the table logic)."""
        with self._lock:
            self._latest = (seq, camera, jpg)
        self._event.set()

    def submit_analysis(self, seq, camera, jpg):
        """Background frame of any camera (Unity sends them round-robin): only feeds the table logic."""
        with self._lock:
            self._pending.pop(camera, None)
            self._pending[camera] = (seq, jpg)        # re-insert = goes to the back of the line
        self._event.set()

    def _next(self):
        """Alternate: live frame, then the camera waiting longest, so every camera gets analysed."""
        with self._lock:
            self._turn += 1
            if self._latest and (self._turn % 2 or not self._pending):
                (seq, cam, jpg), self._latest = self._latest, None
                return seq, cam, jpg, True
            if self._pending:
                cam = next(iter(self._pending))
                seq, jpg = self._pending.pop(cam)
                return seq, cam, jpg, False
            if self._latest:
                (seq, cam, jpg), self._latest = self._latest, None
                return seq, cam, jpg, True
        return None

    def _load_onnx(self):
        errs = []
        for slot, path in find_onnx_models():
            try:
                m = OnnxYolo(path, int(os.getenv("CAFE_YOLO_THREADS", "1")))
                self.models.append((slot, m, m.names, path.name))
                print(f"[vision] YOLO {slot} (onnx): {path} ({len(m.names)} classes)")
            except Exception as e:
                errs.append(f"{slot}: {e}"[:160])
        self.error = "; ".join(errs) if errs else ("" if self.models else "YOLO off: no data/models/*.onnx")
        return bool(self.models)

    def _load(self):
        backend = os.getenv("CAFE_YOLO_BACKEND", "auto")     # auto | torch | onnx
        if backend == "onnx":
            return self._load_onnx()
        try:
            from ultralytics import YOLO       # optional dependency
        except Exception:
            if backend == "auto" and self._load_onnx():       # small server: the ONNX copies, no torch
                return True
            self.error = "YOLO off: pip install ultralytics (or onnxruntime + data/models/*.onnx)"
            return False
        try:                       # torch takes every CPU core by default and starves the 3D café on the same PC
            import torch
            torch.set_num_threads(max(1, int(os.getenv("CAFE_YOLO_THREADS", "2"))))
        except Exception:
            pass
        errs = []
        for slot, path in find_models():
            try:
                m = YOLO(str(path))
                names = m.names if isinstance(m.names, dict) else dict(enumerate(m.names))
                self.models.append((slot, m, names, path.name))
                print(f"[vision] YOLO {slot}: {path} ({len(names)} classes)")
            except Exception as e:
                errs.append(f"{slot}: {e}"[:160])
        self.error = "; ".join(errs)
        return bool(self.models)

    def detect(self, img):
        h, w = img.shape[:2]
        boxes = []
        for slot, m, names, _ in self.models:
            if isinstance(m, OnnxYolo):
                for x0, y0, x1, y1, cf, cls in m.predict(img, conf=self.conf):
                    name = str(names.get(cls, cls))
                    boxes.append({"cls": cls, "name": name, "ar": CLASS_AR.get(name, name), "model": slot,
                                  "conf": round(cf, 3),
                                  "bbox": [round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)]})
                continue
            r = m.predict(img, conf=self.conf, verbose=False, imgsz=self.imgsz)[0]
            for b in r.boxes:
                x0, y0, x1, y1 = [float(v) for v in b.xyxy[0].tolist()]
                cls = int(b.cls[0]); name = str(names.get(cls, cls))
                boxes.append({"cls": cls, "name": name, "ar": CLASS_AR.get(name, name), "model": slot,
                              "conf": round(float(b.conf[0]), 3),
                              "bbox": [round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)]})
        return drop_furniture_people(boxes)

    def _run(self):
        if not self._load():
            return
        import numpy as np
        try:
            import cv2
        except Exception:
            cv2 = None
        from PIL import Image
        import io
        n, t0 = 0, time.time()
        while True:
            gap = 1.0 / self.max_fps if self.max_fps > 0 else 0
            if gap and time.time() - self._last_run < gap:        # small server: a few frames a second at most
                time.sleep(gap - (time.time() - self._last_run))
            if time.time() < self._cool_until:                    # leave the CPU to the café (web, agent, day)
                time.sleep(self._cool_until - time.time())
            if self.paused():
                time.sleep(1.0)
                continue
            item = self._next()
            if not item:
                self._event.wait()
                self._event.clear()
                continue
            seq, camera, jpg, live = item
            self._last_run = time.time()
            try:
                if cv2 is not None:
                    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                else:
                    img = np.array(Image.open(io.BytesIO(jpg)).convert("RGB"))[:, :, ::-1]
                t_run = time.time()
                boxes = self.detect(img)
                dt = time.time() - t_run                              # on a 0.1-CPU server this is seconds:
                if self.duty < 1:                                     # YOLO gets at most `duty` of the time
                    self._cool_until = time.time() + dt * (1 / self.duty - 1)
                n += 1
                if time.time() - t0 >= 2:
                    self.fps = n / (time.time() - t0); n, t0 = 0, time.time()
                if self.on_result:
                    self.on_result({"type": "detections", "seq": seq, "camera": camera, "model": self.model_name,
                                    "boxes": boxes, "fps": round(self.fps, 1), "ts": time.strftime("%H:%M:%S"),
                                    "live": live})
            except Exception as e:
                self.error = f"YOLO error: {e}"[:200]


class VisionHub:
    def __init__(self):
        self.unity: WebSocket | None = None
        self.viewers: dict[WebSocket, asyncio.Queue] = {}
        self.hello = None                  # last hello from Unity (cameras list)
        self.active = {"camera": None, "alias": None}
        self.last_jpg = None
        self.last_det = None
        self.seq = 0
        self.frames = 0
        self.fps = 0.0
        self._t0 = time.time(); self._n = 0
        self.loop = None
        self.yolo = YoloWorker()
        self.yolo.on_result = self._from_worker
        self.tables = TableVision()
        self.staff = StaffVision(self.tables)
        self.analysis_frames = 0
        self.analysed = {}                 # camera -> last detections (every camera, not only the live one)
        self.edge_src, self.edge_at, self.edge_n = None, 0.0, 0   # browser YOLO (see edge_in)

    def vision_live(self):
        """True while the cameras decide table states: Unity sent the table map and analysis is fresh."""
        fresh = [c for c in self.tables.cams.values() if time.time() - c["ts"] < 10]
        return self.tables.ready and len(fresh) >= 2

    # ---- worker thread -> viewers + table logic (handled on the event loop, one thread touches the state)
    def _from_worker(self, det):
        if self.loop:
            self.loop.call_soon_threadsafe(self._on_det, det)

    def _alias(self, cam):
        for c in (self.hello or {}).get("cameras", []) or []:
            if c.get("camera") == cam:
                return c.get("alias") or cam
        return cam

    def _scope(self, det):
        """Only people inside the café are customers. Street / parking / outside the storage door: no person is
        labelled (passers-by are nobody's business). Terrace: a person counts only at a terrace table."""
        alias = self._alias(det.get("camera"))
        boxes = det.get("boxes") or []
        person = lambda b: is_customer(b["name"]) or is_staff(b["name"]) or b["name"] in PERSON_NAMES
        if alias in OUTSIDE_ALIASES:
            det["boxes"] = [b for b in boxes if not person(b)]
            det["scope_ar"] = "خارج الكافيه: ما بنتعرّف على المارة"
        elif alias in TERRACE_ALIASES:
            polys = list((self.tables.rois.get(det.get("camera")) or {}).values())
            keep = []
            for b in boxes:
                if is_customer(b["name"]) or b["name"] in PERSON_NAMES:
                    x0, y0, x1, y1 = b["bbox"]
                    feet = ((x0 + x1) / 2, y1)
                    if not any(inside(feet, grow(p, 0.35)) for p in polys):
                        continue                          # on the pavement, not at a terrace table
                keep.append(b)
            det["boxes"] = keep
        return det

    def cctv_flag(self, cam):
        """Unity's own flag on each camera ("cctv": false = the guest's eyes, a free camera)."""
        for c in (self.hello or {}).get("cameras", []) or []:
            if c.get("camera") == cam or c.get("alias") == cam:
                return c.get("cctv", True) is not False
        return True

    def cctv_active(self):
        return self.active.get("cctv", True) is not False and self.cctv_flag(self.active.get("camera")) \
            and is_cctv(self.active.get("camera"), self.active.get("alias"))

    def _on_det(self, det):
        cam = det.get("camera")
        if not is_cctv(cam, self._alias(cam)) or not self.cctv_flag(cam) or (det.get("live") and not self.cctv_active()):
            return                                    # never boxes on the guest's own view
        det = self._scope(det)
        if cam:
            self.analysed[cam] = det
            self.tables.update(cam, det["boxes"])
            try:
                self.staff.update(cam, self._alias(cam), det["boxes"])
            except Exception as e:                    # counters must never stop the camera view
                self.yolo.error = f"staff vision: {e}"[:200]
        if det.get("live") and (not cam or cam == self.active.get("camera")):
            self.last_det = det
            asyncio.ensure_future(self.broadcast_text(json.dumps(det, ensure_ascii=False)))

    # ---- YOLO in the viewer's browser ("edge"): used only while the server's own YOLO is not running
    def edge_on(self):
        return os.getenv("CAFE_EDGE_YOLO", "1") == "1" and not (self.yolo.enabled and self.yolo.models) \
            and bool(find_onnx_models())

    def edge_info(self):
        models = []
        for slot, p in find_onnx_models():
            meta = p.with_suffix(".json")
            try:
                m = json.loads(meta.read_text())
            except Exception:
                continue                               # no class list next to the model: not offered to browsers
            models.append({"slot": slot, "url": f"/api/vision/models/{slot}.onnx", "size": m.get("size", 640),
                           "names": {str(k): v for k, v in m["names"].items()}})
        return {"enabled": self.edge_on() and bool(models), "models": models, "class_ar": CLASS_AR,
                "conf": self.yolo.conf, "max_fps": float(os.getenv("CAFE_EDGE_FPS", "2"))}

    def edge_in(self, ws, cmd):
        """Boxes a browser found on the live frame. One browser feeds at a time (the first; replaced after 10 s)."""
        if not self.edge_on():
            return
        now = time.time()
        if self.edge_src is not None and self.edge_src is not ws and now - self.edge_at < 10 and self.edge_src in self.viewers:
            return
        self.edge_src, self.edge_at = ws, now
        boxes = []
        for b in (cmd.get("boxes") or [])[:300]:
            try:
                bb = [max(0.0, min(1.0, float(v))) for v in b["bbox"]][:4]
                name = str(b["name"])[:40]
                boxes.append({"cls": int(b.get("cls", 0)), "name": name, "ar": CLASS_AR.get(name, name),
                              "model": str(b.get("model", ""))[:20], "conf": round(float(b.get("conf", 0)), 3), "bbox": bb})
            except Exception:
                continue
        boxes = drop_furniture_people(boxes)
        self.edge_n += 1
        self.yolo.fps = float(cmd.get("fps") or 0)
        self._on_det({"type": "detections", "seq": cmd.get("seq"), "camera": cmd.get("camera") or self.active.get("camera"),
                      "model": "browser: " + " + ".join(sorted({b["model"] for b in boxes} or {"onnx"})),
                      "boxes": boxes, "fps": round(self.yolo.fps, 1), "ts": time.strftime("%H:%M:%S"), "live": True,
                      "edge": True})

    def status(self):
        return {"type": "vision_status", "unity_connected": self.unity is not None, "viewers": len(self.viewers),
                "fps": round(self.fps, 1), "frames": self.frames, "active": self.active,
                "yolo": {"model": self.yolo.model_name, "models": self.yolo.info(), "fps": round(self.yolo.fps, 1), "error": self.yolo.error,
                         "enabled": self.yolo.enabled, "edge": self.edge_on(), "edge_frames": self.edge_n},
                "cameras": (self.hello or {}).get("cameras", []), "groups": CAMERA_GROUPS,
                "analysis": {"frames": self.analysis_frames, "cameras_analysed": len(self.analysed),
                             "tables_mapped": len(self.tables.best)}}

    async def broadcast_text(self, text):
        for q in list(self.viewers.values()):
            _offer(q, ("t", text))

    async def broadcast_frame(self, jpg):
        for q in list(self.viewers.values()):
            _offer(q, ("b", jpg))

    async def switch(self, cmd: dict):
        """Forward a switch_camera command to Unity (vision socket, else the /ws/unity hub)."""
        msg = {"type": "switch_camera"}
        for k in ("camera", "alias", "index"):
            if cmd.get(k) not in (None, ""):
                msg[k] = cmd[k]
        if self.unity is not None:
            try:
                await self.unity.send_text(json.dumps(msg))
                return True
            except Exception:
                pass
        return False


def _offer(q: asyncio.Queue, item):
    """Bounded queue per viewer: a slow browser gets the newest frames, never a growing backlog."""
    if q.full():
        try:
            q.get_nowait()
        except asyncio.QueueEmpty:
            pass
    q.put_nowait(item)


class SwitchBody(BaseModel):
    camera: str | None = None
    alias: str | None = None
    index: int | None = None


def parse_analysis_frame(b: bytes):
    """Unity's background frames: b"CAMF" + 1 byte name length + camera name (UTF-8) + JPEG."""
    if len(b) > 6 and b[:4] == b"CAMF":
        n = b[4]
        return b[5:5 + n].decode("utf-8", "replace"), b[5 + n:]
    return None, b


def make_vision_router(unity_fallback=None, data=None, on_table=None, protected=None):
    """unity_fallback: async fn(dict) that sends a message on /ws/unity (used when Unity's vision socket is down).
    data: the data adapter; camera table states are written to it (table_vision.py).
    on_table: async fn(table, old, new, guests, info) called after the cameras changed a table."""
    router = APIRouter()
    hub = VisionHub()
    router.hub = hub
    state = {"task": None}

    async def table_loop():
        """Twice a second: turn the cameras' evidence into table states; once a second: summary to viewers."""
        n = 0
        while True:
            await asyncio.sleep(0.5)
            n += 1
            try:
                if data is not None and hub.tables.ready:
                    current = {t["table_id"]: t["state"] for t in data.get_tables()}
                    keep = protected() if protected else set()
                    for t, new, guests, info in hub.tables.decide(current):
                        old = current.get(t)
                        if t in keep and new != "Spill Alert":     # the judge's own guest sits here: only they leave
                            continue
                        if data.vision_set_table(t, new, guests, **info) and on_table:
                            await on_table(t, old, new, guests, info)
                if n % 2 == 0 and hub.viewers:
                    await hub.broadcast_text(json.dumps(hub.tables.summary(), ensure_ascii=False))
            except Exception as e:                       # never kill the loop
                hub.yolo.error = f"table logic: {e}"[:200]

    def ensure_loop():
        hub.loop = asyncio.get_running_loop()
        hub.yolo.start()
        if state["task"] is None or state["task"].done():
            state["task"] = asyncio.create_task(table_loop())

    async def do_switch(cmd):
        ok = await hub.switch(cmd)
        if not ok and unity_fallback:
            await unity_fallback({"type": "switch_camera", **{k: v for k, v in cmd.items() if k in ("camera", "alias", "index") and v not in (None, "")}})
            ok = True
        return ok

    @router.websocket("/ws/vision")
    async def ws_vision(ws: WebSocket):
        await ws.accept()
        ensure_loop()
        if hub.unity is not None and time.time() - getattr(hub, "last_rx", 0) < float(os.getenv("CAFE_UNITY_STALE_S", "30")):
            # another 3D café is streaming (the one that drives the day): this one only watches
            await ws.send_text(json.dumps({"type": "busy", "role": "viewer", "watch_url": "/#cams"}))
            await ws.close(code=4001)
            return
        if hub.unity is not None:          # a dead/old Unity is replaced by the new one
            try:
                await hub.unity.close()
            except Exception:
                pass
        hub.unity = ws
        hub.last_rx = time.time()
        stream_fps = int(os.getenv("CAFE_VISION_FPS", "3" if ON_RENDER else "0") or 0)
        if stream_fps > 0:                 # small server: ask Unity for fewer live frames a second
            try:
                await ws.send_text(json.dumps({"type": "set_fps", "fps": stream_fps}))
            except Exception:
                pass
        await hub.broadcast_text(json.dumps(hub.status(), ensure_ascii=False))
        try:
            while True:
                m = await ws.receive()
                if m.get("type") == "websocket.disconnect":
                    break
                hub.last_rx = time.time()
                if m.get("bytes") is not None:
                    cam, jpg = parse_analysis_frame(m["bytes"])
                    if cam is not None:                 # background frame of any camera -> table logic only
                        hub.analysis_frames += 1
                        if is_cctv(cam, hub._alias(cam)) and hub.cctv_flag(cam):
                            hub.yolo.submit_analysis(hub.analysis_frames, cam, jpg)
                        continue
                    hub.seq += 1; hub.frames += 1; hub._n += 1
                    if time.time() - hub._t0 >= 1:
                        hub.fps = hub._n / (time.time() - hub._t0); hub._n = 0; hub._t0 = time.time()
                    hub.last_jpg = jpg
                    await hub.broadcast_frame(jpg)
                    if hub.cctv_active():
                        hub.yolo.submit(hub.seq, hub.active.get("camera"), jpg)
                    else:
                        hub.last_det = None           # the guest's POV: a picture only, no boxes
                elif m.get("text"):
                    try:
                        msg = json.loads(m["text"])
                    except ValueError:
                        continue
                    t = msg.get("type")
                    if t in ("hello", "table_rois") and msg.get("table_rois"):
                        info = hub.tables.set_rois(msg["table_rois"])
                        print(f"[vision] table map from Unity: {info}")
                    if t == "hello":
                        hub.hello = {k: v for k, v in msg.items() if k != "table_rois"}
                        hub.active = {"camera": msg.get("active"), "alias": msg.get("active_alias"),
                                      "cctv": msg.get("active_cctv", True)}
                        await hub.broadcast_text(json.dumps(hub.status(), ensure_ascii=False))
                    elif t == "camera_changed":
                        hub.active = {"camera": msg.get("camera"), "alias": msg.get("alias"), "cctv": msg.get("cctv", True)}
                        await hub.broadcast_text(json.dumps(msg, ensure_ascii=False))
                    elif t == "frame" and msg.get("jpeg_b64"):        # JSON mode (sendAsJson in Unity)
                        import base64
                        jpg = base64.b64decode(msg["jpeg_b64"])
                        hub.seq += 1; hub.frames += 1; hub.last_jpg = jpg
                        await hub.broadcast_frame(jpg)
                        if msg.get("cctv", True) is not False and hub.cctv_flag(msg.get("camera")) \
                                and is_cctv(msg.get("camera"), msg.get("alias"), hub.active.get("alias")):
                            hub.yolo.submit(hub.seq, msg.get("camera"), jpg)
        except WebSocketDisconnect:
            pass
        finally:
            if hub.unity is ws:
                hub.unity = None
                hub.fps = 0
                await hub.broadcast_text(json.dumps(hub.status(), ensure_ascii=False))

    @router.websocket("/ws/vision/view")
    async def ws_view(ws: WebSocket):
        await ws.accept()
        ensure_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=3)
        hub.viewers[ws] = q
        await ws.send_text(json.dumps(hub.status(), ensure_ascii=False))
        if hub.last_jpg:
            await ws.send_bytes(hub.last_jpg)

        async def pump():
            while True:
                kind, data = await q.get()
                if kind == "b":
                    await ws.send_bytes(data)
                else:
                    await ws.send_text(data)

        task = asyncio.create_task(pump())
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    cmd = json.loads(raw)
                except ValueError:
                    continue
                if cmd.get("type") in ("switch_camera", "set_camera"):
                    await do_switch(cmd)
                elif cmd.get("type") in ("set_fps", "start", "stop", "list_cameras") and hub.unity is not None:
                    await hub.unity.send_text(json.dumps(cmd))
                elif cmd.get("type") == "status":
                    await ws.send_text(json.dumps(hub.status(), ensure_ascii=False))
                elif cmd.get("type") == "edge_detections":
                    hub.edge_in(ws, cmd)
        except WebSocketDisconnect:
            pass
        finally:
            task.cancel()
            hub.viewers.pop(ws, None)

    @router.get("/api/vision/edge")
    def edge_info():
        """YOLO in the viewer's browser (onnxruntime-web) when the server has no CPU for it (Render free plan):
        the same ONNX models, the browser sends its boxes back and the server uses them like its own."""
        return hub.edge_info()

    @router.get("/api/vision/models/{slot}.onnx")
    def edge_model(slot: str):
        from fastapi.responses import FileResponse
        p = dict(find_onnx_models()).get(slot)
        if not p:
            raise HTTPException(404, "no such model")
        return FileResponse(p, media_type="application/octet-stream", headers={"Cache-Control": "public, max-age=604800"})

    @router.get("/api/vision/live/status")
    def live_status():
        return hub.status()

    @router.post("/api/vision/live/switch")
    async def live_switch(body: SwitchBody):
        return {"ok": await do_switch(body.model_dump())}

    @router.get("/api/vision/live/frame.jpg")
    def live_frame():
        if not hub.last_jpg:
            return Response(status_code=404)
        return Response(hub.last_jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.get("/api/vision/live/detections")
    def live_det():
        return hub.last_det or {"type": "detections", "boxes": []}

    @router.get("/api/vision/live/tables")
    def live_tables():
        """What every camera sees now and how each table's state was decided (for judges / debugging)."""
        return {**hub.tables.summary(), "analysed": {c: {"boxes": len(d["boxes"]), "ts": d["ts"]}
                                                     for c, d in hub.analysed.items()}}

    return router
