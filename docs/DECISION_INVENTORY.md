# Decision Inventory (2026-12-11)

What the bot decides, who decides it, on which inputs, in which order, and
which settings or "modes" switch it. Written as the basis for a redesign
(owner 2026-12-11: "first that means actually writing up clearly what the
intent and implementation of the things we have are"). Documentation only:
nothing here changes behaviour.

Pending after this inventory, not done here: consolidating the auto-fire
policy (`features/arbiter.py` against the legacy rules in
`features/floors.py` `manage_autofire`, which still applies its own
overrides after the arbiter).

**Conventions.**
- Historical note (2026-12-22): this inventory records the code before the
  frame-loop redesign. References to the Stars worker, the star stream and
  separate feature worker threads below describe that 2026-12-11 snapshot;
  they are now the `stars` watcher (`features/stars.py`) and the other
  watchers/workflows in `features/watch_list.py` and
  `config/config_workflows.py` (see `docs/WATCHERS_PROPOSAL.md` and
  `docs/PROJECT_CONTEXT.md` for current behavior).
- File:line references are to fork branch `saturn-autoplay` at `9d1c936`.
- **[V]**: verified by reading the code.
- **[L]**: seen in saturn `bot.log` or `temp/decisions.jsonl` on 2026-12-11.
- **[I]**: inferred, not verified.

Owner quotes come from [CHANGELOG.md](CHANGELOG.md) and the agents' memory
notes.

**Live snapshot (saturn, 2026-12-11 ~18:00).** This is the state that
"current behaviour" means below.
- Settings: `FLOOR_PRIORITY` veinmorph, `ARBITER_AUTOFIRE` on,
  `STAR_STREAM_MODE` on, `BOMB_EXCESS` 2000, `CONTRACT_PLAN` deep,
  `CONTRACT_FLOOR_FOLLOW` off, `PRESTIGE_TRANSMUTER` on, `SELL_SURPLUS` off,
  `EXP_GAIN_TARGET` 24, `BUY_ALL_PASSES` 2, `MINE_HOLDS` on from 55,
  `STAR_MAX_FLOOR` 60, `STAR_PREFER_ZONE` deepest, `VEINMORPH_MIN_FLOOR` 19, `CHAIN_RUN_FLOOR` 55,
  `STAR_EXP_MIN_FLOOR` 0, `BOMB_GRAINBOW_MAX_FLOOR` 60,
  `PRESTIGE_TARGET_LEVEL` 160 / `PRESTIGE_MAX_LEVEL` 185.
- Workflow Auto toggles (`temp/workflow_auto.json`):
  - on: `craft_and_buy`, `event_collect`, `target_upgrade`, `floor_manager`,
    `bomb_basic_rotation_all`;
  - off: `auto_prestige`, `contracts_buy`, `contracts_delve`,
    `exp_gain_rush`, `grainbow_fire`.
- The live checkout has no `config/user_workflows.json`, so the workflow
  definitions are the code defaults in `config/config_workflows.py`
  (DEVELOPMENT_NOTES "Open Items").

---

## 0. One-screen map

| Decision | Who decides today (actuates) | Shadow / helper | Mode inputs |
|---|---|---|---|
| Floor (where the miner is) | game floor Auto + `floor_auto` guard; `floors.manage_star_floor` (workflow `floor_manager`); `contracts_delve` and `contracts_buy` floor buttons; `targets.tick` (`target_upgrade`); Smart Craft trips (off) | `arbiter.decide` floor owner (journal only) | FLOOR_PRIORITY, auto_prestige toggle, contracts_delve toggle, CONTRACT_FLOOR_FOLLOW, target_upgrade toggle |
| Auto-fire bomb (one slot) | `floors.manage_autofire`. Callers: `floor_manager` every 30 s, `contracts_delve` after a jump, `prestige` forced Transmuter | `arbiter.decide` picks the bomb when ARBITER_AUTOFIRE is on, then 6 legacy overrides run | almost every mode (section 2) |
| Fire All bombs | workflow `bomb_basic_rotation_all` (600 s), `bomb_basic_rotation_all` also as the Founders trigger (urgent, since 2026-12-14; `bomb_spend_cherry` before), `grainbow_fire` (`floors.grainbow_mark`), `buff_totem` (Chaos Totem) | - | BOMB_EXCESS, BOMB_EXCESS_CLEAR, grainbow toggle |
| Chain pause, drone pause mode, right / cherry toggles | `manage_autofire` -> `drone_pause.fix_toggles`, `_manage_drone_mode` | arbiter (journal) | grainbow toggle, CRAFT_BUY_UPGRADES, CHAIN_RUN_FLOOR |
| Prestige timing | `auto_prestige` (`_step_prestige_check`), triggered early by watcher `prestige_level` | `run_tracker.predict_due` (shadow log in the stall rule) | FLOOR_PRIORITY (pets/happybot), PRESTIGE_TARGET/MAX_LEVEL, target hold |
| Buying | `craft_and_buy`, `exp_gain_rush`, `contracts_buy`, `prestige` (PP rows, drone points), `target_upgrade` | - | CRAFT_BUY_UPGRADES, EXP_GAIN_TARGET, BUY_ALL_PASSES, CONTRACT_PLAN, pets mode |
| Selling, crafting | `craft_and_buy` (Craft All, SELL_SURPLUS), `prestige` (Sell All) | - | SELL_SURPLUS, pets mode |
| Stars, buffs | Stars watcher (`features/stars.py`, taps), watchers `star_buff_start`, `star_buff_end`, `buff_bomb_recharge` | - | BUFF_ZONE_MODE, FLOOR_PRIORITY |
| Pause, safety | `state.automation_paused`, `auto_resume`, action lock + `action_hold`, `floor_confirm`, stuck guard (observe) | - | AUTO_RESUME_PAUSE_MIN, STUCK_GUARD_MODE |

---

## 1. Decision points

### 1.1 Where the miner goes (floor owner)

There is no single owner. Each mover checks some of the others' flags.

| Mover | Code | Trigger | Moves when | Blocked by |
|---|---|---|---|---|
| Game floor Auto (descends) | game; kept on by `features/floor_auto.py` `check_once` (:111) | own thread, `FLOOR_AUTO_CHECK_INTERVAL_S` 30 s; `wake()` (:39) after a buff park ends | the toggle reads off | `_blocked()` (:64): Smart Craft trip, `automation_paused`, `star_floor_active`, `floor_hold_until` (contract hold), `target_floor` |
| Star floor park / follow / climb-floor hold | `floors.manage_star_floor` (:1864), step `star_floor` mode `setting` (`workflows._step_star_floor` :1406, mode from `FLOOR_PRIORITY_MODES[active_priority()]` :1415) | `floor_manager` every 30 s; urgent triggers from watchers `star_buff_start` (`buff_zone.py:334`) and `star_buff_end` (`star_catcher.py:162`) | see the mode table below | `target_hold` (:1891), a drone-paused rainbow floor (`workflows.py:1427`) |
| Deep Delve contract jump | workflow `contracts_delve` (`config_workflows.py:394`), `click_template` with `hold_floor_s` 45 (:424), which sets `state.floor_hold_until` (`workflows.py:477`) | 30 s, while toggled on | condition `delve_active` (`workflows.py:2273`): `active_priority() == "contracts"` and `floors.delve_on()` (larger of Plenty / Transmuter >= BOMB_EXCESS, hysteresis) and `not _floor_held()` | star park or target farm (`_floor_held` :2175) |
| Contract floor jump while buying | `contracts_buy` last `if` (`config_workflows.py:385`) | 600 s | `floor_free` and `CONTRACT_FLOOR_FOLLOW` | star park, target farm. **Not FLOOR_PRIORITY** [V] |
| Target farm floor | `targets.tick` -> `targets.move_to` (`targets.py:435`), sets `state.target_floor` | `target_upgrade` 60 s | a target is armed and its farm floor was reached | - |
| Climb back after prestige | `prestige` last step `floor_auto` (`workflows._step_floor_auto` :1199) | prestige | always | - |
| Floor Select read (no move) | `floor_confirm` step (`workflows.py:1271`) | `floor_manager` | `detect_floor` stale >= 60 s | paused rainbow floor |

`manage_star_floor` by internal mode ([V], `floors.py:154`, :1864-1968):

| FLOOR_PRIORITY | internal mode | auto_prestige ON (prestige runs) | auto_prestige OFF |
|---|---|---|---|
| contracts | `buff_only` | park on the deepest star floor >= 19 (`MIN_SIGN_FLOOR`, a constant, :129) only while the star buff shows; release after 2 misses | same |
| stars | `always` | follow the deepest star floor from floor 1, buff or not (`_move_to_deepest_sign` :1678, recheck 600 s) | same |
| leveling | `off` | never park; releases any park | same |
| progression, pets, happybot | `after_world1` | `_star_buff_park` (:1823) parks for the star buff ahead of everything; otherwise "climbing", then **holds the climb floor** `STAR_CHASE_FROM_FLOOR` (`_hold_floor` :1650, sets `star_floor_active`) | buff park during the climb; after the climb floor, **follows star floors** for the rest of the run |
| veinmorph | `stars` or `contracts`, from `active_priority()` (:243): stars while the Veinmorpher count >= BOMB_EXCESS (down to excess - range), else contracts | | |

Star floor pick: `star_prefer()` (:1594). STAR_PREFER_ZONE names the zone;
`auto` uses the zone a waiting target is short of, else `prefer_floors`
19-24; `deepest` uses no zone. Floors above `STAR_MAX_FLOOR` are dropped
(:1699).

Leaving a park:
- `release_buff_park` (:1770) is called by the `star_buff_end` watcher
  (:1790; 4 misses over 1.5 s on stream frames) and by `manage_star_floor`
  after 2 misses.
- `floor_auto._star_flag_stale` (:88) drops `star_floor_active` when the HUD
  shows no telescope twice, except while `_parked_final`.
- `reset_after_prestige` (:311) clears it.

The arbiter's floor priority (`arbiter.priority()` :56): Smart Craft trip >
target > grainbow > star > contract > floor Auto
(`CONTRACT_HOLD_BEATS_STAR` False, owner 2026-12-05). It is computed and
journaled but **not actuated** [V]: ARBITER_AUTOFIRE switches only the bomb
(`registry.py:171-173`).

### 1.2 Which bomb is on auto-fire

**Actuator.** `floors.manage_autofire` (:1113) is called by the
`exp_autofire` step (`workflows.py:1235`). Callers:
- `floor_manager` (30 s);
- `contracts_delve` right after a jump (`config_workflows.py:429`);
- `prestige` with `bomb='transmuter'` when PRESTIGE_TRANSMUTER is on (:541).

The step passes `exp_floor_tiers` `0:44,excess:38`, `resource_bombs`,
`resource_min` "excess" (`_AUTOFIRE_STEP`, `config_workflows.py:100`). The
step replaces those tiers with `happybot_tiers()` in happybot mode
(`workflows.py:1245`).

**Inputs.**
- Settings: BOMB_EXCESS / RANGE, DESTRUCT_FLOOR / MIN, GRAINBOW_*, FARM_PULSE,
  MINE_HOLDS, MINE_HOLDS_BOMB_MIN, STAR_MAX_FLOOR, STAR_PREFER_ZONE,
  VEINMORPH_MIN_FLOOR, STAR_EXP_MIN_FLOOR, EXP_GAIN_TARGET,
  PRESTIGE_TRANSMUTER, CRAFT_BUY_UPGRADES, FLOOR_PRIORITY, ARBITER_AUTOFIRE.
- Workflow toggles: `auto_prestige`, `grainbow_fire`, `contracts_delve`,
  `target_upgrade` (via `targets.saving`).
- State: `star_floor_active`, `target_floor` / `target_veins` /
  `target_ore`, `floor_hold_until`, `grainbow_release_until`, `_applied`,
  `_parked_floor`, `_world1_done`.
- Screen: the bomb panel counts (Exp, Plenty, Transmuter, Mega, Infinity,
  Veinmorpher), the slot icon (`slot_bomb` :496), the Stop / Auto button,
  the drone toggles.
- Floor: `detect_floor.known_floor()` (exact), else `current_floor()`
  (:561, a guess: the parked floor or the deepest floor).
- Econ: Exp Gain level and the run's deepest floor.

**Rule order as executed** [V] (`floors.py:1113-1325`). Each line can
overwrite `want`.

| # | Line | Rule | Origin |
|---|---|---|---|
| 0 | 1136-1166 | Passive deepest floor; open a closed bomb panel to read the counts | 12-09, 12-08 |
| 1 | 1174-1180 | Guessed floor -> `floor = None` (only safer actions) | 12-05 |
| 2 | 1187-1195 | Chain: running when the exact floor >= `chain_floor()` (:919, CHAIN_RUN_FLOOR, 0 = BOMB_DESTRUCT_FLOOR) or Grainbow hunting; paused when both are false; left alone on a guess; `chain_kept_running()` forces running. Drone pause mode: hunting -> BOMB_GRAINBOW_PAUSE_MODE, else off; a guess leaves it | 12-04, 12-09, 12-11 |
| 3 | 1212-1216 | The slot on screen overrides `_applied` (hysteresis memory) | 12-04/05 |
| 4 | 1235 | `wanted_bomb` -> `bp.wanted` (`bomb_policy.py:142`): `resource_rest`, contract hold -> early, Exp past the destruct floor in prestige runs (`exp_first`), destruct floor -> destruct (or early with mine holds), `prefer` (deep_run or delve) -> `early_or_exp`, unknown -> keep, Exp tier due -> exp, else `early_or_exp` / rest | 12-03..12-10 |
| 5 | 1237-1247 | Target farming: farm pulse (BOMB_FARM_PULSE) or `farm_bomb` (Transmuter; Plenty in excess or for an ore challenge) | 12-03/04, 12-09 |
| 6 | 1250-1262 | Grainbow hunting: `star_exp` -> exp; else `hunt_bomb` (Transmuter in excess, else off); hunting unknown -> keep | 12-04..06 |
| 7 | 1263-1274 | Veinmorpher qualifies (`bp.veinmorph` :298) -> veinmorph, except in prestige runs when `exp_over_vein` -> exp; guess -> keep | 12-06..12-11 |
| 8 | 1275-1280 | Target farming veins -> veinmorph (buffered) | 12-07 |
| 9 | 1281-1282 | destruct -> `pick_destruct` (Mega / Infinity, Founders when both are low) | 12-04 |
| 10 | 1283-1287 | Guess: only keep or switch off (single exit rule) | 12-05 |
| 11 | 1288-1293 | **ARBITER_AUTOFIRE on: discard rows 4-10, take `arbiter.decide`** (`_arbiter_want` :1000; on error, legacy for this check) | 12-05 |
| 12 | 1294 | `early_swap` (:1058): the applied Plenty / Transmuter is low and the other is at its start count -> the other | 12-09 20:15 |
| 13 | 1295 | `econ_override` (:1078): (a) Exp gate closed -> veinmorph / early / off (gate = Exp Gain target, or the happybot floor tier); (b) PRESTIGE_TRANSMUTER on World 1 -> transmuter; (c) World 2, gate closed, Plenty >= 300 -> plenty | 12-09 |
| 14 | 1297-1299 | `bp.exp_after_gain` (only with auto_prestige ON): Exp Gain reached and Exp has charges -> exp over veinmorph, and over a star park's off | 12-10, limited 12-11 |
| 15 | 1300-1301 | When 14 did not apply: `star_park_bomb` (:1042): parked on a star floor (not the climb floor) -> veinmorph while it has charges, never exp | 12-09 21:00 |
| 16 | 1302-1307 | When 14 applied and happybot: exp over any non-destructive choice, **also on a guessed floor** | 12-11 |
| 17 | 1310-1311 | `bp.contract_hold` (:177): contract hold with Deep Delve live -> early (over exp; a Veinmorpher choice is kept) | 12-11 |
| 18 | 1312-1322 | `bp.deep_pick` (:211), **legacy path only** (auto_prestige OFF, exact floor, not farming or hunting, arbiter off): most valuable stock in excess (vein > transmuter > plenty > exp), else destruct from floor 60, else the most valuable available stock | 12-11 |
| 19 | 1323-1324 | `force` (the prestige's Transmuter) | 12-09 |
| 20 | 1325+ | Actuate: Stop, select, Auto, confirm the slot (3 polls) | - |

**The arbiter's own order** (`arbiter.decide` :141-335): wanted (as row 4)
-> farming / farm bomb -> hunting -> Veinmorpher / exp_over_vein -> vein
farm -> **contract_hold -> deep_pick** -> pick_destruct -> guess exit rule.

Rows 12-17 then run **after** the arbiter in `manage_autofire`. The arbiter
itself does not have `early_swap`, `econ_override`, `exp_after_gain`,
`star_park_bomb` or the happybot Exp rule [V].

Journal: `arbiter.shadow_check` (:476) writes `temp/decisions.jsonl`. In
arbiter mode it replaces the trace's `autofire` with `legacy_autofire`
(:487-491), so the record holds the arbiter's choice and legacy's pre-override
choice, never the bomb actually actuated after rows 12-19 [V].
- [L] 14:41-18:02: 307 records, 299 in arbiter mode, 65 with an auto-fire
  difference.
- [L] 17:22:21-17:22:33: two owners in a row. `floor_manager` put the Exp
  Bomb on (floor 51); 1 s later `contracts_delve` jumped to floor 36 and its
  own `exp_autofire` put Plenty on.

### 1.3 Other bomb firing

| What | Who | Rule |
|---|---|---|
| Fire All rotation | `bomb_basic_rotation_all` (`config_workflows.py:810`, 600 s, `yield_urgent`) -> `bomb_rotation_fire` (:841) | Battery, Gem, Cherry, Battery, D20 (`bomb_gem_chain`) every pass; Chain, Infinity, Basic and Mega when > BOMB_EXCESS (`bomb_count_gt` value `excess`, ignores BOMB_EXCESS_CLEAR; Basic and Mega back 2026-12-15) |
| Cherry spend | `bomb_basic_rotation_all`, queued urgent by Founders after a claim (`founders.FOLLOWUP_WORKFLOW`, owner 2026-12-14; was `bomb_spend_cherry`) | the whole rotation |
| Grainbow run | `grainbow_fire` (:898). Queued urgent by the Stars watcher (`features/stars.py` `_grainbow`), at most every 5 s, while a drone pause mode is set and frames show a rainbow | `floors.grainbow_mark` (:693): Transmuter then Plenty pulses; Infinity plus centre holds until the rainbow is gone; GRAINBOW_CHAIN_SUIT swap on golden samples; the lock is held by `action_hold` |
| Farm pulse | `farm_pulse` step / `manage_autofire` when BOMB_FARM_PULSE (off) | one Transmuter + one Plenty every 50 s |
| Chaos Totem | `buff_totem` (:953), queued by watcher `buff_bomb_recharge` (`buff_zone.py:337`, BUFF_ZONE_MODE act) | one totem, ignores ITEMS_ENABLED; inert until `bomb_recharge_buff_tpl.png` exists |
| Mine holds (taps, not bombs) | `features/mine_holds.py` worker | `blocked()` (:66): on, not paused, exact floor >= MINE_HOLDS_MIN_FLOOR (or past the Grainbow range and the destruct floor when 0), not while Grainbow hunts in range, lock free, no rainbow. Bomb side: `bp.deep_early` in `wanted` (resource bomb instead of Mega / Infinity from the destruct floor while >= MINE_HOLDS_BOMB_MIN) |

### 1.4 Prestige timing

**Who.**
- `auto_prestige` (`config_workflows.py:464`, 60 s): `prestige_check` rule
  `xp`, then `call_workflow prestige` if due.
- The watcher `prestige_level` (`detect_level.py:228-258`, every 5 s on
  stream frames) queues `auto_prestige` urgently once the best level >=
  `floors.mode_prestige_level()`. That is nonzero only in pets / happybot.

**Order in `_step_prestige_check`** (`workflows.py:1034`) [V]:
1. Held while a target is armed, or a saved armed target belongs to an
   enabled `target_upgrade` (`_saved_target_enabled` :1160).
2. Rule `xp` -> `_prestige_check_xp` (:1091).
3. Target level: HAPPYBOT_PRESTIGE_LEVEL (happybot) > PETS_PRESTIGE_LEVEL
   (pets) > PRESTIGE_TARGET_LEVEL. A mode level drops PRESTIGE_MAX_LEVEL.
   Due when best >= target and the run is >= 600 s. Between target and max:
   wait while Exp >= 60 charges (`PRESTIGE_EXP_OUT` :1078, read from
   metrics). Prestige at max.
4. No target: `run_tracker.predict_due` (XP bar, ratio 0.08); without a rate
   the stall rule.
5. Safety net: a stall >= 30 min is due.
6. The step's `final_ratio` / `final_min_stall_s` (and with them
   `floors.final_stretch()`) are read only by the `stall` rule (:1054-1058),
   so the shipped `xp` rule never uses them [V].

**Prestige workflow** (`config_workflows.py:520`):
1. PRESTIGE_TRANSMUTER -> forced Transmuter.
2. pets_mode -> Craft All + Buy All (ignores BUY_ALL_PASSES and the Exp
   Gain gate).
3. Sell All (SELL_SURPLUS -> Unlock All first).
4. Gold -> drone points (Max, Exchange).
5. Prestige + Confirm.
6. `mark_prestige`: resets floors, targets, detect_floor and econ
   (`workflows.py:1180`).
7. PP upgrades (`tap_lit_buttons` x4).
8. Floor Auto on.

External: a launchd prestige watcher on saturn, outside the repo, messages
the automator after each `[RUN] new run` (CHANGELOG 12-11). It reports
only; it does not act.

### 1.5 What to buy

| Purchase | Who | Rule / order | Switches |
|---|---|---|---|
| Upgrades page | `craft_and_buy` (:206, 300 s) | `upgrades_buy_on` -> (a) `target_farming_w2`: pickaxe only; (b) `exp_gain_pending` or `buy_all_spent`: pickaxe + `exp_gain` step (buys every affordable Exp Gain level); (c) else Buy All, counted toward BUY_ALL_PASSES on World 2 | CRAFT_BUY_UPGRADES, EXP_GAIN_TARGET, BUY_ALL_PASSES (`econ.buy_all_spent` :219: no limit in pets mode; the last pass waits for the climb floor) |
| Exp Gain rush | `exp_gain_rush` (:282, 120 s) | `econ.exp_gain_rush` (pending and deepest >= 49) -> call `craft_and_buy` | EXP_GAIN_TARGET |
| Contracts | `contracts_buy` (:301, 600 s) | Complete; Buy 1; CONTRACT_PLAN deep / fight passes (`_CONTRACT_PLAN_PASSES` :142, chained on `last_step_ok`), else the prestige order (Exp Gain, PPG, Base Game Speed bought up, the rest `@unlock`, Ore Sell Price `@7`), then vein rows, then craft rows while farming | CONTRACT_PLAN, target farming |
| Contracts (Complete only) | `contracts_delve` | Complete + jump; buys nothing | toggle |
| PP upgrades | `prestige` `tap_lit_buttons` | every lit right-column button, 4 scroll steps | - |
| Drone points | `prestige` | Max + Exchange before every prestige | - |
| Workshop / Construct / statue gild / challenge targets | `target_upgrade` (:684) -> `targets.tick` (`targets.py:542`) | steps in order; one armed at a time; arms at `min_charges` Plenty + Transmuter; holds prestige; farms the bar floor; taps a lit Buy; gild statue costs include gems | toggle; per-step `purchases` in `temp/targets.json` |
| Gems | Lootbug "Buy Checked" (gem speed-up) by the `lootbug` workflow; statue gild targets | lootbug bank skipped while a gem-cost target is armed (`lootbug.py:292`); everything else is "deliberately not automated" (AUTOPLAY) | `target_saves_gems` |
| Smart Craft buys | `features/smart_craft.py` | off live (startup SMART_CRAFT_ENABLED false) | - |

### 1.6 Selling and crafting

| What | Who | Rule |
|---|---|---|
| Craft All | `craft_and_buy` every pass; `prestige` in pets mode | always |
| Surplus sale | `craft_and_buy` -> `sell_surplus` step (`workflows.py:1841`) | SELL_SURPLUS: lock all, unlock the World 2 ores the previous pass reached (`econ.surplus_for_pass` :253, keeps Sandcasium until Exp Gain), Sell All |
| Sell All before prestige | `prestige` | always; Unlock All first with SELL_SURPLUS |
| Smart Craft surplus sale | `SMART_CRAFT_SELL_SURPLUS_ORE` (`settings.py:253`) | feature off; a second "sell surplus" concept |

### 1.7 Drones, suits, Chain pause

| Toggle | Wanted | Code |
|---|---|---|
| Right "Drones Paused" | always running (stray event holds paused it 12-04) | `drone_pause.TOGGLES` (:46), fixed in `manage_autofire` row 2 |
| Cherry "auto bomber consumes Cherry stacks" | always paused (owner) | same |
| Chain pause | running from CHAIN_RUN_FLOOR down (exact floor; 0 = BOMB_DESTRUCT_FLOOR; owner 12-11 ~18:00: 55) or while hunting; paused otherwise; untouched on a guess; always running while CRAFT_BUY_UPGRADES is off | `floors.py:1187-1193`, `chain_kept_running` (:908) |
| Drone pause mode | BOMB_GRAINBOW_PAUSE_MODE while Grainbow hunting, else off (not while a rainbow is on screen) | `_manage_drone_mode` (:884) |
| Suit swap | Chain Bomber in place of GRAINBOW_CHAIN_SUIT for a golden clear, then restore (GRAINBOW_CHAIN_SUIT_RESTORE) | `grainbow_mark` (:752-849), `drone_suits.py` |

### 1.8 Stars and buffs

| Decision | Who | Rule |
|---|---|---|
| Tap falling stars / super stars | Stars watcher (`features/stars.py`) | lock-free passive taps; not on a paused rainbow floor; Founders crates excluded |
| Star buff present | `floors.star_buff()` (:1751) = telescope or 3x Super Star (the super star template is pending) | - |
| Buff start -> floor manager now | watcher `star_buff_start` (`buff_zone.py:174`, :334) | BUFF_ZONE_MODE act |
| Buff end -> leave the park | watcher `star_buff_end` (`floors.star_buff_end_detect` :1790) -> `release_buff_park` | BUFF_ZONE_MODE off: 4 s cadence, 3 misses |
| Bomb Recharge buff -> Chaos Totem | watcher `buff_bomb_recharge` -> `buff_totem` | template missing: inert |
| Exp during a star park | `star_park_bomb` (never Exp) unless `exp_after_gain` (prestige runs) or `star_exp` (STAR_EXP_MIN_FLOOR, Grainbow only) | rows 6, 14, 15 |
| Freebies, challenges | watchers `freebie_gauge` (`freebies.py:250`), `challenge_ready` (`challenges.py:46`) | passive main-page indicators (owner 12-05) |

### 1.9 Pause, safety, recovery

| Mechanism | Code | Rule |
|---|---|---|
| Pause after current | `state.automation_paused` (`bot_app.py:134-143`) | read by the scheduler (`workflows._automation_paused` :2899), floor_auto, mine holds, the `stars` watcher, action_hold, stuck guard; the floor guard is idle |
| Auto resume | `features/auto_resume.py` (state in `/api/state` `pause`, 12-12) | AUTO_RESUME_PAUSE_MIN 15 (owner 12-11) |
| Action lock | `state.ingame_action_lock`; `features/action_hold.py` reserves it for Grainbow | workflows are non-blocking; `yield_urgent` lets rotations give way |
| Guessed floor | `detect_floor.known_floor` (:517) | the owner rule "only safer actions on a guess" (rows 1, 10; arbiter exit) |
| Floor unknown | `floor_confirm` | Floor Select after 60 s stale |
| Menus left open | first step "close a menu left open" in most workflows; `floors.close_floor_select` | - |
| Stuck guard | `core/stuck_guard.py` | STUCK_GUARD_MODE observe (logs only) |
| Emulator restart | `features/emulator_restart.py` | EMULATOR_RESTART_ENABLED off |
| Safe restart | `obelisk-bot restart` (outside the repo) | re-applies the pause (memory note) [I] |

---

## 2. Modes and switches

### 2.1 Every mode-like switch

| Switch | Kind | Changes | Where branched |
|---|---|---|---|
| `FLOOR_PRIORITY` contracts / stars / leveling / progression | setting (live) | `star_floor` internal mode; whether Deep Delve may jump (contracts only); the climb flag in the panel read | `floors.py:154`, :243, :1141; `workflows.py:1415`, :2281 |
| `FLOOR_PRIORITY` veinmorph | setting | resolves to stars / contracts by the Veinmorpher count (hysteresis) | `active_priority` :243-264 |
| `FLOOR_PRIORITY` pets | setting | progression floors; prestige at PETS_PRESTIGE_LEVEL, no max buffer; no BUY_ALL_PASSES limit; Craft + Buy before the prestige; `prestige_level` watcher | `floors.pets_mode` :168; `workflows.py:1106`, :2258; `econ.py:229`; `config_workflows.py:550`; `detect_level.py:236` |
| `FLOOR_PRIORITY` happybot | setting | everything pets does, plus HAPPYBOT_PRESTIGE_LEVEL, `happybot_tiers` (Exp from floor 30 / 18-22 in excess), Exp gate by floor (deepest floor on a guess or a buff park), Veinmorpher on every floor, Exp over any non-destructive choice (also on a guess) | `floors.py:179`, :198, :211-241, :536, :1095, :1302; `workflows.py:1104`, :1245 |
| `auto_prestige` toggle ("prestige runs") | workflow on / off **read as a mode** | `prestige_runs()` (:951): climb-floor hold and buff park (:1907-1917), `final_stretch` (:340), `exp_first` (:987), `exp_over_vein` (:1266), `exp_after_gain` (:1298), deep_pick off (:1312). `deep_run()` (:957 = off and World 1 cleared) -> resources before Exp (:1236). Arbiter: `wf.auto_prestige` (`arbiter.py:245`, :253, :284, :311) | floors, arbiter |
| `contracts_delve` toggle (Deep Delve) | workflow on / off read as a mode | `delve_on()` (:582) -> resource bombs before Exp, ignoring saving (`bomb_policy.resource_rest` :88); `contract_hold`; `prefer` | `floors.py:1236`, :1311; `arbiter.py:243`; condition `delve_on` / `delve_active` |
| `grainbow_fire` toggle (Grainbow hunting) | workflow on / off read as a mode | `grainbow_hunting()` (:599): auto-fire off / Transmuter up to BOMB_GRAINBOW_MAX_FLOOR, drone pause mode on, Chain running, mine holds blocked in range | `floors.py:1187`, :1250, :817-823; `mine_holds.py:90`; `arbiter.py:220` |
| `target_upgrade` toggle | workflow on / off read as a mode | `targets.saving()` (`targets.py:161`): "saving for X" switches the resource bombs off in some branches; holds prestige after a restart (`workflows.py:1160`) | `bomb_policy.resource_rest` :93 |
| `ARBITER_AUTOFIRE` | setting | who picks the bomb (rows 4-10 vs the arbiter) and which journal mode | `floors.py:995`, :1288, :1312 |
| `CONTRACT_PLAN` | setting | contracts buy order | condition `contract_plan_*` (`workflows.py:2247`) |
| `CHAIN_RUN_FLOOR` (12-11) | setting | the floor from which the Chain bomb runs (0 = BOMB_DESTRUCT_FLOOR) | `floors.chain_floor` :919, :1186; arbiter cfg `chain_floor` (`arbiter.py:227`) |
| `CRAFT_BUY_UPGRADES` | setting | the Buy half of Craft + Buy; **also keeps Chain running** | `workflows.py:2209`; `floors.chain_kept_running` :908; arbiter cfg |
| `EXP_GAIN_TARGET` | setting | Exp Bomb gate (all modes but happybot), Craft + Buy branch, Exp Gain rush, Sandcasium kept, World 2 Plenty rule | `econ.py`; `floors.econ_override` |
| `BUY_ALL_PASSES` | setting | Craft + Buy branch | `econ.buy_all_spent` |
| `SELL_SURPLUS` | setting | sell step; Unlock All before the prestige | conditions |
| `CONTRACT_FLOOR_FOLLOW` | setting | `contracts_buy` floor jump | condition `contract_follow_on` |
| `PRESTIGE_TRANSMUTER` | setting | forced Transmuter before the prestige; Transmuter on World 1 for off / early | `config_workflows.py:541`; `econ_override` |
| `MINE_HOLDS` (+ MIN_FLOOR) | setting | background holds; resource bomb instead of Mega / Infinity from the destruct floor | `mine_holds.py`; `bp.deep_early` |
| `STAR_PREFER_ZONE`, `STAR_MAX_FLOOR`, `VEINMORPH_MIN_FLOOR`, `STAR_CHASE_FROM_FLOOR` | settings | star pick; Veinmorpher qualification; deep_pick `vein_ok`; climb / hold floor; BUY_ALL last-pass floor | `floors.py:1594`, :1623, :523, :267; `econ.py:237` |
| `STAR_EXP_MIN_FLOOR` | setting | Exp in excess while parked **and** Grainbow hunting | `bp.star_exp` |
| `BOMB_FARM_PULSE`, `BOMB_EXCESS_CLEAR` | settings | farm pulse; no-value `bomb_count_gt` gate (custom workflows only since 2026-12-15) | - |
| `STAR_STREAM_MODE` | setting (restart) | star tapping engine | `star_catcher.py` |
| `BUFF_ZONE_MODE` | setting | buff watchers act / observe / off; buff-end cadence | `buff_zone.py:71`; `floors.py:1802` |
| `FLOOR_PANEL_READ` | setting | active deepest-floor reads | `floors.py:1138-1143` |
| `AUTO_RESUME_PAUSE_MIN` | setting (floors section) | pause limit | `auto_resume.py` |
| Step parameters (`exp_floor_tiers`, `resource_min`, `mode`, `min_sign_floor`, `prefer_floors`) | workflow data | per-caller policy inputs | `config_workflows.py:100`, :674 |

### 2.2 Where a mode leaked into general behaviour (or a general rule carries a mode exception)

1. **Prestige on / off is the strongest bomb-policy switch.** It is a
   scheduling toggle. Turning `auto_prestige` off to pause prestiging (done
   on 12-04, 12-05, 12-09 and 12-11) also:
   - swaps Exp-over-Veinmorpher for Veinmorpher-first;
   - disables `exp_after_gain`;
   - enables `deep_pick`;
   - changes the progression floor behaviour from "hold the climb floor" to
     "follow star floors";
   - disables `exp_first` past floor 60.

   [V] `floors.py:951-962` and the call sites above.
2. **Happybot special cases in general code:**
   - the step executor replaces the step's tiers (`workflows.py:1245`);
   - the Exp gate (`floors.py:211`) and the happybot Exp override (:1302)
     use a different guess rule from every other mode (the deepest floor
     counts as exact);
   - `vein_prefer` returns "every floor" (:536);
   - `econ_override` logs a happybot-specific reason (:1095).
3. **Pets special cases:**
   - `econ.buy_all_spent` returns False in pets mode (`econ.py:229`): a
     buying module knows the floor mode;
   - the prestige check picks a mode level inside the generic step
     (`workflows.py:1104-1112`).
4. **Challenge rule on a buying setting:** Chain stays running whenever
   upgrade buying is off (`floors.py:908`; owner 12-09 for the "reach 46
   without upgrades" challenge). The coupling outlived the challenge.
5. **Deep-run value order vs Exp-over-Transmuter.** `early_or_exp`
   (`bomb_policy.py:116`, owner 12-09 "raise exp bomb priority over
   transmuter") runs inside `wanted` in every mode. `deep_pick` (12-11
   "vein > transmuter > plenty > exp") reverses it when auto_prestige is
   off. Both are live; the toggle decides which wins.
6. **The Veinmorpher priority depends on the mode:**
   - prestige runs: Exp first when Exp is in excess and the Veinmorpher is
     not (`exp_over_vein`), and Exp everywhere after Exp Gain
     (`exp_after_gain`);
   - otherwise: the Veinmorpher first (owner 12-11 17:05 "I never want to
     see veinmorpher bombs wasted").
7. **`star_floor_active` means three things.** It is set for a buff park,
   for a star follow, and for the prestige-run climb-floor hold
   (`_hold_floor`, :1913-1917).
   - Every consumer treats all three alike: the floor guard blocked,
     `floor_free` false, `parked=True` in `bp.wanted` -> resource bombs
     "off".
   - [I] So the resource bombs are off while holding the climb floor. This
     looks unintended; `star_park_bomb` excludes the climb floor
     explicitly, `resource_rest` does not.
8. **Grainbow's range setting gates mine holds.** BOMB_GRAINBOW_MAX_FLOOR
   blocks mine holds (`mine_holds.py:84-95`). Locally it is 60 with Grainbow
   off, so it only matters when MINE_HOLDS_MIN_FLOOR is 0.
9. **STAR_CHASE_FROM_FLOOR has three meanings:**
   - the progression climb floor where star following starts;
   - the prestige-run hold floor;
   - the floor the last Buy All pass waits for (`econ._hold_floor`
     :237).

   Local value: 60.

---

## 3. Workflows

All built-ins from `config/config_workflows.py`. "Live" is the saturn Auto
toggle (`temp/workflow_auto.json`). Triggered runs ignore the toggle (2.2,
5.7).

| Slug (line) | Purpose | Trigger / interval | Default / live | Conditions | Serves |
|---|---|---|---|---|---|
| `craft_and_buy` (206) | sell surplus, Craft All, Buy All or pickaxe + Exp Gain | 300 s | on / on | sell_surplus_on, upgrades_buy_on, target_farming_w2, exp_gain_pending, buy_all_spent | all |
| `exp_gain_rush` (282) | Craft + Buy every 2 min from floor 49 until Exp Gain | 120 s | on / **off** (owner 12-11 16:58) | exp_gain_rush | prestige runs |
| `contracts_buy` (301) | Complete, buy contract rows by CONTRACT_PLAN, contract floor jump | 600 s | on / **off** (owner 12-11 15:50: no prestige rows in a deep dive) | contract_plan_*, last_step_ok, target_farming, floor_free + contract_follow_on | prestige runs; deep plan for deep runs |
| `contracts_delve` (394) | Deep Delve: Complete + jump (hold 45 s) + auto-fire; **its toggle is a bomb-policy mode** | 30 s | off / off (on 16:30-17:48) | delve_active | deep runs with overflowing resource bombs |
| `event_collect` (433) | seasonal event ores | 150 s | on / on | - | all |
| `target_upgrade` (684) | targeted upgrades (Workshop, Construct, gilds, challenge); **its toggle banks bombs** (banking is now pointless: owner 2026-12-26, bomb income exceeds auto expenditure for all bombs) | 60 s, watch | on / on | per-step queue | resource goals |
| `floor_manager` (655) | `star_floor` (mode setting), `exp_autofire`, `floor_confirm` | 30 s, watch; urgent triggers from the buff watchers | on / on | - | all |
| `bomb_basic_rotation_all` (810) | Fire All rotation | 600 s, yield_urgent | on / on | template (panel) | all |
| `bomb_rotation_fire` (841), `bomb_gem_chain` (987), `bomb_fire_mode_all` (1008) | rotation helpers | called | inactive | bomb_count_gt | - |
| `bomb_spend_cherry` (916) | Battery Fire All (no longer queued by Founders since 2026-12-14) | none | inactive | template | all |
| `grainbow_fire` (898) | Grainbow run; **its toggle is the hunting mode** | Stars-worker trigger (urgent) + 600 s | off / off (off since 12-07) | - | resource farming |
| `buff_totem` (953) | one Chaos Totem on a Bomb Recharge buff | watcher trigger | inactive | - | all (inert) |
| `auto_prestige` (464) | prestige check; **its toggle is the "prestige runs" mode** | 60 s, watch; `prestige_level` trigger | on / **off** (owner 12-11 15:49) | last_step_ok | prestige runs |
| `prestige` (520) | the prestige sequence | called | inactive | prestige_transmuter_on, pets_mode, sell_surplus_on | - |
| `challenge_claim` (489) | claim a ready challenge | watcher `challenge_ready` | inactive | - | all |
| `catch_stars` (795) | manual star catching | 5 s | off | - | removed 2026-12-23 (superseded by the `stars` watcher) |
| `rainbow_floor_bombs` (1660), `level_up_early_game` (1436), `change_drone_one/two` (1139/1255), `example_use_item` (1371), `buy_drone_points` (1051) | upstream legacy | - | off / inactive | - | none (dead) [I] |

### 3.1 Conceptual modes the owner switches between (inferred)

These sets come from the CHANGELOG, the memory notes and the toggle log
lines `[WORKFLOWS] <slug> auto -> ON/OFF`. They are reconstructions [I]. No
code ties them together: `/api/floor_priority` and the settings patch change
only the setting.

| Conceptual mode (owner wording) | Dates | FLOOR_PRIORITY | auto_prestige | contracts_buy | contracts_delve | grainbow_fire | target_upgrade | exp_gain_rush | Other |
|---|---|---|---|---|---|---|---|---|---|
| "Deep run" / deep-run progression | 12-04 08:00 | (contracts) | off | on | on from 18:10 ("overflowing resource bombs") | on from 20:10 | **off** | - | resource_min 700 then BOMB_EXCESS |
| Grainbow / resource farming | 12-04 evening to 12-07 | contracts / stars / veinmorph | off | on | on | **on** | on (gilds) | - | BOMB_GRAINBOW_*, GRAINBOW_CHAIN_SUIT, STAR_PREFER_ZONE per target |
| "Leveling" (delve deep with destructive bombs) | 12-05 15:58 | leveling | off | ? | ? | ? | ? | - | Mega / Infinity from 60 |
| "Back to prestige runs" | 12-07 21:10 to 12-10 | progression | **on** | on (switched on again 12-08) | off | **off** | on | on | PRESTIGE_TARGET / MAX, hold floor, MINE_HOLDS 55 |
| Challenge runs | 12-06, 12-09 | (as above) | as needed | | | | challenge page | | CRAFT_BUY_UPGRADES off (Chain kept running) |
| Gold / Exp Gain research | 12-09 ~18:50 | progression | **off** | | | | | | EXP_GAIN_TARGET, SELL_SURPLUS on then off |
| Pets | 12-10 17:45 | pets | on | on | off | off | on | on | PETS_PRESTIGE_LEVEL |
| Happybot (rapid prestige) | 12-11 morning | happybot | on | on | off | off | on | ? | HAPPYBOT_* |
| Deep dive to clear obelisks | 12-11 15:49 on | progression, later veinmorph | **off** 15:49 | **off** 15:50 | on 16:30, off 17:48 | off | on | off 16:58 | CONTRACT_PLAN deep, BOMB_EXCESS 2000 |

---

## 4. Owner intents

Status: **live** = implemented and in force; **mode-limited** = only in some
modes; **superseded** = replaced by a later rule; **contradicted** = code
does otherwise.

| Date | Intent (quote or summary) | Implementation | Status |
|---|---|---|---|
| 12-02/03 | Simple Craft All + Buy All, not Smart Craft; menus closed after each action | `craft_and_buy`; close steps | live |
| 12-03 | Contracts every run: Exp Gain > PPG > Base Game Speed > vein rows | `contracts_buy` else branch | live as CONTRACT_PLAN prestige; locally `deep`, and `contracts_buy` off |
| 12-03 | Floor Auto on right after a prestige | `prestige` floor_auto step; guard | live |
| 12-03 15:30 | Star parks during the climb only from floor 19 | `MIN_SIGN_FLOOR` constant (:129) | live; not a setting (owner surprised 12-11 14:18) |
| 12-03 | Exp Bomb only for the final levelling stretch; save it for high levels | tiers; later the Exp Gain gate | superseded by tiers / gate / happybot |
| 12-03 22:30 | Gems may go to statue gilds and Construct upgrades | gild targets | live |
| 12-04 | "Only fall back to safer actions" on a guessed floor | rows 1, 10; arbiter exit | **contradicted** in part: post-arbiter overrides and the happybot Exp rule switch bombs on a guess (5.3) |
| 12-04 10:10 | One "we have excess" count (BOMB_EXCESS) | everywhere | live; now also the deep-run waste threshold (12-11); 1050 -> 1500 -> 2000 |
| 12-04 18:50 | Destructive bombs from floor 60 (Mega / Infinity, Founders when empty) | `wanted`, `pick_destruct` | live, with three exceptions: `exp_first` (12-10), `deep_pick` (12-11), mine holds |
| 12-04 | Chain paused on low floors, running deep | row 2 | live; own floor CHAIN_RUN_FLOOR since 12-11 ~18:00 (local 55, was the destruct floor); overridden by CRAFT_BUY_UPGRADES off |
| 12-04 | Deep Delve "when overflowing with resource bombs" | `contracts_delve`, `delve_on` | live (toggle) |
| 12-04 | Grainbow: auto-fire off up to the max floor while hunting; Transmuter in excess may stay | `hunt_bomb` | live; Grainbow off since 12-07 |
| 12-05 | The floor priority is a setting, not a code change | FLOOR_PRIORITY | live |
| 12-05 | Contract chasing only when no star buff (the star beats a contract hold) | buff_only; `CONTRACT_HOLD_BEATS_STAR` False | live |
| 12-05 | Passive main-page indicators over periodic menu visits | watchers | live |
| 12-05 | Lootbug gem speed-up is fine even while a gild waits for gems ("don't gate lootbugs on gem targets") | - | **contradicted**: `lootbug.py:292` still skips the lootbug bank while a gem-cost target is armed (rule from 12-03, `475d969`) |
| 12-05 | Mine holds never in the Grainbow range; only where the Megabomb strategy applies | `mine_holds.blocked` | superseded 12-10 (from floor 55) |
| 12-06 | Veinmorpher: "if it is worth firing it is worth auto-firing"; in excess or inside the star preference | `bp.veinmorph` | live; extended (happybot every floor, 12-09 below 31 in excess) |
| 12-06 | Star floors (and the Veinmorpher) only up to the last vein zone | STAR_MAX_FLOOR | live (60) |
| 12-06 | Exp in excess while star hunting from STAR_EXP_MIN_FLOOR | `star_exp` | code live; local 0 (Exp destroyed golden rainbows) |
| 12-07 21:10 | Back to prestige runs; "neither Exp nor the Veinmorpher may be wasted"; Grainbow off | toggles | partly superseded (deep dive 12-11) |
| 12-08 | Star chasing follows the star generation buff, and beats the climb, the hold and delving | `star_buff`, `_star_buff_park` | live |
| 12-09 19:15 | "Exp only after Exp Gain is bought. Override previous behaviour. 24" | `econ_override` | live except happybot |
| 12-09 21:00 | "Star chaser switches floors -> off Exp, on vein. Saving Exp for deep" | `star_park_bomb` | **mode-limited**: skipped whenever `exp_after_gain` applies (prestige runs after Exp Gain, 12-10) |
| 12-09 20:15 | "Switch directly to Plenty instead of off" | `early_swap` | live (after the arbiter only) |
| 12-09 20:35 | Plenty on World 2 while Exp is held; 300 = "not empty" | `econ_override` (c) | live |
| 12-09 13:15 | "Raise Exp bomb priority over Transmuter" | `early_or_exp` | live in prestige runs; **reversed** by `deep_pick` in deep runs |
| 12-09 17:45 | "Priority vein if both in excess" | `exp_over_vein` | live in prestige runs only |
| 12-09 17:55 | "Allow vein < 31 when in excess (but not above 60)" | `bp.veinmorph` | live |
| 12-09 | Contract floor jumps off; Transmuter before the prestige instead | CONTRACT_FLOOR_FOLLOW off, PRESTIGE_TRANSMUTER on | live (local) |
| 12-09 21:40 | Prestige buffer to the max level while Exp lasts | `_prestige_check_xp` | live, not in pets / happybot |
| 12-09 21:50 | No active max-depth check | FLOOR_PANEL_READ off | live |
| 12-09 | Sell surplus "really minimal"; minimise bot fiddling | SELL_SURPLUS | code live; local off |
| 12-10 16:45 | "Suspend switching to Veinmorpher after the Exp threshold unless Exp is depleted" | `exp_after_gain` | **mode-limited** 12-11 (prestige runs only) |
| 12-10 | "Exp bomb should start spending once the Exp buff has been purchased" (past floor 60) | `exp_first` | live in prestige runs |
| 12-10 | Pets mode: faster cycle, Buy All before the prestige | pets | live (mode) |
| 12-11 | Happybot: short runs, Exp on World 1 | happybot | live (mode) |
| 12-11 ~12:40 | Happybot keeps star-buff parks; "immediately leaving the floor when buff is done" | `release_buff_park` + `floor_auto.wake` | live; **regression for veinmorph mode** (5.6) |
| 12-11 | "Allow exp bomb switch based on guessed floors" (happybot) | row 16 | live; an explicit exception to the 12-04 rule |
| 12-11 | Auto unpause after 15 min | `auto_resume` | live |
| 12-11 ~16:50 | Deep Delve: the resource bomb keeps the slot on the contract floor | `contract_hold` | live; amended 17:05 (Veinmorpher kept) |
| 12-11 17:05 | "I never want to see veinmorpher bombs wasted" | Veinmorpher first outside prestige runs | live |
| 12-11 17:15/17:30 | Deep runs: "vein > transmuter > plenty > exp in descending order of value", waste the right-hand ones, no destructive bombs while any of the four is in excess, BOMB_EXCESS = avoid-waste threshold | `deep_pick` | live for auto_prestige off; **exact floor only**. [L] the floor was a guess in 11 of 307 journal records (14:41-18:02) |
| 12-11 15:55 | Deep dive: no prestige rows bought | `contracts_buy` switched off by hand | live (toggle); CONTRACT_PLAN deep exists for the same purpose |

Gems policy in one place [V/I]:
- automated: lootbug speed-up (self-funding) and the gild targets' gem
  costs (statue pages);
- never automated: Relic Reroll, Gem Bars, Store purchases (AUTOPLAY
  "Deliberately not automated");
- manual: the Whale skin at 1600 gems (owner 12-11, a memory note, no
  code).

---

## 5. Overlaps, conflicts and smells

### 5.1 Workflow toggles are mode flags [V]

`auto_prestige`, `contracts_delve`, `grainbow_fire` and `target_upgrade`
each do two jobs: they schedule a workflow, and code elsewhere reads them as
a policy mode (`floors.prestige_runs` :951, `deep_run` :957, `delve_on`
:582, `grainbow_hunting` :599, `targets.saving` `targets.py:161`, beliefs
`WATCHED_WORKFLOWS` `beliefs.py:31`).

The owner's "conceptual modes" are therefore sets of toggles plus
FLOOR_PRIORITY (3.1), and nothing checks that a set is consistent. For
example, happybot with auto_prestige off gives happybot floors and buys,
the deep-run bomb order, and no scheduled prestige.

### 5.2 The auto-fire decision has three layers and no single explanation [V]

- Layer 1: the shared pure rules (`bomb_policy.py`).
- Layer 2: either the legacy chain (rows 4-10) or `arbiter.decide`.
- Layer 3: six to eight legacy overrides after it (rows 12-19), which the
  arbiter does not know about.

Consequences:
- The arbiter's `because` list does not explain the actuated bomb.
- The journal drops the actuated bomb in arbiter mode
  (`arbiter.py:487-491`).
- The `[FLOORS] auto-fire: X (...)` line prints counts, not the rule that
  chose X.
- Only the Exp Gain hold logs its reason, and at most every 10 min
  (:1093-1099).
- "[ARBITER] legacy would differ" compares against legacy's pre-override
  choice.

### 5.3 The "only safer actions on a guess" rule is no longer a single exit [V]

The arbiter's exit rule (`arbiter.py:330`) and legacy row 10 run before rows
12-17. On a guessed floor:
- `econ_override` can switch to the Transmuter (PRESTIGE_TRANSMUTER, World
  1) or to Plenty (World 2);
- `exp_after_gain` can switch the Veinmorpher to Exp;
- `star_park_bomb` can switch to the Veinmorpher;
- happybot switches to Exp on purpose (:1302).

Happybot also uses `econ.deepest_floor()` as the floor on a guess
(:216-231), a third floor notion next to "exact" and "guess".

### 5.4 Rule order differs between the arbiter and legacy [V]

- Legacy (arbiter off): `contract_hold` (row 17), then `deep_pick` (row
  18), so `deep_pick` can override the contract hold.
- Arbiter: `contract_hold` (`arbiter.py:306`), then `deep_pick` (:314),
  then legacy applies `contract_hold` again (row 17). Here the contract
  hold has the last word over `deep_pick`.

The same beliefs can therefore yield different bombs depending on
ARBITER_AUTOFIRE.

### 5.5 Two owners of the auto-fire slot in back-to-back runs [L]

`floor_manager` and `contracts_delve` both run `exp_autofire`. On
2026-12-11 at 17:22:21 the Exp Bomb went on (floor 51, "arbiter=exp"), and
at 17:22:33 Plenty went on after the Deep Delve jump to 36.

The `prestige` workflow is a third caller (forced Transmuter). The bomb
follows whichever workflow ran last, not one floor owner.

### 5.6 Bug: veinmorph mode never leaves the star floor when it flips to contracts [V + L]

The `stars` mode sets `_parked_final = True` (:1932).

Then `active_priority()` flips to `contracts` (`buff_only`):
1. With no buff, `manage_star_floor` calls `release_buff_park` (:1940).
2. That returns early because `buff_parked()` (:1764) is false while
   `_parked_final` is set.
3. `star_floor_active` stays set.
4. `floor_auto._star_flag_stale` exempts `_parked_final` (:96-99).

So floor Auto stays blocked and Deep Delve's `delve_active` sees a held
floor.

Log, 2026-12-11:
- 17:07:31 `FLOOR_AUTO check: blocked (staying on a star floor)`;
- 17:11:00 `veinmorph -> contracts`;
- `star_floor: buff ended` every 30 s from 17:12:23 to 17:17:14, with no
  "leaving the star floor" line;
- the panel still read floor 46 at 17:18:01 (639 s);
- a bot restart at ~17:21 cleared it.

Same pattern after 17:36:44 (restart 17:43). Probably introduced with
`release_buff_park`'s guard (12-11, "park ends at once"). The CHANGELOG
veinmorph entry (12-07) relies on "the contracts mode releases the star
floor after two checks".

### 5.7 Triggered runs ignore the Auto toggle [V; not seen live]

`queue_run` (`workflows.py:3335`), `_run_queue` (:3101) and `_run_workflow`
(:2620) never check `enabled`. So:
- the `prestige_level` watcher (`detect_level.py:256`) can run
  `auto_prestige`, and prestige, in pets / happybot mode while the owner has
  `auto_prestige` off;
- the buff watchers run `floor_manager` even when it is switched off.

For helper workflows (`prestige`, `buff_totem`) this is intended. For
`auto_prestige` it breaks the owner's "prestige off" switch.

### 5.8 `contracts_buy` jumps floors in every FLOOR_PRIORITY [V]

The jump is gated only by `floor_free` and CONTRACT_FLOOR_FOLLOW
(`config_workflows.py:385`). The FLOOR_PRIORITY hint says "leveling: ... no
contract jumps" (`registry.py:183`). It does not hit today only because
CONTRACT_FLOOR_FOLLOW is off locally.

`hold_floor_s` (a floor-ownership side effect) lives in the generic
`click_template` step (`workflows.py:477`).

### 5.9 Mode documentation is out of date [V]

- `_FLOORS_NOTE` (`registry.py:81-88`) lists four modes; there are seven.
- The FLOOR_PRIORITY hint (`registry.py:184`) says progression "then follow star floors". In
  prestige runs it holds the climb floor.
- The `floor_manager` description and the `manage_star_floor` docstring
  still say "Auto-catch" (replaced by the star generation buff, 12-08).
- [I] The DEVELOPMENT_NOTES "Local Workflow Setup" table describes the
  upstream reference setup, not saturn.

### 5.10 One number, many meanings [V]

BOMB_EXCESS / RANGE drive:
- the rotation clears;
- the contracts resource_min;
- the Exp excess tier;
- the Veinmorpher excess;
- `exp_over_vein`;
- the veinmorph mode flip;
- the Deep Delve gate;
- `hunt_bomb`, `star_exp`, `farm_bomb`;
- the `buffered()` start buffer (RANGE);
- the deep-run excess / available categories.

Raising it to 2000 for deep-run waste (12-11) also moved every other rule.

"Deep" is overloaded too:
- `deep` in `manage_autofire` = exact floor >= CHAIN_RUN_FLOOR (:1186, Chain only), while `bp.wanted` uses BOMB_DESTRUCT_FLOOR;
- `deep_run()` = prestige off and World 1 cleared;
- `deep_pick` = prestige off, any floor;
- "Deep Delve" = `contracts_delve`;
- CONTRACT_PLAN `deep`.

### 5.11 Many floor notions [V]

- `detect_floor.known_floor`;
- `floors.current_floor` (guess fallback);
- `floors._max_floor` (panel or passive);
- `econ.deepest_floor` (persisted);
- `_parked_floor`;
- `climb_floor()`;
- `MIN_SIGN_FLOOR`;
- `WORLD1_LAST` 42 / `econ.WORLD2_FIRST_FLOOR` 43;
- `EXP_GAIN_FIRST_FLOOR` 49.

Restarts reset some of them (memory) and restore others (econ).

### 5.12 Stateful "conditions" [V]

`floors.delve_on()` updates the `_delve_live` hysteresis on every call. It
is called by:
- the workflow conditions `delve_on` / `delve_active`;
- `manage_autofire` (twice, plus inside `wanted` through a callable).

`active_priority()` likewise flips `_vein_stars` and logs whenever it is
read.

### 5.13 Exp tier defaults in three places [V]

- `bomb_policy.EXP_FLOOR_TIERS` (0:38, 300:19, excess:1): the fallback, and
  the arbiter's default.
- `_AUTOFIRE_STEP` (0:44, excess:38): live.
- `happybot_tiers()`: from settings.

### 5.14 Dead or unused configuration [V]

- `auto_prestige` `final_ratio` / `final_min_stall_s`, and with them
  `floors.final_stretch()`, are unused with rule `xp` (`workflows.py:1051-1052`).
- `AUTOCATCH` template (:61).
- `FREEBIES_CHECK_INTERVAL_S_SLOW` (PROJECT_CONTEXT).
- Upstream legacy workflows (section 3).
- `SMART_CRAFT_SELL_SURPLUS_ORE` next to `SELL_SURPLUS`.
- `catch_stars` next to the `stars` watcher (removed 2026-12-23).

### 5.15 Settings with no clear owner [V]

- AUTO_RESUME_PAUSE_MIN sits in the floors section.
- CRAFT_BUY_UPGRADES controls Chain.
- STAR_MAX_FLOOR and STAR_PREFER_ZONE (star-chasing settings) decide
  Veinmorpher auto-fire and deep-run eligibility.
- STAR_CHASE_FROM_FLOOR is the hold floor and the Buy All floor.
- BOMB_GRAINBOW_MAX_FLOOR gates mine holds.
- MIN_SIGN_FLOOR is a constant where a setting was expected.

### 5.16 Mode switches are invisible in bot.log [V]

Live setting changes (FLOOR_PRIORITY included) are announced only on the
dashboard (`config_api.py:370` -> `web/app.py:63` `push_log`, which does not
write the file). Workflow Auto toggles are logged (`[WORKFLOWS] x auto ->
ON`). A run review therefore cannot tell from the log when the mode
changed, apart from `veinmorph ->` flips.

### 5.17 Gem rule conflict [V]

See section 4, 12-05: the lootbug bank is still skipped while a gem-cost
target is armed (`lootbug.py:292`).

### 5.18 Blocking a bomb by rule and by guard give different fallbacks [V]

**Not a defect in the bomb table.** Guard 7 behaves exactly as the owner's
2026-12-12 rule specifies. This entry is here as a trap for whoever next
tries to reproduce an old auto-fire arm, because the obvious instrument is
the wrong one — the mistake is using a rule that carries its own substitute
as if it were a neutral block. Nothing below needs fixing in the code.

Two ways to stop the Exp Bomb firing have the same stated intent and
different results, because guard 7 does not restore the ordering that a
missing candidate would have produced — it applies its own substitute policy.

- **As a rule, early**: the old World 2-only restriction (removed
  2026-12-26, `bb583966`) kept Exp out of the candidate set in World 1, so
  the value order in `features/policy/autofire.py:121-124` ran without it and
  Plenty won the slot on its own merit.
- **As a guard, late**: `EXP_MIN_FLOOR` is read by
  `features/policy/guards.py:98 exp_floor_limit`, consulted at
  `autofire.py:483` (table path) and `legacy_autofire.py:174` (legacy path).
  Exp is vetoed by `exp_floor_blocks` (:106) and replaced by
  `exp_floor_substitute` (:119) -> `_exp_floor_pick` (:159), whose **first
  test is the Veinmorpher row**:

```python
if _vein_row(f):
    return "veinmorph"
if not _fallback_ok(f):
    return autofire.fallback_pick(f, exclude=("exp",)) or "off"
return bp.resource_fallback(f.cfg.get("deep_resource_bombs"))
```

Only when the Veinmorpher row does *not* qualify does line 170 fall through
to `fallback_pick(exclude=("exp",))`, which is the candidate-removal answer.
So the two mechanisms agree **except** when the Veinmorpher row qualifies,
and then they diverge — which is the common case on a World 1 climb with
charges banked.

Observed live 2026-12-26 20:58 with `EXP_MIN_FLOOR` patched to 55, intending
to reproduce the pre-`bb583966` behaviour as an experiment control:

```text
[DECIDE] prestige | climb floor 27 | veinmorph
         (guard 7 (Exp floor): no Exp Bomb below floor 55 (floor 27), veinmorph)
[FLOORS] auto-fire: Veinmorpher Bomb (floor 27, Veinmorpher charges 24422)
```

The run spent World 1 on Veinmorpher, which is neither the old behaviour nor
the new one, and the control was discarded.

**Instrument for reproducing a pre-`bb583966` arm**: block Exp by removing it
as a candidate early in the table, not by raising `EXP_MIN_FLOOR`. Setting
`EXP_MIN_FLOOR` is the obvious move and it is the wrong one — it substitutes
the Veinmorpher by design (`bomb_policy.exp_floor_block`, the owner's rule of
2026-12-12), rather than leaving Plenty to win.

The shadow comparison flagged the divergence a minute before the switch:

```text
20:57:20 [ARBITER] decision differs (exp_autofire):
         autofire table=plenty legacy=veinmorph
```

The table's pre-guard pick was Plenty and legacy's was the Veinmorpher — the
two paths disagreeing about a real semantic difference rather than a port
bug, which is what the reverse shadows were built to catch
(`docs/ARCHITECTURE_AUDIT_2026-12-13.md` asks which are dead weight; this one
is not).

---

## 6. Candidate seams (natural abstraction boundaries noticed)

Not a design, only the cuts the code already half-has:

- **Run intent.** One explicit object holds:
  - prestige cadence (on / off / level rule);
  - floor policy;
  - buy plan (contracts, upgrades, Buy All passes, sell);
  - bomb value order.

  It replaces FLOOR_PRIORITY plus the four toggle-modes. The owner's
  "conceptual modes" (3.1) become named presets of it. Workflow toggles go
  back to meaning only "schedule this".
- **Beliefs.** `features/beliefs.py` already types the observations: floor
  exact / guess / deepest, bomb counts with age, slot, buffs, holds. One
  floor model would replace the nine notions in 5.11.
- **Floor ownership.** `arbiter.priority` / `intents_from` already rank the
  claims (target > grainbow > star > contract > Auto). Actuating it would
  replace `floor_auto._blocked`, `floor_free`, `delve_active`,
  `hold_floor_s` and the overloaded `star_floor_active`.
- **Bomb slot policy.** One ordered, named rule list over beliefs and run
  intent; every rule returns (bomb, reason). It would absorb rows 4-19 and
  the arbiter, and keep the guess exit as the last rule. `manage_autofire`
  becomes a pure actuator (read panel, switch, confirm). One caller: the
  floor owner's change, not each workflow.
- **Bomb spending outside the slot.** The rotation, Grainbow, the totem and
  the cherry spend share excess thresholds; they could take them from the
  same policy.
- **Buy plans as data.** Contracts (`_CONTRACT_PLAN_PASSES`), the Upgrades
  branch (Exp Gain gate, passes), PP rows and targets, selected by the run
  intent instead of conditions inside `craft_and_buy`.
- **Prestige policy.** Target / max / mode level / XP rule / holds in one
  place. Watcher triggers respect the run intent.
- **Triggers vs schedules.** Watchers request an action. Whether the action
  is allowed in the current run intent is decided in one place (5.7).
- **Workflows as navigation scripts.** Menus, taps and verification only;
  no policy conditions beyond "is the page there".

---

## 7. Could not determine

- Whether the identical bomb counts in the journal (Exp = Mega = Infinity =
  2664 at 18:02) are the shared bomb cap or a digit-reader misread.
- Which toggles were set during "leveling" (12-05) and happybot (12-11)
  beyond what the CHANGELOG states (3.1, "?").
- Whether the resource bombs being off while holding the climb floor (2.2
  item 7) was intended.
- Whether any `target_upgrade` step still has purchases left, that is,
  whether `targets.saving()` returns "saving for ..." right now. It reads
  `temp/targets.json`, which was not inspected.
- The live behaviour of 5.7: no log line shows a watcher-triggered prestige
  with `auto_prestige` off.
