# Combo rows: bombs and drones per situation (implementation plan)

Status: built. Approved by the owner on 2026-12-27 for PRs 1 to 5; PR 5, which deletes
the old rules, was built on 2026-12-30 (section 13 says what it did and where it differs
from the text below). PR 6 and the
hard-floor trial (section 8) are skipped for now (owner). Section 10 records
what the review changed. Section 11 is the binding interface contract,
section 12 the numbered requirements the finished work is checked against.
Where an earlier section and section 11 disagree, section 11 wins.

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
- The Infinity Bomb is a choice of its own. Order of the bomb choices (game
  order): Plenty, Exp, Mega, Infinity, Transmuter; the Veinmorpher, which the
  owner did not place, comes last. The dropdown shows the bombs' icons.
- Skip PR 6 and the hard-floor trial for now.

Owner decisions, 2026-12-28, after a night on the rows:

- The clicks and their floor are set once for the whole card and a row may
  override them; "almost always those will be the same for all roles".
- The bomb that replaces the Veinmorpher past the last vein floor is settable,
  at the top of the card and beside the bomb choice of a row that uses it.
- Those two are the whole of "make from-floor considerations a bit simpler":
  the per-setting "+ at a floor" lists stay, and the rows in use end up with no
  floor changes at all. One value for the card, not one per preset.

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
| `auto` | plenty, exp, mega, infinity, transmuter, veinmorph | the auto-fire slot |
| `pulse` | transmuter, off | marks each rock set just before the auto bomb lands |
| `extra` | `{"clicks": n}`, or absent: the card's clicks default | extra damage after the auto bomb lands |
| `drones` | up to 3 suits in priority order, or `leave` | suits worn |

`extra` is its own part, beside the pulse and not a kind of pulse: the pulse
decides what a set yields, `extra` how fast it dies. They share one clock, in
the order mark, auto bomb, extra damage, refill. Clicks and hand-fired bombs
can be on together.

A **row** is a base combo plus optional **floor steps**. A step names a floor
and only the parts that change. For each part, the step with the largest
`from` not above the current floor that names the part decides; without one,
the base does.

    {"auto": "plenty", "pulse": "transmuter",
     "drones": ["elixir", "bombbear", "void"], "steps": []}

A row that names no `extra`, in the base or in a step, takes the card's clicks
default; the example above is the live row, which does. Written in once where
the rows are read (`beliefs._rows_with_defaults` -> `combos.with_defaults`), so
the decision, the journal and the worker all see a whole row:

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

### The card's own settings (owner 2026-12-28)

Two things are almost always the same for every row, so they belong to the
card and not to a row ("Allow setting clicks per floor at the top level, which
is a default that could be overridden. Almost always those will be the same
for all roles."). One value for the whole card, not per preset:

| Setting | Default | What it decides |
| --- | --- | --- |
| `clicks`, `clicks_from` | 4 from floor 43 | the clicks of every row that names no `extra` of its own: 0 below `clicks_from`, `clicks` from it |
| `vein_swap` | plenty | the bomb that replaces the Veinmorpher past the last vein floor (fixed rule 1) |

A row overrides the clicks by naming its own `extra`; the card then leaves that
row alone. `vein_swap` is edited at the top of the card and again beside the
bomb of any row set to the Veinmorpher: one value, two places.

Not rows: the prestige's forced bomb (`buy.prestige_bomb`; it keys on the
workflow's `forced` input before any row is asked, and suits are left alone),
Chain and the drone pause (`chain.*`, `drones.pause_below_floor`, unchanged).

Fixed rules, not configurable:

1. **Backup** (Exp, Plenty, Transmuter, Veinmorpher). The row's bomb is not
   usable when it is out of charges, or when it is the Veinmorpher below the
   last vein floor. Then: Plenty, if usable; else the fullest usable one of
   Exp, Veinmorpher and Transmuter. A bomb that is firing is usable down to its
   last charge, any other from 50 charges, so that a bomb that ran out does not
   come back for single charges. A backup from this fullest group stays until it
   is empty or a bomb ranked before it is usable. If nothing is usable, the one
   with the most charges fires, however few; if all are empty, keep what is
   applied. So an empty bomb is never chosen while another has charges. The
   Veinmorpher is never a backup below the last vein floor; the floor part does
   not apply to the row `target_veins`: the export can lag behind a zone just
   unlocked. The reason names the backup.
   Past the last vein floor a row's Veinmorpher is replaced by the card's
   `vein_swap` bomb (owner 2026-12-28; before, this rule chose), and that bomb
   is then the row's own: `mega` and `infinity` go through rule 2, anything
   else through this rule, which never brings the Veinmorpher back there.
   `backup` stays true, because the row's own bomb is not the one firing.
2. **`mega` and `infinity`** each fire the bomb they name. When it is below
   `BOMB_DESTRUCT_MIN` the other of the two fires, and Founders when both are
   low. A bomb that ran low is used again from three times that minimum
   (`DESTRUCT_RESUME`). One of the three always fires, so rule 1 never applies.
   (Until now "Mega" meant whichever of the two had more.)
   Unknown counts follow rule 3: with the named bomb's count unknown, or the
   named one low and the other unknown, the applied bomb stays, whichever it is.
   Only with nothing applied does the named bomb fire.
3. **Unknown stock, or paused:** keep what is applied.
4. **Guessed floor:** a part that is the same in every step is used; a part
   that depends on the floor keeps what is applied (`auto`) or is off
   (`pulse`). `extra` that depends on the floor sends the most clicks any step
   names (owner 2026-12-27: "Do send pulse clicks if in doubt. (These are not
   considered harmful.)"); they still need the pulse, rule 6. The worker does
   the same while it does not know its floor: a pulse that is the same in every
   step runs, with those clicks. Until now it sent nothing then. Suits change only on an exact floor, as today. Mega no longer
   needs an exact floor of its own: a row that names it everywhere means it.
5. `pulse` starts only when the Transmuter's count is known and at least
   `stocks.start`; once running it goes on down to 0 (`hold_bands.stocked`, as
   today). It is off while the auto-fire slot shows the Transmuter. The worker
   reads the slot on its own frame, as it does today.
6. `extra` needs the pulse: its timing comes from the pulse's clock. The card
   greys it out, with the reason, while the pulse is off.

## 4. Storage and API

- `strategy.combo_defaults` in `config/user_settings.json`, beside `rows`: the
  card's own settings, one value for the card (`{"clicks", "clicks_from",
  "vein_swap"}`). Absent, or invalid, means `config/strategies.COMBO_DEFAULTS`,
  so a store without it reads as today's values. `STORE_VERSION` 5 -> 6.
- `strategy.rows.<preset>.<row>` in `config/user_settings.json`, beside
  `overrides` and never inside it: that dict holds the prestige level and the
  arming marker, and its code assumes flat fields. A whole row at a time.
  Preset defaults live in `config/strategies.py`. `STORE_VERSION` 4 -> 5 in
  PR 3, not before.
- All writes go through `strategy._commit`.
- Strict validation on the API. Lenient on load: an invalid row falls back to
  the preset's row with a warning and never touches the prestige fields.
- `GET /api/combos`: active preset, rows (value, preset value, changed), the
  bomb and suit choices, the card's own settings, saved combos, and `now` (row,
  floor, applied bomb, why, suit status).
- `PUT /api/combos/defaults` `{"preset", "value"}` saves the card's own
  settings whole; `DELETE` puts the repo defaults back. Registered before
  `/api/combos/<row>`, which refuses "defaults" as an unknown row anyway.
- `PUT /api/combos/<row>` `{"preset", "value"}`; `DELETE` resets to the preset.
  Same stale-preset check as `/api/strategy/field`, atomic write, live at the
  next check. After a save, `floor_manager` is queued so it acts at once.
- "Reset all" on the Strategy card does not touch rows; the card has its own.

### Defaults in the repo

Pulse `transmuter` in every row. No row names clicks: they come from the card's
default, 4 from floor 43, so a reset still leaves the pulse and the clicks on
(owner 2026-12-28: "Pulse should always default on."; before, every row carried
its own clicks step). The pulse is on by default, where the old repo default
was off.

Store version 6 takes the clicks out of a stored row that only repeated the old
per-row default: strip, fill the card's default back in, and compare
(`strategy.strip_default_clicks`). A row whose clicks differ keeps them as an
override, and a row that is then the preset's own default stops being stored.
The carry-over from the old settings does the same, so live settings of 4 from
floor 43 leave the rows at their defaults.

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

**Replaced 2027-01-01 by the Bombs page** (DASHBOARD_REDESIGN.md PR 5;
`dashboard-combos-rules.js`, `-store.js`, `-view.js`). Same API, same rules. The rows
are read-only and open a sheet: bomb, pulse, clicks, drones, each with its floor
changes, "Copy from", saving as a combo and the reset. Cancel drops the draft; closing
the sheet another way keeps it ("Not saved"). While a request is on its way nothing
can be edited. The defaults for all rows (clicks, the floor they start at, the bomb
past the last vein floor) are one sheet with one Save; the replacement bomb is no
longer offered inside a row, whose warning names it. The rest of this section
describes the card before that.

Replaces the Drones protocol row on the Strategy card and, on Run settings,
"Plenty before Veinmorpher", "Megabomb by depth", "Megabomb from floor" and
"Transmute hold".

Redesigned 2026-12-28 for quick edits on a phone; the card stands above
Strategy on Home.

- At the top, above the rows: the card's own settings (owner 2026-12-28). The
  clicks and the floor they start at, with their own Save (typing a number must
  not save on every keystroke), and the bomb that replaces the Veinmorpher past
  the last vein floor, saved as soon as it is picked. The label says how many
  rows take the clicks default.
- Closed row: bomb icon, name, the drones as pills, and one line for the rest
  ("Plenty · pulse · 4 clicks from floor 43 (card)" while the clicks come from
  the card). The row in use has a NOW badge
  and says what the last decision put in force on this floor, with a backup
  bomb and its reason. A forced bomb (prestige) belongs to no row and is named
  at the top.
- Open row: bombs are icon tiles, drones are chips tapped on and off (none
  picked = `leave`), and each setting lists its own floor changes ("+ at a
  floor"). A draft holds one part per step; saving merges them into one step
  per floor, so the stored form is unchanged.
- Clicks in a row read "Card default: 4 clicks from floor 43" with "+ for this
  row", which starts from what the card does today; "use the card default"
  hands them back and the saved row then names no `extra` at all. The rows the
  owner uses have no floor changes left of their own.
- A row set to the Veinmorpher shows the replacement bomb beside it ("Past
  floor 78 it fires [Plenty] in every row"): the same card setting as at the
  top, saved at once, not part of the row's draft.
- Save and Discard stay in view while there is something to save, then become
  Undo until the row is closed. Closing a row keeps unsaved edits ("not
  saved"). Leaving a number field never redraws: the redraw used to take the
  Save button away under the finger, and the first tap was lost.
- Inline warnings, never refusals: Veinseeker below the last vein floor, the
  Veinmorpher past it (naming what fires instead), a pulse while the Transmuter is the auto-fire bomb, clicks
  without a pulse. The drone pause is one line for the whole card.
- "Copy from": another row, a saved combo, or what the row was before.
- Saved combos and "Reset all four rows" are folded away at the bottom. The
  reset asks first and can be undone.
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
    Veinmorpher;
  - Mega and Infinity by name, and Veinseeker no longer replaced by Frogger;
  - a row bomb whose count is unknown keeps what is applied, while the old
    rules fired it;
  - the old rules left the drones alone while the slot was not read exactly;
  - with `STAR_MAX_FLOOR` 0 ("no limit", the repo default) `leveling` used the
    Veinmorpher on every floor; the rows stop it at the last vein floor, 78;
  - while the miner moves from one star floor to the next, the old star flag is
    still set: the old suits keep Starburst, the rows use "everything else".

**PR 3. Cut over, with the card.**
- `arbiter.decide` takes bomb, hand, extra and suits from the combo decision,
  behind a live switch `COMBO_ROWS_ACTUATE`, deleted again in PR 5.
- **On,** it covers everything at once: bomb and hand, the worker's steps, the
  and suit actuator. Every reader of the hold mode (the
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
- The bomb rotation needs no rule: Mega and Infinity left it on 2026-12-27
  (owner, 742ca249), so nothing empties the stock a row relies on.
- One suit actuator (`drone_suits.settle`); the interim switcher is skipped.
- `config/user_settings.json` is backed up before the first start.
- Done when: a live check of each row (bomb slot, pulse, clicks, suits) on
  `deep`, and an edit from the phone taking effect at the next check.

**PR 4. Copy and saved combos.** Up to 20 named combos in
`strategy.saved_combos`; applying one copies it. The value a row had before
its last change is in the same list.

**Trial.** Section 8. Skipped for now (owner 2026-12-27).

**PR 5. Delete the old rules and the other hold modes.** Merged and deployed
after at least two quiet days on PR 3. It no longer waits for the trial: git
history keeps the press scheduler if arm C or D is ever wanted.
- Everything in section 7 marked removed: `policy/autofire.py`,
  `legacy_autofire.py`, `hold_bands.py`, suit protocols, `PAIRS`,
  `SUIT_SWITCH`, `SUIT_PROTOCOL_ACTUATE`, `COMBO_ROWS_ACTUATE`, and the
  settings behind them. The settings migration drops the keys.
- `bomb_policy.py` keeps `pick_destruct`, `delve_next`, `prefer_ranges`,
  `in_prefer` and `prefer_text`: Deep Delve and star picking use them.
- `alternate` and `inverted` (transmute+pulse), their settings and the Chain
  and drone coupling, and the press scheduler. The selected-bomb and slow-mode gates, the phase clock,
  the click burst and its marks gate stay.
- `TRANSMUTE_HOLD_HAND_PRESS_MS` stays: the pulse uses it.

**PR 6. Extra bombs.** Skipped for now (owner 2026-12-27).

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

## 11. Interface contract

### 11.1 `features/policy/combos.py` (pure: no settings import, no I/O, no state)

    ROWS = ("star", "target_ore", "target_veins", "other")
    AUTO_CHOICES = ("plenty", "exp", "mega", "infinity", "transmuter", "veinmorph")
    PULSE_CHOICES = ("transmuter", "off")
    PARTS = ("auto", "pulse", "extra", "drones")
    LEAVE = "leave"
    MAX_STEPS = 8; STEPS_LIMIT = MAX_STEPS + 1; CLICKS_MAX = 12
    DEFAULT_KEYS = ("clicks", "clicks_from", "vein_swap")
    VEIN_SWAP_CHOICES = AUTO_CHOICES without "veinmorph"
    KEEP = a sentinel object: "keep what is applied"

- `validate_row(value) -> dict`: a normalised deep copy, or `ValueError` with a
  message naming the part. `auto`, `pulse` and `drones` are required in the
  base; `extra` is optional, and a row that names none (base or step) takes the
  card's clicks default. `extra` is
  `{"clicks": int 0..CLICKS_MAX}` and nothing else. `drones` is `"leave"` or a
  list of 1 to `strategies.MAX_SUITS` different names from `strategies.SUITS`.
  `steps` is optional (normalised to a list, sorted by `from`, at most
  `STEPS_LIMIT`, which is one more than the card lets the owner save because
  `with_defaults` may add the clicks step): each has an
  integer `from` 1..999, unique, plus at least one part. Unknown keys, bools as
  integers and wrong types are refused.
- `row_for(claim, facts) -> name`: `claim` is `Decision.claim` (dict or None).
  `star` when its activity is `star_park` or `star_follow` and the miner is on
  the claim's floor (exact floor, else the guess); `target_farm` gives
  `target_veins` when `facts.target_veins`, else `target_ore`; else `other`.
- `resolve(row, floor, exact) -> dict` of the four parts. Not exact: a part
  no step changes is its base value; a part whose value differs between steps
  is `KEEP` for `auto` and `drones`, `"off"` for `pulse`, `{"clicks": 0}` for
  `extra`. `drones` is always `KEEP` when the floor is not exact.
- `decide(facts, claim, rows, forced=None, paused=False) -> Answer`, a dataclass
  with `row, auto, pulse, extra, drones, backup, why` where `auto` is a bomb id
  that can be applied (`founders` included) or None (keep), `pulse` a bool,
  `extra` the dict, `drones` a tuple or None (leave or keep), `backup` a bool.
  Fixed rules 1 to 6 of section 3 live here. `forced` (the prestige bomb)
  returns before any row is asked, with pulse off, extra 0 and drones None.
- `pick_named(want, applied, counts, minimum)`: fixed rule 2.
- `repo_defaults()`, `validate_defaults(value) -> dict`: the card's own
  settings; every key optional, `None` and `{}` are the repo defaults, and
  `vein_swap` is any bomb but the Veinmorpher.
- `names_extra(row) -> bool`, `with_defaults(row, defaults=None) -> row`: the
  clicks default written into a row that names no `extra`, as the base plus one
  step at `clicks_from` (no step when that is 1 or the clicks are 0). The input
  is never mutated.
- `vein_swap_bomb(facts)`: `facts.cfg["vein_swap"]` when it is a valid choice,
  else the repo default, so a broken setting never stops a bomb being applied.

### 11.2 Store (`features/policy/strategy.py`)

    strategy.rows.<preset>.<row>            a changed row, whole
    strategy.rows_previous.<preset>.<row>   the row's value before its last change
    strategy.saved_combos                   [{"name": str 1..40, "value": row}], at most 20
    strategy.combo_defaults                 {"clicks", "clicks_from", "vein_swap"}, one per card

- `effective_rows(preset=None, section=None) -> {row: value}`: stored, else the
  preset default. `payload_rows()` feeds the API.
- `set_row(row, value, *, preset)`, `reset_row(row, *, preset)`,
  `reset_rows(*, preset)`, `save_combo(name, value)`, `delete_combo(name)`: all
  through `_commit`; `StalePreset` as for fields. `reset_row` restores the
  preset default.
- `strategies.COMBO_ROWS[<preset>]`: the defaults of section 4;
  `strategies.COMBO_DEFAULTS`: the card's own settings.
- `combo_defaults(section=None)`, `set_combo_defaults(value, *, preset)`,
  `reset_combo_defaults(*, preset)`: the card's own settings, through `_commit`
  with the same stale-preset check. A value equal to the repo defaults removes
  the key. Reading is lenient: an invalid stored value warns and reads as the
  repo defaults. Every other save carries the key along, as it does `rows`.
- `strip_default_clicks(row)`: the store version 6 upgrade, also used by the
  carry-over (section 4).
- **"Never set up" and "all at their defaults" differ.** The key `rows` present,
  even as `{}`, means the rows are in charge; absent means they were never
  written. Resetting every row leaves `{}`. Only an absent key makes the old
  settings be carried over (section 4). Loading, saving and every rebuild of a
  section keep an empty `rows`.
- The carry-over always writes every row of every preset at once, whether the
  first check or a first edit from the card triggers it. It never runs without
  a strategy store that was really read: no store yet, or an unreadable one,
  means the old rules decide.
- While the key is absent, `effective_rows` and the API show the rows carried
  over from the old settings, so the read-only card shows what the bot would do.
- `rows_from_legacy(settings, store, preset) -> {row: value}` lives in
  `features/policy/combos_legacy.py`, so that PR 5 can delete it.

### 11.3 HTTP

`GET /api/combos`:

    {"ok": true, "actuate": bool, "preset": "deep",
     "bombs": [{"id": "plenty", "label": "Bomb of Plenty", "icon": "bomb_plenty"}, ...],
     "suits": [{"id": "elixir", "label": "Elixir"}, ...],
     "pulses": ["transmuter", "off"], "clicks_max": 12, "max_suits": 3, "max_steps": 8,
     "rows": [{"id": "star", "label": "Star floor", "value": ROW, "preset_value": ROW,
               "changed": bool, "previous": ROW or null}, ...],
     "saved": [{"name": "...", "value": ROW}, ...],
     "now": {"row": "other", "floor": 71, "exact": true, "auto": "plenty",
             "pulse": true, "clicks": 4, "backup": false,
             "drones": ["elixir", "bombbear", "void"], "suit_status": "...", "why": "..."} or null,
     "defaults": {"clicks": 4, "clicks_from": 43, "vein_swap": "plenty"},
     "defaults_repo": {...the same shape, the repo values},
     "vein_swaps": ["plenty", "exp", "mega", "infinity", "transmuter"],
     "vein_last_floor": int or null, "drone_pause_below": int,
     "switching": bool}

`bombs` is in `AUTO_CHOICES` order; `icon` names a file in
`web/static/images/game/`. Row labels: "Star floor", "Target ore",
"Target veins", "Everything else".

`PUT /api/combos/defaults` `{"preset", "value"}` and `DELETE
/api/combos/defaults` `{"preset"}`: the card's own settings, whole;
`PUT /api/combos/<row>` `{"preset", "value"}`; `DELETE /api/combos/<row>`
`{"preset"}`; `DELETE /api/combos` `{"preset"}` resets all four;
`PUT /api/combos/saved/<name>` `{"value"}`; `DELETE /api/combos/saved/<name>`.
The name is a path segment that may contain "/" (`<path:name>`).
Answers are the full GET payload. 400 for an invalid value, 404 for an unknown
row or saved name, 409 `{"ok": false, "stale": true, "error"}` for a stale
preset, 409 `{"ok": false, "error"}` for a row change while `actuate` is false.

### 11.4 Decision and worker

- `Decision.combo`: the answer of `combos.decide` as a dict, plus `row_value`
  (the whole row, for the worker) and `actuated` (bool: this decision was made
  by the rows). Journaled as `combo`; the row itself only when it changes. In
  PR 2 `actuated` is always False.
- With `COMBO_ROWS_ACTUATE` on, `d.bomb`, `d.hand` and `d.suit` come from it.
- `d.hand` is the Transmuter hold whenever the row uses the pulse at any floor
  (base or step) and the chosen auto bomb is not the Transmuter, even if the
  pulse is off at the decision's floor. A decision is up to 30 s old, and the
  worker decides for the floor it stands on.
  The Transmuter's stock counts here (section 3, rule 5): no hand while it is
  unknown or too low. A forced bomb or a pause: no hand.
- The worker reads the row from its fresh decision, never the setting: with
  `actuated` true it resolves `pulse` and `extra` with `combos.resolve` on its
  own exact floor, or as for a guessed floor while it does not know it
  (section 3, rule 4). No decision or an old one: nothing goes out. With `actuated` false the old settings decide, as today. So one tick
  never mixes both, and switching over takes effect with the next decision.
- `COMBO_ROWS_ACTUATE`: bool, Tuning, default False, in `LIVE_KEYS`.

### 11.5 The card

- New file `web/static/js/dashboard-combos.js`, styles in `dashboard.css`.
- The bombs are native radio inputs drawn as tiles with an icon and a name, the
  drones native checkboxes drawn as chips: one tap each, arrow keys and screen
  readers work without own code, touch targets at least 44 px. (Until
  2026-12-28 the bomb was a hand-written listbox.)

## 12. Requirements checklist

Each finished PR is checked against these one by one, against the code.

- **R1** Grainbow and the farm pulse are gone as listed under PR 1; the "Keep"
  list still works; `hunting` never reads None; a store on `farm` becomes
  `deep` and never prestiges.
- **R2** Section 3: parts, steps, row choice with claim memory, and fixed rules
  1 to 6, with `mega` and `infinity` as separate bombs.
- **R3** Defaults per preset as in section 4; `rows_from_legacy` maps every old
  control in the table; every preset is covered by the grid test and only the
  listed differences appear.
- **R4** PR 2 changes nothing the bot does; the combo answer is journaled;
  `tools/strategy_replay.py --combos` works.
- **R5** Store and API as in 11.2 and 11.3: strict on write, lenient on load,
  prestige fields untouched, rows outside `overrides`, "Reset all" on the
  Strategy card leaves rows alone.
- **R6** The switch covers everything in PR 3 when on, and restores every old
  rule when off, without a restart; rows are written from the old settings when
  it is on and none are stored; stored rows survive switching off and on.
- **R7** The worker resolves floor steps against its own floor; pulse off when
  the slot shows the Transmuter; clicks need the pulse.
- **R8** The bomb rotation does not fire Mega or Infinity (done on runtime,
  742ca249); no rule about rows is added to it.
- **R9** One suit actuator while the switch is on; `leave` changes nothing.
- **R10** The card as in sections 5 and 11.5; bomb order Plenty, Exp, Mega,
  Infinity, Transmuter, Veinmorpher; icons; warnings, not refusals; the old
  controls hidden while the switch is on.
- **R11** Copy from another row, a saved combo or the previous value; up to 20
  saved combos.
- **R13** (owner 2026-12-28) The clicks and the Veinmorpher replacement are the
  card's own settings, one value each: stored as `strategy.combo_defaults`,
  carried through every other save, known to the settings schema, read-only
  while the switch is off, and reachable at `/api/combos/defaults`. A row takes
  the clicks over and hands them back; version 6 takes the repeated clicks out
  of a stored row and leaves a real override alone. Past the last vein floor the
  replacement bomb fires and is then treated as the row's own.
- **R12** PR 5 deletes what section 7 lists and keeps what it lists; the three
  consequences are handled.
- **R13** No prestige rule, field or level changes; `tests/test_prestige_safety.py`
  is green without having been weakened.
- **R14** Docs and changelog are current; no setting is left that nothing reads.

## 13. PR 5 as built (2026-12-30)

The cut-over had been live since 2026-12-27; PR 5 removed what it replaced.
Sections 3 to 6 and 11 describe a switch (`COMBO_ROWS_ACTUATE`), an
`actuated` flag and a fallback to the old rules. None of the three exists any
more: read those passages as the history of how the rows were introduced.

**Deleted.** `features/policy/autofire.py`, `legacy_autofire.py`,
`guards.py`, `hold_bands.py`, `combos_legacy.py` and `combo_diffs.py`;
`tools/strategy_replay.py`; in `features/bomb_policy.py` everything but the
bomb name groups, `delve_next` and the star preference helpers
(`pick_destruct` had no caller left, so it went too); in `features/floors.py`
the Exp tiers and gate, the Veinmorpher excess latch, the destruct floor, the
hold-mode readers, the Chain-held machinery and the legacy shadow; in
`features/transmute_hold.py` the `alternate` and `inverted` modes with the
press scheduler (2,721 lines became 1,480); in `features/drone_suits.py` the
interim pair switcher; the suit protocols in `config/strategies.py`; the
action-lock acquire and release hooks and the tapper's input hook, which only
the inverted hold used.

**Settings removed** (28; the settings migration drops them on load):
`stocks.excess_overrides`, `BOMB_DESTRUCT_ON`, `BOMB_DESTRUCT_FLOOR`,
`HAPPYBOT_EXP_FLOOR`, `HAPPYBOT_EXP_EXCESS_FLOOR`, `EXP_BUFF_AUTOFIRE`,
`VEINMORPH_MIN_FLOOR`, `STAR_EXP_MIN_FLOOR`, `SUIT_SWITCH`,
`SUIT_PROTOCOL_ACTUATE`, `COMBO_ROWS_ACTUATE`, `DEEP_RESOURCE_BOMBS`,
`PLENTY_FIRST`, `EXP_MIN_FLOOR`, `MINE_HOLDS_BOMB_MIN`, `TRANSMUTE_HOLD`,
`TRANSMUTE_HOLD_BANDS`, `TRANSMUTE_HOLD_HAND_BOMB`,
`TRANSMUTE_HOLD_HAND_TIMING`, `TRANSMUTE_HOLD_HAND_EVERY_MS`,
`TRANSMUTE_HOLD_PHASE_OFFSET_MS`, `TRANSMUTE_HOLD_FORCE`,
`TRANSMUTE_HOLD_MIN_FLOOR`, `TRANSMUTE_HOLD_MAX_S`, `TRANSMUTE_HOLD_CLICKS`,
`TRANSMUTE_HOLD_CLICKS_MIN_FLOOR`, `TRANSMUTE_HOLD_CYCLE_MS`,
`TRANSMUTE_HOLD_MINE_MS`. Kept, because the pulse or another feature reads
them: `stocks.excess` and `stocks.band` (bomb rotation, Deep Delve),
`stocks.start` (the pulse's start stock), `BOMB_DESTRUCT_MIN` (a row that
names Mega or Infinity), `TRANSMUTE_HOLD_HAND_PRESS_MS`, the pulse timing and
click timing keys, `GAME_SPEED`.

**Strategy store, version 7.** The fields `drones.protocol` and
`activities.vein_spend` are gone, with the preset data `bombs.order`,
`bombs.park` and `bombs.exp`. Stored overrides for them load quietly and are
written no more. No prestige field is touched.

**What the three consequences of section 7 became.**
- `vein_spend` is deleted as an activity, not only as a bomb rule. `happybot`
  and `platinize` no longer detour to a vein floor for an excess Veinmorpher.
  This was already the behaviour under the switch since 2026-12-27.
- Deep Delve no longer refuses while the Veinmorpher is in excess. It starts
  when `activities.delve` is on and the larger of Plenty and the Transmuter is
  at `stocks.excess`. (The latch that kept it from ever starting under the
  switch was fixed on 2026-12-28, in the star step.)
- The floor modes `veinmorph` and `delve_stars` are plain star following.
  `floors.active_priority()` answers `stars` for both.

**Deviations from the text above, and why.**
- *No fallback.* Section 9 answered "something is wrong after the cut-over"
  with the switch. Without old rules there is nothing to switch back to: when
  the rows cannot be read or a row fails, the check decides no bomb, the slot
  keeps what is firing, no pulse goes out and the suits stay
  (`[COMBO] decision unavailable`, `[DECIDE] no bomb decision, slot kept`).
- *No carry-over of old settings.* A store that never had rows gets the
  preset's default rows (`config/strategies.COMBO_ROWS`), not rows derived
  from the old bomb and hold settings: the code that asked the old table what
  it would do went with the table. One value is carried: a suit protocol of
  "off" on such a store becomes `drones.switching` false, so a bot that never
  swapped suits does not start to.
- *`BOMB_DESTRUCT_FLOOR` had a second reader.* Mine holds started "from the
  destruct floor" when `MINE_HOLDS_MIN_FLOOR` was 0. That floor is now always
  the mine holds' own setting (default 90, as the old pair resolved); the
  migration writes the saved destruct floor into a file that still had 0.
- *More went than section 7 lists,* because nothing read it any more: the Exp
  Gain gate's row scan in Craft + Buy (the condition `exp_bomb_gate_unmet`
  stays registered and always answers no, so a saved workflow still
  validates), the Exp buff watcher's floor-manager trigger, the auto-fire
  step's parameters `exp_floor_tiers`, `resource_bombs` and `resource_min`
  (still accepted from a saved workflow, ignored), `targets.saving()`.
- *The card has no read-only state.* "Old rules in use" cannot occur.
