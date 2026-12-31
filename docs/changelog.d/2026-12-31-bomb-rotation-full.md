### Bomb rotation starts at 7,000 charges (runtime, young-impala)

- Owner 2026-12-31: "Have the bomb rotation trigger whenever one of the 4 main economy bombs it
  fires reaches 7k. Mine watcher, per 30s." Until then only the 600 s timer (and a Founders claim)
  started it.
- Change: the watcher `bomb_rotation_full` (`features/bomb_rotation.py`, every 30 s on a mine frame)
  reads Battery, Gem, Cherry and D20 from the frame loop's frame and hits at 7,000 or more. It is a
  second trigger of `bomb_basic_rotation_all`; the 600 s timer stays. Taking these four as the
  "main economy bombs" is a reading of the request: they are the ones `bomb_gem_chain` always fires.
- Limits: the counts show only while the bomb panel is open; with it closed the timer is the only
  trigger. The Battery refills the others during a pass, so a count can still be over 7,000
  afterwards, and the next look then starts another pass.
- Verified: unit tests, and the reader on 12 live frames (read-only): all four counts read on the 10
  with the panel open, about 3 ms a look; no hit on the 2 with it closed. Not yet seen: a live hit
  that starts the rotation.
