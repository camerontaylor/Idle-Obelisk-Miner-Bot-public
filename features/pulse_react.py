# features/pulse_react.py - when the reactive Transmuter pulse taps
"""TRANSMUTE_HOLD_PULSE_TIMING react (docs/TRANSMUTE_REACT_PLAN.md): every rock
set gets the Transmuter's mark (our Fire tap) and Plenty's (auto-fire), then
dies at once by clicks, driven by the emulator's pushed frames.

`see` and `decide` are pure: a state and a frame, a sent input, a passed gate or
the time in, the state and the wanted action out. One time base, the monotonic
clock (`mono_of` converts a frame's wall-clock stamp). `run` is the loop around
them. It has no rules of its own about when an input is allowed: `refuse` and the
`send_*` functions come from features/transmute_hold.py, which also runs the full
gate before each call.
"""
import time
from collections import deque, namedtuple
from dataclasses import dataclass, replace
from typing import NamedTuple, Optional

from features.rock_frame import Seen

NO_TAG_S = 0.10          # an icon shows with the tap's effect: later than this the tap missed
DEAD_FRAMES = 2          # frames without an icon that make a tagged set dead (a click's flash hides them for one)
SETTLED_S = 0.06         # an untagged set with no further death for this long counts as dead
LATE_S = 0.10            # a refill this long after it was due was missed
LIFE_SLACK_S = 0.05
GATE_S = 1.0             # the full gate vouches for the screen this long
REGATE_S = 0.6           # ... and is run again after this long while nothing is wanted
FRAME_S = 0.02           # the loop looks at the clock this often without a frame
SEND_S = 0.012           # a frame drawn to our DOWN (measured median 8-11 ms)
TOUCH_GUESS_S = 0.045    # DOWN to its effect, while not measured (planning only, never prediction)
SILENT_S = 5.0           # back to the clock: armed this long without a refill or an icon
UNTAGGED_MAX = 10        # ... or this many sets in a row without a tag
FALLBACK_S = 60.0

Sent = namedtuple("Sent", "kind ts")        # an input went out: "fire" | "click", its DOWN
Gate = namedtuple("Gate", "ts")             # the full gate passed
Act = namedtuple("Act", "kind why at", defaults=(None,))
#   fire: why = refill | no tag | unseen | predicted      click: both | alone | blind
#   end: why = dead | off the mine | stream gap           wait: until `at`


def mono_of(ts):
    """A wall-clock time (the emulator's frame stamps) on the monotonic clock."""
    return ts - time.time() + time.monotonic()


class Rules(NamedTuple):
    """What the floor and the settings make of the rules, in seconds."""
    period: float                    # auto-fire
    refill: float                    # last death to the next set
    clicks: bool = False
    life: Optional[float] = None     # a set's life without clicks, where it is known
    predict: bool = False
    aim: float = 0.0                 # a predicted tap's effect, after the predicted refill
    touch: Optional[float] = None    # DOWN to effect, once measured

    @property
    def budget(self):                # a tagged set waits for Plenty at most this long after its refill
        return 0.3 / 1.25 * self.period


@dataclass(frozen=True)
class Rocks:
    """The rock set on screen."""
    since: float = float("inf")      # what is known starts here: nothing before the first frame
    refill: Optional[float] = None   # None: it stood before we looked
    fires: tuple = ()                # Fire DOWNs for this set
    unseen_tap: Optional[float] = None    # the last DOWN whose button press no frame has shown yet
    tag: Optional[float] = None
    landed: Optional[float] = None   # Plenty hit this set
    spare: bool = False              # tagged off the beat: let it die by itself
    bare: tuple = ()                 # frames without an icon since the last one with
    rise: Optional[float] = None     # the latest rock death
    dead: Optional[float] = None
    clicked: Optional[float] = None  # first click on it
    landing: Optional[float] = None  # the last auto landing, on any set
    pressed: Optional[bool] = None
    lost: str = "off the mine"       # why no input may go out before a new gate ("" when it may)
    gated: float = 0.0


def see(st, o):
    """The state after one frame."""
    if not o.on_mine or o.gap:
        return Rocks(since=o.ts, landing=st.landing, gated=st.gated, tag=o.ts if o.icons else None,
                     pressed=o.pressed, lost="stream gap" if o.on_mine else "off the mine")
    shows = o.pressed and st.pressed is False    # the button went down on this frame
    if o.pressed is not None:
        st = replace(st, pressed=o.pressed)
    if o.landing:                                # (one on the refill's own frame did not hit the new set)
        st = replace(st, landing=o.ts, landed=st.landed or (o.ts if st.dead is None else None))
    if o.refill:
        # a tap whose press showed on an earlier frame marked nothing; one that
        # shows now, or has not shown yet, counts for the new set
        tap = st.unseen_tap if st.unseen_tap and o.ts - st.unseen_tap < NO_TAG_S else None
        st = Rocks(since=o.ts, refill=o.ts, fires=(tap,) if tap else (), unseen_tap=tap,
                   landing=st.landing, pressed=st.pressed, lost=st.lost, gated=st.gated)
    if shows:
        st = replace(st, unseen_tap=None)
    if o.icons:
        if st.tag and st.dead is not None:       # icons after the death: a set whose refill was missed
            st = replace(st, since=o.ts, refill=None, tag=None, landed=None, spare=False, clicked=None, rise=None)
        return replace(st, tag=st.tag or o.ts, bare=(), dead=None)
    if st.tag:
        if o.icons == 0 and st.dead is None:
            bare = st.bare + (o.ts,)
            return replace(st, bare=bare, dead=bare[0] if len(bare) >= DEAD_FRAMES else None)
        return st
    if o.rise:
        return replace(st, rise=o.ts, dead=None)
    if st.rise and st.dead is None and o.ts - st.rise >= SETTLED_S:
        return replace(st, dead=st.rise)
    return st


def _next_landing(st, after, period):
    """The first auto landing after `after`, or None while none was seen."""
    if st.landing is None:
        return None
    return st.landing + ((after - st.landing) // period + 1) * period


def _in_step(st, died, k):
    """When a set first has room for the tag before Plenty again, if this one
    dies at `died` and every later one is clicked at its tag."""
    click = SEND_S + (k.touch or TOUCH_GUESS_S)
    tag = k.aim if k.predict and k.touch else click
    came = died + k.refill
    for _ in range(12):
        if tag <= _next_landing(st, came, k.period) - came <= k.budget:
            return came
        came += tag + click + k.refill           # tagged, then clicked
    return float("inf")


def _spare(st, now, k):
    """Let this set, just tagged, die by itself: that has the sets in step with Plenty
    sooner than clicking it now. Only where the life of a set is known and shorter
    than a period."""
    if not (k.clicks and k.life and k.life < k.period and st.refill and st.landing) or st.landed:
        return False
    died = st.refill + k.life
    if _next_landing(st, st.refill, k.period) < died:
        return True                              # Plenty still hits this one
    return _in_step(st, died, k) < _in_step(st, now + SEND_S + (k.touch or TOUCH_GUESS_S), k)


def _tagged(st, now, k):
    """A set that carries the tag: click it, or what it waits for."""
    if not k.clicks:
        return None
    if st.landed:
        return Act("click", "both")
    start = st.refill or st.tag
    due = _next_landing(st, start, k.period)
    if due is not None and due <= start + k.budget and now < start + k.budget:
        return None                              # Plenty comes first
    if st.spare and now < st.refill + k.life + LIFE_SLACK_S:
        return None
    return Act("click", "alone")


def _untagged(st, now, k):
    """Fire until the set carries the tag, twice at most."""
    if st.dead is not None and now < st.dead + k.refill + LATE_S:       # dark: the next set is on its way
        due = st.dead + k.refill + k.aim - (k.touch or 0.0)
        if not k.predict or k.touch is None or any(f > st.dead for f in st.fires) or now > due + LATE_S:
            return None
        return Act("fire", "predicted") if now >= due else Act("wait", "predicted", due)
    fires = st.fires if st.dead is None else tuple(f for f in st.fires if f > st.dead)
    if not fires:
        if st.dead is not None:
            return Act("fire", "unseen")
        if st.refill is not None:
            return Act("fire", "refill")
        return Act("fire", "unseen") if now >= st.since + k.refill else None
    if now - fires[-1] < NO_TAG_S or (st.dead is None and st.rise):
        return None
    if len(fires) < 2:
        return Act("fire", "no tag")
    return Act("click", "blind") if k.clicks else None


def decide(st, event, k):
    """(state, action or None) after `event`: a Seen, a Sent, a Gate or the time."""
    now = event if isinstance(event, float) else event.ts
    if isinstance(event, Seen):
        had = st.tag
        st = see(st, event)
        if st.tag and not had:
            st = replace(st, spare=_spare(st, now, k))
    elif isinstance(event, Sent):
        if event.kind == "fire":
            st = replace(st, fires=st.fires + (now,), unseen_tap=now)
        else:
            st = replace(st, clicked=st.clicked or now)
    elif isinstance(event, Gate):
        st = replace(st, gated=now, lost="")
    if st.lost:
        return st, Act("end", st.lost)
    if st.dead is not None and st.gated < st.dead:
        return st, Act("end", "dead")            # the full gate runs in the dark time
    if st.tag and st.dead is None:
        return st, _tagged(st, now, k)
    return st, _untagged(st, now, k)


# ------------------------------------------------------------------ the loop

class Memory:
    """What the loop keeps between two calls."""

    def __init__(self):
        self.st = Rocks()
        self.period = None
        self.refills = deque(maxlen=9)   # last death to refill
        self.lives = deque(maxlen=9)     # of sets nobody clicked
        self.untagged = 0
        self.sign = self.left = -1e9     # last refill or icon; when the last call returned

    def rules(self, period, clicks, life, predict, aim, touch):
        if self.period is None or abs(period - self.period) > 0.05 * self.period:
            self.period = period         # another floor's speed
            self.refills.clear()
            self.lives.clear()
        refill = sorted(self.refills)[len(self.refills) // 2] if self.refills else 0.8 * period
        if len(self.lives) >= 3:
            life = sorted(self.lives)[len(self.lives) // 2]
        return Rules(period, refill, clicks, life, predict, aim, touch)

    def learn(self, before, after):
        """From the state before and after one frame."""
        if after.lost:
            self.untagged = 0
        elif after.refill != before.refill and after.refill is not None:
            if before.dead is not None and 0.6 < (after.refill - before.dead) / (0.8 * self.period) < 1.4:
                self.refills.append(after.refill - before.dead)
            if before.refill is not None:
                self.untagged = 0 if before.tag else self.untagged + 1
        elif after.dead is not None and before.dead is None and after.tag and after.refill and not after.clicked:
            self.lives.append(after.dead - after.refill)


def run(watch, mem, k, gate, refuse, send, locked, free_at, mono=time.monotonic):
    """Follow the frames until the set is dead, something refuses, or the full
    gate, which passed on the frame of `gate`, should run again. Returns (why, whether
    the clock should take over)."""
    st, act, gated = mem.st, None, False
    away = mono() - mem.left > 0.5
    quiet_from = mono() if away else mem.sign

    def look(timeout):
        nonlocal st, act, gated, quiet_from
        for seen in watch.take(timeout):
            if not gated and seen.ts > gate:     # older frames cannot take the gate back
                (st, act), gated = decide(st, Gate(gate), k), True
            before = st
            st, act = decide(st, seen, k)
            mem.learn(before, st)
            if seen.refill or seen.icons:
                quiet_from = seen.ts
        if not gated:
            (st, act), gated = decide(st, Gate(gate), k), True
        st, act = decide(st, mono(), k)
    try:
        look(0)
        if away:
            mem.untagged = 0                     # sets that passed without us are no evidence
        while True:
            now = mono()
            if act is not None and act.kind == "end":
                return act.why, False
            if watch.error:
                return f"the frame stream ended: {watch.error}", True
            if now - quiet_from > SILENT_S:
                return f"no refill and no icon for {SILENT_S:.0f} s", True
            if mem.untagged >= UNTAGGED_MAX:
                mem.untagged = 0
                return f"{UNTAGGED_MAX} sets in a row without a tag", True
            if locked():
                return "action lock busy", False
            if act is None or act.kind == "wait":
                if act is None and now > gate + REGATE_S:
                    return "gate due", False
                look(min(FRAME_S, max(0.0, act.at - now)) if act else FRAME_S)
                continue
            free = free_at(act.kind)
            if free > now:                       # the gap after the last lift: spend it on frames
                look(min(FRAME_S, free - now))
                continue
            why = refuse()
            if why:
                return why, False

            def going():                         # a hold: still wanted, still allowed
                look(0)
                return act is not None and act.kind == "click" and not refuse()
            result, down = send(act, going)
            if result != "tapped":
                return result, False
            st, act = decide(st, Sent(act.kind, down), k)
            look(0)
    finally:
        mem.st, mem.left, mem.sign = st, mono(), quiet_from
