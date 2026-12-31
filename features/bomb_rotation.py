# features/bomb_rotation.py - start the bomb rotation when a bomb it fires has filled up
"""Watcher `bomb_rotation_full` (owner 2026-12-31): a hit when Battery, Gem,
Cherry or D20 has FULL_COUNT charges or more, which starts
`bomb_basic_rotation_all` ahead of its timer. The counts come from the frame
loop's shared frame and show only while the bomb panel is open; with the panel
closed the workflow's timer is the only trigger.
"""

EVERY_S = 30.0
FULL_COUNT = 7000
BOMBS = ("battery", "gem", "cherry", "d20")   # what bomb_gem_chain fires on every pass


def detect(frame):
    """Watcher check: "gem 7012, cherry 7001" when any count is full, else None."""
    from features import floors, workflows
    if not floors._found(frame.gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"]:
        return None   # panel closed: no counts on the screen
    counts = {name: workflows._slot_count(frame.img, name) for name in BOMBS}
    full = [f"{name} {n}" for name, n in counts.items() if n is not None and n >= FULL_COUNT]
    return ", ".join(full) or None
