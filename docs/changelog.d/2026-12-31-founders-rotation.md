### Founders bomb in the bomb rotation from 30,000 charges (runtime, fix/founders-rotation)

- Owner 2026-12-31: "The bomb rotation was supposed to include the founder bomb if it has 30k
  charges. Either fix that so it works or implement it if it is missing." It was missing: no
  Founders step existed, and the notes of 2026-12-04 said never to Fire All it.
- Second problem: the count was unreadable. The coin of the Founders tile covers the top row of the
  digits and joins two of them, so `read_int` gave None on practically every frame.
- Change: `bomb_rotation_fire` ends with Founders (select, verify the selection, Fire All) from
  30,000 charges, a count of its own and not `stocks.excess`. It is last, so Battery still takes the
  free Cherry charges. `core/digit_reader.read_int_cut_top` compares the digits without their top
  row and refuses a digit that does not win by 0.02 (a 3 and a 5 can be 0.01 apart);
  `workflows._slot_count` uses it for Founders. The count is also recorded as `bombs.founders`.
  `founders` is allowed in `bomb_count_gt` (validation, workflow editor).
- Verified: 7344 saved Founders tiles, 97% read, 80 sampled labels checked by eye, all right; 77 of
  77 counts of the other bombs read the same with both readers. The refused ones seen are green
  counts (free Cherry charges pending) with a 5; the next pass tries again.
