### A game message over the buff column no longer ends the star park (fix/buff-column-covered)

**Problem.** Found while checking PR #357 live. At 02:36:04 and 02:52:55 a "You
found a Dino Pet Polychrome Shard!" and a "Dino Level" box slid over the buff
column. The mine HUD stays visible behind them, so the hidden Super Star icon
(1:06 and 3:02 left) was read as the end of the buff and the bot went to its
target floor for 7 and 14 seconds.

**Change.** `features/floor_buffs.py` `column_covered(img)` finds such a box by
its fill colour in a strip right of the column. While it is there a missing icon
is no look: `buff_zone.Edge`, `star_buff_end_detect` and `note_buffs` ignore it,
for every buff of the column (Bomb Recharge too, whose false return could fire a
Chaos Totem). An icon that does show still counts. Covered for over 60 s is
handled as any other gap in frames.

**Verified.** 2,628 saved mine frames: score 0.3 or more only with a message or a
buy menu over the column, below 0.2 otherwise. New tests replay the two real
frames between frames with the buff.
