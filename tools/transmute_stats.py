"""How many Transmuter pulses mark the rocks? (docs/TRANSMUTE_STATS.md)

  python tools/transmute_stats.py run 120
      watch the emulator for 120 s and print the result. Read only: it
      subscribes to the emulator's frames and sends no input. The bot does not
      need TRANSMUTE_STATS for this.
  python tools/transmute_stats.py report [--since "2026-12-28 18:00"] [--by floor|tag|mode|hour]
      what the bot collected in temp/transmute_stats.jsonl (TRANSMUTE_STATS on) and
      in temp/pulse_react.jsonl (the pulse's always-on record; --pulse-file).
  python tools/transmute_stats.py record 87 20 --out clip.clip
      a lossless clip of the rock field and the bomb panel (tools/pulse_clip.py).
  python tools/transmute_stats.py replay CLIP...
      the detector and the reactive pulse's decisions over clips, and their cost.
  python tools/transmute_stats.py watch 60 [--speed 2.31] [--clicks]
      the reactive pulse in shadow on the live screen: what the bot's taps did, and
      what the loop would have sent. record, replay and watch send nothing.
  python tools/transmute_stats.py trial --arms fast,react --out DIR [--rounds 3] [--sets 80]
      rotates settings and combo-row clicks of the running bot (its web API) and
      measures each arm. It sends no input. The values before are in
      DIR/restore.json, written first and put back at the end;
      after a crash: trial --restore --out DIR.

`--file` names another log for run and report; `run` writes one only when it is given.
"""
import argparse
import json
import os
import queue
import signal
import statistics
import sys
import urllib.request
import time
from collections import Counter, OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from features import pulse_react, pulse_record, rock_frame  # noqa: E402  (after the path fix)
from features import transmute_stats as ts  # noqa: E402
from tools import pulse_clip  # noqa: E402


def load(target, since=0.0):
    records = []
    for name in (target + ".1", target):
        if os.path.exists(name):
            with open(name, encoding="utf-8") as fh:
                records += [json.loads(line) for line in fh if line.strip()]
    return [r for r in records if r["ts"] >= since]


def show(rec, title, out=print):
    out(f"{title}  ({rec['seconds'] / 60:.1f} min, {rec.get('frames', 0)} frames, {rec.get('skipped', 0)} skipped)")
    out("  " + ts.describe(rec))
    out(f"  refill: {rec['refill_after_death_ms']} ms after the last rock died, "
        f"{rec['refill_after_landing_ms']} ms after the auto landing; {rec.get('landings', 0)} landings")
    if rec["early_ms"]:
        early = sorted((int(k), n) for k, n in rec["early_ms"].items())
        out("  taps before the refill, by ms: " + ", ".join(f"{ms}-{ms + ts.EARLY_STEP_MS}: {n}" for ms, n in early))
    minutes = rec["seconds"] / 60 or 1
    if rec["rise"]:
        out("  collected per min: " + ", ".join(f"{k} {v / minutes:.3g}" for k, v in sorted(rec["rise"].items())))


def run(args):
    from core import emu_grpc
    records = []
    end = time.monotonic() + args.seconds

    def write(rec):
        records.append(rec)
        if args.file:
            ts.append(rec, args.file)
    began, cpu = time.monotonic(), time.process_time()
    with emu_grpc.get_client(args.device).screenshot_stream() as stream:
        why = ts.collect(stream, write, lambda: time.monotonic() < end)
    if why != "stopped":
        print(f"ended early: {why}")
    if not records:
        sys.exit("nothing measured")
    show(ts.merge(records), f"run on {args.device}")
    print(f"  cost: {100 * (time.process_time() - cpu) / (time.monotonic() - began):.0f}% of one core")


def report(args):
    since = time.mktime(time.strptime(args.since, "%Y-%m-%d %H:%M")) if args.since else 0.0
    groups = OrderedDict()
    for rec in load(args.file or ts.path(), since):
        groups.setdefault(group_key(rec, args.by), []).append(rec)
    for key, records in groups.items():
        show(ts.merge(records), f"{args.by} {key}")
    pulses = OrderedDict()
    if args.pulse_file or not args.file:             # --file alone: that log only, as before
        for rec in load(args.pulse_file or pulse_record.path(), since):
            pulses.setdefault(group_key(rec, args.by), []).append(rec)
    for key, records in pulses.items():
        show_pulse(merge_pulse(records), f"pulse, {args.by} {key}")
    if args.by == "floor":
        show_model({key: merge_pulse(records) for key, records in pulses.items()})
    if not groups and not pulses:
        sys.exit("no records (is TRANSMUTE_STATS on?)")


def group_key(rec, by):
    if by == "hour":
        return time.strftime("%m-%d %H:00", time.localtime(rec["ts"]))
    return rec.get("timing") or rec["tag"] if by == "mode" else rec[by]


def merge_pulse(records):
    """One record of many; a delay is the median of the lines' medians (and p95s)."""
    out, why, steps, delays = Counter(), Counter(), [], {}
    again, used = {}, [rec["used"] for rec in records if rec.get("used")]
    for rec in records:
        for gap, (n, tagged) in rec.get("second_taps", {}).items():
            old = again.get(gap, (0, 0))
            again[gap] = (old[0] + n, old[1] + tagged)
        why.update(rec.get("why", {}))
        steps += rec.get("to_step", [])
        for key, value in rec.items():
            if key.endswith("_ms"):
                delays.setdefault(key, []).extend([value] if value else [])
            elif key not in ("ts", "floor") and isinstance(value, (int, float)):
                out[key] += value
    return {**out, "why": why, "to_step": steps, "second_taps": again, "used": used[-1] if used else None,
            **{key: merge_timing([rec[key] for rec in records if rec.get(key)]) for key in TIMINGS},
            **{k: [round(statistics.median(x)) for x in zip(*v)] if v else None for k, v in delays.items()}}


TIMINGS = ("period", "refill", "life")
FRAME_MS = 1000 / 60


def merge_timing(parts):
    """One of the record's timings (pulse_record.timing) out of many lines: means by their
    number, the model's by the same weights (GAME_SPEED can change). None without any."""
    n = sum(p["n"] for p in parts)
    if not n:
        return None
    frames = Counter()
    for p in parts:
        frames.update(p.get("frames", {}))
    known = [p for p in parts if p.get("model")]
    weight = sum(p["n"] for p in known)
    return {"ms": sum(p["ms"] * p["n"] for p in parts) / n, "n": n, "frames": frames,
            "model": sum(p["model"] * p["n"] for p in known) / weight if weight else None}


def show_model(by_floor, out=print):
    """The model's times against the measured ones, floor by floor."""
    rows = [(floor, rec) for floor, rec in by_floor.items() if any(rec.get(key) for key in TIMINGS)]
    if not rows:
        return

    def cell(got):
        if not got:
            return "-"
        text = f"{got['model']:.0f} / " if got["model"] else "? / "
        off = got["model"] and abs(got["ms"] - got["model"]) > FRAME_MS
        return text + f"{got['ms']:.0f} ({got['n']})" + (" !" if off else "")
    out("model / measured mean in ms (n); ! = more than a frame (17 ms) apart")
    out(f"  {'floor':>5}  {'period':20} {'last death to refill':22} {'set life':12} {'estimate + aim':15} refill, in frames")
    for floor, rec in rows:
        life, used = rec.get("life"), rec.get("used")
        frames = rec["refill"]["frames"] if rec.get("refill") else {}
        total = sum(frames.values())
        out(f"  {str(floor):>5}  {cell(rec.get('period')):20} {cell(rec.get('refill')):22} "
            + f"{'%.0f (%d)' % (life['ms'], life['n']) if life else '-':12} "
            + f"{'%d + %d' % (used['refill'], used['aim']) if used else '-':15} "
            + ", ".join(f"{k}: {n / total:.0%}" for k, n in sorted(frames.items(), key=lambda x: int(x[0])) if n >= 0.03 * total))


def show_pulse(rec, title, sent=True, out=print):
    """`sent`: the record also has what the bot sent (not only what the frames show)."""
    minutes, sets = rec["seconds"] / 60 or 1, rec.get("sets", 0) or 1
    out(f"{title}  ({minutes:.1f} min on the mine"
        + (f", armed {rec['armed_s'] / (rec['seconds'] or 1):.0%})" if sent else ")"))
    out(f"  {rec.get('sets', 0)} sets ({rec.get('sets', 0) / minutes:.0f}/min): "
        + ", ".join(f"{name} {rec.get(key, 0) / sets:.0%}" for name, key in (
            ("tag", "tagged"), ("Plenty", "plenty"), ("both", "both"), ("tag before Plenty", "tag_first")))
        + f"; {rec.get('both', 0) / minutes:.0f} with both/min")
    if not sent:
        return
    steps = rec["to_step"]
    out(f"  {rec.get('fires', 0)} Fire taps ({rec.get('second', 0)} second, {rec.get('predicted', 0)} predicted), "
        f"{rec.get('clicks', 0)} clicks ({rec.get('blind', 0)} blind), {rec.get('skips', 0)} refused; back in step after "
        + (f"{statistics.median(steps):.0f} sets (max {max(steps)})" if steps else "-"))
    out("  ms, median / p95: " + ", ".join(
        f"{name.replace('_', ' ')} " + ("{} / {}".format(*rec[name + "_ms"]) if rec.get(name + "_ms") else "-")
        for name in pulse_record.DELAYS))
    if rec.get("second_taps"):
        out("  second Fire taps that tagged, by ms after the first: " + ", ".join(
            f"{gap}-{int(gap) + pulse_record.AGAIN_STEP_MS}: {tagged} of {n}"
            for gap, (n, tagged) in sorted(rec["second_taps"].items(), key=lambda x: int(x[0])))
            + f"; {rec.get('early', 0)} followed a predicted tap that came too early")
    if rec["why"]:
        out("  a mark is missing: " + ", ".join(f"{k} {n}" for k, n in rec["why"].most_common()))


# ---------------------------------------------------- record, replay, watch: read only

def record(args):
    from core import emu_grpc
    frames, waiting, dropped = [], queue.Queue(maxsize=120), 0

    def keep(_number, rgb, at):
        nonlocal dropped
        try:
            waiting.put_nowait((at, pulse_clip.crop(rgb)))
        except queue.Full:
            dropped += 1
    end = time.monotonic() + args.seconds
    with emu_grpc.get_client(args.device).screenshot_stream(keep) as stream:
        while time.monotonic() < end and not stream.error:
            time.sleep(0.05)
            while not waiting.empty():
                at, data = waiting.get()
                frames.append((at, pulse_clip.pack(data)))
    while not waiting.empty():
        at, data = waiting.get()
        frames.append((at, pulse_clip.pack(data)))
    if not frames:
        sys.exit(f"no frames: {stream.error}")
    pulse_clip.save(args.out, frames, args.floor, args.note, preset=1)
    print(f"{args.out}: {len(frames)} frames, {dropped} dropped, {os.path.getsize(args.out) / 1e6:.1f} MB")


TOUCH_S = 0.042                  # DOWN to effect, live 2026-12-29


class Shadow:
    """The reactive pulse's decisions on real frames, sending nothing. A tap it
    wants is taken as sent at once; the game does not answer it."""

    def __init__(self, speed, clicks):
        self.mem, self.landing, self.periods = pulse_react.Memory(), None, []
        self.period = 1.25 / speed if speed else None
        self.fixed, self.clicks, self.acts, self.st = bool(speed), clicks, [], pulse_react.Rocks()

    def feed(self, seen):
        if seen.landing:
            if self.landing and 0.3 < seen.ts - self.landing < 1.3:
                self.periods.append(seen.ts - self.landing)
            self.landing = seen.ts
        if not self.fixed and self.periods:
            self.period = statistics.median(self.periods[-15:])
        rules = self.mem.rules(self.period or 0.54, clicks=self.clicks, touch=TOUCH_S, click_aim=0.015)
        before = self.st
        self.st, act = pulse_react.decide(self.st, seen, rules)
        self.mem.learn(before, self.st)
        if act and act.kind == "end" and seen.on_mine:   # the gate, taken as passed
            self.st, act = pulse_react.decide(self.st, pulse_react.Gate(seen.ts), rules)
        clicked = [a for a in self.acts[-1:] if a[1] == "click" and seen.ts - a[0] < 0.047]
        if act and act.kind in ("fire", "click") and not (act.kind == "click" and clicked):
            self.acts.append((seen.ts, act.kind, act.why, seen.ts - self.st.refill if self.st.refill else None))
            self.st, _ = pulse_react.decide(self.st, pulse_react.Sent(act.kind, seen.ts), rules)

    def show(self, out=print):
        out("  the loop would send: " + (", ".join(
            f"{kind} ({why}) {n}" for (kind, why), n in Counter(a[1:3] for a in self.acts).most_common()) or "nothing"))


def replay(args):
    for clip in args.clips:
        detector, shadow, ms, refills, landings, off = rock_frame.RockFrame(), Shadow(args.speed, args.clicks), [], [], 0, 0
        for i, (at, rgb) in enumerate(pulse_clip.load(clip)):
            rgb = rgb.copy()                             # in memory before the clock starts
            began = time.perf_counter()
            seen = detector.feed(at, rgb)
            ms.append(1000 * (time.perf_counter() - began))
            shadow.feed(seen)
            refills += [i] * seen.refill
            landings, off = landings + seen.landing, off + (not seen.on_mine)
        print(f"{clip} (floor {pulse_clip.head(clip)['floor']}): {len(ms)} frames, {off} off the mine, "
              f"{landings} landings, refills at {refills}")
        print(f"  detector: median {statistics.median(ms):.2f} ms, p95 {sorted(ms)[int(0.95 * len(ms))]:.2f} ms a frame")
        shadow.show()


def watch(args):
    from core import emu_grpc
    lines, shadow = [], Shadow(args.speed, args.clicks)
    recorder = pulse_record.Recorder(lines.append, print, lambda: (args.floor, "watch", ""))
    sink, pressed, taps = pulse_record.Sink(recorder), None, 0

    def feed(number, rgb, at):
        nonlocal pressed, taps
        seen = sink.feed(number, rgb, at)
        taps += bool(seen.pressed and pressed is False)
        pressed = pressed if seen.pressed is None else seen.pressed
        shadow.feed(seen)
    end = time.monotonic() + args.seconds
    with emu_grpc.get_client(args.device).screenshot_stream(feed) as stream:
        while time.monotonic() < end and not stream.error:
            time.sleep(0.1)
    sink.close()
    if stream.error:
        print(f"ended early: {stream.error}")
    if not lines:
        sys.exit("nothing measured")
    show_pulse(merge_pulse(lines), f"what the bot did ({taps} presses of Fire seen)", sent=False)
    shadow.show()


# ---------------------------------------------------- trial: settings of the running bot

ARM_KEYS = ("TRANSMUTE_HOLD_PULSE_TIMING", "TRANSMUTE_HOLD_HAND_PRESS_MS", "TRANSMUTE_HOLD_CLICKS_DELAY_MS",
            "TRANSMUTE_HOLD_PULSE_OFFSET_MS", "TRANSMUTE_HOLD_CLICKS_PRESS_MS", "TRANSMUTE_HOLD_CLICKS_GAP_MS",
            "TRANSMUTE_HOLD_CLICKS_STYLE", "TRANSMUTE_REACT_FROM", "TRANSMUTE_REACT_PREDICT", "TRANSMUTE_REACT_AIM_MS")
#        timing, Fire press, click delay, offset, click press, gap, style, react from, predict, aim | clicks of the rows
ARMS = {"old": (("phase", 100, 40, -40, 22, 25, "taps", 0, "off", 15), 4),
        "off": (("phase", 100, 40, -40, 22, 25, "taps", 0, "off", 15), 0),
        "fast": (("phase", 25, 0, -15, 22, 25, "taps", 0, "off", 15), 4),
        "react-off": (("react", 25, 0, -15, 22, 25, "taps", 0, "off", 15), 0),
        "react": (("react", 25, 0, -15, 22, 25, "taps", 0, "off", 15), 4),
        "react-hold": (("react", 25, 0, -15, 22, 25, "hold", 0, "off", 15), 4),
        "react-predict": (("react", 25, 0, -15, 22, 25, "taps", 0, "on", 15), 4),
        "react-predict25": (("react", 25, 0, -15, 22, 25, "taps", 0, "on", 25), 4)}
ROWS = ("target_ore", "other")
SETTLE_S = 3.0


class Bot:
    """The running bot's settings and combo rows (web API) and its panel log."""

    def __init__(self, base, panel):
        self.base, self.panel = base.rstrip("/") + "/api/", panel

    def call(self, method, where, body=None):
        request = urllib.request.Request(self.base + where, None if body is None else json.dumps(body).encode(),
                                         {"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(request, timeout=10) as reply:
            return json.load(reply)

    def read(self):
        settings = self.call("GET", "config/settings")["transmute_hold"]
        combos = self.call("GET", "combos")
        return {"settings": {k: settings[k] for k in ARM_KEYS}, "preset": combos["preset"],
                "rows": {r["id"]: r["value"] for r in combos["rows"] if r["id"] in ROWS}}

    def write(self, want):
        self.call("POST", "config/settings/patch", {"transmute_hold": want["settings"]})
        for name, value in want["rows"].items():
            self.call("PUT", f"combos/{name}", {"preset": want["preset"], "value": value})
        if self.read() != want:
            raise RuntimeError("the bot did not take the values")

    def now(self):
        """(floor, status tag, time) of the last panel line, floor None when it is old."""
        with open(self.panel, "rb") as fh:
            fh.seek(max(0, os.path.getsize(self.panel) - 400))
            row = fh.read().decode(errors="replace").strip().splitlines()[-1].split(",")
        if time.time() - float(row[0]) > 6 or not row[2].isdigit():
            return None, "", 0.0
        return int(row[2]), row[10], float(row[0])


def arm_state(before, name):
    """The bot's values `before`, with an arm's settings and its clicks on every floor of the rows."""
    values, clicks = ARMS[name]

    def with_clicks(row):
        steps = [{**step, "extra": {**step.get("extra", {}), "clicks": clicks}} if "extra" in step else step
                 for step in row.get("steps") or []]
        return {**row, "extra": {**row.get("extra", {}), "clicks": clicks}, "steps": steps}   # (`extra` is optional)
    return {"settings": dict(zip(ARM_KEYS, values)), "preset": before["preset"],
            "rows": {k: with_clicks(v) for k, v in before["rows"].items()}}


def check_steps(before, now):
    """Stop before an arm writes its clicks over those of a step added since the start:
    the restore file does not have them."""
    for name, value in now["rows"].items():
        known = {step["from"] for step in before["rows"].get(name, {}).get("steps") or []}
        new = [step["from"] for step in value.get("steps") or [] if step["from"] not in known]
        if new:
            raise RuntimeError(f"row {name} got a new step from floor {new[0]} during the trial")


def restored(before, now):
    """`now` with the arm's settings and clicks as they were in `before`; whatever else
    changed in the rows meanwhile stays."""
    def put_back(part, old):
        extra = {k: v for k, v in part.get("extra", {}).items() if k != "clicks"}
        if "clicks" in old.get("extra", {}):
            extra["clicks"] = old["extra"]["clicks"]
        part = {k: v for k, v in part.items() if k != "extra"}
        return {**part, "extra": extra} if extra or "extra" in old else part

    def row(name, value):
        old = before["rows"].get(name)
        if old is None:
            return value
        steps = {step["from"]: step for step in old.get("steps") or []}
        out = put_back(value, old)
        if "steps" in value:
            out["steps"] = [put_back(step, steps[step["from"]]) if step["from"] in steps else step
                            for step in value["steps"]]
        return out
    return {**now, "settings": before["settings"], "rows": {k: row(k, v) for k, v in now["rows"].items()}}


def put_back(bot, restore):
    """Restore from the file and mark it done; it stays when the rows cannot be."""
    before, now = json.loads(restore.read_text()), bot.read()
    if now["preset"] != before["preset"]:
        bot.write({**now, "settings": before["settings"]})
        raise RuntimeError(f"the settings are restored, the clicks are not: the preset is now {now['preset']}, "
                           f"not {before['preset']}. Switch back and run trial --restore")
    bot.write(restored(before, now))
    restore.replace(restore.with_suffix(".done.json"))
    print("restored")


def arm_matches(name, status):
    """The status tag is this arm's (transmute_hold._pulse_phase, _pulse_react)."""
    (timing, _press, delay, offset, *_rest, style, _from, predict, _aim), clicks = ARMS[name]
    tag, _, phase = status.partition(":")
    if timing == "phase":
        want = f"pulse@phase{offset:+d}"
        return phase == "tapping" and (tag.startswith(f"{want}+c{clicks}d{delay}w") if clicks else tag == want)
    return phase == "tapping" and tag == ("pulse@react" + (f"+{style}" if clicks else "")
                                          + ("+predict" if predict == "on" else ""))


def measure(stream, bot, name, floor, sets, seconds, out, clock=time.monotonic):
    """One arm: Tracker records while the status tag is the arm's, {floor: Counter}, and
    out(record, floor) for each. Only on `floor` when it is given. The bot names its floor
    every second or so: a record counts once a later line still has the same one."""
    tracker, number, checked, here = ts.Tracker(), 0, -1e9, None
    total, waiting, end = {}, [], clock() + seconds
    while sum(n["set"] for n in total.values()) < sets and clock() < end:
        got = stream.next(after=number, timeout=0.5)
        if got is None:
            if stream.error:
                raise RuntimeError(stream.error)
            continue
        number, img, at = got
        if clock() - checked > 0.5:
            checked, was, now = clock(), here, bot.now()
            here = now[0] if floor in (None, now[0]) and arm_matches(name, now[1]) else None
            if here is None or here != was:
                tracker.reset()                          # a set across the change belongs to no arm
                waiting = []
            for rec in [rec for seen, rec in waiting if seen <= now[2]]:
                out(rec, here)
                count(total.setdefault(here, Counter()), rec)
            waiting = [(seen, rec) for seen, rec in waiting if seen > now[2]]
        if img is None or here is None:
            total.setdefault(floor if here is None else here, Counter())["dropped"] += 1
            continue
        waiting += [(at, rec) for rec in tracker.feed(at, img)]
    return total


def count(n, rec):
    n[rec["kind"]] += 1
    if rec["kind"] == "set":
        n["tag"] += rec["transmuter"] > 0
        n["plenty"] += rec["bombed"]
        n["both"] += bool(rec["bombed"] and rec["transmuter"] > 0)
        n["cycle_ms"] += 1000 * (rec["life"] + rec["after_death"])


def trial(args):
    bot, folder = Bot(args.base_url, args.panel), Path(args.out)
    restore = folder / "restore.json"
    if args.restore:
        put_back(bot, restore)
        return
    names = args.arms.split(",")
    if not set(names) <= set(ARMS):
        sys.exit(f"arms: {', '.join(ARMS)}")
    folder.mkdir(parents=True, exist_ok=True)
    before = bot.read()
    try:
        with open(restore, "x", encoding="utf-8") as fh:         # never over an earlier one
            json.dump(before, fh)
    except FileExistsError:
        sys.exit(f"{restore} exists: an earlier trial was not restored (--restore, or another --out)")
    from core import emu_grpc

    def stop(*_):
        raise SystemExit("stopped")
    signals = [getattr(signal, n) for n in ("SIGTERM", "SIGHUP") if hasattr(signal, n)]
    old = {number: signal.signal(number, stop) for number in signals}
    end, total = time.monotonic() + 60 * args.minutes, {}
    try:
        with open(folder / "events.jsonl", "a", encoding="utf-8", buffering=1) as log, \
                emu_grpc.get_client(args.device).screenshot_stream() as stream:
            for i in range(args.rounds):
                for name in names[i % len(names):] + names[:i % len(names)]:
                    now = bot.read()
                    check_steps(before, now)
                    bot.write(arm_state(now, name))
                    time.sleep(SETTLE_S)
                    left = min(args.arm_seconds, end - time.monotonic())
                    if left <= 0:
                        continue
                    by_floor = measure(stream, bot, name, args.floor, args.sets, left, lambda rec, floor: log.write(
                        json.dumps({**rec, "arm": name, "round": i, "floor": floor}) + "\n"))
                    for floor, n in by_floor.items():
                        total.setdefault((name, floor), Counter()).update(n)
                        print(f"round {i} {name} floor {floor or 'unknown'}: {dict(n)}", flush=True)
    finally:
        for number in signals:
            signal.signal(number, signal.SIG_IGN)                # nothing may cut the restore short
        try:
            put_back(bot, restore)
        finally:
            for number, handler in old.items():
                signal.signal(number, handler)
    for (name, floor), n in sorted(total.items(), key=lambda x: (x[0][1] or 0, names.index(x[0][0]))):
        if not n["set"]:
            continue
        sets = n["set"]
        cycle = n["cycle_ms"] / sets
        print(f"{name:14} floor {floor}: {n['set']} sets, tag {n['tag'] / sets:.0%}, Plenty {n['plenty'] / sets:.0%}, "
              f"both {n['both'] / sets:.0%}, both a minute {60000 / cycle * n['both'] / sets if cycle else 0:.0f}, "
              f"refill to refill {cycle:.0f} ms")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("seconds", type=float)
    r.add_argument("--device", default="emulator-5554")
    r.add_argument("--file")
    r.set_defaults(func=run)
    p = sub.add_parser("report")
    p.add_argument("--since")
    p.add_argument("--by", choices=("floor", "tag", "mode", "hour"), default="tag")
    p.add_argument("--file")
    p.add_argument("--pulse-file")
    p.set_defaults(func=report)
    c = sub.add_parser("record")
    c.add_argument("floor", type=int)
    c.add_argument("seconds", type=float)
    c.add_argument("--out", required=True)
    c.add_argument("--note", default="")
    c.add_argument("--device", default="emulator-5554")
    c.set_defaults(func=record)
    y = sub.add_parser("replay")
    y.add_argument("clips", nargs="+")
    y.set_defaults(func=replay)
    w = sub.add_parser("watch")
    w.add_argument("seconds", type=float)
    w.add_argument("--floor", type=int)
    w.add_argument("--device", default="emulator-5554")
    w.set_defaults(func=watch)
    for q in (y, w):
        q.add_argument("--speed", type=float, help="game speed on the floor; default: from the auto landings")
        q.add_argument("--clicks", action="store_true", help="decide as with clicks on")
    t = sub.add_parser("trial")
    t.add_argument("--arms", default="old,off,fast,react-off,react")
    t.add_argument("--out", required=True, help="folder for events.jsonl and restore.json")
    t.add_argument("--rounds", type=int, default=3)
    t.add_argument("--sets", type=int, default=80)
    t.add_argument("--arm-seconds", type=float, default=70)
    t.add_argument("--minutes", type=float, default=14)
    t.add_argument("--floor", type=int, help="count this floor only; default: every floor, each by itself")
    t.add_argument("--restore", action="store_true")
    t.add_argument("--base-url", default="http://127.0.0.1:6001")
    t.add_argument("--panel", default=os.path.expanduser("~/repos/Idle-Obelisk-Miner-Bot/temp/resource_panel.csv"))
    t.add_argument("--device", default="emulator-5554")
    t.set_defaults(func=trial)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
