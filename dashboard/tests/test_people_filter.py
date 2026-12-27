from backend.live_vision import drop_furniture_people


def box(name, conf, bbox, model="people"):
    return {"cls": 0, "name": name, "ar": name, "model": model, "conf": conf, "bbox": bbox}


CHAIR = box("chair", 0.9, [0.10, 0.10, 0.20, 0.30], "tables")


def test_ghost_guest_on_an_empty_chair_is_dropped():
    assert drop_furniture_people([CHAIR, box("customer_elderly", 0.62, [0.10, 0.10, 0.20, 0.31])]) == [CHAIR]


def test_sure_guest_on_a_chair_and_standing_staff_stay():
    keep = [CHAIR, box("customer_elderly", 0.85, [0.10, 0.08, 0.20, 0.30]), box("staff_hall_1", 0.55, [0.6, 0.1, 0.7, 0.5])]
    assert drop_furniture_people(keep) == keep


def test_weak_person_goes_but_parts_and_objects_stay():
    glove, cup = box("gloves", 0.36, [0.3, 0.3, 0.32, 0.32]), box("cup", 0.36, [0.5, 0.5, 0.52, 0.53], "tables")
    assert drop_furniture_people([box("customer_regular", 0.4, [0.6, 0.6, 0.7, 0.9]), glove, cup]) == [glove, cup]


def test_filter_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("CAFE_PEOPLE_FILTER", "0")
    b = [CHAIR, box("customer_elderly", 0.36, [0.10, 0.10, 0.20, 0.30])]
    assert drop_furniture_people(b) == b
