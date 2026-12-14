from fastapi.testclient import TestClient
from backend.app import app


def test_shift_state_has_metrics_and_tools():
    c = TestClient(app)
    s = c.get("/api/shift/state").json()
    assert "metrics" in s and "tools" in s
    assert len(s["tools"]) >= 10
    assert all("used" in t for t in s["tools"])


def test_judges_redirects_to_unified_page():
    c = TestClient(app)
    r = c.get("/judges", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"].endswith("/#judge")
    assert c.get("/judges/classic").status_code == 200
    assert "agentconsole.js" in c.get("/").text
