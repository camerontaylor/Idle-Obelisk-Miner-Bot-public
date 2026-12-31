# Drone suit protocol (protocols REMOVED 2026-12-30; the grid reader and actuator remain)

> **Removed on 2026-12-30** (PR 5 of [COMBO_ROWS_PLAN.md](COMBO_ROWS_PLAN.md)).
> The suit protocols, the strategy field `drones.protocol`, the interim pair
> switcher and the switches `SUIT_SWITCH` and `SUIT_PROTOCOL_ACTUATE` are no
> longer in the code. Each combo row names its own suits (the Home card
> "Bombs & drones"), and `features/drone_suits.settle` wears them. What this
> document says about the suit grid reader, the retry and the back-off still
> describes that actuator; the protocol rows are history.

> **Update 2026-12-27 (owner):** new protocol `el_bear_void`: `el_bear_plus`
> with Void instead of Frogger in the `always` row, for the Pinnacle ore card
> challenge.

> **Update 2026-12-27 (PR 1 of [COMBO_ROWS_PLAN.md](COMBO_ROWS_PLAN.md)):**
> Grainbow hunting and the farm pulse are removed, so the golden-clear row,
> `drones.chain_clear`, the Grainbow suit rows and the `urgent` path (no row
> answers urgent now; the argument stays in `drone_suits.settle`) are gone.
> `plenty_in_use` still names the pair worn while Plenty is the auto-fire
> bomb.

> **Update 2026-12-23 (owner):** new protocol `el_bear_plus`: `star_parked` ->
> Elixir + Bomb Bear + Starburst, `vein_farm` -> Elixir + Bomb Bear +
> Veinseeker, `always` -> Elixir + Bomb Bear + Frogger. No Plenty row: the bomb
> in use and golden clears do not change the suits.

> **Update 2026-12-22 (owner):** "It is now possible to have 3 drone skills at
> once ... update support to handling 3 in all cases." Rows name up to three
> suits (`strategies.MAX_SUITS`) in priority order. The first two are the
> owner's pairs below. The third follows the owner's rule (2026-12-22): the
> first of Elixir, Void, Veinseeker that the pair does not already have:
>
> | Row | `stars_bars` | `stars_gold` |
> |---|---|---|
> | `vein_farm` | Veinseeker + Void + **Elixir** | same |
> | `plenty_in_use`, golden clear | Chain + Void + **Elixir** | Chain + Midas + **Elixir** |
> | `star_parked` | Elixir + Starburst + **Void** | same |
> | `always` | Elixir + Void + **Veinseeker** | same |
>
> **Frogger below the veins** (owner, same day: "if out of the depth where
> veins can even be mined then use frogger in the place of veinseeker"): on an
> exact floor below the deepest unlocked vein zone the `always` row is Elixir +
> Void + Frogger. The depth is the stats export's `vein_researched_array`
> (12 = Jurassic, floor 78), else the setting `veins_unlocked_to`. The vein
> farm row keeps Veinseeker. The interim switcher (SUIT_SWITCH, off) has no
> floor and does not do this.
>
> With three slots, Elixir is now worn in every row, so its random buffs never
> stop, and any `stars_bars` row change then swaps at most one suit. The slot
> count is read from
> "Capped!" (`drone_suits.slots_full`); a two-slot account wears the first two.
> F1 and the two-slot plan in 3.2 below are the earlier state. No frame of a
> three-slot Suits tab is saved yet.

> **Update 2026-12-20 (owner):** "Starburst should never be used when not on a
> star parked." New condition `star_parked` (the `star_park` or `star_follow`
> activity, the miner on its star floor): Elixir + Starburst, after the Plenty
> row. The `always` row of `stars_gold` and `stars_bars` is Elixir + Void.

> **Update 2026-12-19 (owner):** "When locked on a floor to harvest veins, the
> drone swapping mechanism should switch to vein drone and void." New condition
> `vein_farm` (a `target_upgrade` step holds its vein zone's last floor for the
> short veins, `state.target_veins`, bars already met) is the first row of
> `stars_gold` and `stars_bars`: Veinseeker + Void, over every bomb row. The
> golden-clear row and the guards (pause, guessed floor, Grainbow between
> clears) still come first; `off` still has no rows.

> **Update 2026-12-16 (owner), supersedes the timing rules of section 3.3 and
> the `stars_gold` rows below:**
> - **No hold, no interval.** "Remove the holds please. Holds belong in
>   exceptional circumstances (auto used unconventionally like grainbow), not
>   for everyday use. I want the swap triggered and enacted immediately. The
>   same with waits." `drone_suits.settle` and the interim `manage_pair`
>   swap a changed pair in the same floor check that set the bomb. Only a
>   failed visit waits (`RETRY_S` 120 s, doubling to 30 min after the third
>   failure) so a broken Drones menu is not reopened on every check; the
>   golden clear (`urgent`) skips even that.
> - **Midas only with Plenty.** "Anything where there is midas but not plenty
>   should be changed. In the stars_gold case I actually request you change
>   all cases not with plenty (main or pulsed) to be elixir and starburst
>   (changed from void)." `stars_gold` is now Plenty in use (auto-fire or
>   pulsed) -> Chain Bomber + Midas, every other known slot (Veinmorpher,
>   Exp, Transmuter, destructive, off) -> Elixir + Starburst. An unknown slot
>   still leaves the suits (it may be Plenty). The interim's
>   `PAIRS["veinmorph"]` matches.

> **Update 2026-12-13 (owner):**
> - **The pulse slot counts.** On a transmute+pulse floor (the Transmuter on
>   auto-fire, a bomb pulsed by hand), the pulsed bomb counts as "in use" for
>   the suit rows, like the auto-fire bomb: `Facts.pulse_bomb` from
>   `floors.hold_pulse()`, the press hand of the last published decision while
>   the hold runs (at most 90 s old). The rows read `plenty_engaged` and
>   `veinmorph_engaged`.
> - **New protocol `stars_bars`.** Plenty in use (auto-fire or pulsed) gives
>   Chain Bomber + Void; every other known slot (off included; an unknown
>   slot leaves the suits) gives Elixir + Starburst. On
>   2026-12-10 Starburst was not among the owned suits (F3 below); a locked
>   suit fails the swap and backs off.

Owner requests, 2026-12-12:

1. First: "When BoP is active in auto or in our manual fire mode then switch
   to chain bomb skin. Otherwise, equip vein skin. Leave elixir in the other
   slot. Seems like something that should have a similar configuration to
   the bomb choosing."
2. **Current (supersedes 1), relayed by the coordinator:** Plenty in use:
   **Chain Bomber + Midas**. Veinmorpher in use: **Void + Elixir**. Two
   suits per state; Elixir rides the Veinmorpher pair so its buffs keep
   running while star chasing, and the Plenty pair frees it. Reason (owner):
   the goals are **super stars and gold**.
3. **Owner 2026-12-12 ~22:15, superseding the "Elixir is not kept" half of
   2:** "Change the drone setup when star chasing. Replace starburst with
   elixir. Keep void." Live in `a4052c1` (`drone_suits.PAIRS["veinmorph"]`).

Terms: BoP = the Bomb of Plenty. "Manual fire mode" = the transmute-hold
worker's hand fire, including the planned inverted hold
(docs/archive/INVERTED_HOLD.md: the Transmuter on auto-fire, Plenty pressed by
hand).

Live context (2026-12-12 evening): the strategy is star tracking deepest,
and `DEEP_RESOURCE_BOMBS=plenty` (5bd9c50), so the auto-fire bomb is
normally the Veinmorpher or Plenty.

Status: implemented in phase 4d on `arch/p4d-suit-protocol` (PR against
phase 4c, PR #6), shadow by default behind the live Tuning setting
`SUIT_PROTOCOL_ACTUATE`. The protocol **supersedes owner decision j**
(design section 10: Midas while Plenty is in use, otherwise Veinseeker).
Section 2.4 lists every behaviour that changes. Section 8 records the
implementation: what was built, where it differs from this design, and the
answers the collection run gave (Q1, Q6, Q8).

Contents: 1 game facts, 2 the decision, 3 the swap actuator,
4 interactions, 5 implementation plan and journal, 6 the collection run
(screenshots), 7 open questions and defaults.

---

## 1. Game facts

Sources: the Drones wiki page (`https://shminer.miraheze.org/wiki/Drones`,
oldid 35036, "up to date v2.2.61", read 2026-12-12), the frames in
`tests/data/drones/` (2026-12-06 to 12-09), and owner observations in
DEVELOPMENT_NOTES / CHANGELOG. **V** = verified on this account (frame, log
or owner); **W** = wiki only; **I** = inferred, unverified; **C** = to be
answered by the collection run (section 6).

| # | Fact | Status | Source |
|---|---|---|---|
| F1 | Two suit slots: the header reads "Drone Slots Available: N/2" (N = free slots). With both full, unequipped owned tiles show "Capped!" and ignore taps. Tapping an equipped tile frees its slot; tapping an owned tile with a slot free equips it. | V | `suits_*.png`; `drone_suits.py` docstring |
| F2 | Grid (11 tiles, wiki table order). Row 1: Bomb Bear, Chain Bomber, Midas, Frogger, Veinseeker. **Row 2: Starburst, Elixir, Void, Angler, Prism.** Row 3: Minotaur. Tile centres x = 114 + 168 * column for every row. Row 2 is about 107 px below row 1 (a rough reading of locked tiles). | Row 1 V; rows 2-3 I, C | frames; wiki order |
| F3 | Locked (unowned) suits show a padlock over a dark sprite. Owned on 2026-12-10: Midas, Elixir, Bomb Bear, Chain Bomber, Frogger, Veinseeker. **Void was not owned then**; Elixir already was, and the protocol needs Void alone (owner ~22:15: Void + Elixir). | V (12-10); now C | DEVELOPMENT_NOTES "Plat Strat readiness" |
| F4 | The pane below the grid lists the **equipped** suits by name with their effects ("Midas Suit", "Veinseeker Suit"): one entry with one slot free, two with both full. This gives a second reading of the equipped set, independent of the borders. | V | `suits_midas_veinseeker.png`, `suits_midas_only_one_slot_free.png` |
| F5 | The equipped tile has a white border (about 560 px on its ring). `drone_suits.equipped()` reads row 1 only. | V | `drone_suits.py`, tests |
| F6 | The Suits panel is drawn at two heights (row 1 top at y 398 or 197). The tabs are at the bottom (Upgrades, Suits, Fuel), and the page reopens on the last tab. | V | DEVELOPMENT_NOTES; `row_top` |
| F7 | A swap has no currency cost or cooldown (the wiki states none, and none was seen in 4c-era swaps). Its cost is the menu visit: about 3-6 s off the mine, more for four taps. | V (visit); W (no cost) | `_open_suits` |
| F8 | Fuel burns only while a suit is equipped **and** fuelled; an unequipped suit keeps its fuel. Fuelled seconds add grade XP. | V (Chain timer, 12-06); W | DEVELOPMENT_NOTES Fuel tab |
| F9 | **Chain Bomber**, equipped: chance for 2x Chain size, +4 % to +60 % by upgrade level. Fuelled: Golden Floor Multi +50 % +10 %/grade. | W; fuel V | wiki |
| F10 | **Midas**, equipped: a share of each destroyed ore's value as gold (19 % on the frame). Fuelled: gold value +120 % +18 %/grade; All Star Multi +0.5 %/grade. | V (frame) | frame; wiki |
| F11 | **Starburst**, equipped: Triple Star Chance +1 % to +15 %. Fuelled: star auto-catch +100 %, Star Spawn Rate +15 % +3 %/grade. A super star is 1/100 per regular star spawn (Stargazing wiki), so more stars mean more super stars. | W | wiki |
| F12 | **Void**, equipped: Ore Portal Chance +2 % to +30 % (base 10 %). "With Void unequipped, Void Portal chance is 0 %." Fuelled: Portal Resource Multi +3x +1x/grade. | W | wiki |
| F13 | **Elixir** (worn in the Veinmorpher pair since owner 2026-12-12 ~22:15): a random buff every 360 s minus the upgrade reduction (145.83 s seen). Its pool includes the 3x Experience buff the bot reacts to (Exp on auto-fire, prestige hold), the 10x Bomb Recharge (Chaos Totem) and the star buffs. **Dropping Elixir ends those buffs**, so the Plenty pair does that; the Veinmorpher pair keeps them through star chasing. | V | CHANGELOG 12-10, 12-11 |
| F14 | The bot pauses all drones (right toggle) below `drones.pause_below_floor` (55), except while away from the mine or with the Transmuter on auto. Whether suit effects work while the drones are paused is not known. | C | `drones.right_toggle` |

---

## 2. The decision

### 2.1 A protocol is a row list of suit pairs, like the bomb order

The auto-fire decision has fixed rows in code plus one piece of strategy
data, `bombs.order` (first entry that applies wins). The suit decision uses
the same split:

- **Code (fixed, top):** the guards (paused, hunting, guessed floor) and
  the urgency of the golden clear.
- **Strategy data (the protocol):** ordered rows `(condition, (suit_a,
  suit_b))`. The first row whose condition holds gives the **wanted pair**.
  **No row holds: leave the suits as they are** (the owner's "neither bomb"
  state).
- **Conditions** are named facts (design section 7), not a rule language.

```python
# config/strategies.py (pure data, next to BOMB_ENTRIES)
SUITS = ("bombbear", "chain", "midas", "frogger", "veinseeker",       # grid row 1
         "starburst", "elixir", "void", "angler", "prism",           # grid row 2
         "minotaur")                                                 # grid row 3
SUIT_CONDITIONS = ("plenty_in_use", "veinmorph_in_use", "transmuter_in_use", "always")
SUIT_PROTOCOLS = {
    # Owner 2026-12-12 (supersedes decision j and the first protocol):
    # super stars and gold.
    "stars_gold": {
        "label": "Plenty (auto or pulsed): Chain + Midas; otherwise: Elixir + Starburst",
        "rows": (("plenty_in_use", ("chain", "midas")),
                 ("always", ("elixir", "starburst"))),     # 2026-12-16; was veinmorph_in_use -> void + elixir
    },
    "off": {"label": "No suit changes", "rows": ()},
}
```

A preset picks one protocol: stored strategy field `drones.protocol`
(dashboard choice, per preset, default `stars_gold`). "Protocols will vary"
then means:

1. Another preset picks another named protocol.
2. A new protocol is a new `SUIT_PROTOCOLS` entry (reviewed data, no code).
3. A new condition is one name in `SUIT_CONDITIONS` plus one predicate in
   `features/policy/drones.py`, with a test.

A row always names **two different suits**. The validation rejects a pair
with a duplicate or an unknown name. A one-suit row ("this suit, the other
slot as is") is deliberately not supported until a protocol needs it.
Phase 6 may add a row editor that writes a `drones.suit_rows` internal
override, as `bomb_data()` does for the bomb order.

### 2.2 Inputs, output, rows

```
suit_pair(f) -> SuitAnswer(pair, row, urgent, reason)   # pair None: leave as is
```

| # | Row | Applies when | Answer |
|---|---|---|---|
| g1 | paused | `f.paused` (the owner's "Pause after current") | None (guard 6) |
| g2 | protocol off | `drones.protocol == "off"` | None |
| g3 | guessed floor | not `f.floor_exact` | None (guard 1: a guess only keeps) |
| g4 | hunting | `f.hunting is True` and not `f.golden_clear` | None: the rainbow activity owns the suits between clears (as in 4c) |
| 1.. | protocol rows | the first row whose condition holds | its pair; `urgent` when `f.golden_clear` and `drones.chain_clear` |
| last | neither | no row holds (Exp, Transmuter alone, destructive, off) | None: leave as is |

Facts (levels taken from the decision, never per-press events):

| Fact | Phase 4c (slot read from the screen) | After phase 3c (`Decision.bomb`, `Decision.hand`) |
|---|---|---|
| `plenty_in_use` | `f.applied == "plenty"` (this covers the long hold), or the farm pulse on a non-vein target | `Decision.bomb == "plenty"`, or `Decision.hand == {"bomb": "plenty", "style": "press"}` (inverted hold), or `bomb == "pulse"` on a non-vein target |
| `veinmorph_in_use` | `f.applied == "veinmorph"`, or the farm pulse on a vein target | `Decision.bomb == "veinmorph"`, or `hand.bomb == "veinmorph"` (a future hand bomb), or `pulse` on a vein target |
| `transmuter_in_use` | `f.applied == "transmuter"` and no hand Plenty | the same from `bomb` / `hand` (no row uses it yet; a future protocol may) |
| `golden_clear` | set by `grainbow_mark` during the clear | unchanged |

Order: `stars_gold` lists Plenty first. The single auto-fire slot cannot
hold both bombs, and the hand bomb only appears with a resource pick, so
both facts hold together only in the inverted hold with a Veinmorpher in
the slot, which the inverted design rules out. If it ever happens, the
Plenty row wins (default, marked).

The worker's presses never feed the table. The inverted hold presses every
1.25-2.5 s, and the fact is "the decision says the hand bomb is Plenty".

### 2.3 Order in the arbiter

Design section 7 fills the Decision in order: activity, floor, auto-fire
bomb (with `hand`), Chain, drones and suits, mine holds. The suit pair is
computed after `bomb` and `hand` are final. `Decision.suit` becomes the
pair (a 2-tuple or None), `suit_because` the row, and `suit_replace` is
dropped (the actuator plans from the frame, 3.2).

### 2.4 What changes against decision j (phase 4c, not deployed)

| # | Situation | Decision j (4c) | `stars_gold` |
|---|---|---|---|
| 1 | Plenty on auto (including the long hold from floor 60) | Midas in place of Veinseeker | **Chain Bomber + Midas** |
| 2 | Inverted hold (Transmuter on auto, Plenty by hand) | Veinseeker (the slot is the Transmuter) | **Chain Bomber + Midas** |
| 3 | Farm pulse, non-vein target | Midas | **Chain Bomber + Midas** |
| 4 | Veinmorpher on auto, or the pulse on a vein target | Veinseeker | **Void + Elixir** |
| 5 | Exp, Transmuter alone, destructive, off | Veinseeker | **leave as is** |
| 6 | The second slot | managed through one "replace" suit | **both slots managed**; any suit outside the pair is freed (the Plenty pair frees Elixir, the Veinmorpher pair frees whatever else is worn) |
| 7 | Elixir | not modelled (invisible, 3.1) | **kept while the Veinmorpher runs** (owner 2026-12-12 ~22:15) and **unequipped** by the Plenty pair, so its buffs run through star chasing and stop on Plenty time (4.6, F13) |
| 8 | Golden clear | Chain in place of the configured suit (urgent), put back after (urgent) | the Plenty pair (the clear fires Plenty), urgent. **No visit** when Chain + Midas are already worn. After the run: the normal non-urgent rows (4.3) |
| 9 | Guessed floor | rows answered (slot read from the screen) | no change (g3) |
| 10 | Swap timing | 120 s after a success only | settle + interval counted on **attempts**, back-off (3.3, 3.5) |
| 11 | After the owner's pause | the remembered suit trusted | memory dropped (3.4) |
| 12 | Dashboard | "Suit otherwise", "Suit while Plenty", "Put the suit back" | one "Suit protocol" choice; those three retired (5.3). "Chain Bomber on golden clears" stays as the urgency switch |

Rows 1-7 are the owner's protocol. Rows 8-11 are actuator corrections that
any protocol needs. Row 10 fixes the 4c retry loop (3.1). There is no
in-protocol rollback to decision j: rollback is `drones.protocol = off`
(suits left as they are) or a revert of phase 4d.

---

## 3. The swap actuator

`features/drone_suits.py` keeps the navigation (`_open_suits`, `_poll`,
`back_to_mine`). `ensure()` / `unequip()` become one
`apply(answer, now)`.

### 3.1 Defect in phase 4c: row 2 is invisible

`equipped()` reads row 1 only (F5). Elixir, Starburst and Void are in row 2
(F2). With a row-2 suit plus X worn, the actuator sees `{X}`, counts one free
slot, and taps a suit that the game ignores ("Capped!"). `_tap_until` fails,
and `ensure` clears `_current` **without stamping `_last_change_ts`**. So
the Drones page reopens on every floor check (30-60 s), with no end. With
only row-2 suits worn, `row_top()` is None and the Suits tab is "not
reached", which also repeats every check. **Do not deploy 4c's suit
actuation** unless "Suit otherwise" is `off` (4c's switch that also turns
off the golden-clear row). Phase 4d replaces it.

### 3.2 Full-grid reading and the two-slot plan

**Reading (every visit, from a fresh frame):**

1. Panel anchor: the grid box's light top border, a near full-width line
   (x about 28-872). Row k's tile top = anchor + `ROW_OFFSET[k]`, with the
   offsets measured from the collection frames (6, A3). This replaces the
   border-pair search of `row_top()`, which needs an equipped tile and
   cannot tell rows apart. Search both known panel heights (F6).
2. For each of the 11 tiles: `equipped` (white ring at least
   `EQUIPPED_MIN_PX`), `locked` (padlock template, from A3), else owned.
   Publish `owned` as an Account fact (`state.suits_owned`, with the read
   time).
3. Header: free count N from "Drone Slots Available: N/2" (digit crops 0, 1
   and 2: 0 and 1 exist in fixtures, 2 comes from B2 or a frame with no suit).
4. Pane: names of the equipped suits from the pane under the grid (F4;
   name templates for the suits in use, cut from A3/A4 frames).
5. **Consistency:** `len(equipped) == 2 - N`, and the pane names equal the
   bordered set where templates exist. On any disagreement: **no tap**, log,
   keep the frame in `temp/suit_mismatch/`, and count it as a failed
   attempt (3.5).

**Plan (wanted pair T, equipped set E from the frame):**

- `keep = E & T` (never tapped), `free = E - T`, `need = T - E`, in the
  pair's listed order.
- A suit in `need` that is **locked**: drop it from `need`, log
  "<suit> not owned", raise a dashboard notice, and still apply the owned
  half. Freeing is then limited to as many slots as are needed for the
  owned half, so an unowned target never empties a slot for nothing.
- `need` empty: no tap; back to the mine (the "already right" case; normally
  memory prevents the visit, 3.4).
- **Interleave, so at most one slot is ever empty:**
  1. If a slot is free (N > 0): equip `need[0]`.
  2. Otherwise: free `free[0]`, verify, then equip `need[0]`, verify.
  3. Repeat for `need[1]` with `free[1]` (or the remaining free slot).
- Each tap uses `_tap_until`: at most two taps per suit, each followed by
  up to 1.2 s of fresh frames until the border, the header and the pane
  agree. The first tap must show before a second is sent (a second tap
  before the first shows would toggle the suit back).
- **Verify the end state** on a fresh frame: E' == T (or T minus the
  unowned suits) and N' as expected. Only then is it a success.

A full pair change costs four taps, at most ~8 s of verification, plus
navigation. It is one visit; the settle and interval rules count visits.

### 3.3 Hysteresis: settle, then a minimum interval

> Superseded 2026-12-16 (owner): no settle and no interval; only a failed
> visit waits. Kept below as the design history.

How often the answer changes:

| Source | Change rate | Note |
|---|---|---|
| Veinmorpher against Plenty in the deep order | when a stock crosses its excess band (minutes to tens of minutes); the stock hysteresis keeps the firing bomb | the main source of swaps now |
| The long hold (floor 60 and deeper) | steady while a resource bomb is the pick | Plenty pair |
| The 3x Exp buff (Exp takes the slot) | about every 20+ min, 4-7 min long | "neither": **leave as is**, so no swap |
| Star park / buff moves | Exp, the Veinmorpher or off | the Veinmorpher counts; the others leave as is |
| Inverted hold presses | 1.25-2.5 s | never an input (2.2) |
| Golden clear | a few seconds | urgent (4.3) |

Rules (all in the actuator; the table has no clock):

1. **Settle:** a non-urgent change needs the same non-None pair for
   `SUIT_SETTLE_S` (proposed 75 s, two or three floor checks). A different
   pair restarts the clock. **None does not restart it**: "neither" means
   leave as is, so Plenty → Exp → Plenty does not cost a visit, while
   Plenty → Veinmorpher → Plenty within the settle time costs none either.
2. **Minimum interval:** `SUIT_SWAP_MIN_INTERVAL_S` (120 s, exists) since
   the last **attempt**, successful or not.
3. **Urgent** (the golden clear only) skips both. No other urgent callers
   without the owner.
4. Worst case: one visit per 120 s. Shadow first (5.5) counts would-be
   visits per hour, and the owner tunes both numbers live (Tuning,
   `LIVE_KEYS`).

No cap, lock or extra mechanism. If the journal shows thrash, lengthen the
settle or coarsen a fact.

### 3.4 Memory, the owner's pause, hand changes

- Never during the owner's pause: guard g1, plus the actuator's own
  `state.automation_paused` check before it navigates (the caller already
  holds the action lock).
- Memory: `_worn` = the equipped set from the last verified frame. A
  non-urgent answer equal to `_worn` means no visit. A failure clears
  `_worn`.
- On resume (paused True to False) and on a bot start: `_worn = None`, and
  the settle clock restarts. The next non-None answer reads the truth with
  one visit. A hand change outside a pause stays unseen until the next
  answer change (accepted: reading the suits costs a visit).

### 3.5 Failure handling

| Failure | Handling |
|---|---|
| Drones page or Suits tab not reached | back to the mine; failed attempt |
| Reading inconsistent (3.2.5) | no tap; frame kept; failed attempt |
| A free tap does not take (still bordered after two taps) | stop, no equip; back; failed attempt |
| An equip tap does not take after a free succeeded | **one slot left empty**. Try once to re-equip the suit just freed (best effort), then back; failed attempt. The next attempt reads the frame and fills the slot |
| A target suit is locked | apply the owned half; a notice; this is **not** a failure (no back-off), but the same pair is not retried for the locked suit until `owned` changes |
| End state not verified | back; failed attempt |
| Not back on the mine afterwards | `back_to_mine` retries; the caller aborts the rest of its check, so no bomb tap lands on a menu (the Grainbow run stops: "suit swap left the mine") |

Every failure stamps `_last_attempt_ts`, clears `_worn`, and logs one
`[SUITS]` line. After 3 consecutive failures the interval doubles per
further failure, up to 30 min, and a notice "suit swap failing: <reason>"
appears (cleared on success). A failure during the golden clear does not
stop the clear unless the screen is not the mine.

---

## 4. Interactions

### 4.1 Transmute hold, long (live from floor 60)

The slot is Plenty, so the pair is Chain Bomber + Midas for the whole hold.
The hold worker is unaffected: a suit visit takes the action lock, the
worker waits, and its next setup re-verifies the selection and slow mode on
a fresh frame, as after any workflow.

### 4.2 Transmute hold, inverted (designed, not built; floor 2 trial)

`Decision.hand` = Plenty press, so the pair is Chain Bomber + Midas. Every
visit leaves the mine, and the leave hook resumes the paused drones (4.4).
So the "hand Plenty is the only clear" property is lost until the next
floor check re-pauses them. The trial driver should therefore get the suits
right **before** a measured sweep point (one visit). With settle and
interval rules, a visit happens only on a real answer change. Q4 (suits
with paused drones) decides whether wearing the pair on paused floors buys
anything (6, C1).

### 4.3 Grainbow golden clear

- The clear fires Plenty, so the Plenty pair applies, marked urgent when
  `drones.chain_clear` is on (default). If Chain + Midas are already worn
  (memory), there is **no visit**, so the clear starts faster than in 4c.
  Otherwise the full pair change runs urgent (up to four taps; the rainbow
  stays paused while the bot is in the menu, as with 4c's one-suit swap).
  If this proves too slow in the shadow journal (more "rainbow gone after
  the menu"), fall back to an urgent **Chain-only** step (free the
  non-pair suit, equip Chain) and let Midas follow non-urgently.
- After the run: no urgent put-back. The normal rows apply with the slot
  `grainbow_mark` leaves (Veinmorpher: the Void + Elixir pair after the
  settle; otherwise leave as is). `drones.chain_restore` is retired (5.3).
  The Chain Bomber then stays worn longer than in 4c and burns fuel if it
  is fuelled (Q3, 7).
- Between clears (hunting, g4): no suit changes.

### 4.4 The leave-the-mine drone hook

A suit visit is a leave (the main-menu box and the Drones pin are inside
`LEAVE_MINE_BOXES`). The hook resumes paused drones before it, and the next
floor check re-pauses them. No change to the hook. The suit table does not
use `away`.

### 4.5 Drone pause rows

These are separate tables. The suits do not read the pause mode, the right
toggle or Cherry, and those tables do not read suits. If C1 (6) shows
that suit effects stop while the drones are paused, a guard row "right toggle
answer paused: leave as is" is the place to add it (it needs the
right-toggle **answer** as a fact).

### 4.6 Elixir is kept while the Veinmorpher runs

Owner 2026-12-12 ~22:15 reversed the earlier "Elixir is not kept": the
Veinmorpher pair is Void + Elixir, so the Elixir buffs keep running through
star chasing. The Plenty pair (Chain Bomber + Midas) still frees Elixir, so
on Plenty time its buffs stop (F13):

- The 3x Experience buff shows on Plenty time only. `bomb_policy.exp_buff_fire`
  and the prestige hold on the 3x buff are idle while the Veinmorpher is
  worn and live again once the Plenty pair is (they need no change).
- The 10x Bomb Recharge (Chaos Totem) buff likewise arrives from Elixir, so
  the `BUFF_ZONE_MODE act` trigger shows on Plenty time only.
- The Elixir star buffs (2x Star Spawn, 3x Super Star Spawn) now run through
  star chasing, which is the point of the change.
- Alternating Plenty and Veinmorpher changes **two** slots per switch
  ({chain, midas} <-> {void, elixir}, four taps): the 75 s hold and the
  120 s interval (3.3) keep that from thrashing on a mixed floor.
- Its upgrades and grade are kept while it is unequipped on Plenty time (an
  unequipped suit keeps everything).

### 4.7 Presets and future protocols

- All presets default to `stars_gold`. A preset that never fires Plenty or
  the Veinmorpher never changes suits.
- **platinize** (planned): bars from the Transmuter, veins from the
  Veinmorpher. Candidate: `transmuter_in_use` with a bars pair, to be
  chosen when that preset is designed. The condition already exists in this
  plan.
- **Elixir variants:** Elixir now rides the Veinmorpher pair. A protocol
  that wants it outside Veinmorpher time would add a row such as
  `("always", ("elixir", "starburst"))` as its last one.

---

## 5. Implementation plan (phase 4d, for a DeepSeek implementer)

Branch `arch/p4d-suit-protocol`, stacked on 4c (or on merged 3c + 4c; the
coordinator decides the base). Section 1 of ARCHITECTURE_IMPLEMENTATION_PLAN
applies: triton or dysnomia, never saturn, no device, `OBELISK_NO_DEVICE=1`,
named tests via `tools/run_tests.sh`, one concern per commit, no co-author
trailers. Start the actuator work only after the collection frames (6) are
in `tests/data/drones/`.

**Behaviour:** the owner's protocol (supersedes j) and the actuator
corrections of 2.4 rows 8-11, shadow first (5.5).

### 5.1 Files

| File | Change |
|---|---|
| `config/strategies.py` | `SUITS` (11, grid order), `SUIT_CONDITIONS`, `SUIT_PROTOCOLS`; stored field `drones.protocol` (choice, group Drones, default `stars_gold`); remove `drones.suit`, `drones.plenty_suit`, `drones.chain_restore` from `FIELDS` (still read by the migration); every preset's `drones.protocol`; `STORE_VERSION` 4 |
| `features/policy/strategy.py` | `Drones.protocol` replaces `suit` / `plenty_suit` / `chain_restore`; the flat builder; the v4 migration (5.3) |
| `features/policy/facts.py` | `plenty_in_use`, `veinmorph_in_use`, `transmuter_in_use` replace `plenty_firing`; `live(...)` gains `hand=None`; `build()` derives them; docstring |
| `features/policy/drones.py` | `suit_pair(f) -> SuitAnswer` (2.2); `_CONDITIONS` name -> predicate; an unknown condition skips its row with a reason; protocol validation (two distinct known suits) |
| `features/drone_suits.py` | `GRID` (name -> row, col); panel anchor + `ROW_OFFSET`; `read(img) -> SuitsView(equipped, locked, free, pane)` with the consistency check; `plan(view, pair)`; `apply(answer, now)` with 3.2-3.5; `on_resume()`; remove `ensure`, `unequip`, `chain_on`, `chain_off`, `replaced_suit` once no caller is left |
| `features/floors.py` | `manage_autofire`: pass `hand` (after 3c) or the hold mode (on 4c) to `facts.live`, then call `drone_suits.apply` (non-urgent). `grainbow_mark`: the urgent Plenty pair before the clear, and no urgent put-back (4.3) |
| `features/arbiter.py` | `Decision.suit` is the pair; drop `suit_replace`; journal fields (5.4) |
| the pause resume edge (find with `rg automation_paused`) | `drone_suits.on_resume()` |
| `config/registry.py` | `SUIT_SETTLE_S` (tuning, float, 75, 0-1800, `LIVE_KEYS`); `SUIT_PROTOCOL_ACTUATE` (tuning, choice off/on, default off, `LIVE_KEYS`) |
| `images/workflows/menu/permanent/drones/` | the padlock, the header digits 0/1/2, pane names (from the collection frames) |
| dashboard | "Suit protocol" in the Strategy card (generated from `FIELDS`); check with `tools/dashboard_preview.py` and `tools/dashboard_shots.mjs` |
| docs | this file's status, DECISION_INVENTORY 1.7, ARCHITECTURE_PROPOSAL 7.4, CHANGELOG, DEVELOPMENT_NOTES (grid, pitfalls), the implementation-plan status row |

### 5.2 Tests (`tests/test_policy_suits.py`, `tests/test_drone_suits.py`)

- Table: one test per guard (paused, off, guessed floor, hunting), per
  condition true and false, first row wins, neither → None, unknown
  condition skipped, invalid pair rejected; golden clear → the Plenty pair,
  urgent (and not urgent with `chain_clear` off).
- The owner's grid (2.4 rows 1-5): slot Plenty; long hold; inverted hand
  Plenty; non-vein pulse → Chain + Midas. Slot Veinmorpher; vein pulse →
  Void + Elixir. Exp, Transmuter, off, destructive → None.
- Reading, on the collection frames: the equipped set across rows 1-2,
  locked tiles, the header count, pane names, both panel heights; an
  inconsistent frame (doctored ring or header) → no tap.
- Plan: E = {midas, elixir} → T {chain, midas}: free Elixir, equip Chain
  (one swap, Midas untouched). E = {chain, midas} → T {void, elixir}:
  free Chain, equip Void, free Midas, equip Elixir (interleaved order
  asserted). One slot free: equip first. Elixir locked: only Void
  applied, a notice, Midas or Chain freed only once. Already right: no tap.
- Actuator: a failure stamps the attempt (no retry inside the interval);
  back-off after 3 failures and reset on success; equip fails after a free
  → one re-equip attempt; settle (alternating pairs never swap, a stable
  pair swaps after `SUIT_SETTLE_S`, None does not restart the clock);
  urgent skips both; paused → no navigation; `on_resume` forces a read;
  `SUIT_PROTOCOL_ACTUATE` off → journal only, no navigation.
- Grainbow: Chain + Midas already worn → no visit before or after the
  clear; otherwise the urgent pair; after the run no urgent put-back.
- Store: v3 → v4 migration cases; the field validates; the form lists it;
  `test_settings_patch_api` for the two new `LIVE_KEYS`.
- Existing: `test_policy_chain_drones` (port its suit tests; list each
  removed one in the PR), `test_strategy_store`, `test_arbiter`,
  `test_transmute_hold`, `test_autoplay` (Grainbow), `test_prestige_safety`.

### 5.3 Migration (store v3 → v4)

Once, in `_commit`:

| v3 | v4 |
|---|---|
| no suit overrides | `drones.protocol` from the preset (`stars_gold`) |
| `drones.suit == "off"` | `drones.protocol = "off"` (the owner had turned suit management off) |
| any other `drones.suit` / `plenty_suit` | `stars_gold` (the owner's protocol supersedes j), with a note on the Strategy card |
| `drones.chain_restore` | dropped, with a note (4.3) |
| `drones.chain_clear` | kept (the urgency switch) |

The old `GRAINBOW_CHAIN_SUIT*` keys stay until phase 6. A v4 store is never
reseeded.

### 5.4 Journal fields

Arbiter journal and `floors.last_trace`:

| Field | Meaning |
|---|---|
| `suit_protocol` | the protocol name |
| `suit_row` | the deciding row or guard (`plenty_in_use`, `veinmorph_in_use`, `neither`, `hunting`, ...) |
| `suit_pair` | the wanted pair or None |
| `suit_source` | why the fact held: `slot`, `hand`, `pulse` |
| `suit_4c` | 4c's `drones.suit()` answer for the same facts (reverse shadow, removed after the review) |
| `suit_action` | `none`, `remembered`, `settling`, `interval`, `backoff`, `paused`, `shadow`, `swapped`, `partial:<locked suit>`, `failed:<reason>` |
| `suit_seen` | from the last visit: equipped, locked, header free count, pane names |
| `suit_taps` | the planned tap list of the last visit |
| `suit_settle_since`, `suit_last_attempt_ts`, `suit_failures` | the clocks and back-off counter |

`tools/arbiter_journal.py --suits`: would-be visits per hour by row, time
per pair, `neither` share, and urgent visits per golden clear.

### 5.5 Rollout

1. **Collection run** (section 6), before the actuator code: the frames
   become fixtures and templates.
2. **Shadow** (`SUIT_PROTOCOL_ACTUATE=off`): `suit_pair` and the settle and
   interval clocks run and journal (`suit_action = shadow` where a visit
   would happen). 4c's suit actuation stays off (3.1). The coordinator reads
   one deep-run hour with both Plenty and Veinmorpher time, plus one
   Grainbow session if the preset hunts.
3. **Cutover** (`on`): the coordinator flips it, with Void and Elixir
   confirmed owned (A3; both are, Q8). Rollback: the switch, or
   `drones.protocol = off`.
   Cutover notes: the first swap after the flip can be up to a fresh 75 s
   hold away. The protocol's clock starts when it first sees a want (a
   restart and `resume_protocol()` set it to the current time) and nothing has
   been applied yet, so the first acting call reports `holding` until that
   hold elapses and then applies the pair. Harmless: the suits are whatever
   the interim last wore, and both tables name the same pair for the same
   bomb. Flipping back (`off`) leaves both clocks where they are: the interim
   takes over on its next pass and its own hold, long elapsed while the
   protocol acted, gates its first swap, which wears the same pair for the
   bomb in use.

---

## 6. The collection run (screenshots)

Done by the automator under the owner's pre-authorised short data-collection
hold (95dc3089): under 15 min, the bot held (no workflow running, action
lock free), on saturn only, through the automator's own session.

Rules for every step:

- Each frame is a **fresh capture** taken after the previous input
  (`/api/screenshot` or the automator's capture with a timestamp newer than
  the last tap). Save each as PNG with a name and the time, and log the
  floor, auto-fire bomb and right-toggle look of the mine frame.
- **Part A is read-only except page navigation:** the only allowed taps
  open the Drones page (the Drones pin, or the main menu then the Drones
  tile), switch the Drones page tabs (Suits, Fuel), and close back to the
  mine. **No suit tile, no fuel button, no Upgrades-tab purchase, no toggle.**
- Before each tap, verify on a fresh frame that the expected page is shown
  (the templates `drone_suits` already uses: main menu, Drones tile, Suits
  tab, slots header). On anything unexpected: no further taps except the
  close path to the mine (`ui_nav.back_to_mine`), then stop.
- Note: leaving the mine runs the leave hook only for taps through the
  bot's `core.tapper`. Record the right-toggle look before and after, so
  the coordinator sees whether the drones were resumed.

### Part A (required; read-only plus page taps)

| Id | Frame | Answers |
|---|---|---|
| A1 | The mine screen before anything, with the bomb panel as the bot left it | context: floor, auto-fire bomb, right toggle (running or paused), Drones pin present |
| A2 | The Drones page as it first opens (whatever tab it remembers) | page recognition on the current build |
| A3 | **The Suits tab** (tap the Suits tab only if A2 shows another tab), full frame | rows 1-3 positions and the `ROW_OFFSET`s; which suits are **locked** (Void owned? Elixir is); the equipped borders, also in row 2; the header "N/2"; the pane names of the equipped suits; Q6 (what is worn now) |
| A3b | The same view again about 1 s later | ring and padlock stability between frames (sprite animation) |
| A4 | **The Fuel tab** | the fuel timer and "1 fuel →" per suit, above all Chain Bomber, Midas, Void, Elixir (Q3: which are fuelled) |
| A5 | Back on the Suits tab (leave the page on Suits, as the bot's swaps do) | confirms the remembered tab |
| A6 | The mine after closing | `back_to_mine` worked; the right-toggle look after the visit |

If A3 shows the panel at the other height (F6), that is fine. If a later
frame of the run catches the other height, keep it too.

### Part B (optional; needs the coordinator's go in the hold message; suit taps that restore the start state)

What a swap looks like, for the tap and verify timing and the header digit 2:

| Id | Action and frame | Answers |
|---|---|---|
| B1 | Tap one **equipped** suit (prefer a row-2 suit, Elixir if worn). Capture frames every 0.3 s for 2 s | the unequip transition, the ring gone in row 2, the header N+1, the pane shrinks, how long it takes to show |
| B2 | If both are now free (only when A3 showed one free slot), capture | header "2/2" (digit 2), no ring anywhere: the anchor must still be found |
| B3 | Tap the **same** suit again. Frames every 0.3 s for 2 s | the equip transition; the start state restored (compare with A3) |
| B4 | Close to the mine; fresh frame | restored and back |

B never changes the final suit set: the end state must equal A3 (verified
on B3's last frame). If B3 does not restore it, retry the same tap once on
a fresh frame, then report. This is the only state change the run may make,
and it is reversed.

### Part C (optional; Q4, suits while the drones are paused)

This needs the right toggle paused, which the bot sets by itself on floors
below 55 (no tap of ours). The leave hook resumes the drones when the bot
leaves the mine, so a Stats page read always sees running drones. Proposed
observation without taps: on a floor below 55 with drones paused and then
running (the bot's own switch on a floor change), record the
collected-resources panel for 5 min each (`temp/resource_panel.csv`,
already logged) and count stars caught (`[STARS]` lines). This only
indicates; it does not prove. **Default until answered: suits follow the
bomb decision regardless of the drone pause** (the owner's rule, literal).

---

## 7. Open questions and defaults

| Q | Question | Default until answered | Answered by |
|---|---|---|---|
| Q1 | Suits grid rows 2+ positions, header and pane, what a swap looks like | **answered 2026-12-12 (collection A3, A3b; the interim swaps from 20:14):** the grid is anchored on the panel's top border (BGR 98, 97, 127 under a black band) at y 387 / 385 / 185; row 1 top = border + 11; rows 107 px apart; tile centres x = 114 + 168 * column, every row. Equipped = white ring >= 300 px, padlock (orange) >= 300 px, "Capped!" text >= 200 px, stable between frames. A swap frees one slot and fills one; the ring and the header change within about 1.2 s. **Not read: the header digits and the pane names**; `grid_problem` (at most 2 rings, slots full exactly when every owned unequipped tile shows "Capped!") replaces the header, and it never taps an inconsistent grid | done |
| Q3 | Is the Chain Bomber (and Midas, Void, Elixir) fuelled? Under `stars_gold` Chain is worn for all Plenty time and after golden clears, and burns fuel while worn | **the bot never fuels or defuels** (no fuel button exists in code); fuel burns as the game does. The journal records time per pair, so the coordinator can estimate the burn. Marked: owner to confirm whether Chain fuel should be saved for golden clears | owner; A4 shows the timers |
| Q4 | Do suit effects work while the drones are paused? | suits follow the bomb regardless (4.5) | collection C (indicative), owner |
| Q5 | 3x Exp buff | live now: Elixir is worn while the Veinmorpher runs, so the 3x Exp buff can fire on star-chasing time. Exp in the slot is "neither", so the suits are left as they are (no visit during the buff) | by design |
| Q6 | Which suits are worn now? | **answered 2026-12-12 20:07:** Starburst (fuel 24:39) + Elixir (59:16). After the first interim swap at 20:14:22: Chain Bomber + Midas for Plenty | done |
| Q7 | Why these pairs | answered: super stars and gold (owner) | done |
| Q8 | Is Void owned? (not on 12-10; Elixir already is) | **answered 2026-12-12: Void is owned** (unlocked in row 2); Angler, Prism and Minotaur are locked. A locked target is still skipped with a notice (3.5) | done |
| Q9 | Order inside a pair when only one slot can change | the listed order (Chain before Midas, Void before Elixir) | owner, if it matters |
| Q10 | Golden clear: is a full four-tap urgent pair change too slow? | urgent full pair; fallback Chain-only urgent (4.3) if the shadow journal shows lost rainbows | shadow journal |

Q2 of the first version (put Elixir back) is withdrawn: the Veinmorpher
pair keeps Elixir itself and the Plenty pair frees it, so no put-back row is
needed.

---

## 8. Implementation (phase 4d, `arch/p4d-suit-protocol`)

Shadow by default, and the live interim stays the only actuator: the Tuning
setting `SUIT_PROTOCOL_ACTUATE` (off) keeps the Drones menu closed while the
decision is journaled, and the interim pair switcher (`SUIT_SWITCH`, on
saturn-autoplay since `6108d3e` / `79ae57f`) keeps switching. The two are
mutually exclusive and never act on the same call:

| `SUIT_PROTOCOL_ACTUATE` | who acts | what the other does |
|---|---|---|
| off | the interim (`manage_pair` + `queue_when_due`, if `SUIT_SWITCH` is on) | `settle` returns `status="shadow"`, opens no menu, logs the decision once per change |
| on | `settle` | every caller skips `manage_pair`; the interim's clock is left alone |

Each actuator keeps its own clock (`_pair` for the interim, `_state` for the
protocol), so a shadowed decision never resets the live hold and a cutover
starts the protocol's own hold from scratch. `SUIT_SWITCH` stays a live
Floors setting (default off). `SUIT_SWAP_MIN_INTERVAL_S`, the 4c `ensure()`
interval, is retired (hidden, kept in the file until phase 6);
`GRAINBOW_CHAIN_SUIT` / `GRAINBOW_CHAIN_SUIT_RESTORE` stay retired and only
feed the migration.

Where it is, against section 5.1:

| Piece | File |
|---|---|
| the protocol table | `config/strategies.py`: `SUIT_PROTOCOLS`, `suit_rows()`, the `drones.protocol` field, store version 4 |
| the decision | `features/policy/drones.suit(f) -> (want, urgent, why)`, facts `veinmorph_in_use` / `transmuter_in_use` in `features/policy/facts.py` |
| the actuator | `features/drone_suits.settle()` (75 s hold, 120 s between attempts, 30 min back-off, urgent for a golden clear), the whole-grid reader |
| the live interim | `features/drone_suits.manage_pair()` / `queue_when_due()` / `switch_enabled()` (restored from `79ae57f`); its `due_at()` is `pair_due_at()` here so both clocks have names of their own |
| call sites | `features/floors.manage_autofire` (floor check) and `features/floors.grainbow_mark` (golden clear, urgent, `blocked="prestige"`); `features/workflows._step_exp_autofire` (the immediate flow, exclusive with the interim) |
| the arbiter | `Decision.suit` is the pair, `suit_urgent` the golden-clear flag, `suit_replace` dropped |
| journal | `suit_table` (pair or None), `suit_urgent`, `suit_because`, `suit_actuate` (protocol allowed to act), `suit_status` (`shadow` while not), and the comparison pair `suit_interim` with `suit_switch` (the interim's pair for the bomb in the slot, and whether its switch is on) |
| store v4 | `config.strategies.map_retired_suit_rows` on the read: `drones.suit` "off" -> protocol "off", any suit -> stars_gold; `plenty_suit` / `chain_restore` dropped with a warning |

Differences from the design, all deliberate:

1. **The header digits and the pane names are not read** (Q1): the
   padlock/"Capped!" accounting answers the same question (are both slots
   full, and which owned tiles are free) on every frame already captured,
   and a locked tile is skipped by name, so the header text would only add a
   digit-template dependency.
2. **Guard 3 (guessed floor) is built**: `facts.live` now keeps a guessed
   floor's number with `floor_exact` False (as `build()` always did), so the
   table can tell a guess from an unknown floor. Every table checks
   `floor_exact` before using `floor`; an unknown floor (the workflow step,
   which knows the bomb without reading the floor) still answers.
3. **`plenty_in_use` is the slot read plus the farm pulse**, as in 4c: the
   hand-fire fact (`Decision.hand`) arrives with the inverted hold
   (section 11.4 of the implementation plan), which is design only.
4. **The immediate flow (owner):** `_step_exp_autofire` calls `settle` right
   after the bomb check, in the same step. No timer and no `floor_manager`
   queue (the interim's `queue_when_due` is gone); the hold, the interval and
   the back-off live in the actuator, and the floor check continues the clock
   on its next pass.
5. **No put-back row:** after a golden clear nothing is unequipped. The
   Plenty pair stays (Plenty was the clear bomb) and the next floor check
   settles the pair for the bomb then in use once the interval allows.
6. **`chain_clear` is the urgency switch** (it no longer means "put a suit
   back"); `drones.protocol` "off" has no rows at all, the golden clear
   included.
7. **`blocked` beats `urgent`**: a golden clear during a prestige run does
   not open the Drones menu, and an exception inside a visit is stamped as a
   failed attempt (the back-off is the fix), so neither can leave the
   actuator without a clock.
8. **An urgent call skips a pair that is on record** (`done == want` within
   `RECHECK_S`): the golden clear normally finds the Plenty pair already
   worn, and a needless menu visit before a time-critical clear is worse
   than trusting the record. A pair that is not on record is still visited
   urgently (no hold, no interval). `resume_protocol()` (owner pause ->
   running, called from `bot_app`'s resume command and so also from the
   auto-resume) clears `done`/`done_ts` and restarts `since`, so a manual
   suit change during a pause is re-read; the interim's clock is left alone.
   A caller stops its pass when a failed visit reports it did not get back
   to the mine: the panel and auto-fire taps below would land on the menu.
9. **The interim runs first in `_step_exp_autofire`**: the live switch must
   not depend on the shadow. The step switches (`manage_pair`) and then makes
   the protocol's decision in its own `try`, so a surprise in the strategy or
   the facts costs the journal line (`protocol shadow error ...`) and never
   the live swap (Sonnet on PR #13).
10. **Every grid read after a tap settles** (live `1364c36`, merged here):
   the game redraws the Suits grid for a moment after a tap, and a read taken
   in that window failed (`Suits grid not read`, `slots full but not capped`)
   or saw a suit still on its old tile. `_fresh_grid(screen, sleep)` now
   re-reads every 0.3 s for up to `SETTLE_S` (1.5 s) while the grid does not
   read consistently, so no single frame after a tap decides anything. Both
   actuators share the one reader (`_toggle` and `_apply_pair` pass their
   `sleep` down), so the interim and the protocol see the same frames, and a
   frame that never settles is kept under `temp/suits_fail/` (last 8) for the
   next collection run.
11. **The padlock read is trusted only while equipping** (live `0a29c50`,
   merged here): a worn suit is owned, so a locked read on it is a misread
   (live 2026-12-13 02:17: a worn Midas read as locked). `_toggle` taps a worn
   suit anyway and keeps the frame, and `_apply_pair` counts a wanted suit
   that is worn and reads locked as owned, so the pair visit does not free its
   slot; a locked suit that is not worn is still skipped as not owned.

### Owner toggle "Suit switching" (2026-12-13)

The strategy field `drones.switching` (bool, on in every preset) turns all suit changes off
without losing the protocol choice: the suit policy answers "suit switching off" first, and the
interim pair switcher (`SUIT_SWITCH`) also requires it. Asked for when the drone fuel ran out.
