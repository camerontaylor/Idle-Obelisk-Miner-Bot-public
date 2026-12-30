"""Archaeology stat-split optimizer (wrapper around the IoM Arch Optimizer engine).

Procedure and background: docs/ARCHAEOLOGY.md, "How to Re-run the Optimization".

Needs a clone of https://github.com/lobogrande/IoM-Arch-Optimizer-Web (pure
Python, stdlib only; last used at commit 7de0f2d). Path: --engine, the
ARCH_OPTIMIZER environment variable, or ~/scratch/IoM-Arch-Optimizer-Web.

  python3 tools/arch_optimizer.py check                 # engine stats for CURRENT; compare with the game
  python3 tools/arch_optimizer.py search --jobs 4       # full grid of stat splits, then finalists
  python3 tools/arch_optimizer.py search --target reach  # splits most likely to set a new highest stage
  python3 tools/arch_optimizer.py --set 15=10 --card dirt1=2 compare 20/0/14/0/0 27/0/6/0/1
  python3 tools/arch_optimizer.py --from-game check      # profile from the bot's read (workflow arch_read)

--from-game (temp/archaeology/latest.json; --from-game-path PATH for another
file, both before the command; written by the bot's
"Archaeology: read stats" workflow, features/archaeology.py) replaces
ARCH_LEVEL, MAX_FLOOR, UPGRADES and CURRENT below with what the bot read;
AXOLOTL, BLOCK_BONKER, ARCH_ABILITY_CARD and CARDS stay hand-set (--game-cards
takes the read's card levels, now named by art in features/archaeology.read_cards;
reads from before that change are refused). `check` then also compares the
engine's stats with the stats popup values read.

Builds are Str/Agi/Per/Int/Luck. Offline analysis only: no ADB, no bot imports.
"""
import argparse
import json
import os
import random
import sys
import time
from multiprocessing import Pool

# --- Account profile: update from the game screens before every run -----------
READ_ON = "2026-12-26"
ARCH_LEVEL = 62        # Digsite: small number left of the XP bar (= total stat points)
MAX_FLOOR = 44         # Digsite: small number left of "Stage:" (highest stage)
# Upgrade rows (engine numbering, core/player.py UPGRADE_DEF) -> level on the Upgrades tab.
# Calibrated 2026-12-26 against the stats popup of the level-60 read: the five
# rows the reader identified (3, 4, 5, 30, 36) plus "every row the list does not
# show is maxed" reproduces all 21 comparable popup values exactly. The reader
# cannot name rows 37-45 yet, so their levels below come from the popup: super
# crit 11.90% fixes row 20 + row 37 at 25 + 9, exp mod gain 3.20x / chance 5.50%
# fixes row 38 at 2, ability instacharge 0.90% fixes row 39 at 3.
UPGRADES = {
    3: 25, 4: 6, 5: 13,  # gem rows: Max Stamina, Exp Gain, Fragment Gain / Loot Mod Chance (read)
    8: 3,              # Unlock New Ability (3/3)
    9: 25,             # Flat Damage +1 (common; hidden once maxed at 25)
    10: 25,            # Armor Penetration +1
    11: 25,            # Archaeology Exp Gain +2%
    13: 25,            # Crit Chance +0.25% / Crit Damage +1%
    14: 20,            # Max Stamina +2 / Stamina Mod Chance
    15: 20,            # Flat Damage +2 (rare)
    16: 10,            # Loot Mod Gain
    18: 15,            # Enrage Damage / Cooldown
    20: 25,            # Flat Damage +2 / Super Crit Chance +0.35% (epic)
    21: 20,            # Exp Gain +3% / Fragment Gain +2% (epic, stage 10)
    22: 10,            # Flurry Stamina Gain / Cooldown (epic, stage 11)
    23: 5,             # Max Stamina +4 / Stamina Mod Gain +1 (epic, stage 12)
    25: 5,             # Strength Skill Buff (common, stage 13)
    26: 5,             # Agility Skill Buff (stage 15)
    28: 15, 29: 10, 31: 10, 33: 5, 35: 5,   # stage 17-24 rows, all maxed and hidden
    30: 20,            # Crit Damage / Super Crit Damage (maxed 2026-12-26, hidden)
    36: 18,            # Damage +2% / Armor Penetration +3 (read, 18/20)
    37: 9,             # Super Crit Chance +0.35% / Ultra Crit Chance +1% (stage 28)
    38: 3,             # Exp Mod Gain +0.1 / Exp Mod Chance +0.1% (stage 30)
    39: 3,             # Ability Insta Chance +0.3% / Max Stamina +4 (stage 32)
    40: 0,             # Ultra Crit Damage / Stamina Mod Chance (stage 34)
    41: 1,             # Polychrome Archaeology Card Bonus +15% (bought 2026-12-26
                       # for 10k common; the owner's tooltip then read -50%/+50%,
                       # which is exactly the engine's 0.35 + u('F41'))
    42: 0, 43: 0, 44: 0, 45: 0,             # the other cap-1 rows, still 0/1
}
# Rows unlocked from highest stage 17 (wiki Ascension 0 table, oldid 35056):
# engine row -> (stage, cap, description). Not in UPGRADES above (level 0 in
# the engine) until the game shows them; --from-game passes the levels read
# (features/archaeology.py ROWS; 0 while the highest stage is below `stage`).
LATE_ROWS = {
    28: (17, 15, 'Archaeology Exp Gain +5% / Max Stamina +1% (legendary)'),
    29: (18, 10, 'Armor Penetration +2% / Ability Cooldown -1s (legendary)'),
    30: (20, 20, 'Crit Damage +2% / Super Crit Damage +2% (legendary)'),
    31: (20, 10, 'Quake Attacks +1 / Quake Cooldown -2s (legendary)'),
    33: (22, 5, 'Perception Skill Buff: Mod Chance +0.01% / Armor Pen +1 per Perception'),
    35: (24, 5, 'Intellect Skill Buff: Exp Gain +1% / Mod Chance +0.01% per Intellect'),
    36: (26, 20, 'Damage +2% / Armor Penetration +3'),
    37: (28, 20, 'Super Crit Chance +0.35% / Ultra Crit Chance +1%'),
    38: (30, 20, 'Exp Mod Gain +0.1 / Exp Mod Chance +0.1%'),
    39: (32, 20, 'Ability Insta Chance +0.3% / Max Stamina +4'),
    # Rows 40-45 were on the level-60 screen (the reader cannot name them yet);
    # their descriptions are read off that screen, their unlock stages are a guess
    # from the every-second-stage pattern and are NOT verified.
    40: (34, 20, 'Ultra Crit Damage +2% / Stamina Mod Chance +0.03%'),
    41: (36, 1, 'Polychrome Archaeology Card Bonus +15%'),
    42: (38, 1, 'Fragment Gain 1.25x'),
    43: (40, 1, 'Stamina Mod Gain +2'),
    44: (42, 1, 'All Mod Chances +1.50%'),
    45: (44, 1, 'Exp Gain 2.00x / All Stat Point Caps +5'),
}
AXOLOTL = 8           # Axolotl quest skin rank, -1 = not owned (2026-12-23: popup Fragment Gain 2.34x fits rank 8; 2026-12-20: arch_read popup Fragment Gain 2.55x fits rank 7; 2026-12-15: Fragment Gain 1.91x = (1.56 + 0.02) x 1.21; was 1.77x = rank 3 on 2026-12-13)
# Block cards: 1 = standard, 2 = gilded, 3 = polychrome, 4 = infernal
# (Ascension 1 only). The whole Archaeology row read in game 2026-12-26 from
# an agent-job capture: 15 cards, the frame colour giving the level and three
# `tap_seen` taps giving the names. The groups are UNEVEN - Dirt, Common and
# Rare have three tiers each, Epic, Legendary and Mythic only two - so a
# card's position does not give its name and must be re-read, not counted.
# The taps that pinned it: position 12 "Polychrome Tier 1 Legendary Arch
# Card", 13 "Standard Tier 2 Legendary", 15 "Standard Tier 2 Mythic".
# features/archaeology.read_cards now names cards by their art (cut templates);
# old read files carry positional names and are refused by --game-cards.
# Before this read the profile carried 7 cards and silently treated the other
# 8 as absent, which understated deep-block kill speed badly: adding them
# moved the best depth split from 0.22% of runs past stage 44 to 28.6%.
CARDS = {'dirt1': 3, 'dirt2': 3, 'dirt3': 3,
         'com1': 3, 'com2': 2, 'com3': 2,
         'rare1': 3, 'rare2': 1, 'rare3': 1,
         'epic1': 3, 'epic2': 2,   # epic2 gilded between 22:02 and 23:38 on 2026-12-26
         'epic3': 2,               # first seen 2026-12-28 (level 65, stage 53), gold
         'leg1': 3, 'leg2': 1,
         'leg3': 2,                # first seen 2026-12-29 (level 67, stage 57), gold
         'myth1': 2, 'myth2': 1,
         'myth3': 1}               # first seen 2026-12-29 17:28 (level 67, stage 60), silver
# Skill-tree "Block Bonker" nodes, hand-set (the game screens the bot reads do
# not show them). Engine externals 12/13/14: damage and max stamina +1% per
# level per highest stage, Speed Mod Gain +15 flat per level. Level 1 in each
# reproduces the 2026-12-24 popup exactly (damage 253, max stamina 244,
# Speed Mod Gain 25; 204/197/10 without them).
BLOCK_BONKER = {12: 1, 13: 1, 14: 1}
# "Arch Ability" misc card (engine external 20), ability cooldowns -3/-6/-10%
# at card level 1/2/3 (wiki Cards, Misc tab). -1 = not owned. Unverified: the
# stats popup does not show cooldowns.
ARCH_ABILITY_CARD = 2     # Gilded in game 2026-12-24 (-6%)
CURRENT = {'Str': 16, 'Agi': 21, 'Per': 0, 'Int': 0, 'Luck': 25}
# ------------------------------------------------------------------------------

STATS = ('Str', 'Agi', 'Per', 'Int', 'Luck')
CAP = {'Str': 50, 'Agi': 50, 'Per': 25, 'Int': 25, 'Luck': 25}
# Block fragment types (engine project_config.py 'ft'): 0 dirt, 1 common, 2 rare,
# 3 epic, 4 legendary, 5 mythic, 6 divine. Legendary and mythic are what the
# upgrade rows past stage 20 cost, so they are scored and reported as well.
TIER = {'common': 1, 'rare': 2, 'epic': 3, 'legendary': 4, 'mythic': 5}


GAME_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         'temp', 'archaeology', 'latest.json')


def profile_from_game(path, use_cards=False):
    """(profile dict, notes) from the bot's Archaeology read. The profile holds
    only the values that were read; the hand-set ones stay for the rest.
    use_cards refuses a read written before cards were named by art."""
    import json
    with open(os.path.expanduser(path)) as fh:
        data = json.load(fh)
    prof, notes = {}, []
    named_by_art = bool(data.get('cards_named_by_art'))
    if data.get('arch_level') is not None:
        prof['ARCH_LEVEL'] = int(data['arch_level'])
    if data.get('highest_stage') is not None:
        prof['MAX_FLOOR'] = int(data['highest_stage'])
    if data.get('engine_upgrades'):
        prof['UPGRADES'] = {int(k): int(v) for k, v in data['engine_upgrades'].items()}
        # Row 45 ("Exp Gain 2.00x, All Stat Point Caps +5") raises EVERY stat
        # point cap by 5. Without this the search would keep its hard-coded
        # bounds and silently never sample Luck 26-30 after the purchase, so
        # the advice "re-run the optimizer" would quietly return the old
        # answer (CodeRabbit on PR #190). CAP is dict-updated by
        # apply_profile, so the whole dict is rebuilt here, not patched.
        caps_up = 5 * int(prof['UPGRADES'].get(45, 0))
        if caps_up:
            prof['CAP'] = {stat: CAP[stat] + caps_up for stat in STATS}
            notes.append(f'row 45 bought: every stat point cap +{caps_up} '
                         + ', '.join(f'{s} {prof["CAP"][s]}' for s in STATS))
        late = {row: lv for row, lv in sorted(prof['UPGRADES'].items()) if row in LATE_ROWS and lv}
        if late:
            notes.append('stage 17+ rows read: ' + ', '.join(
                f"{row} {LATE_ROWS[row][2].split(' (')[0]} {lv}/{LATE_ROWS[row][1]}" for row, lv in late.items()))
    cards = {k: int(v) for k, v in (data.get('cards') or {}).items() if v is not None}
    if use_cards and not named_by_art:
        raise ValueError("this read file predates cards named by art (no cards_named_by_art marker); "
                         "its card names are positional. Run the Archaeology read again before --game-cards")
    if cards and use_cards:
        # A read whose card failures are in `failed` had no earlier read to
        # stand on, so its cards are short: the hand-set levels fill in for
        # what it could not name. Otherwise the read is the whole set and
        # replaces them (apply_profile).
        short = [f for f in data.get('failed') or [] if f.startswith(('card ', 'cards:'))]
        prof['CARDS'] = {**CARDS, **cards} if short else cards
        if short:
            notes.append("the read's cards are incomplete: hand-set levels kept for the cards it did not name")
    elif cards:
        if named_by_art:
            notes.append("the read's card levels are ignored; CARDS stays hand-set. --game-cards uses them")
        else:
            notes.append("old read: its card names are positional and ignored; CARDS stays hand-set. "
                         "--game-cards refuses this file; run a new read")
    if data.get('split'):
        prof['CURRENT'] = {k: int(v) for k, v in data['split'].items()}
    prof['READ_ON'] = f"{data.get('read_at', '?')} (game)"
    missing = [k for k in ('ARCH_LEVEL', 'MAX_FLOOR', 'UPGRADES', 'CARDS', 'CURRENT') if k not in prof]
    if missing:
        notes.append(f"not in the read, hand-set values kept: {', '.join(missing)}")
    if data.get('assumed_max'):
        notes.append(f"rows not on screen, counted as maxed: {data['assumed_max']}")
    if data.get('tentative_rows'):
        notes.append(f"rows matched by a loose pattern (check): {data['tentative_rows']}")
    for f in data.get('failed') or []:
        notes.append(f"not read: {f}")
    for f in data.get('card_failed') or []:
        notes.append(f"card not read, levels of {data.get('cards_read_at', '?')} kept: {f}")
    notes.append(f"AXOLOTL stays hand-set ({AXOLOTL}); the game screens do not show the skin rank")
    return prof, data.get('popup') or {}, notes


def apply_profile(prof):
    g = globals()
    for key, value in (prof or {}).items():
        if key == 'CARDS':
            # A read names every card the account owns, so its cards replace
            # the hand-set ones: a card absent from the read is not owned
            # there (review, PR #294: a read from before Mythic III would
            # otherwise be simulated with the default myth3).
            g[key].clear()
            g[key].update(value)
        elif isinstance(g.get(key), dict):
            g[key].update(value)       # entries the read missed keep their hand-set value
        else:
            g[key] = value


# (popup key, engine attribute, scale to the popup's unit)
POPUP_CHECK = (
    ('damage', 'damage', 1), ('max_stamina', 'max_sta', 1), ('armor_pen', 'armor_pen', 1),
    ('atk_speed', 'atk_spd', 1), ('crit_chance', 'crit_chance', 100), ('crit_damage', 'crit_dmg_mult', 1),
    ('super_crit_chance', 'super_crit_chance', 100), ('super_crit_damage', 'super_crit_dmg_mult', 1),
    ('ability_instacharge', 'ability_insta_charge', 100), ('gold_crosshair_chance', 'gold_crosshair_chance', 100),
    ('gold_crosshair_multi', 'gold_crosshair_mult', 1), ('exp_gain', 'exp_gain_mult', 1),
    ('fragment_gain', 'frag_loot_gain_mult', 1), ('exp_mod_chance', 'exp_mod_chance', 100),
    ('exp_mod_gain', 'exp_mod_gain', 1), ('loot_mod_chance', 'loot_mod_chance', 100),
    ('loot_mod_gain', 'loot_mod_gain', 1), ('speed_mod_chance', 'speed_mod_chance', 100),
    ('speed_mod_gain', 'speed_mod_gain', 1), ('speed_mod_atk_rate', 'speed_mod_attack_rate', 1),
    ('stamina_mod_chance', 'stamina_mod_chance', 100), ('stamina_mod_gain', 'stamina_mod_gain', 1),
)


def compare_popup(p, popup):
    """Lines comparing engine stats with the game's popup; mismatches marked."""
    out, bad, missing = [], 0, 0
    for key, attr, scale in POPUP_CHECK:
        if key not in popup:
            continue
        try:
            value = getattr(p, attr)
            value = (value() if callable(value) else value) * scale
        except Exception as exc:   # an engine without this stat
            out.append(f"  {key:22s} game {popup[key]:<8g} engine -  ({type(exc).__name__}, not compared)")
            missing += 1
            continue
        game = float(popup[key])
        off = abs(value - game) > max(0.011, 0.005 * abs(game))
        bad += off
        out.append(f"  {key:22s} game {game:<8g} engine {value:<10.4g}{'  MISMATCH' if off else ''}")
    if bad or missing:
        out.append(f"{bad} mismatch(es), {missing} value(s) not compared")
    else:
        out.append("engine matches every popup value read")
    return out


def load_engine(path, cards=None, ready=False, profile=None):
    apply_profile(profile)     # also runs in each pool worker (spawn start method)
    CARDS.update(cards or {})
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
    for row, level in BLOCK_BONKER.items():
        p.set_external_level(row, level)
    p.set_external_level(20, max(0, ARCH_ABILITY_CARD))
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
            f"rare {r['rare']:.4f}  common {r['common']:.4f}  epic {r['epic']:.5f}  "
            f"leg {r['legendary']:.5f}  myth {r['mythic']:.5f}  xp {r['xp']:.2f}  "
            f"stage {r['floor']:.2f} >{MAX_FLOOR} {r['reach']:.2%} max {r['top']}")


def _steps(hi, step):
    """0, step, 2*step ... up to `hi`, with `hi` itself always included.

    The endpoint matters because the caps are not all even: without it a
    step-2 grid stops Perception and Intellect at 24, every sampled stat is
    then even, and Luck - which takes the remainder - can only ever be even
    too. At 60 points that silently excludes every Luck-25 split, which is
    all of the good ones, and at the 175-point cap it leaves the grid empty
    (CodeRabbit on PR #181)."""
    out = list(range(0, hi + 1, step))
    if hi >= 0 and (not out or out[-1] != hi):
        out.append(hi)
    return out


def grid(points, step=1):
    """Every split of `points`, or a `step`-spaced sample of them (Luck takes
    the remainder; see _steps for why the cap endpoints are in the sample)."""
    for s in _steps(min(CAP['Str'], points), step):
        for a in _steps(min(CAP['Agi'], points - s), step):
            for p in _steps(min(CAP['Per'], points - s - a), step):
                for i in _steps(min(CAP['Int'], points - s - a - p), step):
                    luck = points - s - a - p - i
                    if luck <= CAP['Luck']:
                        yield dict(Str=s, Agi=a, Per=p, Int=i, Luck=luck)


def neighbours(build, radius):
    """Every split `radius` single-point moves or fewer from `build`, where a
    move takes one point off one stat and puts it on another. The point total
    is therefore unchanged. Used to re-walk a coarse grid's leaders at full
    resolution: a step-N grid can sit up to N-1 points off the summit in each
    stat, and damage breakpoints (a block dying in 4 hits instead of 5) do not
    show up at all between coarse samples."""
    seen = {fmt(build): dict(build)}
    edge = [build]
    for _ in range(radius):
        nxt = []
        for b in edge:
            for give in STATS:
                if b.get(give, 0) <= 0:
                    continue
                for take in STATS:
                    if take == give or b.get(take, 0) >= CAP[take]:
                        continue
                    n = dict(b)
                    n[give] -= 1
                    n[take] = n.get(take, 0) + 1
                    key = fmt(n)
                    if key not in seen:
                        seen[key] = n
                        nxt.append(n)
        edge = nxt
    return list(seen.values())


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
    ap.add_argument('--from-game', action='store_true',
                    help='take the profile from the bot\'s Archaeology read (temp/archaeology/latest.json)')
    ap.add_argument('--from-game-path', default=None, metavar='PATH',
                    help='like --from-game, from another read file')
    ap.add_argument('--game-cards', action='store_true',
                    help="use the read's card levels (named by art; old positional reads are refused)")
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('check')
    s = sub.add_parser('search')
    s.add_argument('--target', action='append', choices=list(TIER) + ['xp', 'floor', 'reach'],
                   help='rank by this metric; repeat for several (default rare). The first\n'
                        'pass is the same for all of them, so asking for two costs one pass')
    s.add_argument('--points', type=int, default=None, help='stat points (default ARCH_LEVEL)')
    s.add_argument('--runs', type=int, default=60, help='runs per split, first pass')
    s.add_argument('--step', type=int, default=1, metavar='N',
                   help='first pass walks every Nth point of each stat (default 1 = every split). '
                        'A coarse pass needs --radius to find the summit between its samples')
    s.add_argument('--radius', type=int, default=0, metavar='R',
                   help='after a coarse first pass, re-walk every split within R single-point '
                        'moves of its leaders, at full resolution (default 0 = no refine pass)')
    s.add_argument('--refine-top', type=int, default=20, metavar='N',
                   help='leaders per target whose neighbourhood the refine pass walks (default 20)')
    s.add_argument('--refine-runs', type=int, default=200, metavar='N',
                   help='runs per split in the refine pass (default 200)')
    s.add_argument('--top', type=int, default=40)
    s.add_argument('--final-runs', type=int, default=3000)
    s.add_argument('--jobs', type=int, default=4)
    s.add_argument('--json', default=None, metavar='PATH',
                   help='also write the finalists to PATH as JSON (the dashboard reads this)')
    c = sub.add_parser('compare')
    c.add_argument('builds', nargs='+', type=parse_build)
    c.add_argument('--runs', type=int, default=20000)
    args = ap.parse_args()
    upg = {int(k): int(v) for k, v in (x.split('=') for x in args.set)}
    cards = {k: int(v) for k, v in (x.split('=') for x in args.card)}
    prof, popup = None, {}
    game_file = args.from_game_path or (GAME_FILE if args.from_game else None)
    if game_file:
        try:
            prof, popup, notes = profile_from_game(game_file, args.game_cards)
        except ValueError as exc:
            ap.error(str(exc))
        print(f"profile from {game_file}:")
        for note in notes:
            print(f"  note: {note}")
    load_engine(args.engine, cards, args.abilities_ready, prof)

    if args.cmd == 'check':
        p = make(CURRENT, upg)
        print(f"profile read {READ_ON}: level {ARCH_LEVEL}, highest stage {MAX_FLOOR}, current {fmt(CURRENT)}"
              f" ({sum(CURRENT.values())} of {ARCH_LEVEL} points)")
        print(f"damage {p.damage:.0f}  max stamina {p.max_sta:.0f}  armor pen {p.armor_pen}  crit {p.crit_chance:.4f}"
              f"  crit dmg x{p.crit_dmg_mult:.2f}  fragment gain x{p.frag_loot_gain_mult:.2f}"
              f"  exp gain x{p.exp_gain_mult:.2f}  loot mod {p.loot_mod_chance:.4f}")
        if popup:
            print("engine vs the game's stats popup:")
            for text in compare_popup(p, popup):
                print(text)
            if popup.get('fragment_gain') and AXOLOTL >= 0:
                # Axolotl skin: fragment gain x(1 + 0.03 x (rank + 1)); the only hand-set input left
                base = p.frag_loot_gain_mult / (1 + 0.03 * (AXOLOTL + 1))
                rank = (popup['fragment_gain'] / base - 1) / 0.03 - 1
                if abs(rank - AXOLOTL) >= 0.5:
                    print(f"fragment gain fits AXOLOTL = {rank:.1f} (set {AXOLOTL}); update AXOLOTL if the rank changed")
                    if abs(rank - round(rank)) > 0.15:
                        # A rank is a whole number. 10.8 on 2026-12-29 was a x1.066
                        # factor that fits no rank (10 is x1.047, 11 x1.071).
                        print(f"  {rank:.1f} is not a whole rank: another fragment-gain multiplier "
                              "changed, not (only) the skin; setting AXOLOTL would hide it")
        print(line('current', CURRENT, evaluate(CURRENT, 2000, 21, upg), upg))
    elif args.cmd == 'search':
        targets = args.target or ['rare']
        points = args.points or ARCH_LEVEL
        builds = list(grid(points, args.step))
        t0 = time.time()
        step_note = f" (every {args.step}th point)" if args.step > 1 else ""
        print(f"{len(builds)} splits of {points} points{step_note} x {args.runs} runs, "
              f"{args.jobs} jobs", flush=True)

        def leaders(scored, per_target, pool_seen=None):
            """The union of each target's best `per_target` builds."""
            out, seen = [], set(pool_seen or ())
            for target in targets:
                scored.sort(key=lambda x: -x[1][target])
                for b, _ in scored[:per_target]:
                    if fmt(b) not in seen:
                        seen.add(fmt(b))
                        out.append(b)
            return out

        with Pool(args.jobs, load_engine, (args.engine, cards, args.abilities_ready, prof)) as pool:
            first = pool.map(_job, [(b, args.runs, 7, upg) for b in builds], chunksize=64)
            if args.radius:
                near, seen = [], set()
                for b in leaders(first, args.refine_top):
                    for n in neighbours(b, args.radius):
                        if fmt(n) not in seen:
                            seen.add(fmt(n))
                            near.append(n)
                print(f"refine: {len(near)} splits within {args.radius} move(s) of the coarse "
                      f"leaders x {args.refine_runs} runs ({time.time() - t0:.0f} s so far)", flush=True)
                first = pool.map(_job, [(b, args.refine_runs, 9, upg) for b in near])
            top = leaders(first, args.top)
            final = pool.map(_job, [(b, args.final_runs, 11, upg) for b in top])
        print(f"done in {time.time() - t0:.0f} s; {len(top)} finalist(s) re-run with "
              f"{args.final_runs} runs:")
        best = {}
        for target in targets:
            final.sort(key=lambda x: -x[1][target])
            best[target] = [{'split': b, 'build': fmt(b), 'rates': r} for b, r in final[:15]]
            print(f"-- by {target}:")
            for b, r in final[:15]:
                print(line(fmt(b), b, r, upg))
        print("Confirm the leaders (and current) with: compare <builds> (20,000 runs each)")
        if args.json:
            # The same table a human reads, for the dashboard (features/arch_search.py).
            # Written last and in one go, so a half-finished search leaves no file to
            # mistake for a result.
            with open(os.path.expanduser(args.json), 'w') as fh:
                json.dump({'version': 1, 'at': time.strftime('%Y-%m-%dT%H:%M:%S'),
                           'points': points, 'arch_level': ARCH_LEVEL, 'max_floor': MAX_FLOOR,
                           'read_on': READ_ON,
                           'from_game': bool(args.from_game or args.from_game_path),
                           'runs': args.runs, 'final_runs': args.final_runs,
                           'seconds': round(time.time() - t0, 1),
                           'current': {'split': CURRENT, 'build': fmt(CURRENT)},
                           'targets': targets, 'best': best}, fh, indent=2)
            print(f"wrote {args.json}")
    else:
        with Pool(min(len(args.builds), os.cpu_count() or 1, 4), load_engine,
                  (args.engine, cards, args.abilities_ready, prof)) as pool:
            res = pool.map(_job, [(b, args.runs, 21, upg) for b in args.builds])
        for b, r in res:
            print(line(fmt(b), b, r, upg))


if __name__ == '__main__':
    main()
