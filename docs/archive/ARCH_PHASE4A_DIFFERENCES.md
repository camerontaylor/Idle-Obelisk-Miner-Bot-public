# Phase 4a: the activity claim against real journal data

> **Archived 2026-12-31** ([README.md](README.md)): Difference review of phase 4a (the activity claim against journal data). This file is history and is no longer kept current.

The difference review of phase 4a
([implementation plan](ARCHITECTURE_IMPLEMENTATION_PLAN.md), section 7): the
shadow activity claim replayed on read-only copies of saturn's arbiter journal,
every claim-vs-legacy-owner difference classified as expected, a claim bug, or
a legacy behaviour nobody decided. The owner's sign-off list is section 6.

## 1. The data and the method

Two journal copies, both read-only:

| Copy | Records | Covers |
|------|---------|--------|
| `~/obelisk-journal/2026-12-12/` (`decisions.jsonl`, `.1`, `.2`) | 1092 exp checks | 2026-12-11 21:44:45 to 2026-12-12 09:09:07 |
| `~/obelisk-journal/2026-12-12b/` (`decisions.jsonl`, `.1`, `.2`) | 1328 exp checks | 2026-12-11 21:44:45 to 2026-12-12 11:47:20; a superset that repeats the early window |

Command (on a development host, read-only, no bot, no ADB):

```text
python tools/strategy_replay.py \
  ~/obelisk-journal/2026-12-12/decisions.jsonl \
  ~/obelisk-journal/2026-12-12/decisions.jsonl.1 \
  ~/obelisk-journal/2026-12-12/decisions.jsonl.2 --examples 25 --json
```

The second copy is the same command against `2026-12-12b`; it is the longer
capture and the source for the totals below. The first copy is reported to show
the result is stable between captures.

For every exp record the replay rebuilds the beliefs and strategy, recomputes
the activity claim with the claim memory the record used (or the one carried
from the previous record when the journal omits an unchanged one), and
compares the winning claim's mapped owner with the record's `legacy_owner`
(`arbiter.legacy_owner()` from the legacy floor-guard text). Paused
checks are excluded; a prestige claim is not comparable (a
prestige run has no floor-manager guard) and is excluded.

The journal predates the phase 4a deploy: it has no recorded `claim`,
`claims` or `claim_error`, so only the recomputed claim against the legacy
owner is available. Recorded-vs-recomputed agreement is therefore **not
measured** here.

## 2. What the replay had to fix first (journal shape)

| # | Gap | Replay fix |
|---|-----|------------|
| R1 | Pre-4a `strategy.activities` has only the workflow activities (`target_farm`, `rainbow`, `delve`), not the floor activities | Fill `star_park`, `star_follow`, `vein_spend`, `hold` from the recorded `floor_mode` (`FLOOR_MODE_ACTIVITIES`), the way phase 4a derives them |
| R2 | An old strategy may have an explicitly empty `bombs.park` | Fill only an absent key, never a recorded empty order/park |
| R3 | An omitted `claim_memory` means unchanged, not empty | Carry the previous record's memory forward |
| R4 | `prestige` and `hold` have no `legacy_owner()` name | Prestige is excluded; `hold` maps to `floor_auto` (the guard's answer) |

Without R1 the replay answered `climb` almost everywhere and reported 724/808
false owner differences; it is the 4a analogue of phase 3b's R1.

## 3. The result

| Copy | Replayed | Compared | Claim owner = legacy | Disagree | Claim evaluation errors |
|------|----------|----------|----------------------|----------|-------------------------|
| `2026-12-12` | 955 | 955 | 615 (64.4%) | 340 | 0 |
| `2026-12-12b` | 1191 | 1190 | 790 (66.4%) | 400 | 0 |

Skipped in both: 125 checks before the strategy store loaded (2026-12-11
21:44:45 to 22:56:12) and 12 forced-hold-floor trial checks. One check in
`2026-12-12b` is paused and excluded from the owner comparison.

## 4. Disagreement groups

Counts are from `2026-12-12b` (the superset); the early groups appear once.

| # | Claim | Legacy owner | Count | First to last | Class |
|---|-------|--------------|-------|---------------|-------|
| 1 | `climb` (free) | `star` | 322 | 2026-12-11 22:57:16 to 2026-12-12 05:01:31 | A |
| 2 | `delve` (the contract floor) | `star` | 59 | 2026-12-12 05:44:25 to 11:29:35 | A |
| 3 | `delve` (the contract floor) | `floor_auto` | 15 | 2026-12-12 05:44:56 to 11:39:03 | A |
| 4 | `target_farm` (the farm floor) | `contract` | 4 | 2026-12-12 06:56:04 to 10:01:45 | C |

### A: expected (journal shape or the 4b cutover)

1. **`climb` vs `star` (322).** All in the early window, when the recorded
   strategy still carried only the workflow activities and its config had no
   `vein_excess` latch. After R1 the replay derives `star_follow`, but a
   `veinmorph` record with an unread Veinmorpher count cannot recover the live
   latch, so the claim answers `climb` while the live star floor held. This is
   a journal-shape gap, not a claim rule: the branch that wrote these records
   predates phase 4a's `config_belief`.
2. **`delve` vs `star` (59) and `floor_auto` (15).** A contract hold is live
   (`delve_live`, resources in excess) while the star floor flag is still set
   from an earlier park, or floor Auto is still on. The claim says delve; the
   legacy guard reads the stale star/floor-Auto view. Phase 4b's actuator
   clears those views when it applies the claim, so this is the intended
   cutover difference. Example 05:44:25: floor 59, parked 59, `star` flag
   true, `delve_live` true, resources excess.

### B: claim bugs

None. The claim table reproduced every rule the owner set in this window; the
remaining differences are the two groups above.

### C: nobody decided (owner sign-off, section 6)

1. **`target_farm` vs `contract` (4) - decided 2026-12-12.** Example
   06:56:04: floor 62, target "Unlock Jungle Zone Veins" armed and asking for
   floor 62, while the legacy floor guard still says "holding the contract
   floor (3s left)". The owner's answer: a 45 s contract hold is short, so it
   runs out rather than being cut. While a higher claim (`target_farm`,
   `star_park`, `vein_spend`) waits, `delve` does not start the NEXT hold;
   the waiting claim takes the floor when the current one expires. Implemented
   in `activities.claims` (active hold promoted below `prestige` only) and
   `activities.delve` (no new hold while a higher claim waits). Tests:
   `test_policy_activities.ContractHoldPrecedenceTest`.

## 5. Coverage (INCOMPLETE)

The claims that fired in `2026-12-12b`: `climb` (327), `star_follow` (408),
`target_farm` (341), `delve` (115). The first copy shows the same shape:
`climb` (327), `star_follow` (384), `target_farm` (226), `delve` (18).

Never fired, so **INCOMPLETE** here: `prestige`, `rainbow`, `star_park`,
`vein_spend`, `hold`. Reasons: no prestige run exists (the owner's upgrade
tasks come first; never induce one); no drone-paused rainbow floor and no
star buff in these exp checks; the Veinmorpher excess latch was not recorded
in the old config; DEEP_HOLD_FLOOR is 0 and no prestiging climb hold exists.
Their unit tests are the only evidence. The star floors are remembered from
the last panel look (`exact=False`), so a `star_follow` claim can rest on a
stale list.

## 6. Owner sign-off

- C1: **answered 2026-12-12.** A 45 s contract hold runs out rather than
  being cut by a `target_farm` claim, and `delve` starts no next hold while a
  higher claim waits (section 4, first item; `ContractHoldPrecedenceTest`).
