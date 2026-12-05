"""Compare the star stream's shadow run with the Stars worker's bursts.

Usage:
    python tools/shadow_compare.py                     # temp/shadow/stars.jsonl
    python tools/shadow_compare.py --since "2026-12-05 14:00"
    python tools/shadow_compare.py --journal path/to/stars.jsonl --json

Reads the journal written in STAR_STREAM_MODE "shadow" (features/star_stream.py)
and reports:
  matched      a burst detection and a stream track of the same star (the
               lead says how much earlier the stream saw it, in seconds);
  stream_only  stream tracks no burst detected: a star the bursts missed,
               or a stream false hit (look at the screenshot);
  burst_only   burst detections with no stream track: a star the stream
               missed, or a burst false hit;
  rainbow      stream rainbow periods against the bursts' Grainbow hits.
Screenshots: temp/shadow/<shot>_mark.jpg (red = aim, yellow = position)
plus <shot>_0..2.png (the three frames).
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOURNAL = os.path.join(ROOT, "temp", "shadow", "stars.jsonl")
MATCH_PX = 120.0     # burst position vs track position extrapolated to the burst's time
MATCH_S = 1.5        # the burst's frame-2 time within this of a track point
RAINBOW_SLACK_S = 3.0


def load(path, since=0.0):
    events = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if float(ev.get("t", ev.get("first_ts", 0.0))) >= since:
                events.append(ev)
    return events


def tracks_of(events):
    """{track id: {"first_ts", "last_ts", "points", "taps", "shots"}}. A track
    without its end record (bot restarted, journal cut) is rebuilt from its
    tap events. Track ids restart with the bot, so a run of events is split
    at every restart (a "tap" "first" of an id already seen)."""
    tracks, run = {}, 0
    seen = set()
    for ev in events:
        if ev.get("src") != "stream":
            continue
        tid = ev.get("track")
        if tid is None:
            continue
        if ev["kind"] == "tap" and ev.get("tap") == "first" and (run, tid) in seen:
            run += 1
        key = (run, tid)
        seen.add(key)
        tr = tracks.setdefault(key, {"id": f"{run}:{tid}", "first_ts": None, "last_ts": None, "points": [],
                                     "taps": 0, "shots": []})
        if ev["kind"] == "tap":
            tr["taps"] += 1
            tr["shots"].append(ev.get("shot", ""))
            tr["points"].append((ev["t"], ev["px"], ev["py"], ev.get("vx", 0.0), ev.get("vy", 0.0)))
        elif ev["kind"] == "track_end":
            known = {p[0] for p in tr["points"]}   # tap points carry the velocity: keep them
            tr["points"] += [(p[0], p[1], p[2], 0.0, 0.0) for p in ev.get("points", []) if p[0] not in known]
    for tr in tracks.values():
        tr["points"].sort(key=lambda p: p[0])
        if tr["points"]:
            tr["first_ts"], tr["last_ts"] = tr["points"][0][0], tr["points"][-1][0]
    return [t for t in tracks.values() if t["points"]]


def _track_distance(tr, t, x, y):
    """Distance from (x, y) at time t to the track's nearest point in time,
    extrapolated with the velocity between that point and its neighbour."""
    pts = tr["points"]
    i = min(range(len(pts)), key=lambda k: abs(pts[k][0] - t))
    pt, px, py, vx, vy = pts[i]
    if abs(pt - t) > MATCH_S:
        return None
    if not (vx or vy) and len(pts) > 1:
        j = i + 1 if i + 1 < len(pts) else i - 1
        dt = pts[j][0] - pt
        if dt:
            vx, vy = (pts[j][1] - px) / dt, (pts[j][2] - py) / dt
    ex, ey = px + vx * (t - pt), py + vy * (t - pt)
    return ((ex - x) ** 2 + (ey - y) ** 2) ** 0.5


def compare(events):
    tracks = tracks_of(events)
    matched, burst_only = [], []
    used = set()
    for ev in events:
        if ev.get("src") != "burst" or ev.get("kind") != "detect":
            continue
        for tgt in ev.get("targets", []):
            best, best_d = None, MATCH_PX
            for tr in tracks:
                d = _track_distance(tr, ev["t"], tgt["px"], tgt["py"])
                if d is not None and d <= best_d:
                    best, best_d = tr, d
            row = {"t": ev["t"], "time": _clock(ev["t"]), "pos": (round(tgt["px"]), round(tgt["py"])),
                   "status": ev.get("status", ""), "shot": ev.get("shot", "")}
            if best is None:
                burst_only.append(row)
            else:
                used.add(best["id"])
                matched.append(dict(row, track=best["id"], lead_s=round(ev["t"] - best["first_ts"], 2),
                                    stream_shot=best["shots"][0] if best["shots"] else ""))
    stream_only = [{"track": tr["id"], "time": _clock(tr["first_ts"]),
                    "pos": (round(tr["points"][0][1]), round(tr["points"][0][2])),
                    "seen_s": round(tr["last_ts"] - tr["first_ts"], 1), "sets": len(tr["points"]),
                    "taps": tr["taps"], "shots": tr["shots"]}
                   for tr in tracks if tr["id"] not in used]
    return {"tracks": len(tracks), "matched": matched, "stream_only": stream_only,
            "burst_only": burst_only, "rainbow": compare_rainbow(events)}


def compare_rainbow(events):
    """Stream rainbow periods (start..end) and whether a burst Grainbow hit
    fell inside; burst hits outside every period."""
    periods, cur, last_t = [], None, None
    for ev in events:
        if ev.get("src") != "stream":
            continue
        if ev["kind"] == "rainbow_start":
            if cur is not None:   # no end recorded (bot restarted): end at the last stream event before
                cur["end"], cur["end_guessed"] = max(cur["start"], last_t or cur["start"]), True
            cur = {"start": ev["t"], "end": None, "drone_mode": ev.get("drone_mode"),
                   "motion": ev.get("motion"), "shot": ev.get("shot", ""), "burst_hits": 0, "first_burst_s": None}
            periods.append(cur)
        elif ev["kind"] == "rainbow_end" and cur is not None:
            cur["end"] = ev["t"]
            cur = None
        last_t = ev.get("t", last_t)
    hits = [ev for ev in events if ev.get("src") == "burst" and ev.get("kind") == "grainbow"]
    outside = []
    for h in hits:
        for p in periods:
            end = p["end"] if p["end"] is not None else float("inf")
            if p["start"] - RAINBOW_SLACK_S <= h["t"] <= end + RAINBOW_SLACK_S:
                p["burst_hits"] += 1
                if p["first_burst_s"] is None:
                    p["first_burst_s"] = round(h["t"] - p["start"], 2)
                break
        else:
            outside.append({"time": _clock(h["t"]), "reason": h.get("reason", ""), "shot": h.get("shot", "")})
    for p in periods:
        p["time"] = _clock(p["start"])
        p["length_s"] = None if p["end"] is None else round(p["end"] - p["start"], 1)
    return {"periods": periods, "burst_hits_outside": outside}


def _clock(t):
    return time.strftime("%H:%M:%S", time.localtime(t))


def _print(r):
    m = r["matched"]
    leads = sorted(x["lead_s"] for x in m)
    print(f"stream tracks {r['tracks']}, burst detections {len(m) + len(r['burst_only'])}: "
          f"matched {len(m)}, stream only {len(r['stream_only'])}, burst only {len(r['burst_only'])}")
    if leads:
        print(f"  stream lead over the burst: median {leads[len(leads) // 2]:.2f} s, "
              f"min {leads[0]:.2f}, max {leads[-1]:.2f}")
    print("\nSTREAM ONLY (look: a star the bursts missed, or a stream false hit?)")
    for x in r["stream_only"]:
        print(f"  {x['time']} track {x['track']} at {x['pos']}, seen {x['seen_s']} s over {x['sets']} sets, "
              f"{x['taps']} would-tap(s): {', '.join(f'temp/shadow/{s}_mark.jpg' for s in x['shots'] if s)}")
    print("\nBURST ONLY (look: a star the stream missed, or a burst false hit?)")
    for x in r["burst_only"]:
        print(f"  {x['time']} at {x['pos']} ({x['status']}): temp/shadow/{x['shot']}_mark.jpg")
    rb = r["rainbow"]
    print(f"\nRAINBOW: {len(rb['periods'])} stream periods, {len(rb['burst_hits_outside'])} burst Grainbow hits outside them")
    for p in rb["periods"]:
        print(f"  {p['time']} {p['length_s']} s, pause mode {p['drone_mode']}, motion {p['motion']} px, "
              f"burst hits {p['burst_hits']} (first after {p['first_burst_s']} s): temp/shadow/{p['shot']}_mark.jpg")
    for x in rb["burst_hits_outside"]:
        print(f"  burst only {x['time']}: {x['reason']} {('temp/shadow/' + x['shot'] + '_mark.jpg') if x['shot'] else ''}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--journal", default=JOURNAL)
    ap.add_argument("--since", help='local time "YYYY-MM-DD HH:MM"')
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    since = datetime.strptime(a.since, "%Y-%m-%d %H:%M").timestamp() if a.since else 0.0
    r = compare(load(a.journal, since))
    if a.json:
        print(json.dumps(r, indent=1, default=str))
    else:
        _print(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
