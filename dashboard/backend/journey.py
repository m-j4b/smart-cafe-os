"""'Try it yourself' as a guided guest journey: pick a character, walk in, sit, tap the table's NFC tag, order on the
real guest page, watch the pager, get the order, leave (maybe forgetting a bag), then watch what the agent does.

Every step goes through the same pipeline as a real guest (door camera event, seating, NFC session, order rules,
bar queue, agent tasks), so what you see is the real system, not a scripted animation.

    POST /api/journey/start            {persona}            -> journey J-n (starts a day at x1 if none is running)
    POST /api/journey/{id}/view        {mode: pov|cctv}     -> Unity: the character's eyes or the CCTV camera on them
    POST /api/journey/{id}/step        {step: enter|sit|nfc|leave, table?, forget?}
    GET  /api/journey/{id}                                  -> steps, table, order + pager/ETA, suggestions, agent feed
Unity messages: {"type":"journey","action":"start|enter|sit|nfc|leave|view", "journey_id", "persona", "table",
"mode", "forget"}; see unity_sim/journey_contract.md.
"""
import asyncio
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

STEPS = ["pick", "enter", "sit", "nfc", "order", "served", "leave", "after"]

# The 5 characters of the game-style picker. id = what Unity spawns; base = the café persona it behaves like.
JOURNEY_PERSONAS = [
    {"id": "regular", "base": "regular", "emoji": "🧑", "name_ar": "زبون عادي", "guests": 1, "needs": [],
     "description_ar": "جاي لحاله يشرب قهوة. بتشوف الرحلة العادية: باب، طاولة، NFC، طلب، بيجر.",
     "traits_ar": ["شخص واحد", "طلب سريع"], "img": "/static/img/persona_regular.png?v=2"},
    {"id": "blind", "base": "regular", "emoji": "🦯", "name_ar": "زبون كفيف", "guests": 1, "needs": ["visual_assist"],
     "description_ar": "ماشي بعصاه. كاميرا الباب بتلاحظه والوكيل بيبعت موظف يرافقه لطاولة قريبة ويقرأله المنيو.",
     "traits_ar": ["على رجليه", "بحتاج مرافقة"], "img": "/static/img/persona_blind.png?v=2"},
    {"id": "wheelchair", "base": "wheelchair_guest", "emoji": "♿", "name_ar": "زبونة على كرسي متحرك", "guests": 1,
     "needs": ["wheelchair_accessible"],
     "description_ar": "الوكيل بيحجزلها طاولة مهيأة للكرسي وبفتح الطريق، والموظف بيستقبلها عالباب.",
     "traits_ar": ["طاولة مهيأة", "استقبال عالباب"], "img": "/static/img/persona_wheelchair.png?v=2"},
    {"id": "family", "base": "family_nut_allergy", "emoji": "👨‍👩‍👦", "name_ar": "عائلة", "guests": 3,
     "needs": ["child_seat"],
     "description_ar": "أب وأم وطفل عنده حساسية مكسرات. النظام بنبّه على أي صنف فيه مكسرات وبجهز كرسي أطفال.",
     "traits_ar": ["3 أشخاص", "حساسية مكسرات", "كرسي أطفال"], "img": "/static/img/persona_family.png?v=2"},
    {"id": "group", "base": "student_group", "emoji": "👥", "name_ar": "قروب أصحاب", "guests": 5, "needs": [],
     "description_ar": "5 أصحاب بطلب كبير وإضافات من نفس جلسة الطاولة. بتشوف ضغط البار وكيف الوكيل بيوزّع الشغل.",
     "traits_ar": ["5 أشخاص", "طلب كبير"], "img": "/static/img/persona_group.png?v=2"},
]


class Start(BaseModel):
    persona: str = "regular"


class View(BaseModel):
    mode: str = "pov"


class Step(BaseModel):
    step: str
    table: str | None = None
    forget: str | None = None


journey_lamps = []          # set by app: [Lamps]


def make_journey_router(data, judges_router, pantry=None, recommend=None):
    r = APIRouter()
    J = {}
    day, hub = judges_router.day, judges_router.hub

    def get(jid):
        j = J.get(jid)
        if not j:
            raise HTTPException(404, "رحلة مش موجودة")
        return j

    def seat():
        j = J.get(day.journey_live or "")
        return j["table"] if j and j["step"] in ("sit", "nfc", "order", "served") else None
    day.journey_seat = seat

    async def unity(j, action, **kw):
        await hub.to_unity({"type": "journey", "action": action, "journey_id": j["id"], "persona": j["persona"]["id"],
                            "guests": j["persona"].get("guests", 1), "table": j.get("table"), "command_id": day.cmd_id, **kw})

    @r.get("/api/journey/personas")
    def personas():
        return {"personas": JOURNEY_PERSONAS}

    def persona_of(pid):
        jp = next((p for p in JOURNEY_PERSONAS if p["id"] == pid), None)
        if jp:
            base = judges_router.personas.get(jp["base"]) or {}
            return {**base, **{k: v for k, v in jp.items() if k != "base"}}
        return judges_router.personas.get(pid)

    @r.post("/api/journey/start")
    async def start(body: Start):
        persona = persona_of(body.persona)
        if not persona:
            raise HTTPException(404, "شخصية مش معروفة")
        if not day.running:
            await judges_router.day_action("start", 1, False, "journey")
        elif day.speed > 2:
            await judges_router.day_action("speed", 1, False, "journey")
        jid = f"J-{len(J) + 1}"
        j = {"id": jid, "persona": persona, "step": "pick", "table": None, "order_ids": [], "view": "pov",
             "started": datetime.now().isoformat(timespec="seconds"), "clock": day.status()["clock"], "forget": None}
        J[jid] = j
        day.journey_live = jid               # near real-time clock while the judge walks the guest through
        await unity(j, "start")
        return j

    @r.post("/api/journey/{jid}/view")
    async def view(jid: str, body: View):
        j = get(jid)
        j["view"] = "cctv" if body.mode == "cctv" else "pov"
        await unity(j, "view", mode=j["view"])
        return {"ok": True, "view": j["view"]}

    @r.post("/api/journey/{jid}/step")
    async def step(jid: str, body: Step):
        j = get(jid)
        p = j["persona"]
        guests = int(p.get("guests") or 1)
        if body.step == "enter":
            day.ev("customer_entered", None, guests=guests, persona=p["id"], camera="door_cam")
            j["step"] = "enter"
            await unity(j, "enter")
        elif body.step == "sit":
            table = (body.table or "").upper()
            t = next((t for t in data.get_tables() if t["table_id"] == table), None)
            if not t:
                raise HTTPException(404, "طاولة مش موجودة")
            if t.get("guests") or t["state"] != "Clean" or (table in day.parties and not day.parties[table].get("journey")):
                raise HTTPException(409, f"{table} مش فاضية، اختار طاولة ثانية")
            j["table"] = table
            day.parties[table] = {"persona": {**p, "journey": True}, "seated": day.clock, "order_id": None,
                                  "order_at": None, "leave_at": None, "bill_done": False, "own": False, "journey": True}
            day.ev("guest_seated", table, guests=guests, needs=p.get("needs", []), persona=p["id"], journey=True,
                   camera="table_cam")
            day.stats["groups"] += 1
            day.stats["guests"] += guests
            j["step"] = "sit"
            await unity(j, "sit")
            sh = getattr(judges_router, "shift", None)
            if sh is not None:
                sh.start()
                sh.wake("journey guest seated")
        elif body.step == "nfc":
            if not j["table"]:
                raise HTTPException(409, "اقعد على طاولة أول")
            j["step"] = "nfc"
            await unity(j, "nfc")
            return {**j, "order_url": f"/nfc/demo/{j['table']}"}
        elif body.step == "leave":
            if not j["table"]:
                raise HTTPException(409, "لسا ما قعدت")
            j["forget"] = body.forget
            await unity(j, "leave", forget=body.forget)
            table = j["table"]
            j["step"] = "after"                  # from here on the table is free to be emptied
            day.parties.pop(table, None)
            day.ev("guest_left", table, camera="table_cam")
            if body.forget:
                async def later():
                    await asyncio.sleep(1.5)
                    day.ev("item_left_behind", table, object=body.forget, conf=0.86, camera="table_cam")
                asyncio.ensure_future(later())
            j["left_at"] = datetime.now().isoformat(timespec="seconds")
            if day.journey_live == jid:
                day.journey_live = None
        else:
            raise HTTPException(400, "خطوة مش معروفة")
        return j

    @r.get("/api/journey/{jid}")
    def status(jid: str):
        j = get(jid)
        out = {**j, "clock": day.status()["clock"], "day_running": day.running}
        table = j.get("table")
        if table:
            orders = [o for o in data.get_orders(table, True) if o["created_at"] >= j["started"]]
            # the free water at seating is on the bill as an order, but the guest did not order it: it moves no step
            water = [o for o in orders if o.get("source") == "table_open"]
            orders = [o for o in orders if o.get("source") != "table_open"]
            out["water"] = (("served" if any(o["prep_status"] == "picked_up" for o in water) else "coming") if water else None)
            out["orders"] = [{"order_id": o["order_id"], "status": o["status"], "prep_status": o["prep_status"],
                              "pickup_no": o.get("pickup_no"), "eta_min": o.get("eta_min"), "source": o.get("source"),
                              "items": [{"name_ar": l["name_ar"] or l["name_en"], "qty": l["qty"], "item_code": l["item_code"]}
                                        for l in o["items"]], "total_jod": o["total_jod"], "steps": o.get("steps")}
                             for o in orders]
            served = [o for o in orders if o["prep_status"] == "picked_up"]
            if orders and j["step"] in ("nfc", "sit"):
                j["step"] = "order"
                if getattr(day, "loop", None) and day.loop.is_running():
                    asyncio.run_coroutine_threadsafe(unity(j, "order", order_id=orders[-1]["order_id"]), day.loop)
            if served and j["step"] == "order":
                j["step"] = "served"
            out["step"] = j["step"]
            codes = [l["item_code"] for o in orders for l in o["items"]]
            out["suggestions"] = recommend(codes, p_allergies(j)) if recommend and codes else []
            t = next((t for t in data.get_tables() if t["table_id"] == table), {})
            out["table_state"] = t.get("state")
            lamp = journey_lamps[0].lamp(table) if journey_lamps else None     # the same lamp Unity and the Arduino show
            out["led"] = {"hex": lamp["hex"], "ar": lamp["ar"], "pattern": lamp["pattern"], "state": lamp["state"]} if lamp else t.get("led")
            # what the café and the agent did about this table since the journey began
            feed = []
            for rx in list(hub.reactions)[:250]:
                if rx["ts"] < j["started"]:
                    break
                txt = " ".join([rx.get("title_ar") or ""] + list(rx.get("lines") or []))
                if rx.get("table") == table or f"{table}:" in txt or f" {table} " in f" {txt} " or f"{table})" in txt:
                    feed.append({"ts": rx["ts"][11:19], "clock": rx.get("clock"), "title": rx.get("title_ar"),
                                 "lines": (rx.get("lines") or [])[:3], "kind": rx.get("kind"), "source": rx.get("source")})
            out["feed"] = feed[:25]
            c = r.seating.for_table(table) if r.seating else None
            out["talk"] = c if c and c["ts"] >= j["started"] else None
        return out

    def attach_seating(sd):
        r.seating = sd

        def moved(old, new):                       # the waiter moved our guest: the journey follows
            for j in J.values():
                if j.get("table") == old and j["step"] != "after":
                    j["table"] = new
                    j.setdefault("moves", []).append({"from": old, "to": new})
        sd.on_move.append(moved)
    r.seating = None
    r.attach_seating = attach_seating

    def p_allergies(j):
        return j["persona"].get("allergies") or []

    return r
