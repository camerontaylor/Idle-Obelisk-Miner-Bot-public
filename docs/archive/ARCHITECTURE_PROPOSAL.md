# Architecture Proposal: Strategy, Activities and One Decision (2026-12-11)

> **Archived 2026-12-31** ([README.md](README.md)): The accepted target shape (2026-12-11): Strategy, Activities, one decision. Built. Its table "Where new things go" is in [STANDING_RULES.md](../STANDING_RULES.md) section 3. This file is history and is no longer kept current.

A target shape for how the bot is configured and how it decides. The owner
accepted the shape on 2026-12-11. It was built in phases 0-6 in December 2026;
what is left is in [SIMPLIFY_PLAN.md](../SIMPLIFY_PLAN.md).

**Status: accepted (2026-12-11).** The build is planned in phases in
[ARCHITECTURE_IMPLEMENTATION_PLAN.md](ARCHITECTURE_IMPLEMENTATION_PLAN.md),
which also holds the prestige-safety rules for the work and the
implementation status.

It takes the intent and function recorded in
[DECISION_INVENTORY.md](DECISION_INVENTORY.md) ("inv." below) and lays them
out explicitly. Code references are to fork branch `saturn-autoplay` at
`f11ca57`.

Revision 3 (2026-12-11 evening): reviewed with the automator session; the
owner accepted the shape and answered every behaviour question (section
10).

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
3. **One ordered table per control.** Position is priority. An owner rule
   becomes one row or one parameter, never an override appended after the
   others. Every control has this form, the small ones too (Chain, drone
   suits), so each has a place for its next condition.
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

A live example from the evening this was written (saturn, 18:52-19:03):
the veinmorph floor mode stopped following stars, the park flag stayed
set, and the star-park bomb rule, which runs after the arbiter, kept the
Veinmorpher on the slot. The journal showed the arbiter choosing the
Transmuter while the Transmuter and Plenty counts rose above the excess
count unspent. The flag was fixed in `f11ca57`; the rule order is
question (h) in section 10.

---

## 3. Vocabulary

Beliefs, Arbiter, Workflow and Watcher exist already and keep their names.

| Name | Meaning | Today |
|---|---|---|
| **Game** | Facts about the game: zones and their floors, crit-requirement floors, the bombs, contract rows | constants spread over modules (`WORLD1_LAST`, `MIN_SIGN_FLOOR`, `EXP_GAIN_FIRST_FLOOR`, zone tables) |
| **Account** | How far this account has progressed: veins unlocked up to which zone, owned suits | settings that look like preferences (`STAR_MAX_FLOOR` 60 = "veins unlocked up to Valley") |
| **Strategy** | What this run is for, as data: prestige rule, enabled activities, bomb order, drone rows, buy plan | `FLOOR_PRIORITY` + workflow toggles + `PETS_*` / `HAPPYBOT_*` settings |
| **Tuning** | How the bot does things whatever the goal: stock thresholds, hysteresis, timings | `BOMB_EXCESS_RANGE`, `MINE_HOLDS_MS`, detection thresholds |
| **Beliefs** | Typed observations with source, age and exactness | `features/beliefs.py` (exists; read-only adapters today) |
| **Stock level** | `unknown`, `empty`, `available` or `excess` for one bomb, with hysteresis | `bomb_policy.deep_category` (exists for deep runs only); elsewhere raw counts against `BOMB_EXCESS` |
| **Activity** | What the miner is doing now. Exactly one is active. It claims the floor | the arbiter's "floor owner" (journal only), plus `star_floor_active`, `_parked_final`, `floor_hold_until`, `target_floor` |
| **Bomb order** | The strategy's ranking of bombs for the one auto-fire slot | `deep_pick`'s `DEEP_VALUE` for deep runs; override order elsewhere |
| **Fact** | A named condition a table row may use (`exp_buff`, `hunting`, `crit_floor`, "Plenty is firing") | workflow condition kinds and ad-hoc tests inside rules |
| **Guard** | A safety rule applied to every decision, the same in every strategy | the "guessed floor" exit rule, applied at one of several exits |
| **Arbiter** | The pure function `decide(beliefs, strategy) -> Decision` | `features/arbiter.py` (exists; actuates only the bomb, and further overrides run after it) |
| **Actuator** | Code that makes one game control match the decision and confirms it | the tail of `manage_autofire`, `floors.move`, `drone_pause.fix_toggles`, `drone_suits` |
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

The tier says where a default lives. A preset may also pin a value from a
short declared list of Tuning keys (`stocks.excess` is the first). The
list is written down so it does not grow back into mode-prefixed settings.

Where today's settings go (examples, not the full list):

| Today | Tier | Becomes |
|---|---|---|
| `STAR_MAX_FLOOR` | Account | `veins_unlocked_to` (a zone); the star cap and the Veinmorpher limit both derive from it |
| `FLOOR_PRIORITY` | Strategy | the active preset and its `activities` |
| `PRESTIGE_TARGET_LEVEL`, `PRESTIGE_MAX_LEVEL`, `PETS_PRESTIGE_LEVEL`, `HAPPYBOT_PRESTIGE_LEVEL` | Strategy | `prestige.at_level` and `prestige.latest_level` of each preset |
| `HAPPYBOT_EXP_FLOOR`, `HAPPYBOT_EXP_EXCESS_FLOOR`, `EXP_GAIN_TARGET`, step parameter `exp_floor_tiers` | Strategy | `bombs.exp` (one rule: gate and start floors) |
| step parameters `resource_min`, `resource_bombs` (`_AUTOFIRE_STEP`) | Strategy | the resource entry of `bombs.order` and its stock level; no entry = resource bombs off |
| `STAR_CHASE_FROM_FLOOR` | Strategy | `activities.hold.floor` or `activities.star_follow.after_floor`; the Buy All use gets its own field |
| `CONTRACT_PLAN`, `BUY_ALL_PASSES`, `SELL_SURPLUS`, `CRAFT_BUY_UPGRADES`, `PRESTIGE_TRANSMUTER` | Strategy | `buy.*` |
| `STAR_PREFER_ZONE`, `VEINMORPH_MIN_FLOOR` | Strategy | `veins.zone` (shared by star following, vein spending and the Veinmorpher), `bombs.veinmorph` |
| `GRAINBOW_CHAIN_SUIT`, `GRAINBOW_CHAIN_SUIT_RESTORE` | Strategy | rows of `drones.suits` (7.4) |
| `CHAIN_RUN_FLOOR`, `chain_kept_running` | Strategy | `chain` (7.3); the crit-requirement floors move to Game |
| `BOMB_EXCESS` | Tuning | `stocks.excess`, with optional per-bomb values |
| `BOMB_EXCESS_RANGE` | Tuning | split in two: `stocks.start` (the `available` threshold) and `stocks.band` (hysteresis below `excess`), both 100 today |
| `BOMB_DESTRUCT_FLOOR`, `MINE_HOLDS_*` | Tuning | under `bombs` and `mine_holds` |
| `AUTO_RESUME_PAUSE_MIN` | System | section `operation` |
| `ARBITER_AUTOFIRE` | - | removed after the cutover (section 9, stage 3) |

`BOMB_EXCESS` stays in Tuning although it was last raised during a deep
run: it went 1050, 1500, 2000 as the bomb cap grew, and the owner calls it
"the avoid-waste threshold", which does not depend on the goal.

The registry (`config/registry.py`) already generates defaults, validation,
the API and the dashboard form from one row per setting. The strategy
schema is declared the same way, so the "Run settings" card is generated
from the active strategy's fields.

### Stock levels replace raw counts

Every rule that asks "do we have plenty of X?" uses a level, not a number:

| Level | Means | Default threshold |
|---|---|---|
| `excess` | spend it or it is wasted at the cap | `stocks.excess` (2000 live), kept down to `excess - stocks.band` once firing |
| `available` | worth starting | `stocks.start` (100), kept down to 0 once firing |
| `empty` | below that | |
| `unknown` | the count was not read, or the read is old | |

`unknown` is never treated as `empty`. What an unknown count does is
decided in one place, guard 3 (7.8): keep what is applied. Today
`deep_category` returns `empty` for an unread count, so this is one of the
differences the stage 3 replay has to show.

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
`world_of(floor)`, `has_veins(floor, account)`, `crit_floor(floor)`. This
replaces the nine floor notions and the bare 19 / 42 / 43 / 49 / 55
constants (inv. 5.11).

---

## 5. Strategy

A strategy is a frozen record. Field names are a sketch; the shape is the
proposal.

```python
Strategy(
    name="prestige",
    goal="Prestige points per hour",
    prestige=Prestige(rule="level", at_level=160, latest_level=185,
                      hold_max_min=8, hold_xp_fraction=0.5),
    activities={                      # absent = not done in this strategy
        "target_farm": {},
        "star_park":   {"from_floor": 19},
        "vein_spend":  {},
        "hold":        {"floor": 60},
    },
    veins=Veins(zone="deepest"),
    bombs=Bombs(
        order=(EXP, VEINMORPH, DESTRUCT, (RESOURCE, "excess")),
        park=(EXP, VEINMORPH, OFF),   # while parked on a star floor; no park order = use `order`
        exp=ExpRule(after_exp_gain=24, from_floor=44, excess_from_floor=38),
    ),
    chain=Chain(default="running"),
    drones=Drones(suits=(...)),       # rows, 7.4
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
- **The strategy owns the policy switches.** `auto_prestige`,
  `contracts_delve`, `grainbow_fire` and `target_upgrade`, and
  `contracts_buy` and `exp_gain_rush` which follow the buy plan, have no
  independent Auto switch. Their dashboard switch is the control for the
  strategy field, so a flip is saved as an override on the active preset
  and not in `workflow_auto.json`. Workflows that serve no goal (event
  ores, bomb rotation) keep a plain switch.
- **Offline tools produce strategy fields.** `tools/prestige_target.py`
  yields `prestige.at_level`; `tools/happybot_model.py` yields the happybot
  Exp floors; `tools/run_review.py` groups runs by strategy.

### Today's modes as strategies

Values are the code defaults. The live settings already differ (pets
prestige 163, happybot prestige 137, happybot excess floor 18), which is
what per-preset overrides look like. `farm`, `leveling` and `challenge`
are reconstructions from inv. 3.1, which marks its own rows as inferred.

| Preset | Prestige | Activities | Bomb order | Buy |
|---|---|---|---|---|
| `prestige` ("back to prestige runs") | level 160, latest 185, buff and XP-bar holds | target farm, star park, vein spend, hold 60 | Exp (after Exp Gain 24), Veinmorpher, destructive from 60, resource in excess; on a star park Exp, Veinmorpher, else off | Exp Gain first, 2 Buy All passes, contracts `prestige`, Transmuter before the prestige |
| `pets` (extends prestige) | level 160, no buffer | same | same | Buy All unlimited, Buy All before the prestige |
| `happybot` (extends pets) | level 135 | same | Exp from floor 30 (22 in excess), no Exp Gain gate, floor estimate allowed | same |
| `deep` ("deep dive", "deep run") | never | target farm, star park, vein spend, delve | in excess first: Veinmorpher, Transmuter, Plenty, Exp; then destructive from 60; then the same four while available. No park order: star floors use the same order | Buy All, contracts `deep` |
| `farm` (Grainbow resource farming) | never | target farm, rainbow, star park or follow, vein spend, delve | resource in excess, hunting rows apply | Buy All, contracts `deep` |
| `leveling` | never | none (climb only) | destructive from 60 | Buy All |
| `challenge` (extends any) | as needed | target farm | as base | upgrades off |

Two things this table makes visible that are hidden today:

- The floor modes `contracts`, `stars`, `veinmorph` and `progression` are
  not strategies. They are combinations of five activities (star park,
  star follow, vein spend, delve, hold), so they dissolve into the
  `activities` field. `veinmorph` is vein spend plus delve.
- "Chain stays running while upgrade buying is off" (inv. 2.2 item 4) was
  a challenge rule attached to the buying switch. With Chain running by
  default (7.3) it needs no rule at all.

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
| 3 | `rainbow` | drones are paused on a rainbow floor | hold, with a deadline | hunt up to floor, pause mode |
| 4 | `star_park` | a star buff shows | deepest star floor in the zone | from floor |
| 5 | `vein_spend` | the Veinmorpher is in excess and the floor the miner is otherwise held on or headed for has no wanted veins | a floor with the wanted veins | (uses `veins.zone`) |
| 6 | `star_follow` | a star floor exists, no buff needed | deepest star floor in the zone | after floor |
| 7 | `delve` | a contract floor is offered, a resource bomb is in excess, and the Veinmorpher is not in excess | the contract floor, for a hold time | hold seconds |
| 8 | `hold` | the run's deepest floor reached the hold floor | the hold floor | floor |
| 9 | `climb` | always | free | - |

The order is the arbiter's existing one (`arbiter.priority()`: target,
Grainbow, star, contract, floor Auto; star above contract by the owner on
2026-12-05) with the star cases, vein spending and the hold separated.

**A stock in excess can claim a place to be spent.** Owner 2026-12-11:
"Veinmorpher in excess does need to be able to move to a relevant floor
and spend." `vein_spend` is that claim: while the Veinmorpher is in
excess it moves the miner to a floor with the wanted veins (the zone a
waiting target is short of, else `veins.zone`; a star floor inside that
zone when there is one), and the claim ends when the stock leaves excess.
`delve` is the same idea for Plenty and the Transmuter, and the deep
floors are where Exp is spent. A bomb that can go to waste should have
one such activity. This matters more now that star floors no longer give
the Veinmorpher the slot by themselves (section 10, h).

Two owner conditions shape the claim:

- **No detour where none is needed.** `vein_spend` is on in every preset,
  and claims only when the Veinmorpher cannot be spent where the miner
  already is. In the prestige presets the hold floor (60) has veins, so
  the stock is spent there and the claim stays silent. The owner accepted
  this "as long as that premise holds", so the claim checks the premise
  itself: if the hold floor moves past the unlocked veins, the claim
  starts.
- **It comes before a contract hold, not inside one.** Owner: an excess
  "should pre-empt the next contract hold itself, not play inside it".
  While the Veinmorpher is in excess, `delve` makes no claim, and the
  contract-floor bomb row (7.1 row 5) has no Veinmorpher entry. This
  replaces the earlier exception that kept a Veinmorpher choice inside a
  contract hold.

What the activity model buys:

- **Claims are recomputed every tick.** When the star buff belief turns
  false, the `star_park` claim is simply absent, the next activity wins,
  and the floor actuator turns floor Auto back on. There is no "release"
  call to forget and no flag to leave set. The stuck park of inv. 5.6 was
  seen live on 2026-12-11 and patched in `f11ca57`; in this shape it
  cannot be written.
- **One flag set becomes one value.** `star_floor_active` (three meanings),
  `_parked_final`, `_buff_parked`, `floor_hold_until`, `target_floor`,
  `floor_auto._blocked`, the conditions `floor_free` and `delve_active` and
  the `hold_floor_s` side effect in `click_template` are all "which
  activity is active".
- **Memory is explicit.** A claim that must outlive its trigger (the 45 s
  contract hold, hysteresis on a stock level) keeps its memory in the run
  state with an expiry, updated once per tick. Reading a condition no
  longer changes it (inv. 5.12).

---

## 7. The decisions

The arbiter fills the Decision in a fixed order, and a later table may
read an earlier result: activity, floor, auto-fire bomb, Chain, drones and
suits, mine holds. The suit table can therefore ask "is Plenty the bomb
that fires?" without reading the screen.

Rows take their conditions from one shared list of named facts (`exp_buff`,
`hunting`, `crit_floor`, the active activity, a stock level, the chosen
bomb). A new condition is a new fact, defined once and usable by every
table.

### 7.1 Auto-fire bomb

Three questions that today's twenty override rows mix are separated.

**Is the bomb worth firing here?** (eligibility; mostly Game and Account
facts)

| Bomb | Worth firing when |
|---|---|
| Exp | the strategy's Exp gate is open and the floor is at or past the start floor for its stock level |
| Veinmorpher | the floor has unlocked veins, and the stock is in excess or the floor is in the vein zone from the minimum floor |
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
| 4 | 3x Experience buff | the buff shows and Exp is available | Exp. In a strategy that never prestiges: not over a Veinmorpher in excess, and from the destruct floor only while Exp is in excess |
| 5 | contract floor | activity `delve` | the resource bomb (a destructive floor keeps its bomb) |
| 6 | star floor | activity `star_park` or `star_follow` | the strategy's `park` order, if it has one; if no entry applies, continue with the value rows |
| 7+ | value rows | otherwise | the strategy's `order`: first entry that is worth firing at its stock level |
| last | nothing applies | | off |

Then the guards (7.8). Every row returns the bomb and a reason, and the
reason of the row that won is the explanation in the journal and the log.

`off` is an explicit entry. The prestige preset ends its park order with
it (today's behaviour there: resource bombs stay off on a star park). The
deep preset has no park order, so a star floor uses the deep order and a
stock in excess is burned first.

Compared with today: the legacy chain (inv. 1.2 rows 4-10), the arbiter's
copy, and the post-arbiter overrides (rows 12-19) become this one table
inside `arbiter.decide`. `manage_autofire` keeps only its first and last
thirds: read the panel, then switch and confirm.

### 7.2 Floor

The active activity's claim is the wanted floor. One actuator reconciles
it: move to a floor, hold, or keep floor Auto on. The floor Auto guard,
the star step, the Deep Delve jump and the target move become calls from
that one place.

### 7.3 Chain

Owner 2026-12-11: Chain "can be flexible". There is little downside to
leaving it on, because auto-fire always fires before Chain (the owner's
report from the game's Discord; not verified in game). The reason for
pausing it was to avoid wasting auto-fire bomb effects. It must run where
a floor has a crit requirement, to reduce missed ticks.

| # | Row | Applies when | Chain |
|---|---|---|---|
| 1 | crit floor | the exact floor has a crit requirement (Game fact; "Ultra crit+ only" from 55 today) | running |
| 2 | Grainbow hunting | `rainbow` enabled, exact floor in its range | running |
| 3 | strategy rows | any the strategy adds (a floor, a stock level, an activity) | as the row says |
| last | otherwise | | the strategy's `chain.default`, running unless set |

Guard 2 applies: no Chain change on a guessed floor. `CHAIN_RUN_FLOOR`
and `chain_kept_running` become a strategy row and the default; the
coupling to the buying switch goes away.

### 7.4 Drones and suits

Owner 2026-12-11: drones "need to be flexible enough to handle some
additional conditions", for example Midas on only while the Bomb of Plenty
is in use, otherwise Veinseeker.

**Pause mode.** From the `rainbow` activity only: its pause mode while
hunting, else off, and never changed while a rainbow is on screen.

**Suits.** One row list per strategy (`drones.suits`), top row wins per
slot. Rows are data, because this is where the owner expects to add
conditions; the conditions are the shared facts.

| # | Row | Applies when | Suit |
|---|---|---|---|
| 1 | golden clear | the `rainbow` activity clears a golden rainbow floor | Chain Bomber in place of the configured suit, put back after |
| 2 | Plenty in use | Plenty is the auto-fire bomb, or a Plenty pulse is being fired | Midas |
| 3 | otherwise | | Veinseeker |

Row 1 is today's `GRAINBOW_CHAIN_SUIT` and its restore switch. Rows 2 and
3 are the owner's example. A suit change is a menu visit and fuel burns
only while a suit is equipped, so the suit actuator needs a minimum time
between changes; otherwise a bomb that alternates every tick would swap
suits every tick.

**Fixed toggles.** The right "Drones Paused" toggle (always running) and
the Cherry toggle (always paused) are not decisions. They are in the
guard list (7.8).

### 7.5 Mine holds and other bomb spending

- **Mine holds** stay a background reflex. The arbiter sets one Decision
  field, `mine_holds: allowed`, from the exact floor and the active
  activity, and the worker reads only that. Their bomb side is the Plenty /
  Transmuter eligibility row in 7.1. Grainbow's floor range stops gating
  them by accident (inv. 2.2 item 8).
- **Fire All rotation, Cherry spend, Chaos Totem** (inv. 1.3) stay
  workflows. They read stock levels from the same place as the tables, not
  `BOMB_EXCESS` directly.

### 7.6 Prestige

`prestige.decide(beliefs, strategy) -> due | wait | never`, with a reason,
in this order: the strategy says never; a target holds the prestige; the
level rule; the buff and XP-bar holds up to their cap; the latest level;
the stall safety net. The `prestige_level` watcher only asks for an
earlier check. Because the check reads the strategy rather than a workflow
switch, a watcher cannot prestige while prestiging is off (inv. 5.7, still
present at `f11ca57`: `queue_run` checks only the master switch and the
slug).

### 7.7 Buying and selling

Buy plans are data chosen by the strategy; `_CONTRACT_PLAN_PASSES` and the
targets queue already have this shape. The Upgrades branch (Buy All,
pickaxe only, Exp Gain first, pass limit) becomes one function
`buy.upgrades_action(beliefs, strategy)`, and `craft_and_buy` asks it
instead of testing five conditions. `econ.buy_all_spent` no longer needs
to know the floor mode (inv. 2.2 item 3).

Gems get one written policy in the same place: what is automated (lootbug
speed-up, gild costs), what is never automated, and whether an armed
gem-cost target blocks the lootbug bank (inv. 5.17).

### 7.8 Guards

Guards run after every table, in every strategy, and their list is short
enough to read in full:

1. **Guessed floor.** A row that depends on the floor may only keep the
   current state or switch off. Exceptions are declared per bomb and per
   strategy (`bombs.exp.floor_estimate_ok` in happybot), not coded as a
   later override.
2. **Destructive bombs and Chain changes need an exact floor.**
3. **An `unknown` stock keeps what is applied.** It never counts as empty.
4. **The screen is the truth for the slot**: hysteresis starts from the
   bomb that is firing, not from memory.
5. **Fixed toggles**: right drone toggle running, Cherry toggle paused.
6. **Paused**: nothing actuates.
7. **The Exp floor** (owner 2026-12-12, live `68ce27a`): no Exp Bomb below
   `EXP_MIN_FLOOR`. The pick becomes the Veinmorpher when its row qualifies,
   else the resource bomb, else off. The prestige's forced bomb (row 1, an
   input) is exempt. It runs last, so it also replaces an Exp that guard 1
   kept, because the owner's rule says a guessed floor uses the guess.

This restores the single exit the 2026-12-04 owner rule asked for
(inv. 5.3). Guard 7 is the one guard that substitutes a bomb: it only ever
moves away from Exp, which is what the owner asked for.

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
| 0 | Journal what the journal lacks (below); log live setting changes to `bot.log`; fix inv. 5.7 on its own (5.6 was fixed in `f11ca57`) | bug fixed only | unit tests; one live run |
| 1 | `features/strategy.py`: `current()` built **from today's settings and toggles** (an adapter). Replace every `prestige_runs()`, `deep_run()`, `pets_mode()`, `happybot_mode()`, toggle read and `chain_kept_running()` with a strategy field. Each journal record carries the strategy snapshot | none | the full unit suite unchanged; journal identical before and after apart from the new field |
| 2 | Strategy becomes the source: presets, per-preset overrides, migration of saved settings to the nearest preset, dashboard selector. The strategy owns the policy switches (section 5) | none intended; the owner switches one thing instead of five | migration test on a copy of the live `user_settings.json` and `workflow_auto.json` |
| 3 | Bomb table in the arbiter (7.1), guards last; delete the legacy chain, the post-arbiter overrides and `ARBITER_AUTOFIRE`; single caller | each difference listed and agreed first | replay (below), review every difference; then shadow, then cut over |
| 4 | Activities actuate the floor (section 6); Chain, drone and suit tables (7.3, 7.4); remove the floor flags | none intended for the floor; the owner's Chain and suit rows are new | shadow the floor owner (already journaled), then cut over |
| 5 | Prestige policy and buy plans read the strategy; triggers only wake | none intended | unit tests; one prestige per preset |
| 6 | Settings tiers: Account and Game modules, per-bomb stock levels, split the "floors" section | none | settings migration tests |

Stage 1 is the cheapest and pays at once: every place where a mode leaks
into general code becomes a named field in one file, without changing
what the bot does.

**What the journal must hold before stage 3.** The old path cannot be
replayed offline: `early_swap`, `econ_override`, `star_park_bomb` and
`exp_gate_open` read module memory, econ state and settings. So the "old"
answer has to be the recorded bomb that was actuated, and each record
needs every input the new table reads. Today a record holds the arbiter's
choice, the beliefs, and the settings the arbiter itself reads (the `cfg`
belief, 19 keys). Stage 0 adds:

- the bomb that was actuated, and the forced bomb when a prestige set one;
- the Exp Gain level and whether the Exp gate is open;
- whether the run is in World 2 and its deepest floor;
- the parked floor and whether it is the climb floor;
- `PRESTIGE_TRANSMUTER`, `FLOOR_PRIORITY` and `STAR_CHASE_FROM_FLOOR`
  (replaced by the strategy snapshot from stage 1).

The stage 3 replay uses only records written after stage 1, and needs
coverage in the manner of `arbiter_journal.py --ready`: a prestige run, a
deep run, a contract jump, a star park, a 3x Experience buff and target
farming. Stage 3 therefore waits on data, not only on code.

---

## 10. Decisions (owner, 2026-12-11)

Everything this document asked is answered. Nothing is open.

### Shape

| Question | Answer |
|---|---|
| The names Strategy and Activity | accepted |
| Tables in code, parameters and choices on the dashboard | accepted. The bomb order, the activity list and the drone rows are strategy data; the situation rows, the facts and the guards are code |
| One fixed activity priority for all strategies | accepted |

### Behaviour

| # | Question | Today | Decided |
|---|---|---|---|
| a | Resource bombs while holding the climb floor in prestige runs | off, as a side effect of `star_floor_active` (inv. 2.2 item 7) | on: the hold is not a star park. The Veinmorpher is preferred over them there |
| b | After the Exp Gain gate opens, Exp against the Veinmorpher on a floor below the Exp start floor | Exp wins only where the Veinmorpher would have fired (`exp_after_gain`) | Exp only from its start floor; star parks use the `park` order |
| c | Contract hold against the deep-run order | differs with `ARBITER_AUTOFIRE` (inv. 5.4) | the resource bomb keeps the contract floor (7.1 row 5 above the value rows). A Veinmorpher in excess pre-empts the next contract hold and does not fire inside one (section 6) |
| d | `contracts_buy` floor jump | in every floor mode (inv. 5.8) | only through the `delve` activity |
| e | Lootbug bank while a gem-cost target is armed | skipped, against the 2026-12-05 owner rule (inv. 5.17) | not skipped ("definitely") |
| f | Chain | paused shallower than `CHAIN_RUN_FLOOR`; always running while upgrade buying is off | flexible, running by default, always on crit-requirement floors (7.3) |
| g | The 3x Experience buff in a run that never prestiges | Exp over every other bomb below the destruct floor | Exp takes the slot, except over a Veinmorpher in excess (7.1 row 4) |
| h | Star floors in deep runs | the Veinmorpher whenever it has charges (`star_park_bomb`) | excess first: star floors use the deep order (7.1 row 6). In return a Veinmorpher in excess must be able to move to a relevant floor and spend (`vein_spend`) |
| i | `vein_spend` in the prestige presets | no such move | enabled, silent while the hold floor has veins (section 6) |
| j | Drone suits | one fixed swap for golden clears | rows with conditions: Midas while the Bomb of Plenty is on auto-fire or a Plenty pulse fires, otherwise Veinseeker (7.4) |

In (c) the owner wrote "Veinseeker excess"; it is read here as the
Veinmorpher bomb, since the Veinseeker is a suit and has no stock.

### What the running bot does and does not do yet

These answers are rules for the bot, not only for the redesign.

- **Built:** (g) and (h), in `24e4ac2` (`bomb_policy.exp_buff_fire`,
  `floors.star_park_bomb`), and (c) and (e) in `3c148e6`
  (`bp.contract_hold`, `lootbug._detect`), ahead of the redesign and in
  today's override form. The stuck park of inv. 5.6 was fixed in `f11ca57`.
- **Not built:** a, b and d still behave as in the "Today" column;
  f (Chain) still follows `CHAIN_RUN_FLOOR`; i (`vein_spend`) and j (the
  suit rows) do not exist. Each is a bot-changing commit of its own, or
  arrives with the stage that replaces the code concerned (stage 3 for the
  bomb rows, stage 4 for the activities, Chain and suits).
- **The pairing in (h)** holds today only where the miner is on a floor
  with veins, or in the `veinmorph` floor mode. Past the unlocked veins a
  Veinmorpher in excess has no floor to move to until `vein_spend` exists.

---

## 11. Where new things go

| Adding | Put it in |
|---|---|
| A new thing to detect on screen | a watcher, and a belief key for what it saw |
| A new thing the miner can be doing (an event floor, an obelisk fight, a dig) | an activity: its claim, its place in the order, its bomb row |
| A bomb that goes to waste because nothing takes the miner where it is useful | a spend activity like `vein_spend` or `delve` |
| A new owner preference between bombs | the strategy's bomb order |
| A new condition for Chain, a drone or a suit | a row in that table; a new fact if no existing one says it |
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
game/                 zones, crit floors, bombs, contract rows (pure data)
config/               registry (Tuning, System, Account), strategies.py (presets)
features/beliefs.py   observations in; run state (persisted) for memory
features/policy/      pure: strategy.py, facts.py, activities.py, autofire.py, chain.py,
                      drones.py, prestige.py, buy.py, guards.py
features/arbiter.py   decide() calls the policy modules, builds the Decision, journals
features/actuators/   floor.py, autofire_slot.py, chain.py, drones.py (lock, tap, confirm)
features/workflows.py the step engine; config_workflows.py the tap scripts
features/watchers.py  detectors -> events
```

`features/floors.py` (2068 lines) is the module that mixes all three verbs
today. It splits along them: reads to beliefs, rules to `policy/`, taps to
`actuators/`.

---

## 12. Alternatives considered

- **Presets only.** Bundle today's switches under named presets and change
  nothing else. Cheapest, and it fixes inv. 3.1, but the override order,
  the back-to-back actuation and the mode leaks stay.
- **A user-editable rule language** (conditions and actions in JSON, or a
  behaviour tree). Most flexible. Rejected as the base: the owner's rules
  are orderings and thresholds ("vein > transmuter > plenty > exp", "only
  after Exp Gain 24"), which a bomb order and a few parameters express
  directly; a rule editor is hard to use from a phone and hard to verify
  against a live game. The drone rows (7.4) go as far in that direction as
  the owner has asked for: rows are data, but the conditions come from a
  fixed list of facts.
- **A numeric value model** (XP or resources per charge by floor, pick the
  maximum). Attractive, and the offline tools already estimate parts of
  it. Rejected as the base: calibration is a research task and the owner
  reasons in orders. It fits later as a tool that proposes a bomb order.
- **Per-activity bomb orders** instead of one table. Each activity would
  carry its own list. Rejected: priority would again be spread over
  several places; one table with the activity as a column keeps it on one
  screen. The `park` order is the one exception, and the owner's answer to
  (h) removed it from the deep preset.
