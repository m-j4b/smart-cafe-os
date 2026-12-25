# Smart Café OS — كافيه مؤتمت بالذكاء الاصطناعي

**RoboCraft 2.0.0**

محاكاة كاملة لكافيه ذكي: مشهد ثلاثي الأبعاد في **Unity** (زبائن وموظفين وكاميرات مراقبة)، نماذج **YOLO** مدرّبة على بيانات صنعناها في **Blender**، و**وكيل تشغيل قائم على القواعد** (بدون نموذج لغوي) يدير الطاولات والطلبات والمخزون والموظفين ويعرض كل شيء على **لوحة تحكم ويب** حيّة، مع إضاءة طاولات عبر **Arduino**.

A full smart-café simulation: a **Unity** 3D café (customers, staff, CCTV cameras), **YOLO** models trained on synthetic data we rendered in **Blender**, and a **rule-based operations agent** (no LLM) that runs tables, orders, stock and staff, shown live on a **web dashboard**, with **Arduino** table lamps.

---

## 1. البنية / Architecture

```
 Blender (scene + characters + dataset)  ──FBX──▶  Unity 3D café  (14 CCTV cameras, agents walk & act)
                                                      │  ws://<server>/ws/unity   (events ⇄ commands)
                                                      │  ws://<server>/ws/vision  (camera JPEG frames)
                                                      ▼
            YOLO (yolo/best.pt people+staff, yolo/tables.pt tables) ──▶  FastAPI server (dashboard/backend)
                                                      │  rule-based shift agent: tables, orders, approvals,
                                                      │  stock + purchase orders, staff tasks, lamps, KPIs
                         ┌────────────────────────────┼──────────────────────────────┐
                         ▼                            ▼                              ▼
              Dashboard + judges panel        Guest phone pages (NFC/QR)     Arduino table lamps (USB serial)
                 http://<server>/               /t/<code>, /order               dashboard/arduino/
```

| Folder | What |
|---|---|
| `dashboard/` | Server (FastAPI, Python) + web dashboard (plain HTML/JS) + tests + Arduino sketch. **Start here.** |
| `unity/Cafe_Unity_Sim/` | Unity 6 project (`6000.7.0f1`). Scripts in `Assets/Scripts/`. |
| `blender/` | Blender scene `Cafe_v2.blend`, characters, menu items, vehicles + the Python scripts that built them. |
| `yolo/` | Trained YOLO models: `best.pt` (15 classes: customers, staff, hygiene), `tables.pt` (table, chair, cup, spill, bag). |
| `dataset/` | YOLO dataset config + 40 sample images. Full dataset (≈200 MB, 3 000+ images): GitHub **Releases**. |
| `docs/` | Technical description, data-source statement, Unity ⇄ server message contracts. |
| `tools/sync_project.ps1` | Copies the latest Unity/Blender/dataset work folders into this repo before a push. |
| `legacy/phase1/` | First prototype (kept for history, not used). |

### أهم الميزات / Key features
| Feature | Where |
|---|---|
| **قسم الوكيل / Agent panel:** its loop (observe → plan → act → verify), what it watches, every decision with its reason and tool, what it does alone vs. with the manager's approval | dashboard `/` → 🧠 الوكيل |
| **ساعة الموظف الذكية / Staff smartwatch:** every task the agent gives (clean T4, answer T7, take the order, break, last call…) arrives on that staff member's watch with a vibration; *تمام* = seen, *خلصت* = done. Unacknowledged cards are re-assigned or escalated. Unity staff wear the watch model and it flashes | `/watch?staff=H1` (one per staff id: C, H1–H3, K1, K2), `/api/watch` |
| **المنيو الرقمي / Digital menu:** customise each item (size, milk, sugar, ice, extras, "without…"), the server re-prices it and updates allergens | guest page `/order` |
| **مساعد المنيو / Menu assistant:** "بدي إشي بارد وبدون حليب" → answers only from the café's own menu, never offers out-of-stock items or the guest's allergens. Optional `GEMINI_API_KEY` only rewrites the wording | guest page `/order` |
| **YOLO على كاميرات Unity / YOLO on Unity cameras:** table states, spills, forgotten bags, staff hygiene (hairnet, gloves) | dashboard camera view |
| **مصابيح الطاولات / Table lamps** on Arduino, **NFC/QR** table sessions, pager, anonymous loyalty card | `dashboard/arduino/`, `/t/<code>` |

---

## 2. التشغيل السريع / Quick start (Windows)

**المتطلبات / Needs:** Windows 10/11, internet once. Python is fetched automatically by `uv`.

```powershell
winget install astral-sh.uv          # one time, then open a new terminal
cd dashboard
.\run.bat                            # or double-click dashboard\run.bat
```

افتح / open **http://127.0.0.1:8000** (first start takes about 1 minute).

Manual start (any OS):
```bash
cd dashboard
pip install -r requirements.txt
uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

- لتشغيل كشف YOLO على بث الكاميرات / to run YOLO on the camera stream: `pip install ultralytics opencv-python-headless` (the models in `yolo/` are found automatically). Without it the video still shows, just without boxes.
- للهاتف على نفس الشبكة / phone on the same Wi-Fi: `dashboard\run_phone.bat`.
- لا حاجة لأي مفتاح API / no API key is needed. Optional keys (Gemini/Grok for the guest chatbot, SMTP email for manager alerts) go in `dashboard/.env` (copy `.env.example`); `.env` is git-ignored. Manager alerts and approvals always show on the dashboard (sound + browser notification); no Telegram.

### Unity (اختياري للعرض الكامل / optional, for the full 3D demo)
1. Unity Hub → **Add** → `unity/Cafe_Unity_Sim` → open with Unity `6000.7.0f1`.
2. Menu **Cafe → 2) Build Scene**, then open `Assets/Scenes/CafeSim.unity` and press **Play**.
3. The `CafeServerClient` object connects to `127.0.0.1:8000`. For a hosted server put the full address in **Server Ip**, e.g. `https://smart-cafe-os.onrender.com` (wss is used automatically). A built `.exe` accepts `-server https://...`.
4. Without Unity, the dashboard runs in **Demo Mode** and plays the same events by itself.

### Arduino lamps (اختياري / optional)
Upload `dashboard/arduino/table_lamps/table_lamps.ino`, then set `CAFE_ARDUINO_PORT=COM5` (your port) in `dashboard/.env`. Details: `dashboard/arduino/README.md`.

---

## 3. مدخلات الاختبار والنتائج المتوقعة / Test inputs and expected outputs

Start the server, then run these in PowerShell (or press the same buttons in the **judges panel**: `/` → لوحة الحكّام).

```powershell
$s = "http://127.0.0.1:8000"
function Post($u, $b) { Invoke-RestMethod "$s$u" -Method Post -ContentType "application/json; charset=utf-8" -Body ($b | ConvertTo-Json -Depth 5) }
```

**الحالة النموذجية المقترحة للمحكّم / Recommended first case:** open `/` → tab **🧠 الوكيل** → box **🎯 أعطِ الوكيل هدف** → write any goal (e.g. «بدي المطبخ ما يتأخر أكثر من 10 دقائق وانتبه للحليب لا يخلص») → press the button. The agent sends it to Gemini, shows its own step plan (and what no tool covers), then acts: tasks reach `/watch?staff=H1`, lamps change, and a purchase order waits in **✋ بانتظار موافقتك** until you approve or reject it.

| # | Input | Expected output |
|---|---|---|
| 0 | `Post /api/shift/goal @{goal="خلّي الطاولات تتنظف خلال 3 دقائق وانتبه للحليب لا يخلص وتقرير كل ساعة"}` | `plan_source: gemini` (or `keywords` without `GEMINI_API_KEY`), `plan`: the steps the agent chose from its own tools with their numbers (cleaning 3 min, stock cover, hourly report), `not_covered`: parts of the goal no tool covers |
| 1 | `Invoke-RestMethod $s/api/health` | `ok: true`, `source: mock`, the 5 table states `Clean, Occupied, Needs Cleaning, Spill Alert, Left Behind` |
| 2 | `Post /api/judges/scenario @{scenario="drink_spill"; table="T3"}` | `ok: true`, `mode: demo` (or `unity` if Unity is connected). events `spill_detected` → T3 turns **Spill Alert** (red) on the floor map and a cleaner is sent |
| 3 | `Post /api/judges/scenario @{scenario="lost_bag"; table="T2"}` | events `guest_left` + `item_left_behind` → T2 → **Left Behind** (red blinking lamp = problem), item logged for staff |
| 4 | `Post /api/judges/scenario @{scenario="wheelchair_door"}` | `door_event` (wheelchair) → agent reserves an accessible table, alerts a staff member, guest is seated and orders |
| 5 | `Post /api/tables/T1/state @{state="Needs Cleaning"}` | table JSON with `state: "Needs Cleaning"`, the lamp for T1 changes |
| 6 | `Post /api/vision/ingest @{source="yolo"; camera="cam1"; model="best.pt"; frame=@{width=1280;height=720}; detections=@(@{class="customer_regular"; conf=0.91; bbox=@(0.06,0.18,0.22,0.38); table_id="T1"})}` | echo of the detection with a `timestamp`; `GET /api/vision/latest` returns it |
| 7 | `Post /api/judges/day @{action="start"}` then wait 10 s and `Invoke-RestMethod $s/api/kpis` | a simulated day 07:00–23:00 starts; KPIs grow: `entrants`, `orders`, `avg_wait_min`, `occupied_tables`, `pending_approvals` |
| 8 | `Invoke-RestMethod "$s/api/approvals?status=pending"` | orders the agent did **not** auto-approve, with the reason: a discount over 10% (`discount: Discount 15% exceeds auto limit 10%`), an item stock can't cover, or a table the camera sees empty. `high_total`, `allergen` and `low_stock` are notes on the order, not stops |
| 9 | `Post /api/approvals/<approval_id>/approve @{note=""}` | order approved, stock decreases (`/api/inventory`), decision in `/api/audit` |
| 10 | `Invoke-RestMethod $s/api/lamps` | one lamp per table with `state` (`free` green, `occupied` white, `problem` …) and RGB |
| 11 | Open `/nfc/demo/T1` on a phone, then order | a table session opens, the order reaches the cashier, the guest gets a live pager |

Automated tests (each script exits with code 0 when all checks pass):
```powershell
cd dashboard
$env:PYTHONPATH = (Get-Location).Path
uv run --no-project --with-requirements requirements.txt --with httpx --with pytest --with pillow --with numpy --with opencv-python-headless python -m pytest -q tests/test_order_flow.py tests/test_shift_agent.py tests/test_unity_link.py
uv run --no-project --with-requirements requirements.txt --with httpx python tests/test_guest.py
```
Expected: all pass (order flow 4, shift agent 3, Unity link 3; guest script ends with `0 failed`).

---

## 4. البيانات / Data

All data is **synthetic and made by the team**, no personal data: see [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md).

## 5. الوصف التقني / Technical description

[`docs/TECHNICAL.md`](docs/TECHNICAL.md) (2-page PDF: `docs/Technical_Description.pdf`).

## 6. Live demo / الاستضافة

**Live demo from the team laptop:** double-click `dashboard\run_public.bat` → a public `https://xxxx.trycloudflare.com` link (Cloudflare Quick Tunnel, free). Pages: judges panel: `/#judge` · staff watch: `/watch?staff=H1` · guest menu: `/order` · ready board: `/board` · daily report: `/report` · 3D simulation in the browser (Unity WebGL): `/sim/` · LLM → Arduino LED rule (Gemini): `/llm`

The Render copy (https://smart-cafe-os-dt7f.onrender.com/) was suspended on 19 Dec 2026 after using its free monthly bandwidth.

`render.yaml` deploys the dashboard to Render.com (free). The hosted copy runs in Demo Mode with the autopilot day on. See `docs/HOSTING.md`.

## 7. Security notes
- No keys or secrets in the repo (`.env`, `nfc_secret.txt` are git-ignored).
- The demo has no staff login by design (judges' demo). Do not use it as-is in a real café.
- The agent never uses an LLM to decide: all decisions are rules with thresholds in `dashboard/data/agent_config.json`, and risky ones wait for a human in the approval queue. Optional LLM use (`GEMINI_API_KEY`) is limited to two places: the wording of the guest menu assistant (only items the rule engine already picked), and the `/llm` course demo that turns a typed rule into a checked JSON rule for one Arduino LED.
- Put `GEMINI_API_KEY` in `dashboard/.env` locally or in Render's Environment tab, never in a committed file.
