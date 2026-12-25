"""End-to-end checks of the guest flow (NFC session, orders, pager, loyalty card, staff cards).

    uv run --no-project --with-requirements requirements.txt --with httpx python tests/test_guest.py

Runs on a temporary copy of the dashboard, so the real data/ folder is never written.
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
tmp = Path(tempfile.mkdtemp()) / "dashboard"
shutil.copytree(Path(__file__).resolve().parents[1], tmp,
                ignore=shutil.ignore_patterns("__pycache__", ".venv", "loyalty.json", "nfc_secret.txt"))
# a record left by the old phone-number version: it must be erased on start-up
(tmp / "data" / "loyalty.json").write_text(json.dumps({"0790000000": {"name": "x", "points": 5}}), encoding="utf-8")
for var in ("NFC_DEMO", "STAFF_KEY", "NFC_PRESENCE_CHECK", "GOOGLE_REVIEW_URL", "LOYALTY_PATH", "PUBLIC_BASE_URL"):
    os.environ.pop(var, None)
os.environ["CAFE_ALWAYS_ON"] = "0"            # the day opening by itself mid-test would reset the table sessions
os.environ["CAFE_SERVER_GUESTS"] = "1"        # no Unity here: the server plays the guests
sys.path.insert(0, str(tmp))

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import app, data, loyalty, tags  # noqa: E402

failed = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, "" if cond else extra)
    if not cond:
        failed.append(name)


with TestClient(app, follow_redirects=False) as c:
    def tap(table, present=1):
        r = c.get(f"/nfc/demo/{table}?present={present}")
        return {"X-Table-Session": r.headers["location"].split("#s=")[1]}

    def stored():
        return (tmp / "data" / "loyalty.json").read_text(encoding="utf-8")

    def close(alert_id):
        c.post(f"/api/staff/alerts/{alert_id}/done", json={})

    check("old phone record erased", "0790000000" not in stored(), stored())
    for t in data.get_tables():
        data.guests_left(t["table_id"])
        data.set_table_state(t["table_id"], "Clean")
    T, U = [t["table_id"] for t in data.get_tables()][:2]
    item = [{"item_code": "latte_m_hot", "qty": 1}]

    # no session, no service
    check("order needs session", c.post("/api/qr/orders", json={"items": item}).status_code == 401)
    for url in ("/api/call_staff", "/bill/request"):
        check(url + " needs session", c.post(url, json={"table_id": T}).status_code == 401)
    check("tab needs session", c.get(f"/api/tab?table={T}").status_code == 401)
    check("card needs session", c.post("/api/loyalty/card", json={}).status_code == 401)
    check("real tag opens a session", "#s=" in c.get(f"/t/{tags.code(T)}").headers["location"])
    check("table id is not a code", c.get(f"/t/{T}").headers["location"] == "/order#bad")

    # copied link: nobody at the table -> held for staff
    far = tap(T, present=0)
    r = c.post("/api/qr/orders", headers=far, json={"items": item}).json()
    check("empty table order held", r["status"] == "pending_approval", r)
    pending = [a for a in c.get("/api/approvals?status=pending").json() if a["order_id"] == r["order"]["order_id"]]
    check("trigger empty_table", any(t["type"] == "empty_table" for t in pending[0]["triggers"]), pending)
    for _ in range(2):
        c.post("/api/qr/orders", headers=far, json={"items": item})
    check("4th pending refused", c.post("/api/qr/orders", headers=far, json={"items": item}).status_code == 429)

    h = tap(U)
    o = c.post("/api/qr/orders", headers=h, json={"items": item}).json()
    check("seated guest auto approved", o["status"] == "auto_approved", o)
    check("other table refused", c.post("/api/qr/orders", headers=h, json={"table_id": T, "items": item}).status_code == 403)

    # anonymous card (added after the order: still earns it)
    card = c.post("/api/loyalty/card", headers=h, json={}).json()
    check("card created", card["card_id"].startswith("c_") and card["points"] == 0, card)
    check("same visit, same card", c.post("/api/loyalty/card", headers=h, json={}).json()["card_id"] == card["card_id"])
    check("unknown card 404", c.post("/api/loyalty/card", headers=h, json={"card_id": "c_nope"}).status_code == 404)
    check("no personal fields stored", set(json.loads(stored())[card["card_id"]]) == {"points", "earned", "redeemed"})
    check("phone endpoint gone", c.post("/api/loyalty/join", headers=h, json={"phone": "1"}).status_code == 404)
    check("redeem too early", c.post("/api/loyalty/redeem", headers=h).status_code == 409)

    # pager + points
    oid = o["order"]["order_id"]
    check("buzz", c.post(f"/api/orders/{oid}/buzz").json()["buzz"] == 1)
    check("guest sees buzz", c.get(f"/api/qr/orders/{oid}?token={o['token']}").json()["buzz"] == 1)
    for s in ("preparing", "ready", "picked_up"):
        c.post(f"/api/orders/{oid}/prep", json={"status": s})
    info = c.get(f"/api/loyalty/cards/{card['card_id']}").json()
    check("points after pickup", info["points"] == int(o["order"]["total_jod"] * 10), info)
    check("card page", c.get(f"/card/{card['card_id']}").status_code == 200)
    check("card qr", c.get(f"/api/loyalty/cards/{card['card_id']}/qr.svg").headers["content-type"] == "image/svg+xml")
    again = tap(U)
    back = c.post("/api/loyalty/card", headers=again, json={"card_id": card["card_id"]}).json()
    check("card works on the next visit", back["points"] == info["points"], back)

    # reward: points leave only when staff confirm
    loyalty.cards[card["card_id"]]["points"] = 120
    a = c.post("/api/loyalty/redeem", headers=h).json()["alert"]
    check("staff see a short code only", a["card_code"] == card["code"] and card["card_id"] not in json.dumps(a), a)
    check("points kept until staff done", loyalty.cards[card["card_id"]]["points"] == 120)
    close(a["alert_id"])
    check("points spent", loyalty.cards[card["card_id"]]["points"] == 20)

    # review link + session end
    check("review unset", c.get("/api/session", headers=h).json()["review_url"] == "")
    os.environ["GOOGLE_REVIEW_URL"] = "https://g.page/r/x/review"
    check("review url", c.get("/api/session", headers=h).json()["review_url"].startswith("https://"))
    check("call ok", c.post("/api/call_staff", headers=h, json={"table_id": U, "reason": "water"}).status_code == 200)
    close(c.post("/api/bill/request", headers=h, json={"table_id": U}).json()["alert"]["alert_id"])
    check("session ends after bill", c.get("/api/session", headers=h).status_code == 401)
    h = tap(U, present=0)
    data.guests_left(U)
    check("session ends when guests leave", c.get("/api/session", headers=h).status_code == 401)

    # staff links + other pages
    check("tag list", len(c.get("/api/nfc/tags").json()["tags"]) == len(data.get_tables()))
    check("table qr", c.get(f"/api/qr/{T}.svg").status_code == 200)
    os.environ.update(NFC_DEMO="0", STAFF_KEY="k1")
    check("tags need key", c.get("/api/nfc/tags").status_code == 403)
    check("tags with key", c.get("/api/nfc/tags?key=k1").status_code == 200)
    check("demo tap off", c.get(f"/nfc/demo/{T}").status_code == 404)
    os.environ["NFC_DEMO"] = "1"
    for p in ("/", "/order", "/cashier", "/judges/classic", "/board", "/report", "/api/kpis", "/api/report/daily"):
        check("GET " + p, c.get(p).status_code == 200)
    check("judges day starts", c.post("/api/judges/day", json={"action": "start", "speed": 20}).status_code == 200)
    c.post("/api/judges/day", json={"action": "stop"})
    for s in c.get("/api/judges/state").json()["scenarios"]:
        check("scenario " + s["id"], c.post("/api/judges/scenario", json={"scenario": s["id"]}).status_code == 200)

shutil.rmtree(tmp.parent, ignore_errors=True)
print(f"{len(failed)} failed")
sys.exit(1 if failed else 0)
