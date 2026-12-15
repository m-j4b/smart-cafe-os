"""Tests never touch the real customer log or the sim calendar in data/."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="cafe_tests_")
os.environ.setdefault("CAFE_FOOTFALL_LOG", os.path.join(_tmp, "footfall.jsonl"))
os.environ.setdefault("CAFE_SIM_CALENDAR", os.path.join(_tmp, "sim_calendar.json"))
os.environ.setdefault("CAFE_STOCK_STATE", os.path.join(_tmp, "stock_state.json"))
os.environ.setdefault("CAFE_PAIRINGS", os.path.join(_tmp, "order_pairings.json"))
os.environ.setdefault("CAFE_LEDGER", os.path.join(_tmp, "ledger.json"))
os.environ.setdefault("CAFE_REPORTS_XLSX", os.path.join(_tmp, "reports.xlsx"))
os.environ.setdefault("CAFE_LEDGER_SEED", "0")
os.environ.setdefault("CAFE_CLOSED_START", "0")
os.environ.setdefault("CAFE_ALWAYS_ON", "0")
