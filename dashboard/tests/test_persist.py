"""History survives a restart on a wiped disk: files go to the database and come back on start."""
import importlib


def test_files_survive_a_wiped_disk(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.json"
    stock = tmp_path / "stock.json"
    monkeypatch.setenv("CAFE_LEDGER", str(ledger))
    monkeypatch.setenv("CAFE_STOCK_STATE", str(stock))
    monkeypatch.setenv("CAFE_REPORTS_DIR", str(tmp_path / "reports"))
    for k in ("CAFE_REPORTS_XLSX", "CAFE_FOOTFALL_LOG", "CAFE_SIM_CALENDAR", "CAFE_PAIRINGS", "CAFE_DECISION_LOG", "CAFE_LOYALTY"):
        monkeypatch.setenv(k, str(tmp_path / ("none_" + k)))      # only the files this test writes
    monkeypatch.setenv("CAFE_PERSIST_SQLITE", str(tmp_path / "db.sqlite"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from backend import persist
    persist = importlib.reload(persist)
    (tmp_path / "reports").mkdir()
    ledger.write_text('{"days": [1, 2, 3]}')
    stock.write_text('{"milk": 12}')
    (tmp_path / "reports" / "week_1.md").write_text("# week")
    assert persist.save_now() == 3
    assert persist.save_now() == 0                      # nothing changed: nothing uploaded
    ledger.write_text('{"days": [1, 2, 3, 4]}')
    assert persist.save_now() == 1

    # "restart on a fresh disk": every file gone, a new process
    for p in (ledger, stock, tmp_path / "reports" / "week_1.md"):
        p.unlink()
    persist = importlib.reload(persist)
    assert persist.restore() == 3
    assert ledger.read_text() == '{"days": [1, 2, 3, 4]}'
    assert stock.read_text() == '{"milk": 12}'
    assert (tmp_path / "reports" / "week_1.md").read_text() == "# week"
    assert persist.view()["enabled"]


def test_off_without_a_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("CAFE_PERSIST_SQLITE", raising=False)
    from backend import persist
    persist = importlib.reload(persist)
    assert persist.restore() == 0 and persist.save_now() == 0 and not persist.view()["enabled"]
