# Unity hooks for agent-decided staff chores (14 Dec)

Same shape as the other `agent_action` messages (see unity_contract.md). All fields except `action` are optional.

```json
{"type":"agent_action","action":"mop_floor","area":"counter","staff_id":"H2","task_id":"TK-31","command_id":"cmd-..."}
```

| action | who (if no staff_id) | what the 3D staff does | camera in task_done |
|---|---|---|---|
| `wipe_tables` | least-busy hall staff | `table` given: wipes it. No table: wipes up to 3 free tables, cloth in circles | table_cam |
| `mop_floor` | least-busy hall staff | `area` = hall / counter / kitchen / entrance (or `table`): yellow wet-floor sign, mops 3 spots | table_cam / counter_cam / kitchen_cam / door_cam |
| `tidy_storage` | least-busy hall staff | walks through the kitchen to the storage room, moves 3 boxes between shelves | back_door_cam |
| `restock_bar` | least-busy hall staff | takes a milk crate from storage to the barista back bar | counter_cam |
| `prep_station` | K2 (cook) | mise en place at the kitchen prep table, then wipes it | kitchen_cam |
| `wipe_counter` | K1 (barista) | wipes the counter next to the coffee machines | barista_cam |

Unity sends back two events:
```json
{"type":"event","event":"task_started","payload":{"task_id":"TK-31","action":"mop_floor","staff_id":"H2"}}
{"type":"event","event":"task_done","payload":{"task_id":"TK-31","action":"mop_floor","staff_id":"H2","camera":"counter_cam"}}
```
Tasks queue behind the staff member's current work (orders and cleaning already in the queue go first).
New field on ServerMsg: `area`.

## Other Unity behaviour (no server change needed)
- K1 barista prepares drinks at the station: grinder, espresso, back bar for milk, back to the machine; when idle, wipes the counter or tidies the back bar.
- Clean table: dishes go on a tray, cloth wipe, dishes returned to the pass window.
- Spill: wet-floor sign, mop on the floor puddle, cloth on the table, tipped cup removed. Event names unchanged (`spill_cleaned`, `table_cleaned`).
- Some customer groups arrive by car: car drives in from the road, parks, the group walks along the sidewalk to the door, and walks back to the car when leaving. Events unchanged.
- City: cars drive both ways on the main road and pedestrians walk the sidewalks (outside the cafe only).
- Cameras: 14 now. New `Cam_Barista` alias `barista_cam` (index 14), `Cam_StorageDoor` alias `storage_door_cam` (index 13).
