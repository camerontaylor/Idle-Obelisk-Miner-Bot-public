"""Resolved targets for the engine tests (features/targets.py takes the dict
that features/target_queue.resolve makes from the list and the catalog)."""
from unittest import mock

from features import target_queue


def make_cfg(**over):
    cfg = {"name": "t", "label": "Test", "page": "workshop",
           "row_template": "workflows/targets/workshop_transmuter_bomb_multi_tpl.png",
           "row": "", "label_dy": 0, "costs": ["Beepboopium", "Radion-73", "Cranium"],
           "level": 1, "farm": True, "buy": True, "min_charges": 1200, "check_every_s": 300.0,
           "arm_floor": None, "farm_floor": None, "skip_unreached": False, "on_done": {},
           "export_max_age_s": 0.0, "needs": (), "take_turns": None}
    cfg.update(over)
    cfg.setdefault("final_level", cfg["level"])
    return cfg


def queue_patch(*cfgs):
    """The queue holds these resolved targets, in this order."""
    return mock.patch.object(target_queue, "queue", side_effect=lambda: list(cfgs))
