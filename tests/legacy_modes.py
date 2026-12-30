"""The old floor modes for tests that were written in their terms.

`floor_mode` is dissolved (docs/SIMPLIFY_PLAN.md S3b): a strategy carries the
parameters a mode stood for. Many tests describe a situation by the old mode's
name ("a progression run", "stars mode"); these helpers build the same
situation from the parameters, with the translation the store migration uses
(config.strategies.dissolve_floor_mode), so such a test still pins the
behaviour the mode had.
"""
from types import SimpleNamespace
from unittest import mock

from config import strategies
from features.policy import strategy as ps


def flags(mode):
    """The record fields the old `mode` stood for."""
    return {"star_after_climb": mode in strategies.LEGACY_CLIMB_FIRST,
            "star_park_follow": mode in strategies.LEGACY_PARK_FOLLOWS,
            "lowest_stone": mode == "platinize"}


def activities(mode, wanted):
    """`wanted` without the activities the old `mode` vetoed: star following
    in contracts and leveling, Deep Delve outside its three modes."""
    out = set(wanted)
    if mode in strategies.LEGACY_NO_STAR_FOLLOW:
        out.discard("star_follow")
    if mode not in strategies.LEGACY_DELVE:
        out.discard("delve")
    # `leveling` with the park on followed during the buff (the one branch).
    return frozenset(out)


def strategy(mode, wanted, name="deep", prestige="never", hold_floor=0, **kw):
    """A Strategy record for a situation named by an old floor mode."""
    fields = flags(mode)
    if mode == "leveling" and "star_park" in wanted:
        fields["star_park_follow"] = True
    return ps.Strategy(name=name, prestige=ps.Prestige(rule=prestige),
                       activities=activities(mode, wanted), hold_floor=hold_floor,
                       **fields, **kw)


def record(mode, **extra):
    """A stand-in for `strategy.current()` that only carries the mode's flags."""
    return SimpleNamespace(hold_floor=0, **flags(mode), **extra)


def floors_as(floors, mode):
    """One patcher that makes the floor code's two helpers answer as under the
    old `mode` (it replaces patching `floors.active_priority`)."""
    fields = flags(mode)
    return mock.patch.multiple(floors,
                               park_follows=lambda: fields["star_park_follow"],
                               climbs_first=lambda: fields["star_after_climb"])
