# Combo rows: bombs and drones per situation (implementation plan)

Status: agreed with the reviewer (Fable), 2026-12-27; waits for the owner. Nothing here is built.
Section 10 records what the review changed and what was disputed.

## 1. Goal and owner decisions

Replace the named suit protocols and the bomb priority rules with one table
the owner reads and edits directly: a row per situation, each naming its bombs
and its drones.

Owner decisions, 2026-12-27:

- Rows per activity (star hold, target ore, target veins, everything else)
  instead of named policies. Details behind an expander.
- "There is no such thing as excess any more." Every special case listed in
  section 7 as removed is approved for removal.
- A row can change at a given floor. `deep` keeps Plenty at every depth for
  now: Mega from floor 90 is **not** carried over.
- The Transmuter pulse stays; it is "just too useful".
- Remove the other hold modes, but keep what stronger actions need from them.
- Something more aggressive is wanted for difficult floors: clicks, and
  perhaps firing many Megabombs by hand.
- Remove Grainbow. The Transmuter pulse covers it.

## 2. Facts the plan rests on

Live bot, 2026-12-27, unless noted.

- Stocks: Exp, Plenty, Transmuter and Veinmorpher 23,000-26,000 all day.
  `stocks.excess` is 10,000, so "in excess" is always true for them.
- Mega and Infinity are different: 0 to 19,000. While not firing, Mega gained
  a median of about 245 charges a minute over 20 windows (68 to 467),
  Infinity about 200. The bomb rotation (every 10 min) fires all of them once
  the count passes `stocks.excess` (Mega 10,322 -> 834 at about 14:40).
- `deep` fires Plenty everywhere except on vein targets (Veinmorpher).
  `prestige` fires Plenty to floor 21 and Exp from 22.
- The pulse runs in every strategy: one Transmuter per auto-fire tick, timed
  40 ms before the auto bomb lands.
- **Clicks already run**: `TRANSMUTE_HOLD_CLICKS` 4 from floor 43, about 3.4
  presses per tick sent. Trial of 2026-12-20 on floor 84: 10.6 -> 17.7 sets a
  minute at 4.8 presses per tick while sets took about 6 s; no gain once a set
  died within 2 ticks (docs/PULSE_CLICKS.md).
- **Farm pulse** (`BOMB_FARM_PULSE`, off) is the opposite of aggressive: it
  keeps auto-fire off while a target farms and fires one Transmuter and one
  Plenty every 50 s. It was built to save charges.
- The bomb table and the floor code work out the activity separately. In 91
  of 690 checks the table said `vein_spend` while the floor claim was `climb`.
- Fire modes: a tap in slow mode fires one charge of the selected bomb.
  Holding Fire in rapid mode fires hundreds a second. In Fire All mode two taps
  spend the stock. Selecting a bomb does not change the auto-fire slot while
  auto-fire is on. A hand fire does not disturb the auto-fire tick.

## 3. The model

A **combo** has four parts:

| Part | Values | Role |
| --- | --- | --- |
| `auto` | exp, plenty, transmuter, veinmorph, mega | the auto-fire slot |
| `pulse` | transmuter, off | marks each rock set just before the auto bomb lands |
| `extra` | `{"clicks": n}`, and `"bombs"` beside it if section 8 earns it | extra damage after the auto bomb lands |
| `drones` | up to 3 suits in priority order, or `leave` | suits worn |

`extra` is its own part, beside the pulse and not a kind of pulse: the pulse
decides what a set yields, `extra` how fast it dies. They share one clock, in
the order mark, auto bomb, extra damage, refill. Clicks and hand-fired bombs
can be on together.

A **row** is a base combo plus optional **floor steps**. A step names a floor
and only the parts that change. For each part, the step with the largest
`from` not above the current floor that names the part decides; without one,
the base does.

    {"auto": "plenty", "pulse": "transmuter", "extra": {"clicks": 0},
     "drones": ["elixir", "bombbear", "void"],
     "steps": [{"from": 43, "extra": {"clicks": 4}}]}

Four rows:

| Row | When |
| --- | --- |
| `star` | claim `star_park` or `star_follow`, and the miner is on the star floor |
| `target_ore` | claim `target_farm` without `target_veins` |
| `target_veins` | claim `target_farm` with `target_veins` |
| `other` | everything else: climb, hold, delve, on the way to a star |

The claim is the one `arbiter.decide` computes in the same check
(`features/policy/activities.py`), with the claim memory passed in as the
floor step does. `floors._decide_bomb` does not pass it today.

Not rows: the prestige's forced bomb (`buy.prestige_bomb`; it keys on the
workflow's `forced` input before any row is asked, and suits are left alone),
Chain and the drone pause (`chain.*`, `drones.pause_below_floor`, unchanged).

Fixed rules, not configurable:

1. **Backup** (Exp, Plenty, Transmuter, Veinmorpher). The auto bomb has no
   charges, or is the Veinmorpher below the last vein floor: Plenty. Plenty has none either: the fullest of Exp,
   Veinmorpher and Transmuter. A bomb that ran out is used again from 50
   charges. The floor part does not apply to `target_veins`: the export can
   lag behind a zone just unlocked. The reason names the backup.
2. **`mega`** means Mega or Infinity, whichever has more, and Founders when
   both are low. This is today's `bomb_policy.pick_destruct` with
   `BOMB_DESTRUCT_MIN` and its own restart count, unchanged. It always yields
   a bomb, so rule 1 never applies to `mega`.
3. **Unknown stock, or paused:** keep what is applied.
4. **Guessed floor:** a part that is the same in every step is used; a part
   that depends on the floor keeps what is applied (`auto`) or is off (`pulse`
   and `extra`). Suits change only on an exact floor, as today. Mega no longer
   needs an exact floor of its own: a row that names it everywhere means it.
5. `pulse` is off while the auto-fire slot shows the Transmuter. The worker
   reads the slot on its own frame, as it does today.
6. `extra` needs the pulse: its timing comes from the pulse's clock. The card
   greys it out, with the reason, while the pulse is off.

## 4. Storage and API

- `strategy.rows.<preset>.<row>` in `config/user_settings.json`, beside
  `overrides` and never inside it: that dict holds the prestige level and the
  arming marker, and its code assumes flat fields. A whole row at a time.
  Preset defaults live in `config/strategies.py`. `STORE_VERSION` 4 -> 5 in
  PR 3, not before.
- All writes go through `strategy._commit`.
- Strict validation on the API. Lenient on load: an invalid row falls back to
  the preset's row with a warning and never touches the prestige fields.
- `GET /api/combos`: active preset, rows (value, preset value, changed), the
  bomb and suit choices, saved combos, and `now` (row, floor, applied bomb,
  why, suit status).
- `PUT /api/combos/<row>` `{"preset", "value"}`; `DELETE` resets to the preset.
  Same stale-preset check as `/api/strategy/field`, atomic write, live at the
  next check. After a save, `floor_manager` is queued so it acts at once.
- "Reset all" on the Strategy card does not touch rows; the card has its own.

### Defaults in the repo

Pulse `transmuter`, clicks 0. This turns the pulse on by default; today's repo
default is off.

| Preset | star | target_ore | target_veins | other |
| --- | --- | --- | --- | --- |
| deep | Plenty | Plenty | Veinmorpher | Plenty |
| prestige, pets, happybot | Plenty, 22 Exp | Plenty | Veinmorpher | Plenty, 22 Exp |
| platinize | Veinmorpher | Plenty | Veinmorpher | Veinmorpher |
| leveling | Plenty | Plenty | Veinmorpher | Veinmorpher, 79 Plenty, 90 Mega |

### Carrying the live settings over

One pure function, `rows_from_legacy(settings, store, preset)`, turns the old
controls into rows. In shadow (PR 2), and in PR 3 while `COMBO_ROWS_ACTUATE`
is off and no rows are stored, it runs on every check, so a change of an old
control is followed. Whenever the switch is on and the store has no rows, the
result for every preset is written to the store. That covers the first time,
and a store an older build has rewritten. While rows are stored, the old
controls are never read into them.

| Old control | Becomes |
| --- | --- |
| `PLENTY_FIRST`, `DEEP_RESOURCE_BOMBS`, preset order | `auto` per row |
| Exp start floors, `EXP_MIN_FLOOR`, `HAPPYBOT_EXP_*` | an Exp step |
| `BOMB_DESTRUCT_ON`, `_FLOOR` | a Mega step, only where today's table really picks Mega (not on `deep`) |
| `TRANSMUTE_HOLD`, `_BANDS` | `pulse` per band; off becomes `off`, the other hold modes become `transmuter` |
| `TRANSMUTE_HOLD_CLICKS`, `_MIN_FLOOR` | an `extra` step (live: 4 from 43) |
| `drones.protocol` | drones per row; `off` becomes `leave` |
| a `stars_*` protocol | its Plenty suits where the row's bomb is Plenty, its other suits elsewhere |
| `drones.switching` | unchanged: the card's "Drone swapping" switch |

`pets` has protocol `off` with switching on, so without the `leave` rule it
would start swapping suits.

## 5. The card (Home, "Bombs & drones")

Replaces the Drones protocol row on the Strategy card and, on Run settings,
"Plenty before Veinmorpher", "Megabomb by depth", "Megabomb from floor" and
"Transmute hold".

- Collapsed row: name, one summary line ("Plenty + Transmuter pulse, from 43
  +4 clicks / Elixir, Bomb Bear, Void"), a NOW badge on the row in use.
- Expanded row: a control per part, "Change at a floor" to add a step, Reset.
- Inline warnings, never refusals: Veinseeker or Veinmorpher below the last
  vein floor; any drone below `drones.pause_below_floor`.
- "Copy from" (PR 4): another row, a saved combo, or what the row was before.
- Follows the Targets view's rules: only the changed row is sent, and rows are
  not redrawn under a finger or an open field.
- Checked with `tools/dashboard_preview.py` and `tools/dashboard_shots.mjs` at
  phone size. No controls clicked on the live dashboard.

## 6. Pull requests

**PR 1. Remove Grainbow and the farm pulse.** Both are off.
- Delete: workflow `grainbow_fire`, steps `grainbow` and `farm_pulse`,
  `floors.grainbow_mark` and helpers, `floors.farm_pulse`, the star stream's
  rainbow hold, `activities.rainbow` and its claim, the `farm` preset, the
  golden-clear suit path and `drones.chain_clear`, `BOMB_GRAINBOW_*`,
  `BOMB_FARM_PULSE`, the Grainbow rows in `chain.py`, `drones.py`,
  `guards.py`, `mine_holds.py`, `lootbug.py` and `arbiter.py`, the report
  section, editor entries.
- Keep: rainbow burst detection where star catching and the pulse summary use
  it; the drone pause mode button, reduced to "keep it off".
- **Trap:** the pulse runs only while `hunting is False`. The fact must read
  False until its last reader is gone, never None. Test: a `deep` decision on
  an exact floor still carries the Transmuter hand.
- Migration: a store whose active preset is `farm` becomes `deep`, never
  prestiging.
- Done when: no `grainbow` in runtime code outside migration; star, floor,
  lootbug and stuck-guard tests pass; a live hour shows normal star catches
  and an unchanged pulse summary.

**PR 2. Rows in shadow.** No change to what the bot does.
- New pure module `features/policy/combos.py`: `row_for(claim, facts)`,
  `resolve(row, floor, exact)`, `decide(facts, rows)` -> auto, pulse, extra,
  drones, row, why. Plus `rows_from_legacy` and the store schema and
  validation, unused by the bot so far.
- The arbiter journals the combo answer beside the actuated one.
- **Grid test:** old table against rows for all six presets, every floor band
  and situation, with the repo defaults and with a small fixture of today's
  live bomb and hold keys (the real file is not in git).
- `tools/strategy_replay.py --combos` replays recorded decisions. Suits are
  replayed with switching treated as on, because it was off for much of the
  record.
- Done when: grid and replay plus one live day show only the expected
  differences:
  - `vein_spend` in the table while the claim is `climb`;
  - a target outranked by a star buff becomes the `star` row, vein targets
    included;
  - guessed floors, among them Happy-Bot's Exp on a guessed floor, which goes;
  - prestige-family star parks on floors 19-21 fire Plenty, not the
    Veinmorpher.

**PR 3. Cut over, with the card.**
- `arbiter.decide` takes bomb, hand, extra and suits from the combo decision,
  behind a live switch `COMBO_ROWS_ACTUATE`, deleted again in PR 5.
- **On,** it covers everything at once: bomb and hand, the worker's steps, the
  suit actuator and the rotation rule. Every reader of the hold mode (the
  worker's `blocked()`, the Chain row, the drone toggle) gets it from the row,
  and `TRANSMUTE_HOLD_BANDS` is ignored.
- **Off,** all of that returns to the old rules. The card says "old rules in
  use" and is read-only. Stored rows are kept and come back unchanged when it
  is switched on again; old controls edited meanwhile are not merged in.
- The four replaced entries on Run settings and the protocol row are hidden
  while the switch is on and shown while it is off. PR 5 deletes them.
- The decision carries the row's steps for `pulse` and `extra`; the hold
  worker resolves them against its own floor on every tick. A resolved value
  would lag up to 30 s behind a floor change.
- Rows never ask for the other hold modes, so from here they are gone in use.
- While any row of the active strategy names Mega at any step, the rotation
  does not Fire All Mega or Infinity. Any row, because rows change every minute
  or two and the stock must be there when the floor is reached. The test sits
  in the `bomb_count_gt` condition, so custom workflows get it too.
- One suit actuator (`drone_suits.settle`); the interim switcher is skipped.
- `config/user_settings.json` is backed up before the first start.
- Done when: a live check of each row (bomb slot, pulse, clicks, suits) on
  `deep`, and an edit from the phone taking effect at the next check.

**PR 4. Copy and saved combos.** Up to 20 named combos in
`strategy.saved_combos`; applying one copies it. The value a row had before
its last change is in the same list.

**Trial.** Section 8. Arm A needs no code and can run before PR 1; the rest
after PR 3 and before PR 5.

**PR 5. Delete the old rules and the other hold modes.** After at least two
quiet days on PR 3 and the trial's result.
- Everything in section 7 marked removed: `policy/autofire.py`,
  `legacy_autofire.py`, `hold_bands.py`, suit protocols, `PAIRS`,
  `SUIT_SWITCH`, `SUIT_PROTOCOL_ACTUATE`, `COMBO_ROWS_ACTUATE`, and the
  settings behind them. The settings migration drops the keys.
- `bomb_policy.py` keeps `pick_destruct`, `delve_next`, `prefer_ranges`,
  `in_prefer` and `prefer_text`: Deep Delve and star picking use them.
- `alternate` and `inverted` (transmute+pulse), their settings and the Chain
  and drone coupling. The press scheduler goes too unless the trial chose a
  design that uses it. The selected-bomb and slow-mode gates, the phase clock,
  the click burst and its marks gate stay.
- `TRANSMUTE_HOLD_HAND_PRESS_MS` stays: the pulse uses it.

**PR 6. Extra bombs**, only if the trial shows they beat what exists.

Each PR: CI green, one crq pass, findings handled, automator told before the
merge, docs and changelog updated.

## 7. What goes and what stays

Removed: excess and available levels in bomb choice; `PLENTY_FIRST`;
`DEEP_RESOURCE_BOMBS`; `bombs.order`, `.park`, `.exp`; Exp tiers,
`EXP_MIN_FLOOR`, `HAPPYBOT_EXP_*`, the Exp Gain gate on bombs, Plenty until
Exp Gain; `BOMB_DESTRUCT_ON` / `_FLOOR`; the Veinmorpher's zone, minimum floor
and excess rules; `vein_spend`; star-park order and `STAR_EXP_MIN_FLOOR`;
Transmuter or Plenty by stock while farming; `EXP_BUFF_AUTOFIRE`; the
mine-hold bomb rule; the contract-floor bomb; Frogger for Veinseeker; the
legacy shadow; the interim suit switcher; Grainbow; farm pulse; the other hold
modes.

Kept: `stocks.excess` for the bomb rotation and Deep Delve only;
`pick_destruct`; the prestige bomb; Chain; drone pause; pulse and click timing
settings, under Settings > Tuning.

Three consequences to handle on purpose:

- **`vein_spend` also moves the miner**, not only the bomb. Without it the
  presets that leave it on (`happybot`, `platinize`) stop detouring to vein
  floors.
- **Deep Delve.** `activities.delve` refuses while the Veinmorpher is in
  excess, so today it can never start. Removing `vein_excess` makes it able to
  start again if switched on. It is off on the live strategies.
- **Floor modes `veinmorph` and `delve_stars`** ask `vein_excess` whether to
  follow stars. It is always true now, so they become "follow stars".

## 8. More aggressive extras: trial, then PR 6

At a tick of about 0.56-0.8 s Mega's income pays for roughly 2 to 3 charges
per tick. Four ways to spend more force on a hard floor, in trial order:

| Arm | What | Costs | Needs |
| --- | --- | --- | --- |
| A | More clicks: 8 presses, 1000 ms window (the best arm of 2026-12-20, never applied) | 2-3 % of Transmuter ticks | settings |
| B | Mega on auto-fire, pulse and clicks kept | Plenty's yield on those floors | a floor step, after PR 3 |
| C | Bombs by hand between ticks: select Mega, fire k, select the Transmuter again, every m ticks | up to one Transmuter tick per burst | new code: a fast select |
| D | Transmuter on auto-fire, Mega as the standing hand bomb, k per tick, no reselecting | Plenty on those floors; the marks stay | the press scheduler, plus Mega in its slot list |

- Baseline: today's setting (4 clicks). Same floor, same bomb, 4 min per arm,
  sessions under 15 minutes, on a floor where a set takes 4 or more ticks.
  `tools/click_trial.py` with new arms.
- The tool patches the old click settings, so A runs as it is only before the
  cut-over. PR 3 teaches it to write and restore a row through `/api/combos`.
- A and B come first: no new code, and B is already an owner option from PR 3.
- **C** is built as a trial only if A and B leave hard floors slow. Measure
  first, by hand: does each quick tap in slow mode fire a charge, and how soon
  does a selection show? The existing select path takes the action lock and
  waits 0.5 s, so C needs its own path. It takes the lock without waiting and
  skips the burst if the lock is busy or a star tap is wanted.
- **D** is last because it needs the most code. Like B it drops Plenty, so it
  must beat B, not only the baseline. Rows cannot express it: it would run with `COMBO_ROWS_ACTUATE` off, on the old
  transmute+pulse band with Mega added to its hand bombs.
- **Safety for C and D:** every Fire tap has its own fresh frame showing the
  bomb selected and slow mode, as the pulse has today, so a mode flip can at
  most arm Fire All, not fire it. gRPC input only. Rapid mode is not used: one
  late release spends the stock. Bursts stop below `keep` charges, read from
  the decision's count.

If C wins, the setting is
`"extra": {"clicks": 4, "bombs": {"count": k, "every_ticks": m, "keep": 500}}`.

## 9. Risks

| Risk | Answer |
| --- | --- |
| Prestige safety | No prestige field, rule or level is touched; rows are stored outside `overrides`; `tests/test_prestige_safety.py` stays green |
| Something is wrong after the cut-over | `COMBO_ROWS_ACTUATE` off: old rules at the next check, no restart; rows are kept |
| An old build reads a version 5 store | It keeps every prestige field but rewrites the store without the rows. The backup is then the only copy |
| A row edit while the bot acts | One decision reads one snapshot of the store |
| Suit menu visits when a step changes drones | Same retry and back-off as today; the card notes it |

## 10. Review

Reviewer: Fable, 2026-12-27.

Adopted: the hold modes are deleted after the trial, not before (1); clicks
and bombs can run together, a fresh frame per Fire tap, the corrected Mega
income, the rotation rule in the cut-over (2); rows computed from the live
settings, with a mapping table (3); corrected `leveling` and a grid test for
all presets (4); suits replayed with switching on, fuller list of expected
differences, claim memory (5); `extra` needs the pulse (6); steps resolved by
the worker (7); no floor limit on `target_veins`, "empty" defined (8);
`bomb_policy` keep list (9); the `hunting` trap (10); a live switch (11); rows
stored outside `overrides` (12); step wording (13).

Second round, all adopted: rows written when the switch first turns on, and
the store version moved to PR 3; what the switch covers and what happens to
rows while it is off; the band setting ignored once rows act; rule 2 kept
apart from rule 1; the rotation rule on any row, in the condition; pulse on a
guessed floor; how the trial tool drives each arm.

Disputed, and accepted by the reviewer:

- **Trial order (2).** The reviewer put Mega as the standing hand bomb second.
  It is last here, because it needs the most code. (The first reason given,
  that it loses the Transmuter marks, was wrong: the Transmuter would be on
  auto-fire, and Plenty is what drops out.) More clicks goes first: it costs little and needs no
  code.
- **Saved combos and "Copy from" (12).** Not over-built: the owner asked to
  "edit and view presets" and approved the card with this control. It moves to
  its own PR so that it does not weigh on the cut-over. Undo as a button is
  dropped; the previous value is one entry in the copy list.
- **Star parks on floors 19-21 (4).** Not reproduced: a three-floor band
  firing the Veinmorpher is a leftover of the park order. Listed as an
  intended difference.
