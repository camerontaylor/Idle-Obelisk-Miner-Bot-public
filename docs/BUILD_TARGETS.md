# Build Targets

The list of upgrades the bot collects for and buys, first = most important.
Change it in the dashboard (**Targets**), in the file
`config/build_targets.json`, or through `/api/targets`. A change in the
dashboard or through the API is acted on at once, one in the file within a
minute; no restart or reload.

```json
{
  "targets": [
    {"upgrade": "super_star_10x_chance", "level": 20},
    {"upgrade": "triple_contract_chance", "level": 17, "level_this_prestige": 20},
    {"upgrade": "workshop_w3_bomb_damage", "level": 32, "take_turns": 5},
    {"upgrade": "workshop_w3_morph_chance", "level": 37, "take_turns": 5},
    {"upgrade": "platinize_statues", "level": 9, "mode": "collect_only"}
  ]
}
```

- **Reorder**: move the line. **Pause one**: `"enabled": false`.
- **Bought it by hand**: *Mark as done* in the target's options (or
  `{"done": true}`, see the API). The bot counts the target's level as reached,
  so it stops collecting for it, lets go of the prestige and the next target
  farms. Nothing else finishes a target: switching it off keeps the level
  unreached, and a target another one waits for would go on blocking it.
- **Raise a goal**: change `level`. One line per upgrade, whatever its level.
- A file with a mistake is not used: the last good list stays active, and the
  mistake is named on the Targets view, in the log and in `GET /api/targets`
  (`error`). The dashboard refuses changes until it is fixed.

## Fields

Only `upgrade` is required; leave out what should stay at its default.

| Field | Default | Meaning |
| --- | --- | --- |
| `upgrade` | | Which upgrade: an id from `game/upgrade_catalog.py` (also listed by `GET /api/targets`, `catalog`). |
| `enabled` | `true` | Off: skipped, but kept in the list. |
| `level` | the highest | The level to reach. |
| `mode` | `collect_and_buy` | `collect_only`: farm what is missing, never buy. `buy_only`: farm nothing, buy once everything is there. |
| `every_prestige` | `true` | Per-prestige upgrades: `false` = this run only; the prestige then sets `enabled` to `false`. |
| `level_this_prestige` | | Per-prestige upgrades: another level for this run; the prestige removes it. |
| `take_turns` | | Buy this many levels, then let the neighbours that also take turns go first. |
| `note` | | Free text, for example why. |
| `bombs_to_start` | 1700, 0 without bars | Plenty + Transmuter charges to have before farming starts. |
| `start_at_floor` | per upgrade | Start only once this run has reached the floor. |
| `farm_floor` | the best one | Farm the bars on this floor, while one of the missing bars drops there (or the ore map knows none of them); else the best one. |
| `skip_if_floor_locked` | `false` | The farm floor is not reached yet: `false` keeps climbing with prestige held, `true` lets the next target go first. |
| `when_done` | | Live settings to change once the level is reached: `{"stars": {"STAR_PRIORITY": ["deepest"]}}`. |
| `ore` | | Only `mine_ore_challenge`: the ore the challenge counts. |

## Permanent and per-prestige upgrades

- **Permanent** (Workshop, Construct, Stargazing): bought once per level. A
  reached target stays under *Done*; raise its level to continue.
- **Per prestige** (the Upgrades page): the levels are lost on every prestige,
  so the target starts again in the next run, up to the same `level`.
  `level_this_prestige` goes further or less far for one run, and
  `every_prestige: false` does it for one run only. The API shows the level the
  previous run reached (`last_run_level`). *Mark as done* lasts for this run:
  the next one reads the levels from the game again.

## How the list is worked through

1. One target farms at a time: the first that is not finished. It holds the
   prestige (bars are lost on prestige) until it is bought.
2. A target that only waits does not hold up the next ones. With only gems
   short, or with `collect_only` and everything collected, it lets go and only
   looks again every 5 minutes. Bars collected by then are still lost on a
   prestige; veins and gems are kept. A manual run of `target_upgrade` ends
   every wait; switching a target on ends its own.
3. A later target never buys with what an earlier one still needs. An earlier
   `collect_only` target keeps its bars and veins that way, but not gems or
   gold.
4. The target being farmed keeps its place until it is done, unless you put
   another one in front of it, switch it off or set it to `buy_only`.
5. `platinize_statues` waits until all 9 `gild_statues` are done. The vein
   research from Roman on waits the same way: an unlock for the zone before it,
   a spawn rate for its own zone and for the rate before it. `build_w3_statues`
   waits for the World 3 monument and all 9 platinized statues.

A purchase that ends a target or its turn is followed by another pass in the same
run, so the next target takes the floor at once and a Deep Delve cannot slip in. After
a reorder the armed target keeps the floor until the mine shows, because the next
one can only start there.

Moves are made when they are needed, not on the next timer (owner 2026-12-27).
A pass only states the floor it wants (`state.target_floor`); the floor
actuator in `floor_manager` moves the miner, because a star buff or a Deep
Delve can outrank the target. Three events queue the next step as an urgent run:

| Event | Queues |
| --- | --- |
| A pass changes the wanted floor, or gives it up | `floor_manager` |
| The list changes in the dashboard or through the API | `target_upgrade` |
| The star buff ends (watcher `star_buff_over`), parked or not | `target_upgrade` |
| The bot started, no wanted star buff runs and no target floor was saved (watcher `start_targets`) | `target_upgrade`, then the first `floor_manager` |

An urgent run still waits for the action in progress and for a pause, and does
not start a workflow whose Auto switch is off. The timers (60 s and 30 s) stay
as the fallback, for example after a move that failed.

Short veins are farmed on a floor of the vein zone that has a star now (owner
2027-01-02), else on the zone's farm floor (its last floor; Volcano 70). The
farm floor must be reached first. With several stars `STAR_PRIORITY` decides, then the deepest; a
maxed star counts only when no other is left, and "Skip floors that slow bombs"
applies. The signs are read again every 10 min while veins are farmed, and right
after the star on the farmed floor moves. Bars are farmed on their own best floor.

The whole thing is the workflow **Build Targets** (`target_upgrade`);
its Auto switch, or `activities.target_farm` in the strategy, turns it off.

### When a page is opened

Progress is judged from data: the level from the stats export or the last page
read (the higher one), the balances from the Currencies panel and the mine HUD,
the costs from the last visit. The page opens when every cost is covered, when
something is unknown, and at least every 30 minutes for the armed target. The
armed target looks at its costs every 5 minutes, and at the next tick (60 s) once
the balance of the one it farms covers its amount, so it moves on to the next
missing cost (the last one in the row's list first). After a page visit the
Currencies tabs of costs without a balance are read, e.g. after a restart. A visit
to the Upgrades page buys every level the stock covers (at most 10) and keeps the
next level's costs. It looks for the row where the list stands and where it last
was before it scans from the top.

## API

Every change answers with the new list, or `{"ok": false, "error": ...}` and
changes nothing. `null` puts a field back to its default.

```bash
B=http://127.0.0.1:6001/api/targets; J='Content-Type: application/json'
curl -s $B                                                              # list, progress, catalog
curl -s -X PATCH  $B/triple_contract_chance -H "$J" -d '{"level": 15}'
curl -s -X POST   $B       -H "$J" -d '{"upgrade": "omega_crit", "level": 9, "position": 0}'   # "current_level": n sets what the bot counts
curl -s -X POST   $B/order -H "$J" -d '{"order": ["...every id, once..."]}'
curl -s -X DELETE $B/omega_crit -H "$J" -d '{}'
curl -s -X PUT    $B/gild_statues/progress -H "$J" -d '{"level": 9}'    # correct what the bot counts
curl -s -X PUT    $B/gild_statues/progress -H "$J" -d '{"done": true}'  # bought by hand: finished
curl -s -X PUT    $B/unlock_warfront_veins/progress -H "$J" -d '{"needs": [250.5e6, 5.5e15, 5.5e15]}'  # amounts the page read cannot give
```

In the answer, `status` is `active`, `waiting`, `queued`, `collected`, `done`
or `off`, and `costs` holds `have` / `need` of the next level (`null` = not
read yet). When `have` is `null` because a purchase, a prestige or a failed
scan made the reading unreliable, `last` and `age_s` give that reading and its age in
seconds; they are for display, no decision uses them. `icon` names a file in `web/static/images/game/`. The game draws a long amount into the percentage after it
("5.500e15" and "(0.89%)" share a digit), and the page read then leaves that cost
empty: give it with `needs`, in the order of the row's costs. A given amount fills
only what the read leaves empty and goes with the purchase; `null` leaves one
cost to the reader, `[]` takes them back.

## Adding an upgrade the catalog does not know

This one needs a code change:

1. Take a screenshot of the row. Workshop, Construct or Stargazing: cut the
   unchanging part of the row's label to
   `images/workflows/targets/<name>_tpl.png` and check that it scores >= 0.85
   on its row and well below on the others. Upgrades page: add the icon crop to
   `images/workflows/menu/this_prestige/upgrades/rows/` and the cap to
   `upgrade_rows.KNOWN_CAPS`.
2. Add an entry to `game/upgrade_catalog.py`: page, costs in the order of the
   row's cost boxes (`"Tin"`, `"Volcano veins"`, `"gems"`), highest level; a
   `{level: costs}` table when they change with the level.
   `needs` lists the upgrades that must be bought before the row shows; a
   `{level: needs}` table when only some levels need them (`upgrade_telescope`:
   the vein research of the zone the level costs).
3. Run `tools/run_tests.sh tests.test_build_targets`; it checks every entry.

A Construct Research row that has not been seen yet can get its label from
`tools/compose_research_labels.py`, which puts it together from the letters of
known titles. Replace it by a real crop once the row has been seen.

## Where things are

| | |
| --- | --- |
| `game/upgrade_catalog.py` | What can be bought: facts only |
| `config/build_targets.py` | The list: fields, validation, file, changes |
| `features/target_queue.py` | Order, turns, who waits for whom, `/api/targets` data |
| `features/targets.py` | The work in game: hold, farm, read the page, buy |
| `web/targets_api.py`, `web/static/js/dashboard-targets-store.js`, `dashboard-targets-view.js` | API and Targets view |
| `temp/targets.json` | Progress: a level per upgrade id. `targets.before_upgrade_ids.json` beside it is the file as it was before 2026-12-23 |

Costs and research per upgrade: [UPGRADE_TARGETS.md](UPGRADE_TARGETS.md),
[OBELISK_PLAN.md](OBELISK_PLAN.md).
