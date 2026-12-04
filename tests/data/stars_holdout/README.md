# Star detector holdout (frozen: never tune on this set)

Frozen: never tune on this set. It scores `catcher.STAR` after the 64-set
tuning set in `tests/data/stars` was used up. Changing a spec value to fix a
miss here turns it back into a tuning set; if you must, collect a new holdout.

- 77 sets (22 with 23 stars, 55 negatives), same crop/mask format as
  `tests/data/stars` (see `tools/eval_catcher.py`; run with
  `--data tests/data/stars_holdout`).
- Sources, all newer than 2026-12-05 02:15: bot near-miss and `super_` /
  `rainbow_` / `rainbowfloor_` / `eventflake_` captures from
  `temp/catch_debug`, and `star_scr` frame triples (about 0.45 s apart) from
  `temp/incidents/*/frames` (names `inc_<incident>_<frame no>`).
- Labelled by eye. For sets the spec hits, the star position was verified by
  eye and seeded from the detector's own hit, so recall on those is not
  independent of the detector; the misses were labelled by eye alone.
- Negatives: lootbug, Founders crates (also falling), Free bomb and Bombs
  recharged notices, menus and popups, the event Fight screen with gold event
  objects, flower mobs, cloud ore lattices, rainbow bursts. Static stills
  (`temp/lootbug_scr.png` etc.) were not used: those objects move. No freebie
  bug sequence was found.
- Not exhaustive: sets with no detector candidate were sampled, not all
  viewed, so a missed pale star can hide among the negatives. Two ambiguous
  sets (a star vanishing in frame 2, a star bursting into sparkles) were left
  out.
- HUD strips (`*_hud_<i>.png`, full colour) are stored beside the masked
  crops so `catcher.burst_on_mine` (the screen-change guard) runs in the
  eval.
- Known results of the current spec (pinned in `tests/test_star_holdout.py`):
  recall 18/23, precision 18/19. The one false hit is
  `inc_20261205_000032_0038` (lands on the sparkle trail, 76 px from the
  star). `inc_20261205_005113_0077` (screen changes mid-triple) was a second
  false hit until the guard discarded it.
