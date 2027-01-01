### The star park no longer ends when the buff column grows (fix/buff-column-bottom)

**Problem.** Owner 2027-01-02: the bot left the star floor for the target ore
during the Super Star buff. The activity order was right (stars first); the buff
was read as over. The left buff column has one row per buff, and the icon search
ended at y 1000. With 10 rows the Super Star icon is at y 974-1003, so each Bomb
Recharge buff pushed it out of the search area: `star_buff_over` came one second
after "Bomb Recharge buff appeared" (01:43:59, 01:45:17, 01:46:44, 01:48:27).

**Change.** One bound, `config/screens.py` `BUFF_COLUMN_BOTTOM` = 1180 (about 14
rows), replaces the copies of 1000 in `features/floor_buffs.py` (spawn, Super
Star, 3x Experience, Starburst), `features/buff_zone.py` (Bomb Recharge, the
column capture) and `features/catcher.py` (`STAR_EXCLUDE`: no star tap on the
lower buff rows either).

**Verified.** Live frames: Super Star scores 0.90-0.94 at y 974. 3,229 saved full
frames: no false match between y 1040 and 1180 (best 0.72, Starburst, threshold
0.8). New tests: a real 12-row column (`tests/data/hud/buff_column_12_rows.png`)
and every icon in rows 1 to 14.
