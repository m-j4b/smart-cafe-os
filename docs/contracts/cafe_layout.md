# Cafe v2 layout (meters)

Blender file: `F:\UserFiles\Desktop\Cafe_Agent\Blender\Cafe_v2.blend` (original `Cafe.blend` untouched; your unsaved edits are in `Cafe_backup_before_v2.blend`).
Exported: `F:\UserFiles\Desktop\Cafe_Unity_Sim\Cafe_Unity_Sim\Assets\Unity_Assets\Cafe_Environment.fbx`

Unity column = expected position after import (X = -Blender X, Y = 0 floor, Z = -Blender Y).
You don't need to type these: **Cafe > 2) Build Scene** snaps every marker and chair from the `MK_*` points inside the FBX.

## Areas (Blender X, Y)
- Hall: X 0..14, Y 0..13.5 (open roof). Main aisle X 6..8 (2.0 m). Cross aisles ~1.6-1.8 m.
- Counter: X 4..10, Y 11.6..12.3. Lowered accessible part X 4..5.4 (0.76 m high), rest 1.05 m.
- Kitchen: Y 13.5..16, door X 11..12.5 (1.5 m). Back door in west wall, Y 14..15.5 (1.5 m).
- Lost & Found cabinet: east wall, Y 10.4..11.6.
- Terrace: X 0..14, Y -4..0, 4 tables with umbrellas.
- Parking: X -8.7..-2.5, Y -4..1.5 (regular spot X -8.7..-6.2, accessible spot X -6.2..-3.7 + hatched aisle). Delivery lane X -2.5..0 up to the back door.

## Tables
| ID | Type | Blender (X, Y) | Unity (X, Z) | Seats |
|---|---|---|---|---|
| T1 | 2-person round | 1.90, 9.60 | -1.90, -9.60 | 2 |
| T2 | 4-person rect, wheelchair spot | 2.10, 6.30 | -2.10, -6.30 | 3 chairs + wheelchair |
| T3 | 2-person round | 4.75, 6.30 | -4.75, -6.30 | 2 |
| T4 | 4-person rect | 2.30, 12.30 | -2.30, -12.30 | 4 |
| T5 | 2-person round | 9.25, 6.30 | -9.25, -6.30 | 2 |
| T6 | 4-person rect, wheelchair spot | 11.90, 6.30 | -11.90, -6.30 | 3 chairs + wheelchair |
| T7 | 2-person round | 12.20, 9.60 | -12.20, -9.60 | 2 |
| T8 | group (2 tables joined) | 3.00, 2.40 | -3.00, -2.40 | 10 |
| T9 | group (2 tables joined) | 11.00, 2.40 | -11.00, -2.40 | 8 |
| T10 | terrace 2-person + umbrella | 2.00, -2.00 | -2.00, 2.00 | 2 |
| T11 | terrace 2-person + umbrella | 4.40, -2.00 | -4.40, 2.00 | 2 |
| T12 | terrace 2-person + umbrella | 9.60, -2.00 | -9.60, 2.00 | 2 |
| T13 | terrace 2-person + umbrella | 12.00, -2.00 | -12.00, 2.00 | 2 |

## Service points
| Marker | Blender (X, Y) | Unity (X, Z) |
|---|---|---|
| Door (entrance, 2.0 m wide) | 7.00, 0.40 | -7.00, -0.40 |
| Counter (staff side) | 7.00, 12.90 | -7.00, -12.90 |
| CounterGate (way around the counter) | 10.60, 12.60 | -10.60, -12.60 |
| Kitchen (delivery drop) | 7.00, 14.60 | -7.00, -14.60 |
| BackDoor | 0.50, 14.75 | -0.50, -14.75 |
| LostFound | 12.60, 11.00 | -12.60, -11.00 |
| AisleA (terrace end) / AisleB (counter end) | 7.00, -1.30 / 7.00, 10.80 | -7.00, 1.30 / -7.00, -10.80 |
| Lanes T / 0 / 1 / 2 / 3 (Y) | -1.30 / 0.70 / 4.35 / 8.10 / 10.80 | Z = 1.30 / -0.70 / -4.35 / -8.10 / -10.80 |

Table height 0.742 m. Original furniture: chair 0.48 x 0.62 x 1.03 m, rect table 1.82 x 0.76 m, round table 1.11 m.

## Update 13 Dec: bar machines, kitchen, storage room
Blender (X, Y) metres; Unity = (-X, 0, -Y).
- Bar (on high counter, top z 1.05): grinder X 8.42–8.68, espresso machine X 8.72–9.42, display fridge X 9.46–10.06 (Y ≈ 11.95). Original counter gear shrunk to X 5.45–8.35.
- Kitchen: back counter X 3.4–10.4 and 11.2–12.4; stoves X 4.5 / 6.0 / 7.5; sink X 9–10.2; oven (stacked) X 10.4–11.2; fridge X 12.4–13.6; prep table X 3.6–8.0, Y 13.6–14.2 (along partition). Free aisle Y 14.2–15.3.
- Storage room: X 0–3.2, Y 13.6–16. Shelves on north (Y 15.5–15.95) and south (Y 13.65–14.05) walls: milk cartons, coffee bags/sacks, raw-material boxes; delivery pallet at (2.1, 14.85).
  - Exterior storage door (delivery): west wall, centre (0, 14.75), 1.5 m wide (Y 14.0–15.5), 2.3 m high. Unity ≈ (0, 0, -14.75). Opens onto Delivery_Lane (X -2.5..-0.2).
  - Interior door to kitchen: east wall X 3.2, Y 14.3–15.3 (centre (3.2, 14.8)), Unity ≈ (-3.2, 0, -14.8).
- Markers: MK_StorageDoor (0, 14.75), MK_Storage (1.7, 14.85), MK_Kitchen moved to (1.7, 14.85) = courier drop point inside storage, MK_KitchenPrep (5.8, 14.6), MK_BackDoor unchanged (0.5, 14.75).

## FINAL layout (13 Dec, round 3) — supersedes table/parking/LostFound values above
Blender (X, Y) m → Unity (-X, 0, -Y).
| Item | Blender | Unity | Notes |
|---|---|---|---|
| Main door MK_Door | (7, 0.4) | (-7, 0, -0.4) | doorway X 6–8 |
| Counter MK_Counter | (7, 12.9) | (-7, 0, -12.9) | high X 5.4–10, low (accessible) X 4–5.4 |
| Counter gate | (10.6, 12.6) | (-10.6, 0, -12.6) | |
| Lost & Found | cabinet X 3.0–3.95, Y 11.7–12.35; MK (3.47, 11.0) | (-3.47, 0, -11.0) | wood, against left end of low counter |
| Storage outer door MK_StorageDoor | (0, 14.75) | (0, 0, -14.75) | 1.5 m wide |
| Courier drop MK_Kitchen | (1.7, 14.85) | (-1.7, 0, -14.85) | inside storage |
Tables (rows, centre aisle X 6–8):
- Row 1 Y 2.4: T8 group 10 seats (3.0, 2.4); T9 group 8 seats (11.0, 2.4) + wheelchair W (13.25, 2.4)
- Row 2 Y 5.9: T2 rect acc (1.7) W (2.15, 6.68); T3 round (4.5); T5 round (9.5); T6 rect acc (12.3) W (12.75, 6.68)
- Row 3 Y 9.3: T1 round (1.7); T4 rect acc (4.5) W (4.95, 10.08); T14 rect acc (9.5) W (9.95, 10.08); T7 round (12.3)
- Terrace: T10 (2,-2), T11 (4.4,-2), T12 (9.6,-2), T13 (12,-2)
- Wheelchair slots are marked with blue floor squares (FloorW_*). Lanes: MK_Lane_1 Y 4.15, MK_Lane_2 Y 7.6.
Parking: 5 bays (X -16.2..-2.5, Y -4..1.5): regular 1–4 at X -16.2..-6.2 (2.5 m each), accessible bay X -6.2..-3.7 + hatched aisle X -3.6..-2.6, right next to Delivery_Lane (X -2.5..-0.2) and the entrance.
Decor: 6 wall paintings (west/east walls at Y 4.15, 7.6, 11.0), 8 plants. Kitchen: sink basin + 2 taps, dish shelves with plates X 8.7–11.2, double-door fridge X 12.4–13.6, stainless prep table X 3.6–8.0. No lights/cameras in the FBX.

## Update round 4 (13 Dec): only 2 wheelchair slots
- Rect tables T2, T4, T6, T14 back to 4 chairs (new MK_T#_S4); their W slots removed.
- Wheelchair slots now: MK_T9_W1 (8.8, 2.4) → Unity (-8.8, 0, -2.4), west end of group table T9, nearest the main door; MK_T3_W1 (4.5, 6.9) → Unity (-4.5, 0, -6.9), round table T3 in the middle row. Blue floor squares only at these two.

## Round 5 (13 Dec): roof, glazing, doors, 7 CCTV cameras, ceiling lights
- Roof slab z 3.0–3.25 over X -0.25..14.25, Y -0.25..16.25 (ceiling panel underside z 2.98). 14 point lights at z 2.85 (9 hall grid X 2.5/7/11.5 × Y 2.4/6.4/10.4, counter (7,12.6), kitchen X 5/8.5/12 Y 14.8, storage (1.6,14.8)) with emissive ceiling panels.
- Front glass panes between pillars (z 1.0–2.6). Main door: automatic sliding glass door, leaves shown open (X 5.05–6.05 and 7.95–8.95). Kitchen swing door open into kitchen (hinge X 12.5). Storage inner door (hinge Y 14.3), delivery back door (west wall, Y 14–15.5) with handle + vision panel.
| Camera | Blender pos | Blender rot (deg) | Unity pos | Unity pitch/yaw | vFOV |
|---|---|---|---|---|---|
| Cam_Hall | (0.3,0.3,2.8) | (75.1,0,-43.1) | (-0.3,2.8,-0.3) | 14.9 / -136.9 | 56 |
| Cam_Entrance | (8.6,3.0,2.8) | (60.8,0,151.9) | (-8.6,2.8,-3.0) | ~29 / ~28 | 53 |
| Cam_Cashier | (7,13.25,2.8) | (43.4,0,180) | (-7,2.8,-13.25) | 46.6 / 0 | 49 |
| Cam_Kitchen | (3.45,13.8,2.8) | (73.4,0,-78) | (-3.45,2.8,-13.8) | 16.6 / -102 | 56 |
| Cam_Storage | (3.0,13.75,2.8) | (56.5,0,67.7) | (-3.0,2.8,-13.75) | 33.5 / 112.3 | 63 |
| Cam_Outdoor | (7,-5.6,4.2) pole | (43.6,0,0) | (-7,4.2,5.6) | 46.4 / -180 | 53 |
| Cam_Parking | (-1.6,-5.6,5.0) pole | (61.3,0,59.8) | (1.6,5.0,5.6) | 28.7 / 120.2 | 53 |
Build Scene copies these FBX camera transforms into CafeSim/Cameras (fallback: same values via Blender->Unity mapping) and normalizes the FBX point lights (range 6.5, intensity 1.1).

## Round 6 (13 Dec): cameras re-aimed for CV coverage (supersedes round-5 camera table)
| Camera | Blender pos | Blender rot (deg) | Unity pos | Unity pitch/yaw | vFOV (Unity) |
|---|---|---|---|---|---|
| Cam_Hall | (0.3,0.3,2.85) | (63.8,0,-45) | (-0.3,2.85,-0.3) | 26.2 / -135 | 67.7 |
| Cam_Hall_2 | (13.7,11.0,2.85) | (60.8,0,131.8) | (-13.7,2.85,-11.0) | 29.2 / 48.2 | 67.7 |
| Cam_Entrance | (8.6,3.0,2.8) | (60.8,0,151.9) | (-8.6,2.8,-3.0) | 29.2 / 28.1 | 52.7 |
| Cam_Cashier | (7,13.25,2.8) | (43.4,0,180) | (-7,2.8,-13.25) | 46.6 / 0 | 49.2 |
| Cam_Kitchen | (8.4,13.68,2.85) | (37,0,0) | (-8.4,2.85,-13.68) | 53 / 180 | 94.4 |
| Cam_Storage | (3.1,14.8,2.85) | (43.5,0,90) | (-3.1,2.85,-14.8) | 46.5 / 90 | 82.9 |
| Cam_Outdoor | (7,-5.5,2.15) pole, under umbrellas | (72.7,0,0) | (-7,2.15,5.5) | 17.3 / 180 | 82.9 |
| Cam_Parking | (-1.6,-5.6,5.0) pole | (61.3,0,59.8) | (1.6,5.0,5.6) | 28.7 / 120.2 | 52.7 |
Kitchen door leaf now swings to the hall side (X 12.47, Y 11.95–13.38). Preview: unity_sim/cameras_preview.png.

## Round 7 (13 Dec): 12 cameras (supersedes round 6). Blender pos → look target; Unity pos; pitch/yaw; Unity vFOV
- Cam_Hall_Front (7,0.3,2.85)→(7,4.9,0); Unity (-7,2.85,-0.3); 31.8/180; 72.5
- Cam_Hall_Back (7.6,11.3,2.85)→(7.3,6.9,0); Unity (-7.6,2.85,-11.3); 32.9/3.9; 72.5
- Cam_Hall_West (0.25,6.2,2.85)→(3.9,6.2,0); Unity (-0.25,2.85,-6.2); 38/-90; 72.5
- Cam_Hall_East (13.75,6.2,2.85)→(10.1,6.2,0); Unity (-13.75,2.85,-6.2); 38/90; 72.5
- Cam_Entrance (8.6,3,2.8)→(7,0,0.9); Unity (-8.6,2.8,-3); 29.2/28.1; 52.7
- Cam_Cashier (7,13.25,2.8)→(7,10.6,0); Unity (-7,2.8,-13.25); 46.6/0; 49.2
- Cam_Kitchen_West (3.4,14.8,2.85)→(8.6,14.8,0); Unity (-3.4,2.85,-14.8); 28.7/-90; 77.6
- Cam_Kitchen_East (13.85,14.8,2.85)→(8.6,14.8,0); Unity (-13.85,2.85,-14.8); 28.5/90; 77.6
- Cam_Storage (3.1,14.8,2.85)→(0.4,14.8,0); Unity (-3.1,2.85,-14.8); 46.5/90; 82.9
- Cam_Outdoor (7,-5.5,2.15) pole→(7,-1.8,1.0); Unity (-7,2.15,5.5); 17.3/180; 82.9
- Cam_Outdoor_Corner (14.6,-0.6,2.2) building corner→(5,-3.3,0.4); Unity (-14.6,2.2,0.6); 10.2/74.3; 63.1
- Cam_Parking (-1.6,-5.6,5.0) pole→(-9.5,-1,0); Unity (1.6,5,5.6); 28.7/120.2; 52.7
YOLO camera_alias: table_cam..table_cam_4 (Front/Back/West/East), door_cam, counter_cam, kitchen_cam(_2), back_door_cam, terrace_cam(_2), parking_cam.

## Round 8 (14 Dec): pass window, barista beside cashier, city, camera 13
Scripts: `Cafe_Agent\Blender\city_pass_barista.py` (re-runnable) and `export_cafe_fbx.py`. Backup: `Cafe_v2_backup_before_city.blend`; old FBX and scripts in `Blender\_backup_unity_14dec`.
- Pass window (American style) in the kitchen wall: X 9.5-10.85, sill z 1.0, top z 2.1; steel shelf Y 13.1-13.9 at z 1.0-1.05, heat lamp, ticket rail, "PICK-UP" / "FOOD PASS" signs. Wall_Kitchen_A is now A1 + PassSill + PassHead + A2.
- Flow: K2 cook (kitchen) puts food on the pass from inside the kitchen (MK_PassKitchen 10.17, 14.15), no door trip. K1 barista beside the cashier makes drinks and puts them on the pass from the counter side (MK_PassBar 9.7, 12.8). Hall staff walk in through the counter gate (10.6, 12.6) and pick up behind the counter at MK_PassHall (10.3, 12.85), black mat + yellow line on floor.
- Barista station: MK_Barista (8.95, 12.75), next to cashier MK_Counter (7, 12.9). Front counter keeps grinder + espresso (+ steam wand, pitcher); new back bar X 7.8-9.45, Y 13.05-13.4 (milk fridge, blender, cup stacks, syrups, knock box), "COFFEE BAR" sign. Original chairs/tables/Atlas gear untouched.
- City (collection City, light low-poly boxes): main road Y -14..-6.2 with crosswalk at X 5-9, far sidewalk Y -17..-14, back alley Y 16.4-21, east street X 17.5-22, ~22 buildings with shop fronts, awnings and signs, trees, street lamps, bus stop, traffic lights, 8 parked cars (Vehicles.blend), bins by the delivery door. No static people (so YOLO does not count them).
- Camera 13 Cam_StorageDoor: pole at (-3.4, 11.6, 3.2) looking at (-0.4, 14.6, 0.9), vFOV 68, sees the delivery door and lane. Unity (3.4, 3.2, -11.6). Alias storage_door_cam (CameraRig.Alias). Dashboard index 13.
## Round 9 (14 Dec): real display, barista camera, living city
Script: `Blender\round2_display_baristacam.py` (run after city_pass_barista.py). Good copy: `Cafe_v2_GOOD_round2.blend`.
- Display case X 9.46-10.06, Y 11.65-12.25: wood base, steel frame/top, thin glass panes, LED strip, glass shelf at z 1.475. 12 real menu models from Menu_Unified.blend (cheesecake, chocolate cake, red velvet, tiramisu, kunafa, brownie, donut, cheese croissant, zaatar croissant, chocolate muffin, cupcakes, cookie) + price tags. Old bottles/cylinder cakes removed.
- PICK-UP / FOOD PASS signs smaller, dark text on a wood board (not glowing).
- Camera 14 Cam_Barista: hall ceiling (8.7, 10.3, 2.85) -> (8.8, 12.9, 1.0), vFOV 60, alias barista_cam.
- Unity: CityLife.cs (traffic both lanes Y -8.3 east / -11.9 west, pedestrians on sidewalks Y -4.75 and -15), customers by car (park, walk sidewalk -> door, back to car), CafeSim.Life.cs (barista routine, chores, tray/cloth/mop). Chore actions: agent_chores_contract.md.

## Round 10 (14 Dec): guest journey, staff numbers, table lamps + NFC
- Blender (table_lamp_nfc.py, re-runnable): every table has `Lamp_T<n>` (brass base + `Lamp_T<n>_Glow` globe at table centre) and `NFC_Sign_T<n>` (small black tent card with NFC mark, 15 cm from the lamp). Exported to Cafe_Environment.fbx. Backup: Cafe_v2_backup_before_lamps.blend, good copy Cafe_v2_GOOD_round3.blend.
- Unity lamp: `Lamp_T<n>_Glow` gets an emissive material + point light (0.6 m). Follows `table_lamp` / `table_lamps` (rgb or hex, pattern solid | blink 1 Hz | fast 3 Hz | pulse). Old `led_set` ignored once a lamp message arrives. Without server: colour from table state. Old floating LED sphere removed.
- Journey (`type:"journey"`): start (car to a free bay or sidewalk, waits), view pov|cctv, enter, sit, nfc (phone tap on the NFC sign), leave (+forget phone/keys/bag). Steps run in order; reply event `journey_step_done`. Extra events: `nfc_tap`, guest_seated/guest_left/item_left_behind carry `journey_id`. POV camera `Cam_JourneyPOV`, alias `journey_pov`, last in the hello list; not used for YOLO analysis/dataset.
- Staff numbers (`type:"staff_stats"`): label above each staff (emoji turned into words: Drinks/Orders/Tables/Bills/Dishes), faces every camera, size grows with distance, hidden while the YOLO dataset runs.
- agent_action: staff_id respected for deliver/clean/collect/answer_call/bring_bill/take_order; take_order {stay_min}; remake_order {item_code} then deliver_order remake:true (wrong item goes back to the pass, event wrong_item_returned); stop_duty {staff_id} (event task_stopped); chores accept `duty` and `minutes` (repeat until time is up).
- Event `occupancy` every 20 s: seated_customers, tables_occupied, customers_walking, pedestrians_outside (customer = seated at a table).
- Cameras 13/14: CameraRig adds them at runtime from the FBX if the saved scene is old. Permanent fix: Cafe > 2) Build Scene then Ctrl+S.

## Round 11 (14 Dec, after the user's test)
- Gloves: GloveFix.cs binds every glove vertex 100% to arm_L/arm_R at spawn (no stretched blue strips). The mop stick is now aluminium grey, stretches exactly to the hand, and the mop head stays within 0.75 m of the feet.
- Staff areas: kitchen + storage chores (prep_station, tidy_storage, mop kitchen, restock_bar) go to K2 only. restock_bar: K2 puts the crate on the pass and K1 takes it to the back bar. wipe_counter goes to K1. Hall chores go to H1-H3 only. A staff_id from the wrong area is reassigned. Hall staff and the cashier take their break outside on the terrace corner, not in the kitchen.
- Walking: inside and outside (terrace) are connected only through the door. Each hall waiter has a slot at the pass (H1 / H2 / H3, 0.5 m apart).
- Lamps: off when the cafe is closed and the table is empty. If the server says "dirty" but the table is empty and clean, Unity shows green and sends table_cleaned (reason state_sync). At end of day, empty tables are cleared and table_cleaned is sent (reason closing).
- Staff numbers: floating text is off (StaffLabel.Enabled = false). Counters come from YOLO on the dashboard.
- Journey personas: regular / blind (on foot, white cane model) / wheelchair / family (man, woman, child) / group (5). Persona renders: personas/persona_*.png (render_personas.py on Charecters.blend).
