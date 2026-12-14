"""Measure the shortest gRPC press the game registers and the shortest gap
it needs between two touches, by selecting bomb slots in the bomb panel.

Owner 2026-12-14: "Test both how long the press must be and how long the
gap between must be. For example by selecting through bombs in a cycle and
seeing whether all selections occur." Background: over gRPC the game
dropped a touch sent right after another (Craft All misses, PR #43), so
INPUT_MIN_GAP_MS paced every gRPC touch 120 ms after the last lift; that
value was a guess. The 100 ms minimum press was measured over adb only.
(Since 2026-12-14, after this probe and frame_stream_probe: the default press
and gap are 40 ms; the minimum press is 100 ms over adb and 20 ms over gRPC.)

Selecting a slot fires nothing and does not change the auto-fire slot
(docs/AUTOPLAY.md, bomb panel), but it does change what Fire fires, so the
original selection is restored and verified at the end. Each trial is read
from the end state, which does not depend on the game's frame rate:

  press  from a verified selection X, one tap on Y held P ms; Y selected
         after SETTLE_S = the press registered.
  gap    from X, tap Y, wait G ms after its lift, tap Z. The end state only
         proves: Z = the second registered (second_ok), Y = the first did and
         the second did not (second_dropped), X = neither changed anything
         (neither). Both touches use the phase's press (default: 1.5x the
         press phase's minimum, >= 33 ms, else 100 ms; --press-ms overrides)
         and every trial starts >= SETTLE_S after the probe's last lift.
  cycle  tap through the slots back to back at one press/gap while a second
         gRPC channel records frames; reports the observed sequence and the
         final state (owner's example).

Preconditions (checked where possible, abort otherwise): the bomb panel is
open (panel_open: the bomb toggle in its open state, no Floor Select overlay,
and a gold selection frame in bomb_select.PANEL), and NOTHING else
sends input: run it in a window the automator provides with the bot stopped
or every input sender idle. Touches go straight to the emulator over gRPC
(identifier 0, the bot's own finger), never through core/tapper.

Usage (saturn, the bot's venv):
  python tools/input_timing_probe.py --device emulator-5554 --out ~/scratch/obs/input_probe.jsonl
  python tools/input_timing_probe.py --phases press --reps 12
  python tools/input_timing_probe.py --phases cycle --press-ms 50 --gap-ms 33
  python tools/input_timing_probe.py --phases cycle --press-ms 33 --rounds 1 \
      --cycle-gaps 8,16,25,33,50,80,120 --cycle-reps 10

A cycle's `final_ok` only says whether the end state matches the last
target. It is not a per-tap drop rate: a dropped tap earlier in the sequence
does not change the end state, and a dropped last tap can still end on a
wrong slot either way. The frame recorder's "seen" count is a lower bound (a
short selection can fall between two recorded frames).
"""
import argparse
import json
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from features import bomb_select, floors  # noqa: E402  (after the path fix)

# Bomb panel slot centres (features/workflows._BOMB_SLOTS): selectable, far from
# Fire (658, 1413) and the fire-mode button (658, 1328).
SLOTS = {"gem": (139, 1131), "cherry": (231, 1131), "battery": (320, 1131), "d20": (411, 1131),
         "basic": (140, 1231), "chain": (232, 1231)}
PRESS_MS = (0, 8, 16, 25, 33, 50, 75, 100)
GAP_MS = (0, 8, 16, 25, 33, 50, 80, 120)
SAFE_PRESS_MS = 100        # the measured adb minimum: certain to register
SETTLE_S = 0.4             # after the last touch, before the end-state frame
RESTORE_PRESS_MS = 150
RECORDER_JOIN_S = 2.0      # how long a cycle waits for its recorder thread to stop
BASELINE_WAIT_S = 2.0      # a cycle's first tap waits this long (real time) for the recorder's first named frame
NEAR_PX = bomb_select.NEAR_PX


# ---------------------------------------------------------------- reading

def frame_centre(img):
    """(cx, cy, area) of the gold selection frame in the panel, or None."""
    if img is None or img.ndim != 3:
        return None
    x1, y1, x2, y2 = bomb_select.PANEL
    crop = img[y1:y2, x1:x2].astype(np.int16)
    mask = (np.abs(crop - bomb_select.GOLD).max(axis=2) <= bomb_select.TOL).astype(np.uint8)
    n, _labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return None
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    area = int(stats[best, cv2.CC_STAT_AREA])
    if area < bomb_select.MIN_AREA:
        return None
    return float(cents[best][0] + x1), float(cents[best][1] + y1), area


def panel_open(img):
    """The bomb panel is on screen: its toggle shows the open state and the
    Floor Select panel does not cover it. The gold frame alone is not enough:
    the floor panel's theme label and the bag's card borders pass it."""
    if img is None or img.ndim != 3:
        return False
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return (floors._found(gray, floors.BOMB_OPENED, floors.BOMB_TOGGLE_ROI, 0.85)["found"]
            and not floors._found(gray, floors.PANEL_TITLE, floors.PANEL_TITLE_ROI, 0.85)["found"])


class PanelGone(RuntimeError):
    """The bomb panel is no longer on screen: stop before any further touch."""


def slot_of(centre, slots=SLOTS):
    """The slot name whose centre is within NEAR_PX of the frame, else None."""
    if centre is None:
        return None
    cx, cy = centre[0], centre[1]
    for name, (x, y) in slots.items():
        if abs(cx - x) <= NEAR_PX and abs(cy - y) <= NEAR_PX:
            return name
    return None


# ---------------------------------------------------------------- touching

SPIN_S = 0.05   # time.sleep overshot 16-40 ms in processes spawned from a Claude Code session on saturn
                # (2-8 ms from an ssh shell; measured 2026-12-14): sleep only to SPIN_S before t, then spin


def wait_until(t, clock=time.perf_counter, sleep=time.sleep):
    """Sleep to SPIN_S before t, then spin: millisecond-accurate presses and gaps
    even where the OS timer slack is tens of milliseconds."""
    left = t - clock()
    if left > SPIN_S:
        sleep(left - SPIN_S)
    while clock() < t:
        pass


def press(client, xy, press_ms, clock=time.perf_counter, sleep=time.sleep):
    """DOWN, hold press_ms from the DOWN call's return (as core/tapper's
    gRPC hold), UP. Returns the perf_counter time of the UP call's end."""
    x, y = xy
    try:
        client.touch(x, y, True)        # inside the try: a DOWN that raised may still have landed
        wait_until(clock() + press_ms / 1000.0, clock, sleep)
    finally:
        lift(client, x, y, sleep)       # never leave the finger down (it holds the touch slot)
    return clock()


LIFT_TRIES = 3
PENDING_LIFT = []      # (client, x, y) of a lift that failed every retry; main() tries once more


class LiftRetried(RuntimeError):
    """The finger is up, but only after a retry: the hold ran long, so the trial's timing is invalid."""


def lift(client, x, y, sleep=time.sleep):
    """UP with a bounded retry; raises (and records PENDING_LIFT) when every try failed,
    and raises LiftRetried after a retry succeeded (the hold was longer than measured)."""
    PENDING_LIFT[:] = [(client, x, y)]      # recorded first: an interrupt mid-try still leaves it for main()
    for i in range(LIFT_TRIES):
        try:
            client.touch(x, y, False)
            PENDING_LIFT.clear()
            if i:
                raise LiftRetried(f"the lift at ({x}, {y}) needed {i + 1} tries; that press ran long")
            return
        except LiftRetried:
            raise
        except Exception:
            if i == LIFT_TRIES - 1:
                PENDING_LIFT[:] = [(client, x, y)]
                raise
            sleep(0.01)


class Probe:
    """The trials, on an injectable io (tests: a simulated game)."""

    def __init__(self, client, shot, log=print, out=None, slots=SLOTS,
                 clock=time.perf_counter, sleep=time.sleep, is_open=None):
        self.client, self.shot, self.log, self.out = client, shot, log, out
        self.slots, self.clock, self.sleep = slots, clock, sleep
        self.is_open = is_open or (lambda img: panel_open(img))   # looked up at call time
        self.names = list(slots)
        self.last_lift = None            # the probe's last UP (None: no touch yet)

    def tap(self, name, press_ms):
        self.last_lift = press(self.client, self.slots[name], press_ms, self.clock, self.sleep)
        return self.last_lift

    def idle(self):
        """Start a trial >= SETTLE_S after the probe's last lift (or after a full
        SETTLE_S when it has not touched yet: other input may have just ended)."""
        if self.last_lift is None:
            self.sleep(SETTLE_S)
            self.last_lift = self.clock()
        else:
            wait_until(self.last_lift + SETTLE_S, self.clock, self.sleep)

    def record(self, row):
        if self.out is not None:
            self.out.write(json.dumps(row) + "\n")
            self.out.flush()

    def selected(self):
        """The selected slot name (None: no frame / an unknown slot); raises
        PanelGone when the bomb panel is not on screen."""
        img = self.shot()
        if not self.is_open(img):
            raise PanelGone("bomb panel not on screen")
        return slot_of(frame_centre(img), self.slots)

    def settle(self):
        self.sleep(SETTLE_S)
        return self.selected()

    def settled_on(self, start):
        """idle(), then a fresh read: the panel and `start` must still be there
        before the trial's first touch (anything else means other input)."""
        self.idle()
        now = self.selected()                   # raises PanelGone
        if now != start:
            raise RuntimeError(f"selection changed to {now} during the settle (other input?)")

    def ensure(self, name):
        """Select `name` with safe presses and verify; raises when it will not."""
        for _ in range(3):
            if self.selected() == name:
                return
            self.tap(name, SAFE_PRESS_MS)
            if self.settle() == name:
                return
        raise RuntimeError(f"could not select {name} with {SAFE_PRESS_MS} ms presses (panel closed?)")

    def others(self, current, k):
        """k distinct slots after `current` in the cycle order."""
        i = self.names.index(current) if current in self.names else -1
        return [self.names[(i + j) % len(self.names)] for j in range(1, k + 1)]

    def press_trials(self, press_ms_list, reps):
        results = {}
        for p in press_ms_list:
            ok = unreadable = 0
            for r in range(reps):
                start = self.selected() or self.names[0]
                self.ensure(start)
                target = self.others(start, 1)[0]
                self.settled_on(start)
                self.tap(target, p)
                end = self.settle()
                hit = end == target
                ok += hit
                unreadable += end is None        # panel open, no frame on a listed slot
                self.record({"phase": "press", "press_ms": p, "rep": r, "from": start,
                             "target": target, "end": end, "ok": hit,
                             "outcome": "ok" if hit else "unreadable" if end is None else "missed"})
            results[p] = (ok, reps, unreadable)
            self.log(f"press {p:>4} ms: {ok}/{reps}" + (f" ({unreadable} unreadable)" if unreadable else ""))
        return results

    def gap_trials(self, gap_ms_list, reps, press_ms):
        results = {}
        for g in gap_ms_list:
            counts = dict.fromkeys(("second_ok", "second_dropped", "neither", "unreadable", "other"), 0)
            for r in range(reps):
                start = self.selected() or self.names[0]
                self.ensure(start)
                y, z = self.others(start, 2)
                self.settled_on(start)
                lift = self.tap(y, press_ms)
                wait_until(lift + g / 1000.0, self.clock, self.sleep)
                self.tap(z, press_ms)
                end = self.settle()
                outcome = ("second_ok" if end == z else "second_dropped" if end == y
                           else "neither" if end == start else "unreadable" if end is None else "other")
                counts[outcome] += 1
                self.record({"phase": "gap", "gap_ms": g, "press_ms": press_ms, "rep": r,
                             "from": start, "first": y, "second": z, "end": end, "outcome": outcome})
            results[g] = dict(counts, reps=reps)
            self.log(f"gap {g:>4} ms (press {press_ms} ms): {counts['second_ok']}/{reps} second registered"
                     f", {counts['second_dropped']} second dropped, {counts['neither']} neither"
                     + "".join(f", {counts[k]} {k}" for k in ("unreadable", "other") if counts[k]))
        return results

    def cycle_trial(self, press_ms, gap_ms, rounds, recorder_shot=None):
        """Tap through every slot `rounds` times back to back; a recorder
        thread (its own gRPC channel) logs the selection seen on each frame."""
        start = self.selected() or self.names[0]
        self.ensure(start)
        # Full rounds end on `start`: two more taps make the final target
        # differ from the start, so an all-dropped cycle cannot pass.
        order = [n for _ in range(rounds) for n in self.others(start, len(self.names))]
        order += self.others(start, 2)
        seen, stop, rec_error, gone = [], threading.Event(), [], threading.Event()
        baseline = threading.Event()            # the recorder has seen the pre-tap selection by name

        def record_frames():
            while not stop.is_set():
                try:
                    img = recorder_shot()
                    if not self.is_open(img):   # stops the remaining taps; no read between taps
                        gone.set()
                        baseline.set()
                        return
                    name = slot_of(frame_centre(img), self.slots)
                except Exception as e:          # a dead recorder must not pass as "frames saw"
                    rec_error.append(repr(e))
                    baseline.set()
                    return
                if not seen or seen[-1][1] != name:
                    seen.append((self.clock(), name))
                if name is not None:
                    baseline.set()

        rec = threading.Thread(target=record_frames, daemon=True) if recorder_shot else None
        self.settled_on(start)
        if rec:
            rec.start()
            if not baseline.wait(BASELINE_WAIT_S):  # real time: the first tap waits for a named frame
                rec_error.append(f"no readable selection frame within {BASELINE_WAIT_S:g} s before the first tap")
            self.sleep(0.1)
        lift = None
        sent = []
        try:
            for name in order:
                if lift is not None:
                    wait_until(lift + gap_ms / 1000.0, self.clock, self.sleep)
                if gone.is_set():
                    raise PanelGone(f"bomb panel left the screen during a cycle after {len(sent)} taps")
                sent.append((self.clock(), name))
                lift = self.tap(name, press_ms)
            end = self.settle()
        finally:
            if rec:
                stop.set()
                rec.join(RECORDER_JOIN_S)
                if rec.is_alive():                # its observations may still change: not a complete count
                    rec_error.append(f"recorder still running {RECORDER_JOIN_S:g} s after the stop")
        # Everything up to the first named entry is the state before the first tap (the taps
        # wait for it): not a tap result. Unreadable (None) entries are never counted.
        first_named = next((i for i, (_t, n) in enumerate(seen) if n is not None), len(seen))
        observed, last = [], seen[first_named][1] if first_named < len(seen) else None
        for _t, n in seen[first_named + 1:]:
            if n is not None and n != last:     # a new selection; unreadable frames in between are not one
                observed.append(n)
                last = n
        missing = [n for n in order if n not in observed] if rec and not rec_error else None
        row = {"phase": "cycle", "press_ms": press_ms, "gap_ms": gap_ms, "rounds": rounds,
               "sent": [n for _t, n in sent], "observed": observed, "missing": missing, "end": end,
               "final_ok": end == order[-1], "unreadable": end is None,
               "recorder_error": rec_error[0] if rec_error else None}
        self.record(row)
        self.log(f"cycle press {press_ms} ms gap {gap_ms} ms: final "
                 f"{'ok' if end == order[-1] else 'UNREADABLE' if end is None else 'WRONG'}"
                 f" ({end} vs {order[-1]})"
                 + (f"; recorder failed ({rec_error[0]}), frame counts incomplete" if rec_error
                    else f"; frames saw {len(observed)} selections for {len(order)} taps" if rec else "")
                 + (f"; never seen: {sorted(set(missing))}" if missing else ""))
        return row


def threshold(results, passed):
    """The smallest tested value from which every larger tested value passes too."""
    keys = sorted(results)
    best = None
    for k in reversed(keys):
        if not passed(results[k]):
            break
        best = k
    return best


def recover_pending_lift(log=print, sleep=time.sleep):
    """One more lift for a finger a failed lift() left down (PENDING_LIFT)."""
    if not PENDING_LIFT:
        return
    c, x, y = PENDING_LIFT[0]
    try:
        lift(c, x, y, sleep)
        log(f"lifted the finger left down at ({x}, {y})")
    except LiftRetried:
        log(f"lifted the finger left down at ({x}, {y}) (after a retry)")
    except Exception as e:
        log(f"WARNING: the finger at ({x}, {y}) may still be down ({e!r})")


def restore(probe, original, log=print):
    """Reselect the original slot (Fire fires the selection; the transmute hold
    presses Fire). Never taps without a fresh frame that shows the bomb panel;
    a failed capture or press is retried, never raised. True when verified."""
    probe.sleep(SETTLE_S)               # a touch that just ended must reach the screen before the first read
    for attempt in range(4):            # up to 3 presses, each followed by a verifying read
        try:
            img = probe.shot()
        except Exception as e:
            log(f"restore: capture failed ({e!r}); retrying")
            probe.sleep(SETTLE_S)
            continue
        if not probe.is_open(img):
            log(f"WARNING: bomb panel not visible; original selection at {original} NOT restored")
            return False
        if bomb_select.selected_at(img, *original)[0]:
            log(f"restored the original selection at {original}")
            return True
        if attempt == 3:
            break
        try:
            press(probe.client, original, RESTORE_PRESS_MS, probe.clock, probe.sleep)
        except Exception as e:
            log(f"restore: press failed ({e!r})")
        probe.sleep(SETTLE_S)
    log(f"WARNING: could not verify the original selection at {original}; select it by hand")
    return False


def main(argv=None, clock=time.perf_counter, sleep=time.sleep):
    # clock / sleep are injected (tests pass a simulated clock): patching the
    # time module instead would also move it for every other thread.
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--device", default="emulator-5554")
    ap.add_argument("--phases", default="press,gap,cycle")
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--press-ms", type=int, default=None,
                    help="press for the gap and cycle phases (default: 1.5x the measured minimum, >= 33)")
    ap.add_argument("--gap-ms", type=int, default=None, help="gap for the cycle phase (default: measured)")
    ap.add_argument("--cycle-gaps", default=None,
                    help="comma list of gaps (ms) for the cycle phase, e.g. 8,16,25,33,50,80,120")
    ap.add_argument("--cycle-reps", type=int, default=2, help="cycles per gap")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--out", default=None, help="JSON lines of every trial")
    args = ap.parse_args(argv)
    if args.reps < 1 or args.cycle_reps < 1 or args.rounds < 1:
        ap.error("--reps, --cycle-reps and --rounds must be >= 1")
    try:
        cycle_gaps = [int(g) for g in (args.cycle_gaps or "").split(",") if g.strip()]
    except ValueError:
        ap.error(f"--cycle-gaps must be a comma list of integers (ms), got {args.cycle_gaps!r}")
    if any(g < 0 for g in cycle_gaps):
        ap.error("--cycle-gaps values must be >= 0")
    if (args.press_ms is not None and args.press_ms < 0) or (args.gap_ms is not None and args.gap_ms < 0):
        ap.error("--press-ms and --gap-ms must be >= 0")
    wanted = [p.strip() for p in args.phases.split(",") if p.strip()]
    if not wanted or any(p not in ("press", "gap", "cycle") for p in wanted):
        ap.error(f"--phases must list press, gap and/or cycle, got {args.phases!r}")

    from core import emu_grpc
    client = emu_grpc.get_client(args.device)
    recorder = emu_grpc.Client(client.endpoint, emu_grpc._import_grpc())   # its own channel
    out = open(Path(args.out).expanduser(), "a") if args.out else None
    probe = Probe(client, client.screenshot, log=lambda m: print(m), out=out,
                  clock=clock, sleep=sleep)

    def close():
        recorder.close()
        if out:
            out.close()

    try:
        first = probe.shot()
    except BaseException:
        close()
        raise
    centre = frame_centre(first)
    if not panel_open(first) or centre is None:
        print("ABORT: the bomb panel is not open with a selection (open it and select a bomb first)")
        close()
        return 2
    original = (round(centre[0]), round(centre[1]))
    print(f"bomb panel open; current selection frame at {original} ({slot_of(centre) or 'unlisted slot'})")
    phases = [p.strip() for p in args.phases.split(",") if p.strip()]
    press_min = gap_min = None
    try:
        if "press" in phases:
            res = probe.press_trials(PRESS_MS, args.reps)
            press_min = threshold(res, lambda v: v[0] == v[1])
            print(f"=> shortest reliable press: {press_min} ms")
        if args.press_ms is not None:
            press_ms = args.press_ms
        elif press_min is not None:
            press_ms = max(33, round(1.5 * press_min))     # margin over the measured minimum
        else:
            press_ms = SAFE_PRESS_MS
        if "gap" in phases:
            res = probe.gap_trials(GAP_MS, args.reps, press_ms)
            gap_min = threshold(res, lambda v: v["second_ok"] == v["reps"])
            print(f"=> shortest reliable gap (press {press_ms} ms): {gap_min} ms")
        if "cycle" in phases:
            if cycle_gaps:
                gaps = cycle_gaps
            else:
                gaps = [args.gap_ms if args.gap_ms is not None else (gap_min if gap_min is not None else 120)]
            for gap in gaps:
                rows = [probe.cycle_trial(press_ms, gap, args.rounds, recorder.screenshot)
                        for _ in range(args.cycle_reps)]
                ok = sum(r["final_ok"] for r in rows)
                recorded = [r for r in rows if not r["recorder_error"]]   # failed recordings count no frames
                seen = sum(len(r["observed"]) for r in recorded)
                taps = sum(len(r["sent"]) for r in recorded)
                print(f"=> cycle gap {gap:>4} ms (press {press_ms} ms): final right {ok}/{len(rows)}; "
                      f"frames saw {seen} selections for {taps} taps in {len(recorded)}/{len(rows)} "
                      f"recorded cycles (lower bound)")
    except PanelGone as e:
        print(f"STOPPED: {e}; no further trial touches (the restore taps only on a fresh frame that shows the panel)")
        return 3
    except RuntimeError as e:          # a selection changed during a settle, or a slot would not select
        print(f"STOPPED: {e}; no further trial touches")
        return 5
    finally:
        recover_pending_lift(lambda m: print(m), sleep)     # a finger may still be down: lift before the restore
        try:
            restored = restore(probe, original, log=lambda m: print(m))
        finally:
            recover_pending_lift(lambda m: print(m), sleep)  # the restore's own press may have left one
            close()
    return 0 if restored else 4          # 4: the trials ran but the original selection is not verified


if __name__ == "__main__":
    sys.exit(main())
