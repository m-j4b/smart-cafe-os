"""NFC table tags and guest table sessions.

Each table has one NFC tag (a printed QR with the same link is the fallback) holding
    <site>/t/<code>
where <code> is an HMAC of the table id, so it cannot be guessed from the table number. Opening the link
starts a short-lived session for that table; ordering, calling staff and asking for the bill all need it.

A plain NFC tag holds a fixed link, so a guest who saves the link can reopen it later. That is why the
order endpoint also asks the cameras whether anyone is at the table (see app.qr_order), and why a session
ends when the bill is settled or the guests leave.

Settings (environment):
    TABLE_TAG_SECRET   seed for the codes. Unset: one is created once in data/nfc_secret.txt.
                       Set it on hosts that wipe the disk, or the written tags stop working.
    SESSION_HOURS      session lifetime (default 3)
"""
import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

MAX_SESSIONS_PER_TABLE = 20
VIRTUAL_TABLE = "T15"             # test orders: not in the café, no simulated guest can take it


class TableTags:
    def __init__(self, secret_path: Path):
        secret = os.getenv("TABLE_TAG_SECRET", "").strip()
        if not secret:
            if not secret_path.exists():
                secret_path.parent.mkdir(parents=True, exist_ok=True)
                secret_path.write_text(secrets.token_urlsafe(32), encoding="utf-8")
            secret = secret_path.read_text(encoding="utf-8").strip()
        self._key = secret.encode()

    def code(self, table_id):
        mac = hmac.new(self._key, f"table:{table_id}".encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(mac[:12]).decode().rstrip("=")

    def resolve(self, code, table_ids):
        found = None
        for t in table_ids:
            if hmac.compare_digest(self.code(t).encode(), (code or "").encode()):
                found = t
        return found


class Sessions:
    """Kept in memory: a server restart asks guests to tap the tag again."""

    def __init__(self, hours=None):
        self.ttl = float(hours or os.getenv("SESSION_HOURS", "3")) * 3600
        self._by_token: dict[str, dict] = {}
        self._lock = threading.Lock()
        self.seat = lambda: None             # the table where the "try it yourself" guest sits now
        self.simulated = lambda: False       # a simulated day runs: its guests take and leave the real tables
        self.keep = lambda: set()            # tables whose session must stay (a judge's guest still sitting there)

    def create(self, table_id, via="nfc"):
        now = time.time()
        with self._lock:
            for k, s in list(self._by_token.items()):
                if s["expires"] <= now:
                    del self._by_token[k]
            mine = sorted((k for k, s in self._by_token.items() if s["table_id"] == table_id),
                          key=lambda k: self._by_token[k]["expires"])
            for k in mine[:max(0, len(mine) - MAX_SESSIONS_PER_TABLE + 1)]:
                del self._by_token[k]
            token = secrets.token_urlsafe(24)
            s = {"token": token, "table_id": table_id, "via": via, "expires": now + self.ttl,
                 "expires_at": datetime.fromtimestamp(now + self.ttl).isoformat(timespec="seconds"),
                 "card": None, "order_ids": []}
            self._by_token[token] = s
        return s

    def get(self, token):
        s = self._by_token.get(token or "")
        return s if s and s["expires"] > time.time() else None

    def target(self, table_id):
        """The table a tap opens. While the simulation runs, its guests come and go at T1-T14 and would end the
        session of a person ordering there: that person gets the virtual T15. In "try it yourself" the person
        really sits at a table, so every tap opens that one."""
        if table_id in self.keep():
            return table_id
        return self.seat() or (VIRTUAL_TABLE if self.simulated() else table_id)

    def move(self, old, new):
        """The waiter moved the guest: the open session goes with them."""
        with self._lock:
            for s in self._by_token.values():
                if s["table_id"] == old:
                    s["table_id"] = new
                    s.setdefault("was", []).append(old)

    def end_table(self, table_id):
        with self._lock:
            for k, s in list(self._by_token.items()):
                if s["table_id"] == table_id:
                    del self._by_token[k]

    def on_audit(self, e):
        """End sessions when the guests are gone. Runs inside the adapter lock: touches only this object."""
        if e.get("event") != "TABLE_STATE":
            return
        old, new = e.get("old"), e.get("new")
        left = new in ("Needs Cleaning", "Left Behind") or (
            new == "Clean" and old == "Occupied" and e.get("by") != "camera")
        if left and e.get("table_id") not in self.keep():
            self.end_table(e.get("table_id"))
