# Architecture Proposal: Strategy, Activities and One Decision (2026-12-11)

A target shape for how the bot is configured and how it decides. Proposal
only: nothing here is built and no behaviour changes.

It takes the intent and function recorded in
[DECISION_INVENTORY.md](DECISION_INVENTORY.md) ("inv." below) and lays them
out explicitly. Code references are to fork branch `saturn-autoplay` at
`82f9d31`.

---

## 1. The shape on one screen

```
 owner ───► STRATEGY   what this run is for          one named preset + overrides
 screen ──► BELIEFS    what the bot thinks is true   floor, stocks, buffs, run
                 │
                 ▼
            ARBITER    pure function, every tick
              1. which ACTIVITY is the miner doing?    priority among the strategy's activities
              2. what should each control be?          floor, auto-fire bomb, Chain, drones, prestige
              3. GUARDS                                safety rules no strategy can switch off
                 │
                 ▼
            DECISION   one record: activity, wanted state, reasons   -> journal, log, dashboard
                 │
                 ▼
            ACTUATORS  make the game match, verify     WORKFLOWS  menu chores: taps only
```

Five rules carry the design:

1. **The strategy is explicit.** One object says what the run is for. It
   replaces `FLOOR_PRIORITY`, the four workflow toggles that are read as
   modes, and the mode-prefixed settings.
2. **One activity at a time.** The miner is always doing exactly one thing
   (climbing, parked for a star buff, delving a contract floor, farming for
   a target). That activity owns the floor and is the context for every
   other choice.
3. **One ordered table per decision.** Position is priority. An owner rule
   becomes one row or one parameter, never an override appended after the
   others.
4. **Reconcile, do not react.** The wanted state is recomputed from the
   beliefs on every tick. A trigger only asks for an earlier tick; it never
   taps on its own account.
5. **Workflows tap, they do not decide.** A workflow is a script of taps
   and screen checks. Its Auto switch means "schedule this" and nothing
   else reads it.

---

## 2. What makes the current shape hard to extend

The inventory lists 17 smells. They come from four causes.

| Cause | Today | Seen as |
|---|---|---|
| Intent is implicit | "Prestige runs" is `auto_prestige` being switched on; "deep run" is it being off with World 1 cleared; Deep Delve, Grainbow and target saving are also workflow toggles read as policy (`floors.prestige_runs`, `deep_run`, `delve_on`, `grainbow_hunting`, `targets.saving`) | inv. 5.1, 2.2, 3.1: nine owner modes that exist only as remembered sets of switches |
| Priority is the order of appended overrides | The auto-fire bomb is decided in `bomb_policy.wanted`, then the legacy chain or `arbiter.decide`, then up to eight more overrides in `manage_autofire` | inv. 5.2, 5.3, 5.4: no record explains the bomb that fired; the two paths order the same rules differently |
| Every trigger actuates | `floor_manager`, `contracts_delve` and `prestige` each set the auto-fire slot; watchers queue workflows that act regardless of the owner's switches | inv. 5.5, 5.7: last caller wins; a watcher can prestige with prestiging off |
| Flags and numbers have no single home | `star_floor_active` means three things, `BOMB_EXCESS` drives more than ten rules, nine notions of "the floor", settings filed under "floors" whatever they do | inv. 5.6, 5.10, 5.11, 5.15 |

Each new owner wish has been added where it was cheapest: one more
override, one more flag check, one more mode test in general code. The
design below gives each kind of wish one obvious place.

---

## 3. Vocabulary

Beliefs, Arbiter, Workflow and Watcher exist already and keep their names.

| Name | Meaning | Today |
|---|---|---|
| **Game** | Facts about the game: zones and their floors, the bombs, contract rows | constants spread over modules (`WORLD1_LAST`, `MIN_SIGN_FLOOR`, `EXP_GAIN_FIRST_FLOOR`, zone tables) |
| **Account** | How far this account has progressed: veins unlocked up to which zone, owned suits | settings that look like preferences (`STAR_MAX_FLOOR` 60 = "veins unlocked up to Valley") |
| **Strategy** | What this run is for, as data: prestige rule, enabled activities, bomb order, buy plan | `FLOOR_PRIORITY` + workflow toggles + `PETS_*` / `HAPPYBOT_*` settings |
| **Tuning** | How the bot does things whatever the goal: stock thresholds, hysteresis, timings | `BOMB_EXCESS_RANGE`, `MINE_HOLDS_MS`, detection thresholds |
| **Beliefs** | Typed observations with source, age and exactness | `features/beliefs.py` (exists; read-only adapters today) |
| **Stock level** | `empty`, `available` or `excess` for one bomb, with hysteresis | `bomb_policy.deep_category` (exists for deep runs only); elsewhere raw counts against `BOMB_EXCESS` |
| **Activity** | What the miner is doing now. Exactly one is active. It claims the floor | the arbiter's "floor owner" (journal only), plus `star_floor_active`, `_parked_final`, `floor_hold_until`, `target_floor` |
| **Bomb order** | The strategy's ranking of bombs for the one auto-fire slot | `deep_pick`'s `DEEP_VALUE` for deep runs; override order elsewhere |
| **Guard** | A safety rule applied to every decision, the same in every strategy | the "guessed floor" exit rule, applied at one of several exits |
| **Arbiter** | The pure function `decide(beliefs, strategy) -> Decision` | `features/arbiter.py` (exists; actuates only the bomb, and further overrides run after it) |
| **Actuator** | Code that makes one game control match the decision and confirms it | the tail of `manage_autofire`, `floors.move`, `drone_pause.fix_toggles` |
| **Workflow** | A tap script for a menu page. **Watcher**: a passive detector that reports an event | both exist; workflows also carry policy today |

Why these names:

- **Strategy**, not mode: "mode" already names the drone pause mode, the
  star stream mode, the buff zone mode and the star step's internal mode.
  Not profile (reads as device or user settings), not goal (the goal is one
  line of it).
- **Activity**, not intent or state: it answers the owner's question "what
  is it doing right now?" in the same words the log and the dashboard would
  use. The arbiter's `Intent` becomes a `Claim`: an activity claims the
  floor.
- **Arbiter** stays. It is built, journaled and on the dashboard.

---

## 4. Configuration in five tiers

One test places any setting: *when would I change it?*

| Tier | Changes when | Where it lives | Applied |
|---|---|---|---|
| Game | the game updates | `game/` data modules, in code | release |
| Account | the account progresses | settings section `account` | live |
| Strategy | the owner changes goal | presets in code + overrides in `user_settings.json` | live |
| Tuning | the bot misbehaves | settings registry, by owning component | live where safe |
| System | the device or host changes | existing settings (ADB, screenshots, web, logging) | restart |

Where today's settings go (examples, not the full list):

| Today | Tier | Becomes |
|---|---|---|
| `STAR_MAX_FLOOR` | Account | `veins_unlocked_to` (a zone); the star cap and the Veinmorpher limit both derive from it |
| `FLOOR_PRIORITY` | Strategy | the active preset and its `activities` |
| `PRESTIGE_TARGET_LEVEL`, `PRESTIGE_MAX_LEVEL`, `PETS_PRESTIGE_LEVEL`, `HAPPYBOT_PRESTIGE_LEVEL` | Strategy | `prestige.at_level` and `prestige.latest_level` of each preset |
| `HAPPYBOT_EXP_FLOOR`, `HAPPYBOT_EXP_EXCESS_FLOOR`, `EXP_GAIN_TARGET`, step parameter `exp_floor_tiers` | Strategy | `bombs.exp` (one rule: gate and start floors) |
| `STAR_CHASE_FROM_FLOOR` | Strategy | `activities.hold.floor` or `activities.star_follow.after_floor`; the Buy All use gets its own field |
| `CONTRACT_PLAN`, `BUY_ALL_PASSES`, `SELL_SURPLUS`, `CRAFT_BUY_UPGRADES`, `PRESTIGE_TRANSMUTER` | Strategy | `buy.*` |
| `STAR_PREFER_ZONE`, `VEINMORPH_MIN_FLOOR` | Strategy | `activities.star_follow.zone`, `bombs.veinmorph` |
| `BOMB_EXCESS`, `BOMB_EXCESS_RANGE` | Tuning | `stocks.excess`, `stocks.reserve`, with optional per-bomb values |
| `BOMB_DESTRUCT_FLOOR`, `CHAIN_RUN_FLOOR`, `MINE_HOLDS_*` | Tuning | under `bombs` and `mine_holds` |
| `AUTO_RESUME_PAUSE_MIN` | System | section `operation` |
| `ARBITER_AUTOFIRE` | - | removed after the cutover (section 9, stage 3) |

The registry (`config/registry.py`) already generates defaults, validation,
the API and the dashboard form from one row per setting. The strategy
schema is declared the same way, so the "Run settings" card is generated
from the active strategy's fields.

### Stock levels replace raw counts

Every rule that asks "do we have plenty of X?" uses a level, not a number:

| Level | Means | Default threshold |
|---|---|---|
| `excess` | spend it or it is wasted at the cap | `stocks.excess` (2000 live), kept down to `excess - reserve` once firing |
| `available` | worth starting | `stocks.reserve` (100), kept down to 0 once firing |
| `empty` | below that, or the count is unknown or old | |

A rule that genuinely means something else keeps its own named knob (a
target's `min_charges`, the mine-holds minimum). Raising the waste
threshold then moves the waste rules and nothing else (inv. 5.10).

### One floor belief

```
floor.exact     read from the screen recently, else None
floor.estimate  best guess when not exact (parked floor, deepest floor), flagged as a guess
floor.deepest   deepest floor of this run (persisted with the run)
```

Zones and worlds come from the Game tier: `zone_of(floor)`,
`world_of(floor)`, `has_veins(floor, account)`. This replaces the nine
floor notions and the bare 19 / 42 / 43 / 49 constants (inv. 5.11).

---

## 5. Strategy

A strategy is a frozen record with four parts. Field names are a sketch;
the shape is the proposal.

```python
Strategy(
    name="prestige",
    goal="Prestige points per hour",
    prestige=Prestige(rule="level", at_level=160, latest_level=185,
                      hold_max_min=8, hold_xp_fraction=0.5),
    activities={                      # absent = not done in this strategy
        "target_farm": {},
        "star_park":   {"from_floor": 19},
        "hold":        {"floor": 60},
    },
    bombs=Bombs(
        order=(EXP, VEINMORPH, DESTRUCT, (RESOURCE, "excess")),
        park=(EXP, VEINMORPH),        # while parked for a star buff
        exp=ExpRule(after_exp_gain=24, from_floor=44, excess_from_floor=38),
    ),
    buy=Buy(upgrades="exp_gain_first", buy_all_passes=2, contracts="prestige",
            sell_surplus=False, before_prestige=("transmuter",)),
)
```

- **Presets live in code** (`config/strategies.py`), each with the owner
  rationale beside it, as the registry rows have today. A preset may extend
  another (`happybot` extends `pets` extends `prestige`).
- **Overrides are saved per preset** in `user_settings.json`. Tuning
  happybot's prestige level does not touch the prestige preset, and it is
  still there after a week in another strategy. This is what the
  `PETS_*` / `HAPPYBOT_*` keys do by hand today.
- **The dashboard** shows a Strategy selector, then the active strategy's
  fields as the Run settings card, with a "changed from preset" mark and a
  reset. A change is logged to `bot.log` and stamped on every decision
  record (inv. 5.16).
- **Offline tools produce strategy fields.** `tools/prestige_target.py`
  yields `prestige.at_level`; `tools/happybot_model.py` yields the happybot
  Exp floors; `tools/run_review.py` groups runs by strategy.

### Today's modes as strategies

| Preset | Prestige | Activities | Bomb order | Buy |
|---|---|---|---|---|
| `prestige` ("back to prestige runs") | level 160, latest 185, buff and XP-bar holds | target farm, star park, hold 60 | Exp (after Exp Gain 24), Veinmorpher, destructive from 60, resource in excess | Exp Gain first, 2 Buy All passes, contracts `prestige`, Transmuter before the prestige |
| `pets` (extends prestige) | level 160, no buffer | same | same | Buy All unlimited, Buy All before the prestige |
| `happybot` (extends pets) | level 135 | same | Exp from floor 30 (22 in excess), no Exp Gain gate, floor estimate allowed | same |
| `deep` ("deep dive", "deep run") | never | target farm, star park, star follow while the Veinmorpher is in excess, delve while a resource bomb is in excess | in excess first: Veinmorpher, Transmuter, Plenty, Exp; then destructive from 60; then the same four while available | Buy All, contracts `deep` |
| `farm` (Grainbow resource farming) | never | target farm, rainbow, star park or follow, delve | resource in excess, hunting rows apply | Buy All, contracts `deep` |
| `leveling` | never | none (climb only) | destructive from 60 | Buy All |
| `challenge` (extends any) | as needed | target farm | as base, Chain always running | upgrades off |

Levels and floors are the live values on 2026-12-11 where the inventory
records them. `farm`, `leveling` and `challenge` are reconstructions from
inv. 3.1, which marks its own rows as inferred.

Two things this table makes visible that are hidden today:

- The floor modes `contracts`, `stars`, `veinmorph` and `progression` are
  not strategies. They are combinations of four activities (star park,
  star follow, delve, hold) with conditions, so they dissolve into the
  `activities` field.
- "Chain stays running while upgrade buying is off" (inv. 2.2 item 4) is a
  field of the challenge preset, not a property of the buying switch.

---

## 6. Activities: who owns the miner

An activity is defined once in code: a pure function from beliefs and its
parameters to a claim, or nothing.

```python
Claim(floor, until, why)     # floor: a number, HOLD (stay here) or FREE (floor Auto descends)
```

The priority order is fixed for every strategy, highest first. A strategy
chooses which activities exist and their parameters, not their rank.

| # | Activity | Claims when | Floor | Parameters |
|---|---|---|---|---|
| 1 | `prestige` | the prestige sequence runs | hold | - |
| 2 | `target_farm` | a target is armed and its farm floor is known | the farm floor | (the targets queue) |
| 3 | `rainbow` | drones are paused on a rainbow floor | hold, with a deadline | hunt up to floor, pause mode, suit swap |
| 4 | `star_park` | a star buff shows | deepest star floor in the zone | from floor, zone |
| 5 | `star_follow` | a star floor exists, no buff needed | deepest star floor in the zone | zone, after floor, `while` stock level |
| 6 | `delve` | a contract floor is offered | the contract floor, for a hold time | `while` stock level, hold seconds |
| 7 | `hold` | the run's deepest floor reached the hold floor | the hold floor | floor |
| 8 | `climb` | always | free | - |

The order is the arbiter's existing one (`arbiter.priority()`: target,
Grainbow, star, contract, floor Auto; star above contract by the owner on
2026-12-05) with the two star cases and the hold separated.

What this buys:

- **Claims are recomputed every tick.** When the star buff belief turns
  false, the `star_park` claim is simply absent, the next activity wins,
  and the floor actuator turns floor Auto back on. There is no "release"
  call to forget and no flag to leave set. The veinmorph stuck-park bug
  (inv. 5.6, still present at `82f9d31` in `release_buff_park`) cannot be
  written in this shape.
- **One flag set becomes one value.** `star_floor_active` (three meanings),
  `_parked_final`, `_buff_parked`, `floor_hold_until`, `target_floor`,
  `floor_auto._blocked`, the conditions `floor_free` and `delve_active` and
  the `hold_floor_s` side effect in `click_template` are all "which
  activity is active".
- **Memory is explicit.** A claim that must outlive its trigger (the 45 s
  contract hold, hysteresis on a stock level) keeps its memory in the run
  state with an expiry, updated once per tick. Reading a condition no
  longer changes it (inv. 5.12).
- **An activity can want more than the floor**: Chain running, a drone
  pause mode, mine holds allowed. Those wishes sit on the activity, so
  Grainbow's floor range stops gating mine holds by accident (inv. 2.2
  item 8).

---

## 7. The decisions

### 7.1 Auto-fire bomb: one table

Three questions that today's twenty override rows mix are separated.

**Is the bomb worth firing here?** (eligibility; mostly Game and Account
facts)

| Bomb | Worth firing when |
|---|---|
| Exp | the strategy's Exp gate is open and the floor is at or past the start floor for its stock level |
| Veinmorpher | the floor has unlocked veins, and the stock is in excess or the floor is in the star zone from the minimum floor |
| Plenty, Transmuter | on floors shallower than the destruct floor; from it on only with mine holds and enough stock |
| Mega, Infinity, Founders | from the destruct floor, exact floor only |

**How much is there?** The stock level (section 4).

**Which first?** One table, top row wins. The situation rows are the same
in every strategy; the value rows are the strategy's bomb order.

| # | Row | Applies when | Bomb |
|---|---|---|---|
| 1 | prestige in progress | activity `prestige` | the strategy's `before_prestige` bomb |
| 2 | target farming | activity `target_farm` | Veinmorpher when farming veins, else Transmuter / Plenty |
| 3 | Grainbow hunting | `rainbow` enabled, exact floor in its range | Veinmorpher if worth firing, Exp in excess on a star floor (if allowed), Transmuter in excess, else off |
| 4 | 3x Experience buff | the buff shows and Exp is available | Exp; from the destruct floor in a strategy that never prestiges, only while Exp is in excess |
| 5 | contract floor | activity `delve` | Veinmorpher if worth firing, else the resource bomb (a destructive floor keeps its bomb) |
| 6 | star park | activity `star_park` or `star_follow` | the strategy's `park` order, else off |
| 7+ | value rows | otherwise | the strategy's `order`: first entry that is worth firing at its stock level |
| last | nothing applies | | off |

Then the guards (7.5). Every row returns the bomb and a reason, and the
reason of the row that won is the explanation in the journal and the log.

Compared with today: the legacy chain (inv. 1.2 rows 4-10), the arbiter's
copy, and the post-arbiter overrides (rows 12-19) become this one table
inside `arbiter.decide`. `manage_autofire` keeps only its first and last
thirds: read the panel, then switch and confirm.

### 7.2 Floor

The active activity's claim is the wanted floor. One actuator reconciles
it: move to a floor, hold, or keep floor Auto on. The floor Auto guard,
the star step, the Deep Delve jump and the target move become calls from
that one place.

### 7.3 Prestige

`prestige.decide(beliefs, strategy) -> due | wait | never`, with a reason,
in this order: the strategy says never; a target holds the prestige; the
level rule; the buff and XP-bar holds up to their cap; the latest level;
the stall safety net. The `prestige_level` watcher only asks for an
earlier check. Because the check reads the strategy rather than a workflow
switch, a watcher cannot prestige while prestiging is off (inv. 5.7, still
present at `82f9d31`: `queue_run` does not check `enabled`).

### 7.4 Buying and selling

Buy plans are data chosen by the strategy; `_CONTRACT_PLAN_PASSES` and the
targets queue already have this shape. The Upgrades branch (Buy All,
pickaxe only, Exp Gain first, pass limit) becomes one function
`buy.upgrades_action(beliefs, strategy)`, and `craft_and_buy` asks it
instead of testing five conditions. `econ.buy_all_spent` no longer needs
to know the floor mode (inv. 2.2 item 3).

Gems get one written policy in the same place: what is automated (lootbug
speed-up, gild costs), what is never automated, and whether an armed
gem-cost target blocks the lootbug bank (inv. 5.17).

### 7.5 Guards

Guards run after every table, in every strategy, and their list is short
enough to read in full:

1. **Guessed floor.** A row that depends on the floor may only keep the
   current bomb or switch off. Exceptions are declared per bomb and per
   strategy (`bombs.exp.floor_estimate_ok` in happybot), not coded as a
   later override.
2. **Destructive bombs and Chain changes need an exact floor.**
3. **Unknown or old counts are unknown**: keep what is applied.
4. **The screen is the truth for the slot**: hysteresis starts from the
   bomb that is firing, not from memory.
5. **Paused**: nothing actuates.

This restores the single exit the 2026-12-04 owner rule asked for
(inv. 5.3).

---

## 8. Loop, triggers, workflows

```
tick:  beliefs = observe()            # no lock
       decision = decide(beliefs, strategy)
       journal(decision); log it when it changed
       reconcile(decision)            # actuators, under the action lock, each confirms
```

- **A tick runs** every 30 s, on a watcher event (star buff start or end,
  3x Experience buff, level reached, rainbow seen), and after any workflow
  step that moved the miner or changed a stock.
- **A workflow never sets the floor or the auto-fire slot.** It may end
  with "ask for a tick". This removes the two-owners case (inv. 5.5).
- **Which workflows run** follows from the strategy for the ones that
  serve a goal (`contracts_buy` runs unless `buy.contracts` is off) and
  from a plain switch for the rest (event ores, bomb rotation, freebies).
  `floor_manager`, `contracts_delve`, `target_upgrade` and `auto_prestige`
  stop being workflows with policy inside: their decisions move to the
  arbiter, their taps stay as small scripts the actuators call.
- **Reflexes stay fast.** Star taps, the rainbow run and the Chaos Totem
  are time-critical and stay as lock-free taps or urgent runs. They still
  ask the strategy whether they are enabled.
- **One log line per changed decision**, for example:
  `[DECIDE] deep | delve floor 36 | plenty (Plenty 2647 in excess; contract hold 41 s)`.
  The dashboard's status line is the same sentence.

The existing rules for the action lock, the pause switch, screenshot slots
and verified taps (AGENTS.md) are unchanged; the arbiter is pure and takes
no lock.

---

## 9. Migration

Each stage ships alone and leaves the bot working. Verification uses what
exists: the decisions journal (`temp/decisions.jsonl`,
`tools/arbiter_journal.py`), shadow mode, and the unit tests
(`tests/test_arbiter*.py`, `test_autoplay.py`, `test_econ.py`).

| Stage | Change | Behaviour | Check |
|---|---|---|---|
| 0 | Journal the bomb that was actually actuated; log live setting changes to `bot.log`. Fix inv. 5.6 and 5.7 on their own | bugs fixed only | unit tests; one live run |
| 1 | `features/strategy.py`: `current()` built **from today's settings and toggles** (an adapter). Replace every `prestige_runs()`, `deep_run()`, `pets_mode()`, `happybot_mode()`, toggle read and `chain_kept_running()` with a strategy field | none | the full unit suite unchanged; journal identical before and after |
| 2 | Strategy becomes the source: presets, per-preset overrides, migration of saved settings to the nearest preset, dashboard selector. The policy workflows' switches are driven by the strategy | none intended; the owner switches one thing instead of five | migration test on a copy of the live `user_settings.json` and `workflow_auto.json` |
| 3 | Bomb table in the arbiter (7.1), guards last; delete the legacy chain, the post-arbiter overrides and `ARBITER_AUTOFIRE`; single caller | each difference listed and agreed first | replay the recorded beliefs through old and new, review every difference; then shadow, then cut over |
| 4 | Activities actuate the floor (section 6); remove the floor flags | none intended | shadow the floor owner (already journaled), then cut over |
| 5 | Prestige policy and buy plans read the strategy; triggers only wake | none intended | unit tests; one prestige per preset |
| 6 | Settings tiers: Account and Game modules, per-bomb stock levels, split the "floors" section | none | settings migration tests |

Stage 1 is the cheapest and pays at once: every place where a mode leaks
into general code becomes a named field in one file, without changing
what the bot does.

Stage 3 needs the replay because the table is not a rewording of today's
override order. Section 10 lists where it differs.

---

## 10. Decisions needed from the owner

**Shape.**

1. The names Strategy and Activity (section 3).
2. Tables in code, parameters and choices on the dashboard. The bomb order
   and the activity list are strategy data; the table rows and guards are
   code. Recommended over a user-editable rule language (section 12).
3. A fixed activity priority for all strategies (section 6). Recommended;
   a per-strategy order can be added later without changing the shape.

**Behaviour the explicit form forces a choice on.** Today each is decided
by override order or by which switch happens to be set.

| # | Question | Today | Suggested |
|---|---|---|---|
| a | Resource bombs while holding the climb floor in prestige runs | off, as a side effect of `star_floor_active` (inv. 2.2 item 7) | on: the hold is not a star park |
| b | After the Exp Gain gate opens, Exp against the Veinmorpher on a floor below the Exp start floor | Exp wins only where the Veinmorpher would have fired (`exp_after_gain`) | Exp only from its start floor; star parks use the `park` order |
| c | Contract hold against the deep-run order | differs with `ARBITER_AUTOFIRE` (inv. 5.4) | row 5 above the value rows: the resource bomb keeps the contract floor |
| d | `contracts_buy` floor jump | in every floor mode (inv. 5.8) | only through the `delve` activity |
| e | Lootbug bank while a gem-cost target is armed | skipped, against the 2026-12-05 owner rule (inv. 5.17) | not skipped |
| f | Chain running while upgrade buying is off | always (inv. 2.2 item 4) | a field of the challenge preset |

---

## 11. Where new things go

| Adding | Put it in |
|---|---|
| A new thing to detect on screen | a watcher, and a belief key for what it saw |
| A new thing the miner can be doing (an event floor, an obelisk fight, a dig) | an activity: its claim, its place in the order, its bomb row |
| A new owner preference between bombs | the strategy's bomb order, or one new named fact used by a row |
| A new goal | a preset composed from existing fields; a new field only when no existing one fits |
| A new purchase | a buy plan row or a target |
| A new menu routine | a workflow (taps and checks only) |
| A new "never do X when Y" | a guard |
| A new game fact, zone or bomb | the Game tier |
| A new progress milestone | the Account tier |
| A reaction that must beat the 30 s tick | a watcher event that wakes the arbiter; a reflex only if a tick is too slow |

A change that fits none of these is a sign the model is missing a concept,
and is worth raising before it is coded.

### Code layout

New code goes to these homes; existing modules move when they are next
touched, not in one rename.

```
game/                 zones, bombs, contract rows (pure data)
config/               registry (Tuning, System, Account), strategies.py (presets)
features/beliefs.py   observations in; run state (persisted) for memory
features/policy/      pure: strategy.py, activities.py, autofire.py, prestige.py, buy.py, guards.py
features/arbiter.py   decide() calls the policy modules, builds the Decision, journals
features/actuators/   floor.py, autofire_slot.py, drones.py (lock, tap, confirm)
features/workflows.py the step engine; config_workflows.py the tap scripts
features/watchers.py  detectors -> events
```

`features/floors.py` (2058 lines) is the module that mixes all three verbs
today. It splits along them: reads to beliefs, rules to `policy/`, taps to
`actuators/`.

---

## 12. Alternatives considered

- **Presets only.** Bundle today's switches under named presets and change
  nothing else. Cheapest, and it fixes inv. 3.1, but the override order,
  the back-to-back actuation and the mode leaks stay.
- **A user-editable rule language** (conditions and actions in JSON, or a
  behaviour tree). Most flexible. Rejected: the owner's rules are
  orderings and thresholds ("vein > transmuter > plenty > exp", "only
  after Exp Gain 24"), which a bomb order and a few parameters express
  directly; a rule editor is hard to use from a phone and hard to verify
  against a live game.
- **A numeric value model** (XP or resources per charge by floor, pick the
  maximum). Attractive, and the offline tools already estimate parts of
  it. Rejected as the base: calibration is a research task and the owner
  reasons in orders. It fits later as a tool that proposes a bomb order.
- **Per-activity bomb orders** instead of one table. Each activity would
  carry its own list. Rejected: priority would again be spread over
  several places; one table with the activity as a column keeps it on one
  screen.
