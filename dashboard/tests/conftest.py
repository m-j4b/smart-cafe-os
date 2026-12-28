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
os.environ["CAFE_ARDUINO_PORT"] = ""             # never open the real board: the live server may be using it
os.environ.setdefault("CAFE_SERVER_GUESTS", "1")  # tests run days without Unity: the server plays the guests
os.environ.setdefault("CAFE_AUTO_OPEN", "1")      # tests written when guest activity opened the day

# test_guest.py is a stand-alone script on its own copy of the app (run: python tests/test_guest.py).
# Under pytest it would share the app already imported by the other tests and fail for that reason only.
collect_ignore = ["test_guest.py"]
