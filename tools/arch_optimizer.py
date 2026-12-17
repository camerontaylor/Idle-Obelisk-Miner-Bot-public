"""Archaeology stat-split optimizer (wrapper around the IoM Arch Optimizer engine).

Procedure and background: docs/ARCHAEOLOGY.md, "How to Re-run the Optimization".

Needs a clone of https://github.com/lobogrande/IoM-Arch-Optimizer-Web (pure
Python, stdlib only; last used at commit 7de0f2d). Path: --engine, the
ARCH_OPTIMIZER environment variable, or ~/scratch/IoM-Arch-Optimizer-Web.

  python3 tools/arch_optimizer.py check                 # engine stats for CURRENT; compare with the game
  python3 tools/arch_optimizer.py search --jobs 4       # full grid of stat splits, then finalists
  python3 tools/arch_optimizer.py search --target reach  # splits most likely to set a new highest stage
  python3 tools/arch_optimizer.py --set 15=10 --card dirt1=2 compare 20/0/14/0/0 27/0/6/0/1

Builds are Str/Agi/Per/Int/Luck. Offline analysis only: no ADB, no bot imports.
"""
import argparse
import os
import random
import sys
import time
from multiprocessing import Pool

# --- Account profile: update from the game screens before every run -----------
READ_ON = "2026-12-18"
ARCH_LEVEL = 42        # Digsite: small number left of the XP bar (= total stat points)
MAX_FLOOR = 14         # Digsite: small number left of "Stage:" (highest stage)
# Upgrade rows (engine numbering, core/player.py UPGRADE_DEF) -> level on the Upgrades tab.
UPGRADES = {
    3: 0, 4: 0, 5: 1,  # gem rows: Max Stamina, Exp Gain, Fragment Gain / Loot Mod Chance
    8: 3,              # Unlock New Ability (3/3)
    9: 25,             # Flat Damage +1 (common; hidden once maxed at 25)
    10: 25,            # Armor Penetration +1
    11: 25,            # Archaeology Exp Gain +2% (maxed; stats panel Exp Gain 1.50x)
    13: 25,            # Crit Chance +0.25% / Crit Damage +1%
    14: 20,            # Max Stamina +2 / Stamina Mod Chance
    15: 20,            # Flat Damage +2 (rare)
    16: 10,            # Loot Mod Gain (stats panel Loot Mod Gain 5x = 2 + 0.3 x 10)
    18: 11,            # Enrage Damage / Cooldown
    20: 14,            # Flat Damage +2 / Super Crit Chance +0.35% (epic)
    21: 7,             # Exp Gain +3% / Fragment Gain +2% (epic, stage 10)
    22: 1,             # Flurry Stamina Gain / Cooldown (epic, stage 11)
    23: 0,             # Max Stamina +4 / Stamina Mod Gain +1 (epic, stage 12)
    25: 3,             # Strength Skill Buff (common, stage 13)
}
AXOLOTL = 6           # Axolotl quest skin rank, -1 = not owned (inferred 2026-12-15: Fragment Gain 1.91x = (1.56 + 0.02) x 1.21; was 1.77x = rank 3 on 2026-12-13)
CARDS = {'dirt1': 3, 'com1': 2, 'rare1': 2, 'epic1': 1}   # block cards: 1 = owned, 2 = gilded, 3 = polychrome (2026-12-18: dirt polychrome, epic found)
CURRENT = {'Str': 14, 'Agi': 25, 'Per': 0, 'Int': 0, 'Luck': 3}
# ------------------------------------------------------------------------------

STATS = ('Str', 'Agi', 'Per', 'Int', 'Luck')
CAP = {'Str': 50, 'Agi': 50, 'Per': 25, 'Int': 25, 'Luck': 25}
TIER = {'common': 1, 'rare': 2, 'epic': 3}


def load_engine(path, cards=None, ready=False):
    CARDS.update(cards or {})  # also runs in each pool worker (spawn start method)
    sys.path.insert(0, os.path.join(os.path.expanduser(path), 'public'))
    global Player, CombatSimulator
    from core.player import Player
    from engine.combat_loop import CombatSimulator
    if not ready:
        _random_ability_phase()


def _random_ability_phase():
    """Start each run with ability cooldowns at a random point.

    The engine starts every run with Enrage, Flurry and Quake ready. In game they
    are not reset between runs (owner, 2026-12-17), so a run starts at an arbitrary
    point in each cooldown. --abilities-ready restores the engine's behaviour."""
    from core.skills import SkillManager
    init = SkillManager.__init__
    if getattr(init, '_random_phase', False):
        return

    def patched(self, player, skill_cache=None):
        init(self, player, skill_cache)
        self.enrage_cd = random.uniform(0, self.enrage_cd_max)
        self.flurry_cd = random.uniform(0, self.flurry_cd_max)
        self.quake_cd = random.uniform(0, self.quake_cd_max)
    patched._random_phase = True
    SkillManager.__init__ = patched


def make(stats, upgrades=None):
    p = Player()
    p.arch_level, p.current_max_floor = ARCH_LEVEL, MAX_FLOOR
    for k in STATS:
        p.base_stats[k] = stats.get(k, 0)
    for row, level in {**UPGRADES, **(upgrades or {})}.items():
        p.set_upgrade_level(row, level)
    p.set_external_level(5, AXOLOTL)  # Axolotl: fragment gain x(1 + 0.03 x (rank + 1))
    for row in (6, 7):  # Dino pet skins not owned (engine default 0 = owned at rank 0)
        p.set_external_level(row, -1)
    for card, level in CARDS.items():
        p.set_card_level(card, level)
    return p


def evaluate(stats, runs, seed, upgrades=None):
    """Per-minute rates averaged over `runs` simulated runs."""
    random.seed(seed)
    t = xp = 0.0
    frags = {}
    floors = reach = top = 0
    for _ in range(runs):
        r = CombatSimulator(make(stats, upgrades)).run_simulation()
        t += r.total_time
        xp += r.total_xp
        floors += r.highest_floor
        reach += r.highest_floor > MAX_FLOOR
        top = max(top, r.highest_floor)
        for k, v in r.total_frags.items():
            frags[k] = frags.get(k, 0) + v
    m = t / 60
    # floor: mean deepest stage entered; reach: share of runs that enter a stage past
    # MAX_FLOOR (a new highest stage, which unlocks upgrade rows); top: deepest seen.
    out = {'xp': xp / m, 'floor': floors / runs, 'reach': reach / runs, 'top': top}
    for name, k in TIER.items():
        out[name] = frags.get(k, 0) / m
    return out


def parse_build(text):
    vals = [int(v) for v in text.split('/')]
    if len(vals) != 5:
        raise argparse.ArgumentTypeError('build must be Str/Agi/Per/Int/Luck')
    return dict(zip(STATS, vals))


def fmt(stats):
    return '/'.join(str(stats.get(k, 0)) for k in STATS)


def line(label, stats, r, upgrades=None):
    p = make(stats, upgrades)
    return (f"{label:16s} dmg {p.damage:4.0f} crit {p.crit_chance:.3f} sta {p.max_sta:4.0f}  "
            f"rare {r['rare']:.4f}  common {r['common']:.4f}  epic {r['epic']:.5f}  xp {r['xp']:.2f}  "
            f"stage {r['floor']:.2f} >{MAX_FLOOR} {r['reach']:.2%} max {r['top']}")


def grid(points):
    for s in range(0, min(CAP['Str'], points) + 1):
        for a in range(0, min(CAP['Agi'], points - s) + 1):
            for p in range(0, min(CAP['Per'], points - s - a) + 1):
                for i in range(0, min(CAP['Int'], points - s - a - p) + 1):
                    luck = points - s - a - p - i
                    if luck <= CAP['Luck']:
                        yield dict(Str=s, Agi=a, Per=p, Int=i, Luck=luck)


def _job(args):
    stats, runs, seed, upgrades = args
    return stats, evaluate(stats, runs, seed, upgrades)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--engine', default=os.environ.get('ARCH_OPTIMIZER', '~/scratch/IoM-Arch-Optimizer-Web'))
    ap.add_argument('--set', action='append', default=[], metavar='ROW=LEVEL',
                    help='override an upgrade row for this run, e.g. 15=10 (Flat Damage +2 level 10)')
    ap.add_argument('--abilities-ready', action='store_true',
                    help="engine default: abilities ready at the start of every run (not the game's behaviour)")
    ap.add_argument('--card', action='append', default=[], metavar='CARD=LEVEL',
                    help='override a block card for this run, e.g. dirt1=2 (gilded)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('check')
    s = sub.add_parser('search')
    s.add_argument('--target', choices=list(TIER) + ['xp', 'floor', 'reach'], default='rare')
    s.add_argument('--points', type=int, default=None, help='stat points (default ARCH_LEVEL)')
    s.add_argument('--runs', type=int, default=60, help='runs per split, first pass')
    s.add_argument('--top', type=int, default=40)
    s.add_argument('--final-runs', type=int, default=3000)
    s.add_argument('--jobs', type=int, default=4)
    c = sub.add_parser('compare')
    c.add_argument('builds', nargs='+', type=parse_build)
    c.add_argument('--runs', type=int, default=20000)
    args = ap.parse_args()
    upg = {int(k): int(v) for k, v in (x.split('=') for x in args.set)}
    cards = {k: int(v) for k, v in (x.split('=') for x in args.card)}
    load_engine(args.engine, cards, args.abilities_ready)

    if args.cmd == 'check':
        p = make(CURRENT, upg)
        print(f"profile read {READ_ON}: level {ARCH_LEVEL}, highest stage {MAX_FLOOR}, current {fmt(CURRENT)}"
              f" ({sum(CURRENT.values())} of {ARCH_LEVEL} points)")
        print(f"damage {p.damage:.0f}  max stamina {p.max_sta:.0f}  armor pen {p.armor_pen}  crit {p.crit_chance:.4f}"
              f"  crit dmg x{p.crit_dmg_mult:.2f}  fragment gain x{p.frag_loot_gain_mult:.2f}"
              f"  exp gain x{p.exp_gain_mult:.2f}  loot mod {p.loot_mod_chance:.4f}")
        print(line('current', CURRENT, evaluate(CURRENT, 2000, 21, upg), upg))
    elif args.cmd == 'search':
        points = args.points or ARCH_LEVEL
        builds = list(grid(points))
        t0 = time.time()
        print(f"{len(builds)} splits of {points} points x {args.runs} runs, {args.jobs} jobs", flush=True)
        with Pool(args.jobs, load_engine, (args.engine, cards, args.abilities_ready)) as pool:
            first = pool.map(_job, [(b, args.runs, 7, upg) for b in builds], chunksize=64)
            first.sort(key=lambda x: -x[1][args.target])
            top = [b for b, _ in first[:args.top]]
            final = pool.map(_job, [(b, args.final_runs, 11, upg) for b in top])
        final.sort(key=lambda x: -x[1][args.target])
        print(f"done in {time.time() - t0:.0f} s; top {args.top} re-run with {args.final_runs} runs:")
        for b, r in final[:15]:
            print(line(fmt(b), b, r, upg))
        print("Confirm the leaders (and current) with: compare <builds> (20,000 runs each)")
    else:
        with Pool(min(len(args.builds), os.cpu_count() or 1, 4), load_engine, (args.engine, cards, args.abilities_ready)) as pool:
            res = pool.map(_job, [(b, args.runs, 21, upg) for b in args.builds])
        for b, r in res:
            print(line(fmt(b), b, r, upg))


if __name__ == '__main__':
    main()
