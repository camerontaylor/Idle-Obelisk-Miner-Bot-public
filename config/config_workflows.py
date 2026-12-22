# config_workflows.py - Workflow definitions
"""
Default workflow definitions shipped with the bot.

Workflows are sequences of steps the scheduler runs on a watcher or timer
trigger (or on manual trigger). Users can edit / add / remove workflows via the WebUI;
overrides land in config/user_workflows.json and replace the in-code
defaults completely on next reload.

WF dict shape:
    "<slug>": {
        "name":                  short display name
        "description":           one-liner shown in WebUI
        "order":                 sort key for UI list (int, low = top)
        "enabled_default":       auto-enable on bot startup (bool)
        "inactive":              hide from scheduler entirely (bool, user toggle)
        "triggers":              list of {"watcher": name, "priority", "expires_s",
                                 "cooldown_s"} and at most one {"every_s": n,
                                 "variance_pct": p}; an empty list means only on demand
        "log_level":             "FULL"|"TXT"|"UI" or None = use global
        "log_level_step":        per-step exec log level    or None = use global
        "log_level_busy":        postponed/busy log level    or None = use global
        "ignore_action_lock":    override: run even while a feature holds the
                                 action lock (bool, default False). Use only
                                 for tiny defensive WFs (e.g. close-popup-if-
                                 visible). Does NOT preempt another running WF.
        "yield_urgent":          end the run before its next step while an urgent
                                 trigger (e.g. grainbow_fire) is queued (bool,
                                 default False); only for workflows whose
                                 remaining steps may be skipped or repeated
                                 (owner 2026-12-05: the bomb rotation gives way
                                 to Grainbow). A queued feature or manual run
                                 starts again from step 1 after the urgent one,
                                 at most twice; a timer or watcher run's next
                                 run does the rest. Do not set it on a workflow
                                 with a step that must not be repeated.
        "steps":                 list[step-dict]
    }

Step types (common keys: "type", "_disabled", "sleep_after", "note",
"max_times" (executions per top-level run), "on_error" (continue|abort)):
    tap_roi          random tap inside ROI    -> roi=[x1,y1,x2,y2], jitter
    tap_xy           fixed coordinate tap     -> x, y, jitter
    swipe            drag A->B with duration  -> x1, y1, x2, y2, duration_ms
    click_template   template match + tap     -> template, roi, threshold,
                                                 offset_x, offset_y, jitter,
                                                 optional, use_prev_screenshot,
                                                 clicks, click_interval_s
    click_rotating   rotated template match   -> template, roi, threshold,
                                                 rotations, offset_x, offset_y,
                                                 jitter, optional,
                                                 use_prev_screenshot, clicks,
                                                 click_interval_s, log_mode
                                                 (log_mode: both|hit_only|
                                                  miss_only|none)
    wait             sleep                    -> seconds
    wait_stable      wait until ROI settles   -> roi, threshold, stable_s,
                                                 timeout_s, interval_s, required
    rainbow_check    detect Rainbow Floor     -> roi, sat_min, val_min,
                                                 min_sat_pixels, min_hue_buckets,
                                                 min_pixels_per_bucket, hue_buckets,
                                                 min_hue_entropy,
                                                 optional, use_prev_screenshot
    call_workflow    run another workflow     -> target (slug; may be inactive)
    trigger_workflow queue another workflow   -> target, priority (normal|urgent),
                     (trigger queue, runs        expires_s (default 600)
                     after this one)
    hold_and_wiggle  chained swipes in ROI    -> roi, duration_s, step_ms, max_step_px
"""
from pathlib import Path
import copy
import warnings
from config.validation import validate_workflows
from config.json_store import read_json

BASE_DIR = Path(__file__).resolve().parent.parent
IMG_DIR = BASE_DIR / "images"
WORKFLOW_IMG_DIR = IMG_DIR / "workflows"

# =========== Logging (used by core/file_logger.py) ===========
ENABLE_FILE_LOG = True
FILE_LOG_PATH = "bot.log"


# =========== Built-in default workflows ===========
# The floor manager's auto-fire step; Contracts: Deep Delve runs it right after a jump.
# owner 2026-12-04: Plenty/Transmuter on auto-fire for contracts from the excess count (settings
# BOMB_EXCESS), off below excess - BOMB_EXCESS_RANGE, while parked, or while a target saves them;
# the Exp Bomb fires on any floor from the excess count (tier excess:1); 2026-12-05: during a
# contract floor hold they replace Mega / Infinity.
# Owner 2026-12-07 (back to prestige runs, Grainbow off): Exp charges recharge ~8/min and
# auto-fire burns ~48/min, so Exp only needs ~17% of the time to stay off the cap. Spend all of
# it where the run's XP/min plateaus: the 21:18 run climbed 7->39 in 16 min, then ~1 floor per
# 2 min to 48 (reached 1 min before prestige) with XP/min flat at 1-2e13 from floor 43; the
# level time then grows x1.2 per level (XP needed x1.200/level), so Exp there decides the final
# levels. Wiki Ores (2026-12-07): XP per ore is flat 4.4-5.0e5 on floors 37-44, then rises
# (48: 7.1e5, 54: 1.5e6, 60: 3.1e6), and the 21:18 run still insta-cleared to 48 (~2.2 min per
# World 2 floor = the x15 clear requirement), so Exp fires late on the deepest floors: any
# stock from 44, the excess from 38 (cap guard). History: 0:38,300:19,excess:1 -> 0:48,excess:38
# -> 0:38 (2026-12-07 21:5x) -> 0:44,excess:38.
_AUTOFIRE_STEP = {'type': 'exp_autofire', 'exp_floor_tiers': '0:44,excess:38', 'resource_bombs': True,
                  'resource_min': 'excess'}


def _menu_open(note, tile, tile_roi, retries=1, timeout_s=2.0):
    """Main-menu tap verified by the tile the next step taps (verified taps,
    features/workflows.py `expect`): a dropped tap is tapped once more
    instead of sending the tile step to the mine (2026-12-05 01:04 incident).
    The poll (>= 0.3 s + a capture) replaces most of the old 0.9 s sleep.
    `retries` > 1 where taps are dropped for longer (prestige: see below)."""
    return {'type': 'click_template', 'note': note, 'template': 'menu/main_menu_tpl',
            'roi': [350, 1470, 550, 1560], 'threshold': 0.85,
            'expect': {'kind': 'template_visible', 'template': tile, 'roi': list(tile_roi), 'threshold': 0.9},
            'expect_timeout_s': timeout_s, 'expect_retries': retries}


PIN_ROI = [40, 1465, 360, 1560]     # features/pins.py: the three page pins left of the menu button
CLOSE_ROI = [405, 1471, 658, 1546]  # the shared X (features/ui_nav.py CLOSE_ROI): 1.00 on every page
# The two HUD panels opened from the top-right buttons on the mine (owner
# 2026-12-18): the "Currencies" panel (the cart button, features/currency_panel.py)
# and the "Stat Pages" panel next to it. They close with their own X at the
# bottom of the panel (features/ui_nav.py PANEL_CLOSE_*), not the shared X
# (0.25 there). The currencies panel draws the shared Stat Pages button too.
PANEL_CLOSE_TPL = 'hud/panel_close_tpl'
PANEL_CLOSE_ROI = [405, 1320, 495, 1410]


def _menu_page_open():
    """Settle condition: the shared X is visible, so a menu page is open. Read
    only (features/workflows.py `settle`); the X scores 0.27 on the mine.
    Only for closing: opening a specific page settles on `_page_open`, because
    the X is on the source page as well (review 2026-12-14)."""
    return {'kind': 'template_visible', 'template': 'menu/close_menu_tpl',
            'roi': list(CLOSE_ROI), 'threshold': 0.9}


def _panel_open():
    """Settle condition: the HUD panels' own X is visible, so the Currencies
    panel or the Stat Pages panel is open (2026-12-18). Read only."""
    return {'kind': 'template_visible', 'template': PANEL_CLOSE_TPL,
            'roi': list(PANEL_CLOSE_ROI), 'threshold': 0.9}


def _page_open_any():
    """Settle condition: a menu page or one of the HUD panels is open. What
    `_close_menu` waits to be gone."""
    return {'kind': 'any', 'conditions': [_menu_page_open(), _panel_open()]}


def _close_click(note, template, roi, timeout_s):
    """The optional close tap and its settle (the page or panel X is gone)."""
    return {'type': 'click_template', 'note': note, 'template': template, 'roi': list(roi),
            'threshold': 0.9, 'optional': True, 'use_prev_screenshot': True,
            'settle': {'kind': 'not', 'condition': _page_open_any()},
            'settle_timeout_s': timeout_s}


# A template only the named page shows, at the roi/threshold it is used with in
# the live steps (all four are drawn on every visit, which is why the steps
# below already rely on them).
# 2026-12-14 (live bot.log, automator): the Contracts marker was the optional Complete button, which
# is only drawn while a contract is ready to complete, so the settle never met
# its condition live (two runs); the Auto Complete label is always on the page
# (1.000 on all 9 Contracts fixtures, no other fixture matches it).
PAGE_MARKERS = {
    'contracts': ('menu/this_prestige/contracts/auto_complete_tpl', [40, 150, 330, 235], 0.9),
    'craft': ('menu/this_prestige/craft/craft_all_tpl', [480, 1395, 780, 1470], 0.85),
    'sell': ('menu/this_prestige/sell/sell_all_label_tpl', [380, 1380, 640, 1480], 0.9),
    'upgrades': ('menu/this_prestige/upgrades/buy_all_tpl', [600, 1395, 880, 1470], 0.85),
}


def _page_open(page):
    """Settle condition: the destination page's own marker is visible, so the
    step after the tile/pin tap starts on that page and not on the page it was
    tapped from (review 2026-12-14: the shared X is on every page, so it did
    not prove the tap was taken). Read only."""
    tpl, roi, thr = PAGE_MARKERS[page]
    return {'kind': 'template_visible', 'template': tpl, 'roi': list(roi), 'threshold': thr}


def _workshop_w3_batches():
    """Owner 2026-12-20: "Add all 3 of the workshop upgrades as targets. In
    batches of 5" (at most 5 levels of each row, then the next 5 of each).
    Workshop World 3 rows (tests/data/targets/workshop_w3_pickaxe_damage_0_33.png,
    all at level 0): Bomb Damage 0/28 (Omeletite/Resinite/Impactium 75e9),
    Morph Chance 0/33 (Resinite/Impactium/Tricerastone 2.1/3.1/4.1e12),
    Pickaxe Damage 0/33 (Arcusite/Phalanxite/Guardium 5.1/4.1/3.1e12). Each
    round runs cheapest first (a step waits while an earlier one is
    unfinished, and Pickaxe Damage needs Guardium from floor 84). The step
    name carries the level the batch ends at; Workshop targets count their own
    purchases per name, so each batch buys `purchases` levels."""
    rows = [('Bomb Damage', 'workshop_w3_bomb_damage_tpl', 'Omeletite,Resinite,Impactium', 28),
            ('Morph Chance', 'workshop_w3_morph_chance_tpl', 'Resinite,Impactium,Tricerastone', 33),
            ('Pickaxe Damage', 'workshop_w3_pickaxe_damage_tpl', 'Arcusite,Phalanxite,Guardium', 33)]
    steps = []
    for start in range(0, max(cap for *_, cap in rows), 5):
        for label, tpl, costs, cap in rows:
            if start >= cap:
                continue
            end = min(start + 5, cap)
            steps.append({'type': 'target_upgrade', 'name': f'Workshop W3 {label} {end}',
                          'page': 'workshop', 'row_template': f'workflows/targets/{tpl}',
                          'costs': costs, 'purchases': end - start, 'min_charges': 1700,
                          'check_every_s': 300})
    return steps


def _close_menu(note, timeout_s=0.8):
    """Close what is open: the menu pages' shared X, else the HUD panels' own
    X (owner 2026-12-18: the Currencies and Stat Pages panels close wherever a
    menu page is closed). The branch condition takes the one fresh frame and
    the tap reuses it; it continues as soon as the page or panel is gone
    (settle, read only) instead of a fixed sleep (2026-12-14). `timeout_s` is
    the old wait, so a dropped close costs the same and a normal one costs the
    poll."""
    return {'type': 'if', 'on_missing_template': 'false', 'note': note,
            'branches': [{'condition': _menu_page_open(),
                          'steps': [_close_click(note, 'menu/close_menu_tpl', CLOSE_ROI, timeout_s)]}],
            'else_steps': [_close_click(note, PANEL_CLOSE_TPL, PANEL_CLOSE_ROI, timeout_s)]}


def _open_page(pin, menu_note, tile, tile_roi, tile_note, page=None):
    """Open a menu page by its pin when the bottom bar shows it (owner
    2026-12-06: the pins are on the mine and on every menu page; features/pins.py),
    else main menu -> tile as before. The pin tap reuses the condition's frame.
    Both branches wait for the destination's own marker (`_page_open`), so the
    next step never runs on the page the tap started from; 1.0 s is the old wait."""
    tpl = f'pins/{pin}_pin_tpl'
    open_cond = _page_open(page or pin)
    return {'type': 'if', 'on_missing_template': 'false', 'note': f'{pin} pin, else the main menu',
            'branches': [{'condition': {'kind': 'template_visible', 'template': tpl, 'roi': PIN_ROI,
                                        'threshold': 0.9},
                          'steps': [{'type': 'click_template', 'note': f'{pin} pin', 'template': tpl,
                                     'roi': PIN_ROI, 'threshold': 0.9, 'use_prev_screenshot': True,
                                     'settle': open_cond, 'settle_timeout_s': 1.0}]}],
            'else_steps': [_menu_open(menu_note, tile, tile_roi),
                           {'type': 'click_template', 'note': tile_note, 'template': tile,
                            'roi': list(tile_roi), 'threshold': 0.9,
                            'settle': open_cond, 'settle_timeout_s': 1.0}]}


# settings CONTRACT_PLAN (owner 2026-12-11, docs/CONTRACTS.md "The plan to contract 800").
# Each pass is one strict buy_rows in screen order: a row without a suffix is bought up
# (to its cap, whatever the cap is), "@N" up to level N, "@unlock" one level only while
# the row below is locked (a gate). Consecutive plan steps share a pass where every row of
# the later step lies below every row of the earlier one (same order, fewer scrolls).
# Each pass runs only when the one before finished (last_step_ok), so after a manual
# respec the next run starts again at pass 1.
_CONTRACT_PLAN_PASSES = {
    'deep': (   # Build 2: deep farm. Rainbow Floor Multi and Golden Floor always (owner 2026-12-11).
        ('D1+D2: crafting, bombs, cheap damage, then the vein rows; Exp Gain and Prestige Point Gain gates only',
         'pickaxe_damage_per_contract@unlock, triple_craft_chance, super_crit_chance, bomb_recharge_rate, '
         'exp_gain@unlock, crit_damage, pickaxe_damage, upgrade_bar_costs@unlock, prestige_point_gain@unlock, '
         'craft_10x_chance, bomb_damage_per_contract@unlock, ore_sell_price@unlock, vein_income, '
         'ultra_crit_chance@unlock, golden_floor@unlock, golden_vein_chance'),
        ('D3-D6: Pickaxe Damage Per Contract 2, Base Game Speed 6, Rainbow Floor Multi 3',
         'pickaxe_damage_per_contract@2, super_star_spawn@unlock, base_game_speed@6, rainbow_floor_multi@3'),
        ('D7+D8: Pickaxe Damage Per Contract up, Base Game Speed 8',
         'pickaxe_damage_per_contract, base_game_speed@8'),
        ('D9: Golden Floor 4, Rainbow Floor Multi 5',
         'golden_floor@4, rainbow_floor_multi@5'),
        ('D10 and on: Base Game Speed up (D10 is level 9), then Rainbow Floor Multi up',
         'base_game_speed, rainbow_floor_multi'),
    ),
    'fight': (  # Respec 2 without E1/E2 (owner 2026-12-11: fighting obelisks, not prestiging), then deep.
        ('E3: cheap damage (Super Crit, Crit Damage, Pickaxe Damage up)',
         'pickaxe_damage_per_contract@unlock, triple_craft_chance@unlock, super_crit_chance, '
         'bomb_recharge_rate@unlock, exp_gain@unlock, crit_damage, pickaxe_damage'),
        ('E4-E6: Pickaxe Damage Per Contract, Bomb Damage Per Contract and Ultra Crit up',
         'pickaxe_damage_per_contract, upgrade_bar_costs@unlock, prestige_point_gain@unlock, '
         'craft_10x_chance@unlock, bomb_damage_per_contract, ore_sell_price@unlock, vein_income@unlock, '
         'ultra_crit_chance'),
    ),
}


def _contract_rows(note, rows):
    """One strict contracts buy_rows pass (same parameters as the prestige passes)."""
    return {'type': 'buy_rows', 'hidden_maxed': True, 'note': note,
            'templates': ', '.join(f'menu/this_prestige/contracts/{r.strip().replace("@", "_tpl@", 1)}'
                                   if '@' in r else f'menu/this_prestige/contracts/{r.strip()}_tpl'
                                   for r in rows.split(',')),
            'locked_template': 'menu/this_prestige/contracts/need_previous_tpl', 'roi': [0, 500, 900, 1390],
            'button_x1': 640, 'button_x2': 870, 'threshold': 0.85, 'min_red': 130, 'max_scrolls': 15,
            'max_taps_per_row': 25, 'area': [850, 420, 900, 1380], 'distance_px': 350, 'duration_ms': 900,
            'wait_s': 0.7, 'strict_order': True}


def _contract_plan_steps(plan):
    """The passes of one plan; the first follows the page's scroll to the top, each later one
    goes back to the top and runs only when the previous pass finished."""
    passes = _CONTRACT_PLAN_PASSES[plan] + (_CONTRACT_PLAN_PASSES['deep'] if plan == 'fight' else ())
    steps = []
    for i, (note, rows) in enumerate(passes):
        buy = _contract_rows(f'{plan} plan {note}', rows)
        if not steps:
            steps.append(buy)
            continue
        steps.append({'type': 'if', 'on_missing_template': 'false', 'else_steps': None,
                      'note': f'{plan} plan pass {i + 1}, only when the pass before finished',
                      'branches': [{'condition': {'kind': 'last_step_ok'}, 'steps': [
                          {'type': 'swipe', 'note': 'back to the top', 'direction': 'down', 'speed': 'fast',
                           'area': [850, 420, 900, 1380], 'duration_ms': 300, 'distance_px': 900, 'count': 6,
                           'count_interval_s': 0.3, 'sleep_after': 1.0},
                          buy]}]})
    return steps


WORKFLOWS = {
    # ---- Core loop (game v2.2.61, World 2, 900 x 1600 English; 2026-12-02) ----
    'lootbug': {
        'description': 'Buy a visible Lootbug or verify an open Buy dialog on fresh frames; bounded Buy retries; optional close and rainbow-floor guard',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'watcher': 'lootbug_visible', 'expires_s': 45}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Lootbug',
        'order': 1,
        'steps': [
            {'type': 'buy_lootbug', 'note': 'buy the visible Lootbug'},
        ],
    },
    'founders': {
        'description': 'Claim Founders Bundle crates when the founders_crate watcher sees one on a fresh frame; bounded per run; each claim queues the urgent bomb rotation',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'watcher': 'founders_crate'}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Founders Bundle',
        'order': 2,
        'steps': [
            {'type': 'claim_founders', 'note': 'claim visible Founders crates on fresh frames'},
        ],
    },
    'freebies': {
        'description': 'Open the Store, locate the Freebie Pack row with strict left-margin scrolling, claim banked packs with fresh verification and close the menu safely',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'watcher': 'freebie_gauge', 'cooldown_s': 300},
                     {'every_s': 10800}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Freebies',
        'order': 3,
        'steps': [
            {'type': 'claim_freebies', 'note': 'claim the Freebie Pack in the Store'},
        ],
    },
    'notices': {
        'description': 'Save visible game notices and dismiss them with one tap each on fresh frames; bounded per run',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'watcher': 'notice_visible'}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Notices',
        'order': 4,
        'steps': [
            {'type': 'dismiss_notices', 'note': 'save and dismiss visible game notices'},
        ],
    },
    # Steps shared by these workflows: close a menu left open by an earlier
    # abort, open the main menu, and close the page again at the end.
    'craft_and_buy': {
        'description': 'Craft All on the Craft page, then Buy All on the Upgrades page (each armed and confirmed with two taps); the Buy part only with settings CRAFT_BUY_UPGRADES on',
        'enabled_default': True,
        'inactive': False,
        'triggers': [{'every_s': 300}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Craft All + Buy All',
        'order': 5,
        'steps': [
            _close_menu('close a menu left open'),
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'settings SELL_SURPLUS (owner 2026-12-09): sell the World 2 ores the previous pass crafted, before Craft All',
             'branches': [{'condition': {'kind': 'sell_surplus_on'}, 'steps': [
                 {'type': 'if', 'on_missing_template': 'false',
                  'note': 'settings SELL_MODE targets (owner 2026-12-18): read the World 2 bars for SELL_BAR_TARGETS',
                  'branches': [{'condition': {'kind': 'sell_targets_on'}, 'steps': [
                      {'type': 'read_currency_panel', 'tabs': 'ores_w2', 'optional': True, 'max_age_s': 60,
                       'note': 'World 2 ore and bar counts (a read by a target within 60 s is shared); a failed read keeps every targeted ore'},
                  ]}]},
                 _menu_open('open the main menu', 'menu/this_prestige/sell_tpl', [10, 769, 890, 1400]),
                 {'type': 'click_template', 'note': 'Sell tile', 'template': 'menu/this_prestige/sell_tpl',
                  'roi': [10, 769, 890, 1400], 'threshold': 0.9,
                  'settle': _page_open('sell'), 'settle_timeout_s': 1.2},
                 {'type': 'if', 'on_missing_template': 'false', 'note': 'only on the Sell page',
                  'branches': [{'condition': {'kind': 'template_visible', 'template': 'menu/this_prestige/sell/sell_all_label_tpl',
                                              'roi': [380, 1380, 640, 1480], 'threshold': 0.9}, 'steps': [
                      {'type': 'sell_surplus', 'note': 'lock all, unlock the surplus World 2 rows, Sell All'},
                  ]}]},
             ]}]},
            _open_page('craft', 'open the main menu', 'menu/this_prestige/craft_tpl', [10, 769, 890, 1400], 'Craft tile'),
            {'type': 'click_template', 'note': 'Craft All: first tap arms (orange), second crafts',
             'template': 'menu/this_prestige/craft/craft_all_tpl', 'roi': [480, 1395, 780, 1470],
             'threshold': 0.85, 'clicks': 2, 'click_interval_s': 0.6, 'sleep_after': 0.8},
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'the Buy part is the table\'s answer (features/policy/buy.py, phase 5): nothing while buying is off '
                     '(settings CRAFT_BUY_UPGRADES; owner 2026-12-08: off for a challenge run, then the workflow only crafts) or '
                     'while a target collects its resources (armed, also while it gave its floor to a star buff or the Veinmorpher; '
                     'a target only waiting for gems/veins does not stop it; owner 2026-12-12); pickaxe only on a World 2 target '
                     'floor; pickaxe + Exp Gain while Exp Gain is below its target or the Buy All passes are used up; else Buy All',
             'branches': [{'condition': {'kind': 'not', 'condition': {'kind': 'buy_action_none'}}, 'steps': [
                    _open_page('upgrades', 'back to the main menu', 'menu/this_prestige/upgrades_tpl', [10, 769, 890, 1400],
                               'Upgrades tile'),
                    {'type': 'if', 'on_missing_template': 'false',
                     'note': 'the buy table rows (features/policy/buy.py): pickaxe only, pickaxe + Exp Gain, or Buy All. Farming a '
                             'World 2 floor for a targeted upgrade saves its bars; World 1 farming and the climb keep Buy All '
                             '(owner 2026-12-03 21:30: negligible cost next to the target, and it buys the resource upgrades)',
                     'branches': [{'condition': {'kind': 'buy_action_pickaxe'}, 'steps': [
                         {'type': 'swipe', 'note': 'list to the top (right margin, no Buy button under the drag)',
                          'direction': 'down', 'speed': 'fast', 'area': [850, 250, 900, 1350], 'duration_ms': 300,
                          'distance_px': 1000, 'count': 4, 'count_interval_s': 0.3, 'sleep_after': 1.0},
                         {'type': 'tap_while_lit', 'note': 'Upgrade Pickaxe Buy (first row at the top of the list), only while lit (owner 2026-12-12)',
                          'x': 752, 'y': 400, 'jitter': 4, 'count': 20, 'count_interval_s': 0.3, 'sleep_after': 0.5},
                     ]}, {'condition': {'kind': 'buy_action_exp_gain'}, 'steps': [
                         # owner 2026-12-09: in World 2 only the pickaxe and Exp Gain until EXP_GAIN_TARGET,
                         # and again once BUY_ALL_PASSES Buy All passes ran
                         {'type': 'read_metrics', 'note': 'HUD gold before the pickaxe and Exp Gain (metrics)',
                          'kind': 'gold', 'label': 'before_exp_gain'},
                         {'type': 'swipe', 'note': 'list to the top (right margin, no Buy button under the drag)',
                          'direction': 'down', 'speed': 'fast', 'area': [850, 250, 900, 1350], 'duration_ms': 300,
                          'distance_px': 1000, 'count': 4, 'count_interval_s': 0.3, 'sleep_after': 1.0},
                         {'type': 'tap_while_lit', 'note': 'Upgrade Pickaxe Buy (first row at the top of the list), only while lit (owner 2026-12-12)',
                          'x': 752, 'y': 400, 'jitter': 4, 'count': 20, 'count_interval_s': 0.3, 'sleep_after': 0.5},
                         {'type': 'read_metrics', 'note': 'Upgrade Pickaxe level (metrics)', 'kind': 'pickaxe'},
                         {'type': 'exp_gain', 'note': 'Experience Gain up to EXP_GAIN_TARGET (reads its level)'},
                         {'type': 'wait', 'note': 'the HUD gold lags a purchase', 'seconds': 1.5},
                         {'type': 'read_metrics', 'note': 'HUD gold after (metrics gold_spent_exp_gain)',
                          'kind': 'gold', 'label': 'after_exp_gain'},
                     ]}, {'condition': {'kind': 'buy_action_buy_all'}, 'steps': [
                         {'type': 'read_metrics', 'note': 'HUD gold before Buy All (metrics)', 'kind': 'gold',
                          'label': 'before_buy_all'},
                         {'type': 'click_template', 'note': 'Buy All: first tap arms (orange), second buys',
                          'template': 'menu/this_prestige/upgrades/buy_all_tpl', 'roi': [600, 1395, 880, 1470],
                          'threshold': 0.85, 'clicks': 2, 'click_interval_s': 0.6, 'sleep_after': 0.8},
                         {'type': 'wait', 'note': 'the HUD gold lags a purchase', 'seconds': 1.5},
                         {'type': 'read_metrics', 'note': 'HUD gold after Buy All (metrics gold_spent_buy_all; counts the pass for BUY_ALL_PASSES)',
                          'kind': 'gold', 'label': 'after_buy_all'},
                     ]}]},
                    {'type': 'read_metrics', 'note': 'Upgrade Pickaxe level (metrics)', 'kind': 'pickaxe'},
                    # owner 2026-12-14: World 2 upgrade levels after every buy cycle (Dwarf quest data).
                    # Off on `runtime` for the long never-prestige run (owner 2026-12-16): the
                    # scan scrolls the page for ~8 s each pass. Restore the step to turn it back on.
                    # {'type': 'read_upgrade_rows', 'note': 'upgrade row levels (temp/upgrade_rows.jsonl)',
                    #  'label': 'craft_and_buy'},
             ]}]},
            _close_menu('close the page', timeout_s=0.3),
        ],
    },
    'exp_gain_rush': {
        'description': 'From floor 49 (Sandcasium) until Experience Gain reaches EXP_GAIN_TARGET, run Craft + Buy every 2 minutes (owner 2026-12-09: Exp Gain drives the run speed)',
        'enabled_default': True,
        'inactive': False,
        'triggers': [{'every_s': 120, 'variance_pct': 0}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Exp Gain rush',
        'order': 6,
        'steps': [
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'Exp Gain below target and a Sandcasium floor reached (features/econ.exp_gain_rush)',
             'branches': [{'condition': {'kind': 'exp_gain_rush'}, 'steps': [
                 {'type': 'call_workflow', 'target': 'craft_and_buy'},
             ]}]},
        ],
    },
    'world2_craft_buy': {
        'description': 'On World 2 floors (43 and deeper), run Craft + Buy every 2 minutes instead of every 5 (owner 2026-12-14: more World 2 upgrade readings for the Dwarf quest data)',
        'enabled_default': True,
        'inactive': False,
        'triggers': [{'every_s': 120, 'variance_pct': 0}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'World 2: Craft + Buy every 2 min',
        'order': 6,
        'steps': [
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'On a World 2 floor (game/zones.py WORLD2_FIRST = 43); the floor must be known',
             'branches': [{'condition': {'kind': 'floor_gte', 'value': 43}, 'steps': [
                 {'type': 'call_workflow', 'target': 'craft_and_buy'},
             ]}]},
        ],
    },
    'contracts_buy': {
        'description': 'Contracts page (upgrades reset on prestige; each row unlocks after one level of the row above): tap Complete, then buy up Exp Gain, Prestige Point Gain, Base Game Speed, then Vein Income Multiplier and Golden Vein Chance, in that priority, buying one level of each row in between to unlock them (settings CONTRACT_PLAN prestige); CONTRACT_PLAN deep: the deep-farm build, fight: damage first, then deep (docs/CONTRACTS.md)',
        'enabled_default': True,
        'inactive': False,
        # owner 2026-12-06: doubled (was 300)
        'triggers': [{'every_s': 600}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Contracts: Buy Priority Upgrades',
        'order': 6,
        'steps': [
            _close_menu('close a menu left open'),
            _menu_open('open the main menu', 'menu/this_prestige/contracts_tpl', [10, 769, 890, 1400]),
            {'type': 'click_template', 'note': 'Contracts tile', 'template': 'menu/this_prestige/contracts_tpl',
             'roi': [10, 769, 890, 1400], 'threshold': 0.9,
             'settle': _page_open('contracts'), 'settle_timeout_s': 1.0},
            {'type': 'click_template', 'note': 'Complete: finishes every contract whose bars are already crafted (10 points each); Auto Complete does not do it while the page is open',
             'template': 'menu/this_prestige/contracts/complete_tpl', 'roi': [300, 410, 600, 520], 'threshold': 0.9, 'optional': True,
             'sleep_after': 1.0},
            {'type': 'click_template', 'note': 'Buy 1 mode (green when selected; a buy needs no confirm)',
             'template': 'menu/this_prestige/contracts/buy_1_tpl', 'roi': [100, 1400, 300, 1465], 'threshold': 0.85, 'sleep_after': 0.5},
            {'type': 'swipe', 'note': 'scroll to the top in the right margin', 'direction': 'down', 'speed': 'fast',
             'area': [850, 420, 900, 1380], 'duration_ms': 300, 'distance_px': 900, 'count': 6,
             'count_interval_s': 0.3, 'sleep_after': 1.0},
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'settings CONTRACT_PLAN (owner 2026-12-11; docs/CONTRACTS.md): deep farm or fight order, else the prestige order',
             'branches': [{'condition': {'kind': 'contract_plan_deep'}, 'steps': _contract_plan_steps('deep')},
                          {'condition': {'kind': 'contract_plan_fight'}, 'steps': _contract_plan_steps('fight')}],
             'else_steps': [
                    {'type': 'buy_rows', 'hidden_maxed': True, 'note': 'pass 1, rows in on-screen order: Exp Gain, Prestige Point Gain and Base Game Speed are bought up, every other row gets one level only to open the next; strict: a row that cannot be bought yet ends the run and keeps the points',
                     'templates': 'menu/this_prestige/contracts/pickaxe_damage_per_contract_tpl@unlock, '
                                  'menu/this_prestige/contracts/triple_craft_chance_tpl@unlock, '
                                  'menu/this_prestige/contracts/super_crit_chance_tpl@unlock, '
                                  'menu/this_prestige/contracts/bomb_recharge_rate_tpl@unlock, '
                                  'menu/this_prestige/contracts/exp_gain_tpl, '
                                  'menu/this_prestige/contracts/crit_damage_tpl@unlock, '
                                  'menu/this_prestige/contracts/pickaxe_damage_tpl@unlock, '
                                  'menu/this_prestige/contracts/upgrade_bar_costs_tpl@unlock, '
                                  'menu/this_prestige/contracts/prestige_point_gain_tpl, '
                                  'menu/this_prestige/contracts/craft_10x_chance_tpl@unlock, '
                                  'menu/this_prestige/contracts/bomb_damage_per_contract_tpl@unlock, '
                                  'menu/this_prestige/contracts/ore_sell_price_tpl@7, '
                                  'menu/this_prestige/contracts/vein_income_tpl@unlock, '
                                  'menu/this_prestige/contracts/ultra_crit_chance_tpl@unlock, '
                                  'menu/this_prestige/contracts/golden_floor_tpl@unlock, '
                                  'menu/this_prestige/contracts/golden_vein_chance_tpl@unlock, '
                                  'menu/this_prestige/contracts/super_star_spawn_tpl@unlock, '
                                  'menu/this_prestige/contracts/base_game_speed_tpl',
                     'locked_template': 'menu/this_prestige/contracts/need_previous_tpl', 'roi': [0, 500, 900, 1390], 'button_x1': 640,
                     'button_x2': 870, 'threshold': 0.85, 'min_red': 130, 'max_scrolls': 15, 'max_taps_per_row': 25,
                     'area': [850, 420, 900, 1380], 'distance_px': 350, 'duration_ms': 900, 'wait_s': 0.7,
                     'strict_order': True},
                    {'type': 'if', 'on_missing_template': 'false', 'else_steps': None,
                     'note': 'pass 2 only when pass 1 finished (Base Game Speed maxed): buy up the vein rows',
                     'branches': [{'condition': {'kind': 'last_step_ok'}, 'steps': [
                         {'type': 'swipe', 'note': 'back to the top', 'direction': 'down', 'speed': 'fast',
                          'area': [850, 420, 900, 1380], 'duration_ms': 300, 'distance_px': 900, 'count': 6,
                          'count_interval_s': 0.3, 'sleep_after': 1.0},
                         {'type': 'buy_rows', 'hidden_maxed': True, 'note': 'vein rows (vein resources survive prestige)',
                          'templates': 'menu/this_prestige/contracts/vein_income_tpl, '
                                       'menu/this_prestige/contracts/golden_vein_chance_tpl',
                          'locked_template': 'menu/this_prestige/contracts/need_previous_tpl', 'roi': [0, 500, 900, 1390], 'button_x1': 640,
                          'button_x2': 870, 'threshold': 0.85, 'min_red': 130, 'max_scrolls': 15, 'max_taps_per_row': 25,
                          'area': [850, 420, 900, 1380], 'distance_px': 350, 'duration_ms': 900, 'wait_s': 0.7,
                          'strict_order': True},
                     ]}]},
                    {'type': 'if', 'on_missing_template': 'false', 'else_steps': None,
                     'note': 'pass 3 only while farming for a targeted upgrade: buy up the extra-crafting rows (owner 2026-12-03 21:30); not strict, so one short row does not block the other',
                     'branches': [{'condition': {'kind': 'target_farming'}, 'steps': [
                         {'type': 'swipe', 'note': 'back to the top', 'direction': 'down', 'speed': 'fast',
                          'area': [850, 420, 900, 1380], 'duration_ms': 300, 'distance_px': 900, 'count': 6,
                          'count_interval_s': 0.3, 'sleep_after': 1.0},
                         {'type': 'buy_rows', 'hidden_maxed': True, 'note': 'Triple Craft Chance and 10x Craft Chance (more bars per craft)',
                          'templates': 'menu/this_prestige/contracts/triple_craft_chance_tpl, '
                                       'menu/this_prestige/contracts/craft_10x_chance_tpl',
                          'locked_template': 'menu/this_prestige/contracts/need_previous_tpl', 'roi': [0, 500, 900, 1390], 'button_x1': 640,
                          'button_x2': 870, 'threshold': 0.85, 'min_red': 130, 'max_scrolls': 15, 'max_taps_per_row': 25,
                          'area': [850, 420, 900, 1380], 'distance_px': 350, 'duration_ms': 900, 'wait_s': 0.7,
                          'strict_order': False},
                     ]}]},
             ]},
            _close_menu('close the page', timeout_s=0.3),
        ],
    },
    'contracts_delve': {
        'description': 'Deep delve, for when the resource bombs overflow (owner 2026-12-04): open Contracts, tap Complete and jump to the current contract floor; buys nothing. While it is on, the floor manager keeps Plenty or the Transmuter on auto-fire while either has charges (starting again only from BOMB_EXCESS_RANGE charges; features/floors.delve_on)',
        'enabled_default': False,
        'inactive': False,
        # owner 2026-12-05: a contract can finish in ~30 s; the hold is 45 s
        'triggers': [{'every_s': 30}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Contracts: Deep Delve',
        'order': 7,
        'steps': [
            # Owner 2026-12-05: decide before any navigation. While star following
            # owns the floor (or the resource bombs are not in excess, or a target
            # farms) the follower does nothing, so it must not open any page.
            {'type': 'if', 'on_missing_template': 'false', 'else_steps': None,
             'note': 'only while Plenty/Transmuter are past the excess count (owner 2026-12-04), not while parked on a star floor (Auto-catch buff) or farming for a target, and not during a contract floor hold',
             'branches': [{'condition': {'kind': 'delve_active'}, 'steps': [
                 _close_menu('close a menu left open'),
                 # 2026-12-05 01:04 (incident bundle): the main-menu tap right after a
                 # Grainbow run was dropped; the verified tap taps it once more.
                 _menu_open('open the main menu', 'menu/this_prestige/contracts_tpl', [10, 769, 890, 1400]),
                 {'type': 'click_template', 'note': 'Contracts tile', 'template': 'menu/this_prestige/contracts_tpl',
                  'roi': [10, 769, 890, 1400], 'threshold': 0.9,
                  'settle': _page_open('contracts'), 'settle_timeout_s': 1.0},
                 {'type': 'click_template', 'note': 'Complete: finishes every contract whose bars are already crafted',
                  'template': 'menu/this_prestige/contracts/complete_tpl', 'roi': [300, 410, 600, 520], 'threshold': 0.9, 'optional': True,
                  'sleep_after': 1.0},
                 {'type': 'click_template', 'note': 'floor button of the current contract (arrow + floor number): moves the miner to the floor whose ore the contract needs',
                  'template': 'menu/this_prestige/contracts/contract_floor_btn_tpl', 'roi': [110, 330, 260, 400],
                  'threshold': 0.85, 'optional': True, 'sleep_after': 1.0},
                 _close_menu('close the page', timeout_s=0.3),
                 # Owner 2026-12-05: the bombs follow the jump at once (Plenty / Transmuter in
                 # excess, Mega / Infinity off), not at the floor manager's next run (~60 s).
                 dict(_AUTOFIRE_STEP, note='auto-fire for the contract floor now'),
             ]}]},
        ],
    },
    'event_collect': {
        'description': 'Open the seasonal event, tap every ore on its Fight page, return to the mine (skips itself when no event button is shown)',
        'enabled_default': True,
        'inactive': False,
        # owner 2026-12-14: 150 (Auto Mine 78.5 %: hand-collected spawns slowed right down; was 60
        # from 2026-12-06, when 18-20 of ~22 slots were full after ~130 s); a full field on arrival logs an error
        'triggers': [{'every_s': 150}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Event: Collect Ores',
        'order': 8,
        'steps': [
            _close_menu('close a menu left open'),
            {'type': 'click_template', 'note': 'Event button on the mine HUD: the template is the "Event" label, '
                     'which does not react; the tap goes 50 px up onto the seasonal icon',
             'template': 'event/event_button_tpl', 'roi': [780, 940, 900, 1120], 'threshold': 0.85,
             'offset_x': 0, 'offset_y': -50, 'optional': True, 'sleep_after': 0},
            # owner 2026-12-09: the event's 100% auto-collect was bought -> no snowflake taps.
            # arrive_s (2026-12-14): polls for the Fight page instead of the old fixed waits (1.5 s after
            # the Event tap, a Fight tab tap and 1.0 s on every visit); closes the "While you were
            # away" summary and taps the Fight tab only on a frame that shows them.
            # mode 'click' (owner 2026-12-14): one ordinary tap per ore per round (40 ms press and gap);
            # max_holds caps the clicks per ore.
            {'type': 'event_collect', 'mode': 'click', 'dwell_ms': 260, 'hold_ms': 500, 'max_holds': 6, 'max_hold_ms': 2000,
             'max_passes': 8, 'max_seconds': 60, 'threshold': 0.3, 'optional': True, 'snowflakes': False,
             'arrive_s': 4.0, 'field_cap': 20},
            _close_menu('back to the mine', timeout_s=0.3),
        ],
    },
    'auto_prestige': {
        'description': 'Prestige once the next level is further away than 8% of the run time at the current XP rate (HUD XP bar, rate measured under one auto-fire bomb; logs the projected prestige level); without a rate the stall rule decides (no level-up for 8% of the run, 2 min minimum); 30 min without a level-up always (features/run_tracker.py)',
        'enabled_default': True,
        'inactive': False,
        'triggers': [
            {'every_s': 60, 'variance_pct': 0},
            {'watcher': 'prestige_level', 'priority': 'urgent', 'expires_s': 60.0, 'cooldown_s': 45.0},
        ],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Auto-Prestige',
        'order': 70,
        'steps': [
            # owner 2026-12-08: rule "xp" = the XP-bar prediction (stall rule only without a rate)
            {'type': 'prestige_check', 'rule': 'xp', 'min_level': 50, 'ratio': 0.08, 'min_run_s': 600,
             'min_stall_s': 120, 'max_stall_s': 1800, 'final_ratio': 0.05, 'final_min_stall_s': 90},
            {'type': 'if', 'on_missing_template': 'false', 'else_steps': None,
             'branches': [{'condition': {'kind': 'last_step_ok'},
                           'steps': [{'type': 'call_workflow', 'target': 'prestige'}]}]},
        ],
    },
    # Owner 2026-12-14: the stats panel (buff rows) collapsed -> one tap on its arrow.
    # Triggered by the stats_panel_closed watcher (features/buff_zone.py).
    'stats_panel_open': {
        'description': 'Stats panel collapsed (arrow ">" on the left of the mine): tap the arrow once to open it. Triggered by the stats_panel_closed watcher (owner 2026-12-14)',
        'enabled_default': True,
        'triggers': [{'watcher': 'stats_panel_closed', 'cooldown_s': 120.0}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Stats panel: open',
        'order': 93,
        'steps': [
            {'type': 'click_template', 'note': 'the collapsed arrow (missing: already open, nothing to tap)',
             'template': 'hud/stats_panel_closed_tpl', 'roi': [0, 380, 160, 800],
             'threshold': 0.85, 'optional': True, 'clicks': 1, 'sleep_after': 0.5},
        ],
    },
    # Owner 2026-12-17: the in-game stats export, read over the emulator's gRPC
    # clipboard (features/stats_export.py; verified live 2026-12-17). Off by
    # default: run it from the dashboard, or switch it on for an hourly copy.
    'stats_export': {
        'description': 'Main menu -> Stats -> "Export Stats To JSON", read the JSON from the emulator clipboard (gRPC) and save it to temp/stats_export/ (latest.json + a timestamped copy). Upgrade, contract, gem and pet levels, multipliers, game speed, floor and obelisk level; no ore, bar, gold or gem balances',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'every_s': 3600}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Stats: export JSON',
        'order': 94,
        'steps': [
            _close_menu('close a menu left open'),
            {'type': 'stats_export', 'note': 'export, read the clipboard, save; ends on the mine'},
        ],
    },
    # Owner 2026-12-20: read the Archaeology screens on demand (features/archaeology.py):
    # "Don't have it scheduled. Have it run on demand." An empty triggers list
    # keeps it off the timer whatever its Auto switch says; run it with the
    # dashboard's Run button (wf_run:arch_read). tools/arch_optimizer.py
    # --from-game reads the result.
    'arch_read': {
        'description': 'Main menu -> Archaeology: read the stats popup (level, highest stage, damage, stamina, chances), the stat split, every upgrade row level and the fragment balances; then main menu -> Cards: the four Archaeology cards. Saved to temp/archaeology/latest.json (+ a timestamped copy) for tools/arch_optimizer.py --from-game. On demand only; never taps a buy, stat or card button',
        'enabled_default': False,
        'inactive': False,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Archaeology: read stats',
        'order': 96,
        'steps': [
            _close_menu('close a menu left open'),
            {'type': 'arch_read', 'note': 'read Archaeology and its cards, save; ends on the mine'},
        ],
    },
    # Owner 2026-12-18: the mine HUD's "Currencies" panel (the cart button,
    # features/currency_panel.py; run live 2026-12-18: 74 of 74 rows read,
    # 3 s). Off by default: run it from the dashboard, or switch it on for a
    # periodic copy of the balances (set `tabs` to read only some of them).
    'currency_panel': {
        'description': 'Read the "Currencies" panel (cart button, top right): the chests and vein counts, the World 1 and World 2 ores (ore and bars each) and the stars, into state.currency_panel (/api/state "currency_panel"). Opens the panel, taps only the tabs asked for and closes it again',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'every_s': 900}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Currencies: read the panel',
        'order': 95,
        'steps': [
            _close_menu('close a menu left open'),
            {'type': 'read_currency_panel', 'note': 'all four tabs: chests, ores_w1, ores_w2, stars'},
        ],
    },
    # Owner 2026-12-09: the yellow dot on the menu button and on the Challenges tile
    # means the current challenge is ready. Triggered by the challenge_ready watcher
    # (features/challenges.py, passive on the mine frames); taps nothing unless the
    # Complete Challenge button is on the page.
    'challenge_claim': {
        'description': 'Challenge ready (yellow dot on the menu button): menu -> Challenges -> Complete Challenge -> close. Triggered by the challenge_ready watcher',
        'enabled_default': True,
        'triggers': [{'watcher': 'challenge_ready', 'cooldown_s': 600.0}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Challenge claim',
        'order': 92,
        'steps': [
            _close_menu('close a menu left open'),
            # the tile's label: the yellow dot covers the icon's corner (challenges_tpl 0.855 then)
            _menu_open('open the main menu', 'menu/permanent/challenges_label_tpl', [10, 100, 890, 770]),
            {'type': 'click_template', 'note': 'Challenges tile (icon above its label)',
             'template': 'menu/permanent/challenges_label_tpl', 'roi': [10, 100, 890, 770],
             'threshold': 0.9, 'offset_y': -64, 'sleep_after': 1.5},
            # live 08:33: the button scored 0.855 (1.0 on the saved frame; it animates);
            # pages without it score <= 0.17
            {'type': 'click_template', 'note': 'Complete Challenge (missing: nothing to collect)',
             'template': 'menu/permanent/challenges/complete_challenge_tpl', 'roi': [250, 480, 650, 720],
             'threshold': 0.7, 'optional': True, 'sleep_after': 1.5},
            {'type': 'click_template', 'note': 'again if the button asks for a confirming tap or the next challenge is ready too',
             'template': 'menu/permanent/challenges/complete_challenge_tpl', 'roi': [250, 480, 650, 720],
             'threshold': 0.7, 'optional': True, 'sleep_after': 1.5},
            _close_menu('close the menu', timeout_s=0.5),
        ],
    },
    'prestige': {
        'description': 'Floor mode pets only: Craft All + Buy All first. Sell All, gold -> drone points (Drones, Max, Exchange), then the Prestige page: scroll to the top, Prestige + Confirm, buy every affordable PP upgrade; floor Auto on at the end (owner 2026-12-09)',
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Prestige',
        'order': 90,
        'steps': [
            _close_menu('close a menu left open'),
            # watcher 2026-12-09: the prestige often starts while the run climbs back to
            # the hold floor with Auto on; a floor loads every ~0.5 s for ~8 s and the game
            # drops taps meanwhile (00:08, 00:47, 01:38: 2 tries in ~5 s both lost).
            # 03:19 and 16:04: floor Auto switched on by this workflow (then its first step)
            # started a climb that dropped taps for ~8-12 s. 6 tries x 3 s = ~18 s.
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'settings PRESTIGE_TRANSMUTER (owner 2026-12-09): a bomb on auto-fire before prestiging (Transmuter for bars, or Plenty: pets, owner 2026-12-14)',
             'branches': [{'condition': {'kind': 'prestige_transmuter_on'}, 'steps': [
                 dict(_AUTOFIRE_STEP, bomb='before_prestige',
                      note='the strategy\'s prestige bomb on auto-fire (buy.prestige_bomb: Transmuter or Plenty)'),
             ]}]},
            # owner 2026-12-10, floor mode pets: the upgrades reset with the prestige, so
            # craft the run's ore and buy every affordable row first (World 2 rows level
            # the Dwarf pet quest). Ignores EXP_GAIN_TARGET and BUY_ALL_PASSES; optional
            # steps, a miss never blocks the prestige. Owner 2026-12-14: the Buy All
            # moved after the Sell All (the sold ore pays for more upgrades); Craft All
            # stays first so the ore becomes bars before the sale.
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'settings FLOOR_PRIORITY pets (owner 2026-12-10): Craft All before the Sell All',
             'branches': [{'condition': {'kind': 'pets_mode'}, 'steps': [
                 dict(_menu_open('open the main menu', 'menu/this_prestige/craft_tpl', [10, 769, 890, 1400],
                                 retries=5, timeout_s=3.0), optional=True),
                 {'type': 'click_template', 'note': 'Craft tile', 'template': 'menu/this_prestige/craft_tpl',
                  'roi': [10, 769, 890, 1400], 'threshold': 0.9, 'optional': True, 'sleep_after': 1.0},
                 {'type': 'click_template', 'note': 'Craft All: first tap arms (orange), second crafts',
                  'template': 'menu/this_prestige/craft/craft_all_tpl', 'roi': [480, 1395, 780, 1470],
                  'threshold': 0.85, 'clicks': 2, 'click_interval_s': 0.6, 'optional': True, 'sleep_after': 0.8},
                 _close_menu('close the page'),
             ]}]},
            _menu_open('open the main menu', 'menu/this_prestige/sell_tpl', [10, 769, 890, 1400],
                       retries=5, timeout_s=3.0),
            # owner 2026-12-09: Sell All, then gold -> drone points, before the prestige
            # (ore and gold reset, drone points are kept). Owner-locked rows are skipped
            # by the game. Everything after the Sell tile is optional: a miss never
            # blocks the prestige.
            {'type': 'click_template', 'note': 'Sell tile', 'template': 'menu/this_prestige/sell_tpl',
             'roi': [10, 769, 890, 1400], 'threshold': 0.9, 'sleep_after': 1.2},
            # 2026-12-09: gold before and after Sell All (metrics gold_from_sell = ore value sold)
            {'type': 'read_metrics', 'note': 'HUD gold before Sell All (metrics)', 'kind': 'gold', 'label': 'before_sell'},
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'settings SELL_SURPLUS: the bot manages the row locks, so unlock every row before the last Sell All',
             'branches': [{'condition': {'kind': 'sell_surplus_on'}, 'steps': [
                 {'type': 'click_template', 'note': 'Unlock All', 'template': 'menu/this_prestige/sell/unlock_all_tpl',
                  'roi': [100, 1380, 330, 1470], 'threshold': 0.85, 'optional': True, 'sleep_after': 0.8},
             ]}]},
            {'type': 'click_template', 'note': 'Sell All (arm: the button turns orange)',
             'template': 'menu/this_prestige/sell/sell_all_label_tpl', 'roi': [380, 1380, 640, 1480],
             'threshold': 0.9, 'offset_x': 170, 'offset_y': -19, 'optional': True, 'sleep_after': 0.8},
            {'type': 'click_template', 'note': 'Sell All (confirm: sells every unlocked row)',
             'template': 'menu/this_prestige/sell/sell_all_label_tpl', 'roi': [380, 1380, 640, 1480],
             'threshold': 0.9, 'offset_x': 170, 'offset_y': -19, 'optional': True, 'sleep_after': 1.5},
            {'type': 'read_metrics', 'note': 'HUD gold after Sell All (metrics)', 'kind': 'gold', 'label': 'after_sell'},
            # owner 2026-12-14: Buy All after the Sell All (pets mode), so the gold from the
            # sold ore buys more upgrades; the drone-point exchange gets what is left.
            {'type': 'if', 'on_missing_template': 'false',
             'note': 'settings FLOOR_PRIORITY pets (owner 2026-12-14): Buy All after the Sell All',
             'branches': [{'condition': {'kind': 'pets_mode'}, 'steps': [
                 dict(_menu_open('back to the main menu', 'menu/this_prestige/upgrades_tpl', [10, 769, 890, 1400],
                                 retries=3, timeout_s=3.0), optional=True),
                 {'type': 'click_template', 'note': 'Upgrades tile', 'template': 'menu/this_prestige/upgrades_tpl',
                  'roi': [10, 769, 890, 1400], 'threshold': 0.9, 'optional': True, 'sleep_after': 1.0},
                 {'type': 'read_metrics', 'note': 'HUD gold before the last Buy All (metrics)', 'kind': 'gold',
                  'label': 'before_prestige_buy'},
                 {'type': 'click_template', 'note': 'Buy All: first tap arms (orange), second buys',
                  'template': 'menu/this_prestige/upgrades/buy_all_tpl', 'roi': [600, 1395, 880, 1470],
                  'threshold': 0.85, 'clicks': 2, 'click_interval_s': 0.6, 'optional': True, 'sleep_after': 0.8},
                 {'type': 'wait', 'note': 'the HUD gold lags a purchase', 'seconds': 1.5},
                 {'type': 'read_metrics', 'note': 'HUD gold after (metrics gold_spent_prestige_buy)',
                  'kind': 'gold', 'label': 'after_prestige_buy'},
                 {'type': 'if', 'on_missing_template': 'false',
                  'note': 'only on the Upgrades page (the taps above are optional; review P3)',
                  'branches': [{'condition': {'kind': 'template_visible', 'template': 'menu/this_prestige/upgrades/buy_all_tpl',
                                              'roi': [600, 1395, 880, 1470], 'threshold': 0.85}, 'steps': [
                      {'type': 'read_upgrade_rows', 'note': 'upgrade row levels before the prestige (temp/upgrade_rows.jsonl)',
                       'label': 'before_prestige'},
                  ]}]},
                 # no close: the Drones pin below is tapped from a menu page, as from the Sell page
             ]}]},
            {'type': 'click_template', 'note': 'Drones pin (bottom bar)', 'template': 'pins/drones_pin_tpl',
             'roi': PIN_ROI, 'threshold': 0.9, 'optional': True, 'sleep_after': 1.2},
            {'type': 'click_template', 'note': 'Upgrades tab (the page reopens on the last tab)',
             'template': 'menu/permanent/drones/nav/Upgrades_tpl', 'roi': [130, 1360, 340, 1470],
             'threshold': 0.9, 'optional': True, 'sleep_after': 1.0},
            # owner 2026-12-09 21:05: 4 swipes did not reach the exchange panel (more suit rows below)
            {'type': 'swipe', 'note': 'scroll to the exchange panel at the top (the page keeps its scroll position)',
             'direction': 'down', 'speed': 'fast', 'area': [80, 420, 820, 1350], 'duration_ms': 250,
             'distance_px': 800, 'count': 7, 'count_interval_s': 0.4, 'sleep_after': 1.0},
            # Max stays selected (green, 0.79 on the 2026-12-09 frame; other pages <= 0.42)
            {'type': 'click_template', 'note': 'Max quantity', 'template': 'menu/permanent/drones/drone_max_tpl',
             'roi': [600, 200, 830, 300], 'threshold': 0.7, 'optional': True, 'sleep_after': 0.6},
            {'type': 'click_template', 'note': 'Exchange gold for drone points',
             'template': 'menu/permanent/drones/drone_exchange_tpl', 'roi': [140, 300, 760, 410],
             'threshold': 0.9, 'optional': True, 'sleep_after': 1.0},
            # 2026-12-09 21:02: read 1 s after the tap the HUD still showed the old balance
            {'type': 'wait', 'note': 'let the HUD gold update', 'seconds': 1.5},
            {'type': 'read_metrics', 'note': 'HUD gold left after the exchange (metrics)', 'kind': 'gold', 'label': 'after_exchange'},
            _menu_open('back to the main menu', 'menu/permanent/prestige_tpl', [10, 100, 890, 770],
                       retries=5, timeout_s=3.0),
            {'type': 'click_template', 'note': 'Prestige tile', 'template': 'menu/permanent/prestige_tpl',
             'roi': [10, 100, 890, 770], 'threshold': 0.9, 'sleep_after': 1.2},
            {'type': 'swipe', 'note': 'scroll to the top in the right margin (a drag over the Prestige button arms it)',
             'direction': 'down', 'speed': 'fast', 'area': [850, 250, 900, 1450], 'duration_ms': 300,
             'distance_px': 1100, 'count': 6, 'count_interval_s': 0.3, 'sleep_after': 1.0},
            {'type': 'click_template', 'note': 'Prestige (arms the button)',
             'template': 'menu/permanent/prestige/prestige_btn_tpl', 'roi': [250, 480, 650, 680],
             'threshold': 0.85, 'sleep_after': 0.8},
            {'type': 'click_template', 'note': 'Confirm?',
             'template': 'menu/permanent/prestige/prestige_confirm_tpl', 'roi': [250, 480, 650, 680],
             'threshold': 0.85, 'sleep_after': 2.5},
            {'type': 'mark_prestige'},
            {'type': 'swipe', 'note': 'slow drags (no fling) of 350 px move the list about one half to one screen (not exactly repeatable); fast flings overshoot into blank space below the list', 'direction': 'up', 'speed': 'slow', 'area': [850, 250, 900, 1450],
             'duration_ms': 900, 'distance_px': 350, 'sleep_after': 1.0},
            {'type': 'tap_lit_buttons', 'note': 'buy affordable PP upgrades (right column only: the Prestige button is not in it)',
             'roi': [640, 150, 870, 1465], 'max_taps': 30, 'min_red': 130, 'wait_s': 0.7,
             'confirm_roi': [730, 180, 898, 220]},
            {'type': 'swipe', 'note': 'next slow step', 'direction': 'up', 'speed': 'slow', 'area': [850, 250, 900, 1450],
             'duration_ms': 900, 'distance_px': 350, 'sleep_after': 1.0},
            {'type': 'tap_lit_buttons', 'note': 'buy affordable PP upgrades (right column only: the Prestige button is not in it)',
             'roi': [640, 150, 870, 1465], 'max_taps': 30, 'min_red': 130, 'wait_s': 0.7,
             'confirm_roi': [730, 180, 898, 220]},
            {'type': 'swipe', 'note': 'next slow step', 'direction': 'up', 'speed': 'slow', 'area': [850, 250, 900, 1450],
             'duration_ms': 900, 'distance_px': 350, 'sleep_after': 1.0},
            {'type': 'tap_lit_buttons', 'note': 'buy affordable PP upgrades (right column only: the Prestige button is not in it)',
             'roi': [640, 150, 870, 1465], 'max_taps': 30, 'min_red': 130, 'wait_s': 0.7,
             'confirm_roi': [730, 180, 898, 220]},
            {'type': 'swipe', 'note': 'next slow step', 'direction': 'up', 'speed': 'slow', 'area': [850, 250, 900, 1450],
             'duration_ms': 900, 'distance_px': 350, 'sleep_after': 1.0},
            {'type': 'tap_lit_buttons', 'note': 'buy affordable PP upgrades (right column only: the Prestige button is not in it)',
             'roi': [640, 150, 870, 1465], 'max_taps': 30, 'min_red': 130, 'wait_s': 0.7,
             'confirm_roi': [730, 180, 898, 220]},
            _close_menu('close the page'),
            # owner 2026-12-09: floor Auto last (it was first from 2026-12-08; the climb it
            # started dropped the menu taps). The toggle is only visible on the mine.
            {'type': 'floor_auto', 'note': 'switch floor Auto on for the new run'},
        ],
    },
    'floor_manager': {
        'description': 'Apply the activity claim to the floor (features/actuators/floor.py): park on a star floor while the buff runs, follow stars, hold the climb/DEEP_HOLD_FLOOR, or move for a target/Deep Delve; from floor 60 (BOMB_DESTRUCT_FLOOR) Mega or Infinity on auto-fire (Founders when both are below BOMB_DESTRUCT_MIN) and the Chain pause off; else auto-fire Bomb of Plenty or Transmuter (more charges), the Exp Bomb from floor 44 (from 38 while in excess, BOMB_EXCESS) (features/floors.py); read Floor Select when the tracked floor has been unknown for 60 s (features/detect_floor.py)',
        'enabled_default': True,
        'inactive': False,
        # owner 2026-12-09: auto-fire checked every 30 s (was 60)
        'triggers': [
            {'every_s': 30, 'variance_pct': 0},
            {'watcher': 'star_buff_start', 'priority': 'urgent', 'expires_s': 60.0, 'cooldown_s': 30.0},
            {'watcher': 'star_buff_end', 'priority': 'urgent', 'expires_s': 60.0, 'cooldown_s': 30.0},
            {'watcher': 'exp_buff', 'priority': 'urgent', 'expires_s': 60.0, 'cooldown_s': 60.0},
            {'watcher': 'sign_rotation', 'priority': 'urgent', 'expires_s': 60.0},
        ],
        'log_level': 'TXT',
        'log_level_busy': None,
        'log_level_step': 'TXT',
        'name': 'Floors: activity claim + auto-fire bomb',
        'order': 9,
        'steps': [
            # owner 2026-12-05: back to contract chasing - park on a star floor
            # (Virtual zone 19-24 first, else the deepest) only while the
            # Auto-catch buff runs; without it floor Auto and the contract floor
            # jumps move freely (2026-12-04 22:10 to 2026-12-05: after_world1)
            # owner 2026-12-05: the mode is the setting FLOOR_PRIORITY (contracts / stars /
            # leveling / progression), no longer a code change per run goal
            {'type': 'star_floor', 'mode': 'setting', 'min_sign_floor': 19, 'prefer_floors': '19-24'},
            # owner 2026-12-04: Plenty/Transmuter on auto-fire for contracts from the excess count (settings
            # BOMB_EXCESS), off below excess - BOMB_EXCESS_RANGE, while parked, or while a target saves them;
            # the Exp Bomb fires on any floor from the excess count (tier excess:1)
            dict(_AUTOFIRE_STEP),
            # 2026-12-04: a Floor Select read when the tracked floor has been unknown or stale for 60 s
            # (features/detect_floor.py; skipped on a possibly drone-paused rainbow floor)
            {'type': 'floor_confirm', 'min_stale_s': 60},
        ],
    },
    'target_upgrade': {
        'description': 'Targeted upgrade: once Plenty+Transmuter charges are banked, hold prestige, farm the bars of one Workshop / Construct Research row on the best floor (Transmuter on auto-fire, pickaxe-only buying) and buy it (features/targets.py, features/ore_map.py)',
        'enabled_default': True,
        'inactive': False,
        'triggers': [{'every_s': 60, 'variance_pct': 0}],
        'log_level': 'TXT',
        'log_level_busy': None,
        'log_level_step': 'TXT',
        'name': 'Targeted Upgrade',
        'order': 8,
        'steps': [
            # Run in order; a step waits while an earlier one is unfinished (purchases
            # counted per name in temp/targets.json). Owner 2026-12-03: World 1 Workshop
            # first (bought 19:53), then the Gild (gems met 20:00), then the Deepsea
            # veins (early World 2 collection); World 2 Workshop rows after that.
            # Owner 2026-12-03 20:55: bank a large stockpile before a farming task
            # starts (about 1700 Plenty+Transmuter; cap 1061 per bomb) - the Gild
            # armed at 1456 ran out of charges and farms slowly.
            # Owner 2026-12-21: "Add this star [Super Star 10x Chance] as target. Front of
            # queue. Then the jurassic zone unlock." Both are paid in Volcano veins (the red
            # totem, the same icon as the World 3 Monument's Volcano line), farmed on floor
            # 70; at the top of the list so they go before every unfinished step.
            # - Stargazing -> Upgrades row 2 "Super Star 10x Chance" 9/20, Volcano veins
            #   740e3/1.00e6 (tests/data/targets/stargazing_upgrades_super_star_10x_unmet.png).
            #   The export lists the Stargazing upgrade levels in stars_regular_upgrades_array
            #   (index 0 = Telescope 13, index 6 = this row, 9 on 2026-12-21): 10 = bought.
            # - Construct Research "Unlock Jurassic Zone Veins": Volcano veins 740e3/5.50e6,
            #   Omeletite and Resinite 750e9 each (tests/data/targets/
            #   research_jurassic_veins_unmet.png); vein_researched_array 11 -> 12.
            # Owner 2026-12-22: "continue the super star x10 till done": level 10 was
            # bought 2026-12-21 12:35; the row's cap is 20, so ten more (the export
            # stops it at 20 whatever the counted purchases say).
            {'type': 'target_upgrade', 'name': 'Super Star 10x Chance 20', 'page': 'stargazing_upgrades',
             'row_template': 'workflows/targets/stars_super_star_10x_tpl', 'veins': 'Volcano',
             'costs': '-', 'purchases': 10, 'min_charges': 1700, 'check_every_s': 300,
             'export_key': 'stars_regular_upgrades_array[6]', 'export_done_at': 20,
             # Owner 2026-12-22: "This is one of the targets that changes per level"
             # (Lvl 12/20, cost 1.09e6/2.21e6 Jungle veins). Wiki Stargazing table
             # (read 2026-12-22): levels 11-19 odd cost Jungle Vein, 12-20 even
             # Volcano Vein (level 13: 2213318, as in the game). The level is the
             # export's, refreshed when older than 15 min, plus the bot's own buys.
             'veins_by_level': '11:Jungle,12:Volcano,13:Jungle,14:Volcano,15:Jungle,'
                               '16:Volcano,17:Jungle,18:Volcano,19:Jungle,20:Volcano',
             'export_max_age_s': 900},
            {'type': 'target_upgrade', 'name': 'Unlock Jurassic Zone Veins', 'page': 'construct_research',
             'row_template': 'workflows/targets/research_jurassic_veins_tpl', 'veins': 'Volcano',
             'costs': '-,Omeletite,Resinite', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300,
             'export_key': 'vein_researched_array', 'export_done_at': 12},
            # Owner 2026-12-09: "Stay mining demonite until the challenge completes" (Extreme
            # Challenge 2, Mine 666e6 Demonite Ore). A challenge target: holds prestige, farms
            # Demonite's best floor (18, 50%) with Plenty, done at the yellow menu dot.
            # 09:40: only while Plenty has charges - start at 300 (min_charges), let go at 0.
            {'type': 'target_upgrade', 'name': 'Challenge: 666e6 Demonite Ore', 'page': 'challenge',
             'costs': 'Demonite', 'purchases': 1, 'min_charges': 300, 'check_every_s': 300},
            {'type': 'target_upgrade', 'name': 'Transmuter Bomb Multi 9x>10x', 'page': 'workshop',
             'row_template': 'workflows/targets/workshop_transmuter_bomb_multi_tpl',
             'costs': 'Beepboopium,Radion-73,Cranium', 'purchases': 1, 'min_charges': 1200, 'check_every_s': 300},
            {'type': 'target_upgrade', 'name': 'Gild Statue (World 1)', 'page': 'construct_statues',
             'row_template': 'workflows/targets/statues_gem_icon_tpl',
             'costs': '-,Obsidian,-', 'purchases': 1, 'min_charges': 1200, 'check_every_s': 300},
            {'type': 'target_upgrade', 'name': 'Unlock Deepsea Zone Veins', 'page': 'construct_research',
             'row_template': 'workflows/targets/research_deepsea_veins_tpl',
             'costs': '-,Lapis,Quartz', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            # Construct Research after the Deepsea unlock (bought 2026-12-04 00:40): gems
            # 500 (met at 1070), Glacialite + Twinklestone bars 85.2m each (icons: blue
            # ice shard, pink star; Deepsea ores 45-48, 50/50 on floor 48).
            {'type': 'target_upgrade', 'name': 'Deepsea Vein Spawn Rate 2x', 'page': 'construct_research',
             'row_template': 'workflows/targets/research_deepsea_spawn_rate_tpl',
             'costs': '-,Glacialite,Twinklestone', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-04 11:00: next target the Megabomb upgrades. Workshop World 2 row
            # "Megabomb Damage Mark - 2x > 3x", level 1/7 on 2026-12-04 (6 to buy). Costs
            # (icons pink star, grey, lavender): Twinklestone 663k/2.60m (short; floors
            # 47-48), Sandcasium 12.1m/2.47m and Clamite 23.6m/2.34m (met); the cost grows
            # per level. Before the vein-bound Gild 3 / Beach so it arms first. Checked every
            # 2 min (bars only, they farm fast), 30 s after each purchase.
            {'type': 'target_upgrade', 'name': 'Megabomb Damage Mark', 'page': 'workshop',
             'row_template': 'workflows/targets/workshop_megabomb_damage_mark_tpl',
             'costs': 'Twinklestone,Sandcasium,Clamite', 'purchases': 6, 'min_charges': 1700, 'check_every_s': 120},
            # Owner 2026-12-04 13:45: all the World 2 Workshop rows. "Bomb Damage +315% >
            # +350%" 9/24 (15 to buy): Lapis, Quartz, Glacialite (icons blue swirl, pink
            # capsule, blue shard; floors 43-48). "Chance for Transmuter to apply a Bomb of
            # Plenty effect +25%" 0/1, two-line label (template on line 1, label_dy 20):
            # icons yellow-black, red, white = Thunderstone, Crabrock, Hailstone by the ore
            # order (INFERRED; floors 51-56), 44.4m / 22.2m / 11.1m.
            {'type': 'target_upgrade', 'name': 'Workshop Bomb Damage', 'page': 'workshop',
             'row_template': 'workflows/targets/workshop_bomb_damage_tpl',
             'costs': 'Lapis,Quartz,Glacialite', 'purchases': 15, 'min_charges': 1700, 'check_every_s': 120},
            {'type': 'target_upgrade', 'name': 'Transmuter applies Plenty', 'page': 'workshop',
             'row_template': 'workflows/targets/workshop_transmuter_plenty_chance_tpl', 'label_dy': 20,
             'costs': 'Thunderstone,Crabrock,Hailstone', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 120},
            # Third gild (wiki Construct "Gilded Statue Costs", read 2026-12-03, matches
            # the game's 8960 / 595m / 1400): Virtual veins 8.96k, VR-Demonite bars
            # 595.73m (floors 21-24, 80% on 23), 1400 gems. Owner 2026-12-03 22:30:
            # gems may be spent on gilds. Veins and gems short -> waits, prestige free.
            {'type': 'target_upgrade', 'name': 'Gild Statue 3 (VR-Demonite)', 'page': 'construct_statues',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Virtual',
             'costs': '-,VR-Demonite,-', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            # Next gild (Gild 4, Space veins + Meteorite, was bought outside the bot's
            # count). The game's row on 2026-12-05 17:56: Cloud veins 10553/15143,
            # Angelite bars 1.45b/1.25b (met), gems 1002/1600 (wiki row 5: Cloud
            # 15.12k, Angelite 1.25b, 1600). Owner 2026-12-05 20:40: star chasing with
            # the Cloud star floors (31-36) first, for this gild's veins.
            {'type': 'target_upgrade', 'name': 'Gild Statue 5 (Angelite)', 'page': 'construct_statues',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Cloud',
             'costs': '-,Angelite,-', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            # Research row 1 after the Deepsea unlock: Deepsea veins 11275 + two 125m bars.
            # Bar names INFERRED from the pattern (a zone unlock costs the previous zone's
            # veins + the new zone's first two ores: Deepsea = Atomic veins + Lapis +
            # Quartz), icons grey and lavender: Sandcasium + Clamite, 50/50 on floor 50.
            # Check the crop in temp/targets/ once it farms. Waiting for veins does not
            # block the queue (waiting_nonbar).
            # Owner 2026-12-06: its Deepsea veins come from the Deepsea star floors
            # (43-48, World 2), so `veins` makes star following prefer them.
            {'type': 'target_upgrade', 'name': 'Unlock Beach Zone Veins', 'page': 'construct_research',
             'row_template': 'workflows/targets/research_beach_veins_tpl', 'veins': 'Deepsea',
             'costs': '-,Sandcasium,Clamite', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-07: a targeted build for the current and future statue
            # gilds. Gild 5 was bought 2026-12-07 07:4x; Gilds 6-9 follow the wiki
            # Construct "Gilded Statue Costs" order (rows 3 and 5 matched the game):
            # 6 Atomic veins 19.66k + Radion-73 1.82b + 1700 gems; 7 Stone 25.55k +
            # Copper 2.63b + 1800; 8 Virtual 33.22k + VR-Tin 3.82b + 1900; 9 Atomic
            # 43.19k + Enemite 5.54b + 2000. Each cost box is read by colour, so a
            # wrong bar name only picks the wrong farm floor. Statue steps queue in
            # order even while one waits for veins/gems (the page shows one gild).
            # A gild bought by hand shifts the names by one: add it to targets.json.
            {'type': 'target_upgrade', 'name': 'Gild Statue 6 (Radion-73)', 'page': 'construct_statues',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Atomic',
             'costs': '-,Radion-73,-', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            {'type': 'target_upgrade', 'name': 'Gild Statue 7 (Copper)', 'page': 'construct_statues',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Stone',
             'costs': '-,Copper,-', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            {'type': 'target_upgrade', 'name': 'Gild Statue 8 (VR-Tin)', 'page': 'construct_statues',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Virtual',
             'costs': '-,VR-Tin,-', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            {'type': 'target_upgrade', 'name': 'Gild Statue 9 (Enemite)', 'page': 'construct_statues',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Atomic',
             'costs': '-,Enemite,-', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-11 ~19:50: the Jungle unlock first. Seen 19:45 (Research row 1):
            # Valley veins 79275/385e3, two bars 2.85e9 each (icons yellow-blue cone, coconut
            # shell = Macawrock + Cocore, the zone's first two ores by the unlock pattern;
            # floors 61-62). Bars first, then the Valley veins on floor 60 (Veinmorpher).
            # 21:05: switched off for now (owner: "Floor 65 first", DEEP_HOLD_FLOOR 65 for the
            # triple contract upgrade); turn back on after that.
            {'type': 'target_upgrade', 'name': 'Unlock Jungle Zone Veins', 'page': 'construct_research',
             'row_template': 'workflows/targets/research_jungle_veins_tpl', 'veins': 'Valley',
             'costs': '-,Macawrock,Cocore', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300},
            # "Jungle Vein Spawn Rate 2x" (Research row 2, Rafflenium + Carnivorian) was
            # removed 2026-12-16: owner confirmed it bought. Its label template stays
            # (tests/test_targets.py reads it).
            # Owner 2026-12-19 ~10:10: "Add the [Volcano] veins upgrade as a target, at the
            # front of current queue ... using Jungle [veins]. Include targeting fetching the
            # veins." Research row 1 since the Jungle spawn rate (stats export 09:19:
            # vein_researched_array 10, vein_2x_spawn_array 10). Seen 2026-12-12 14:03
            # (tests/data/targets/research_jungle_spawn_rate_unmet.png, row 1): Jungle veins
            # 38/585e3, two bars 8.55e9 each (icons orange shell, dark log = Infernite +
            # Blood-Onyx, the zone's first two ores by the unlock pattern, INFERRED; floors
            # 67-70). Short bars are farmed first, then the Jungle veins on floor 66
            # (`veins`, vein_farm_floor). The first unfinished step, so it arms before the
            # Platinize 9 farm (that one queues behind it).
            {'type': 'target_upgrade', 'name': 'Unlock Volcano Zone Veins', 'page': 'construct_research',
             'row_template': 'workflows/targets/research_volcano_veins_tpl', 'veins': 'Jungle',
             'costs': '-,Infernite,Blood-Onyx', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300,
             # 2026-12-19: the export counts the zone vein research bought (7 after
             # Deepsea, 9 after Valley, 10 after Jungle): 11 = Volcano bought.
             'export_key': 'vein_researched_array', 'export_done_at': 11},
            # Owner 2026-12-11: platinizing (Obelisk 35) added but DISABLED ("Add it disabled"):
            # armed it would hold the Stone floors for hours (bars in the trillions). Platinize 1
            # seen 19:45: Stone veins 37698/100e3, Tin 18.0e12, Copper 10.8e12, Mithril 7.20e12,
            # Adamant 6.30e12, 2500 gems (wiki order; the statue is random, the cost row fixed).
            # Rows 2-9 follow the wiki table (docs/OBELISK_PLAN.md Stage D); add them when 1 is done.
            # Owner 2026-12-13 ~23:10: the costs are gathered by the star preference
            # (STAR_PREFER_ZONE stone_2_7), so the step only buys (farm: false, no holds);
            # once bought, star tracking goes to the deepest floors and the Veinmorpher
            # (its suits: Void + Elixir) goes back before Plenty.
            {'type': 'target_upgrade', 'name': 'Platinize Statue 1 (Stone)', 'page': 'construct_platinize',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Stone',
             'costs': '-,Tin,Copper,Mithril,Adamant,-', 'purchases': 1, 'min_charges': 1700,
             'check_every_s': 900, 'farm': False,
             'on_done': {'stars': {'STAR_PREFER_ZONE': 'deepest'}, 'bombs': {'PLENTY_FIRST': 'off'}}},
            # Owner 2026-12-17 ~18:40: "Add the next statue platinize as a target"; "just need
            # to farm singularity until it is finished then buy". Stats export 18:18: three
            # statues platinized (statue_0/6/7_set1 = 3), so this is the 4th: wiki row 4
            # Space 250k; Lunarium 8.22t, Earth-C-137 6.97t, Meteorite 6t, Singularity 5.22t;
            # 3250 gems. Farms (no `farm: False`): the unmet bar's best floor, then buys.
            {'type': 'target_upgrade', 'name': 'Platinize Statue 4 (Space)', 'page': 'construct_platinize',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Space',
             'costs': '-,Lunarium,Earth-C-137,Meteorite,Singularity,-', 'purchases': 1,
             'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-18 ~23:05: "Ensure remaining platinizing statues are set to be
            # built when resources permit". Stats export 19:35/20:47: 7 of 9 statues
            # platinized (statue_*_set1 = 3; statues 2 and 3 gilded only); the 7th (Deepsea,
            # Lapis-Twinklestone) was built by the owner. The cost row follows the count
            # (wiki order), so rows 8 and 9 remain. Buy-only (farm: False, like Platinize 1):
            # each buys once every cost box shows met and holds no floor or prestige; the
            # Statues tab shows only the next platinize, so 9 waits behind 8.
            # Row 8: Beach 650k veins; Sandcasium 3.18t, Clamite 2.92t, Thunderstone 2.66t,
            # Crabrock 2.48t; 4250 gems.
            {'type': 'target_upgrade', 'name': 'Platinize Statue 8 (Beach)', 'page': 'construct_platinize',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Beach',
             'costs': '-,Sandcasium,Clamite,Thunderstone,Crabrock,-', 'purchases': 1,
             'min_charges': 1700, 'check_every_s': 900, 'farm': False},
            # Row 9: Valley 850k veins (World 3), Tin 10q, Frostbite 3.47t, Icebloom 3.33t,
            # Pinguinus 3.08t; 4500 gems. Owner 2026-12-19 ~05:00: "Target resource collection
            # for the final statue (tin collection)": farms (no `farm: False`) the unmet bars'
            # best floor (Tin: floor 1, as the Plat Strat guide does), also while only the
            # gems are short (`gems_short_ok`; ~390 of 4500 after Platinize 8 at 04:01).
            # Owner 2026-12-19: the next two targets (Platinize 9, first queued here,
            # was moved to the end of the queue the same day). Read in game
            # 2026-12-19 11:3x (tests/data/targets/research_volcano_spawn_rate_unmet.png):
            # Research row "Volcano Vein Spawn Rate 2x": gems 419/900, Cyrogem
            # 5.07e9/8.75e9, Pinnaclite 3.21e9/8.75e9 (gem box first). The export's
            # vein_2x_spawn_array is 10 after Jungle, so 11 = bought.
            {'type': 'target_upgrade', 'name': 'Volcano Vein Spawn Rate 2x', 'page': 'construct_research',
             'row_template': 'workflows/targets/research_volcano_spawn_rate_tpl',
             'costs': '-,Cyrogem,Pinnaclite', 'purchases': 1, 'min_charges': 1700, 'check_every_s': 300,
             'gems_short_ok': True, 'export_key': 'vein_2x_spawn_array', 'export_done_at': 11,
             'export_max_age_s': 3600},
            # Monuments tab (tests/data/targets/monuments_world3_unmet.png): World 3
            # Monument, Valley veins 6.07e6/750e3, Jungle 137e3/750e3, Volcano
            # 7113/750e3, gems 419/7500 (Obelisk 42 reached). Veins only, so no
            # Plenty/Transmuter bank; the last short zone is farmed first (owner:
            # last missing resource), gems come meanwhile.
            {'type': 'target_upgrade', 'name': 'World 3 Monument', 'page': 'construct_monuments',
             'row_template': 'workflows/targets/monuments_build_cost_tpl', 'veins': 'Valley,Jungle,Volcano',
             'costs': '-,-,-,-', 'purchases': 1, 'min_charges': 0, 'check_every_s': 300,
             'gems_short_ok': True,
             # Built 2026-12-20 02:20:49 (the Build tap was followed by the full-screen
             # "WORLD 3 UNLOCKED!" celebration, so the purchase was not counted); the
             # export's worlds_unlocked was 2 before, so 3 = built.
             'export_key': 'worlds_unlocked', 'export_done_at': 3},
            # Owner 2026-12-16 (docs/UPGRADE_TARGETS.md): the page `upgrades`
            # target "Triple Contract Chance 17" (owner: level 15 reached 10:20,
            # then "boost the target to 17"; costs
            # Rafflenium + gold, arm at deepest floor 72). Calibrated 2026-12-16
            # at level 177: the w2_triple_contract icon crop (images/workflows/
            # menu/this_prestige/upgrades/rows/) and the Buy control at
            # (760, row top + 48) were measured on
            # tests/data/metrics/upgrades_w2_triple_contract_2_20.png.
            {'type': 'target_upgrade', 'name': 'Triple Contract Chance 17',
             'page': 'upgrades', 'row': 'w2_triple_contract', 'level': 17,
             'costs': 'Rafflenium', 'arm_floor': 72, 'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-16: "Add another target to reach level 20 of fuel save
            # chance", then "Make it lvl 15". World 2 row "Fuel Save Chance" (+0.15%/level, cap 50, unlocks at
            # player level 185), cost Infernite Bar + gold (wiki Upgrades; the bar icon
            # matches). Crop w2_fuel_save_chance from the live 11:39 scan (row 1/50,
            # tests/data/metrics/upgrades_w2_fuel_save_1_50.png). Queued behind Triple
            # Contract 17. Levels 2-15 ~3.1e10 Infernite (formula fitted to 291e6 at 2).
            # Owner 2026-12-16 ~13:45: "Switch fuel save chance goal to 13 (completed)".
            {'type': 'target_upgrade', 'name': 'Fuel Save Chance 13',
             'page': 'upgrades', 'row': 'w2_fuel_save_chance', 'level': 13,
             'costs': 'Infernite', 'arm_floor': 72, 'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-17: "Add a new upgrade target, like the one that
            # was for Triple Contract Chance. The new one is for Rainbow Vein
            # Chance, and it should mine on floor 70 to collect the ore
            # (because 71 has a speed penalty). Set target to 15 levels." World
            # 2 row "Rainbow Vein Chance" (+0.25%/level, cap 30, unlocks at
            # player level 195), cost Cyrogem Bar + gold (wiki Upgrades; live
            # frame at level 196: 4/30, Cyrogem 495e6/1.56e9, gold
            # 101e12/620e9). Crop w2_rainbow_vein_chance from that live frame
            # (tests/data/metrics/upgrades_w2_rainbow_vein_chance_4_30.png).
            # farm_floor 70: ore_map's best Cyrogem floor 71 drops Pinnaclite
            # 80% (game speed -25%). Owner 2026-12-17 ~16:30: "Switch Rainbow
            # Vein Chance target to 10 levels" (was 15).
            {'type': 'target_upgrade', 'name': 'Rainbow Vein Chance 10',
             'page': 'upgrades', 'row': 'w2_rainbow_vein_chance', 'level': 10,
             'costs': 'Cyrogem', 'farm_floor': 70, 'arm_floor': 72,
             'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-18: "Add a target for the final w2 upgrade, rainbow floor
            # multi. Target L10." World 2 row "Rainbow Floor Multi" (unlocks at player
            # level 200, reached 2026-12-18 ~21:10; Pinnaclite Bar + gold,
            # docs/OBELISK_PLAN.md). Farms ore_map's best Pinnaclite floor (72).
            # Crop w2_rainbow_floor_multi from the 21:28 live scan (row 4/40, Pinnaclite
            # 3.49e9/2.23e9; tests/data/metrics/upgrades_w2_rainbow_floor_multi_4_40.png).
            {'type': 'target_upgrade', 'name': 'Rainbow Floor Multi 10',
             'page': 'upgrades', 'row': 'w2_rainbow_floor_multi', 'level': 10,
             'costs': 'Pinnaclite', 'arm_floor': 72,
             'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-18 ~22:40: "target floor 61 for mining until the current
            # [challenge] is complete (it can be interrupted for star buffs)". A challenge
            # target like the Demonite one: farms Macawrock's best floor (61, with Cocore)
            # with Plenty on auto-fire, yields to star buffs, done at the yellow menu dot.
            {'type': 'target_upgrade', 'name': 'Challenge: mine floor 61', 'page': 'challenge',
             'costs': 'Macawrock', 'purchases': 1, 'min_charges': 300, 'check_every_s': 300},
            # Owner 2026-12-20: "Add targets for the pickaxe upgrades on world 3, and
            # also the first w3 pickaxe damage upgrade" (each to 10; owner choices:
            # Workshop W3 Pickaxe Damage and the All Worlds Upgrade Pickaxe row). "After
            # those are done the bot should continue delving floors to the end of W3"
            # (settings STAR_CHASE_FROM_FLOOR 102: progression climbs before following
            # stars). Measured on the 2026-12-20 frames (tests/data/metrics/
            # upgrades_w3_pickaxe_damage_0.png, upgrades_all_pickaxe_92_171.png,
            # tests/data/targets/workshop_w3_pickaxe_damage_0_33.png):
            # - Upgrades World 3 row 1 "Pickaxe Damage" (+0.04x, cap 50, level 205):
            #   level 0, Omeletite 1.13e9/8.07e9 (egg icon), gold 149e15/200e12. Omeletite
            #   80% on floor 73 ("Health +600%").
            # - Upgrade Pickaxe (All Worlds, 92/171): one bar cost, Omeletite
            #   1.13e9/53.7e9 (the pickaxe takes the current world's first ore), no gold.
            #   "10" read as ten more levels: 102.
            # - Workshop World 3 "Pickaxe Damage" (+0.08x, 0/33): Arcusite, Phalanxite,
            #   Guardium 5.10e12 / 4.10e12 / 3.10e12 at level 1, x1.2 per level (wiki
            #   Workshop/Costs; the level-1 amounts and the Bomb Damage row's
            #   Omeletite/Resinite/Impactium icons match the game). Levels 1-10: ~1.3e14 /
            #   1.1e14 / 8.0e13. Guardium is farmed first (last missing, 50% on 84), so it
            #   waits for the climb to floor 84.
            # Owner 2026-12-20 ~08:30: Upgrade Pickaxe first ("This one first please").
            # Owner ~11:35: the "tier 7" covers this one too: 92 + 7 = 99.
            # Owner ~11:40: the All Worlds row "does a couple of upgrades per resource,
            # for all resources" (92-94 Omeletite, 95 Resinite 10.6e9/59.6e9). The buy
            # reads the row's own have/need line; the name only picks the farm floor:
            # floor 76 is Resinite/Impactium 50/50 (the next resource is likely
            # Impactium), reached by the climb.
            # 2026-12-21: from 98 the row shows a white horn icon, not the orange
            # Resinite bar (23.4e9/42.5e9 flat for 2 h while farming 76). The
            # resource after Resinite is Impactium or (the horn) Tricerastone;
            # floor 77 drops both (ore_map 77: Impactium / Tricerastone).
            # Owner 2026-12-21: "That always changes, through every resource":
            # the bot reads the bar off the row's cost icon (targets.step_costs);
            # `costs` only stands until the first read, and no farm_floor.
            # Owner 2026-12-22: "should be done for any open floor" (choice "Both"):
            # farm it to the row's cap 171, but while the floor for its current
            # resource is not open the next target farms (skip_unreached).
            # 'Upgrade Pickaxe 99' was reached on 2026-12-21.
            {'type': 'target_upgrade', 'name': 'Upgrade Pickaxe 171',
             'page': 'upgrades', 'row': 'all_upgrade_pickaxe', 'level': 171,
             'costs': 'Tricerastone', 'arm_floor': 73, 'min_charges': 1700,
             'check_every_s': 300, 'skip_unreached': True},
            # Owner 2026-12-20 ~10:10: "Lower target for w3 upgrades to tier 7 from 10"
            # (both World 3 rows; Upgrade Pickaxe 102 is the All Worlds row, unchanged).
            {'type': 'target_upgrade', 'name': 'W3 Pickaxe Damage 7',
             'page': 'upgrades', 'row': 'w3_pickaxe_damage', 'level': 7,
             'costs': 'Omeletite', 'arm_floor': 73, 'min_charges': 1700, 'check_every_s': 300},
            # Owner 2026-12-20: all three Workshop World 3 rows in batches of 5
            # (replaces "Workshop W3 Pickaxe Damage 7", nothing bought on it yet).
            *_workshop_w3_batches(),
            # Owner 2026-12-19: Platinize 9 moved to the end of the queue (after the
            # Volcano Vein Spawn Rate 2x and World 3 Monument targets).
            {'type': 'target_upgrade', 'name': 'Platinize Statue 9 (Valley)', 'page': 'construct_platinize',
             'row_template': 'workflows/targets/statues_gem_icon_tpl', 'veins': 'Valley',
             'costs': '-,Tin,Frostbite,Icebloom,Pinguinus,-', 'purchases': 1,
             'min_charges': 1700, 'check_every_s': 300, 'gems_short_ok': True},
        ],
    },
    'catch_stars': {
        'description': 'Off by default: features/stars.py catches stars without the action lock. Kept for manual runs: three frames 0.25 s apart on the mine, tap moving gold pickups',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'every_s': 5, 'variance_pct': 0}],
        'log_level': 'UI',
        'log_level_busy': 'UI',
        'log_level_step': 'UI',
        'name': 'Catch moving stars',
        'order': 2,
        'steps': [
            {'type': 'catch_moving', 'kind': 'stars'},
        ],
    },
    'bomb_basic_rotation_all': {
        'description': 'Bomb panel: one pass of Battery, Gem, Cherry, Battery, D20 (each Fire All), then Chain, Infinity, Basic and Mega above the excess count (settings BOMB_EXCESS); reopens the panel only when it was closed',
        'yield_urgent': True,   # gives way to Grainbow between taps (owner 2026-12-05)
        'enabled_default': True,
        'inactive': False,
        'triggers': [{'every_s': 600}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Bomb-Rotation',
        'order': 10,
        'steps': [
            _close_menu('close a menu left open (it hides the bomb panel)'),
            {'type': 'if', 'on_missing_template': 'false', 'note': 'open the panel if it is closed, and close it again afterwards',
             'branches': [{'condition': {'kind': 'template_visible', 'template': 'bomb_interface/bombinterface_closed_tpl',
                                         'roi': [740, 1206, 893, 1469], 'threshold': 0.85},
                           'steps': [
                               {'type': 'click_template', 'note': 'open the bomb panel (cauldron)',
                                'template': 'bomb_interface/bombinterface_closed_tpl', 'roi': [740, 1206, 893, 1469],
                                'threshold': 0.85, 'sleep_after': 1.0},
                               {'type': 'call_workflow', 'target': 'bomb_rotation_fire'},
                               {'type': 'click_template', 'note': 'close the bomb panel again',
                                'template': 'bomb_interface/bombinterface_opened_tpl', 'roi': [740, 1206, 893, 1469],
                                'threshold': 0.85, 'optional': True, 'sleep_after': 0.3},
                           ]}],
             'else_steps': [{'type': 'call_workflow', 'target': 'bomb_rotation_fire'}]},
        ],
    },
    'bomb_rotation_fire': {
        'description': 'Helper for Bomb-Rotation (panel open, Fire All mode): one pass of Battery, Gem, Cherry, Battery, D20, then Chain when above the excess count (settings BOMB_EXCESS; owner 2026-12-06, after D20 since 2026-12-08), and Infinity (owner 2026-12-11), Basic and Mega (owner 2026-12-15) likewise (owner 2026-12-03: less lock time, the next run takes the rest)',
        'yield_urgent': True,   # gives way to Grainbow between taps (owner 2026-12-05)
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Bomb-Rotation: fire',
        'order': 11,
        'steps': [
            {'type': 'read_metrics', 'note': 'charge counts before firing (metrics)', 'kind': 'bombs'},
            {'type': 'read_metrics', 'note': 'gems before the bombs', 'kind': 'gems', 'label': 'before_bombs'},
            {'type': 'call_workflow', 'note': 'the rotation needs Fire All mode (the button cycles Fire All / rapid / slow)',
             'target': 'bomb_fire_mode_all'},
            # One pass (owner 2026-12-03): Cherry makes the next bombs free and
            # Battery refills; the refills left over are spent by the next run
            # (no capacity pressure). Until then three passes and a Battery first.
            {'type': 'call_workflow', 'target': 'bomb_gem_chain'},
            {'type': 'if', 'on_missing_template': 'false', 'note': 'chain: above the excess count (settings BOMB_EXCESS; owner 2026-12-06: always, not gated by BOMB_EXCESS_CLEAR); after D20 (owner 2026-12-08: Battery first spends any free Cherry charges; was first since 2026-12-06 for the Grainbow yield, now off)',
             'branches': [{'condition': {'kind': 'bomb_count_gt', 'bomb': 'chain', 'value': 'excess'}, 'steps': [
                 {'type': 'click_template', 'verify_selected': True, 'note': 'select the Chain bomb', 'template': 'bomb_interface/chain_bomb_tpl',
                  'roi': [100, 1080, 740, 1290], 'threshold': 0.85, 'sleep_after': 0.5},
                 {'type': 'click_template', 'note': 'Fire All: first tap arms (orange), second fires every charge',
                  'template': 'bomb_interface/fire_all_bomb_tpl', 'roi': [585, 1349, 733, 1464], 'threshold': 0.85,
                  'clicks': 2, 'click_interval_s': 0.5, 'sleep_after': 1.0},
             ]}]},
            {'type': 'if', 'on_missing_template': 'false', 'note': 'basic: above the excess count (settings BOMB_EXCESS; owner 2026-12-15: back in the rotation like Chain and Infinity, not gated by BOMB_EXCESS_CLEAR)',
             'branches': [{'condition': {'kind': 'bomb_count_gt', 'bomb': 'basic', 'value': 'excess'}, 'steps': [
                 {'type': 'click_template', 'verify_selected': True, 'note': 'select the Basic bomb', 'template': 'bomb_interface/basic_bomb_tpl',
                  'roi': [100, 1080, 740, 1290], 'threshold': 0.85, 'sleep_after': 0.5},
                 {'type': 'click_template', 'note': 'Fire All: first tap arms (orange), second fires every charge',
                  'template': 'bomb_interface/fire_all_bomb_tpl', 'roi': [585, 1349, 733, 1464], 'threshold': 0.85,
                  'clicks': 2, 'click_interval_s': 0.5, 'sleep_after': 1.0},
             ]}]},
            {'type': 'if', 'on_missing_template': 'false', 'note': 'mega: above the excess count (settings BOMB_EXCESS; owner 2026-12-15: back in the rotation like Chain and Infinity, not gated by BOMB_EXCESS_CLEAR)',
             'branches': [{'condition': {'kind': 'bomb_count_gt', 'bomb': 'mega', 'value': 'excess'}, 'steps': [
                 {'type': 'click_template', 'verify_selected': True, 'note': 'select the Megabomb', 'template': 'bomb_interface/mega_bomb_tpl',
                  'roi': [100, 1080, 740, 1290], 'threshold': 0.85, 'sleep_after': 0.5},
                 {'type': 'click_template', 'note': 'Fire All: first tap arms (orange), second fires every charge',
                  'template': 'bomb_interface/fire_all_bomb_tpl', 'roi': [585, 1349, 733, 1464], 'threshold': 0.85,
                  'clicks': 2, 'click_interval_s': 0.5, 'sleep_after': 1.0},
             ]}]},
            {'type': 'if', 'on_missing_template': 'false', 'note': 'infinity: above the excess count (settings BOMB_EXCESS; owner 2026-12-11: back in the rotation like Chain, not gated by BOMB_EXCESS_CLEAR)',
             'branches': [{'condition': {'kind': 'bomb_count_gt', 'bomb': 'infinity', 'value': 'excess'}, 'steps': [
                 {'type': 'click_template', 'verify_selected': True, 'note': 'select the Infinity bomb', 'template': 'bomb_interface/infinity_bomb_tpl',
                  'roi': [100, 1080, 740, 1290], 'threshold': 0.85, 'sleep_after': 0.5},
                 {'type': 'click_template', 'note': 'Fire All: first tap arms (orange), second fires every charge',
                  'template': 'bomb_interface/fire_all_bomb_tpl', 'roi': [585, 1349, 733, 1464], 'threshold': 0.85,
                  'clicks': 2, 'click_interval_s': 0.5, 'sleep_after': 1.0},
             ]}]},
            {'type': 'read_metrics', 'note': 'gems after the bombs (records gems_from_bombs)', 'kind': 'gems',
             'label': 'after_bombs'},
        ],
    },
    'grainbow_fire': {
        'description': 'Grainbow hunting on cheap floors (owner 2026-12-04; switch on to hunt): up to BOMB_GRAINBOW_MAX_FLOOR the floor manager keeps auto-fire off and the drone pause mode on (BOMB_GRAINBOW_PAUSE_MODE). The stars watcher queues this run when a rainbow floor stays frozen (drones paused): Transmuter 0.6 s, Plenty 0.6 s (auto-fire, never Fire All), then only while the rainbow stays: Infinity on auto-fire + alternating centre holds until it is gone; after 60 s the pause mode goes off for 3 min. Every instance is logged ([GRAINBOW], metric grainbow). Game option "Make Transmuter Bomb Do No Damage" should be on.',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'every_s': 600}],
        'log_level': 'TXT',
        'log_level_busy': None,
        'log_level_step': 'TXT',
        'name': 'Grainbow: hunt on cheap floors',
        'order': 14,
        'steps': [
            _close_menu('close a menu left open (it hides the bomb panel)'),
            {'type': 'grainbow'},
        ],
    },
    'bomb_spend_cherry': {
        'description': 'Fire All Battery bombs to spend free Cherry charges (queued by the transmute hold when the panel counts turn green, owner 2026-12-19; by Founders until 2026-12-14); opens and closes the bomb panel only when it was closed',
        'yield_urgent': True,   # gives way to Grainbow between taps (owner 2026-12-05)
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Bombs: spend Cherry charges',
        'order': 13,
        'steps': [
            _close_menu('close a menu left open (it hides the bomb panel)'),
            {'type': 'if', 'on_missing_template': 'false',
             'branches': [{'condition': {'kind': 'template_visible', 'template': 'bomb_interface/bombinterface_closed_tpl',
                                         'roi': [740, 1206, 893, 1469], 'threshold': 0.85},
                           'steps': [
                               {'type': 'click_template', 'note': 'open the bomb panel (cauldron)',
                                'template': 'bomb_interface/bombinterface_closed_tpl', 'roi': [740, 1206, 893, 1469],
                                'threshold': 0.85, 'sleep_after': 1.0},
                               {'type': 'call_workflow', 'note': 'the rotation needs Fire All mode',
                                'target': 'bomb_fire_mode_all'},
                               {'type': 'bomb_chain', 'bombs': 'battery'},
                               {'type': 'click_template', 'note': 'close the bomb panel again',
                                'template': 'bomb_interface/bombinterface_opened_tpl', 'roi': [740, 1206, 893, 1469],
                                'threshold': 0.85, 'optional': True, 'sleep_after': 0.3},
                           ]}],
             'else_steps': [
                 {'type': 'call_workflow', 'note': 'the rotation needs Fire All mode',
                  'target': 'bomb_fire_mode_all'},
                 {'type': 'bomb_chain', 'bombs': 'battery'},
             ]},
        ],
    },
    'buff_totem': {
        'description': 'Chaos Totem reaction (owner 2026-12-10): the buff zone watcher (features/buff_zone.py) queues this when a Bomb Recharge buff (Elixir 10x, lootbug) shows in the left buff column. Uses exactly one Chaos Totem first (works with ITEMS_ENABLED off, ignores the item throttle; a running Chaos Totem is never reused), then reads the bomb charge counts right after it (buffzone_before = t0) and 20 s later (buffzone_after); the difference is the recharge during the buff. Every step logs [BUFFZONE] / metrics bombs_buffzone_before.* and bombs_buffzone_after.*; this is the in-game test that item and Elixir recharge multiply.',
        'yield_urgent': True,
        'enabled_default': True,
        'triggers': [
            {'watcher': 'buff_bomb_recharge', 'priority': 'urgent', 'expires_s': 45.0, 'cooldown_s': 30.0},
        ],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Buff zone: Chaos Totem on Bomb Recharge',
        'order': 16,
        'steps': [
            _close_menu('close a menu left open (it hides the bomb panel)'),
            {'type': 'click_template', 'note': 'close the bomb panel if open (the bag needs the mine)',
             'template': 'bomb_interface/bombinterface_opened_tpl', 'roi': [740, 1206, 893, 1469],
             'threshold': 0.85, 'optional': True, 'sleep_after': 0.5},
            {'type': 'use_items', 'note': 'exactly one Chaos Totem first (owner: as fast as practical), whatever ITEMS_ENABLED says',
             'items': 'chaos_totem', 'ignore_items_enabled': True, 'ignore_throttle': True},
            {'type': 'click_template', 'note': 'open the bomb panel',
             'template': 'bomb_interface/bombinterface_closed_tpl', 'roi': [740, 1206, 893, 1469],
             'threshold': 0.85, 'optional': True, 'sleep_after': 1.0},
            {'type': 'read_metrics', 'note': 'bomb charges just after the totem (t0)', 'kind': 'bombs',
             'label': 'buffzone_before'},
            {'type': 'wait', 'note': 'let the multiplied recharge tick', 'seconds': 20},
            {'type': 'read_metrics', 'note': 'bomb charges after the totem', 'kind': 'bombs',
             'label': 'buffzone_after'},
            {'type': 'click_template', 'note': 'close the bomb panel again',
             'template': 'bomb_interface/bombinterface_opened_tpl', 'roi': [740, 1206, 893, 1469],
             'threshold': 0.85, 'optional': True, 'sleep_after': 0.3},
        ],
    },
    'bomb_gem_chain': {
        'description': 'Helper: Fire All on Battery, Gem, Cherry, Battery again and D20 in that order (owner 2026-12-04: the free bombs from the Cherry go to the Battery)',
        'yield_urgent': True,   # gives way to Grainbow between taps (owner 2026-12-05)
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Bomb-Rotation: gem chain',
        'order': 12,
        'steps': [
            # Owner 2026-12-04 14:10: Battery -> Gem -> Cherry -> Battery -> D20. Each fired
            # Cherry makes the next bomb free; firing Battery again right after the Cherry
            # puts those free bombs on the Battery (cap growth) instead of the next Gem pass.
            # Owner 2026-12-05: one bomb_chain step (one screenshot locates every slot and
            # Fire All; the only wait is the verified selection; was 10 steps, ~18 s).
            {'type': 'bomb_chain', 'bombs': 'battery,gem,cherry,battery,d20'},
        ],
    },
    'bomb_fire_mode_all': {
        'description': 'Helper: the rotation needs the bomb panel in Fire All mode. The mode button at about (658,1328) cycles Fire All / rapid / slow and can be left elsewhere by a manual session or a game restart, which makes fire_all_bomb_tpl miss and aborts the rotation. Clicks a visible slow or rapid mode icon, twice at most; a no-op in Fire All. The two rounds end in Fire All for either cycle direction.',
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Bomb-Rotation: ensure Fire All',
        'order': 15,
        'steps': [
            # The mode icon shows the current mode: mushroom = Fire All,
            # turtle = slow, rabbit = rapid. A click cycles to the next mode.
            # The slow, rapid, slow, rapid order reaches Fire All from any
            # starting mode whichever way the cycle turns, and stops clicking
            # once the icon no longer matches.
            {'type': 'if', 'note': 'not Fire All: click the mode button once (round 1)',
             'branches': [{'condition': {'kind': 'template_visible', 'template': 'bomb_interface/mode/slow_mode_tpl',
                                         'roi': [590, 1290, 740, 1370], 'threshold': 0.8},
                           'steps': [{'type': 'click_template', 'note': 'switch the fire mode',
                                      'template': 'bomb_interface/mode/slow_mode_tpl', 'roi': [590, 1290, 740, 1370],
                                      'threshold': 0.8, 'optional': True, 'sleep_after': 0.6}]}]},
            {'type': 'if', 'note': 'not Fire All: click the mode button once (round 1)',
             'branches': [{'condition': {'kind': 'template_visible', 'template': 'bomb_interface/mode/rapid_mode_tpl',
                                         'roi': [590, 1290, 740, 1370], 'threshold': 0.8},
                           'steps': [{'type': 'click_template', 'note': 'switch the fire mode',
                                      'template': 'bomb_interface/mode/rapid_mode_tpl', 'roi': [590, 1290, 740, 1370],
                                      'threshold': 0.8, 'optional': True, 'sleep_after': 0.6}]}]},
            {'type': 'if', 'note': 'not Fire All: click the mode button once (round 2)',
             'branches': [{'condition': {'kind': 'template_visible', 'template': 'bomb_interface/mode/slow_mode_tpl',
                                         'roi': [590, 1290, 740, 1370], 'threshold': 0.8},
                           'steps': [{'type': 'click_template', 'note': 'switch the fire mode',
                                      'template': 'bomb_interface/mode/slow_mode_tpl', 'roi': [590, 1290, 740, 1370],
                                      'threshold': 0.8, 'optional': True, 'sleep_after': 0.6}]}]},
            {'type': 'if', 'note': 'not Fire All: click the mode button once (round 2)',
             'branches': [{'condition': {'kind': 'template_visible', 'template': 'bomb_interface/mode/rapid_mode_tpl',
                                         'roi': [590, 1290, 740, 1370], 'threshold': 0.8},
                           'steps': [{'type': 'click_template', 'note': 'switch the fire mode',
                                      'template': 'bomb_interface/mode/rapid_mode_tpl', 'roi': [590, 1290, 740, 1370],
                                      'threshold': 0.8, 'optional': True, 'sleep_after': 0.6}]}]},
        ],
    },
    'buy_drone_points': {
        'description': '',
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'buy drone points',
        'order': 80,
        'steps': [
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [388, 1470, 503, 1550],
                'sleep_after': 0.3,
                'template': 'menu/main_menu_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [0, 0, 900, 1600],
                'sleep_after': 0.3,
                'template': 'menu/permanent/drones_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [0, 0, 900, 1600],
                'sleep_after': 0.3,
                'template': 'menu/permanent/drones/nav/Upgrades_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'area': [0],
                'count': None,
                'count_interval_s': None,
                'direction': 'down',
                'distance_px': None,
                'duration_ms': None,
                'note': '',
                'sleep_after': 0.3,
                'speed': 'mid',
                'type': 'swipe',
            },
            {
                '_disabled': False,
                'count': None,
                'count_interval_s': None,
                'jitter': 4,
                'note': '',
                'roi': [370, 226, 525, 299],
                'sleep_after': 0.3,
                'type': 'tap_roi',
            },
        ],
    },
    'change_drone_one': {
        'description': 'Switch Drone to chain bomber, drop bomb bear (maybe a step for rainbow-floor?)',
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Switch Drone (choose Chain Bomber)',
        'order': 40,
        'steps': [
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [375, 1451, 528, 1574],
                'sleep_after': 0.3,
                'template': 'menu/main_menu_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [180, 184, 788, 524],
                'sleep_after': 0.3,
                'template': 'menu/permanent/drones_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [248, 1317, 635, 1505],
                'sleep_after': 0.3,
                'template': 'menu/permanent/drones/nav/Suits_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [30, 272, 873, 722],
                'sleep_after': 0.2,
                'template': 'menu/permanent/drones/BombBear_tpl',
                'threshold': 0.75,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [30, 272, 873, 722],
                'sleep_after': 0.2,
                'template': 'menu/permanent/drones/ChainBomber_tpl',
                'threshold': 0.75,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [415, 1444, 715, 1571],
                'sleep_after': 0.1,
                'template': 'pins/close_pin_tpl',
                'threshold': 0.75,
                'type': 'click_template',
                'use_prev_screenshot': True,
            },
        ],
    },
    'change_drone_two': {
        'description': 'Switch Drone back to BombBear, drop Chainbomber (maybe a step for rainbow-floor?)',
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Switch Drone (choose BombBear)',
        'order': 50,
        'steps': [
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [375, 1451, 528, 1574],
                'sleep_after': 0.3,
                'template': 'menu/main_menu_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [180, 184, 788, 524],
                'sleep_after': 0.3,
                'template': 'menu/permanent/drones_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [248, 1317, 635, 1505],
                'sleep_after': 0.3,
                'template': 'menu/permanent/drones/nav/Suits_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [30, 272, 873, 722],
                'sleep_after': 0.2,
                'template': 'menu/permanent/drones/ChainBomber_tpl',
                'threshold': 0.75,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [30, 272, 873, 722],
                'sleep_after': 0.2,
                'template': 'menu/permanent/drones/BombBear_tpl',
                'threshold': 0.75,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [415, 1444, 715, 1571],
                'sleep_after': 0.1,
                'template': 'pins/close_pin_tpl',
                'threshold': 0.75,
                'type': 'click_template',
                'use_prev_screenshot': True,
            },
        ],
    },
    'example_use_item': {
        'description': 'uses Apple 1x (demo) can be deleted/deactivated',
        'enabled_default': False,
        'inactive': True,
        'triggers': [],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'Example Use Item (Apple)',
        'order': 60,
        'steps': [
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': True,
                'roi': [735, 1289, 890, 1491],
                'sleep_after': 0.3,
                'template': 'item_interface/nav/item_interface_closed_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [85, 1096, 725, 1321],
                'sleep_after': 0.3,
                'template': 'item_interface/Apple_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [85, 1096, 725, 1321],
                'sleep_after': 0.1,
                'template': 'item_interface/nav/use_item_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': True,
            },
        ],
    },
    'level_up_early_game': {
        'description': 'early craft bars → upgrade → contracts',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'every_s': 60}],
        'log_level': None,
        'log_level_busy': None,
        'log_level_step': None,
        'name': 'upgrades & contracts - early game',
        'order': 100,
        'steps': [
            {
                '_disabled': False,
                'branches': [
                    {
                        'condition': {
                            'kind': 'level_lte',
                            'roi': [0, 0, 900, 1600],
                            'template': 'bomb_interface/basic_bomb_tpl',
                            'threshold': 0.8,
                            'value': 100,
                        },
                        'steps': [
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [10, 769, 890, 1579],
                                'sleep_after': 0.3,
                                'template': 'menu/main_menu_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': False,
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [10, 769, 890, 1579],
                                'sleep_after': 0.3,
                                'template': 'menu/this_prestige/craft_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': False,
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'jitter': 4,
                                'note': '',
                                'roi': [570, 1407, 700, 1452],
                                'sleep_after': 0.1,
                                'type': 'tap_roi',
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'jitter': 4,
                                'note': '',
                                'roi': [570, 1407, 700, 1452],
                                'sleep_after': 0.1,
                                'type': 'tap_roi',
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [10, 769, 890, 1579],
                                'sleep_after': 0.3,
                                'template': 'menu/main_menu_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': True,
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [10, 769, 890, 1579],
                                'sleep_after': 0.3,
                                'template': 'menu/this_prestige/upgrades_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': False,
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'jitter': 4,
                                'note': '',
                                'roi': [733, 1407, 803, 1457],
                                'sleep_after': 0.1,
                                'type': 'tap_roi',
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'jitter': 4,
                                'note': '',
                                'roi': [733, 1407, 803, 1457],
                                'sleep_after': 0.1,
                                'type': 'tap_roi',
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [10, 769, 890, 1579],
                                'sleep_after': 0.3,
                                'template': 'menu/main_menu_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': True,
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [0, 0, 900, 1600],
                                'sleep_after': 0.3,
                                'template': 'menu/this_prestige/contracts_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': False,
                            },
                            {
                                '_disabled': False,
                                'area': [0],
                                'count': None,
                                'count_interval_s': None,
                                'direction': 'down',
                                'distance_px': None,
                                'duration_ms': 2000,
                                'note': '',
                                'sleep_after': 0.3,
                                'speed': 'mid',
                                'type': 'swipe',
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 2,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': True,
                                'roi': [703, 425, 843, 1387],
                                'sleep_after': 0,
                                'template': 'menu/this_prestige/contracts/c_level_up_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': False,
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [10, 769, 890, 1579],
                                'sleep_after': 0,
                                'template': 'pins/close_pin_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': True,
                            },
                        ],
                    },
                ],
                'else_steps': None,
                'note': '',
                'on_missing_template': 'false',
                'sleep_after': 0,
                'type': 'if',
            },
        ],
    },
    'rainbow_floor_bombs': {
        'description': 'Rainbow Floor? → fire transmute + plenty bomb + basic bomb → swipe (req. drones paused). Want to change drones for $$? →enable substeps!',
        'enabled_default': False,
        'inactive': False,
        'triggers': [{'every_s': 30, 'variance_pct': 0}],
        'log_level': 'TXT',
        'log_level_busy': 'TXT',
        'log_level_step': 'TXT',
        'name': 'Rainbow-Floor Bombs',
        'order': 30,
        'steps': [
            {
                '_disabled': False,
                'hue_buckets': 12,
                'min_hue_buckets': 5,
                'min_hue_entropy': 1.5,
                'min_pixels_per_bucket': 200,
                'min_sat_pixels': 40000,
                'note': '',
                'optional': False,
                'roi': [115, 269, 813, 1041],
                'sat_min': 180,
                'sleep_after': 0.3,
                'type': 'rainbow_check',
                'use_prev_screenshot': False,
                'val_min': 150,
            },
            {
                '_disabled': True,
                'note': '',
                'sleep_after': 0.3,
                'target': 'change_drone_one',
                'type': 'call_workflow',
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': True,
                'roi': [763, 1239, 873, 1366],
                'sleep_after': 0.3,
                'template': 'bomb_interface/bombinterface_closed_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': '',
                'offset_x': 0,
                'offset_y': 0,
                'optional': False,
                'roi': [103, 1102, 720, 1285],
                'sleep_after': 0.3,
                'template': 'bomb_interface/transmute_bomb_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': False,
            },
            {
                '_disabled': False,
                'branches': [
                    {
                        'condition': {
                            'kind': 'template_visible',
                            'roi': [0, 0, 900, 1600],
                            'template': 'bomb_interface/mode/fireall_mode_tpl',
                            'threshold': 0.8,
                        },
                        'steps': [
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [0, 0, 900, 1600],
                                'sleep_after': 0.3,
                                'template': 'bomb_interface/mode/fireall_mode_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': False,
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'hold_ms': None,
                                'jitter': 6,
                                'note': '',
                                'sleep_after': 0.3,
                                'type': 'tap_xy',
                                'x': 653,
                                'y': 1417,
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [103, 1102, 720, 1285],
                                'sleep_after': 0.3,
                                'template': 'bomb_interface/plenty_bomb_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': True,
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'hold_ms': None,
                                'jitter': 6,
                                'note': '',
                                'sleep_after': 0,
                                'type': 'tap_xy',
                                'x': 653,
                                'y': 1417,
                            },
                            {
                                '_disabled': False,
                                'click_interval_s': 0.5,
                                'clicks': 1,
                                'hold_ms': None,
                                'jitter': 4,
                                'note': '',
                                'offset_x': 0,
                                'offset_y': 0,
                                'optional': False,
                                'roi': [103, 1102, 720, 1285],
                                'sleep_after': 0,
                                'template': 'bomb_interface/basic_bomb_tpl',
                                'threshold': 0.8,
                                'type': 'click_template',
                                'use_prev_screenshot': True,
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'hold_ms': None,
                                'jitter': 6,
                                'note': '',
                                'sleep_after': 0,
                                'type': 'tap_xy',
                                'x': 653,
                                'y': 1417,
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'jitter': 6,
                                'note': '',
                                'roi': [630, 1317, 690, 1345],
                                'sleep_after': 0.3,
                                'type': 'tap_roi',
                            },
                            {
                                '_disabled': False,
                                'count': None,
                                'count_interval_s': None,
                                'jitter': 6,
                                'note': '',
                                'roi': [630, 1317, 690, 1345],
                                'sleep_after': 0.3,
                                'type': 'tap_roi',
                            },
                        ],
                    },
                ],
                'else_steps': [
                    {
                        '_disabled': False,
                        'count': None,
                        'count_interval_s': None,
                        'hold_ms': None,
                        'jitter': 6,
                        'note': '',
                        'sleep_after': 0.3,
                        'type': 'tap_xy',
                        'x': 653,
                        'y': 1417,
                    },
                    {
                        '_disabled': False,
                        'click_interval_s': 0.5,
                        'clicks': 1,
                        'hold_ms': None,
                        'jitter': 4,
                        'note': '',
                        'offset_x': 0,
                        'offset_y': 0,
                        'optional': False,
                        'roi': [103, 1102, 720, 1285],
                        'sleep_after': 0.3,
                        'template': 'bomb_interface/plenty_bomb_tpl',
                        'threshold': 0.8,
                        'type': 'click_template',
                        'use_prev_screenshot': True,
                    },
                    {
                        '_disabled': False,
                        'count': None,
                        'count_interval_s': None,
                        'hold_ms': None,
                        'jitter': 6,
                        'note': '',
                        'sleep_after': 0.3,
                        'type': 'tap_xy',
                        'x': 653,
                        'y': 1417,
                    },
                    {
                        '_disabled': False,
                        'click_interval_s': 0.5,
                        'clicks': 1,
                        'hold_ms': None,
                        'jitter': 4,
                        'note': '',
                        'offset_x': 0,
                        'offset_y': 0,
                        'optional': False,
                        'roi': [103, 1102, 720, 1285],
                        'sleep_after': 0,
                        'template': 'bomb_interface/basic_bomb_tpl',
                        'threshold': 0.8,
                        'type': 'click_template',
                        'use_prev_screenshot': True,
                    },
                    {
                        '_disabled': False,
                        'count': None,
                        'count_interval_s': None,
                        'hold_ms': None,
                        'jitter': 6,
                        'note': '',
                        'sleep_after': 0,
                        'type': 'tap_xy',
                        'x': 653,
                        'y': 1417,
                    },
                ],
                'note': '',
                'on_missing_template': 'false',
                'sleep_after': 0.3,
                'type': 'if',
            },
            {
                '_disabled': False,
                'click_interval_s': 0.5,
                'clicks': 1,
                'hold_ms': None,
                'jitter': 4,
                'note': 'close bomb interface',
                'offset_x': 0,
                'offset_y': 0,
                'optional': True,
                'roi': [740, 1206, 893, 1469],
                'sleep_after': 0,
                'template': 'bomb_interface/bombinterface_opened_tpl',
                'threshold': 0.8,
                'type': 'click_template',
                'use_prev_screenshot': True,
            },
            {
                '_disabled': False,
                'duration_s': 3,
                'max_step_px': 90,
                'note': '',
                'roi': [450, 410, 720, 1012],
                'sleep_after': 0.1,
                'step_ms': 150,
                'type': 'hold_and_wiggle',
            },
            {
                '_disabled': False,
                'duration_s': 3,
                'max_step_px': 90,
                'note': '',
                'roi': [170, 286, 533, 734],
                'sleep_after': 0.1,
                'step_ms': 150,
                'type': 'hold_and_wiggle',
            },
            {
                '_disabled': True,
                'note': '',
                'sleep_after': 0.3,
                'target': 'change_drone_two',
                'type': 'call_workflow',
            },
        ],
    },
}





# =========== Apply user_workflows.json overrides ===========
_DEFAULT_WORKFLOWS = copy.deepcopy(WORKFLOWS)

# Converted worker workflows took their startup choice from a startup_defaults
# key. features/workflows.seed_saved_auto reads these tuples, and
# load_workflow_definitions restores a missing shipped definition in a saved
# user_workflows.json collection from an older version.
WORKER_AUTO_SEEDS = {
    "founders": ("FOUNDERS_ENABLED", False),
    "lootbug": ("lootbug_enabled", False),
    "freebies": ("freebies_enabled", False),
    "notices": ("NOTICES_ENABLED", False),
}


def max_if_depth():
    """settings.WORKFLOWS_MAX_IF_DEPTH (levels of nested if steps), default 3."""
    try:
        from config import settings
        return int(getattr(settings, "WORKFLOWS_MAX_IF_DEPTH", 3))
    except Exception:
        return 3


def _translate_old_workflow(slug, workflow):
    """Translate one pre-triggers definition in place (docs/WATCHERS_PROPOSAL.md).

    `inactive` or an old `manual_only` field gives no timer; otherwise the old
    interval fields become the timer trigger, except when the shipped workflow
    has watcher triggers and no timer. The shipped definition's watcher
    triggers are then added: the old form had no place for them, and when there
    are any its `inactive` and `enabled_default` are the ones the watchers
    already ignored today."""
    inactive = bool(workflow.get("inactive", False))
    manual_only = bool(workflow.pop("manual_only", False))
    interval = workflow.pop("interval_s", 60.0)
    variance = workflow.pop("interval_variance_pct", None)
    workflow.pop("display", None)
    shipped = _DEFAULT_WORKFLOWS.get(slug, {})
    shipped_triggers = [t for t in (shipped.get("triggers") or []) if isinstance(t, dict)]
    watcher_triggers = [copy.deepcopy(t) for t in shipped_triggers if "watcher" in t]
    watcher_only = bool(watcher_triggers) and not any("every_s" in t for t in shipped_triggers)
    triggers = []
    if not inactive and not manual_only and not watcher_only:
        timer = {"every_s": interval}
        if variance not in (None, ""):
            timer["variance_pct"] = variance
        triggers.append(timer)
    if watcher_triggers:
        triggers.extend(watcher_triggers)
        workflow["inactive"] = bool(shipped.get("inactive", False))
        workflow["enabled_default"] = bool(shipped.get("enabled_default", False))
    workflow["triggers"] = triggers


def check_watcher_names(data):
    """The engine checks watcher trigger names against the watch list table."""
    from features import watch_list
    known = set(watch_list.names())
    for slug, workflow in data.items():
        if not isinstance(workflow, dict):
            continue
        for index, trigger in enumerate(workflow.get("triggers") or []):
            if isinstance(trigger, dict) and "watcher" in trigger and trigger["watcher"] not in known:
                raise ValueError(f"workflows.{slug}.triggers[{index}].watcher: "
                                 f"unknown watcher {trigger['watcher']!r}")


def load_workflow_definitions():
    """Load and validate a candidate without mutating active definitions.

    A collection saved by a previous version can lack the converted worker
    workflows. Add their shipped definitions at load time (their Auto switch
    still comes from the saved choice) and warn once; a saved definition for a
    worker slug stays exactly as the user saved it."""
    p = BASE_DIR / "config" / "user_workflows.json"
    if p.exists():
        data = read_json(p)
        restored = []
        if isinstance(data, dict):
            for slug in WORKER_AUTO_SEEDS:
                if slug not in data and slug in _DEFAULT_WORKFLOWS:
                    data[slug] = copy.deepcopy(_DEFAULT_WORKFLOWS[slug])
                    restored.append(slug)
            for slug, workflow in data.items():
                if isinstance(workflow, dict) and "triggers" not in workflow:
                    _translate_old_workflow(slug, workflow)
            if restored:
                warnings.warn(
                    "user_workflows.json lacked converted worker workflows; restored "
                    + ", ".join(restored), RuntimeWarning)
    else:
        data = copy.deepcopy(_DEFAULT_WORKFLOWS)
    result = validate_workflows(data, max_if_depth=max_if_depth())
    check_watcher_names(result)
    return result


def _apply_workflow_overrides():
    """Replace WORKFLOWS with user_workflows.json content if present.
    The JSON file fully overrides the in-code defaults (no deep merge),
    so deleted steps stay deleted on reload."""
    global WORKFLOWS
    try:
        WORKFLOWS = load_workflow_definitions()
    except (OSError, ValueError, TypeError) as exc:
        warnings.warn(f"Cannot load workflows; keeping built-in defaults: {exc}", RuntimeWarning)


_apply_workflow_overrides()
