# features/pulse_react.py - when the reactive Transmuter pulse taps
"""TRANSMUTE_HOLD_PULSE_TIMING react (docs/TRANSMUTE_REACT_PLAN.md): every rock
set gets the Transmuter's mark (our Fire tap) and Plenty's (auto-fire), then
dies at once by clicks timed to Plenty's landing, driven by the emulator's pushed frames.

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

from features.hold_phase import refill_s
from features.rock_frame import Seen

NO_TAG_S = 0.10          # a tap without a sign of its press missed, this long after its DOWN at the latest
PRESS_MIN_S = 0.03       # no press shows, and no tap takes effect, sooner after its DOWN (median 41-45 ms)
REPEAT_S = 2 / 60        # ... or this long after the touch delay's p95
DEAD_FRAMES = 2          # frames without an icon that make a tagged set dead (a click's flash hides them for one)
SETTLED_S = 0.06         # an untagged set with no further death for this long counts as dead
BIG_RISE = 0.0185        # dark share: a rise this large is rocks dying, whenever it comes
STEP_S = (0.058, 0.19)   # ... a smaller one is the set's last rocks only this long after the one before
LATE_SET = 1 / 4         # a set back within this share of a period after a landing is clicked away at once
LATE_S = 0.10            # a refill this long after it was due was missed
UNREAD_PERIODS = 2.2     # no landing seen for this long: a live set is clicked anyway
GATE_S = 1.0             # the full gate vouches for the screen this long
REGATE_S = 0.6           # ... and is run again after this long while nothing is wanted
FRAME_S = 0.02           # the loop looks at the clock this often without a frame
SILENT_S = 5.0           # back to the clock: armed this long without a refill or an icon
UNTAGGED_MAX = 10        # ... or this many sets in a row without a tag
FALLBACK_S = 60.0
REFILLS = 15             # last death to refill, kept of tagged sets
REFILLS_MIN = 5          # ... fewer than this: the model (hold_phase.refill_s)
REFILL_SHARE = 0.8       # ... the estimate is this percentile
REFILL_OFF_S = 2.5 / 60  # ... without the values further than this from the median

Sent = namedtuple("Sent", "kind ts")        # an input went out: "fire" | "click", its DOWN
Gate = namedtuple("Gate", "ts")             # the full gate passed
Act = namedtuple("Act", "kind why at", defaults=(None,))
#   fire: why = refill | no tag | unseen | predicted      click: tagged | blind | unread | late
#   end: why = dead | off the mine | stream gap           wait: until `at`


def mono_of(ts):
    """A wall-clock time (the emulator's frame stamps) on the monotonic clock."""
    return ts - time.time() + time.monotonic()


class Rules(NamedTuple):
    """What the floor and the settings make of the rules, in seconds."""
    period: float                    # auto-fire
    refill: float                    # last death to the next set
    clicks: bool = False
    predict: bool = False
    aim: float = 0.0                 # a predicted tap's effect, after the predicted refill
    touch: Optional[float] = None    # DOWN to effect, once measured
    click_aim: float = 0.0           # the first click's effect, after the predicted landing
    repeat: float = NO_TAG_S         # a tap whose press no frame has shown is repeated after this


@dataclass(frozen=True)
class Rocks:
    """The rock set on screen."""
    since: float = float("inf")      # what is known starts here: nothing before the first frame
    refill: Optional[float] = None   # None: it stood before we looked
    fires: tuple = ()                # Fire DOWNs for this set
    unseen_tap: Optional[float] = None    # the last DOWN whose button press no frame has shown yet
    shown: Optional[float] = None    # the frame that showed the press of this set's last Fire tap
    missed: bool = False             # ... and the frame after it had no icon either
    tag: Optional[float] = None
    landed: Optional[float] = None   # Plenty hit this set
    bare: tuple = ()                 # frames without an icon since the last one with
    rise: Optional[float] = None     # the latest rock death
    dead: Optional[float] = None
    clicked: Optional[float] = None  # the click that should clear a late set
    landing: Optional[float] = None  # the last auto landing, on any set
    pressed: Optional[bool] = None
    lost: str = "off the mine"       # why no input may go out before a new gate ("" when it may)
    gated: float = 0.0


def see(st, o):
    """The state after one frame."""
    if not o.on_mine or o.gap:
        return Rocks(since=o.ts, landing=st.landing, gated=st.gated, tag=o.ts if o.icons else None,
                     pressed=o.pressed, lost="stream gap" if o.on_mine else "off the mine")
    # the button went down on this frame, and not for a tap before the last one
    shows = bool(o.pressed and st.pressed is False and st.unseen_tap and o.ts - st.unseen_tap >= PRESS_MIN_S)
    if o.pressed is not None:
        st = replace(st, pressed=o.pressed)
    if o.landing:                                # (one on the refill's own frame did not hit the new set)
        st = replace(st, landing=o.ts, landed=st.landed or (o.ts if st.dead is None else None))
    if o.refill:
        # a tap whose press showed on an earlier frame, or on this one, marked nothing (0 of 9
        # on clips; else the icon is here too); one not shown yet counts for the new set
        tap = st.unseen_tap if st.unseen_tap and not shows and o.ts - st.unseen_tap < NO_TAG_S else None
        ungated = st.dead is not None and st.gated < st.dead     # both in one batch of frames
        st = Rocks(since=o.ts, refill=o.ts, fires=(tap,) if tap else (), unseen_tap=tap, landing=st.landing,
                   pressed=st.pressed, lost=st.lost or ("dead" if ungated else ""), gated=st.gated)
    elif shows:
        st = replace(st, shown=o.ts, unseen_tap=None)
    elif st.shown and o.icons == 0:
        st = replace(st, missed=True)            # an icon comes on the press's own frame, if at all
    if o.icons:
        if st.tag and st.dead is not None:       # icons after the death: a set whose refill was missed
            st = replace(st, since=o.ts, refill=None, tag=None, landed=None, rise=None)
        return replace(st, tag=st.tag or o.ts, bare=(), dead=None)
    if st.tag:
        if o.icons == 0 and st.dead is None:
            bare = st.bare + (o.ts,)
            return replace(st, bare=bare, dead=bare[0] if len(bare) >= DEAD_FRAMES else None)
        return st
    if o.rise and (st.rise is None or o.rise >= BIG_RISE or STEP_S[0] <= o.ts - st.rise <= STEP_S[1]):
        return replace(st, rise=o.ts, dead=None)     # (any other is a dead vein portal's flicker)
    if st.rise and st.dead is None and o.ts - st.rise >= SETTLED_S:
        return replace(st, dead=st.rise)
    return st


def _click(st, now, k, why):
    """Clicks belong to a landing: they start so that the first one takes effect just
    after Plenty's, and go on until the set is dead. So the next set is back well
    before the next landing, whatever went wrong with this one; a click off the beat
    would shift every set after it."""
    if not k.clicks:
        return None
    if st.landed and st.dead is None:
        return Act("click", why)
    start = st.dead or st.refill or st.since
    if now - max(start, st.landing or 0.0) > UNREAD_PERIODS * k.period:
        return Act("click", "unread")
    if st.landing is None or k.touch is None:
        return None
    landing = st.landing + ((start - st.landing) // k.period + 1) * k.period     # the first on this set
    down = landing + k.click_aim - k.touch
    return Act("click", why) if now >= down else Act("wait", why, down)


def _untagged(st, now, k):
    """Fire until the set carries the tag, twice at most; then it is clicked without."""
    if st.dead is not None and now < st.dead + k.refill + LATE_S:       # dark: the next set is on its way
        due = st.dead + k.refill + k.aim - (k.touch or 0.0)
        # the death of an untagged set is not known well enough: its successor is taken on sight
        if (not k.predict or not st.tag or k.touch is None or any(f > st.dead for f in st.fires)
                or now > due + LATE_S):
            return None
        return Act("fire", "predicted") if now >= due else Act("wait", "predicted", due)
    fires = st.fires if st.dead is None else tuple(f for f in st.fires if f > st.dead)
    if not fires:
        if st.dead is not None:
            return Act("fire", "unseen")
        if st.refill is not None:
            return Act("fire", "refill")
        return Act("fire", "unseen") if now >= st.since + k.refill else None
    if not (st.missed and st.dead is None) and now - fires[-1] < (NO_TAG_S if st.shown else k.repeat):
        return None
    if len(fires) < 2 and not (st.dead is None and st.rise):
        return Act("fire", "no tag")
    return _click(st, now, k, "blind")


def _late(st, k):
    """Back just after a landing: left alone such a set dies long before the next one, and
    the sets drift only slowly back. Killed on sight, the next comes earlier than it did."""
    return (k.clicks and st.dead is None and st.landed is None and st.refill and st.landing
            and st.refill - st.landing <= LATE_SET * k.period)


def decide(st, event, k):
    """(state, action or None) after `event`: a Seen, a Sent, a Gate or the time."""
    now = event if isinstance(event, float) else event.ts
    if isinstance(event, Seen):
        st = see(st, event)
    elif isinstance(event, Sent):
        if event.kind == "fire":
            st = replace(st, fires=st.fires + (now,), unseen_tap=now, shown=None, missed=False)
        else:
            st = replace(st, clicked=st.clicked or now)
    elif isinstance(event, Gate):
        st = replace(st, gated=now, lost="")
    if st.lost:
        return st, Act("end", st.lost)
    if st.dead is not None and st.gated < st.dead:
        return st, Act("end", "dead")            # the full gate runs in the dark time
    if _late(st, k):
        if st.clicked is None:
            return st, Act("click", "late")
        if now - st.clicked < NO_TAG_S:
            return st, None                      # does it survive? then as any other set
    if st.tag and st.dead is None:
        return st, _click(st, now, k, "tagged")
    return st, _untagged(st, now, k)


# ------------------------------------------------------------------ the loop

def repeat_after(p95):
    """Rules.repeat from the touch delay's 95th percentile (None: not measured)."""
    return NO_TAG_S if p95 is None else min(NO_TAG_S, p95 + REPEAT_S)


class Memory:
    """What the loop keeps between two calls."""

    def __init__(self):
        self.st = Rocks()
        self.period = None
        self.learned = None                      # the period the refills were learned at
        self.refills = deque(maxlen=REFILLS)     # last death to refill, after tagged sets
        self.untagged = 0
        self.sign = self.left = -1e9     # last refill or icon; when the last call returned

    def rules(self, period, **settings):
        if self.learned is None or abs(period - self.learned) > 0.05 * self.learned:
            self.learned = period        # another floor's speed
            self.refills.clear()
        self.period = period             # a small change still moves the estimate
        return Rules(period, self.refill(), **settings)

    def refill(self):
        """When to count on the next set. The refill comes a whole number of frames after
        the death, on floor 90 33 or 34 of them, and a tap one frame early marks nothing
        while one frame late costs 17 ms: so the later arrival, not the median."""
        if len(self.refills) < REFILLS_MIN:
            return refill_s(self.period)
        median = sorted(self.refills)[len(self.refills) // 2]
        near = sorted(r for r in self.refills if abs(r - median) <= REFILL_OFF_S)
        return near[min(len(near) - 1, int(REFILL_SHARE * len(near)))]

    def learn(self, before, after):
        """From the state before and after one frame."""
        if after.lost:
            self.untagged = 0
        elif after.refill != before.refill and after.refill is not None:
            if (before.tag and before.dead is not None
                    and 0.6 < (after.refill - before.dead) / refill_s(self.period) < 1.4):
                self.refills.append(after.refill - before.dead)
            if before.refill is not None:
                self.untagged = 0 if before.tag else self.untagged + 1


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
            # these two first: a detector that never agrees with the gate ends every call
            if watch.error:
                return f"the frame stream ended: {watch.error}", True
            if now - watch.last_seen > SILENT_S:      # hung without an error
                return f"no frame for {SILENT_S:.0f} s", True
            if now - quiet_from > SILENT_S:
                return f"no refill and no icon for {SILENT_S:.0f} s", True
            if act is not None and act.kind == "end":
                return act.why, False
            if mem.untagged >= UNTAGGED_MAX:
                mem.untagged = 0
                return f"{UNTAGGED_MAX} sets in a row without a tag", True
            if locked():
                return "action lock busy", False
            if act is None or act.kind == "wait":
                if now > gate + REGATE_S and (act is None or act.at > now + 0.05):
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

            sent = act                           # the frames during a hold change `act`

            def going():                         # a hold: still wanted, still allowed
                look(0)
                if sent.why == "late" and mono() - now > NO_TAG_S:
                    return False                 # one click's worth: it survived
                return act is not None and act.kind == "click" and not refuse()
            result, down = send(sent, going)
            if result != "tapped":
                return result, False
            st, act = decide(st, Sent(sent.kind, down), k)
            look(0)
    finally:
        mem.st, mem.left, mem.sign = st, mono(), quiet_from
