"""Happy-Bot level-up model (owner 2026-12-11), offline, read-only.

Any level-up at level 100+ may level Happy-Bot (wiki Pets), so the rate that
matters is level-ups at 100+ per minute of play: (prestige level - 100) /
(run minutes + prestige overhead). Each level costs x1.2 the one before, so
the cheap rolls are the ones just past 100; a long run spends >90 % of its XP
on its last ~13 levels.

Model of a short World 1 run that fires the Exp Bomb from level `start` and
holds floor 42 (deepest World 1, no floor debuffs):
- the HUD threshold to leave level L is 250 x 1.2^L (cumulative,
  features/run_tracker.py);
- floors arrive at 0.8 s per clear, requirement 1.575 x floor
  (DEVELOPMENT_NOTES "Floor clear requirement"); level 100 at ~4 min;
- XP/min without a bomb by floor from tools/xp_rates.py (2026-12-03..11);
- the Exp Bomb multiplies that by `m` (unmeasured on World 1 floors 20-35;
  10-30x at 35-44 on 2026-12-03, ~40x on floor 42 on 2026-12-10);
- Exp burn 85/min while firing; supply ~24.5/min (regen + battery/D20).

Usage: python tools/happybot_model.py
"""
import math

OVER, SUPPLY, BURN = 1.5, 24.5, 85.0
BASE = [(22, 2e10), (29, 2e11), (35, 5e11), (40, 7e11), (42, 9e11)]  # floor, XP/min


def level(x):
    return math.log(x / 250) / math.log(1.2)


def xp(lv):
    return 250 * 1.2 ** lv


def base(f):
    if f <= BASE[0][0]:
        return BASE[0][1] * (f / BASE[0][0]) ** 8
    for (a, ya), (b, yb) in zip(BASE, BASE[1:]):
        if f <= b:
            return math.exp(math.log(ya) + (math.log(yb) - math.log(ya)) * (f - a) / (b - a))
    return BASE[-1][1]


def floor_at(t, hold=42):
    f, c = 1, 0.0
    while f < hold and (c + 1.575 * f) * 0.8 / 60 <= t:
        c += 1.575 * f
        f += 1
    return f


def run(start, m, dt=0.05, tmax=70.0):
    x, t, fired, rows = xp(100), 4.0, 0.0, []
    while t < tmax:
        fire = level(x) >= start
        x += (m if fire else 1) * base(floor_at(t)) * dt
        t += dt
        if fire:
            fired += BURN * dt
        rows.append((t, level(x), fired))
    return rows


def main():
    print("current pets runs (prestige 163, ~50 min): ~1.2 level-ups(100+)/min\n")
    print("prestige: level-ups(100+)/min, run minutes, Exp charges fired / supplied per run")
    for start in (100, 120):
        for m in (10, 15, 30):
            rows = run(start, m)
            cells = []
            for target in range(125, 156, 5):
                r = next((r for r in rows if r[1] >= target), None)
                if r:
                    cells.append(f"{target}: {(target - 100) / (r[0] + OVER):.2f} "
                                 f"{r[0]:.0f}m {r[2]:.0f}/{SUPPLY * (r[0] + OVER):.0f}")
            print(f"fire from L{start}, {m}x:  " + "  ".join(cells))


if __name__ == "__main__":
    main()
