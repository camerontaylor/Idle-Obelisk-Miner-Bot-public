"""Pick the prestige level offline (owner 2026-12-08), read-only.

Below floor 49 every floor clears once per tick, so the XP rate on the hold
floor is fixed by the floor and by whether the Exp Bomb is firing; real-time
rates only add noise (bomb toggling, manual play, star watching). This tool
measures, from temp/metrics.csv:

  - the hold floor's XP/min with and without Exp (pairs of readings at the
    same level, same auto-fire bomb, no floor change; the HUD XP is
    cumulative within a run),
  - Exp supply: recharge while not firing, burn while firing,
  - when runs reach the hold floor: minutes, level, cumulative XP, Exp stock,

then simulates the hold (Exp fires while it has stock, then the base rate)
and picks the level with the best Prestige Points per hour,
1.084^L / (run minutes + overhead). Set it as PRESTIGE_TARGET_LEVEL.

Usage:
    python tools/prestige_target.py [--base-dir PATH] [--since "YYYY-MM-DD HH:MM"]
        [--hold 48] [--exp-rate X] [--base-rate X] [--arrive-min M]
        [--arrive-level L] [--exp-stock N] [--recharge R] [--burn B]
        [--overhead-min 0.5]

Any --flag overrides the measured value (for what-if runs).
"""
import argparse
import bisect
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import xp_rates as X  # noqa: E402

PP_GROWTH = 1.084


def measure(data, hold):
    """Measured inputs (missing ones are None)."""
    pts = X.samples(data)
    fl = [(t, int(float(v))) for t, v in data["floor"]]
    ft = [t for t, _ in fl]
    rates = defaultdict(list)
    for a, b in zip(pts, pts[1:]):
        dt = b[0] - a[0]
        if not 30 < dt < 150 or a[4] != b[4] or a[5] != b[5]:
            continue
        i = bisect.bisect_right(ft, a[0])
        if i < len(ft) and ft[i] <= b[0]:
            continue
        f = X._at(fl, a[0], X.MAX_FLOOR_AGE_S)
        g = X.gain(a, b)
        if f is None or g is None or f < hold - 1 or f > hold + 1:
            continue
        rates["exp" if a[5] == "exp" else "base"].append(g / dt * 60)
    exp = [(t, int(float(v))) for t, v in data["bombs.exp"]]
    bomb = [(t, v) for t, v in data["autofire_bomb"]]
    bt = [t for t, _ in bomb]
    rise, fall = [], []
    for (t0, c0), (t1, c1) in zip(exp, exp[1:]):
        dt = t1 - t0
        if not 30 < dt < 150 or c0 >= 1900 or c1 >= 1900:
            continue
        i = bisect.bisect_right(bt, t0) - 1
        on = i >= 0 and bomb[i][1] == "exp"
        (fall if on else rise).append((c1 - c0) / dt * 60)
    recharge = statistics.median(rise) if len(rise) >= 5 else None
    burn = (recharge - statistics.median(fall)) if recharge is not None and len(fall) >= 5 else None
    arrivals = []
    xp = {t: float(v) for t, v in data["xp"]}
    for r in X.runs(data):
        first = next((t for t, f in fl if r["start"] <= t <= r["end"] and f >= hold), None)
        if first is None:
            continue
        lv = [(t, int(float(v))) for t, v in data["level"] if first <= t <= first + 120]
        if not lv:
            continue
        t_l, level = lv[0]
        stock = X._at(exp, first, 600)
        arrivals.append(((first - r["start"]) / 60, level, xp.get(t_l), stock))
    med = (lambda i: statistics.median(a[i] for a in arrivals if a[i] is not None)
           if any(a[i] is not None for a in arrivals) else None)
    return {
        "exp_rate": statistics.median(rates["exp"]) if rates["exp"] else None, "n_exp": len(rates["exp"]),
        "base_rate": statistics.median(rates["base"]) if rates["base"] else None, "n_base": len(rates["base"]),
        "recharge": recharge, "burn": burn,
        "arrive_min": med(0), "arrive_level": med(1), "arrive_xp": med(2), "exp_stock": med(3),
        "n_runs": len(arrivals),
    }


def simulate(p, step_min=0.05, max_min=240.0):
    """[(level, minutes)] at each level-up after the arrival, and the best."""
    t, level = float(p["arrive_min"]), int(p["arrive_level"])
    xp = p.get("arrive_xp") or X.threshold(level - 1)
    stock = float(p.get("exp_stock") or 0)
    ups = [(level, t)]
    firing = stock >= 100
    while t < max_min:
        firing = stock > 0 if firing else stock >= 100          # standard buffer
        rate = p["exp_rate"] if firing else p["base_rate"]
        stock += (p["recharge"] - (p["burn"] if firing else 0)) * step_min
        xp += rate * step_min
        t += step_min
        while xp >= X.threshold(level):
            level += 1
            ups.append((level, t))
    over = p.get("overhead_min", 0.5)
    best = max(ups, key=lambda u: PP_GROWTH ** u[0] / (u[1] + over))
    return ups, best


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-dir", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--since", default=None)
    ap.add_argument("--hold", type=int, default=48)
    ap.add_argument("--overhead-min", type=float, default=0.5)
    for k in ("exp-rate", "base-rate", "arrive-min", "arrive-level", "exp-stock", "recharge", "burn"):
        ap.add_argument(f"--{k}", type=float, default=None)
    a = ap.parse_args(argv)
    since = a.since + (":00" if a.since and a.since.count(":") == 1 else "") if a.since else None
    data = X.load(os.path.join(a.base_dir, "temp", "metrics.csv"), since)
    p = measure(data, a.hold)
    for k in ("exp_rate", "base_rate", "arrive_min", "arrive_level", "exp_stock", "recharge", "burn"):
        v = getattr(a, k)
        if v is not None:
            p[k] = v
            if k == "arrive_level":
                p["arrive_xp"] = None
    p["overhead_min"] = a.overhead_min
    print(f"hold floor {a.hold} (+-1): XP/min with Exp {p['exp_rate']} (n={p['n_exp']}), "
          f"without {p['base_rate']} (n={p['n_base']})")
    print(f"Exp: recharge {p['recharge']}/min, burn {p['burn']}/min; arrival (median of {p['n_runs']} runs): "
          f"{p['arrive_min']} min, level {p['arrive_level']}, Exp stock {p['exp_stock']}")
    missing = [k for k in ("exp_rate", "base_rate", "arrive_min", "arrive_level", "recharge", "burn")
               if p.get(k) is None]
    if missing:
        print("not enough data for: " + ", ".join(missing) + " (pass them as flags)")
        return 1
    ups, best = simulate(p)
    for lv, t in ups[:: max(1, len(ups) // 15)]:
        print(f"  level {lv:>3} at {t:5.1f} min  PP/h index {PP_GROWTH ** lv / (t + p['overhead_min']):.3g}")
    print(f"best: level {best[0]} at {best[1]:.1f} min -> PRESTIGE_TARGET_LEVEL {best[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
