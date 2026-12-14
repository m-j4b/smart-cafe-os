"""Agent decision log: every decision the café agent takes, kept across restarts.

One JSON line per decision in data/decision_log.jsonl:
    {"id", "ts", "source", "kind", "title", "table_id", "order_id", "tools": [{"tool", "ok", "note"}],
     "result", "risk": "low|medium|high", "model", "cost_usd", "clock"}

Sources: "claude" (the Claude order agent, with its real tool calls), "rules" (the approval rules
engine routing an order), "day" (the agent managing a normal day), "purchasing" (stock drafts).
"""
import json
import threading
from collections import deque
from datetime import datetime
from pathlib import Path

RISK_ORDER = {"low": 0, "medium": 1, "high": 2}


def _now():
    return datetime.now().isoformat(timespec="seconds")


def risk_from_triggers(triggers):
    kinds = {t.get("type") if isinstance(t, dict) else t for t in (triggers or [])}
    if "allergen" in kinds:
        return "high"
    if kinds:
        return "medium"
    return "low"


class DecisionLog:
    def __init__(self, path: Path, keep: int = 500):
        self.path = Path(path)
        self.items = deque(maxlen=keep)
        self.lock = threading.Lock()
        self.push = None              # set by the app: sends {"type": "agent_decision", ...} live
        self._seq = 0
        try:
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            self.items.append(json.loads(line))
                        except ValueError:
                            continue
            self._seq = len(self.items)
        except FileNotFoundError:
            pass

    def record(self, source, kind, title, tools=None, result="", risk="low", table_id=None, order_id=None,
               **extra):
        with self.lock:
            self._seq += 1
            d = {"id": f"D-{datetime.now():%m%d%H%M%S}-{self._seq}", "ts": _now(), "source": source, "kind": kind,
                 "title": str(title)[:200], "table_id": table_id, "order_id": order_id,
                 "tools": [{"tool": str(t.get("tool")), "ok": bool(t.get("ok", True)),
                            "note": str(t.get("note", ""))[:160]} for t in (tools or [])],
                 "result": str(result)[:300], "risk": risk if risk in RISK_ORDER else "low",
                 **{k: v for k, v in extra.items() if v is not None}}
            self.items.append(d)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(d, ensure_ascii=False, default=str) + "\n")
            except OSError:
                pass                      # the log must never break an order
        if self.push:
            try:
                self.push({"type": "agent_decision", **d})
            except Exception:
                pass
        return d

    def list(self, limit=100, source=None, risk=None):
        with self.lock:
            out = [d for d in reversed(self.items)
                   if (not source or d["source"] == source) and (not risk or d["risk"] == risk)]
        return out[:max(1, min(int(limit), 500))]

    # ---------- helpers for the two kinds of agent ----------
    def from_claude(self, res, text, origin="cashier"):
        """One Claude agent run (cashier box or a simulated guest): its tool calls and outcome."""
        sub = res.get("submitted") or {}
        order = sub.get("order") or {}
        tools = []
        for t in res.get("trace", []):
            note = ""
            if not t.get("ok"):
                note = str(t.get("output", ""))[:120]
            elif t.get("tool") == "submit_order":
                note = f"{order.get('order_id', '')} {sub.get('status', '')}"
            tools.append({"tool": t.get("tool"), "ok": t.get("ok", True), "note": note})
        if sub:
            pending = sub.get("status") == "pending_approval"
            result = f"{order.get('order_id')} · {order.get('total_jod', 0):.2f} JOD · " + (
                "waiting for manager" if pending else "auto-approved")
        else:
            result = "no order submitted"
        return self.record("claude", "order", f"«{str(text)[:120]}»", tools, result,
                           risk_from_triggers(sub.get("triggers")), order.get("table_id"), order.get("order_id"),
                           origin=origin, model=res.get("model"), cost_usd=res.get("estimated_cost_usd"))

    def on_audit(self, entry):
        """Rules-engine routing decisions, straight from the adapter's activity log (any thread)."""
        e = entry.get("event")
        if e == "ORDER_AUTO_APPROVED":
            self.record("rules", "approval", f"{entry.get('order_id')} auto-approved",
                        [{"tool": "rules.evaluate", "ok": True, "note": "no trigger"}],
                        "auto-approved, stock deducted", "low", entry.get("table_id"), entry.get("order_id"))
        elif e == "APPROVAL_REQUESTED":
            trig = entry.get("triggers") or []
            self.record("rules", "approval", f"{entry.get('order_id')} sent to the manager",
                        [{"tool": "rules.evaluate", "ok": True, "note": ", ".join(trig)}],
                        "waiting for human approval: " + ", ".join(trig), risk_from_triggers(trig),
                        entry.get("table_id"), entry.get("order_id"))
