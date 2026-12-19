# app_state.py - Mutable runtime state shared between modules
"""
Runtime state for the Idle Obelisk Miner Bot.
bot_app.py initializes values at startup.
"""
import threading
import time

# ========= Config reference (set by bot_app.py) =========
cfg = None

# ========= In-game action lock =========
# Acquired by any feature that is about to perform real ingame interaction
# (taps, scrolls). Pure detection / screenshotting does NOT need the lock.
# Features should prefer non-blocking acquire and reschedule themselves if
# the lock is held by another feature.
class ActionLock:
    """threading.Lock with an acquire-side hook (coordinator 2026-12-12, PR
    #11: "unpause prior to another workflow getting the lock"). Same API as
    threading.Lock: acquire(blocking=True, timeout=-1), release(), locked(),
    `with`. After a successful acquire the hook (set by features/floors.py)
    runs in the acquiring thread, before the caller's own body: it puts back
    what the inverted transmute hold paused. It costs a flag check when
    nothing is held, never raises into the caller, does not re-enter itself,
    and is skipped inside `action_lock_hook_suppressed()` (the hold's own lock
    takes)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._hook = None
        self._release_hook = None
        self._holder = None             # (thread, monotonic acquire time) while held

    def set_acquire_hook(self, fn):
        self._hook = fn

    def set_release_hook(self, fn):
        """Runs in the releasing thread right after the release (the lock is
        free again; the hook must not tap). Same guards as the acquire hook."""
        self._release_hook = fn

    def acquire(self, blocking=True, timeout=-1):
        ok = self._lock.acquire(blocking, timeout)
        if ok:
            self._holder = (threading.current_thread(), time.monotonic())
            _run_acquire_hook(self._hook)
        return ok

    def release(self):
        self._holder = None
        self._lock.release()
        _run_acquire_hook(self._release_hook)

    def holder(self):
        """(thread, monotonic time it took the lock) while held, else None
        (core/hang_watch reports a holder that keeps it too long)."""
        return self._holder if self._lock.locked() else None

    def locked(self):
        return self._lock.locked()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
        return False


_hook_local = threading.local()


def _run_acquire_hook(hook):
    if hook is None or getattr(_hook_local, "depth", 0):
        return
    _hook_local.depth = 1
    try:
        hook()
    except Exception:
        pass
    finally:
        _hook_local.depth = 0


class action_lock_hook_suppressed:
    """`with action_lock_hook_suppressed(): lock.acquire(...)`: this thread's
    acquires skip the acquire hook (the inverted hold's own setup and
    restore). Works with any lock object (tests patch a plain Lock)."""

    def __enter__(self):
        self._before = getattr(_hook_local, "depth", 0)
        _hook_local.depth = 1
        return self

    def __exit__(self, *exc):
        _hook_local.depth = self._before
        return False


class acquiring_for:
    """`with acquiring_for(slug): lock.acquire(...)`: names the workflow this
    thread takes the lock for, so the acquire hook can tell the inverted
    hold's own auto-fire check (floor_manager) from any other workflow."""

    def __init__(self, slug):
        self.slug = slug

    def __enter__(self):
        self._before = getattr(_hook_local, "slug", None)
        _hook_local.slug = self.slug
        return self

    def __exit__(self, *exc):
        _hook_local.slug = self._before
        return False


def acquiring_slug():
    """The workflow this thread is taking the action lock for, or None."""
    return getattr(_hook_local, "slug", None)


ingame_action_lock = ActionLock()

# ========= Game State =========
game_running = False
gem_collected = 0
gem_cooldown_until = 0.0
# Phase 4c: the arbiter's one mine_holds decision field (design 7.5).
# None = no answer yet; the worker then never holds.
mine_holds_allowed = None
# The exact floor the last floor check published with the permission; the
# worker denies a hold when the floor moved before the next check.
mine_holds_floor = None

# ========= Workflows =========
# Short-lived metadata lock; never held over game actions or waits.
workflows_lock = threading.RLock()
workflows_reload_status = "idle"  # idle | pending | applied | error
workflows_reload_error = ""
# Master switch for the workflow scheduler ("Auto WF" button).
workflows_master_enabled = False
# "Pause after current" (WebUI): no feature takes the action lock for new
# work while set; whatever holds it finishes. Runtime only, not persisted.
automation_paused = False
automation_paused_since = 0.0     # unix ts the pause began (features/auto_resume)
# Phase 4a shadow: the activity claims' memory (a contract hold that outlives
# its trigger). Read only by features/policy/activities.py; no live path uses
# it, so the shadow cannot change a decision.
policy_claims = {}
# Phase 4b: the floor actuator publishes the claim it applied. The floor Auto
# guard reads `floor_claim_hold` instead of the legacy star/contract/target
# flags; the dashboard may show `floor_claim` as a read-only view.
floor_claim = None
floor_claim_activity = ""
floor_claim_hold = False
floor_claim_published = False      # the actuator published a claim (or none) since the start
# Per-WF runtime state, populated dynamically by features/workflows.py.
# Keyed by WF slug. Each entry:
#   {"enabled": bool, "next_due_ts": float, "last_run_ts": float,
#    "run_count": int, "last_status": str}
workflows = {}
# Slug of the workflow currently executing a step (None if idle).
workflows_running = None
# The workflow that holds ingame_action_lock now (features/workflows.py), None
# otherwise. Since the lock is taken at a run's first input (owner 2026-12-13),
# workflows_running alone no longer says who holds the lock.
workflow_lock_holder = None
# Auto workflows whose last attempt found the action lock busy:
# slug -> time of that attempt. Long lock holders (Smart Craft) pause for them.
workflows_waiting = {}
workflows_waiting_since = {}   # slug -> first busy attempt of the current wait (Smart Craft yield policy)
# Urgent triggered runs (trigger queue) that wait: Smart Craft yields for them
# at once, like SMART_CRAFT_YIELD_PRIORITY. Replaced as a whole (frozenset).
workflows_waiting_urgent = frozenset()

# ========= Feature flags =========
gem_statistics_enabled = True
screenshot_visible = True

# ========= Freebies feature =========
freebies_enabled = True
freebies_claimed_count = 0           # claim taps sent without an ADB error
freebies_diamonds_total = 0          # estimated diamonds, not measured in-game
freebies_last_claim_ts = 0.0
freebies_next_check_ts = 0.0
freebies_gauge_full_count = 0        # full-gauge episodes seen by the watcher (trigger too high?)

# ========= Detect Level feature =========
detect_level_enabled = True
current_level = None                 # int 1..999 or None if unknown / disabled
current_level_ts = 0.0               # unix ts of last successful scan
detect_level_next_check_ts = 0.0
detect_level_digits_loaded = 0       # count of digit_*_tpl.png templates discovered
detect_level_last_error = ""         # last failure reason (for UI tooltip)

# ========= Currency panel (features/currency_panel.py) =========
# The mine HUD's "Currencies" panel (cart button): the dataset of the last
# scan, {tab: rows} ("chests", "ores_w1", "ores_w2", "stars"; see the module).
currency_panel = None                # dict or None until the first successful scan
currency_panel_ts = 0.0              # unix ts of the last successful scan
currency_panel_tabs = []             # the tabs that scan read
currency_panel_last_error = ""       # last failure reason
currency_panel_tab_ts = {}           # {tab: unix ts of its last good read}; tabs merge across scans
                                     # (features/game_data.py: shared reads, per-tab freshness)

# --- Detect Floor (features/detect_floor.py) ---
detect_floor_enabled = True
current_floor = None                 # int or None when unknown
current_floor_ts = 0.0               # unix ts of the last exact read (banner, panel, tap, step look); a confirming look keeps it
current_floor_source = ""            # panel | move | prestige | look | restored
current_floor_stale = False          # the picture stopped matching; value may be off
current_floor_stale_since = 0.0      # when the floor became unknown/stale (floor_confirm step)
floor_recheck_now = False            # resumed after a pause: floor_confirm reads the panel at once
floor_recheck_failures = 0            # consecutive failed reads since that resume
floor_recheck_warning = ""            # one-shot warning after FLOOR_RECHECK_WARN_AFTER failures
detect_floor_next_check_ts = 0.0
detect_floor_profiles = 0            # floors with a stored visual profile
detect_floor_last_match = ""         # last visual match summary (UI tooltip)
detect_floor_last_error = ""
detect_floor_checks = {}             # panel-read audit since start: {"agree": n, "wrong": n, ...}
floor_banner_unusual = None          # {"floor", "ts", "diff", "file"}: a banner unlike the floor's usual one

# ========= Lootbug feature =========
lootbug_enabled = False
lootbug_clicked_count = 0            # number of successful lootbug clicks
lootbug_bonus_count = 0              # Buy taps sent without an ADB error
lootbug_last_click_ts = 0.0
lootbug_next_check_ts = 0.0

# ========= Founders feature =========
founders_enabled = False
founders_clicked_count = 0
founders_last_click_ts = 0.0
founders_next_check_ts = 0.0
founders_followup_pending = False    # unresolved bundle or failed fresh follow-up needs a short retry

# ========= Smart Craft feature =========
smart_craft_enabled = False
smart_craft_bars_crafted = 0         # verified bar-count increases only
smart_craft_upgrades_bought = 0      # purchases verified on a fresh frame
smart_craft_last_run_ts = 0.0
smart_craft_next_check_ts = 0.0
smart_craft_last_status = ""
items_last_status = ""               # features/items.py: last cycle result
items_used = 0                       # confirmed item uses
items_chest_batches = 0              # item chest openings
items_relic_batches = 0              # relic chest openings
floor_auto_restored = 0               # floor Auto switched back on by features/floor_auto.py

# ========= Star catcher (features/star_catcher.py) =========
star_catcher_enabled = False
star_catcher_taps = 0                # passive taps sent on moving stars
star_catcher_skipped = 0             # taps dropped because other input may have changed the screen
star_catcher_last_tap_ts = 0.0
star_catcher_status = ""             # last check: watching / not on the mine / paused / ...
star_catcher_last_check_ts = 0.0
watcher_status = []                  # features/watchers.py: per watcher runs, hits, last hit, last error
# Left buff column (features/floors.note_buffs, owner 2026-12-11): fed by the star
# stream frames (buff_zone watcher) and the floor manager's own frame.
buff_frame_ts = 0.0                  # last mine frame whose buff column was looked at
starburst_buff_on = False           # Starburst drone fuel buff on (buff_zone.starburst_detect): star logic skipped
exp_buff_seen_ts = 0.0               # last frame that showed the Elixir 3x Experience buff
star_buff_seen_ts = 0.0              # last frame that showed a star buff (telescope 2x or 3x Super Star)
smart_craft_trip = None              # {"origin", "floor", "until", "auto_was_on"} during a floor trip

# ========= Notices feature =========
# Emulator restart (features/emulator_restart.py)
emulator_restart_enabled = False
emulator_restarting = False          # set while BlueStacks is killed and booting
emulator_restarts = 0                # restarts that ended with the game seen running
emulator_last_restart_ts = 0.0
emulator_last_result = ""
emulator_status = ""                 # last check: PID, uptime, private memory
emulator_uptime_s = 0.0
emulator_private_gb = 0.0
emulator_next_check_ts = 0.0

notices_enabled = False
notices_clicked_count = 0
notices_next_check_ts = 0.0
notices_last_scan_ts = 0.0
notices_status = "Idle"
notices_error = ""
notices_last_score = 0.0
