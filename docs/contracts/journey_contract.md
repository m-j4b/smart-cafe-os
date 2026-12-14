# Unity hooks: guest journey ("جرّب بنفسك") + staff numbers (14 Dec)

All messages arrive on the existing `/ws/unity` socket. Field names are fixed; everything not listed is optional.

## 1. Guest journey (the dashboard user plays one guest)
```json
{"type":"journey","action":"start","journey_id":"J-3","persona":"couple","guests":2,"table":null,"command_id":"cmd-..."}
```
| action | extra fields | what Unity does |
|---|---|---|
| `start` | persona, guests | spawn the group (persona model) on the sidewalk / parking, NOT driven by the auto sim, wait |
| `view` | `mode`: `pov` or `cctv` | `pov`: Game view + VisionStreamer = a camera at the guest's head (first person). `cctv`: switch to the CCTV camera that currently sees the guest (nearest one that has them in frame), keep following as they move |
| `enter` | | walk to the door and inside (door_cam sees them) |
| `sit` | table | walk to that table and sit |
| `nfc` | table | phone-tap animation at the table tag (hand to table edge) |
| `leave` | table, `forget` (Arabic object name or null) | stand up, walk out (to the car if they came by car). If `forget`: leave a bag/phone model on the table |
The server also sends the usual messages for that table (`agent_action` deliver_order with staff_id, clean_table, collect_item, LED) so the staff serve the journey guest like any other.
Optional reply: `{"type":"event","event":"journey_step_done","payload":{"journey_id":"J-3","action":"sit"}}`.
Please also expose the POV camera as alias `journey_pov` in the hello camera list so the dashboard live view can show it.

## 2. Number above each staff member
Every 5 sim minutes:
```json
{"type":"staff_stats","clock":"14:35","staff":[{"id":"K1","label":"☕ 42","head":42},{"id":"H2","label":"🍽️ 14 · 🪑 8","head":14}]}
```
Show `label` as a small world-space billboard above the character with that staff id (C, H1-H3, K1, K2), always facing the active camera, readable in CCTV views, hidden in the YOLO dataset capture/ID pass.
K1 = drinks made, K2 = dishes made, H* = orders delivered · tables served, C = bills.

## 3. New fields on existing messages
- `agent_action` now often carries `staff_id` (the agent names who goes) and, for chores, `minutes`, `area`, `duty` (see agent_chores_contract.md mapping).
- `agent_action` `take_order` {table, staff_id, stay_min}: the waiter walks to the table and stays there `stay_min` sim minutes while the guests order (notepad / tablet pose), then goes back.
- `agent_action` `remake_order` {table, order_id, item_code}: barista remakes; then `deliver_order` with `remake:true`.
- `agent_action` `stop_duty` {staff_id}: drop the chore and go serve.
