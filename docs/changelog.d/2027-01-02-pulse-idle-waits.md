### The Transmuter pulse no longer stands still for 10 to 20 s on a visible mine (fix/pulse-idle-waits)

Owner 2027-01-02: "Game wasn't firing transmute pulse for an extended period while I watched."

**Problem.** 01:49:04 to 01:54:04 had 19 Fire taps. About half of it was the Digsite (the mine was not
on the screen). The rest included two waits with the mine visible and no workflow running
(`temp/resource_panel.csv`, status `waiting` or `blocked`, all evening):

- About 20 s, `waiting` (01:52:40 to 01:53:01): the setup (select the Transmuter, slow mode) lost the race for
  the action lock to a starting workflow. It had tapped nothing, but still cost the 20 s of
  `SETUP_RETRY_S`. A setup that worked cost them too when a workflow set Fire All again right after it.
- About 10 s, `blocked` (01:54:40, 01:55:24): the setup holds the lock for about 1.5 s. A workflow that
  started then was postponed for `WORKFLOWS_BUSY_RETRY_S` (10 s), and the pulse gave way to it all
  that time although the lock was free.

**Change** (`features/transmute_hold.py`). After a setup that sent nothing there is no wait, after one that
worked 2 s (`SETUP_AGAIN_S`), after one that failed 20 s as before. Releasing the lock, the worker calls
the workflows it held up (`workflows.retry_waiting_now`).

**Verified.** Tests `test_transmute_hold`, `test_pulse_react`, `test_triggers`.
**Not verified.** The gain in pulse time in the game.

**Open.** After a restart the pulse starts only with the first timed `floor_manager` run, 35 to 45 s later
(10 restarts in the logs; one took 220 s). Not changed: that run is also the first floor claim.
