# Live camera stream: Unity → dashboard (`/ws/vision`)

Unity (`VisionStreamer.cs`, on the `Cameras` object) connects as a **client** to
`ws://<server-ip>:8000/ws/vision`. It uses the same IP and port as `/ws/unity`, which you set in the Unity panel (**Server** field, then **Reconnect**).

## Unity → server
1. **hello** (text, sent once after connecting, and again whenever the server asks with `list_cameras`):
```json
{"type":"hello","role":"unity","cameras":[{"index":1,"camera":"Cam_Hall_Front","alias":"table_cam"}, ...],
 "active":"Cam_Hall_Front","active_alias":"table_cam","fps":12,"width":640,"height":480,"format":"binary_jpeg"}
```
2. **frames**: 12 per second, 640×480 JPEG, of the **active** camera only.
   - **Binary** WebSocket message = the raw JPEG bytes. This is the default.
   - If `sendAsJson` is ticked in the Inspector, frames are text instead: `{"type":"frame","camera","alias","seq","ts","width","height","jpeg_b64"}`.
   - Unity never queues frames. If the network is slow, it drops old frames and sends only the latest one.
3. **camera_changed** (text), sent when the active camera changes, either from the Unity buttons or from the dashboard:
```json
{"type":"camera_changed","camera":"Cam_Kitchen_West","alias":"kitchen_cam","index":7}
```

## Server/dashboard → Unity (text JSON on the same socket)
| message | effect |
|---|---|
| `{"type":"switch_camera","camera":"Cam_Kitchen_West"}` | switch the camera. `camera` can be the full name or the name without `Cam_` |
| `{"type":"switch_camera","alias":"kitchen_cam"}` | switch the camera by its alias |
| `{"type":"switch_camera","index":7}` | switch the camera by its number, 1..12, in the same order as the Unity buttons |
| `{"type":"set_fps","fps":12}` | set the frame rate, 1–30 |
| `{"type":"stop"}` / `{"type":"start"}` | pause or resume the stream |
| `{"type":"list_cameras"}` | Unity answers with `hello` |

`switch_camera` is also accepted on `/ws/unity`.

Cameras: `Hall_Front` (table_cam), `Hall_Back` (table_cam_2), `Hall_West` (table_cam_3), `Hall_East` (table_cam_4), `Entrance` (door_cam), `Cashier` (counter_cam), `Kitchen_West` (kitchen_cam), `Kitchen_East` (kitchen_cam_2), `Storage` (back_door_cam), `Outdoor` (terrace_cam), `Outdoor_Corner` (terrace_cam_2), `Parking` (parking_cam).

## Minimal FastAPI relay (for the backend, if `/ws/vision` doesn't exist yet)
The relay has two kinds of client. Unity is the producer. Browsers (`/ws/vision/view`) receive the frames and send `switch_camera`.
```python
from fastapi import WebSocket, WebSocketDisconnect
unity_vision = None; viewers = set(); last_hello = None

@app.websocket("/ws/vision")
async def ws_vision(ws: WebSocket):
    global unity_vision, last_hello
    await ws.accept(); unity_vision = ws
    try:
        while True:
            m = await ws.receive()
            if m.get("bytes") is not None:                      # JPEG frame -> every viewer
                for v in list(viewers):
                    try: await v.send_bytes(m["bytes"])
                    except Exception: viewers.discard(v)
            elif m.get("text"):                                 # hello / camera_changed -> viewers
                if '"hello"' in m["text"]: last_hello = m["text"]
                for v in list(viewers):
                    try: await v.send_text(m["text"])
                    except Exception: viewers.discard(v)
    except WebSocketDisconnect: pass
    finally:
        if unity_vision is ws: unity_vision = None

@app.websocket("/ws/vision/view")
async def ws_vision_view(ws: WebSocket):
    await ws.accept(); viewers.add(ws)
    if last_hello: await ws.send_text(last_hello)
    try:
        while True:
            cmd = await ws.receive_text()                       # e.g. {"type":"switch_camera","alias":"kitchen_cam"}
            if unity_vision: await unity_vision.send_text(cmd)
    except WebSocketDisconnect: viewers.discard(ws)
```
In the browser, show a binary frame with: `img.src = URL.createObjectURL(new Blob([ev.data], {type: "image/jpeg"}))`. Free the previous URL with `URL.revokeObjectURL`.

## Events on `/ws/unity` (already wired, contract v2)
| what happens in the scene | event Unity sends |
|---|---|
| guest sits | `guest_seated` |
| guest orders | `order_placed` |
| guest raises a hand | `call_staff` |
| guest asks for the bill | `bill_requested` |
| spill | `spill_detected` (then `spill_cleaned`) |
| forgotten / unattended bag | `item_left_behind` `{"object":"handbag"}` (then `item_stored`) |
| wheelchair guest at the door | `door_event` `{"wheelchair":true}` |
| supplier delivery | `vehicle_arriving`, `delivery_arrived`, `vehicle_left` |

Unity also sends these: `customer_entered`, `need_detected`, `guest_left`, `order_ready`, `table_cleaned`, `violation_scenario` (ground truth), `staff_uniform_fixed`.
