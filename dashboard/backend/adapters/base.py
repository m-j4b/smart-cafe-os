"""The only contract the API (and therefore the UI) depends on.

To go live, implement this interface on top of smart_cafe.db and the YOLO pipeline;
app.py and the frontend stay unchanged.
"""
from abc import ABC, abstractmethod

TABLE_STATES = ["Clean", "Occupied", "Needs Cleaning", "Spill Alert", "Left Behind"]
# Kitchen / pickup flow of an order. "new" = just placed; staff move it forward.
PREP_STATUSES = ["new", "preparing", "almost_ready", "ready", "picked_up"]


class DataAdapter(ABC):
    name = "base"

    @abstractmethod
    def get_menu(self) -> list: ...

    @abstractmethod
    def get_menu_schema(self) -> list: ...

    @abstractmethod
    def get_tables(self) -> list: ...

    @abstractmethod
    def get_table(self, table_id: str) -> dict: ...

    @abstractmethod
    def create_order(self, table_id: str, items: list, discount_pct: float = 0.0,
                     declared_allergies: list | None = None, guests: int | None = None,
                     note: str = "", source: str = "cashier", agent_summary: str = "") -> dict: ...

    @abstractmethod
    def get_orders(self, table_id: str | None = None, include_done: bool = False) -> list:
        """Orders for the cashier pickup screen, newest first."""

    @abstractmethod
    def get_order_public(self, order_id: str, token: str) -> dict:
        """One order for the guest who placed it (token from create_order). KeyError if no match."""

    @abstractmethod
    def set_prep_status(self, order_id: str, status: str) -> dict:
        """Move an order through PREP_STATUSES. ValueError if it is not approved yet."""

    @abstractmethod
    def set_table_state(self, table_id: str, state: str, by: str = "staff") -> dict: ...

    @abstractmethod
    def get_approvals(self, status: str | None = None) -> list: ...

    @abstractmethod
    def decide(self, approval_id: str, decision: str, note: str = "") -> dict: ...

    @abstractmethod
    def get_vision(self) -> dict: ...

    @abstractmethod
    def ingest_vision(self, payload: dict) -> dict: ...

    @abstractmethod
    def get_audit(self) -> list: ...

    # ---- simulation hooks (Judges panel / Unity). Optional: adapters that can't do them say so. ----
    def seat_guests(self, table_id: str, guests: int, needs: list | None = None, persona: str = "") -> dict:
        raise NotSupported("Seating guests from the simulation is not wired to this data source yet")

    def guests_left(self, table_id: str, by: str = "sim") -> dict:
        return self.set_table_state(table_id, "Needs Cleaning", by=by)

    def vision_set_table(self, table_id: str, state: str, guests: int, **evidence) -> bool:
        raise NotSupported("Camera table states are not wired to this data source yet")

    def record_entry(self, guests: int, wheelchair: bool = False, by: str = "camera") -> None:
        raise NotSupported("Door counts are not wired to this data source yet")

    def report_left_behind(self, table_id: str, obj: str, by: str = "sim") -> dict:
        raise NotSupported("Left-behind reports from the simulation are not wired to this data source yet")

    def restock(self, items: list, supplier: str = "", by: str = "sim") -> list:
        """items: [{"item_code", "qty"}]. Returns [{"item_code", "name_en", "old", "new", "stock_status"}]."""
        raise NotSupported("Deliveries are not wired to this data source yet")

    def get_counters(self) -> dict:
        """Visitor counters for the KPI strip: {"entrants", "arrivals", "started_at"} (None when unknown)."""
        return {"entrants": None, "arrivals": None, "started_at": None}

    def log_event(self, event: str, **details) -> None:
        raise NotSupported("This data source has no writable activity log yet")

    def edit_approval(self, approval_id: str, items: list, discount_pct: float | None = None, note: str = "") -> dict:
        """Manager edits a pending order before approving it. Returns the approval like get_approvals."""
        raise NotSupported("Editing pending orders is not wired to this data source yet")

    def start_new_day(self) -> None:
        """Opening time: today's sold/received counters start from the current stock."""

    def get_modifiers(self) -> list:
        """Modifiers sheet of the menu workbook (milk, syrups, extras)."""
        return []


class NotSupported(Exception):
    """Raised by adapters for features their data source doesn't provide yet."""
