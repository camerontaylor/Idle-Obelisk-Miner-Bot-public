"""A lock-free question about a capture already on disk.

`probe` reads text out of a capture, asks whether a rectangle is unique in it,
matches the cells of a grid against templates, or cuts a rectangle out, without
taking the action lock and without touching the game. The capture must be named
in a job result: nothing outside that job's folder is read, whatever the
reference looks like. The rules are in docs/AGENT_JOBS_V2.md section 4.3.
"""
import base64
import contextlib
import math
import re
import struct
import threading
from pathlib import Path

import cv2
import numpy as np

from config import screens
from core import mono_text, vision
from features import agent_jobs

LOCK_WAIT_S = 5.0
CELL_GROW = 3                 # px of search around a rounded cell on each side
CELL_MIN = 16                 # a smaller cell cannot hold meaningful art
MAX_CELLS = 60
MAX_TEMPLATES = 100
# Search pixels summed over every cell and template. Measured on saturn at load
# 7 (2026-12-26): 8 to 26 ns per search pixel, dearest for small cells, so the
# slowest request allowed takes about 0.3 s (60 cells of 48 px against 100
# templates; 0.37 s at worst). 6000 of the smallest matches take 0.08 s. The
# other limits alone would allow a request of about 12 s.
MAX_SEARCH_PIXELS = 20_000_000
TEMPLATES_MAX_BYTES = 2 * 1024 * 1024   # all templates of a request together
TEMPLATE_MIN_SIZE = 8
TEMPLATE_MAX_SIZE = 460
MAX_DRY_RUN_CHECKS = 40              # whole-frame matches and patch checks per dry run
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_lock = threading.Lock()


class NotFound(ValueError):
    """No such job, no such capture, or a listed file that is not there."""


class Busy(Exception):
    """Another probe still holds the module lock after the wait."""


@contextlib.contextmanager
def _guard():
    if not _lock.acquire(timeout=LOCK_WAIT_S):
        raise Busy(f"another probe is still running (waited {LOCK_WAIT_S:g}s)")
    try:
        yield
    finally:
        _lock.release()


def _split_ref(ref):
    if not isinstance(ref, str):
        raise ValueError(f"capture: expected \"<job id>/<name>\", got {ref!r}")
    text = ref.strip()
    job_id, sep, name = text.partition("/")
    if not sep or not job_id or not name:
        raise ValueError("capture: expected \"<job id>/<name>\"")
    if not agent_jobs.ID_RE.fullmatch(job_id):
        raise ValueError(f"capture: '{job_id}' is not a job id; expected \"<job id>/<name>\"")
    if "/" in name or "\\" in name or name in (".", "..") or "\x00" in name:
        raise ValueError(f"capture: '{name}' must be a file name, not a path")
    return job_id, name


def _file_name(capture):
    return Path(str(capture.get("path") or "")).name


def _in_folder(job_id, path):
    folder = agent_jobs._job_dir(job_id)
    try:
        if path.parent != folder and path.parent != folder.resolve():
            return False
        return path.resolve().parent == folder.resolve()
    except OSError:
        return False


def _locate(ref):
    """(path, image, capture name) for one capture the job result lists."""
    job_id, name = _split_ref(ref)
    data = agent_jobs.result(job_id)
    if not data:
        raise NotFound(f"no job '{job_id}'")
    captures = data.get("captures", [])
    by_file = [c for c in captures
               if _file_name(c) == name and _in_folder(job_id, Path(str(c.get("path") or "")))]
    if len(by_file) > 1:
        files = ", ".join(sorted(_file_name(c) for c in by_file))
        raise ValueError(f"capture: '{name}' matches more than one file ({files})")
    if len(by_file) == 1:
        capture = by_file[0]
    else:
        by_name = [c for c in captures
                   if c.get("name") == name
                   and _in_folder(job_id, Path(str(c.get("path") or "")))]
        if len(by_name) > 1:
            files = ", ".join(sorted(_file_name(c) for c in by_name))
            raise ValueError(f"capture: '{name}' matches more than one capture "
                             f"({files}); use the file name instead")
        if not by_name:
            raise NotFound(f"job '{job_id}' has no capture '{name}'")
        capture = by_name[0]
    path = Path(str(capture.get("path") or ""))
    if not _in_folder(job_id, path):
        raise NotFound(f"capture '{name}' is outside job '{job_id}'")
    if not path.is_file():
        raise NotFound(f"capture file '{path.name}' of job '{job_id}' is missing")
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f"capture file '{path.name}' is not a readable image")
    return path, img, str(capture.get("name") or path.stem)


def load(ref):
    """(path, image) of a capture named in its job's result.

    ref is "<job id>/<capture name>" or "<job id>/<file name>"; a bare name
    matching more than one capture is refused, listing the file names.
    """
    with _guard():
        path, img, _capture = _locate(ref)
        return path, img


def _check_in_image(rect, img, name):
    height, width = img.shape[:2]
    if rect[2] > width or rect[3] > height:
        raise ValueError(f"rect: outside capture '{name}' ({width}x{height})")


def _crop_png(img, rect):
    from core.screen_cache import encode_png_srgb
    x1, y1, x2, y2 = rect
    return base64.b64encode(encode_png_srgb(img[y1:y2, x1:x2])).decode("ascii")


def _whole_number(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field}: expected a whole number, got {value!r}")
    return value


def _positive_int(value, field):
    value = _whole_number(value, field)
    if value < 1:
        raise ValueError(f"{field}: expected a positive whole number, got {value}")
    return value


def _grid_rect(value):
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or any(isinstance(v, bool) or not isinstance(v, int) for v in value)):
        raise ValueError("grid.rect: expected four whole numbers [x1, y1, x2, y2]")
    x1, y1, x2, y2 = (int(v) for v in value)
    if x1 < 0 or y1 < 0 or x2 > 900 or y2 > 1600:
        raise ValueError("grid.rect: outside the 900x1600 screen")
    if x2 <= x1 or y2 <= y1:
        raise ValueError("grid.rect: expected x2 > x1 and y2 > y1")
    return [x1, y1, x2, y2]


def _grid_cells(grid, img, image_name):
    if not isinstance(grid, dict):
        raise ValueError("grid: expected an object")
    extra = sorted(set(grid) - {"rect", "cols", "rows", "cell", "count"})
    if extra:
        raise ValueError(f"grid: unknown field(s): {', '.join(extra)}")
    rect = _grid_rect(grid.get("rect"))
    _check_in_image(rect, img, image_name)
    cols = _positive_int(grid.get("cols"), "grid.cols")
    rows = _positive_int(grid.get("rows"), "grid.rows")
    total = cols * rows
    if total > MAX_CELLS:
        raise ValueError(f"grid: at most {MAX_CELLS} cells, got {total}")
    cell = grid.get("cell")
    if (not isinstance(cell, (list, tuple)) or len(cell) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in cell)):
        raise ValueError("grid.cell: expected [width, height] of whole numbers")
    cw, ch = (int(v) for v in cell)
    if cw < CELL_MIN or ch < CELL_MIN:
        raise ValueError(f"grid.cell: at least {CELL_MIN}x{CELL_MIN} px, got {cw}x{ch}")
    if cw > rect[2] - rect[0] or ch > rect[3] - rect[1]:
        raise ValueError(f"grid.rect: {rect[2] - rect[0]}x{rect[3] - rect[1]} is smaller "
                         f"than a {cw}x{ch} cell")
    count = grid.get("count")
    if count is None:
        count = total
    else:
        count = _positive_int(count, "grid.count")
        if count > MAX_CELLS:
            raise ValueError(f"grid.count: at most {MAX_CELLS} cells, got {count}")
        if count > total:
            raise ValueError(f"grid.count: at most {total} cells in this grid, got {count}")
    return _spread_cells(rect, cols, rows, (cw, ch), count)


def _spread_cells(rect, cols, rows, cell, count):
    """Cells of a grid, evenly spread from the first top-left to the last
    bottom-right and rounded. Uneven spacing is the reason the search grows."""
    x1, y1, x2, y2 = rect
    cw, ch = cell
    xs = [x1] if cols == 1 else [
        x1 + round(col * (x2 - x1 - cw) / (cols - 1)) for col in range(cols)]
    ys = [y1] if rows == 1 else [
        y1 + round(row * (y2 - y1 - ch) / (rows - 1)) for row in range(rows)]
    cells = []
    for index in range(count):
        row, col = divmod(index, cols)
        x, y = xs[col], ys[row]
        cells.append({"index": index + 1, "row": row, "col": col,
                      "rect": [x, y, x + cw, y + ch]})
    return cells


def _png_size(raw, name):
    """Width and height from the PNG header, before any pixels are decoded."""
    if len(raw) < 24 or raw[:8] != PNG_SIGNATURE or raw[12:16] != b"IHDR":
        raise ValueError(f"template '{name}': not a PNG")
    width, height = struct.unpack(">II", raw[16:24])
    if (width < TEMPLATE_MIN_SIZE or height < TEMPLATE_MIN_SIZE
            or width > TEMPLATE_MAX_SIZE or height > TEMPLATE_MAX_SIZE):
        raise ValueError(f"template '{name}': expected width and height from "
                         f"{TEMPLATE_MIN_SIZE}x{TEMPLATE_MIN_SIZE} to "
                         f"{TEMPLATE_MAX_SIZE}x{TEMPLATE_MAX_SIZE}, header says "
                         f"{width}x{height}")
    return int(width), int(height)


def _parse_templates(value):
    if not isinstance(value, list):
        raise ValueError("templates: expected a list")
    if len(value) > MAX_TEMPLATES:
        raise ValueError(f"templates: at most {MAX_TEMPLATES}, got {len(value)}")
    templates, total_bytes = [], 0
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"templates[{index}]: expected an object with name and png")
        extra = sorted(set(item) - {"name", "png"})
        if extra:
            raise ValueError(f"templates[{index}]: unknown field(s): {', '.join(extra)}")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"templates[{index}].name: expected a non-empty name")
        encoded = item.get("png")
        if not isinstance(encoded, str):
            raise ValueError(f"template '{name}': png must be base64 text")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"template '{name}': png is not valid base64") from exc
        width, height = _png_size(raw, name)
        total_bytes += len(raw)
        if total_bytes > TEMPLATES_MAX_BYTES:
            raise ValueError(f"templates: at most 2 MB of decoded PNG bytes in all, "
                             f"got {total_bytes}")
        templates.append({"name": name, "raw": raw, "width": width, "height": height})
    return templates


def _search_areas(cells, img):
    height, width = img.shape[:2]
    areas = []
    for cell in cells:
        x1, y1, x2, y2 = cell["rect"]
        areas.append([max(0, x1 - CELL_GROW), max(0, y1 - CELL_GROW),
                      min(width, x2 + CELL_GROW), min(height, y2 + CELL_GROW)])
    return areas


def read(ref, rect, font="auto"):
    """Read the text in rect of a capture, snapping to the dark label boxes.

    Returns the probe result: op, capture, file, rect, read (mono_text.read_text)
    and crop_png (base64 PNG of the rect).
    """
    with _guard():
        path, img, capture = _locate(ref)
        roi = agent_jobs._read_rect(rect, "rect")
        _check_in_image(roi, img, path.name)
        return {"op": "read", "capture": capture, "file": path.name, "rect": roi,
                "read": mono_text.read_text(img, roi, font=font),
                "crop_png": _crop_png(img, roi)}


def find(ref, rect):
    """Where rect of a capture matches best in the same capture, and second.

    Only a 900x1600 frame is a find source. Returns op, capture, file, rect,
    best, second, margin (best score - second score, or the best score when
    there is no second place), unique_margin and crop_png.
    """
    with _guard():
        path, img, capture = _locate(ref)
        height, width = img.shape[:2]
        if (width, height) != (900, 1600):
            raise ValueError(f"capture '{path.name}' is {width}x{height}, not 900x1600; "
                             "find needs a full frame")
        roi = agent_jobs._rect(rect, "rect")
        x1, y1, x2, y2 = roi
        detail = vision.find_template_detail(img, img[y1:y2, x1:x2])
        best, second = detail.get("best"), detail.get("second")
        best_score = best["score"] if best else 0.0
        second_score = second["score"] if second else 0.0
        return {"op": "find", "capture": capture, "file": path.name, "rect": roi,
                "best": best, "second": second,
                "margin": best_score - second_score if best else 0.0,
                "unique_margin": agent_jobs.SEEN_UNIQUE_MARGIN,
                "crop_png": _crop_png(img, roi)}


def crop(ref, rect):
    """Cut rect out of a capture, without matching or reading it.

    Uses the same rectangle rules as read. Returns op, capture, file, rect,
    flat (one grey value, so useless as a template) and crop_png (base64 PNG
    of the rect).
    """
    with _guard():
        path, img, capture = _locate(ref)
        roi = agent_jobs._read_rect(rect, "rect")
        _check_in_image(roi, img, path.name)
        x1, y1, x2, y2 = roi
        gray = vision.to_gray(img[y1:y2, x1:x2])
        return {"op": "crop", "capture": capture, "file": path.name, "rect": roi,
                "flat": bool(gray.min() == gray.max()),
                "crop_png": _crop_png(img, roi)}


def _dry_source_image(ref, frames, decode=True):
    """Load an earlier job's capture once, refusing an ambiguous name.
    Without `decode` only the reference is checked, and None is returned."""
    job_id, _, name = ref.partition("/")
    data = agent_jobs.result(job_id)
    if data:
        captures = [c for c in data.get("captures", [])
                    if c.get("name") == name
                    and not c.get("rect")   # the run skips crops too
                    and _in_folder(job_id, Path(str(c.get("path") or "")))]
        if len(captures) > 1:
            files = ", ".join(sorted(_file_name(c) for c in captures))
            raise agent_jobs.JobStop(
                f"capture: '{name}' matches more than one capture ({files}); "
                "use the file name instead")
    if not decode:
        agent_jobs._capture_file(ref, "")
        return None
    return agent_jobs._capture_frame(ref, "", frames)


def _under_banner(rect):
    x1, y1, x2, y2 = screens.MENU_BANNER
    return rect[0] < x2 and rect[2] > x1 and rect[1] < y2 and rect[3] > y1


def _dry_run(job):
    """Check a job without queueing, writing or tapping anything.

    The structural rules are `agent_jobs.validate`; the image rules are the
    same helpers the run calls, so a refusal at the desk says what the phone
    would have said (docs/AGENT_JOBS_V2.md 4.6)."""
    problems, warnings, unchecked = [], [], []
    try:
        checked = agent_jobs.validate(job)
    except ValueError as exc:
        message = str(exc)
        match = re.match(r"steps\[(\d+)\]", message)
        step = int(match.group(1)) + 1 if match else None
        problems.append({"step": step, "text": message})
        return {"op": "dry_run", "valid": False, "problems": problems,
                "warnings": warnings, "unchecked": unchecked}

    steps = checked["steps"]
    frames = {}
    made = {}                 # capture name -> first full/cropped step number
    check_count = [0]

    def add_problem(step_no, text):
        problems.append({"step": step_no, "text": text})

    def run_check(step_no, label, check):
        if check_count[0] >= MAX_DRY_RUN_CHECKS:
            unchecked.append({
                "step": step_no,
                "text": f"{label}: not checked (a dry run is limited to "
                        f"{MAX_DRY_RUN_CHECKS} checks)"})
            return "skipped"
        check_count[0] += 1
        message = check()
        if message:
            add_problem(step_no, message)
            return "problem"
        return "ok"

    def cut(frame, rect):
        x1, y1, x2, y2 = rect
        return frame[y1:y2, x1:x2]

    def source_frame(step_no, source):
        """Resolve a capture reference for a check: (True, frame) or
        (False, None) with the problem or unchecked entry recorded."""
        if not source:
            return False, None
        if "/" not in source:
            state = made.get(source)
            if state and state["full"] is not None:
                unchecked.append({
                    "step": step_no,
                    "text": f"capture '{source}' is made by this job at step {state['full']}, "
                            "so its pixels cannot be checked here"})
            elif state and state["cropped"] is not None:
                add_problem(step_no, agent_jobs._cropped_capture_message(source))
            else:
                add_problem(step_no,
                            f"no capture '{source}' to cut the rectangle from")
            return False, None
        try:
            # Past the cap every check below is skipped, so nothing is decoded.
            frame = _dry_source_image(source, frames,
                                      decode=check_count[0] < MAX_DRY_RUN_CHECKS)
        except agent_jobs.JobStop as exc:
            add_problem(step_no, str(exc))
            return False, None
        return True, frame

    def check_source(step_no, step):
        kind = step["type"]
        anchor = step.get("anchor")
        source = (step["capture"] if kind == "tap_seen"
                  else anchor["capture"] if anchor else step.get("capture"))
        ok, frame = source_frame(step_no, source)
        if not ok:
            return
        if kind == "tap_seen":
            def seen_unique():
                patch = cut(frame, step["rect"])
                detail = vision.find_template_detail(
                    frame, patch, threshold=agent_jobs.SEEN_THRESHOLD)
                return agent_jobs._seen_unique_problem(
                    detail, agent_jobs.SEEN_UNIQUE_MARGIN, step["why"])
            run_check(step_no, "tap_seen rectangle uniqueness", seen_unique)
            return
        if anchor:
            def anchor_flat():
                patch = cut(frame, anchor["rect"])
                _gray, problem = agent_jobs._tap_patch_gray(
                    patch, anchor["rect"], "anchor", step["why"])
                return problem
            if run_check(step_no, "anchor patch flatness", anchor_flat) == "problem":
                return

            def anchor_unique():
                patch = cut(frame, anchor["rect"])
                detail = vision.find_template_detail(
                    frame, patch, threshold=step["min_score"])
                return agent_jobs._anchor_problem(
                    detail, step["min_score"], step["unique_margin"], step["why"])
            if run_check(step_no, "anchor uniqueness", anchor_unique) == "problem":
                return
        verify = agent_jobs._tap_verify_patch(step)
        if verify is not None:
            verify_rect, verify_default = verify

            def verify_flat():
                patch = cut(frame, verify_rect)
                _gray, problem = agent_jobs._tap_patch_gray(
                    patch, verify_rect, "verify", step["why"], default=verify_default)
                return problem
            run_check(step_no, "verify patch flatness", verify_flat)

    def check_until_condition(step_no, page, label, cond, why):
        ok, frame = source_frame(step_no, cond["capture"])
        if not ok:
            return
        roi = agent_jobs._list_area(page)

        def flat():
            patch = cut(frame, cond["rect"])
            _gray, problem = agent_jobs._tap_patch_gray(
                patch, cond["rect"], label, why)
            return problem
        if run_check(step_no, f"{label} patch flatness", flat) == "problem":
            return
        if cond["rect"][1] < roi[1] or cond["rect"][3] > roi[3]:
            # Framed on another page, perhaps: the job can still find it in the list.
            unchecked.append({
                "step": step_no,
                "text": f"{label}: {cond['rect']} lies outside the list area of '{page}' "
                        f"(y {roi[1]}-{roi[3]}) in its own capture, so its uniqueness "
                        "in the list cannot be checked here"})
            return

        def unique():
            patch = cut(frame, cond["rect"])
            detail = vision.find_template_detail(
                frame, patch, roi=roi, threshold=agent_jobs.SCROLL_UNTIL_SCORE)
            fits, _rejected = agent_jobs._until_places(detail, patch, frame, roi)
            return agent_jobs._until_problem(fits, label, why) if fits else None
        run_check(step_no, f"{label} uniqueness in the list area", unique)

    page = None
    for step_no, step in enumerate(steps, 1):
        kind = step["type"]
        if kind == "goto":
            page = step["page"]
        elif kind == "tap_named" and screens.get(page)["taps"][step["name"]][-1] is None:
            # A capture after it shows which tab came up; a read does not.
            later = next((s for s in steps[step_no:]
                          if s["type"] in ("goto", "capture", "read_text")), None)
            if later and later["type"] == "read_text":
                warnings.append({
                    "step": step_no,
                    "text": f"tap_named '{step['name']}' has no marker, so a dropped tap would go "
                            "unnoticed and the read_text after it could read another tab; "
                            "add a capture between them"})
        looked = (step.get("expect") or {}).get("changed") or (
            step["rect"] if kind == "read_text" else None)
        if looked and _under_banner(looked):
            risk = ("the banner coming or going counts as a change, so a dropped tap can pass"
                    if step.get("expect") else "it can hide the text, which then reads as ?")
            warnings.append({
                "step": step_no,
                "text": f"{looked} is partly under the new-floor banner {list(screens.MENU_BANNER)}: "
                        f"{risk}"})
        if kind in ("tap", "tap_seen"):
            check_source(step_no, step)
            anchor = step.get("anchor")
            source = (anchor["capture"] if anchor else step.get("capture"))
            if kind == "tap":
                bare = not anchor and not source and not step.get("verify")
                if bare:
                    warnings.append({
                        "step": step_no,
                        "text": "bare `at`: only the page marker is checked, no patch is verified"})
            if not step.get("expect"):
                for later_no, later in enumerate(steps[step_no:], step_no + 1):
                    if later["type"] == "goto":
                        break
                    if later["type"] in ("read_text", "capture"):
                        warnings.append({
                            "step": step_no,
                            "text": f"{kind} has no expect and is followed by {later['type']} "
                                    f"at step {later_no} before the next goto: a dropped tap "
                                    "would go unnoticed"})
                        break
        if kind == "scroll_until":
            for group in ("found", "absent"):
                for index, cond in enumerate(step.get(group, ())):
                    check_until_condition(step_no, page, f"{group}[{index}]",
                                          cond, step["why"])
            # The start counts as proven only while nothing has moved the list since.
            before = next((earlier["type"] for earlier in reversed(steps[:step_no - 1])
                           if earlier["type"] == "scroll_until"
                           or earlier["type"] not in agent_jobs.LIST_STAYS), None)
            needs, end = (("scroll_top", "top") if step["toward"] == "bottom"
                          else ("scroll_capture", "end"))
            if before != needs:
                warnings.append({
                    "step": step_no,
                    "text": f"scroll_until toward {step['toward']} without a {needs} right "
                            f"before it: nothing proves it starts at the {end} of the list, "
                            "so a miss is inconclusive"})
        if kind == "capture":
            state = made.setdefault(step["name"], {"full": None, "cropped": None})
            key = "cropped" if "rect" in step else "full"
            if state[key] is None:
                state[key] = step_no
        elif kind == "read_text":
            state = made.setdefault(step["name"], {"full": None, "cropped": None})
            if state["cropped"] is None:
                state["cropped"] = step_no
        elif kind == "scroll_capture":
            for frame_no in range(1, step["max_frames"] + 1):
                state = made.setdefault(f"{step['name']}-{frame_no}",
                                        {"full": None, "cropped": None})
                if state["full"] is None:
                    state["full"] = step_no
        elif kind == "scroll_until":
            state = made.setdefault(step["name"], {"full": None, "cropped": None})
            if state["full"] is None:
                state["full"] = step_no

    waits = agent_jobs._job_waits(steps)
    taps = sum(1 for step in steps
               if step["type"] in ("tap", "tap_seen", "tap_named"))
    reads = sum(1 for step in steps if step["type"] == "read_text")
    captures = sum(1 for step in steps if step["type"] in ("capture", "scroll_until"))
    if waits > 0 or taps or reads or captures:
        warnings.append({
            "step": None,
            "text": f"the job's own waits add up to {waits:.1f}s; {taps} taps, "
                    f"{reads} reads, {captures} captures; max_s {checked['max_s']:.0f}s"})
    return {"op": "dry_run", "valid": not problems, "problems": problems,
            "warnings": warnings, "unchecked": unchecked}


def dry_run(job):
    """Validate a job and check its image rules, with no device and no writes."""
    with _guard():
        return _dry_run(job)


def unknown(ref, grid, templates):
    """Score every cell of a grid against all templates, and report the best
    two template names and scores per cell. The bot returns scores only; the
    caller decides what counts as known."""
    with _guard():
        path, img, capture = _locate(ref)
        cells = _grid_cells(grid, img, path.name)
        loaded = _parse_templates(templates)
        areas = _search_areas(cells, img)
        for template in loaded:
            for cell, area in zip(cells, areas):
                aw, ah = area[2] - area[0], area[3] - area[1]
                if template["width"] > aw or template["height"] > ah:
                    raise ValueError(
                        f"template '{template['name']}': {template['width']}x"
                        f"{template['height']} is larger than the {aw}x{ah} search "
                        f"area of cell {cell['index']}")
        work = len(loaded) * sum((x2 - x1) * (y2 - y1) for x1, y1, x2, y2 in areas)
        if work > MAX_SEARCH_PIXELS:
            raise ValueError(f"grid and templates: {len(cells)} cells against {len(loaded)} templates "
                             f"search {work} px in all, at most {MAX_SEARCH_PIXELS}; ask for fewer cells "
                             "or templates at a time")
        gray_image = vision.to_gray(img)
        for template in loaded:
            decoded = cv2.imdecode(np.frombuffer(template["raw"], np.uint8),
                                   cv2.IMREAD_GRAYSCALE)
            if decoded is None:
                raise ValueError(f"template '{template['name']}': not a readable PNG")
            if decoded.min() == decoded.max():      # OpenCV scores these 1.0 on everything
                raise ValueError(f"template '{template['name']}': one flat colour in grey, "
                                 "it would match every cell")
            template["gray"] = decoded
        results = []
        for cell, area in zip(cells, areas):
            x1, y1, x2, y2 = area
            search = gray_image[y1:y2, x1:x2]
            scores = []
            for template in loaded:
                matched = cv2.matchTemplate(search, template["gray"], cv2.TM_CCOEFF_NORMED)
                _, maximum, _, _ = cv2.minMaxLoc(matched)
                score = float(maximum)
                if not math.isfinite(score):
                    score = 0.0
                scores.append({"name": template["name"], "score": score})
            scores.sort(key=lambda item: (-item["score"], item["name"]))
            results.append({
                "index": cell["index"], "row": cell["row"], "col": cell["col"],
                "rect": cell["rect"],
                "best": scores[0] if scores else None,
                "second": scores[1] if len(scores) > 1 else None,
            })
        return {"op": "unknown", "capture": capture, "file": path.name, "cells": results}
