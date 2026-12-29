"""A table that stood empty for a long time must not turn "Needs Cleaning" the moment a guest sits down."""
from backend.table_vision import TableVision

ROI = [{"camera": "C", "tables": {"T1": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]}}]
GUEST = [{"name": "customer_adult", "conf": 0.9, "bbox": [0.4, 0.2, 0.6, 0.6]}]


def _run(tv, state, start, seconds, boxes):
    """One camera picture per second; returns the (second, change) list."""
    out = []
    for i in range(seconds):
        tv.update("C", boxes, ts=start + i)
        out += [(i, c[1], c[3]["reason"]) for c in tv.decide({"T1": state}, now=start + i)]
    return out


def _vision():
    tv = TableVision()
    tv.set_rois(ROI)
    return tv


def test_new_guest_does_not_make_an_empty_table_dirty():
    tv = _vision()
    assert _run(tv, "Clean", 1000, 60, []) == []                  # empty since the morning
    assert _run(tv, "Occupied", 1060, 5, []) == []                # seated; the cameras need a few seconds
    assert _run(tv, "Occupied", 1065, 30, GUEST) == []


def test_party_that_really_left_is_still_noticed():
    tv = _vision()
    _run(tv, "Occupied", 1000, 20, GUEST)
    left = _run(tv, "Occupied", 1020, 15, [])
    assert left and left[0][1:] == ("Needs Cleaning", "party_left") and left[0][0] <= 10
    tv = _vision()                                                # never seen at all: noticed too, only later
    never = _run(tv, "Occupied", 1000, 40, [])
    assert never and never[0][0] >= 20


def test_old_votes_do_not_seat_a_ghost():
    tv = _vision()
    _run(tv, "Occupied", 1000, 20, GUEST)
    assert _run(tv, "Clean", 1020, 10, []) == []                  # they left and it was cleaned at once
    seen = _run(tv, "Clean", 1040, 15, GUEST)
    assert seen and seen[0][1] == "Occupied"


def test_guests_hidden_from_the_cameras_stay():
    tv = _vision()
    clock = {"now": 1000, "guests": 1}
    tv.scene = lambda: {"T1": ("Occupied", clock["guests"], clock["now"])}      # the 3D café: one guest sits here
    _run(tv, "Occupied", 1000, 10, GUEST)
    for i in range(60):
        clock["now"] = 1010 + i
        assert _run(tv, "Occupied", 1010 + i, 1, []) == []
    clock["guests"] = 0                                                         # they left
    left = []
    for i in range(10):
        clock["now"] = 1070 + i
        left += _run(tv, "Occupied", 1070 + i, 1, [])
    assert left and left[0][1] == "Needs Cleaning"


def test_frozen_cameras_say_nothing():
    tv = _vision()
    _run(tv, "Occupied", 1000, 6, [])                             # the window closes right after they sat down
    assert [c for i in range(60) for c in tv.decide({"T1": "Occupied"}, now=1006 + i)] == []


def test_a_spill_the_scene_does_not_have_is_ignored():
    puddle = GUEST + [{"name": "spill", "conf": 0.8, "bbox": [0.4, 0.4, 0.6, 0.6]}]
    tv, scene = _vision(), {"state": "Occupied", "now": 1000}
    tv.scene = lambda: {"T1": (scene["state"], 1, scene["now"])}

    def run(start, seconds):
        out = []
        for i in range(seconds):
            scene["now"] = start + i
            out += _run(tv, "Occupied", start + i, 1, puddle)
        return out
    assert run(1000, 30) == []                                    # the camera alone is wrong
    scene["state"] = "Spill Alert"
    assert run(1030, 3)[0][1] == "Spill Alert"                    # a real one is still caught
    scene["state"] = "Occupied"
    assert run(1033, 20) == []                                    # cleaned: no second alert from old pictures
    tv = _vision()                                                # no 3D café connected: the camera decides alone
    assert _run(tv, "Occupied", 1000, 10, puddle)[0][1] == "Spill Alert"


def test_a_spill_stays_open_until_the_scene_has_it_cleaned():
    import asyncio
    import time
    from backend.spills import Spills

    class Day:
        clock, scene, later_calls, done = 600.0, {"T1": ("Spill Alert", 0, time.time())}, [], []

        def later(self, *a):
            self.later_calls.append(a)
    d = Day()
    sp = Spills(d)

    async def finish(s, by):
        d.done.append(s["id"])
    sp._finish = finish
    d.vision_live = lambda: False
    sp.items["SP-1"] = {"id": "SP-1", "table": "T1", "status": "handling", "staff": "H1", "handled_ts": time.time()}
    asyncio.run(sp._clean_done("SP-1"))
    assert not d.done and d.later_calls                              # still mopping in the 3D café
    d.scene["T1"] = ("Occupied", 2, time.time())
    asyncio.run(sp._clean_done("SP-1"))
    assert d.done == ["SP-1"]
    d.scene["T1"] = ("Spill Alert", 0, time.time())
    sp.items["SP-1"]["handled_ts"] -= 100                            # but it never waits forever
    asyncio.run(sp._clean_done("SP-1"))
    assert len(d.done) == 2
