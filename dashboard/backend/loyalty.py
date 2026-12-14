"""Anonymous loyalty cards. No personal data: a card is a random id and a points balance, nothing else.

The guest keeps the id (in the phone's browser and on the card page, /card/{id}); the server keeps the
balance in data/loyalty.json. Points are added when an order is handed over, and a reward is only taken
off after staff close the "reward" card.

Settings (environment): LOYALTY_POINTS_PER_JOD (10), LOYALTY_REWARD_POINTS (100), LOYALTY_PATH.
"""
import json
import os
import secrets
import threading
from pathlib import Path

FIELDS = ("points", "earned", "redeemed")


class Loyalty:
    def __init__(self, path: Path):
        self.path = Path(os.getenv("LOYALTY_PATH") or path)
        self.per_jod = float(os.getenv("LOYALTY_POINTS_PER_JOD", "10"))
        self.reward_at = int(os.getenv("LOYALTY_REWARD_POINTS", "100"))
        self.reward_ar = "مشروب مجاني"
        self._pending: dict[str, str] = {}     # order_id -> card id, until the order is handed over
        self._redeem: dict[str, str] = {}      # staff alert_id -> card id
        self._lock = threading.Lock()
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        # Only anonymous cards are kept: records from the old phone-number version are erased.
        self.cards = {k: {f: int(v.get(f, 0)) for f in FIELDS} for k, v in stored.items() if k.startswith("c_")}
        if self.cards != stored:
            self._save()

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cards, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def new_card(self):
        card_id = "c_" + secrets.token_urlsafe(16)
        with self._lock:
            self.cards[card_id] = dict.fromkeys(FIELDS, 0)
            self._save()
        return card_id

    @staticmethod
    def code(card_id):
        """Short code staff can compare with the guest's screen."""
        return card_id[-4:].upper()

    def public(self, card_id):
        c = self.cards.get(card_id)
        if not c:
            return None
        return {"card_id": card_id, "code": self.code(card_id), "points": c["points"],
                "reward_at": self.reward_at, "reward_ar": self.reward_ar, "can_redeem": c["points"] >= self.reward_at}

    def track(self, order_id, card_id):
        if card_id:
            self._pending[order_id] = card_id

    def settle(self, orders):
        """Adds points for tracked orders that were handed over. `orders` = adapter orders incl. done ones."""
        if not self._pending:
            return
        with self._lock:
            changed = False
            for o in orders:
                card_id = self._pending.get(o["order_id"])
                if not card_id:
                    continue
                if o["status"] == "rejected":
                    del self._pending[o["order_id"]]
                elif o["status"] == "approved" and o.get("prep_status") == "picked_up":
                    del self._pending[o["order_id"]]
                    pts = int(o["total_jod"] * self.per_jod)
                    self.cards[card_id]["points"] += pts
                    self.cards[card_id]["earned"] += pts
                    changed = True
            if changed:
                self._save()

    def request_reward(self, alert_id, card_id):
        self._redeem[alert_id] = card_id

    def on_alert_done(self, alert):
        with self._lock:
            c = self.cards.get(self._redeem.pop(alert["alert_id"], None))
            if c and c["points"] >= self.reward_at:
                c["points"] -= self.reward_at
                c["redeemed"] += 1
                self._save()
