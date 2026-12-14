"""The agent senses risks on its own: a long bar queue -> it moves a helper, without any instruction."""
import random

from backend import behavior
from backend.brain import GoalParser, Planner
from backend.shift_agent import load_config


def test_bar_rush_triggers_help_without_instructions():
    cfg = load_config()
    objs = GoalParser(cfg).parse("")                         # no instructions at all
    s = {"clock_min": 14 * 60, "tables": [], "alerts": [], "tasks": [], "stock": [], "low_codes": set(),
         "pending_po_items": set(), "pos": [], "recommend_off": {}, "offers": {}, "offers_today": 0,
         "camera_violations": 0, "stock_plan": [], "slow_items": ["mocha_chill_m_blended"],
         "kitchen": {"stations": {"bar": {"workers": 1, "queue_min": 14, "helpers": 0},
                                  "kitchen": {"workers": 1, "queue_min": 0, "helpers": 0}},
                     "open_orders": 8, "oldest_min": 20, "avg_wait_min": 18, "walkouts": 1, "chased": 3}}
    try:
        acts = Planner(cfg).plan(objs, s)
    except KeyError:
        acts = [a for o in objs if o.key in ("kitchen", "guest_experience")
                for a in getattr(Planner(cfg), "_" + o.key)(o, s)]
    tools = [(a.tool, a.args.get("type")) for a in acts]
    assert ("task_assign", "help_bar") in tools
    assert any(t == "flag_recommend_set" for t, _ in tools)            # slow items not suggested during the rush
    assert any(a.key.startswith("walkout:") for a in acts)              # a lost guest is reported with its cause


def test_people_differ():
    rng = random.Random(3)
    menu = {"tea": {"item_code": "tea", "consume_min": 8, "consume_max": 15, "category_en": "Tea & Hot Drinks",
                    "prep_min": 2, "prep_max": 3}}
    stays = [behavior.visit_after_served(rng, menu, [{"item_code": "tea", "qty": 1}], "regular", 1) for _ in range(50)]
    laptop = [behavior.visit_after_served(rng, menu, [{"item_code": "tea", "qty": 1}], "laptop_worker", 1) for _ in range(50)]
    assert max(stays) - min(stays) > 5                                   # not a fixed number
    assert sum(laptop) / 50 > 2 * sum(stays) / 50                        # a laptop worker stays much longer
