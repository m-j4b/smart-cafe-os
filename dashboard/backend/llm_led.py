"""LLM-based LED control (computer vision course, Part B).

The user types a count rule in English or Arabic ("turn on the LED if at least three customers are detected").
Gemini turns it into a JSON rule, the server checks it, and the Arduino LED (A3 on the cafe board, serial
command X,1 / X,0) follows the live YOLO count from the Unity cameras until a new rule is typed.
The LED is OFF when no valid rule is active, when the rule is false, or when the camera feed is stale.

Page:  /llm     (text field + live camera with boxes + count + LED state)
API:   POST /api/llm_led/instruction {"text": "..."}   ·   POST /api/llm_led/clear   ·   GET /api/llm_led/state

Wiring in app.py (after `lamps` and `vision_router` exist):
    from .llm_led import make_llm_led_router
    app.include_router(make_llm_led_router(get_det=lambda: vision_router.hub.last_det,
                                           send=lambda line: lamps.arduino.send(line)))

Env: GEMINI_API_KEY, GEMINI_MODEL (default gemini-3.5-flash-lite),
     CAFE_LLM_DEFAULT = person (default: "objects" means people) | all (every box of both models).
"""
import json
import os
import re
import threading
import time
import urllib.request

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

GROUPS = {
    "person": lambda n: n.startswith("customer_") or n.startswith("staff_"),
    "customer": lambda n: n.startswith("customer_"),
    "staff": lambda n: n.startswith("staff_"),
}
OPS = {
    "==": lambda c, n, m: c == n, "!=": lambda c, n, m: c != n,
    ">=": lambda c, n, m: c >= n, "<=": lambda c, n, m: c <= n,
    ">": lambda c, n, m: c > n, "<": lambda c, n, m: c < n,
    "between": lambda c, n, m: m is not None and min(n, m) <= c <= max(n, m),
    "always": lambda c, n, m: True, "never": lambda c, n, m: False,
}
KNOWN_CLASSES = ["customer_regular", "customer_child", "customer_elderly", "customer_wheelchair", "customer_blind",
                 "staff_cashier", "staff_hall_1", "staff_hall_2", "staff_hall_3", "staff_kitchen_1", "staff_kitchen_2",
                 "staff_no_uniform", "hairnet", "gloves", "bare_hand", "table", "chair", "cup", "spill", "bag"]
STALE_S = 6.0

PROMPT = """You convert a user's instruction about an LED into a JSON rule.
A camera system (YOLO) counts objects in a cafe. Targets you may use:
  "person" (customers + staff, the default meaning of "objects", "people"), "customer", "staff", "all" (every box),
  or one exact class name: {classes}.
Return ONLY JSON with these keys:
  "valid": true if the instruction says when the LED should be on or off based on a count, else false
  "op": one of "==", "!=", ">=", "<=", ">", "<", "between", "always", "never"
  "n": integer (first number, 0 if not needed)
  "m": integer or null (second number, only for "between")
  "target": one target from the list above, or null for the default
  "invert": true if the instruction says when to turn the LED OFF (so it is ON otherwise), else false
  "explain": very short English description, e.g. "ON when customers >= 3"
Examples:
  "turn on the LED if exactly two objects are detected" -> {{"valid":true,"op":"==","n":2,"m":null,"target":null,"invert":false,"explain":"ON when count == 2"}}
  "at least three" -> op ">=", n 3.  "fewer than two" -> op "<", n 2.  "no objects" -> op "==", n 0.
  "more than one but no more than four cups" -> op "between", n 2, m 4, target "cup".
  "turn the LED off when there are 3 or more staff" -> op ">=", n 3, target "staff", invert true.
  "ولّع اللمبة إذا في زبونين بالضبط" -> op "==", n 2, target "customer".
  "what is the weather" -> {{"valid":false,"op":"never","n":0,"m":null,"target":null,"invert":false,"explain":"not an LED rule"}}
Number words (one, two, ..., واحد، اثنين، ثلاثة ...) must become digits.
Instruction: {text}"""

WORDS = {"zero": 0, "no": 0, "none": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10, "صفر": 0, "واحد": 1, "وحدة": 1, "اثنين": 2, "إثنين": 2,
         "ثنين": 2, "ثلاثة": 3, "ثلاث": 3, "اربعة": 4, "أربعة": 4, "خمسة": 5, "ستة": 6, "سبعة": 7, "ثمانية": 8,
         "تسعة": 9, "عشرة": 10}


def _env_key(name):
    """The env var, else the same line from the git-ignored dashboard/.env (the server may not load it)."""
    v = os.getenv(name, "").strip()
    if v:
        return v
    try:
        from pathlib import Path
        for line in (Path(__file__).resolve().parent.parent / ".env").read_text(encoding="utf-8-sig").splitlines():
            k, _, val = line.partition("=")
            if k.strip() == name:
                return val.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def ask_gemini(text):
    key = _env_key("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    model = _env_key("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    body = {"contents": [{"role": "user", "parts": [{"text": PROMPT.format(classes=", ".join(KNOWN_CLASSES), text=text)}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 200, "responseMimeType": "application/json"}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=15) as r:
        out = json.loads(r.read().decode())
    t = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
    return json.loads(t[t.find("{"): t.rfind("}") + 1]), model


def offline_parse(text):
    """Backup only, when Gemini cannot be reached. The page then says "offline parser", never "LLM"."""
    t = " " + text.lower() + " "
    for dual, one in (("زبونين", "2 زبون"), ("موظفين", "2 موظف"), ("كوبين", "2 كوب"), ("شخصين", "2 شخص")):
        t = t.replace(dual, one)
    for w, d in WORDS.items():
        t = re.sub(rf"(?<!\w){re.escape(w)}(?!\w)", str(d), t)
    nums = [int(x) for x in re.findall(r"\d+", t)]
    if not nums:
        return {"valid": False}
    target = None
    if re.search(r"customer|guest|زبون|زباين|زبائن|زبونين", t): target = "customer"
    elif re.search(r"staff|employee|worker|موظف", t): target = "staff"
    elif re.search(r"\bcups?\b|كوب|اكواب|أكواب", t): target = "cup"
    if re.search(r"between|بين", t) and len(nums) > 1:
        return {"valid": True, "op": "between", "n": nums[0], "m": nums[1], "target": target, "invert": False,
                "explain": f"ON when {target or 'count'} {nums[0]}..{nums[1]}"}
    op = "=="
    if re.search(r"at least|or more|minimum|على الأقل|على الاقل|او اكثر|أو أكثر", t): op = ">="
    elif re.search(r"at most|or less|or fewer|maximum|على الأكثر|او اقل|أو أقل", t): op = "<="
    elif re.search(r"more than|greater than|over|above|اكثر من|أكثر من", t): op = ">"
    elif re.search(r"fewer than|less than|under|below|اقل من|أقل من", t): op = "<"
    elif re.search(r"not equal|other than|غير", t): op = "!="
    inv = bool(re.search(r"turn (the )?led off|switch (it|the led) off|اطفي|أطفئ|طفي", t))
    return {"valid": True, "op": op, "n": nums[0], "m": None, "target": target, "invert": inv,
            "explain": f"{'OFF' if inv else 'ON'} when {target or 'count'} {op} {nums[0]}"}


def clean_rule(rule):
    if not isinstance(rule, dict) or not rule.get("valid") or rule.get("op") not in OPS:
        return None
    try:
        rule["n"] = int(rule.get("n") or 0)
        rule["m"] = None if rule.get("m") in (None, "") else int(rule["m"])
    except (TypeError, ValueError):
        return None
    tg = rule.get("target")
    rule["target"] = tg if tg in GROUPS or tg in KNOWN_CLASSES or tg == "all" else None
    rule["invert"] = bool(rule.get("invert"))
    rule["explain"] = str(rule.get("explain") or "")[:80]
    return rule


def count_boxes(boxes):
    names = [str(b.get("name", "")) for b in boxes or []]
    counts = {"all": len(names)}
    for g, f in GROUPS.items():
        counts[g] = sum(1 for n in names if f(n))
    for n in names:
        counts[n] = counts.get(n, 0) + 1
    return counts


class LlmLed:
    def __init__(self, get_det, send):
        self.get_det, self.send = get_det, send
        self.default = os.getenv("CAFE_LLM_DEFAULT", "person")
        self.lock = threading.Lock()
        self.rule, self.instruction, self.source, self.status = None, "", "", "waiting for an instruction"
        self.counts, self.led, self.fresh = {"all": 0}, False, False
        self._last_det, self._det_at, self._sent, self._sent_at = None, 0.0, None, 0.0
        threading.Thread(target=self._loop, daemon=True).start()

    def set_instruction(self, text):
        text = (text or "").strip()[:300]
        if not text:
            return self.clear()
        source, model = "LLM", ""
        try:
            raw, model = ask_gemini(text)
        except Exception as e:  # noqa: BLE001 - no key / no internet: keep the demo alive, say so
            raw, source = offline_parse(text), f"offline parser ({str(e)[:60]})"
        rule = clean_rule(raw)
        with self.lock:
            self.instruction, self.rule, self.source = text, rule, source + (f" · {model}" if model else "")
            self.status = rule["explain"] if rule else "not a valid LED instruction: LED OFF"
        return self.state() | {"raw": raw}

    def clear(self):
        with self.lock:
            self.rule, self.instruction, self.source, self.status = None, "", "", "instruction cleared: LED OFF"
        return self.state()

    def _decide(self):
        if self.rule is None or not self.fresh:
            return False
        tg = self.rule["target"] or self.default
        c = self.counts.get(tg, 0)
        ok = OPS[self.rule["op"]](c, self.rule["n"], self.rule["m"])
        return (not ok) if self.rule["invert"] else ok

    def _loop(self):
        while True:
            try:
                det = self.get_det() or {}
                now = time.time()
                if det is not self._last_det and det.get("boxes") is not None:
                    self._last_det, self._det_at = det, now
                with self.lock:
                    self.fresh = now - self._det_at <= STALE_S
                    self.counts = count_boxes(det.get("boxes")) if self.fresh else {"all": 0}
                    self.led = self._decide()
                    on = self.led
                if on != self._sent or now - self._sent_at >= 1.0:   # on change, and as a 1 s heartbeat
                    self.send("X,1" if on else "X,0")
                    self._sent, self._sent_at = on, now
            except Exception:  # noqa: BLE001 - the cafe must never stop because of this panel
                pass
            time.sleep(0.2)

    def state(self):
        with self.lock:
            tg = (self.rule or {}).get("target") or self.default
            return {"instruction": self.instruction, "rule": self.rule, "source": self.source, "status": self.status,
                    "target": tg, "count": self.counts.get(tg, 0), "counts": self.counts, "led": self.led,
                    "camera_live": self.fresh, "default_target": self.default}


class InstructionBody(BaseModel):
    text: str = ""


def make_llm_led_router(get_det, send):
    router = APIRouter()
    ctl = LlmLed(get_det, send)
    router.llm_led = ctl

    @router.post("/api/llm_led/instruction")
    def instruction(body: InstructionBody):
        return ctl.set_instruction(body.text)

    @router.post("/api/llm_led/clear")
    def clear():
        return ctl.clear()

    @router.get("/api/llm_led/state")
    def state():
        return ctl.state()

    @router.get("/llm", response_class=HTMLResponse)
    def page():
        return PAGE

    return router


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LLM LED control</title><style>
body{margin:0;font-family:system-ui,Segoe UI,Tahoma,sans-serif;background:#111;color:#eee}
.wrap{display:flex;flex-wrap:wrap;gap:16px;padding:16px}.cam{position:relative;flex:1 1 640px;max-width:960px}
.cam img,.cam canvas{width:100%;display:block;border-radius:8px}.cam canvas{position:absolute;left:0;top:0}
.side{flex:1 1 300px;max-width:420px}.card{background:#1d1d1d;border-radius:10px;padding:14px;margin-bottom:12px}
input{width:100%;box-sizing:border-box;font-size:18px;padding:12px;border-radius:8px;border:1px solid #444;background:#000;color:#fff}
button{font-size:15px;padding:8px 14px;margin-top:8px;border-radius:8px;border:0;cursor:pointer}
.big{font-size:56px;font-weight:700}.led{width:90px;height:90px;border-radius:50%;margin:auto;background:#400;box-shadow:0 0 0 4px #222}
.on{background:#2ecc40;box-shadow:0 0 40px #2ecc40}.muted{color:#999;font-size:13px}.src{font-size:12px;color:#ffcc66}
code{color:#8fd}</style></head><body><div class="wrap">
<div class="cam"><img id="f" alt="live Unity camera"><canvas id="c"></canvas><div class="muted" id="cam"></div></div>
<div class="side">
<div class="card"><b>Instruction</b> <span class="muted">(English or Arabic, press Enter)</span>
<input id="t" autofocus placeholder="Turn on the LED if at least three customers are detected">
<button onclick="send()">Send</button> <button onclick="clr()">Clear</button>
<div class="muted" style="margin-top:6px">Empty = clear. "objects" = people unless you name: customer, staff, cup, chair, table, bag, spill...</div></div>
<div class="card"><div class="muted">Active rule</div><div id="rule">none</div><div class="src" id="src"></div></div>
<div class="card" style="text-align:center"><div class="muted" id="tg">count</div><div class="big" id="n">0</div>
<div class="led" id="led"></div><div id="ledt" style="margin-top:8px">LED OFF</div></div>
<div class="card muted" id="per"></div></div></div>
<script>
const $=id=>document.getElementById(id);
async function send(){const r=await fetch('/api/llm_led/instruction',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:$('t').value})});show(await r.json());$('t').select();}
async function clr(){$('t').value='';show(await (await fetch('/api/llm_led/clear',{method:'POST'})).json());}
$('t').addEventListener('keydown',e=>{if(e.key==='Enter')send();});
function show(s){$('rule').textContent=s.instruction?('"'+s.instruction+'" → '+s.status):s.status;$('src').textContent=s.source?('['+s.source+']'):'';
$('tg').textContent=s.target+' count';$('n').textContent=s.count;$('led').className='led'+(s.led?' on':'');$('ledt').textContent=s.led?'LED ON':'LED OFF';
$('per').textContent=Object.entries(s.counts).filter(([k,v])=>v&&k!=='all').map(([k,v])=>k+': '+v).join('   ')||'no detections';
$('cam').textContent=s.camera_live?'camera live':'no fresh camera frames: LED kept OFF';}
async function tick(){try{show(await (await fetch('/api/llm_led/state')).json());}catch(e){}}
async function frame(){const img=new Image();img.onload=async()=>{$('f').src=img.src;const c=$('c');c.width=img.naturalWidth;c.height=img.naturalHeight;
const g=c.getContext('2d');g.clearRect(0,0,c.width,c.height);try{const d=await (await fetch('/api/vision/live/detections')).json();
g.lineWidth=2;g.font='14px sans-serif';for(const b of d.boxes||[]){const [x0,y0,x1,y1]=b.bbox;const col=b.name.startsWith('staff')?'#3fa9ff':b.name.startsWith('customer')?'#2ecc40':'#ffcc00';
g.strokeStyle=col;g.strokeRect(x0*c.width,y0*c.height,(x1-x0)*c.width,(y1-y0)*c.height);g.fillStyle=col;g.fillText(b.name,x0*c.width+3,y0*c.height-4);}}catch(e){}
setTimeout(frame,300);};img.onerror=()=>setTimeout(frame,1000);img.src='/api/vision/live/frame.jpg?'+Date.now();}
setInterval(tick,400);tick();frame();
</script></body></html>"""
