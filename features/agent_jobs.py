"""Agent jobs: short, read-only visits to a game page, run in the normal queue.

docs/AGENT_JOBS.md is the design. An agent writes a job (go to a page, open a
tab, capture it), submits it through /api/agent_jobs (tools/agent_job.py does
that and waits), and the shipped workflow `agent_jobs` runs one job per run:
the same trigger queue, the same action lock and the same pause rule as every
other workflow. The bot keeps playing before and after it.

What a job may do, and why that is the whole list:

- It **looks**. Captures, scrolls, named taps that open a tab or a popup,
  constrained `tap` steps (anchor, at, verify) and the readers the bot already
  has. Nothing that spends: buying stays with the build targets, the workflows
  and the owner.
- It may only tap a page that proves itself with a marker of its own
  (`config/screens.py`). A tile tap shows that *some* menu page is open, not
  which one, so a page without a marker is captured and reported
  `page_confirmed: false` (CodeRabbit on PR #155).
- It always ends on the mine, or says in `ended_on` where it stopped.

Everything a job leaves behind is under temp/agent_jobs/<id>/: the job as
submitted, the captures in order, and result.json, which is what the CLI
prints. The newest JOBS_KEPT jobs are kept.
"""
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from config import screens
from config.json_store import atomic_write_json
from core.file_logger import bot_log

SLUG = "agent_jobs"                  # the workflow that runs jobs
BASE_DIR = Path(__file__).resolve().parent.parent
JOBS_DIR = BASE_DIR / "temp" / "agent_jobs"

MAX_PENDING = 10                     # jobs waiting at once
MAX_STEPS = 60                       # steps in one job
MAX_S_LIMIT = 120.0                  # longest a job may hold the lock
DEFAULT_MAX_S = 60.0                 # a full scroll_capture at MAX_FRAMES: about 5 s to the
                                     # page, up to SCROLL_TOP_DRAGS drags to the top (~2 s
                                     # each) and about 1.2 s a drag
DEFAULT_EXPIRES_S = 900.0            # dropped if it could not start in this long
MAX_FRAMES = 16                      # most scroll_capture frames
DEFAULT_MAX_FRAMES = 12              # scroll_capture frames: Cards ~3800 px and Contracts
                                     # ~4500 px of travel are 8-9 drags at LIST_DRAG_PX
JOBS_KEPT = 200
BYTES_KEPT = 500 * 1024 * 1024
ID_RE = re.compile(r"^[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{3}$")
ID_CHARS = "0123456789abcdefghijklmnopqrstuvwxyz"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")
# A saved capture may add to its step's name ("-12", "-gap-before"), so a reference is longer.
REF_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,34}$")
FILE_RE = re.compile(r"^\d{2,3}_[a-z0-9][a-z0-9_-]{0,34}\.png$")   # as _save_png names them
RUNNING_STATES = ("queued", "running")

# Readers a job may call. Each is an existing workflow that reads and saves.
CALLABLE_WORKFLOWS = ("arch_read", "currency_panel", "stats_export")

STEP_TYPES = ("goto", "tap_named", "tap_seen", "tap", "capture", "read_text", "scroll_capture",
              "scroll_top", "scroll_until", "call_workflow", "wait", "wait_stable")

# `tap_seen` (docs/AGENT_JOBS.md "Tapping something new"): tap a rectangle the
# agent framed in an earlier capture, if that rectangle is still there.
SEEN_MIN = (24, 16)                  # smaller than this matches half the screen
SEEN_MAX = (460, 460)                # bigger drags in clocks and counters that always differ
SEEN_THRESHOLD = 0.9
SEEN_PAD = 40                        # how far from where it was the rectangle may have moved
SEEN_UNIQUE_MARGIN = 0.05            # a second place this close to the best is "two of them"
# `tap` (docs/AGENT_JOBS_V2.md 4.1): an anchor finds a displacement, `at` is a
# point in the source capture and `verify` is matched in place there.
TAP_PATCH_MIN_STD = 12.0             # flat/noise floor: flat red panel 0.0, empty cell 0.2-10.1,
                                     # card/label patches 54.3-69.1 (grey std measured 2026-12-26)
TAP_CONTRAST = (0.8, 1.25)           # grey std of the matched area over the patch's: 1.00 on 75 normal
                                     # matches, 0.70 on a page dimmed to 70 %, 1.78 on a tab that is
                                     # selected in one frame only. A difference in mean grey misses dark
                                     # targets (10-13 levels at 70 % in the Archaeology header and tabs)
TAP_COLOUR = 70                      # colour_diff at the anchor's match: on 244 accepted anchor matches
                                     # over two Cards scans (2026-12-27) the matches that were the same row
                                     # reached 54.7 and the ones that were a different row started at
                                     # 100.3. Not SCROLL_UNTIL_COLOUR (45): that is calibrated for
                                     # sprite-sized pictures; a whole-card anchor includes the card's
                                     # animated frame, which alone reaches 54.7, so 45 would refuse 7 of
                                     # 110 legitimate anchors
TAP_VERIFY_SLOP = 2                  # in-place verify may be rounded by this many px
TAP_DEFAULT_VERIFY_HALF = 30         # default verify patch is 60x60 centred on `at`
TAP_KEYS = {"type", "why", "anchor", "at", "verify", "capture", "min_score", "unique_margin",
            "expect"}
ANCHOR_KEYS = {"capture", "rect"}
VERIFY_KEYS = {"rect"}
# `expect` (docs/AGENT_JOBS_V2.md 4.6): a tap must visibly change a region.
# Counted in pixels, not as a share: between neighbouring cards only the tier
# digit may change, 103 px or 0.05 % of a tooltip. Measured 2026-12-26 at
# threshold 25: another card's name 5197 px, a tooltip that opens 77875 px, and
# 0 px between consecutive live captures of an unchanged region (17 pairs).
EXPECT_CHANNEL_DIFF = 25             # largest per-channel difference counted as a change
EXPECT_CHANGED_PIXELS = 30           # at least this many pixels must exceed it
EXPECT_TIMEOUT_S = 1.5               # wait for a change and settle, after the tap
EXPECT_TIMEOUT_LIMITS = (0.2, 5.0)
EXPECT_PRE_S = 0.15                  # one earlier frame, to catch a pre-existing animation
EXPECT_KEYS = {"changed", "timeout_s", "relative"}
# Where a tap may land on a page whose body is locked: the header and the tab
# strip, never the body (rows and their prices live there).
SEEN_SAFE_BANDS = ((100, 215), (1360, 1470))
HUD_GEMS_ROI = (560, 40, 668, 72)    # as features/workflows read_metrics
READ_MIN = (8, 8)                    # read_text rect: smaller is not text
READ_MAX_WIDTH = 900                 # read_text rect: never wider than the screen
READ_MAX_AREA = 300000               # read_text rect: a large area is slow and not one label
READ_FONTS = ("auto", "large", "small")
DOUBTFUL_MARGIN = 0.10               # a glyph under this margin, or "?", is listed as doubtful
# `scroll_top` and the start of `scroll_capture` (docs/AGENT_JOBS_V2.md 4.5):
# drag the list to its top and confirm it with the scrollbar thumb
# (core.scrollbar.thumb; the page's track and list_tops are in config/screens.py).
SCROLL_TOP_DRAGS = 16                # most drags to reach the top
SCROLL_TOP_STILL_DRAGS = 3           # drags in a row that do not move a thumb that is at no known top
SCROLL_TOP_BLIND_DRAGS = 6           # most drags while no thumb has been seen
SCROLL_TOP_DRAG_PX = 1000            # the drag toward the top (upgrades_nav.to_top shows the style)
SCROLL_TOP_DRAG_MS = 900
SCROLL_TOP_SETTLE_S = 0.6            # wait after a drag before reading the thumb
SCROLL_TOP_EDGE_PX = 3               # thumb top within this of a list top
SCROLL_TOP_STILL_PX = 2              # both thumb ends within this after one more drag
SCROLL_TOP_STILL_VIEWS = 2           # still views in a row without a thumb
SCROLL_MARKER_S = 2.5                # the new-floor banner hides a page marker for about 1 s
# A job that dragged a list puts it back at the top before it ends (docs/
# AGENT_JOBS_V2.md 9). The restore gets a budget of its own because a job that
# ran out of time mid-scan is the dirty state it exists for: SCROLL_TOP_DRAGS
# (16) drags at 0.9 s + 0.6 s settle is 24 s, plus a frame read per drag.
RESTORE_TOP_S = 30.0
# OPEN QUESTION FOR THE OWNER (asked 2026-12-27): when a job could not put a
# list it scrolled back at the top, does the job report `done` or `failed`?
# False (today): a job's status describes its own steps, and a failed restore
# does not invalidate the captures it already took. True: the page is dirty for
# the next reader, and the caller is the only party who can remedy it with a
# follow-up `scroll_top`. One switch, one branch in `_finish`; nothing else
# reads it. Do not decide this in code.
RESTORE_FAILURE_FAILS_JOB = False
# `scroll_until` (docs/AGENT_JOBS_V2.md 4.5): drag a list until a condition
# matches inside the list area, or the list is seen to its end.
SCROLL_UNTIL_KEYS = {"type", "toward", "found", "absent", "max_drags", "name", "why"}
UNTIL_CONDITION_KEYS = {"capture", "rect"}
SCROLL_UNTIL_TOWARD = ("bottom", "top")
SCROLL_UNTIL_DRAGS = 12                # default max_drags
SCROLL_UNTIL_MAX_DRAGS = 20
SCROLL_UNTIL_MAX_CONDITIONS = 4
SCROLL_UNTIL_STILL_VIEWS = 2           # still views in a row stop as no_movement
# A target that is there can score under SEEN_THRESHOLD: lists are drawn at
# fractions of a pixel, so thin text differs from frame to frame. On two Cards
# scans (2026-12-27) headings that were in view scored 0.859 and up, the best
# wrong place for a heading 0.817. So a search that saw a `found` picture score
# this much has not proven that it is absent.
SCROLL_UNTIL_NEAR = 0.82
# A grey match can be a look-alike drawn in another colour: the silver and
# green bars on Cards share one shape and match at 0.98. At a place the
# worst-block colour difference (core.colour) separated them on two Cards scans
# (2026-12-27): true places at most 29.6, wrong matches scoring 0.90 or more at
# least 60.3.
SCROLL_UNTIL_COLOUR = 45
UNTIL_CROWDED_PLACES = 12     # a 'not found' over this many candidates is a framing smell,
                              # not evidence of absence: card chrome matched 26 places,
                              # a tightly framed sprite 4-8 (2026-12-27)
# With the colours checked, the grey limit can be lower than SEEN_THRESHOLD: a
# heading in view scored 0.859 and up, and 0.90 found only 4 of its 13 sightings.
# 0.85 found all 13, with no wrong hit on 222 rectangles of the same two scans.
SCROLL_UNTIL_SCORE = 0.85
LIST_STAYS = ("capture", "read_text", "wait", "wait_stable", "scroll_until")   # no move before it looks
SCROLL_UNTIL_NO_TRACK_Y = (150, 1390)  # the list area without a known track
# What `ui_nav.where` names a job page as: a menu page (the shared X), or a HUD
# panel. The mine, the main menu and an unknown screen are none of these, and
# `_confirm` and the list restore both require one of them.
MENU_PAGE_WHERE = ("menu_page", "currency_panel", "stat_pages")
# The one drag, shared by `scroll_until` (both directions) and `scroll_capture`.
# The list acts like a joystick: it moves for as long as the finger is away from
# its press point, faster the farther away. Moved px is about
# 0.0039 * distance * duration_ms / 2 (game fact from observation, 2026-12-27).
# That fits 650/450 -> 540-598 px on Upgrades and 528-618 px on Cards (measured,
# job 1227-0452-ah2), 700/700 -> about 955 px and 500/1500 -> about 1450 px on
# Cards (estimates). `list_motion` needs three bands of the old view still in
# sight, so on Cards (866 px) it can measure a move of at most 600 px, and one
# 650/450 drag of that job went farther. 575/450 moved 493-560 px (job
# 1227-0510-mj3). The limit for a list area of height H comes from the spacing of the
# bands: ((H - 120) // 60 - 2) * 60, so Contracts 660, Archaeology and Challenges 900.
# When several shifts are supported (Cards' rows look alike), the thumb's move
# times the page's px_per_thumb (_thumb_expected) picks the one near it.
LIST_DRAG_PX = 575
LIST_DRAG_MS = 450
# `scroll_capture` says whether a row can be missing (docs/AGENT_JOBS.md). Two
# frames overlap by the list area height minus how far the list moved; an
# overlap of at least this keeps every row whole in one of the two frames.
# 190 px is the tallest row we know: the Archaeology Upgrades rows are 190 px
# apart (features/archaeology.py:71). A row cut at the bottom of one frame
# starts at most 189 px above the bottom, so it is whole in the next frame.
SCAN_MIN_OVERLAP_PX = 190

_lock = threading.Lock()
_jobs = {}                           # id -> record (newest last)
_recovered = False


# ---------------------------------------------------------------- validation

def _fail(message):
    raise ValueError(message)


def _text(value, field, pattern=NAME_RE):
    if not isinstance(value, str) or not pattern.match(value.strip().lower()):
        _fail(f"{field}: expected a short name of letters, digits, - or _")
    return value.strip().lower()


def _number(value, field, low, high, default=None):
    if value in (None, ""):
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(f"{field}: expected a number")
    if not low <= float(value) <= high:
        _fail(f"{field}: expected {low} to {high}")
    return float(value)


def validate(job):
    """The job as it will be stored, or ValueError with the reason. Pure: it
    starts nothing and touches no files, so the API can answer 400 at once."""
    if not isinstance(job, dict):
        _fail("expected a JSON object")
    unknown = set(job) - {"by", "why", "steps", "max_s", "expires_s"}
    if unknown:
        _fail(f"unknown field(s): {', '.join(sorted(unknown))}")
    by = str(job.get("by") or "").strip()[:60]
    why = str(job.get("why") or "").strip()[:200]
    if not by:
        _fail("by: name yourself, e.g. \"claude: archaeology planning\"")
    if not why:
        _fail("why: say what the job is for; it goes in the log")
    steps = job.get("steps")
    if not isinstance(steps, list) or not steps:
        _fail("steps: expected a nonempty list")
    if len(steps) > MAX_STEPS:
        _fail(f"steps: at most {MAX_STEPS} per job")
    checked = []
    where = {"page": None, "tab": None,
             # the page, tab, and names already made
             "capture_names": set(), "until_names": set(), "gap_names": set()}
    for i, step in enumerate(steps):
        _validate_step(step, f"steps[{i}]", where, checked)
    waits = _job_waits(checked)
    max_s = _number(job.get("max_s"), "max_s", 1, MAX_S_LIMIT, DEFAULT_MAX_S)
    if waits > max_s:
        _fail(f"the job's own waits add up to {waits:.1f}s, more than max_s {max_s:.0f}s")
    return {"by": by, "why": why,
            "max_s": max_s,
            "expires_s": _number(job.get("expires_s"), "expires_s", 30, 86400, DEFAULT_EXPIRES_S),
            "steps": checked}


def _job_waits(steps):
    """The job's own waits: expect timeouts, waits and stable waits."""
    waits = 0.0
    for step in steps:
        if step.get("expect"):
            waits += step["expect"]["timeout_s"]
        else:
            waits += step.get("seconds", step.get("timeout_s", 0.0)) or 0.0
    return waits


def _capture_ref(value, field):
    """"<name>" (a capture of this job) or "<job-id>/<name>" (an earlier job's).
    An earlier job's may also be named by its file, "<job-id>/05_cards.png":
    the only way to choose between two captures of one name."""
    text = str(value or "").strip().lower()
    job_id, _, name = text.rpartition("/")
    if job_id and not ID_RE.match(job_id):
        _fail(f"{field}: expected \"<name>\" or \"<job id>/<name>\"")
    if not (job_id and FILE_RE.match(name)):
        _text(name, field, REF_NAME_RE)
    return text


def _rect(value, field):
    """The rectangle the agent framed, as [x1, y1, x2, y2] in screen pixels."""
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or any(isinstance(v, bool) or not isinstance(v, int) for v in value)):
        _fail(f"{field}: expected four whole numbers [x1, y1, x2, y2]")
    x1, y1, x2, y2 = (int(v) for v in value)
    width, height = x2 - x1, y2 - y1
    if width < SEEN_MIN[0] or height < SEEN_MIN[1]:
        _fail(f"{field}: at least {SEEN_MIN[0]}x{SEEN_MIN[1]} px, or it matches everywhere")
    if width > SEEN_MAX[0] or height > SEEN_MAX[1]:
        _fail(f"{field}: at most {SEEN_MAX[0]}x{SEEN_MAX[1]} px; a big rectangle catches a "
              "counter or a timer and then never matches")
    if x1 < 0 or y1 < 0 or x2 > 900 or y2 > 1600:
        _fail(f"{field}: outside the 900x1600 screen")
    return [x1, y1, x2, y2]


def _point(value, field):
    """A point on the 900x1600 screen, as [x, y]."""
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in value)):
        _fail(f"{field}: expected [x, y]")
    x, y = int(value[0]), int(value[1])
    if not (0 <= x < 900 and 0 <= y < 1600):
        _fail(f"{field}: outside the 900x1600 screen")
    return [x, y]


def _no_unknown_keys(obj, allowed, field):
    unknown = sorted(set(obj) - set(allowed))
    if unknown:
        _fail(f"{field}: unknown key(s): {', '.join(unknown)}")


def _tap_page(page, field):
    if page is None:
        _fail(f"{field}: a tap needs a `goto` before it")
    if not screens.confirmable(page):
        _fail(f"{field}: page '{page}' has no marker of its own, so a job may only "
              "capture it (docs/AGENT_JOBS.md 'Pages')")


def _read_rect(value, field):
    """The rectangle read_text reads, as [x1, y1, x2, y2]. The probe and the
    step share this check and its messages (docs/AGENT_JOBS_V2.md 4.3)."""
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or any(isinstance(v, bool) or not isinstance(v, int) for v in value)):
        _fail(f"{field}: expected four whole numbers [x1, y1, x2, y2]")
    x1, y1, x2, y2 = (int(v) for v in value)
    width, height = x2 - x1, y2 - y1
    if width < READ_MIN[0] or height < READ_MIN[1]:
        _fail(f"{field}: at least {READ_MIN[0]}x{READ_MIN[1]} px, got {width}x{height}")
    if width > READ_MAX_WIDTH:
        _fail(f"{field}: at most {READ_MAX_WIDTH} px wide, got {width}")
    if width * height > READ_MAX_AREA:
        _fail(f"{field}: at most {READ_MAX_AREA} px in area, got {width * height}")
    if x1 < 0 or y1 < 0 or x2 > 900 or y2 > 1600:
        _fail(f"{field}: outside the 900x1600 screen")
    return [x1, y1, x2, y2]


def _tap_point(value, rect, field):
    """Where inside the rectangle the tap lands; its centre by default. Inside,
    so what was checked is what is tapped."""
    if value in (None, ""):
        return [(rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2]
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in value)):
        _fail(f"{field}: expected [x, y]")
    x, y = int(value[0]), int(value[1])
    # The crop is img[y1:y2, x1:x2], so the right and bottom edges are not in
    # it: a tap there would land on pixels nobody checked (CodeRabbit).
    if not (rect[0] <= x < rect[2] and rect[1] <= y < rect[3]):
        _fail(f"{field}: must be inside the rectangle (x {rect[0]}-{rect[2] - 1}, "
              f"y {rect[1]}-{rect[3] - 1}), so the tap lands on what was checked")
    return [x, y]


def _default_verify_rect(at):
    """The 60x60 verify patch around `at`, clamped to the frame."""
    x, y = at
    half = TAP_DEFAULT_VERIFY_HALF
    return [max(0, x - half), max(0, y - half),
            min(900, x + half), min(1600, y + half)]


def _validate_expect(value, field, anchor=False, kind="tap"):
    """The `expect` object of a tap (docs/AGENT_JOBS_V2.md 4.6). `changed` is
    checked with `_read_rect`: a tooltip is wider than `_rect` allows, and the
    region is only looked at, so no-tap boxes and a locked body do not apply."""
    if not isinstance(value, dict):
        _fail(f"{field}: expected an object")
    _no_unknown_keys(value, EXPECT_KEYS, field)
    if "changed" not in value:
        _fail(f"{field}.changed: required")
    changed = _read_rect(value.get("changed"), f"{field}.changed")
    low, high = EXPECT_TIMEOUT_LIMITS
    timeout_s = _number(value.get("timeout_s"), f"{field}.timeout_s", low, high,
                        EXPECT_TIMEOUT_S)
    relative = value.get("relative", False)
    if not isinstance(relative, bool):
        _fail(f"{field}.relative: expected true or false")
    if relative and not (kind == "tap" and anchor):
        _fail(f"{field}.relative: only for a `tap` with an `anchor`")
    return {"changed": changed, "timeout_s": timeout_s, "relative": relative}


def _expect_differs(before, after):
    """True when the region changed enough to see: at least
    EXPECT_CHANGED_PIXELS of its pixels differ by more than EXPECT_CHANNEL_DIFF
    in their largest colour channel. Colour, not grey: a red/green swap has
    the same luminance and must still count."""
    import numpy as np
    if before.ndim == 2:
        before = before[:, :, None]
    if after.ndim == 2:
        after = after[:, :, None]
    if before.shape != after.shape:
        return True
    diff = np.abs(before.astype(np.int16) - after.astype(np.int16)).max(axis=2)
    return int((diff > EXPECT_CHANNEL_DIFF).sum()) >= EXPECT_CHANGED_PIXELS


def _check_place(page, point, field):
    """The tap may not land on a price, and not in the body of a page whose
    body is locked (docs/AGENT_JOBS.md). Checked here so a bad job is refused
    at once, and again at run time against the page the job is really on."""
    x, y = point
    box = screens.in_no_tap(page, x, y)
    if box:
        _fail(f"{field}: ({x},{y}) is in the no-tap box {box} of '{page}': jobs never tap a price")
    if screens.get(page)["body"] == "locked":
        if not any(low <= y <= high for low, high in SEEN_SAFE_BANDS):
            bands = " or ".join(f"y {low}-{high}" for low, high in SEEN_SAFE_BANDS)
            _fail(f"{field}: the body of '{page}' is locked, so a job may only tap its "
                  f"header or tab strip ({bands}). To open the body, list its buttons in "
                  f"no_tap and set body=\"mapped\" in config/screens.py for '{page}'")


def _validate_tap(step, where_text, page, state=None):
    """One `tap` step (docs/AGENT_JOBS_V2.md 4.1): anchor, at and verify."""
    _tap_page(page, where_text)
    _no_unknown_keys(step, TAP_KEYS, where_text)
    clean = {"type": "tap"}
    clean["why"] = str(step.get("why") or "").strip()[:120]
    if not clean["why"]:
        _fail(f"{where_text}.why: say what this tap is meant to do; it goes in the log")
    anchor = step.get("anchor")
    anchor_clean = None
    source_capture = None
    if anchor not in (None, ""):
        if not isinstance(anchor, dict):
            _fail(f"{where_text}.anchor: expected an object")
        _no_unknown_keys(anchor, ANCHOR_KEYS, f"{where_text}.anchor")
        if "capture" not in anchor:
            _fail(f"{where_text}.anchor.capture: required")
        if "rect" not in anchor:
            _fail(f"{where_text}.anchor.rect: required")
        if step.get("capture") not in (None, ""):
            _fail(f"{where_text}: an `anchor` and a top-level `capture` cannot both be given")
        anchor_clean = {
            "capture": _capture_ref(anchor.get("capture"), f"{where_text}.anchor.capture"),
            "rect": _rect(anchor.get("rect"), f"{where_text}.anchor.rect"),
        }
        _check_until_reference(anchor_clean["capture"],
                               f"{where_text}.anchor.capture", state)
        source_capture = anchor_clean["capture"]
    elif step.get("capture") not in (None, ""):
        source_capture = _capture_ref(step.get("capture"), f"{where_text}.capture")
        _check_until_reference(source_capture, f"{where_text}.capture", state)
        clean["capture"] = source_capture
    at = None
    if step.get("at") not in (None, ""):
        at = _point(step.get("at"), f"{where_text}.at")
    verify_clean = None
    verify = step.get("verify")
    if verify not in (None, ""):
        if not isinstance(verify, dict):
            _fail(f"{where_text}.verify: expected an object")
        _no_unknown_keys(verify, VERIFY_KEYS, f"{where_text}.verify")
        if "rect" not in verify:
            _fail(f"{where_text}.verify.rect: required")
        verify_clean = {"rect": _rect(verify.get("rect"), f"{where_text}.verify.rect")}
    if step.get("unique_margin") not in (None, "") and anchor_clean is None:
        _fail(f"{where_text}.unique_margin: only makes sense with an `anchor`")
    if verify_clean is not None:
        if at is None:
            _fail(f"{where_text}: `verify` needs `at`")
        if source_capture is None:
            _fail(f"{where_text}: `verify` needs a source capture (an `anchor` or `capture`)")
        _tap_point(at, verify_clean["rect"], f"{where_text}.at")
    if anchor_clean is None and at is None:
        _fail(f"{where_text}: a `tap` needs `at` or an `anchor`")
    if anchor_clean is not None:
        clean["anchor"] = anchor_clean
    if at is not None:
        clean["at"] = at
        target = at
    else:
        target = _tap_point(None, anchor_clean["rect"], f"{where_text}.at")
    if verify_clean is not None:
        clean["verify"] = verify_clean
    clean["min_score"] = _number(step.get("min_score"), f"{where_text}.min_score",
                                 0.8, 1.0, SEEN_THRESHOLD)
    if anchor_clean is not None:         # absent otherwise, so a checked job passes the check again
        clean["unique_margin"] = _number(step.get("unique_margin"),
                                         f"{where_text}.unique_margin",
                                         0.01, 0.5, SEEN_UNIQUE_MARGIN)
    if step.get("expect") not in (None, ""):
        clean["expect"] = _validate_expect(step.get("expect"), f"{where_text}.expect",
                                           anchor=anchor_clean is not None, kind="tap")
    _check_place(page, target, where_text)
    return clean


def _until_conditions(value, field, state=None):
    """The found/absent conditions of one `scroll_until` step (4.5): 1 to 4
    pictures, each a capture and a rectangle."""
    if not isinstance(value, list):
        _fail(f"{field}: expected a list of 1 to {SCROLL_UNTIL_MAX_CONDITIONS} conditions")
    if not 1 <= len(value) <= SCROLL_UNTIL_MAX_CONDITIONS:
        _fail(f"{field}: expected 1 to {SCROLL_UNTIL_MAX_CONDITIONS} conditions")
    out = []
    for index, cond in enumerate(value):
        where = f"{field}[{index}]"
        if not isinstance(cond, dict):
            _fail(f"{where}: expected an object")
        _no_unknown_keys(cond, UNTIL_CONDITION_KEYS, where)
        if "capture" not in cond:
            _fail(f"{where}.capture: required")
        if "rect" not in cond:
            _fail(f"{where}.rect: required")
        capture = _capture_ref(cond.get("capture"), f"{where}.capture")
        rect = _rect(cond.get("rect"), f"{where}.rect")
        _check_until_reference(capture, f"{where}.capture", state)
        from core import scrollbar
        limit = scrollbar.THUMB_COLUMNS[0]
        if rect[2] > limit:
            _fail(f"{where}.rect: right edge x2={rect[2]} is beyond the list area "
                  f"(x < {limit}); a match there never happens and would read as 'not there'")
        out.append({"capture": capture, "rect": rect})
    return out


def _check_until_reference(ref, field, state):
    """A bare name of an earlier scroll_until is its saved frame, not a condition."""
    if (isinstance(state, dict) and "/" not in ref
            and ref in state.get("until_names", ())):
        _fail(f"{field}: '{ref}' is the scroll_until's saved frame name, not a condition "
              "capture; use the capture of the condition")


def _survey_add(survey, cond, detail, rejected):
    """Fold one `found` picture into the frame survey: the most candidates any
    of them had, and the best-scoring place among them in the wrong colours.
    "Best" across different pictures is only well defined by score, so score
    is what decides (review of PR #236)."""
    if survey is None or cond["group"] != "found":
        return
    survey["places"] = max(survey.get("places", 0), len(detail["places"]))
    if rejected is None:
        return
    score = round(float(rejected["score"]), 3)
    if survey.get("rejected") is None or score > survey["rejected"]["score"]:
        survey["rejected"] = {"box": _place_box(rejected), "score": score,
                              "colour_diff": round(rejected["colour_diff"], 1)}


def _survey_rest(frame, rest, roi, survey):
    """Finish the survey over `found` pictures the decision never reached.
    Places only: a later picture's refusal is not this answer's, and must not
    raise. A plain function, not a method: `_until_match` is called unbound in
    the tests."""
    if survey is None:
        return
    for cond in rest:
        if cond["group"] != "found":
            continue
        detail, _fits, rejected = _until_places(frame, cond["gray"], cond["patch"], roi)
        _survey_add(survey, cond, detail, rejected)


def _until_saves(name):
    """Every capture name a scroll_until called `name` may save."""
    return (name, f"{name}-gap-before", f"{name}-gap-after")


def _check_until_name(name, field, state):
    """A scroll_until may not reuse an earlier capture name in the same job."""
    for saved in _until_saves(name):
        if isinstance(state, dict) and saved in state.get("capture_names", ()):
            _fail(f"{field}: '{saved}' is already a capture name in this job; the "
                  "scroll_until would save another capture under it and shadow it; "
                  "choose another name")


def _register_names(kind, clean, state):
    if kind in ("capture", "read_text"):
        state["capture_names"].add(clean["name"])
    elif kind == "scroll_until":
        state["capture_names"].update(_until_saves(clean["name"]))
        state["until_names"].add(clean["name"])
        state["gap_names"].update(_until_saves(clean["name"])[1:])
    elif kind == "scroll_capture":
        for frame_no in range(1, clean["max_frames"] + 1):
            state["capture_names"].add(f"{clean['name']}-{frame_no}")


def _validate_scroll_until(step, where_text, clean, state=None):
    """One `scroll_until` step (docs/AGENT_JOBS_V2.md 4.5)."""
    _no_unknown_keys(step, SCROLL_UNTIL_KEYS, where_text)
    toward = step.get("toward")
    if not isinstance(toward, str) or toward.strip().lower() not in SCROLL_UNTIL_TOWARD:
        _fail(f"{where_text}.toward: expected 'bottom' or 'top'")
    clean["toward"] = toward.strip().lower()
    why = str(step.get("why") or "").strip()[:120]
    if not why:
        _fail(f"{where_text}.why: say what this search is for; it goes in the log")
    clean["why"] = why
    if "found" not in step:
        _fail(f"{where_text}.found: required")
    clean["found"] = _until_conditions(step.get("found"), f"{where_text}.found", state)
    if step.get("absent") not in (None, ""):
        clean["absent"] = _until_conditions(step.get("absent"), f"{where_text}.absent", state)
    clean["max_drags"] = int(_number(step.get("max_drags"), f"{where_text}.max_drags",
                                     1, SCROLL_UNTIL_MAX_DRAGS, SCROLL_UNTIL_DRAGS))
    return clean


def _validate_step(step, where_text, where, out):
    """Check one step and add it to `out`. `where` carries the page the job is
    on and the tab it last tapped there, so a later step can be named after
    the place it actually happens."""
    page = where["page"]
    if not isinstance(step, dict):
        _fail(f"{where_text}: expected an object")
    kind = str(step.get("type") or "").strip()
    if kind not in STEP_TYPES:
        _fail(f"{where_text}.type: expected one of {', '.join(STEP_TYPES)}")
    clean = {"type": kind}
    if kind == "goto":
        name = str(step.get("page") or "").strip().lower()
        why_not = screens.why_not(name)
        if why_not:
            _fail(f"{where_text}.page: {why_not}")
        clean["page"] = name
        where["page"], where["tab"] = name, None
    elif kind == "tap_named":
        _tap_page(page, where_text)
        name = _text(step.get("name"), f"{where_text}.name")
        if screens.tap_point(page, name) is None:
            known = ", ".join(sorted(screens.get(page)["taps"])) or "none"
            _fail(f"{where_text}.name: '{name}' is not a tap of page '{page}' (known: {known})")
        clean["name"] = where["tab"] = name
    elif kind == "tap_seen":
        _tap_page(page, where_text)
        clean["capture"] = _capture_ref(step.get("capture"), f"{where_text}.capture")
        _check_until_reference(clean["capture"], f"{where_text}.capture", where)
        clean["rect"] = rect = _rect(step.get("rect"), f"{where_text}.rect")
        clean["at"] = _tap_point(step.get("at"), rect, f"{where_text}.at")
        clean["why"] = str(step.get("why") or "").strip()[:120]
        if not clean["why"]:
            _fail(f"{where_text}.why: say what this tap is meant to do; it goes in the log")
        if step.get("expect") not in (None, ""):
            clean["expect"] = _validate_expect(step.get("expect"), f"{where_text}.expect",
                                               anchor=False, kind="tap_seen")
        _check_place(page, clean["at"], where_text)
    elif kind == "tap":
        clean = _validate_tap(step, where_text, page, where)
    elif kind == "capture":
        clean["name"] = _text(step.get("name") or where["tab"] or page or "frame",
                              f"{where_text}.name")
        if step.get("rect") not in (None, ""):
            clean["rect"] = _read_rect(step.get("rect"), f"{where_text}.rect")
    elif kind == "read_text":
        # It only looks: no confirmed page and no no-tap box applies.
        clean["rect"] = _read_rect(step.get("rect"), f"{where_text}.rect")
        font = str(step.get("font") or "auto").strip().lower()
        if font not in READ_FONTS:
            _fail(f"{where_text}.font: expected one of {', '.join(READ_FONTS)}")
        clean["font"] = font
        clean["name"] = _text(step.get("name") or where["tab"] or page or "text",
                              f"{where_text}.name")
    elif kind in ("scroll_capture", "scroll_top", "scroll_until"):
        if page is None:
            _fail(f"{where_text}: a scroll needs a `goto` before it")
        entry = screens.get(page)
        if not entry["scroll"] or entry["capture_only"]:
            _fail(f"{where_text}: page '{page}' is not scrolled by jobs"
                  + (f" ({entry['note']})" if entry["note"] else ""))
        if kind == "scroll_top":
            _no_unknown_keys(step, {"type"}, where_text)
        elif kind == "scroll_until":
            # Named after where the job is, like scroll_capture: its matched
            # or last frame is saved under this name.
            _validate_scroll_until(step, where_text, clean, where)
            name = _text(step.get("name") or where["tab"] or page,
                         f"{where_text}.name")
            _check_until_name(name, f"{where_text}.name", where)
            clean["name"] = name
        else:
            # Named after where the job is, not where it came in: after
            # `tap_named idols` the frames are "idols-1", not "archaeology-1"
            # (the first live run). Steps in between do not lose the tab, which
            # is what the CLI's capture-after-a-tap did (CodeRabbit, PR #162).
            clean["name"] = _text(step.get("name") or where["tab"] or page, f"{where_text}.name")
            clean["max_frames"] = int(_number(step.get("max_frames"), f"{where_text}.max_frames",
                                              1, MAX_FRAMES, DEFAULT_MAX_FRAMES))
    elif kind == "call_workflow":
        target = str(step.get("target") or "").strip()
        if target not in CALLABLE_WORKFLOWS:
            _fail(f"{where_text}.target: expected one of {', '.join(CALLABLE_WORKFLOWS)}")
        clean["target"] = target
        where["page"] = where["tab"] = None   # a reader navigates itself and ends on the mine
    elif kind == "wait":
        clean["seconds"] = _number(step.get("seconds"), f"{where_text}.seconds", 0.05, 10, 0.5)
    elif kind == "wait_stable":
        clean["timeout_s"] = _number(step.get("timeout_s"), f"{where_text}.timeout_s", 0.1, 10, 2.0)
    if kind in ("capture", "read_text") and clean["name"] in where["gap_names"]:
        _fail(f"{where_text}.name: '{clean['name']}' is what an earlier scroll_until calls a "
              "gap frame; choose another name")
    out.append(clean)
    _register_names(kind, clean, where)


# ------------------------------------------------------------------- storage

def _job_dir(job_id):
    return JOBS_DIR / job_id


def _record(job_id, job, now):
    return {"id": job_id, "by": job["by"], "why": job["why"], "status": "queued",
            "queued_at": now, "started_at": None, "ended_at": None, "attempts": 0,
            "waited_s": None, "lock_held_s": None, "ended_on": None, "error": None,
            "failed_step": None, "captures": [], "results": [], "steps_done": 0,
            "restored": None, "restored_on": None, "dragged": [], "unrestored": [],
            "job": job, "cancel": False}


def _public(record):
    out = {k: v for k, v in record.items() if k not in ("job", "cancel")}
    out["steps"] = len(record["job"]["steps"])
    out.setdefault("results", [])
    return out


def _write_result(record):
    try:
        _job_dir(record["id"]).mkdir(parents=True, exist_ok=True)
        atomic_write_json(_job_dir(record["id"]) / "result.json", _public(record))
    except Exception as exc:
        bot_log(f"[JOB {record['id']}] could not write result.json: {type(exc).__name__}: {exc}", "TXT")


def _recover():
    """After a restart: a job dir without result.json never finished. It is
    marked lost and never run again (its submitter is long gone)."""
    global _recovered
    if _recovered:
        return
    _recovered = True
    try:
        for path in sorted(JOBS_DIR.glob("*/")) if JOBS_DIR.is_dir() else ():
            if not (path / "job.json").exists():
                continue
            stored = _stored_result(path.name) or {}
            # A finished job keeps its result; one that was queued or running
            # has no record left to run or finish it (submit writes "queued"
            # before the run, so the file alone proves nothing: CodeRabbit).
            if stored.get("status") not in (None,) + RUNNING_STATES:
                continue
            atomic_write_json(path / "result.json",
                              {**stored, "id": path.name, "status": "lost",
                               "error": "the bot restarted before this job finished"})
            bot_log(f"[JOB {path.name}] lost: the bot restarted before it finished", "TXT")
    except Exception as exc:
        bot_log(f"[JOB] recovery failed: {type(exc).__name__}: {exc}", "TXT")


def _stored_result(job_id):
    """The result.json of a job, or None."""
    try:
        data = json.loads((_job_dir(job_id) / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        data.setdefault("results", [])
    return data


def _prune():
    """Keep the newest JOBS_KEPT job folders and at most BYTES_KEPT."""
    try:
        dirs = sorted((p for p in JOBS_DIR.iterdir() if p.is_dir()),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    except (OSError, FileNotFoundError):
        return
    total = 0
    for index, path in enumerate(dirs):
        size = sum(f.stat().st_size for f in path.glob("*") if f.is_file())
        total += size
        if index >= JOBS_KEPT or total > BYTES_KEPT:
            shutil.rmtree(path, ignore_errors=True)
            with _lock:
                _jobs.pop(path.name, None)


# -------------------------------------------------------------------- submit

def new_id(now=None):
    now = time.time() if now is None else now
    stamp = time.strftime("%m%d-%H%M", time.localtime(now))
    return f"{stamp}-{''.join(secrets.choice(ID_CHARS) for _ in range(3))}"


def _unused_id():
    """An id no job has, in memory or on disk. Call with _lock held."""
    while True:
        job_id = new_id()
        if job_id not in _jobs and not _job_dir(job_id).exists():
            return job_id


def _same_job(job_id, checked):
    """Is `checked` the job stored under this id? A repeated POST is; a second
    job whose random id happens to match is not, and must not be answered with
    the first one's result. An unreadable job.json counts as the same: the id is
    taken and nothing runs."""
    record = _jobs.get(job_id)
    if record is not None:
        return record["job"] == checked
    try:
        stored = json.loads((_job_dir(job_id) / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return stored == json.loads(json.dumps(checked))


def switched_off():
    """Why jobs may not run now, else "". The workflow's Auto switch is the
    owner's off switch for the whole mechanism; a feature-origin trigger does
    not pass the engine's own Auto check (CodeRabbit), so it is read here."""
    try:
        import config.app_state as state
        with state.workflows_lock:
            runtime = (getattr(state, "workflows", {}) or {}).get(SLUG)
        if runtime is None:                  # not started yet: nothing to refuse
            return ""
        if not runtime.get("enabled", False):
            return "the 'Agent jobs' workflow is switched off (dashboard: Workflows)"
    except Exception:
        return ""
    return ""


def submit(job, job_id=None):
    """Validate, store and queue a job. Returns its public record.
    ValueError means nothing was stored. The caller chooses the id, so a
    repeated POST of the same id answers with the job already queued. An id
    that belongs to a different job is refused."""
    _recover()
    checked = validate(job)
    off = switched_off()
    if off:
        _fail(off + "; ask the owner to switch it on")
    job_id = str(job_id or "").strip().lower()
    if job_id and not ID_RE.match(job_id):
        _fail("id: expected the form 1225-0951-k3f")
    now = time.time()
    with _lock:
        job_id = job_id or _unused_id()
        stored = _stored_result(job_id) if job_id not in _jobs else None
        if (job_id in _jobs or stored is not None) and not _same_job(job_id, checked):
            _fail(f"id: {job_id} already belongs to a different job; "
                  "submit again with another id, or without one")
        if job_id in _jobs:
            return _public(_jobs[job_id])
        if stored is not None:
            # The same id after a restart: answer with what it did, never run
            # it a second time (CodeRabbit).
            return stored
        waiting = [r for r in _jobs.values() if r["status"] in RUNNING_STATES]
        if len(waiting) >= MAX_PENDING:
            _fail(f"{len(waiting)} jobs are already waiting (limit {MAX_PENDING})")
        record = _record(job_id, checked, now)
        _jobs[job_id] = record
    _job_dir(job_id).mkdir(parents=True, exist_ok=True)
    atomic_write_json(_job_dir(job_id) / "job.json", checked)
    _write_result(record)
    bot_log(f"[JOB {job_id}] queued by \"{checked['by']}\": {checked['why']}", "TXT")
    _queue_run(record)
    return _public(record)


def _queue_run(record):
    from features import workflows
    if not workflows.queue_run(SLUG, source=f"agent job {record['id']}",
                               expires_s=record["job"]["expires_s"]):
        with _lock:
            record["status"] = "failed"
            record["error"] = (f"the workflow '{SLUG}' is not loaded; a saved "
                               "config/user_workflows.json may predate it")
        _write_result(record)
        bot_log(f"[JOB {record['id']}] refused: workflow '{SLUG}' is not loaded", "TXT")


def pump():
    """Scheduler tick: make sure waiting jobs have a run coming. The trigger
    queue keeps one entry per workflow with one expiry, so a job queued behind
    another would be forgotten when that entry expires or is used up."""
    if not _jobs:
        return
    with _lock:
        waiting = [r for r in _jobs.values() if r["status"] == "queued"]
    if not waiting or switched_off():
        return
    from features import workflows
    if SLUG in workflows.trigger_snapshot():
        return                       # a run is already on the queue
    workflows.queue_run(SLUG, source=f"agent job {waiting[0]['id']}",
                        expires_s=waiting[0]["job"]["expires_s"])


def cancel(job_id):
    """Cancel a queued job, or ask a running one to stop at its next step."""
    with _lock:
        record = _jobs.get(job_id)
        if record is None or record["status"] not in RUNNING_STATES:
            return False
        record["cancel"] = True
        if record["status"] == "queued":
            record["status"] = "cancelled"
            record["ended_at"] = time.time()
    _write_result(_jobs[job_id])
    bot_log(f"[JOB {job_id}] cancelled", "TXT")
    return True


def describe():
    _recover()
    with _lock:
        return [_public(r) for r in list(_jobs.values())[-50:]]


def result(job_id):
    """The newest result of a job, from memory or from its folder."""
    with _lock:
        record = _jobs.get(job_id)
        if record is not None:
            return _public(record)
    return _stored_result(job_id)


def capture_path(job_id, name, full_frame=False):
    """The file of one capture, only if the result lists it (no path games).
    `full_frame` skips the crops `read_text` and `capture` save: by default
    they carry the page's name, like the full captures a rectangle is cut
    from."""
    data = result(job_id) or {}
    for capture in data.get("captures", []):
        if full_frame and capture.get("rect"):
            continue
        if capture.get("name") == name or os.path.basename(capture.get("path", "")) == name:
            path = Path(capture["path"])
            if path.parent == _job_dir(job_id).resolve() or path.parent == _job_dir(job_id):
                return path
    return None


# ----------------------------------------------------------------- execution

class JobStop(Exception):
    """A job ended early: cancelled, out of time, or a step could not run."""


class _Stopped(Exception):
    """A scroll_until answered the job: later steps do not run. `status` is
    "done" (found false: the list was seen to its end) or "inconclusive"
    (found null: the list was not seen to its end)."""

    def __init__(self, status):
        super().__init__(status)
        self.status = status


def _save_png(record, index, name, img):
    from core.screen_cache import encode_png_srgb
    path = _job_dir(record["id"]) / f"{index:02d}_{name}.png"
    tmp = path.with_suffix(".part")
    tmp.write_bytes(encode_png_srgb(img))
    os.replace(tmp, path)
    return path


def _facts():
    """Floor and level for a capture, from what the bot already knows."""
    out = {}
    try:
        from features import floors
        out["floor"] = floors.current_floor()
    except Exception:
        pass
    try:
        from features import detect_level
        out["level"] = detect_level.current_level()
    except Exception:
        pass
    return {k: v for k, v in out.items() if v is not None}


def _cropped_capture_message(capture):
    return (f"capture '{capture}' is only the part a read_text or capture step saved; "
            "name a full capture to cut the rectangle from")


def _capture_file(capture, job_id):
    """The file of a full-frame capture, or JobStop with the reason."""
    source_job, _, name = capture.rpartition("/")
    source_job = source_job or job_id
    path = capture_path(source_job, name, full_frame=True)
    if path is None and capture_path(source_job, name) is not None:
        raise JobStop(_cropped_capture_message(capture))
    if path is None or not path.is_file():
        raise JobStop(f"no capture '{capture}' to cut the rectangle from")
    return path


def _capture_frame(capture, job_id, frames=None):
    """The full 900x1600 frame of a capture, or JobStop with the reason.

    `frames` caches decoded images by path, so a dry run loads each capture
    file once however many steps refer to it."""
    import cv2
    path = _capture_file(capture, job_id)
    img = frames.get(path) if frames is not None else None
    if img is None:
        img = cv2.imread(str(path))
        if frames is not None and img is not None:
            frames[path] = img
    if img is None or img.shape[:2] != (1600, 900):
        raise JobStop(f"capture '{capture}' is not a 900x1600 frame")
    return img


def _tap_patch_gray(patch, rect, which, why, default=False):
    """The patch in grey and the refusal text for a flat patch, or None.

    Shared by the run and the dry run so the threshold and the words cannot
    drift."""
    import cv2
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) if patch.ndim == 3 else patch
    std = float(gray.std())
    if std >= TAP_PATCH_MIN_STD:
        return gray, None
    if default:
        return gray, (
            f"verify: the default patch {rect} is flat (grey std {std:.2f} < "
            f"{TAP_PATCH_MIN_STD:.1f}); give a `verify` rect that includes some detail")
    return gray, (
        f"{which}: the patch {rect} is flat (grey std {std:.2f} < "
        f"{TAP_PATCH_MIN_STD:.1f}); frame something with detail — {why}")


def _tap_verify_patch(step):
    """(rect, is_default) of a `tap` step's in-place verify patch, or None."""
    anchor = step.get("anchor")
    source = anchor["capture"] if anchor else step.get("capture")
    if not source or (anchor and step.get("at") is None):
        return None
    explicit = (step.get("verify") or {}).get("rect")
    return (explicit or _default_verify_rect(step["at"]), explicit is None)


def _anchor_problem(detail, min_score, unique_margin, why):
    """The refusal text for an anchor match, or None. Both scores are named."""
    if not detail["found"]:
        return (f"anchor not found (best score {detail['score']:.2f} < "
                f"{min_score:.2f}) — {why}")
    second = float((detail.get("second") or {}).get("score", 0.0))
    if second >= detail["score"] - unique_margin:
        return (f"anchor is covered or not unique: matches {detail['score']:.2f} and "
                f"{second:.2f} (margin {unique_margin:.2f}) — {why}")
    return None


def _place_box(place):
    return [place["x"], place["y"], place["x"] + place["w"], place["y"] + place["h"]]


def _until_places(frame, gray, patch, roi):
    """Where one `scroll_until` picture is in a frame: (detail, fits, rejected).
    `fits` are the places inside the list area whose colours fit too, best first,
    down to SEEN_UNIQUE_MARGIN under the limit: the weaker ones are no hits, but
    they can make a hit ambiguous. `rejected` is the best place over the limit in
    other colours, or None. Each place has its `colour_diff`. Shared by the run and
    the dry run, like the two functions below."""
    from core.colour import colour_diff
    from core.vision import find_template_detail
    detail = find_template_detail(frame, gray, roi=roi, threshold=SCROLL_UNTIL_SCORE,
                                  places_from=SCROLL_UNTIL_SCORE - SEEN_UNIQUE_MARGIN)
    x1, y1, x2, y2 = roi
    fits, rejected = [], None
    for place in detail["places"]:
        box = _place_box(place)
        if not (box[0] >= x1 and box[1] >= y1 and box[2] <= x2 and box[3] <= y2):
            continue             # partly outside the list area does not count
        diff = colour_diff(patch, frame, place["x"], place["y"])
        place = {**place, "colour_diff": diff}
        if diff is not None and diff <= SCROLL_UNTIL_COLOUR:
            fits.append(place)
        elif rejected is None and float(place["score"]) >= SCROLL_UNTIL_SCORE:
            rejected = place
    return detail, fits, rejected


def _until_hit(fits):
    """The place that counts as the match, or None."""
    return fits[0] if fits and float(fits[0]["score"]) >= SCROLL_UNTIL_SCORE else None


def _until_problem(detail, fits, label, why):
    """The refusal text when a match cannot be told from another place, or None.
    The same uniqueness rule as an anchor, named by condition."""
    from core.vision import DETAIL_MAX_PLACES
    if len(detail["places"]) >= DETAIL_MAX_PLACES:
        return (f"{label}: the picture matches in {DETAIL_MAX_PLACES} places or more; "
                f"frame something that repeats less — {why}")
    if _until_hit(fits) is None:
        return None
    pair = {"found": True, "score": float(fits[0]["score"]), "best": fits[0],
            "second": fits[1] if len(fits) > 1 else None}
    problem = _anchor_problem(pair, SCROLL_UNTIL_SCORE, SEEN_UNIQUE_MARGIN, why)
    return f"{label}: {problem}" if problem else None


def _seen_unique_problem(detail, unique_margin, why):
    """The refusal text when a tap_seen rectangle matches twice, or None."""
    second = detail.get("second") or {}
    if float(second.get("score", 0.0)) >= detail["score"] - unique_margin:
        return (f"the rectangle matches in two places ({detail['score']:.2f} and "
                f"{float(second.get('score', 0.0)):.2f}): frame it with something that tells "
                f"them apart, such as the row's own label — {why}")
    return None


class _Run:
    """One job against one io set. Keeps where it thinks it is."""

    def __init__(self, record, io, log):
        self.record, self.io, self.log = record, io, log
        self.page = None             # page name after a goto
        self.confirmed = False       # its marker was seen
        self.index = 0
        self.step_number = 0
        self.list_at = None          # "top"/"end" while a step has confirmed it and nothing moved since
        self.top_drags = 0           # drags the last `_scroll_to_top` issued (for the log)
        self.budget = None           # the budget `check()` names when it is not the job's max_s
        self.deadline = float("inf")  # `go()` sets the job's own; until then nothing is overdue

    # -- helpers ----------------------------------------------------------
    def screen(self):
        img = self.io["screen"]()
        if img is None:
            raise JobStop("no screenshot")
        return img

    def left(self):
        """Seconds the job may still spend."""
        return max(0.0, self.deadline - time.monotonic())

    def check(self):
        if self.io.get("cancelled") and self.io["cancelled"]():
            raise JobStop("cancelled")
        if self.record["cancel"]:
            raise JobStop("cancelled")
        if time.monotonic() > self.deadline:
            # The budget that ran out, by name: during a restore it is
            # RESTORE_TOP_S, not the job's max_s, and saying max_s there sent
            # the reader to the wrong number (review of PR #252).
            budget = self.budget or f"max_s {self.record['job']['max_s']:.0f}"
            raise JobStop(f"out of time ({budget})")

    def _check_after_stop(self, number, step):
        """A scroll_until answered, but the job still checks cancel and time."""
        try:
            self.check()
        except JobStop:
            self.record["failed_step"] = f"{number} ({step['type']})"
            raise

    def _send_tap(self, x, y):
        """Every tap a step decides on. Checked again here: finding the place
        takes frames, matching and sometimes a wait, and a job that was
        cancelled or ran out of time in between must not act. Going back to the
        mine does not use this: a cancelled job still does that."""
        self.check()
        self.io["tap"](x, y)

    def found(self, img, marker):
        from core.vision import find_template
        template, roi, threshold = marker
        return find_template(img, template, roi=tuple(roi), threshold=threshold)

    def _dragged(self):
        """A drag went out on the page the job is on: its list may have moved
        and must be put back (section 9).

        Kept in `record`, not on `_Run`. A yielded job is rerun with a FRESH
        `_Run`, and the game keeps a menu page's scroll, so `scroll_until` can
        answer from the frame it reads before any drag -- the rerun would then
        drag nothing, mark nothing, and the teardown would report "not needed"
        on a list still scrolled down. The record survives the rerun, which is
        why `gems_before` lives there too (CodeRabbit, PR #252).

        A list of pages, not one page: a job that scrolls Cards and then
        Archaeology must not have the second erase the first. A list and not a
        set because the record is written as JSON."""
        page = self.page
        if page and page not in self.record["dragged"]:
            self.record["dragged"].append(page)

    def _put_back(self, page):
        """`page`'s list is at its top again (or as near as can be shown):
        nothing is owed for it."""
        if page in self.record["dragged"]:
            self.record["dragged"].remove(page)

    def _page_marker_found(self, frame):
        entry = screens.get(self.page) if self.page else None
        marker = entry["marker"] if entry else None
        return bool(marker) and self.found(frame, marker)["found"]

    def poll(self, predicate, timeout_s):
        from core.poll import poll_frames
        self.check()
        img, matched = poll_frames(self.io["screen"], predicate, min(timeout_s, self.left()),
                                   step_s=0.15, sleep=self.io["sleep"],
                                   cancelled=self.io.get("cancelled"))
        if not matched:
            # A deadline that passed while polling is the reason, not "the page
            # did not open": the job gets the message that explains it.
            self.check()
        return img, matched

    # -- steps ------------------------------------------------------------
    SKIPPED_URGENT = "skipped: urgent work is waiting"

    def _restore_leaving(self):
        """Put the list of the page `goto` is about to leave back at its top
        (docs/AGENT_JOBS_V2.md 4.5, 9: a job that scrolls two pages puts the
        first back too, not only the last).

        Cancellation and the job's deadline are checked first: a cancelled or
        out-of-time job drags nothing. Urgent work is `restore_list`'s own
        check: it returns "skipped: urgent work is waiting" without dragging
        and leaves the page pending, and the job then gives way (`_Yield`)
        instead of navigating while urgent work waits for the lock -- the page
        stays owed, so a later restore or the rerun still restores it.
        `restore_list` puts the job's own deadline and budget back and never
        raises: a failed restore is logged and recorded, and the goto still
        happens."""
        self.check()
        result = self.restore_list(page=self.page)
        if result == self.SKIPPED_URGENT:
            raise _Yield(self.step_number)
        # `restore_list` never raises, so a cancel that arrived during it comes
        # back as a word: without this the job would walk back to the mine and
        # tap on through, and a cancelled job does not act (section 9).
        self.check()

    def goto(self, step):
        # Before the reset below forgets which page this job is leaving, and
        # before the walk back to the mine: restore it if it is owed one.
        if self.page and self.page in self.record["dragged"]:
            self._restore_leaving()
        from features import ui_nav
        name = step["page"]
        entry = screens.get(name)
        self.page, self.confirmed = None, False
        page_now = ui_nav.where(self.screen())
        if page_now != "mine":
            page_now = ui_nav.back_to_mine(self.io["screen"], self.io["tap"], self.io["sleep"], self.log)
            if page_now != "mine":
                raise JobStop(f"could not start from the mine (on {page_now})")
        kind, x, y, template = entry["open"]
        if kind == "menu":
            self._open_menu()
            img = self.screen()
            if template:
                match = self.found(img, (template, screens.MENU_TILE_ROI, 0.85))
                if match["found"]:
                    x, y = match["cx"], match["cy"]
                else:
                    self.log(f"[JOB] {name}: tile template not matched, tapping its place ({x},{y})")
        self._send_tap(x, y)
        self._confirm(name, entry)

    def _open_menu(self):
        from features import ui_nav
        img = self.screen()
        if self.found(img, ("workflows/menu/main_menu_tpl.png", (375, 1451, 528, 1574), 0.85))["found"]:
            self._send_tap(*screens.MENU_BUTTON)
        else:
            raise JobStop("the main menu button is not on this screen")
        _img, ok = self.poll(lambda i: ui_nav.where(i) == "main_menu", 2.5)
        if not ok:
            raise JobStop("the main menu did not open")

    def _confirm(self, name, entry):
        """After the opening tap: the page's own marker, else "a menu page is
        open" - which never counts as this page (docs/AGENT_JOBS.md 'Pages')."""
        from features import ui_nav
        if entry["marker"]:
            _img, ok = self.poll(lambda i: self.found(i, entry["marker"])["found"], 3.0)
            if not ok:
                raise JobStop(f"page '{name}' did not open (its marker was not found)")
            self.page, self.confirmed = name, True
            self.log(f"[JOB] on {name}")
            return
        _img, ok = self.poll(lambda i: ui_nav.where(i) in MENU_PAGE_WHERE, 3.0)
        if not ok:
            raise JobStop(f"nothing opened where page '{name}' was expected")
        self.page, self.confirmed = name, False
        self.log(f"[JOB] a page opened where {name} was tapped; it has no marker, "
                 "so it is reported unconfirmed and never tapped")

    def tap_named(self, step):
        entry = screens.get(self.page) if self.page else None
        if entry is None or not self.confirmed:
            raise JobStop(f"not on a confirmed page, so '{step['name']}' is not tapped")
        tap = entry["taps"][step["name"]]
        kind, marker = tap[0], tap[-1]
        frame = self.screen()
        if not self._page_marker_found(frame):
            raise JobStop(f"left page '{self.page}' before the tap")
        if kind == "template":
            _k, template, roi = tap[0], tap[1], tap[2]
            match = self.found(frame, (template, roi, 0.85))
            if not match["found"]:
                raise JobStop(f"'{step['name']}' is not on this page (score {match['score']:.2f})")
            x, y = match["cx"], match["cy"]
        else:
            x, y = tap[1], tap[2]
        box = screens.in_no_tap(self.page, x, y)
        if box:                     # a listed tap must never sit in a no-tap box
            raise JobStop(f"'{step['name']}' sits in the no-tap box {box} of '{self.page}'")
        self._send_tap(x, y)
        if marker:
            _img, ok = self.poll(lambda i: self.found(i, marker)["found"], 2.5)
            if not ok:
                raise JobStop(f"'{step['name']}' did not open what it should")
        else:
            self.io["sleep"](0.5)
        self.log(f"[JOB] tapped {step['name']} on {self.page}")

    def _expect_ready(self, expect, early, frame, dx, dy, step):
        """Resolve the watched region, refuse an animated one, and return it
        with the BEFORE crop from the frame the tap checks used."""
        rect = list(expect["changed"])
        if expect["relative"]:
            x1, y1, x2, y2 = rect
            area = (x2 - x1) * (y2 - y1)
            cx1, cy1 = max(0, x1 + dx), max(0, y1 + dy)
            cx2, cy2 = min(900, x2 + dx), min(1600, y2 + dy)
            visible = max(0, cx2 - cx1) * max(0, cy2 - cy1)
            if visible * 2 < area:
                self._refused(frame, step)
                raise JobStop(
                    f"expect.relative: shifting {rect} by ({dx:+d},{dy:+d}) leaves less than half "
                    f"of it on screen — {step['why']}")
            rect = [cx1, cy1, cx2, cy2]
        x1, y1, x2, y2 = rect
        before = frame[y1:y2, x1:x2]
        if early is not None and _expect_differs(early[y1:y2, x1:x2], before):
            self._refused(frame, step)
            raise JobStop(
                f"expect.changed {rect}: the region is animated before the tap (it changed in "
                f"the last {EXPECT_PRE_S:g} s), so a change proves nothing; it must be framed "
                f"tighter — {step['why']}")
        return rect, before.copy()

    def _expect_after(self, expect, rect, before_area):
        """Poll fresh frames for a change and then two consecutive frames whose
        region is the same. One timeout covers both. Returns (effect, settled,
        last_frame).

        The change is measured against the frame before the tap, not the frame
        before: a slow fade can stay under the pixel count at every step."""
        state = {"changed": False, "previous": before_area}
        last = {"frame": None}

        def seen(img):
            last["frame"] = img
            if img is None:
                return False
            area = img[rect[1]:rect[3], rect[0]:rect[2]]
            moving = _expect_differs(state["previous"], area)
            state["previous"] = area
            if state["changed"]:
                return not moving
            state["changed"] = _expect_differs(before_area, area)
            return False

        frame, settled = self.poll(seen, expect["timeout_s"])
        if frame is not None:
            last["frame"] = frame
        return ("changed" if state["changed"] else "none"), settled, last["frame"]

    def _expect_none(self, expect, rect, last_frame, fallback, step):
        """The tap had no visible effect: record its refusal and stop, never retry."""
        self._refused(last_frame if last_frame is not None else fallback, step)
        raise JobStop(
            f"the tap had no visible effect in {rect} within {expect['timeout_s']:g} s: "
            f"the game may have dropped it, or the change shows somewhere else — {step['why']}")

    def tap_seen(self, step):
        """Tap a rectangle the agent framed in an earlier capture, if it is
        still there. The rectangle is the template: the engine re-finds it on
        a fresh frame and taps the point inside it, so what was checked is
        what is tapped. Refused when it is not there, has moved further than
        SEEN_PAD, or is not the only one of its kind on the screen."""
        from core.vision import find_template_detail
        if not self.confirmed or not self.page:
            raise JobStop(f"not on a confirmed page, so nothing is tapped ({step['why']})")
        _check_place(self.page, step["at"], "tap_seen")   # again, against the page we are on
        patch = self._patch(step["capture"], step["rect"])
        expect = step.get("expect")
        early = None
        if expect:
            early = self.screen()
            self.io["sleep"](EXPECT_PRE_S)
        frame = self.screen()
        x1, y1, x2, y2 = step["rect"]
        window = (max(0, x1 - SEEN_PAD), max(0, y1 - SEEN_PAD),
                  min(900, x2 + SEEN_PAD), min(1600, y2 + SEEN_PAD))
        near = find_template_detail(frame, patch, roi=window, threshold=SEEN_THRESHOLD)
        whole = find_template_detail(frame, patch, threshold=SEEN_THRESHOLD)
        if not near["found"]:
            self._refused(frame, step)
            raise JobStop(f"the rectangle {step['rect']} is not there any more "
                          f"(best {near['score']:.2f} within {SEEN_PAD} px) — {step['why']}")
        # Unique on the whole screen, not just where it was: two identical rows
        # are how a tap lands on the wrong one (docs/AGENT_JOBS.md).
        problem = _seen_unique_problem(whole, SEEN_UNIQUE_MARGIN, step["why"])
        if problem:
            self._refused(frame, step)
            raise JobStop(problem)
        best = near["best"]
        # The one being tapped must be the frame's own best, or a nearer
        # lookalike could be tapped while the real target sits elsewhere
        # (CodeRabbit).
        winner = whole.get("best") or {}
        if (winner.get("x"), winner.get("y")) != (best["x"], best["y"]):
            self._refused(frame, step)
            raise JobStop(
                f"the rectangle is {near['score']:.2f} here but {whole['score']:.2f} at "
                f"({winner.get('x')},{winner.get('y')}): it is not the one it was — {step['why']}")
        dx, dy = best["x"] - x1, best["y"] - y1
        x, y = step["at"][0] + dx, step["at"][1] + dy
        _check_place(self.page, [x, y], "tap_seen")       # and where it actually moved to
        expect_rect = before_area = None
        if expect:
            expect_rect, before_area = self._expect_ready(expect, early, frame, dx, dy, step)
        self._send_tap(x, y)
        # Recorded before the wait: the job's time can run out in it, and the
        # tap has been sent by then.
        entry = {"why": step["why"], "at": [x, y], "moved": [dx, dy],
                 "score": round(near["score"], 3), "effect": "unknown" if expect else "not checked"}
        self.record.setdefault("seen_taps", []).append(entry)
        effect, last_frame = entry["effect"], None
        if expect:
            effect, settled, last_frame = self._expect_after(expect, expect_rect, before_area)
            entry["effect"] = effect
            if effect == "changed" and not settled:
                entry["settled"] = False
        line = (f"[JOB] tap_seen ({x},{y}) score {near['score']:.2f}"
                + (f", moved {dx:+d},{dy:+d} px" if (dx or dy) else ""))
        if expect:
            line += f", effect {effect}"
        self.log(line + f": {step['why']}")
        if effect == "none":
            self._expect_none(expect, expect_rect, last_frame, frame, step)
        if not expect:
            self.io["sleep"](0.5)

    def tap(self, step):
        """Locate with an anchor, aim at `at`, verify in place (4.1)."""
        from core.vision import find_template_detail
        if not self.confirmed or not self.page:
            raise JobStop(f"not on a confirmed page, so nothing is tapped ({step['why']})")
        anchor = step.get("anchor")
        source_capture = anchor["capture"] if anchor else step.get("capture")
        bare = not anchor and not source_capture and not step.get("verify")
        expect = step.get("expect")
        early = None
        if expect:
            early = self.screen()
            self.io["sleep"](EXPECT_PRE_S)
        frame = self.screen()
        if bare:
            from features import ui_nav
            if ui_nav.where(frame) == "mine":
                self._refused(frame, step)
                raise JobStop(f"bare `at` is not tapped on the mine — {step['why']}")
        if not self._page_marker_found(frame):
            self._refused(frame, step)
            raise JobStop(f"left page '{self.page}' before the tap")
        min_score = float(step.get("min_score", SEEN_THRESHOLD))
        unique_margin = float(step.get("unique_margin", SEEN_UNIQUE_MARGIN))
        dx = dy = 0
        score = second = colour = None
        if anchor:
            patch, patch_gray = self._tap_patch(
                anchor["capture"], anchor["rect"], "anchor", frame, step)
            detail = find_template_detail(frame, patch, threshold=min_score)
            problem = _anchor_problem(detail, min_score, unique_margin, step["why"])
            if problem:
                self._refused(frame, step)
                raise JobStop(problem)
            runner = detail.get("second") or {}
            second = float(runner.get("score", 0.0))
            self._tap_contrast(frame, detail["best"], patch_gray, "anchor", step)
            colour = self._tap_colour(frame, detail["best"], patch, step)
            dx = detail["best"]["x"] - anchor["rect"][0]
            dy = detail["best"]["y"] - anchor["rect"][1]
            score = detail["score"]
            target = (step["at"] if step.get("at") is not None
                      else _tap_point(None, anchor["rect"], "tap"))
        else:
            target = step["at"]
        x, y = target[0] + dx, target[1] + dy
        if not (0 <= x < 900 and 0 <= y < 1600):
            self._refused(frame, step)
            raise JobStop(f"the tap point ({x},{y}) is outside the 900x1600 screen — {step['why']}")
        try:
            _check_place(self.page, [x, y], "tap")
        except ValueError as exc:
            self._refused(frame, step)
            raise JobStop(str(exc)) from exc
        verified = "anchor" if anchor and step.get("at") is None else (
            "patch" if source_capture else "page")
        identity = None
        if verified == "patch":
            verify_rect, verify_default = _tap_verify_patch(step)
            patch, patch_gray = self._tap_patch(
                source_capture, verify_rect, "verify", frame, step, default=verify_default)
            sx1, sy1, sx2, sy2 = (verify_rect[0] + dx, verify_rect[1] + dy,
                                  verify_rect[2] + dx, verify_rect[3] + dy)
            roi = [sx1 - TAP_VERIFY_SLOP, sy1 - TAP_VERIFY_SLOP,
                   sx2 + TAP_VERIFY_SLOP, sy2 + TAP_VERIFY_SLOP]
            check = find_template_detail(frame, patch, roi=roi, threshold=min_score)
            if not check["found"]:
                self._refused(frame, step)
                raise JobStop(f"verify failed: best score {check['score']:.2f} < "
                              f"{min_score:.2f} at the shifted position — {step['why']}")
            here = check["best"]
            # The match may sit TAP_VERIFY_SLOP px aside, so a point on the very
            # edge of the rectangle can fall outside what was matched.
            if not (here["x"] <= x < here["x"] + here["w"] and here["y"] <= y < here["y"] + here["h"]):
                self._refused(frame, step)
                raise JobStop(f"verify: the tap point ({x},{y}) is on the edge of the verify rect and "
                              f"outside the matched area; give a rect with some room around it — {step['why']}")
            self._tap_contrast(frame, here, patch_gray, "verify", step)
            # `score` is the place that is tapped, `second` the best other
            # place, which may score higher: then only the position says which
            # of them this is.
            whole = find_template_detail(frame, patch, threshold=min_score)
            best = whole["best"]
            other = (whole.get("second") if (best["x"], best["y"]) == (here["x"], here["y"]) else best) or {}
            score, second = float(check["score"]), float(other.get("score", 0.0))
            identity = "position" if second >= score - unique_margin else "unique"
        expect_rect = before_area = None
        if expect:
            expect_rect, before_area = self._expect_ready(expect, early, frame, dx, dy, step)
        self._send_tap(x, y)
        result = {"step": self.step_number, "type": "tap", "why": step["why"],
                  "at": [x, y], "moved": [dx, dy], "verified": verified}
        if verified == "patch":
            result["identity"] = identity
        result["score"] = round(score, 3) if score is not None else None
        result["second"] = round(second, 3) if second is not None else None
        result["colour_diff"] = round(colour, 1) if colour is not None else None
        result["effect"] = effect = "unknown" if expect else "not checked"
        self.record["results"].append(result)     # before the wait, as in tap_seen
        last_frame = None
        if expect:
            effect, settled, last_frame = self._expect_after(expect, expect_rect, before_area)
            result["effect"] = effect
            if effect == "changed" and not settled:
                result["settled"] = False
        line = f"[JOB] tap ({x},{y}) {verified}"
        if verified == "patch":
            line += f" identity {identity}"
        if score is not None:
            line += f" score {score:.2f}"
        if second is not None:
            line += f" second {second:.2f}"
        if colour is not None:
            line += f" colour_diff {colour:.1f}"
        if dx or dy:
            line += f", moved {dx:+d},{dy:+d} px"
        if expect:
            line += f", effect {effect}"
        self.log(line + f": {step['why']}")
        if effect == "none":
            self._expect_none(expect, expect_rect, last_frame, frame, step)
        if not expect:
            self.io["sleep"](0.5)

    def _tap_colour(self, frame, best, patch, step):
        """Refuse an anchor match that has the right shape in another row's
        colours, and return the colour difference. Uniqueness cannot catch
        this: when the framed row has scrolled out of view, ONE look-alike is
        left, so the search looks more confident, not less. A difference that
        cannot be measured is refused too: no verdict is not a pass."""
        from core.colour import colour_diff
        diff = colour_diff(patch, frame, best["x"], best["y"])
        if diff is None:
            self._refused(frame, step)
            raise JobStop(
                f"anchor: the shape matches at ({best['x']},{best['y']}) but its colours cannot be "
                f"checked (no colour verdict, limit {TAP_COLOUR}): the rectangle is not in colour, is "
                f"8 px or less on a side, or runs off the edge of the frame — no verdict is not a "
                f"pass — {step['why']}")
        if diff > TAP_COLOUR:
            self._refused(frame, step)
            raise JobStop(
                f"anchor: the shape matches at ({best['x']},{best['y']}) but the colours are those "
                f"of another row (colour difference {diff:.1f} > {TAP_COLOUR}): the row it was "
                f"framed on may have scrolled out of view — frame the picture inside the card "
                f"rather than the whole card — {step['why']}")
        return diff

    def _tap_patch(self, capture, rect, which, frame, step, default=False):
        """Cut a patch and refuse one too flat to match meaningfully."""
        patch = self._patch(capture, rect)
        gray, problem = _tap_patch_gray(patch, rect, which, step["why"], default=default)
        if problem:
            self._refused(frame, step)
            raise JobStop(problem)
        return patch, gray

    def _tap_contrast(self, frame, best, patch_gray, which, step):
        """Refuse a match that is dimmer or stronger than the patch. The match
        score ignores brightness and contrast, so a page dimmed behind a dialog
        still scores 1.00."""
        import cv2
        area = frame[best["y"]:best["y"] + best["h"], best["x"]:best["x"] + best["w"]]
        gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY) if area.ndim == 3 else area
        ratio = float(gray.std()) / float(patch_gray.std())
        if not TAP_CONTRAST[0] <= ratio <= TAP_CONTRAST[1]:
            self._refused(frame, step)
            raise JobStop(
                f"{which}: the place matches but has {ratio:.2f} times the contrast of the capture "
                f"(allowed {TAP_CONTRAST[0]}-{TAP_CONTRAST[1]}): the page is dimmed behind something, "
                f"or the button is in another state (selected, disabled) — {step['why']}")

    def _refused(self, frame, step):
        """A refused tap hands back the frame that caused it, so the agent can
        see what the page looks like now instead of guessing (CodeRabbit)."""
        try:
            self.keep("refused", frame)
        except Exception as exc:
            self.log(f"[JOB] could not save the refusal frame: {type(exc).__name__}: {exc}")

    def _patch(self, capture, rect):
        """The rectangle, cut out of the capture the agent named."""
        img = _capture_frame(capture, self.record["id"])
        x1, y1, x2, y2 = rect
        return img[y1:y2, x1:x2]

    def capture(self, step, img=None, suffix=""):
        img = self.screen() if img is None else img
        rect = step.get("rect")
        if rect is not None:
            x1, y1, x2, y2 = rect
            img = img[y1:y2, x1:x2]
        return self.keep(f"{step['name']}{suffix}", img, rect=rect)

    def read_text(self, step):
        """Read the text in a fresh frame and keep the crop beside it, so a
        doubtful glyph does not cost another job."""
        from core import mono_text
        img = self.screen()
        reading = mono_text.read_text(img, step["rect"], font=step["font"])
        x1, y1, x2, y2 = step["rect"]
        crop = self.keep(step["name"], img[y1:y2, x1:x2], rect=step["rect"])
        doubtful = []
        for line_index, line in enumerate(reading.get("lines", [])):
            for glyph in line.get("glyphs", []):
                margin = glyph.get("margin")
                if (glyph.get("char") == "?"
                        or (isinstance(margin, (int, float)) and not isinstance(margin, bool)
                            and margin < DOUBTFUL_MARGIN)):
                    doubtful.append({**glyph, "line": line_index})
        self.record["results"].append({
            "step": self.step_number, "type": "read_text", "name": step["name"],
            "text": reading["text"], "worst_score": reading["worst_score"],
            "unknown": reading["unknown"], "doubtful": doubtful, "crop": str(crop)})
        self.log(f"[JOB] read_text {step['name']} (worst {reading['worst_score']:.2f}, "
                 f"{reading['unknown']} unknown)")

    def keep(self, name, img, rect=None):
        """Save a frame as a capture of this job."""
        self.index += 1
        path = _save_png(self.record, self.index, name, img)
        entry = {"name": name, "path": str(path), "page": self.page,
                 "page_confirmed": self.confirmed,
                 "at": time.strftime("%H:%M:%S"), **_facts()}
        if rect is not None:
            entry["rect"] = list(rect)
        self.record["captures"].append(entry)
        self.log(f"[JOB] capture {name} -> {path}")
        return path

    def _list_frame(self):
        """A fresh frame that still shows the page. The marker may be under the
        new-floor banner (it is on Contracts), so one miss is looked at again."""
        img = self.screen()
        if self.confirmed and not self._page_marker_found(img):
            img, back = self.poll(self._page_marker_found, SCROLL_MARKER_S)
            if not back:
                raise JobStop(f"left page '{self.page}' while scrolling")
        return img

    def _scroll_to_top(self, guard=None, guard_note="during the restore"):
        """Drag the list to its top and confirm it with the scrollbar thumb.

        One shape in every case, success or not:
        {"at_top": True|False|None, "why": str, "drags": int, "thumb": [top, bottom]|None}

        at_top True, why "thumb": the thumb top was within SCROLL_TOP_EDGE_PX of
        one of the page's list_tops and one more drag left both ends of the
        thumb within SCROLL_TOP_STILL_PX (at the edge the bar is clipped, so its
        top alone reaches the edge slightly early).
        at_top False, why "drag limit": a thumb was seen but the top was not
        confirmed (a list that arrives with the last drag has none left for it).
        at_top False, why "not moving": SCROLL_TOP_STILL_DRAGS drags left the
        thumb where it was, but that is no known top. Ignored drags, or a wrong
        list_tops: job 1227-0111-cb7 dragged 16 times at the top of Cards.
        at_top None, why "no scrollbar": the page has no track or no thumb was
        seen; two still views in a row end it, or SCROLL_TOP_BLIND_DRAGS (the
        mine moving behind the list can keep any view from being still), and it
        is never called true.
        A drag for which scroll() returns False raises JobStop.

        `guard`, when given, is called before EVERY drag and must still say the
        page is there; `_scroll_to_top` raises JobStop (naming `guard_note`)
        when it does not. Both callers that can outlive the page pass one: the
        restore, because its teardown runs after any outcome, and the
        `scroll_top` step, so a page that closes mid-step stops the drags
        instead of blind-dragging on whatever replaced it (the hole that was
        closed for the restore first; the restore still needs one because a
        page with no marker is held up by `ui_nav.where` alone and once it
        closes the drags land on the mine).
        """
        from core import scrollbar
        from core.scroll import scroll
        entry = screens.get(self.page)
        track = entry.get("track")
        tops = entry.get("list_tops") or ()
        area = entry["scroll"]

        drags, still, stuck = 0, 0, 0
        self.top_drags = 0           # named in a restore's log line even when it raises
        previous = self._list_frame()
        thumb = scrollbar.thumb(previous, track)
        last = thumb                 # the reading before this drag, None if unreadable
        seeker = _TopSeeker(tops)
        seeker.see(thumb)            # already there: one confirming drag is enough
        while drags < SCROLL_TOP_DRAGS:
            self.check()         # cancel and the time limit before every drag
            if guard is not None:
                if not guard():
                    raise JobStop(f"the page '{self.page}' closed {guard_note} "
                                  f"after {drags} drag(s)")
                # The guard reads a frame and may poll SCROLL_MARKER_S, so the
                # check above it is up to 2.5 s old: a cancel arriving in that
                # window would otherwise still get one drag (review of PR #252).
                self.check()
            self._dragged()      # the drag goes out: the list may move
            if not scroll("down", area=area, distance=SCROLL_TOP_DRAG_PX,
                          duration_ms=SCROLL_TOP_DRAG_MS):
                raise JobStop("a scroll failed on the way to the top of the list")
            drags += 1
            self.top_drags = drags
            self.io["sleep"](SCROLL_TOP_SETTLE_S)
            img = self._list_frame()
            seen = scrollbar.thumb(img, track)
            if seen is not None:
                stuck = stuck + 1 if _same_thumb(last, seen) else 0
                thumb = last = seen
                at_top = _at_list_top(seen, tops)
                if seeker.see(seen):
                    self._put_back(self.page)   # at the top: nothing left to restore
                    return {"at_top": True, "why": "thumb", "drags": drags,
                            "thumb": [seen[0], seen[1]]}
                if stuck >= SCROLL_TOP_STILL_DRAGS and not at_top:
                    return {"at_top": False, "why": "not moving", "drags": drags,
                            "thumb": [seen[0], seen[1]]}
                still, previous = 0, img
                continue      # a thumb seen: the still-view rule does not apply
            seeker.see(None)
            last, stuck = None, 0
            still = still + 1 if _same_view(previous, img) else 0
            previous = img
            if still >= SCROLL_TOP_STILL_VIEWS or (thumb is None and drags >= SCROLL_TOP_BLIND_DRAGS):
                return {"at_top": None, "why": "no scrollbar", "drags": drags, "thumb": None}
        if thumb is not None:
            return {"at_top": False, "why": "drag limit", "drags": drags,
                    "thumb": [thumb[0], thumb[1]]}
        return {"at_top": None, "why": "no scrollbar", "drags": drags, "thumb": None}

    def scroll_top(self, step):
        """Drag the list to its top and confirm it; stop the job unless it is."""
        # The same per-drag page guard the restore uses: on a page with no
        # marker (Workshop, Prestige, Drones) `_list_frame` checks nothing, so
        # without it the step dragged blind after the page was gone.
        result = self._scroll_to_top(guard=lambda: self._page_still_up(self.page),
                                     guard_note="while scrolling to the top")
        self.record["results"].append({"type": "scroll_top", "step": self.step_number, **result})
        self.log(f"[JOB] scroll_top: at_top {_json_word(result['at_top'])} "
                 f"({result['why']}, {result['drags']} drag(s))")
        if result["at_top"] is not True:
            raise JobStop(f"the top of the list was not confirmed ({result['why']}); "
                          "what follows relies on it")
        self.list_at = "top"

    def _until_conditions(self, step, frame):
        """Cut and check every scroll_until condition's patch once."""
        conditions = []
        for group in ("found", "absent"):
            for index, cond in enumerate(step.get(group, ())):
                label = f"{group}[{index}]"
                patch = self._patch(cond["capture"], cond["rect"])
                gray, problem = _tap_patch_gray(patch, cond["rect"], label, step["why"])
                if problem:
                    self._refused(frame, step)
                    raise JobStop(problem)
                conditions.append({"group": group, "label": label,
                                   "rect": cond["rect"], "gray": gray, "patch": patch})
        return conditions

    def _until_match(self, frame, conditions, roi, step, nearest, survey=None):
        """The first scroll_until condition matching in the list area, found
        before absent. A grey place counts only when its colours also fit
        (core.colour); the best fitting place must be unique, as an anchor
        does. `nearest` (a dict) keeps the best grey place a `found` picture
        reached without matching, not rounded: its score and colour difference
        are compared with the limits.

        `survey` (a dict), if given, is overwritten with what THIS frame held,
        over EVERY `found` picture and not only the ones looked at before the
        answer: `places`, the most grey candidates any one of them had, and
        `rejected`, the one place among them with the best score that was the
        right shape in the wrong colours. A `not found` over many candidates
        is a badly framed picture rather than evidence of absence
        (2026-12-27). The decision below stops at the first picture that
        answers, so a hit finishes the survey afterwards (`_survey_rest`):
        a job with a tight picture and a chrome one must not report the tight
        picture's 4 candidates and hide the chrome picture's 26, which is the
        inference the field exists to prevent (review of PR #236)."""
        if survey is not None:
            survey.clear()
        for index, cond in enumerate(conditions):
            detail, fits, rejected = _until_places(frame, cond["gray"], cond["patch"], roi)
            _survey_add(survey, cond, detail, rejected)
            best = detail["best"]
            if best is None:
                continue
            problem = _until_problem(detail, fits, cond["label"], step["why"])
            if problem:
                self._refused(frame, step)
                raise JobStop(problem)
            place = _until_hit(fits)
            if place:
                # The survey describes the frame, so it must not stop where the
                # decision does. Places only: a later picture's refusal is not
                # this answer's, and must not raise.
                _survey_rest(frame, conditions[index + 1:], roi, survey)
                return {"group": cond["group"], "label": cond["label"], "box": _place_box(place),
                        "score": round(float(place["score"]), 3),
                        "colour_diff": round(place["colour_diff"], 1)}
            if cond["group"] != "found":
                continue
            place = rejected or (fits[0] if fits else None if detail["found"] else best)
            score = float(place["score"]) if place else 0.0
            if score > nearest.get("score", 0):
                nearest.update(condition=cond["label"], score=score, box=_place_box(place),
                               colour_diff=place.get("colour_diff"))
        return None

    def scroll_until(self, step):
        """Drag a list toward one end until a condition matches on a frame, or
        the list is seen to its end (docs/AGENT_JOBS_V2.md 4.5)."""
        from core import scrollbar
        from core.list_motion import list_motion
        entry = screens.get(self.page)
        track = entry.get("track")
        tops = entry.get("list_tops") or ()
        area = entry["scroll"]
        toward = step["toward"]
        roi = _list_area(self.page)
        area_height = roi[3] - roi[1]
        tallest = max((cond["rect"][3] - cond["rect"][1]
                       for group in ("found", "absent")
                       for cond in step.get(group, ())), default=0)

        img = self._list_frame()
        conditions = self._until_conditions(step, img)
        first_thumb = scrollbar.thumb(img, track)
        # One frame cannot prove an end: within a few px of it the thumb looks the
        # same, and each px of thumb is several px of list. An earlier step must
        # have confirmed it with a second view.
        confirmed, self.list_at = self.list_at, None
        from_end = (confirmed == "top" and _at_list_top(first_thumb, tops)
                    if toward == "bottom"
                    else confirmed == "end" and _at_list_end(first_thumb, track))
        covered = True
        seeker = _TopSeeker(tops) if toward == "top" else None
        if seeker is not None:
            seeker.see(first_thumb)
        previous, drags, still = img, 0, 0
        moves, nearest = [], {}      # px per drag (0: none, None: unknown); the best score without a match
        survey = {}                  # what the frame that answers held: candidates, best wrong-colour place

        def near():
            return nearest.get("score", 0) >= SCROLL_UNTIL_NEAR

        def record_answer(found, matched, box, score, stopped_by, frame, colour=None):
            path = self.keep(step["name"], frame)
            best = (dict(nearest, score=round(nearest["score"], 3),
                         colour_diff=(round(nearest["colour_diff"], 1)
                                      if nearest.get("colour_diff") is not None else None))
                    if nearest else None)
            result = {"type": "scroll_until", "step": self.step_number,
                      "name": step["name"], "found": found, "matched": matched,
                      "box": box, "score": score, "colour_diff": colour,
                      "stopped_by": stopped_by,
                      "drags": drags, "from_end": from_end, "covered": covered,
                      "moves": moves, "nearest": best,
                      "places": survey.get("places"), "rejected": survey.get("rejected")}
            self.record["results"].append(result)
            line = f"[JOB] scroll_until {step['name']}: found {_json_word(found)}"
            if matched:
                line += f" ({matched} box {box} score {score})"
            line += (f", stopped_by {_json_word(stopped_by)}, {drags} drag(s)"
                     f", from_end {_json_word(from_end)}, covered {_json_word(covered)}"
                     f" -> {path}: {step['why']}")
            if near():
                line += f", nearest {best['condition']} {best['score']} at {best['box']}"
                if (nearest["colour_diff"] or 0) > SCROLL_UNTIL_COLOUR:
                    line += f" in other colours ({best['colour_diff']})"
            if survey.get("rejected"):
                line += (f", best in other colours {survey['rejected']['score']}"
                         f" at {survey['rejected']['box']}"
                         f" ({survey['rejected']['colour_diff']})")
            if not found and (survey.get("places") or 0) >= UNTIL_CROWDED_PLACES:
                line += (f", {survey['places']} candidates in the last frame:"
                         " the picture may be framed on something every row shares")
            self.log(line)
            return result

        def answer_match(match, frame):
            if match["group"] == "found":
                record_answer(True, match["label"], match["box"], match["score"],
                              None, frame, match["colour_diff"])
                return
            # absent: the caller says the list does not hold it past here. A near
            # match on the way contradicts that.
            record_answer(None if near() else False, match["label"], match["box"],
                          match["score"], "absent", frame, match["colour_diff"])
            raise _Stopped("inconclusive" if near() else "done")

        match = self._until_match(img, conditions, roi, step, nearest, survey)    # before any drag
        if match is not None:
            answer_match(match, img)
            return

        while drags < step["max_drags"]:
            self.check()         # cancel and the time limit before every scroll_until drag
            from core.scroll import scroll
            direction = "up" if toward == "bottom" else "down"
            self._dragged()      # the drag goes out: the list may move
            if not scroll(direction, area=area, distance=LIST_DRAG_PX,
                          duration_ms=LIST_DRAG_MS):
                raise JobStop(f"a scroll failed while moving toward the {toward} of the list")
            drags += 1
            self.io["sleep"](SCROLL_TOP_SETTLE_S)
            img = self._list_frame()
            state = _list_state(previous, img, track)
            # Also under a thumb that stayed: a px or two of it is several px of list.
            distance = list_motion(previous, img, roi, toward,
                                   expected=_thumb_expected(previous, img, self.page, toward))
            moves.append(distance)
            if state == "moved" and (distance is None or distance <= 0
                                     or distance + tallest > area_height):
                if covered:          # keep the first such pair: it shows why
                    self.keep(f"{step['name']}-gap-before", previous)
                    self.keep(f"{step['name']}-gap-after", img)
                covered = False
            match = self._until_match(img, conditions, roi, step, nearest, survey)
            if match is not None:
                answer_match(match, img)
                return

            stopped_by = None
            if toward == "bottom" and track is not None and state == "end":
                stopped_by = "end_of_list"
            elif toward == "top" and seeker.see(
                    scrollbar.thumb(img, track) if track is not None else None):
                stopped_by = "end_of_list"
            if stopped_by is None:
                # On a page without a track, alike views are "end" in
                # _list_state; here they are still views, never the end.
                if state in ("still", "end"):
                    still += 1
                    if still >= SCROLL_UNTIL_STILL_VIEWS:
                        stopped_by = "no_movement"
                else:
                    still = 0
            if stopped_by == "end_of_list":
                found = False if (from_end and covered and not near()) else None
                record_answer(found, None, None, None, "end_of_list", img)
                raise _Stopped("done" if found is False else "inconclusive")
            if stopped_by == "no_movement":
                record_answer(None, None, None, None, "no_movement", img)
                raise _Stopped("inconclusive")
            previous = img
        record_answer(None, None, None, None, "max_drags", img)
        raise _Stopped("inconclusive")    # max_drags: no match was seen

    def scroll_capture(self, step):
        """Scan a list from its top: drag as `scroll_until` does and save every
        frame. Each capture after the first records how far the list moved
        (`moved_px`) and how much the two frames overlap (`overlap_px`); the
        last records `complete`: true only when the scan started at a confirmed
        top, saw the end of the list and every pair of frames overlapped by at
        least SCAN_MIN_OVERLAP_PX (a row could otherwise sit in a gap)."""
        from core.list_motion import list_motion
        from core.scroll import scroll
        entry = screens.get(self.page)
        area = entry["scroll"]
        top = self._scroll_to_top()
        self.log(f"[JOB] scroll_capture: from_top {_json_word(top['at_top'])} "
                 f"({top['why']}, {top['drags']} drag(s))")
        track = entry.get("track")
        roi = _list_area(self.page)
        area_height = roi[3] - roi[1]
        previous, frame_no, still = None, 0, 0
        overlapped = True                # every captured pair so far
        while True:
            self.check()
            img = self._list_frame()     # the page marker, waiting out the floor banner
            state = "moved" if previous is None else _list_state(previous, img, track)
            moved = overlap = None
            if previous is not None and state != "still":
                moved = list_motion(previous, img, roi, "bottom",
                                    expected=_thumb_expected(previous, img, self.page, "bottom"))
                overlap = None if moved is None else area_height - moved
            # "end" allows the thumb a px or two, and that is several px of list. So
            # the last view is dropped only when its pixels show that it did not move.
            last_view = state == "end" and moved != 0
            if state == "moved" or last_view:
                if frame_no and not _scan_pair_overlaps(moved, overlap):
                    overlapped = False
                frame_no, still, previous = frame_no + 1, 0, img
                self.capture(step, img, suffix=f"-{frame_no}")
                kept = self.record["captures"][-1]
                if frame_no == 1:
                    kept["from_top"] = top["at_top"]
                else:
                    kept["moved_px"] = moved
                    kept["overlap_px"] = overlap
            if state == "end":
                last = self.record["captures"][-1]
                last["end_of_list"] = True
                last["complete"] = _scan_complete(top["at_top"], True, overlapped)
                self.list_at = "end" if track is not None else None
                self.log(f"[JOB] scroll_capture: the list stopped after {frame_no} frame(s), "
                         f"complete {_json_word(last['complete'])}")
                return
            if state == "still":     # a dropped drag, or an end nothing proves
                still += 1
                if still >= SCROLL_TOP_STILL_VIEWS:
                    last = self.record["captures"][-1]
                    last["end_of_list"] = False
                    last["complete"] = _scan_complete(top["at_top"], False,
                                                      overlapped)
                    self.log(f"[JOB] scroll_capture: the list did not move twice after {frame_no} "
                             f"frame(s), and its scrollbar is not at the end, "
                             f"complete {_json_word(last['complete'])}")
                    return
            elif frame_no >= step["max_frames"]:
                break
            # A failed scroll must not read as "the list ended": the next
            # unchanged frame would close the scan as complete (CodeRabbit).
            self._dragged()  # the drag goes out: the list may move
            if not scroll("up", area=area, distance=LIST_DRAG_PX,
                          duration_ms=LIST_DRAG_MS):
                raise JobStop(f"a scroll failed after {frame_no} frame(s); the scan is partial")
            self.io["sleep"](SCROLL_TOP_SETTLE_S)
        last = self.record["captures"][-1]
        last["end_of_list"] = False
        last["complete"] = _scan_complete(top["at_top"], False, overlapped)
        self.log(f"[JOB] scroll_capture: stopped at max_frames {step['max_frames']}, "
                 f"complete {_json_word(last['complete'])}")

    def call_workflow(self, step):
        # A reader runs to its own end: `max_s` binds before and after it, not
        # inside it (arch_read takes ~20 s; docs/AGENT_JOBS.md).
        if not self.io["call_workflow"](step["target"]):
            raise JobStop(f"the reader '{step['target']}' failed; see the log above")
        self.page, self.confirmed = None, False

    def wait(self, step):
        self.io["sleep"](min(step["seconds"], self.left()))

    def wait_stable(self, step):
        previous = [self.screen()]

        def still(img):
            same = _same_view(previous[0], img)
            previous[0] = img
            return same

        self.poll(still, min(step["timeout_s"], self.left()))

    # -- teardown ----------------------------------------------------------
    def _same_page(self, frame, page, now):
        """Is `frame` still `page`? Its own marker when the page has one, else
        the menu-page check (`ui_nav.where`, MENU_PAGE_WHERE) that `_confirm`
        accepted at the opening tap. The mine, the main menu, a dialog (unknown)
        and a missing frame are none of these."""
        entry = screens.get(page) or {}
        if now not in MENU_PAGE_WHERE:
            return False
        if not entry.get("marker"):
            return True
        return self.found(frame, entry["marker"])["found"]

    def _page_still_up(self, page):
        """A fresh frame says the page the restore is dragging on is still
        there. Used before EVERY restore drag, not only before the first: a
        page with no marker is held up by `ui_nav.where` alone, and once it
        closes the drags land on whatever replaced it.

        One miss is not an answer. The new-floor banner covers a page marker
        for about a second (it does on Contracts), which is why `_list_frame`
        looks again instead of calling the page gone -- the restore drags on
        those same pages, so a single frame would end it with "page closed" on
        a page that never closed (review of PR #252). Costs one frame while
        the page is up and polls only on a miss."""
        from features import ui_nav

        def up(frame):
            return bool(frame is not None
                        and self._same_page(frame, page, ui_nav.where(frame)))
        if up(self.screen()):
            return True
        return bool(self.poll(up, SCROLL_MARKER_S)[1])

    def restore_list(self, page=None, yielded=False):
        """Put a list this job dragged back at its top before the job ends
        (docs/AGENT_JOBS_V2.md 9: a job leaves the list where a reader expects
        it). The top is the target, not the offset the job found (owner,
        2026-12-27).

        `page` is the page owed the restore: `goto` passes the page it is
        about to leave; the teardown passes none and prefers the page the job
        is on when that page is still owed a restore, else the last page
        dragged.

        Returns record["restored"]: "not needed" when the job issued no drag,
        True when the top was confirmed, False when the drags did not confirm
        it, or "skipped: ..." / "failed: ..." in words. Never raises: a restore
        that breaks must not turn a done job into a failed one.

        Nothing is dragged unless the page the drag was issued on is still up:
        a fresh frame, this job's own page, `ui_nav.where` a menu page, and the
        page's marker when it has one. `self.check()` before every drag keeps a
        cancelled job from acting; a job that ran out of time gets RESTORE_TOP_S
        of its own, because a timeout mid-scan is the dirty state this is for.
        The drags are bounded by `_scroll_to_top`: SCROLL_TOP_DRAGS (16) at
        most, 0.9 s drag and 0.6 s settle each."""
        from features import ui_nav
        pending = self.record["dragged"]
        if not pending:
            # True by construction now: "not needed" means no page this job
            # dragged is still owed a restore (CodeRabbit, PR #252).
            #
            # Cleared here as well as in the `finally` below, which this return
            # is in front of: a rerun that put the list back itself (its own
            # `scroll_top` confirmed the top) would otherwise keep the pages
            # the FIRST attempt left behind, and `_finish` would warn "NOT put
            # back (not needed)" about a list that is at its top (review of
            # PR #252, r4).
            self.record["unrestored"] = []
            return "not needed"
        # The page the job is actually on wins when it is owed a restore: a job
        # that dragged A, dragged B and ended back on A used to try B, report
        # "the job ended on 'A', not 'B'" and restore nothing while standing on
        # a page it owes. Any other pending page stays and is reported by
        # `_warn_unrestored`.
        if page is None:
            page = self.page if self.page in pending else pending[-1]
        self.record["restored_on"] = page     # named in the warning `_finish` logs on a failure
        self.top_drags = 0
        # `_restore_top` runs the drags on RESTORE_TOP_S of its own time. The
        # job's own deadline and budget belong to the caller: `goto` calls
        # this mid-run, and the rest of the job must not silently continue on
        # a 30 s budget (or lose the budget that names a timeout).
        previous = (self.deadline, self.budget)
        try:
            return self._restore_top(page, yielded, ui_nav)
        except JobStop as stop:
            word = "skipped" if str(stop) == "cancelled" else "failed"
            self.log(f"[JOB] list restore: {word} on {page} after {self.top_drags} drag(s) "
                     f"({stop})")
            return f"{word}: {stop}"
        except Exception as exc:     # never break the run or the workflow engine
            self.log(f"[JOB] list restore failed on {page} after {self.top_drags} drag(s) "
                     f"({type(exc).__name__}: {exc})")
            return f"failed: {type(exc).__name__}: {exc}"
        finally:
            # Every page this job dragged and did not get back to its top. A
            # second page cannot erase the first, so a job that scrolled two
            # lists and restored one still says so (CodeRabbit, PR #252).
            self.record["unrestored"] = list(self.record["dragged"])
            self.deadline, self.budget = previous

    def _restore_top(self, page, yielded, ui_nav):
        """`restore_list` with its JobStop handling and its "not needed" answer
        already dealt with. Everything that reads the screen or the queue is in
        here, inside the caller's try: `urgent()` sat outside it (review of
        PR #252), and a JobStop from it is the restore's to report, not the
        job's to fail on."""
        urgent = self.io.get("urgent")
        if not yielded and urgent and urgent():
            # Urgent work that arrived during the LAST step raises no _Yield --
            # there is no next step to check it at -- so it would otherwise
            # wait out the restore. Same trade as the yield case (review of
            # PR #252).
            self.log(f"[JOB] list restore: skipped on {page}, urgent work is waiting")
            return self.SKIPPED_URGENT
        if yielded:
            # A job yields so urgent work can have the lock NOW (section 9).
            # Up to SCROLL_TOP_DRAGS drags is ~24 s of dragging; spending it
            # after deciding to give way would be the yield in name only, and
            # auto_prestige is one of the things that preempts us. The job is
            # restart-safe and reruns from step 1, so the rerun restores. Say
            # so loudly rather than quietly: the list is dirty meanwhile.
            self.log(f"[JOB] list restore: skipped on {page}, gave way to urgent work")
            return "skipped: gave way to urgent work"
        if self.page != page:
            self.log(f"[JOB] list restore: skipped, the job ended on '{self.page}', "
                     f"not '{page}'")
            return f"skipped: the job ended on '{self.page}', not '{page}'"
        # Before the first screen read, not after it: `_page_still_up` polls,
        # `poll` calls `check()`, and a job that ran out of time mid-scan is
        # exactly the dirty state this restore exists for -- it gets
        # RESTORE_TOP_S of its own rather than "failed: out of time".
        self.deadline = time.monotonic() + RESTORE_TOP_S
        self.budget = f"RESTORE_TOP_S {RESTORE_TOP_S:.0f}"
        if not self._page_still_up(page):
            # The same check the drags get, banner poll and all: a job that
            # ended while the new-floor banner was up would otherwise skip the
            # restore outright.
            now = ui_nav.where(self.screen())
            self.log(f"[JOB] list restore: skipped, the screen is now {now}, "
                     f"not '{page}'")
            return f"skipped: the screen is now {now}, not '{page}'"
        result = self._scroll_to_top(guard=lambda: self._page_still_up(page))
        self.log(f"[JOB] list restore: {page} at_top {_json_word(result['at_top'])} "
                 f"({result['why']}, {result['drags']} drag(s))")
        if result["at_top"] is None:
            # A page with no track, or no thumb seen: the drags went up and the
            # list is at or near its top, but nothing can prove it. Recorded,
            # NOT warned about -- a page like Workshop has no track, so warning
            # here would fire on every single job and the warning that matters
            # would stop meaning anything (review of PR #252).
            self._put_back(page)
            return f"unconfirmed: {result['why']} ({result['drags']} drag(s))"
        return result["at_top"] is True

    # -- the run ----------------------------------------------------------
    def go(self):
        self.deadline = time.monotonic() + float(self.record["job"]["max_s"])
        doers = {"goto": self.goto, "tap_named": self.tap_named, "tap_seen": self.tap_seen,
                 "tap": self.tap, "capture": self.capture, "read_text": self.read_text,
                 "scroll_capture": self.scroll_capture, "scroll_top": self.scroll_top,
                 "scroll_until": self.scroll_until,
                 "call_workflow": self.call_workflow,
                 "wait": self.wait, "wait_stable": self.wait_stable}
        for number, step in enumerate(self.record["job"]["steps"], 1):
            self.check()
            if self.io.get("urgent") and self.io["urgent"]():
                raise _Yield(number)
            self.step_number = number
            if step["type"] not in LIST_STAYS:
                self.list_at = None
            try:
                doers[step["type"]](step)
            except _Stopped as stop:
                self.record["steps_done"] = number
                remaining = len(self.record["job"]["steps"]) - number
                if remaining:
                    self.log(f"[JOB] scroll_until answered at step {number}; "
                             f"{remaining} later step(s) do not run")
                self._check_after_stop(number, step)
                raise stop
            except JobStop as stop:
                self.record["failed_step"] = f"{number} ({step['type']})"
                raise stop
            self.record["steps_done"] = number
            self.check()             # also after the last step: the lock is given back on time


class _Yield(Exception):
    """An urgent workflow is waiting: the job stops and is run again later."""


SAME_VIEW_DIFF = 12.0            # as STUCK_GUARD_SAME_DIFF: "nothing moved"


def _same_view(a, b):
    """Two frames show the same thing (the 18x32 signature of the stuck guard)."""
    from core import stuck_guard
    sig_a, sig_b = stuck_guard.signature(a), stuck_guard.signature(b)
    if sig_a is None or sig_b is None:
        return False
    return stuck_guard.signature_diff(sig_a, sig_b) < SAME_VIEW_DIFF


def _same_thumb(a, b):
    return a is not None and b is not None and all(
        abs(x - y) <= SCROLL_TOP_STILL_PX for x, y in zip(a, b))


def _at_list_top(seen, tops):
    """Is this thumb at one of the page's list tops for its height?"""
    return seen is not None and any(
        abs(seen[0] - y) <= SCROLL_TOP_EDGE_PX and seen[1] - seen[0] >= height
        for y, height in (tops or ()))


def _at_list_end(seen, track):
    """Is this thumb at the bottom of its track?"""
    return (seen is not None and track is not None
            and seen[1] >= int(track[1]) - 1 - SCROLL_TOP_EDGE_PX)


class _TopSeeker:
    """The top-of-list confirmation rule shared by `_scroll_to_top` and
    `scroll_until` toward "top": the thumb at one of the page's list_tops,
    then one more view that leaves both ends of the thumb within
    SCROLL_TOP_STILL_PX (at the edge the bar is clipped, so its top alone
    reaches the edge slightly early). Call `see` on the starting view to seed
    the candidate; it is confirmed only on a later view after a drag."""

    def __init__(self, tops):
        self.tops = tuple(tops or ())
        self.candidate = None

    def see(self, seen):
        at_top = _at_list_top(seen, self.tops)
        confirmed = at_top and _same_thumb(self.candidate, seen)
        if not confirmed:
            self.candidate = seen if at_top else None
        return confirmed


def _list_area(page):
    """The rectangle a scroll_until match may lie in: x 0 up to the scrollbar
    thumb's first column, y the page's track (or y 150-1390 without one)."""
    from core import scrollbar
    entry = screens.get(page) or {}
    track = entry.get("track")
    y1, y2 = track if track else SCROLL_UNTIL_NO_TRACK_Y
    return [0, int(y1), scrollbar.THUMB_COLUMNS[0], int(y2)]


def _thumb_expected(previous, img, page, toward):
    """The list distance the scrollbar thumb suggests between two frames, in
    `toward` (negative when the thumb moved the other way), or None: the page
    has no px_per_thumb or track, or a thumb cannot be read in either frame.
    A hint for list_motion, never a distance by itself."""
    from core import scrollbar
    entry = screens.get(page) or {}
    ratio, track = entry.get("px_per_thumb"), entry.get("track")
    if not ratio or track is None:
        return None
    was, now = scrollbar.thumb(previous, track), scrollbar.thumb(img, track)
    if was is None or now is None:
        return None
    moved = (now[0] - was[0]) * ratio
    return moved if toward == "bottom" else -moved


def _list_state(previous, img, track):
    """What the drag between two frames did: "moved", "end" or "still".

    With a scrollbar in both frames the thumb decides. "end" needs it at the
    bottom of its track; a thumb that stayed anywhere else is "still": a dropped
    drag, or a list that stops early. The views cannot decide: the mine moving
    behind the list hides a stopped one (job 1226-2337-p23 took the last view
    three times). On a page without a track two alike views are the end, as before;
    on one with a track, a thumb that cannot be read proves no end."""
    from core import scrollbar
    if track is None:
        return "end" if _same_view(previous, img) else "moved"
    was, now = scrollbar.thumb(previous, track), scrollbar.thumb(img, track)
    if was is None or now is None:
        return "still" if _same_view(previous, img) else "moved"
    if not _same_thumb(was, now):
        return "moved"
    return "end" if _at_list_end(now, track) else "still"


def _scan_pair_overlaps(moved, overlap):
    """Do two scan frames overlap enough to show every row? The list must have
    moved forward (moved_px > 0) and the overlap be at least
    SCAN_MIN_OVERLAP_PX; an unknown distance never counts."""
    return (moved is not None and moved > 0
            and overlap is not None and overlap >= SCAN_MIN_OVERLAP_PX)


def _scan_complete(from_top, end_of_list, overlapped):
    """Is a `scroll_capture` complete? Only when its own start was confirmed at the
    top (not that of an earlier scan or capture of the job), its last frame saw the
    end of the list and every pair of frames overlapped."""
    return from_top is True and end_of_list and overlapped


def _json_word(value):
    """True, False or None as the JSON words true, false and null."""
    return json.dumps(value)


def run_one(io, log):
    """Run the oldest waiting job, if there is one. Called by the workflow step
    `agent_job`, so the action lock, cancel and the pause rule are the engine's.
    Returns True (the step never fails the workflow: a bad job is the agent's
    problem, not the bot's)."""
    _recover()
    now = time.time()
    with _lock:
        waiting = [r for r in _jobs.values() if r["status"] == "queued"]
    if not waiting:
        return True
    record = waiting[0]
    off = switched_off()
    if off:
        log(f"[JOB {record['id']}] waiting: {off}")
        return True                  # it waits, as it would during a pause, and expires
    age = now - record["queued_at"]
    if age > float(record["job"]["expires_s"]):
        _finish(record, "expired", f"waited {age:.0f}s without a free moment")
        return True

    # The lock before anything else: a busy lock postpones the whole run
    # (_LockAtInput passes through), and the job stays first in the queue.
    from features import workflows
    workflows.take_lock()

    with _lock:
        record["status"] = "running"
        record["started_at"] = time.time()
        record["attempts"] += 1
        record["waited_s"] = round(record["started_at"] - record["queued_at"], 1)
    log(f"[JOB {record['id']}] started after {record['waited_s']:.1f} s"
        + (f" (attempt {record['attempts']})" if record["attempts"] > 1 else ""))
    run = _Run(record, io, lambda m: log(f"[JOB {record['id']}] {m[6:] if m.startswith('[JOB] ') else m}"))
    status, error = "done", None
    if "gems_before" not in record:      # kept across a yield retry (CodeRabbit)
        record["gems_before"] = _gems(io)
    try:
        run.go()
    except _Yield as yielded:
        status, error = "queued", f"gave way to an urgent workflow at step {yielded.args[0]}"
    except _Stopped as stopped:
        status, error = stopped.status, None
    except JobStop as stop:
        status, error = ("cancelled" if str(stop) == "cancelled" else "failed"), str(stop)
    except Exception as exc:         # never let a job break the workflow engine
        status, error = "failed", f"{type(exc).__name__}: {exc}"
    finally:
        # before the mine: the list page is gone after. `yielded` keeps the
        # restore off the urgent path: see restore_list.
        record["restored"] = run.restore_list(yielded=(status == "queued"))
        record["ended_on"] = _back_to_mine(io, run.log)
        record["lock_held_s"] = round(time.time() - record["started_at"], 1)
        _note_gems(record, record["gems_before"], io, log)
    if status == "queued":           # try again on a later run, up to three times
        if record["attempts"] >= 3:
            status, error = "failed", (error or "") + "; gave up after 3 attempts"
        else:
            with _lock:
                record["status"] = "queued"
                record["captures"] = []
                record["results"] = []
                record["seen_taps"] = []
            _write_result(record)
            # The list stays dirty until the rerun: the pending pages ride in
            # the record, and this is the path that never said so (CodeRabbit).
            _warn_unrestored(record)
            log(f"[JOB {record['id']}] {error}; queued again")
            return True
    _finish(record, status, error)
    return True


def _gems(io):
    """The HUD gem count, or None. Read only."""
    try:
        from core.digit_reader import read_int
        img = io["screen"]()
        return read_int(img, HUD_GEMS_ROI) if img is not None else None
    except Exception:
        return None


def _note_gems(record, before, io, log):
    """Gems before and after the job. A job cannot reach a price on purpose,
    so a fall is either the owner spending or a tap that should not have
    happened; either way it belongs in the result and in the log."""
    # Only on the mine: the HUD count is not on a menu page, and a guess from
    # one would be worse than "not read" (docs/AGENT_JOBS.md).
    after = _gems(io) if record["ended_on"] == "mine" else None
    record["gems_before"], record["gems_after"] = before, after
    if before is None or after is None:
        record["gems_delta"] = None
        return
    record["gems_delta"] = after - before
    if after < before:
        log(f"[JOB {record['id']}] GEMS FELL {before} -> {after} during this job; "
            "jobs never tap a price, so check what it touched")


def _back_to_mine(io, log):
    from features import ui_nav
    try:
        page = ui_nav.where(io["screen"]())
        if page != "mine":
            # The engine's own sleep, like every other wait in this file: it
            # is cancellable on stop, and a test's fake clock reaches it. The
            # old `lambda s: time.sleep(min(s, 1.0))` was the one wait here
            # that ignored `io`; the cap never bound, because back_to_mine
            # polls in 0.15 s steps.
            page = ui_nav.back_to_mine(io["screen"], io["tap"],
                                       io.get("sleep", time.sleep), log)
        return page
    except Exception as exc:
        return f"unknown ({type(exc).__name__}: {exc})"


def _restore_quiet(restored):
    """Restore outcomes that need no warning: nothing was dragged, the top was
    confirmed, or the drags went up on a page with no scrollbar track so the
    top cannot be proven either way. Everything else means the list was left
    where the job scrolled it and the next reader must be able to find out."""
    return (restored in (None, "not needed", True)
            or (isinstance(restored, str) and restored.startswith("unconfirmed")))


def _warn_unrestored(record):
    """Say loudly that a list was left where the job scrolled it. The next
    reader of the page is minutes away and has no way to find that out.

    Called from `_finish` AND from the requeue path: a yielded job goes back to
    the queue without finishing, and that is the one outcome that always leaves
    a list dirty -- the warning never fired there (CodeRabbit, PR #252). Any
    page still owed a restore is named, not only the one the teardown tried."""
    restored = record.get("restored")
    pages = record.get("unrestored") or []
    if _restore_quiet(restored) and not pages:
        return
    why = restored if isinstance(restored, str) else "the top of the list was not confirmed"
    named = ", ".join(pages) if pages else record.get("restored_on")
    bot_log(f"[JOB {record['id']}] WARNING: the list scrolled on {named} was NOT put back "
            f"({why}); the game keeps that position, so the next reader of {named} may "
            f"not find its rows", "TXT")


def _finish(record, status, error):
    restored = record.get("restored")
    page = record.get("restored_on")
    why = restored if isinstance(restored, str) else "the top of the list was not confirmed"
    if (RESTORE_FAILURE_FAILS_JOB and status == "done"
            and (not _restore_quiet(restored) or record.get("unrestored"))):
        status, error = "failed", f"the list scrolled on {page} was not put back ({why})"
    with _lock:
        record["status"] = status
        record["error"] = error
        record["ended_at"] = time.time()
    _write_result(record)
    held = record["lock_held_s"]
    where = record["ended_on"]
    bot_log(f"[JOB {record['id']}] {status}"
            + (f": {error}" if error else "")
            + (f" in {held} s" if held is not None else "")
            + (f", back on the mine" if where == "mine" else f", ENDED ON {where}" if where else "")
            + (", list restored" if restored is True
               else ", list NOT restored" if restored is False
               else f", list restore: {restored}" if restored not in (None, "not needed") else "")
            + f", {len(record['captures'])} capture(s)", "TXT")
    _warn_unrestored(record)
    if where not in (None, "mine"):
        try:
            from core import flight_recorder
            flight_recorder.dump_incident(f"agent_job_{record['id']}", f"ended on {where}", auto=True)
        except Exception:
            pass
    _prune()
