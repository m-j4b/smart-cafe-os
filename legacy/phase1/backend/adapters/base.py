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
    def set_table_state(self, table_id: str, state: str) -> dict: ...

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


class NotSupported(Exception):
    """Raised by adapters for features their data source doesn't provide yet."""
