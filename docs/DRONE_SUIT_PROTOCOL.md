# Drone suit protocol (design, not built)

Owner 2026-12-12: "Drone skin swapping protocol. Protocols will vary, but to
start: When BoP is active in auto or in our manual fire mode then switch to
chain bomb skin. Otherwise, equip vein skin. Leave elixir in the other slot.
Seems like something that should have a similar configuration to the bomb
choosing."

Terms used here: BoP = the Bomb of Plenty; "manual fire mode" = the
transmute-hold worker's hand fire, including the planned inverted hold
(docs/INVERTED_HOLD.md: the Transmuter on auto-fire, Plenty pressed by hand);
"vein skin" = the Veinseeker suit; "chain bomb skin" = the Chain Bomber suit;
Elixir = the buff suit that stays in the other slot.

Status: design only. Written on `arch/drone-suit-protocol`, stacked on phase
4c (`arch/p4c-chain-drones`, PR #6). Nothing here changes the bot. The
owner's protocol **supersedes owner decision j** (design section 10: Midas
while Plenty is in use, otherwise Veinseeker); section 2.4 lists every
behaviour that changes.

Contents: 1 game facts, 2 where the decision lives, 3 the swap actuator,
4 interactions, 5 implementation plan and journal, 6 owner questions.

---

## 1. Game facts

Sources: the Drones wiki page (`https://shminer.miraheze.org/wiki/Drones`,
oldid 35036, "up to date v2.2.61", read 2026-12-12), the live frames in
`tests/data/drones/` (2026-12-06 to 12-09), and owner observations in
DEVELOPMENT_NOTES / CHANGELOG. **V** = verified on this account (frame, log or
owner); **W** = wiki only; **I** = inferred, unverified.

| # | Fact | Status | Source |
|---|---|---|---|
| F1 | Two suit slots: the Suits tab header reads "Drone Slots Available: N/2". With both full the other tiles show "Capped!" and ignore taps. Tapping an equipped tile frees its slot; tapping another tile fills a free slot. | V | `suits_*.png` frames; `features/drone_suits.py` docstring |
| F2 | The grid is in the wiki's table order. Row 1: Bomb Bear, Chain Bomber, Midas, Frogger, Veinseeker (tile centres x = 114 + 168 i). Row 2: five tiles. Row 3: one tile. That is 11 suits, which matches the wiki's list after Basic: Starburst, Elixir, Void, Angler, Prism, then Minotaur. **Elixir is therefore row 2, column 2 (x about 282)**. Row 2's tiles sit about 107 px below row 1 (centres y ~448 and ~555 with the panel at its 398 position), which is a rough reading of the locked row, not a ring measurement. | Row 1 V; Elixir position I | `suits_midas_veinseeker.png` (row 2 still locked on 12-09); wiki suit table order |
| F3 | Owned suits: Midas, Elixir, Bomb Bear, Chain Bomber, Frogger, Veinseeker. No Starburst or Void. | V (12-10) | DEVELOPMENT_NOTES "Plat Strat readiness" |
| F4 | The last state the owner saw: Midas + Elixir (2026-12-10 ~21:50; the owner swapped Veinseeker out by hand). Decision j (12-11) names Veinseeker as the otherwise suit. The game state since then is **unknown**. | V (12-10) | CHANGELOG 2026-12-10 "Elixir equipped with Midas" |
| F5 | Swapping costs no currency or cooldown: the wiki states none, and the bot's swaps since 12-06 showed none. The real cost is the **menu visit**: Drones pin (or main menu, then Drones), Suits tab, one or two taps, back to the mine. That is about 3-6 s away from the mine, and the leave-mine hook resumes paused drones for it (section 4.6). | V (visit); W (no cost) | `drone_suits._open_suits`; `core/tapper.LEAVE_MINE_BOXES` |
| F6 | **Chain Bomber**, equipped: chance for 2x Chain size, +4 % to +60 % by upgrade level. Fuelled: Golden Floor Multi +50 %, +10 % per grade (owner 12-06: +100 % at grade 5; grade 7/12 on 12-10). | W (equipped); V (fuel) | wiki; DEVELOPMENT_NOTES Fuel tab |
| F7 | **Veinseeker**, equipped: Vein Spawn Rate +2 % to +30 % (frame: +14 %). Fuelled: Golden Vein Multi +50 %, +10 % per grade. | V (frame) | `suits_midas_veinseeker.png` |
| F8 | **Midas**, equipped: a share of each destroyed ore's value as gold (frame: 19 %). Fuelled: gold value +120 % +18 %/grade, All Star Multi. | V (frame) | `suits_midas_veinseeker.png` |
| F9 | **Elixir**, equipped: a random buff every 360 s minus the upgrade reduction (seen every 145.83 s on saturn), equal weight among the eligible buffs (2x Game Speed, 10x Bomb Recharge, 2x Ore, 3x Vein Spawn, 3x Experience, star buffs, ...). Fuelled: buff duration +60 % +6 %/grade. Not fuelled on this account (fuel = 50 coal + 5 gems; judged not gem-positive). | V (interval, buffs seen); W (pool) | CHANGELOG 12-10; shared memory "Elixir drone buff pool" |
| F10 | Fuel burns only while a suit is **equipped and fuelled**. An unequipped suit keeps its fuel. Fuelled seconds add grade XP. | V (Chain timer 7:04 to 6:56 equipped, unchanged unequipped, 12-06); W (grade XP) | DEVELOPMENT_NOTES Fuel tab; wiki |
| F11 | The equipped tile has a white border (about 560 px on its ring). `drone_suits.equipped()` reads **row 1 only**. | V | `drone_suits.py`, `test_drone_suits` |
| F12 | The bot pauses all drones with the right "Drones Paused" toggle on floors below `drones.pause_below_floor` (55), except while away from the mine or with the Transmuter on auto. Whether a suit's *equipped* effect works while the drones are paused is **not known**. The wiki does not mention pausing. | I | `features/policy/drones.right_toggle` |
| F13 | Whether re-equipping Elixir resets its buff timer is not known (the wiki does not say). The protocol never re-equips Elixir, so this only matters after a failure (3.5). | unknown | wiki |

### What the owner's protocol buys (inferred)

- **Chain Bomber with Plenty:** the equipped effect is a chance for a 2x Chain
  size (F6). Plenty marks every ore it hits and kills them at once
  (INVERTED_HOLD section 3). A bigger chain plausibly spreads Plenty marks
  over more rock, though the owner did not state the reason. Its fuelled
  effect (golden floors only) is not what this protocol is for.
- **Veinseeker otherwise:** more vein spawns (F7), for the Veinmorpher and
  vein targets.
- **Elixir fixed:** buffs every ~146 s (F9). Swapping it out would lose
  buffs, and might reset its timer (F13).
- **Midas drops out** of the default protocol. Decision j wore it with
  Plenty for gold (F8). Under the new protocol, gold from ore value is
  given up for the chain effect.

---

## 2. Where it belongs

### 2.1 A suit protocol is a strategy row list, like the bomb order

The auto-fire decision has fixed rows in code (prestige, target farming,
Grainbow hunting, ...) and one piece of **strategy data**: `bombs.order`, an
ordered list of `(bomb, stock)` entries where the first that applies wins
(`config/strategies.py`, `features/policy/autofire._value_rows`). The suit
decision gets the same split:

- **Code (fixed, top):** guards (paused, hunting owns the suits), then the
  golden-clear row (time-critical, urgent).
- **Strategy data (the protocol):** an ordered list of `(condition, suit)`
  rows, where the first row whose condition holds gives the **managed slot's**
  suit, plus one **kept suit** for the other slot.
- **Conditions** come from a fixed list of named facts (design section 7:
  "a new condition is a new fact, defined once"), not a rule language.

```python
# config/strategies.py (pure data, next to BOMB_ENTRIES)
SUIT_CONDITIONS = ("golden_clear", "plenty_in_use", "plenty_auto", "plenty_hand",
                   "transmuter_auto", "always")
SUIT_PROTOCOLS = {
    # Owner 2026-12-12 (supersedes decision j): Chain Bomber while Plenty is in
    # use (auto-fire slot, the hold's hand fire, or the farm pulse), else
    # Veinseeker; Elixir stays in the other slot.
    "plenty_chain": {
        "label": "Chain with Plenty, else Veinseeker (Elixir kept)",
        "keep": "elixir",
        "rows": (("plenty_in_use", "chain"), ("always", "veinseeker")),
    },
    # Decision j as built in phase 4c, for rollback and comparison.
    "plenty_midas": {
        "label": "Midas with Plenty, else Veinseeker (decision j)",
        "keep": None,
        "rows": (("plenty_auto_or_pulse", "midas"), ("always", "veinseeker")),
    },
    "off": {"label": "No suit changes", "keep": None, "rows": ()},
}
```

A preset picks one protocol by name: a stored strategy field
`drones.protocol` (dashboard choice, per preset, default `plenty_chain`).
"Protocols will vary" therefore means three things:

1. A preset chooses a different named protocol (deep and platinize, for
   example).
2. A new protocol is a new `SUIT_PROTOCOLS` entry: reviewed data, no new
   code, as long as its conditions exist.
3. A new condition is a new fact: one entry in `SUIT_CONDITIONS` and one
   function in `features/policy/drones.py`, with a test.

Why named protocols and not a dashboard row editor: the bomb order has no
dashboard editor either (phase 6 adds one). The owner reasons in whole
protocols ("to start: ..."), and a name is one tap on a phone. Phase 6 can
add a row editor later, writing a `drones.suit_rows` override that wins over
the named protocol's rows, the way `bomb_data()` accepts internal overrides.

The two phase 4c dashboard fields, `drones.suit` and `drones.plenty_suit`,
are **retired** (migration in 5.3). `drones.chain_clear`,
`drones.chain_restore` and `drones.pause_below_floor` stay as they are.

### 2.2 The decision: inputs and output

```
suit_slots(f) -> SuitAnswer(keep, managed, replace, row, urgent, reason)
```

- `keep`: the protocol's kept suit (Elixir), or None.
- `managed`: the suit wanted in the other slot, or None (change nothing).
- `replace`: what the managed slot may free, which is any equipped suit that
  is not `keep` (the actuator finds it on screen; 3.2).
- `row`: the deciding row's name, for the journal; `urgent` is set only on the
  golden-clear row.

Rows, top row wins:

| # | Row | Applies when | Answer |
|---|---|---|---|
| g1 | paused | `f.paused` (the owner's "Pause after current") | None: nothing changes (guard 6) |
| g2 | protocol off | `drones.protocol` is `off` | None |
| 1 | golden clear | `f.golden_clear` and `drones.chain_clear` | `chain`, urgent |
| g3 | hunting | `f.hunting is True` outside a golden clear | None: the rainbow activity owns the suits between clears (as today) |
| g4 | guessed floor | not `f.floor_exact` | None: keep the current suit (guard 1: a guess may only keep) |
| 2+ | protocol rows | the first row whose condition holds | that row's suit; `keep` = the protocol's kept suit |
| last | nothing applies | (`always` is normally last) | None |

The inputs are facts, not screen reads:

| Fact | Phase 4c (today, slot read from the screen) | After phase 3c (`Decision.bomb`, `Decision.hand`) |
|---|---|---|
| `plenty_auto` | `f.applied == "plenty"` (the screen's slot) | `Decision.bomb == "plenty"` and the slot actuator confirmed it (`actuated`), else the screen's slot |
| `plenty_hand` | `f.hold_mode == "inverted"` and the hand bomb is Plenty (not built: always False) | `Decision.hand == {"bomb": "plenty", "style": "press"}` |
| `plenty_pulse` | `cfg.farm_pulse` and a target armed and not a vein target (today's `plenty_firing` rule) | `Decision.bomb == "pulse"` with a non-vein target |
| `plenty_in_use` | `plenty_auto or plenty_hand or plenty_pulse` | same |
| `transmuter_auto` | `f.applied == "transmuter"` | `Decision.bomb == "transmuter"` (actuated) |
| `golden_clear` | set by `grainbow_mark` for the clear | unchanged |
| activity claim | `f.hunting`, `f.activity` | `Decision.activity` |

Two rules about these inputs:

- **The fact is a level, not an event.** "BoP active in our manual fire mode"
  means the decision says the hand bomb is Plenty (`Decision.hand`). It does
  not mean "a press happened in the last second". The inverted hold presses
  every 1.25-2.5 s and the long hold fires the Transmuter every tick, so an
  event input would flip twice a second. The worker never feeds the suit
  table.
- **The long hold is "BoP active in auto".** Under `TRANSMUTE_HOLD=long` the
  slot is Plenty and the hand is `{transmuter, hold}`, so `plenty_auto` holds.
  Under the inverted hold the slot is the Transmuter and the hand is
  `{plenty, press}`, so `plenty_hand` holds. Both give the Chain Bomber,
  which is exactly the owner's "in auto or in our manual fire mode".

### 2.3 Order in the arbiter

Design section 7 fills the Decision in a fixed order: activity, floor,
auto-fire bomb, Chain, drones and suits, mine holds. The suit answer is
computed **after** the bomb and hand are final, so it reads them instead of
the screen. `Decision.suit` / `suit_replace` / `suit_because` (already in
`features/arbiter.Decision` since 4c) carry it. The new `suit_keep` and
`suit_row` fields are added (5.4).

### 2.4 It supersedes decision j: every behaviour that changes

Decision j (built in phase 4c, PR #6, **not deployed**) was: golden clear,
Chain Bomber; Plenty on auto-fire or the farm pulse, Midas; otherwise,
Veinseeker. The owner's 2026-12-12 protocol replaces it. With the default
protocol `plenty_chain`:

| # | Situation | Decision j (4c) | Owner protocol |
|---|---|---|---|
| 1 | Plenty is the auto-fire bomb (incl. the long hold from floor 60) | Midas | **Chain Bomber** |
| 2 | Inverted hold: the Transmuter on auto, Plenty pressed by hand | Veinseeker (`applied` is the Transmuter) | **Chain Bomber** |
| 3 | Farm pulse firing Plenty on a non-vein target | Midas | **Chain Bomber** |
| 4 | Transmuter, Veinmorpher, Exp, destructive or off in the slot | Veinseeker | Veinseeker (unchanged) |
| 5 | The second slot | managed blindly: `off` = the other row's suit | **Elixir, never freed** |
| 6 | Midas | worn with Plenty | **never equipped** by the default protocol (only via `plenty_midas`) |
| 7 | Golden clear | Chain urgent in place of the configured suit, put back after | Chain urgent in the **managed** slot. No visit when Chain is already worn. "Put back" asks the protocol with the facts after the run (4.3) |
| 8 | Guessed floor | the rows answered anyway (`applied` from the screen) | no change (guard g4) |
| 9 | Swap timing | `SUIT_SWAP_MIN_INTERVAL_S` 120 s after a success only | plus a settle time; failures count too (3.3) |
| 10 | After the owner's pause | the remembered suit trusted | memory dropped on resume (3.4) |
| 11 | Dashboard | "Suit otherwise", "Suit while Plenty" | one "Suit protocol" choice; the two fields retired (5.3) |

Rows 1-3 and 6 are the owner's change. Rows 5 and 7-10 are actuator
corrections that any protocol needs; 5 and 9 fix a defect (3.1). Rollback is
`drones.protocol = plenty_midas`, which reproduces decision j's choices.

---

## 3. The swap actuator

`features/drone_suits.py` keeps the navigation (`_open_suits`, `_tap_until`,
`back_to_mine`). `ensure()` becomes `apply(answer, now)`, with the rules
below.

### 3.1 Defect in phase 4c: the actuator cannot see Elixir

`equipped()` reads row 1 only (F11), and Elixir is in row 2 (F2). With
Elixir + X equipped, the actuator sees `{X}` and counts one free slot:

- `swap(on, off)` takes the `len(eq) < 2` branch and taps `on`. The game
  shows "Capped!" and ignores the tap. `_tap_until` fails twice, and the
  attempt logs "did not equip".
- `ensure` then sets `_current = None` but **does not stamp
  `_last_change_ts`**, so the next floor check (every ~30-60 s) opens the
  Drones page again. The result is an endless menu loop.
- With Elixir as the **only** suit equipped, `row_top()` finds no border and
  `on_suits()` is False, so the Suits tab is "not reached".

If the account still wears Elixir (F4), deploying 4c as it is would loop.
Recommendation to the coordinator: **do not deploy 4c's suit actuation
before 3.2 and 3.3 land**, or deploy it with the Strategy card's "Suit
otherwise" (`drones.suit`) set to `off`, 4c's switch for no suit changes
(it also turns off the golden-clear row).

### 3.2 Slot accounting (the kept suit is never vacated)

1. **Model the whole grid.** `SUIT_GRID` gives each suit its (row, column),
   from the wiki order (F2). Rows 2-3 are measured from one new fixture frame
   (owner question Q1). `equipped()` reads every owned suit's ring. Its
   `row_top()` anchor becomes the panel top (the grid box's border, found the
   same way), so a frame with only a row-2 suit equipped still parses.
2. **Cross-check with the header.** Read the free count in "Drone Slots
   Available: N/2". The 0 and 1 digits can be cut from existing fixtures
   (`suits_midas_veinseeker.png` shows 0/2, `suits_midas_only_one_slot_free.png`
   one free). If the
   border count and the header disagree, **no tap**: log, count it as a
   failed attempt (3.5), and keep the frame in `temp/suit_mismatch/`.
3. **Plan the taps from the frame, not from memory:**
   - `managed` already equipped and `keep` equipped (or `keep` None): no tap,
     just back to the mine. This is the "remember" case: `ensure` should not
     even open the page (3.4).
   - A free slot: equip `managed`. If `keep` is missing and a second slot is
     free, equip `keep` too (Q2).
   - Both slots full: free the equipped suit that is **not** `keep` and not
     `managed`, then equip `managed`. **Never tap `keep`.** If both equipped
     suits are other suits (the owner removed Elixir by hand), free the one
     the actuator did not equip last, equip `managed`, and leave `keep`
     missing for the next visit (Q2).
   - `keep` is in neither slot and no slot can be freed without breaking the
     above: no tap.
4. **Verify by frame.** After the taps, a fresh frame must show `managed`
   and `keep` (when set) with borders and header 0/2. Only then is the
   attempt a success.

### 3.3 Hysteresis: settle, then a minimum interval

How often "Plenty in use" turns on and off:

| Source | Flip rate | Effect without hysteresis |
|---|---|---|
| Auto-fire slot (value rows) | at floor checks, ~30-60 s; the stock hysteresis keeps the firing bomb, but Plenty and the Transmuter alternate when the fuller-stock pick crosses over (below floor 60, no hold) | a swap every few minutes |
| The long hold | stable while a resource bomb is the pick on a floor of 60 or more; flips when the 3x Exp buff takes the slot (~4-7 min per buff, roughly one per 22 min) or a star park moves the miner | two swaps per Exp buff |
| Farm pulse | every check while a target is armed (`pulse`) | stable as a level |
| Inverted hold per-press Plenty | 1.25-2.5 s | **never an input** (2.2): the level is `Decision.hand` |
| Grainbow golden clear | one clear, ~2-10 s | urgent row, own rules (4.3) |

Rules (all in the actuator; the table stays timeless):

1. **Settle:** a non-urgent change needs the same `managed` answer
   continuously for at least `SUIT_SETTLE_S`. Proposed: 75 s, two to three
   floor checks. Any different answer, including None, restarts the clock.
   This absorbs a one-check flip at a stock-hysteresis edge.
2. **Minimum interval:** at least `SUIT_SWAP_MIN_INTERVAL_S` (120 s, exists)
   since the last **attempt**, successful or not.
3. **Urgent** (the golden-clear row and its put-back only) skips both, as
   today. No other urgent callers without the owner.
4. The worst case is one visit per 120 s (30 per hour). In practice the
   journal (5.4) counts would-be swaps per hour in shadow before cutover, and
   the owner tunes both numbers from the dashboard (Tuning, `LIVE_KEYS`).

No hourly cap or lock is added. If the journal shows thrash, the fix is a
longer settle or a coarser fact, not a new mechanism.

### 3.4 Memory, the owner's pause, and hand changes

- **Never during the owner's pause:** guard g1, plus the actuator's own
  `state.automation_paused` check before navigating. The check runs on the
  calling thread, which already holds the action lock (AGENTS: postpone new
  work when paused).
- **Resume:** when `automation_paused` goes from True to False, forget
  `_current` and the settle clock, because the owner may have changed suits
  by hand during the pause. The next non-urgent answer opens the page once
  and reads the truth. On a bot restart `_current` starts as None anyway.
- **Remembered success:** `_current = managed` and `_keep_seen = keep`
  after a verified frame. While the answer equals the memory, no visit
  happens. A hand change outside a pause is not seen until the next answer
  change. That is accepted: there is no cheap way to read the suits without
  a menu visit.

### 3.5 Failure handling

- Every failure (page not reached, tap not taking, mismatch 3.2.2, not back
  on the mine) stamps `_last_attempt_ts`, clears `_current`, and logs one
  `[SUITS]` line with the reason.
- **Back-off:** after 3 consecutive failures, the interval for the next
  attempt doubles each time, up to 30 min. A success resets it. One
  `notices` entry ("suit swap failing: <reason>") after the third failure,
  cleared on success, so the owner sees it on the dashboard.
- Not back on the mine after a visit: `back_to_mine` already retries. The
  caller (`manage_autofire`) aborts the rest of its check as it does for
  other navigation failures, so no bomb tap lands on a menu.
- A failure during the golden clear keeps today's behaviour: the run
  continues with whatever is worn. If the frame is not back on the mine, the
  run stops ("suit swap left the mine").

---

## 4. Interactions

### 4.1 Transmute hold, long (live, `TRANSMUTE_HOLD=long`, floors of 60 or more)

The slot is Plenty and the hand holds the Transmuter, so `plenty_auto` holds
and the Chain Bomber is worn for the whole hold. On deep floors the drones
run (55 or more), so if suits only act while drones run (Q4), this is where
the Chain Bomber pays. The hold worker is unaffected: a suit visit takes the
action lock, the worker's gates see the lock busy and wait, and its next
setup re-checks the selection and slow mode on a fresh frame, as after any
workflow.

### 4.2 Transmute hold, inverted (designed, not built; low floors, trial floor 2)

The slot is the Transmuter and the hand presses Plenty, so `plenty_hand`
holds and the Chain Bomber is worn. Points to settle with the inverted-hold
build:

- The drones are **paused** on floor 2 (the right-toggle row
  `inverted hold: paused`). If a suit's equipped effect needs running drones
  (Q4), the Chain Bomber does nothing there, and the swap only costs a visit.
- Every suit visit leaves the mine, so the leave hook **resumes the drones**
  (4.6) and the inverted mode loses its "hand Plenty is the only clear"
  property until the next floor check re-pauses them (~30 s). With the
  settle and interval rules that happens at most when the protocol answer
  really changes, which is normally once when the hold starts and once when
  it ends. The trial driver should equip the Chain Bomber **before** the
  measured run, so no swap falls inside a sweep point.
- Optional future row, if Q4 says suits need running drones:
  `("drones_paused", <keep current>)`, a hold-what-you-have row. This needs
  the `drones_paused` fact (the right-toggle answer) and a "no change" suit
  value. It is not in the first build.

### 4.3 Grainbow golden clear

- Row 1 (urgent Chain Bomber) stays. With the default protocol the Chain
  Bomber may **already be worn** (Plenty was in use before the hunt). Then
  `apply` sees `_current == "chain"` and opens nothing, so the clear starts
  faster than today.
- **Put back:** today's after-run code builds facts with
  `plenty_firing=False` and swaps back to the otherwise suit at once
  (urgent). Under the protocol, the put-back asks `suit_slots` with the
  **slot after the run** (`_applied` as `grainbow_mark` leaves it:
  Veinmorpher, Exp, Transmuter or off) and `golden_clear=False`:
  - If the answer is Chain (Plenty is in use after the run), no visit.
  - Otherwise put the answer back, urgent as today. This keeps the
    Chain Bomber's **fuel** burning only for the clear (F10).
  - `drones.chain_restore` off keeps its meaning: free the Chain Bomber and
    leave the managed slot empty. The kept slot is never touched.
- While hunting between clears, guard g3 leaves the suits alone (as 4c).

### 4.4 The leave-the-mine drone hook

A suit visit is itself a leave: the main-menu tap (375-528 x 1451-1574) is
inside `LEAVE_MINE_BOXES`, and so is the Drones pin if pinned. The hook
resumes paused drones before the visit. That is correct (owner rule: drones
run whenever a workflow leaves the mine), and the cost is one re-pause per
visit (4.2). Nothing changes in the hook. The suit table's `away` input is
not used, because suits follow the bomb decision, not the screen.

### 4.5 Drone pause rows

The pause mode, the right toggle and the Cherry toggle are separate tables.
The suit table does not read or set them, and they do not read suits. The
one coupling is the optional `drones_paused` row (4.2), and it would read
the right-toggle **answer**, not the toggle's look.

### 4.6 Elixir buffs and the bomb decision

The Elixir's 3x Experience buff makes the bomb table put Exp on auto
(owner g). Then Plenty is not in use, so the protocol wants the Veinseeker.
That is a literal reading of "otherwise". The buff lasts ~4-7 min, so with a
75 s settle and a 120 s interval it costs up to two visits per buff, which
fall inside the most valuable minutes of the buff. Q5 asks whether the owner
wants a row that keeps the current suit while the 3x buff shows (needs the
existing `exp_buff` fact). A 10x Bomb Recharge buff does not change the slot
and so no suit.

### 4.7 Presets and future protocols

- **deep, prestige, pets, happybot, farm, leveling:** `plenty_chain` by
  default. A preset that never fires Plenty simply wears the Veinseeker.
- **farm** (Grainbow resource farming) may prefer a protocol with
  `("golden_clear", "chain")` only and `("always", "veinseeker")`. The default
  already does that whenever Plenty is not in use.
- **platinize** (planned preset, Obelisk 35 statues: trillions of bars and
  hundreds of thousands of veins): bars come from the Transmuter, ores from
  Plenty, veins from the Veinmorpher and the Veinseeker. Plausible protocol:
  `plenty_chain` while ore and bars are short, or a `platinize` protocol
  `(("transmuter_auto", "veinseeker"), ("plenty_in_use", "chain"), ("always", "veinseeker"))`,
  which is the same thing stated explicitly. Decide when the preset is
  designed; no new code is needed if the conditions exist.
- **Midas:** a gold protocol (`plenty_midas`, or `("always", "midas")`) for a
  gold-short run, such as before a drone-point purchase (Starburst 2.5e6,
  Void 10e6 points).

---

## 5. Implementation plan (for a DeepSeek implementer)

One PR, stacked on phase 4c (or on the merged 3c + 4c), branch
`arch/p4d-suit-protocol`, base as the coordinator says. Rules of section 1
of ARCHITECTURE_IMPLEMENTATION_PLAN apply: triton or dysnomia, never saturn,
no device, `OBELISK_NO_DEVICE=1`, named tests via `tools/run_tests.sh`, one
concern per commit, no co-author trailers.

**Behaviour:** the owner's 2026-12-12 protocol (supersedes decision j), the
actuator corrections of 2.4 rows 5 and 7-10. Shadow first (5.5).

### 5.1 Files

| File | Change |
|---|---|
| `config/strategies.py` | `SUIT_CONDITIONS`, `SUIT_PROTOCOLS` (2.1); stored field `drones.protocol` (choice of the protocol names, group Drones, default `plenty_chain`); remove `drones.suit` / `drones.plenty_suit` from `FIELDS` (kept readable for the migration); every preset's `drones.protocol`; `STORE_VERSION` 4 |
| `features/policy/strategy.py` | `Drones.protocol: str = "plenty_chain"` replaces `suit` / `plenty_suit`; `_drones_fields` and the flat builder read it; the v4 migration (5.3) |
| `features/policy/facts.py` | facts `plenty_auto`, `plenty_hand`, `plenty_pulse`, `plenty_in_use`, `transmuter_auto` (2.2) replacing `plenty_firing`; `live(...)` gains `hand=None`; `build()` derives them; docstring list |
| `features/policy/drones.py` | `suit_slots(f) -> SuitAnswer` (2.2 rows; a `_CONDITIONS` dict name -> predicate; unknown condition name: the row is skipped and the reason says so); keep `suit()` as a thin wrapper for the 4c call sites until they move |
| `features/drone_suits.py` | `SUIT_GRID` with every suit's (row, col) from the wiki order; panel-anchored `equipped()`; header free-count read; `apply(answer, urgent, now)` with 3.2-3.5 (settle, interval on attempts, back-off, never tap `keep`, verify frame); `on_resume()` drops memory; `chain_on`/`chain_off`/`replaced_suit` (pre-4c legacy) deleted if no caller is left |
| `features/floors.py` | `manage_autofire`: pass `hand` (3c) or the hold mode (4c) to `facts.live`; call `drone_suits.apply`; skip on a guessed floor (g4). `grainbow_mark`: put-back with the after-run slot (4.3) |
| `features/arbiter.py` | `Decision.suit_keep`, `suit_row`; the shadow computation calls `suit_slots` after `bomb` / `hand` |
| pause resume point (`bot_app` or the dashboard pause handler; find with `rg automation_paused`) | call `drone_suits.on_resume()` on the True to False edge |
| `config/registry.py` | `SUIT_SETTLE_S` (tuning, float, 75, 0-1800, `LIVE_KEYS`), next to `SUIT_SWAP_MIN_INTERVAL_S` |
| `web/` dashboard | the Strategy card's Drones group shows "Suit protocol" (generated from `FIELDS`); check in `tools/dashboard_preview.py` and `tools/dashboard_shots.mjs` |
| `images/` + `tests/data/drones/` | header digit templates cut from the existing fixtures; one Suits-tab frame with Elixir equipped (Q1), captured by the coordinator read-only |
| docs | this file's status, DECISION_INVENTORY 1.7, ARCHITECTURE_PROPOSAL 7.4 / decision j note, CHANGELOG, DEVELOPMENT_NOTES (the grid, pitfalls), implementation-plan status row |

### 5.2 Tests (`tests/test_policy_suits.py`, plus updates)

- One per row and guard: paused, protocol off, golden clear (and
  `chain_clear` off), hunting, guessed floor, each condition true/false, the
  first matching row wins, an unknown condition is skipped.
- The owner's table (2.4 rows 1-4): slot Plenty, Chain; long hold, Chain;
  inverted (`hand` plenty press), Chain; vein-target pulse, Veinseeker;
  Transmuter, Exp, off, Veinseeker; `keep == "elixir"` in every answer.
- `plenty_midas` reproduces 4c's `drones.suit()` answers on the 4c test
  grid (parity, so the rollback is exact).
- Actuator (`test_drone_suits`): with Elixir + Veinseeker, applying Chain
  frees Veinseeker, never taps Elixir, and verifies both borders. With Elixir
  + Midas (the 12-10 state), Midas is freed. With Elixir alone, Chain fills
  the free slot. Header and border mismatch: no tap. A failure stamps the
  attempt (no retry inside the interval), back-off after 3, reset on
  success. Settle: an answer flipping each check never swaps, and a stable
  one swaps after `SUIT_SETTLE_S`. Urgent skips both. Paused: no navigation.
  `on_resume` forces one read.
- Golden clear: Chain already worn, no visit before or after when Plenty is
  in use after the run; otherwise put back urgent; restore off frees Chain
  only.
- Strategy store: v3 to v4 migration cases (5.3); the field validates; the
  dashboard form lists it; `test_settings_patch_api` covers `SUIT_SETTLE_S`
  in `LIVE_KEYS`.
- Existing: `test_policy_chain_drones`, `test_drone_suits`,
  `test_strategy_store`, `test_arbiter`, `test_transmute_hold`,
  `test_autoplay` (Grainbow), `test_prestige_safety`. Port the 4c suit
  tests that pin decision j to the `plenty_midas` protocol, and list each in
  the PR.

### 5.3 Migration (store v3 to v4)

Per preset with overrides, in the existing `_commit` choke point, once:

| v3 overrides | v4 |
|---|---|
| none for the suit fields | `drones.protocol` from the preset default (`plenty_chain`) |
| `drones.suit == "off"` | `drones.protocol = "off"` |
| `drones.suit == "veinseeker"` and `plenty_suit == "midas"` (j's defaults, explicit) | `plenty_chain` (the owner's protocol supersedes j; note it) |
| any other explicit pair (for example Frogger, Bomb Bear) | `plenty_midas` **plus** a `drones.suit_rows` internal override with the two suits, `keep` None, and a migration note shown on the Strategy card |

The old `GRAINBOW_CHAIN_SUIT*` keys stay until phase 6, as in 4c. A missing
store uses the preset defaults. A v4 store is never reseeded.

### 5.4 Journal fields

Added to the arbiter journal and `floors.last_trace`, next to 4c's
`suit_table` / `legacy_suit`:

| Field | Meaning |
|---|---|
| `suit_protocol` | the protocol name in force |
| `suit_row` | the deciding row (`golden_clear`, `plenty_in_use`, `always`, a guard) |
| `suit_want` / `suit_keep` | the answer's managed and kept suit |
| `suit_plenty` | which Plenty source held: `auto`, `hand`, `pulse` or none |
| `suit_j` | decision j's answer for the same facts (reverse shadow; removed after the cutover review) |
| `suit_action` | `none`, `remembered`, `settling`, `interval`, `backoff`, `paused`, `swapped`, `failed:<reason>` |
| `suit_seen` | the equipped set read on the last visit (with the header count) |
| `suit_settle_since`, `suit_last_attempt_ts` | the clocks of 3.3 |

`tools/arbiter_journal.py` gains a `--suits` summary: would-be swaps per hour
by row, time per suit, and how often `suit_want != suit_j`.

### 5.5 Rollout (shadow first)

1. **Shadow (`SUIT_PROTOCOL_ACTUATE=off`, tuning, default off):**
   `suit_slots` runs and journals every field. The actuator acts on nothing
   new: either 4c's `ensure` stays as it is, or, if 4c is not deployed yet,
   suit actuation is entirely off. The coordinator reads one deep-run hour
   with the long hold and one Grainbow session: swaps per hour, flips
   absorbed by the settle, rows reached.
2. **Capture (coordinator, read-only screenshot with the owner's leave):**
   the Suits tab with Elixir equipped, for `SUIT_GRID` row 2. Until it
   exists the actuator refuses any frame where the header says 0 free but
   fewer than two borders are seen (3.2.2; the header digits come from the
   existing fixtures). So it is safe, and it is also inert while Elixir is
   worn.
3. **Cutover (`on`):** the coordinator flips it after the owner answers Q2-Q5.
   Rollback is the switch, or `drones.protocol = plenty_midas`.

---

## 6. Owner questions (check by hand)

- **Q1** May the coordinator take one read-only screenshot of the Drones,
  then Suits tab with Elixir equipped (the bot paused, no taps by the bot)?
  The actuator needs the row-2 position and the "0/2" header (3.2).
- **Q2** If Elixir is found unequipped (you took it off by hand), should the
  bot put it back on? Proposed: yes, when a slot is free; never by freeing a
  slot.
- **Q3** Is the Chain Bomber **fuelled** right now (Fuel tab timer above
  0:00)? Under the new protocol it is worn for long stretches (the whole long
  hold from floor 60), and fuel burns while it is worn (F10). Its fuel effect
  only helps golden floors. Options: let it burn (it also grows the grade),
  or keep Chain fuel at 0 and fuel it only for golden clears (no bot support
  today).
- **Q4** Do suit effects work while the drones are **paused** (right toggle)?
  Floors below 55 and the inverted hold run with paused drones. If suits
  need running drones, a swap there only costs a visit, and a "keep what you
  have while paused" row is worth adding (4.2).
- **Q5** During an Elixir 3x Experience buff, Exp takes the slot, so Plenty
  is not in use and the protocol swaps to the Veinseeker for the buff, then
  back. Keep the literal rule, or hold the current suit while the 3x buff
  shows?
- **Q6** Which suits are equipped now? The last record is Midas + Elixir
  (2026-12-10). The first protocol visit will free Midas.
- **Q7** Why the Chain Bomber with Plenty: the 2x Chain size chance (F6)?
  This document records the answer next to the protocol, so a later
  protocol can be judged by the same reason.
