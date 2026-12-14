"""Picks the data source. The API only ever talks to a DataAdapter."""
import json
import os
from pathlib import Path

from .base import DataAdapter, NotSupported, PREP_STATUSES, TABLE_STATES

DASHBOARD_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = DASHBOARD_DIR.parent
MOCK_PATH = Path(os.getenv("MOCK_DATA", DASHBOARD_DIR / "data" / "mock_data.json"))
# The real menu workbook ships inside the dashboard (data/); the repo-root copy is the fallback.
_MENU_LOCAL = DASHBOARD_DIR / "data" / "coffeehouse_menu_short.xlsx"
MENU_PATH = Path(os.getenv("MENU_XLSX", _MENU_LOCAL if _MENU_LOCAL.exists() else PROJECT_DIR / "coffeehouse_menu_short.xlsx"))
DB_PATH = Path(os.getenv("CAFE_DB", PROJECT_DIR / "smart_cafe.db"))


def get_adapter() -> DataAdapter:
    source = os.getenv("DATA_SOURCE", "mock").lower()
    if source == "sqlite":
        from .sqlite_adapter import SqliteAdapter
        with open(MOCK_PATH, encoding="utf-8") as f:
            led_map = json.load(f)["led_map"]
        return SqliteAdapter(DB_PATH, MENU_PATH, led_map)
    from .mock_adapter import MockAdapter
    return MockAdapter(MOCK_PATH, MENU_PATH)


__all__ = ["get_adapter", "DataAdapter", "NotSupported", "PREP_STATUSES", "TABLE_STATES"]
