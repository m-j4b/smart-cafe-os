<<<<<<< HEAD
# Smart Café OS — Dashboard (Phase 1 MVP)

*An AI-Powered, Accessible, and Allergen-Safe Automated Café Experience* — RoboCraft 2.0.0

A lightweight web dashboard. It uses FastAPI and plain HTML/CSS/JS, with no build step and no CDN, so it runs offline on a modest laptop.

## Run

Double-click `run.bat`, then open http://127.0.0.1:8000.
The first run creates `.venv` and installs `requirements.txt`, so it needs internet once.

Manual start:
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn backend.app:app --port 8000
```

## NFC table tags (replaces the per-table QR ordering)

Each table gets an NFC tag holding `https://<site>/t/<code>`. Copy the links from **/cashier → بطاقات NFC**, write each
one as a URL record (for example with the NFC Tools app) and lock the tag. The QR under each link is the same link, as
a fallback. Tapping starts a table session; ordering, calling staff, the bill and the tab all need it. The session ends
when the bill card is closed, the table turns `Needs Cleaning`, or after `SESSION_HOURS`.

**What this does not stop:** a plain tag holds a fixed link, so a guest can save it and open it later from elsewhere.
Such an order is held for a person when the cameras see nobody at the table. A link that changes on every tap needs
NTAG 424 DNA tags (not implemented).

| Setting | Meaning (default) |
|---|---|
| `TABLE_TAG_SECRET` | seed of the codes (else `data/nfc_secret.txt`). **Set it on hosts that wipe the disk** |
| `PUBLIC_BASE_URL` | address written on the tags (the address you opened) |
| `NFC_DEMO` | simulated taps and open tag links (`1`). **Set `0` in a real café** |
| `STAFF_KEY` | with `NFC_DEMO=0`, needed to see tag links: `/cashier?key=…` |
| `NFC_PRESENCE_CHECK` | hold orders from a table with nobody seen (`1`) |
| `SESSION_HOURS` | session lifetime (`3`) |
| `GOOGLE_REVIEW_URL` | your Google review link (empty: the button says it is not set) |
| `LOYALTY_POINTS_PER_JOD`, `LOYALTY_REWARD_POINTS` | points per dinar, points per reward (`10`, `100`) |

The staff pages still have no login.

### Loyalty card (no personal data)

The guest taps **add to wallet** and gets an anonymous card: a random id, shown at `/card/<id>`. The server stores only
the points balance for that id (`data/loyalty.json`, ignored by git). No name or phone number is asked or stored.
Anyone holding the card link can use it, and clearing the browser loses it unless the link was saved.

The wallet button is a **demo**: it saves a web card, not a real Apple/Google Wallet pass. To make it real:

- **Google Wallet:** an issuer account (Google Pay & Wallet Console) with the Wallet API enabled, a Google Cloud service
  account key authorised on it, and server code that signs a JWT for `https://pay.google.com/gp/v/save/<jwt>`. A new
  issuer is in demo mode (test accounts only, passes marked TEST ONLY) until publishing access is approved.
- **Apple Wallet:** a paid Apple Developer membership, a Pass Type ID and its certificate, Apple's WWDR intermediate
  certificate, and server code that builds and signs a `.pkpass` file. Live balance updates also need a pass web service.
- Both need the site on a public HTTPS address. Keys go in environment variables or files outside git.

### Tests

```
uv run --no-project --with-requirements requirements.txt --with httpx python tests/test_guest.py
```
## The operations agent and the human approval point

The café is run by a **rule-based shift agent** (`backend/shift_agent.py`, `backend/brain.py`, `backend/day_sim.py`). No language model makes decisions. Every cycle it observes the floor (tables, calls, bills, spills, stock), plans, acts through its tools (staff tasks to the smartwatches, table lamps, purchase-order drafts), and checks the result. Every decision is logged with its reason under **🧠 الوكيل**.

**Human approval point** (`backend/rules.py`): an order stops in the **Approval Queue** until a person approves, edits or rejects it when it has a discount above the automatic limit (10%), an item the café cannot make (out of stock), or comes from a table tag while the cameras see the table empty. Allergen matches, big orders and last portions do not stop the order: they add a note, and the agent sends a staff member to confirm at the table. Purchase orders the agent drafts also wait for the manager. On a demo day, a simulated manager signs them after 15 café minutes if nobody decided first.

### Suggested test scenario (for the video)
1. Open `/` and start the day from the judges panel. Tables fill, orders arrive, and the agent assigns tasks.
2. Open **Approval Queue**: the seeded order with a 15% discount waits there. Approve or reject it, and the decision appears in the log.
3. Press the judge buttons (spill, wrong order, bakery extra). The agent reacts, assigns staff, and the lamps change colour.
4. Open `/watch?staff=H1` to see the instructions arriving on the staff watch, and `/report` for the end-of-day report.

## Structure

```
كلاود/
├─ coffeehouse_menu_short.xlsx   ← menu source of truth (read, never written)
├─ smart_cafe.db                 ← (optional) made by smart_cafe_os.py
└─ dashboard/
   ├─ run.bat · requirements.txt · README.md
   ├─ data/mock_data.json        ← tables T1–T6, orders, LED map, rules, vision detections
   ├─ backend/
   │  ├─ app.py                  ← REST API + serves the frontend
   │  ├─ menu_loader.py          ← reads the Menu sheet by its exact headers
   │  ├─ rules.py                ← human-in-the-loop triggers
   │  ├─ agent.py                ← optional cashier text agent (not used: no API key)
   │  └─ adapters/
   │     ├─ base.py              ← DataAdapter interface (the only contract)
   │     ├─ mock_adapter.py      ← xlsx + mock_data.json, in-memory state
   │     └─ sqlite_adapter.py    ← smart_cafe.db (read-only for now)
   └─ frontend/
      ├─ index.html · styles.css · app.js
      └─ api.js                  ← the UI's only data access layer
```

The UI only calls `api.js`. `api.js` only calls the REST API, and the API only talks to a `DataAdapter`. To move to live data, write or extend an adapter. The frontend doesn't change.

## Data sources

| Setting (env var) | Default | Meaning |
|---|---|---|
| `DATA_SOURCE` | `mock` | `mock` or `sqlite` |
| `MENU_XLSX` | `../coffeehouse_menu_short.xlsx` | menu workbook |
| `MOCK_DATA` | `data/mock_data.json` | mock floor data |
| `CAFE_DB` | `../smart_cafe.db` | database for `sqlite` mode |

The menu JSON keys map 1:1 to the workbook columns. `GET /api/menu/schema` lists each key next to its original header, for example `price_jod ↔ Price (JOD) / السعر`. `stock_status` is recomputed with the workbook's own formula (OUT / LOW / OK).

## API

| Method | Path | |
|---|---|---|
| GET | `/api/health` | source + allowed table states |
| GET | `/api/menu`, `/api/menu/schema` | items / column mapping |
| GET | `/api/tables` | T1–T6 with state, LED, occupancy, accessibility, allergen flags, active order |
| POST | `/api/tables/{id}/state` | `{"state": "Clean"}` |
| GET | `/api/approvals?status=pending` | queue |
| POST | `/api/approvals/{id}/approve` · `/reject` | `{"note": ""}` |
| GET | `/api/vision/latest` | latest detection frame |
| POST | `/api/vision/ingest` | YOLO/Blender pipeline pushes detections here |
| GET | `/api/audit` | activity log |
| GET | `/api/agent/status` | model, effort, whether credentials are set |
| POST | `/api/agent/order` | `{"text": "طاولة 3، 2 لاتيه"}` → reply, submitted order, tool trace, tokens, cost |

### Approval triggers (`backend/rules.py`, thresholds in `mock_data.json → rules`)
- **high_total:** the order total is above 15 JOD.
- **discount:** the discount is above 10%.
- **inventory:** the order would empty an item, or there isn't enough stock.
- **allergen:** an item's `Allergens` match the guest's `declared_allergies`.

Approving deducts stock. Rejecting changes nothing except the order status.

### Vision payload (what YOLO should POST)
```json
{"source": "yolo", "camera": "cam1", "frame": {"width": 1280, "height": 720},
 "model": "best.pt", "detections": [
   {"class": "table", "conf": 0.91, "bbox": [0.06, 0.18, 0.22, 0.38], "table_id": "T1"}]}
```
`bbox` is normalized as `[x1, y1, x2, y2]` with values from 0 to 1. This is the same format `cafe_vision.py` saves.

## Phase 1 limits / assumptions
- The project PDF wasn't in the folder. Several things came from the request text, not from the PDF:
  - the LED colour per state, set in `mock_data.json → led_map`
  - the accessibility tags
  - the T1–T6 seat counts

  Adjust them to match the PDF.
- Mock state is in memory. It resets when the server restarts.
- `sqlite` mode is read-only: menu, tables, decided approvals and the log. Deciding approvals, changing table state and vision return HTTP 501 there.
=======
# Smart Café OS — Dashboard (Phase 1 MVP)

*An AI-Powered, Accessible, and Allergen-Safe Automated Café Experience* — RoboCraft 2.0.0

A lightweight web dashboard. It uses FastAPI and plain HTML/CSS/JS, with no build step and no CDN, so it runs offline on a modest laptop.

## Run

Double-click `run.bat`, then open http://127.0.0.1:8000.
The first run creates `.venv` and installs `requirements.txt`, so it needs internet once.

Manual start:
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn backend.app:app --port 8000
```

## NFC table tags (replaces the per-table QR ordering)

Each table gets an NFC tag holding `https://<site>/t/<code>`. Copy the links from **/cashier → بطاقات NFC**, write each
one as a URL record (for example with the NFC Tools app) and lock the tag. The QR under each link is the same link, as
a fallback. Tapping starts a table session; ordering, calling staff, the bill and the tab all need it. The session ends
when the bill card is closed, the table turns `Needs Cleaning`, or after `SESSION_HOURS`.

**What this does not stop:** a plain tag holds a fixed link, so a guest can save it and open it later from elsewhere.
Such an order is held for a person when the cameras see nobody at the table. A link that changes on every tap needs
NTAG 424 DNA tags (not implemented).

| Setting | Meaning (default) |
|---|---|
| `TABLE_TAG_SECRET` | seed of the codes (else `data/nfc_secret.txt`). **Set it on hosts that wipe the disk** |
| `PUBLIC_BASE_URL` | address written on the tags (the address you opened) |
| `NFC_DEMO` | simulated taps and open tag links (`1`). **Set `0` in a real café** |
| `STAFF_KEY` | with `NFC_DEMO=0`, needed to see tag links: `/cashier?key=…` |
| `NFC_PRESENCE_CHECK` | hold orders from a table with nobody seen (`1`) |
| `SESSION_HOURS` | session lifetime (`3`) |
| `GOOGLE_REVIEW_URL` | your Google review link (empty: the button says it is not set) |
| `LOYALTY_POINTS_PER_JOD`, `LOYALTY_REWARD_POINTS` | points per dinar, points per reward (`10`, `100`) |

The staff pages still have no login.

### Loyalty card (no personal data)

The guest taps **add to wallet** and gets an anonymous card: a random id, shown at `/card/<id>`. The server stores only
the points balance for that id (`data/loyalty.json`, ignored by git). No name or phone number is asked or stored.
Anyone holding the card link can use it, and clearing the browser loses it unless the link was saved.

The wallet button is a **demo**: it saves a web card, not a real Apple/Google Wallet pass. To make it real:

- **Google Wallet:** an issuer account (Google Pay & Wallet Console) with the Wallet API enabled, a Google Cloud service
  account key authorised on it, and server code that signs a JWT for `https://pay.google.com/gp/v/save/<jwt>`. A new
  issuer is in demo mode (test accounts only, passes marked TEST ONLY) until publishing access is approved.
- **Apple Wallet:** a paid Apple Developer membership, a Pass Type ID and its certificate, Apple's WWDR intermediate
  certificate, and server code that builds and signs a `.pkpass` file. Live balance updates also need a pass web service.
- Both need the site on a public HTTPS address. Keys go in environment variables or files outside git.

### Tests

```
uv run --no-project --with-requirements requirements.txt --with httpx python tests/test_guest.py
```
## The operations agent and the human approval point

The café is run by a **rule-based shift agent** (`backend/shift_agent.py`, `backend/brain.py`, `backend/day_sim.py`). No language model makes decisions. Every cycle it observes the floor (tables, calls, bills, spills, stock), plans, acts through its tools (staff tasks to the smartwatches, table lamps, purchase-order drafts), and checks the result. Every decision is logged with its reason under **🧠 الوكيل**.

**Human approval point** (`backend/rules.py`): an order stops in the **Approval Queue** until a person approves, edits or rejects it when it has a discount above the automatic limit (10%), an item the café cannot make (out of stock), or comes from a table tag while the cameras see the table empty. Allergen matches, big orders and last portions do not stop the order: they add a note, and the agent sends a staff member to confirm at the table. Purchase orders the agent drafts also wait for the manager. On a demo day, a simulated manager signs them after 15 café minutes if nobody decided first.

### Suggested test scenario (for the video)
1. Open `/` and start the day from the judges panel. Tables fill, orders arrive, and the agent assigns tasks.
2. Open **Approval Queue**: the seeded order with a 15% discount waits there. Approve or reject it, and the decision appears in the log.
3. Press the judge buttons (spill, wrong order, bakery extra). The agent reacts, assigns staff, and the lamps change colour.
4. Open `/watch?staff=H1` to see the instructions arriving on the staff watch, and `/report` for the end-of-day report.

## Structure

```
كلاود/
├─ coffeehouse_menu_short.xlsx   ← menu source of truth (read, never written)
├─ smart_cafe.db                 ← (optional) made by smart_cafe_os.py
└─ dashboard/
   ├─ run.bat · requirements.txt · README.md
   ├─ data/mock_data.json        ← tables T1–T6, orders, LED map, rules, vision detections
   ├─ backend/
   │  ├─ app.py                  ← REST API + serves the frontend
   │  ├─ menu_loader.py          ← reads the Menu sheet by its exact headers
   │  ├─ rules.py                ← human-in-the-loop triggers
   │  ├─ agent.py                ← optional cashier text agent (not used: no API key)
   │  └─ adapters/
   │     ├─ base.py              ← DataAdapter interface (the only contract)
   │     ├─ mock_adapter.py      ← xlsx + mock_data.json, in-memory state
   │     └─ sqlite_adapter.py    ← smart_cafe.db (read-only for now)
   └─ frontend/
      ├─ index.html · styles.css · app.js
      └─ api.js                  ← the UI's only data access layer
```

The UI only calls `api.js`. `api.js` only calls the REST API, and the API only talks to a `DataAdapter`. To move to live data, write or extend an adapter. The frontend doesn't change.

## Data sources

| Setting (env var) | Default | Meaning |
|---|---|---|
| `DATA_SOURCE` | `mock` | `mock` or `sqlite` |
| `MENU_XLSX` | `../coffeehouse_menu_short.xlsx` | menu workbook |
| `MOCK_DATA` | `data/mock_data.json` | mock floor data |
| `CAFE_DB` | `../smart_cafe.db` | database for `sqlite` mode |

The menu JSON keys map 1:1 to the workbook columns. `GET /api/menu/schema` lists each key next to its original header, for example `price_jod ↔ Price (JOD) / السعر`. `stock_status` is recomputed with the workbook's own formula (OUT / LOW / OK).

## API

| Method | Path | |
|---|---|---|
| GET | `/api/health` | source + allowed table states |
| GET | `/api/menu`, `/api/menu/schema` | items / column mapping |
| GET | `/api/tables` | T1–T6 with state, LED, occupancy, accessibility, allergen flags, active order |
| POST | `/api/tables/{id}/state` | `{"state": "Clean"}` |
| GET | `/api/approvals?status=pending` | queue |
| POST | `/api/approvals/{id}/approve` · `/reject` | `{"note": ""}` |
| GET | `/api/vision/latest` | latest detection frame |
| POST | `/api/vision/ingest` | YOLO/Blender pipeline pushes detections here |
| GET | `/api/audit` | activity log |
| GET | `/api/agent/status` | model, effort, whether credentials are set |
| POST | `/api/agent/order` | `{"text": "طاولة 3، 2 لاتيه"}` → reply, submitted order, tool trace, tokens, cost |

### Approval triggers (`backend/rules.py`, thresholds in `mock_data.json → rules`)
- **high_total:** the order total is above 15 JOD.
- **discount:** the discount is above 10%.
- **inventory:** the order would empty an item, or there isn't enough stock.
- **allergen:** an item's `Allergens` match the guest's `declared_allergies`.

Approving deducts stock. Rejecting changes nothing except the order status.

### Vision payload (what YOLO should POST)
```json
{"source": "yolo", "camera": "cam1", "frame": {"width": 1280, "height": 720},
 "model": "best.pt", "detections": [
   {"class": "table", "conf": 0.91, "bbox": [0.06, 0.18, 0.22, 0.38], "table_id": "T1"}]}
```
`bbox` is normalized as `[x1, y1, x2, y2]` with values from 0 to 1. This is the same format `cafe_vision.py` saves.

## Phase 1 limits / assumptions
- The project PDF wasn't in the folder. Several things came from the request text, not from the PDF:
  - the LED colour per state, set in `mock_data.json → led_map`
  - the accessibility tags
  - the T1–T6 seat counts

  Adjust them to match the PDF.
- Mock state is in memory. It resets when the server restarts.
- `sqlite` mode is read-only: menu, tables, decided approvals and the log. Deciding approvals, changing table state and vision return HTTP 501 there.
>>>>>>> 7e38d3f31375428b4331554f81fc2f15603749ce
