# Smart Café OS ↔ Unity: message contract (v2)

**Roles.** The AI agent on the server is the café's *brain*: it decides what staff do. Unity is the café's *body and eyes*:
it plays guests, staff and the room in 3D, and its computer-vision (CV) cameras report what they see as **events**.
The server answers with **agent_action** messages that tell the 3D staff what to do.

Unity is a **client** of the dashboard server. No auth token (on purpose, for the live demo).
All messages are UTF-8 JSON. Times are local ISO-8601 (`2026-12-13T14:05:09`); day-clock times are `"HH:MM"`.

| What | URL |
|---|---|
| Unity WebSocket (commands in, events out) | `ws://<server-ip>:8000/ws/unity` |
| Same events over HTTP (optional) | `POST http://<server-ip>:8000/api/sim/event` |
| Judges panel (scenarios + normal day) | `http://<server-ip>:8000/judges` |
| Trigger a scenario from code/tests | `POST /api/judges/scenario` `{"scenario","persona","table"}` |
| Control the normal day from code/tests | `POST /api/judges/day` `{"action":"start\|pause\|resume\|stop\|speed","speed":2}` |

Use `127.0.0.1` when Unity runs on the same PC; use the PC's LAN IP otherwise (start with `run_phone.bat`).

## 1. Server → Unity

**welcome** (right after connecting)
```json
{"type":"welcome","unity_connected":true,"unity_clients":1,"mode":"unity",
 "scenarios":["drink_spill","lost_bag","customer_seated","wheelchair_door","call_waiter","bill_request","supplier_delivery"],
 "tables":["T1","T2","T3","T4","T5","T6"],"ts":"2026-12-13T14:05:00"}
```

**command: scenario** (a judge pressed "Run")
```json
{"type":"command","id":"cmd-140509-3","scenario":"customer_seated","table":"T4",
 "persona":{"id":"family_nut_allergy","name_en":"Family, child with nut allergy","name_ar":"…",
            "guests":3,"needs":["child_seat"],"allergies":["Tree nuts"],
            "order_text":"طاولة {table}: 2 لاتيه وكنافة…","items":[{"item_code":"latte_m_hot","qty":2}]},
 "ts":"2026-12-13T14:05:09"}
```
`table` is `null` for `supplier_delivery` and `wheelchair_door` (the agent picks the table). `{table}` in `order_text` is a placeholder the server fills in.

**command: start_normal_day** (judge pressed "▶ Start Normal Day")
```json
{"type":"command","id":"cmd-150000-7","scenario":"start_normal_day","table":null,"speed":2,
 "day":{"open":"07:00","close":"23:00","sim_minutes_per_second":4.0},"ts":"2026-12-13T15:00:00"}
```
Unity runs a full working day from opening to closing: guests arrive and leave, order, call staff, ask for the bill,
staff move around, and the CV cameras keep reporting events (section 3). At 1× one real second = 2 café minutes
(a whole day ≈ 8 real minutes); `sim_minutes_per_second` already includes the speed.
Ack it like any command. If no `ack` comes within 4 s, the server simulates the day itself (Demo Mode).

**day controls** (same `type:"command"`, `day_command_id` = the `id` of `start_normal_day`)
```json
{"type":"command","id":"cmd-150310-9","scenario":"pause_day","day_command_id":"cmd-150000-7","ts":"…"}
{"type":"command","id":"cmd-150320-10","scenario":"resume_day","day_command_id":"cmd-150000-7","ts":"…"}
{"type":"command","id":"cmd-150330-11","scenario":"set_day_speed","speed":10,"day_command_id":"cmd-150000-7","ts":"…"}
{"type":"command","id":"cmd-150340-12","scenario":"stop_day","day_command_id":"cmd-150000-7","ts":"…"}
```
Speeds: `1, 2, 5, 10, 20`. The server owns the day clock; Unity should follow it.

**Emergencies during the day.** A judge can run any scenario (`drink_spill`, `lost_bag`, `wheelchair_door`, `call_waiter`,
`bill_request`, …) while the day is running. It arrives as a normal scenario command; **do not stop the day**, play it on
top of the running café and send its events as usual.

**day_clock** (every café hour, and at closing)
```json
{"type":"day_clock","command_id":"cmd-150000-7","clock":"12:00","speed":2}
{"type":"day_clock","command_id":"cmd-150000-7","clock":"23:00","status":"finished"}
```

**agent_action** (the agent's decision; Unity animates the staff doing it)
```json
{"type":"agent_action","action":"deliver_order","table":"T3","order_id":"O-2051","command_id":"cmd-150000-7","clock":"13:42"}
```
| action | meaning for the 3D staff |
|---|---|
| `prepare_order` | barista starts the order (`order_id`) |
| `deliver_order` | waiter carries the ready order to `table` |
| `clean_table` | cleaner wipes `table` after guests left |
| `clean_spill` | nearest staff with cleaning tools to `table` |
| `collect_item` | take the forgotten object from `table` to lost & found |
| `answer_call` | waiter goes to `table` (guest called) |
| `bring_bill` | waiter brings the bill to `table` |
| `assist_door` | staff meets the wheelchair guest at the door and walks them to `table` (the reserved one) |
| `notify_manager` | manager reminded of an order waiting for approval |
| `purchase_order` | low stock: purchase order drafted (`po_id`, `items`); it waits for the manager's approval |
| `receive_delivery` | the approved order's ETA is reached: the supplier truck arrives at the back door (`po_id`, `items`) |

Extra fields may appear (e.g. `alert_id`); ignore what you don't need.

Other server messages: `{"type":"event_result","command_id","event","ok","title_ar"}` after each event,
`{"type":"pong"}`, `{"type":"error","error":"…"}`.

## 2. Unity → Server

**ack**: send within **4 s** of a command, or the server plays it itself (Demo Mode).
```json
{"type":"ack","command_id":"cmd-140509-3","status":"started"}
```

**event**: what the scene / CV cameras saw. `command_id` links it to the command (use the `start_normal_day` id during
the day, or `null` for scene-initiated events). Put the camera name in `payload.camera` when you have one
(`door_cam`, `table_cam`, `counter_cam`, `back_door_cam`).
```json
{"type":"event","event":"spill_detected","table":"T2","command_id":"cmd-140509-3",
 "payload":{"object":"coffee cup","severity":"medium","conf":0.87,"camera":"table_cam"}}
```

**done**: scene finished: `{"type":"done","command_id":"cmd-140509-3"}`
**ping**: keep-alive: `{"type":"ping"}` (answered with `pong`).

## 3. Events the server understands (CV cameras)

| event | table | payload | effect on the dashboard |
|---|---|---|---|
| `customer_entered` | `null` | `guests`, `camera` | door counter (**Entrants** KPI) |
| `door_event` | `null` (or the table Unity chose) | `guests`, `wheelchair` (true), `camera` | agent reserves an accessible free table, staff alert "assist at door", door counter |
| `guest_seated` | required (or `null` after `door_event` = the reserved table) | `guests`, `needs`, `persona` | table → **Occupied**, guests + needs |
| `order_placed` | required (or `null` after `door_event`) | `text` (what the guest said) and/or `items` `[{"item_code","qty"}]`, `allergies`, optional `fallback_items` | Claude agent (if keys exist) or the items → allergy/price/stock rules → auto-approved or **Approval Queue** |
| `call_staff` | required | `reason` (`water`, `help`, `napkins`, …), `gesture` (`raised_hand`), `camera` | staff alert card "call waiter" with **Done** button |
| `need_detected` | optional | `need` (e.g. `high_chair`), `camera` | staff alert card "need" |
| `bill_requested` | required | `gesture` (`bill`), `camera` | staff alert card "bill" with the table's tab total |
| `spill_detected` | required | `object`, `severity`, `conf` | table → **Spill Alert** (red, blinking) |
| `spill_cleaned` | required | – | table → **Clean** |
| `guest_left` | required | `camera` | table → **Needs Cleaning**, its tab closed |
| `item_left_behind` | required | `object` (e.g. `"handbag"`), `conf` | table → **Left Behind** (purple) + object recorded |
| `delivery_arrived` | `null` | `po_id` (optional), `supplier`, `items` `[{"item_code","qty"}]` | receives that purchase order (or the oldest approved one still on the road); with no open order, the listed items are added. Stock rises in **Inventory** |

Any other `event` name is logged in the Activity Log and shown in the panel as-is.
An event that needs a table but has none is answered with a warning and changes nothing.

Examples:
```json
{"type":"event","event":"customer_entered","table":null,"command_id":"cmd-150000-7","payload":{"guests":2,"camera":"door_cam"}}
{"type":"event","event":"door_event","table":null,"command_id":"cmd-150000-7","payload":{"guests":2,"wheelchair":true,"camera":"door_cam"}}
{"type":"event","event":"guest_seated","table":"T5","command_id":"cmd-150000-7","payload":{"guests":2,"persona":"regular","camera":"table_cam"}}
{"type":"event","event":"order_placed","table":"T5","command_id":"cmd-150000-7","payload":{"items":[{"item_code":"latte_m_hot","qty":2}],"allergies":[]}}
{"type":"event","event":"call_staff","table":"T5","command_id":"cmd-150000-7","payload":{"reason":"water","gesture":"raised_hand","camera":"table_cam"}}
{"type":"event","event":"bill_requested","table":"T5","command_id":"cmd-150000-7","payload":{"gesture":"bill","camera":"table_cam"}}
{"type":"event","event":"guest_left","table":"T5","command_id":"cmd-150000-7","payload":{"camera":"table_cam"}}
```

## 4. Scenarios (what Unity should play, then send)

| scenario | default table | Unity plays | then sends |
|---|---|---|---|
| `drink_spill` | T2 | guest knocks a cup over | `spill_detected` |
| `lost_bag` | T4 | guest stands up and leaves a bag | `guest_left`, then `item_left_behind` `{"object":"handbag"}` |
| `customer_seated` | T4 | persona walks in, sits, orders | `guest_seated`, then `order_placed` |
| `wheelchair_door` | – (agent picks) | wheelchair guest at the door, staff walks them to a table | `door_event`, then `guest_seated` and `order_placed` with `table:null` (server uses the reserved table) |
| `call_waiter` | T3 | guest raises a hand | `call_staff` `{"reason":"water","gesture":"raised_hand"}` |
| `bill_request` | T1 | guest signals for the bill | `bill_requested` |
| `supplier_delivery` | – | truck arrives, boxes unloaded | `delivery_arrived` with items |
| `start_normal_day` | – | the whole day (section 1) | all events of section 3, as they happen |

## 5. Events the dashboard receives (`/ws/dashboard`, for reference)

`table_state`, `order_created`, `approval`, `item_delivered`, `inventory_low`, `door_count`, `item_unattended`,
`call_staff`, `bill_requested`, `staff_alert`, `staff_alert_done`, `day_status`, `kpis`, `reaction`, `refresh`,
`purchase_order` (drafted/edited/approved/rejected/delayed/delivered), `supplier_delay`, `item_event` (lost & found:
on_table → stored → returned), `agent_decision` (decision log entry).
Guests can also call the waiter / ask for the bill from their phone: `POST /call_staff`, `POST /bill/request`,
`GET /tab?table=T1`. Since the NFC change these three need the guest's table session (`X-Table-Session` header),
so **Unity must not call them**: send the `call_staff` / `bill_requested` events over `/ws/unity` (or
`POST /api/sim/event`) instead. Those are unchanged.

### NFC tables (guest phones)

The WebSocket messages Unity sends and receives did not change. New things Unity or the dashboard may see:

- A staff card of kind `loyalty_reward` (anonymous card, `card_code` only) arrives as `staff_alert` (closed with `staff_alert_done`).
- A phone order placed while the cameras see nobody at the table waits for approval, with trigger `empty_table`.
  So send `guest_seated` when a guest sits down, otherwise their phone order is held for a person to check.
- A table's guest sessions end when it turns `Needs Cleaning` / `Left Behind`, or its bill card is closed.
- For a tap in the scene: open `GET /nfc/demo/T3` in a browser (only while `NFC_DEMO` is not `0`).

## 6. Personas

`regular` (1 guest, simple order, auto-approved) · `family_nut_allergy` (3 guests, child seat, kunafa → allergy approval) ·
`wheelchair_guest` (2 guests, `wheelchair_accessible`) · `student_group` (5 guests, large order → approval over 15 JOD) ·
`tourist` (1 guest, orders in English). Full data: `data/judges_scenarios.json`.

## 7. Item codes for deliveries / orders

`mocha_m_hot`, `latte_m_hot`, `cappuccino_m_hot`, `americano_m_hot`, `iced_latte_m_iced`, `green_tea_m_hot`,
`turkish_coffee_std_hot`, `croissant_cheese_std_warm`, `kunafa_nabulsia_std_warm`, `halloumi_sandwich_std_warm`,
`club_sandwich_std_warm`, `cheesecake_std_cold`, `brownie_std_warm`, `water_still_std_cold` (full list: `GET /api/menu`).

## 8. Demo Mode

No Unity connected, or no `ack` within 4 s → the server plays the scenario itself (1.5 s delay, then 1.2 s apart),
marked `source: "demo"` on the panel. For `start_normal_day` the server simulates the whole day (arrivals, orders,
calls, bills, spills, forgotten items, deliveries) and the agent manages it. If Unity disconnects in the middle of a
day, the server continues the day in Demo Mode. The judges panel shows **Unity connected** (green) or **Demo mode** (amber).
