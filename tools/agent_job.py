#!/usr/bin/env python3
"""Look at a game page without pausing the bot (docs/AGENT_JOBS.md).

The job goes into the bot's normal workflow queue, runs under the same action
lock as everything else, and this command waits for it and prints where the
captures are. Standard library only, so plain `python3` works everywhere.

    python3 tools/agent_job.py pages [PAGE]
    python3 tools/agent_job.py look PAGE [--tap NAME ...] [--seen RECT ...] [--scroll]
                       [--print] [--quiet] [--why TEXT]
    python3 tools/agent_job.py probe CAPTURE (--read|--find) X1,Y1,X2,Y2 [--font auto|large|small]
                       [--out FILE] [--glyphs]
    python3 tools/agent_job.py probe CAPTURE --unknown X1,Y1,X2,Y2:COLSxROWS --cell WxH
                       --against DIR [--count N] [--min-score 0.95]
    python3 tools/agent_job.py probe CAPTURE --cut X1,Y1,X2,Y2 --as NAME [--force]
    python3 tools/agent_job.py read READER            arch_read | currency_panel | stats_export
    python3 tools/agent_job.py run FILE | -           a job as JSON
    python3 tools/agent_job.py run --step JSON [--step JSON ...]   one job from steps
    python3 tools/agent_job.py run FILE --dry-run     check a job without submitting it
    python3 tools/agent_job.py wait ID | list | cancel ID

Exit codes: 0 done, 1 the job ran and failed or was inconclusive (it ran
without error but could not answer, e.g. a list never seen to its end), 2
refused before queueing, 3 still queued or running when the wait ran out (run
`wait ID` later; do NOT submit it again), 4 the bot could not be reached or
answered with an error.
"""
import argparse
import base64
import json
import os
import re
import secrets
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL = os.environ.get("OBELISK_URL", "http://localhost:6001")
DEFAULT_TIMEOUT_S = 100.0          # under the usual 120 s shell limit
WAIT_CHUNK_S = 20.0
# Only these mean "wait on". Any other status ends the wait, so a bot newer than
# this file cannot make it wait for a job that is over.
UNFINISHED = ("queued", "running")

OK, FAILED, REFUSED, WAITING, UNREACHABLE = 0, 1, 2, 3, 4
GLYPH_DOUBT = 0.10
CUT_MAX_SIDE = 460             # features/agent_probe.py TEMPLATE_MAX_SIZE; this file imports nothing of the bot
DEFAULT_MAX_FRAMES = 12        # features/agent_jobs.py DEFAULT_MAX_FRAMES; a full list scan
SCAN_MIN_OVERLAP_PX = 190      # features/agent_jobs.py SCAN_MIN_OVERLAP_PX; one Upgrades row


def note(message):
    print(message, file=sys.stderr, flush=True)


def call(url, path, body=None, method=None):
    """One request. Returns (status, parsed body); raises Unreachable."""
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url.rstrip("/") + path, data=data, headers=headers,
                                     method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(request, timeout=WAIT_CHUNK_S + 15) as answer:
            return answer.status, json.loads(answer.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode() or "{}")
        except ValueError:
            return exc.code, {"error": exc.reason}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise Unreachable(f"{url}: {exc}") from exc


class Unreachable(Exception):
    pass


class ServerError(Exception):
    """The bot answered, but not with an answer: a 500, a proxy page, a 503
    while it restarts. Without this a `pages` call printed nothing and exited
    0, and `wait` kept asking for a job it would never get (CodeRabbit)."""


def ask(url, path, allow=(), **kwargs):
    """A request whose status must be usable. `allow` lists statuses the
    caller handles itself (404 for an unknown job)."""
    status, body = call(url, path, **kwargs)
    if status >= 400 and status not in allow:
        raise ServerError(f"{path}: {status} {body.get('error', '')}".strip())
    return status, body


def new_id():
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    return time.strftime("%m%d-%H%M") + "-" + "".join(secrets.choice(chars) for _ in range(3))


# ------------------------------------------------------------------ commands

def cmd_pages(args):
    _status, body = ask(args.url, "/api/agent_jobs/pages")
    pages = body.get("pages", {})
    readers = body.get("readers", {})
    wanted = [args.page] if args.page else sorted(pages)
    for name in wanted:
        page = pages.get(name)
        if page is None:
            note(f"unknown page '{name}'")
            return REFUSED
        marks = [] if page["confirmed"] else ["capture only: no marker, never tapped"]
        if page["capture_only"]:
            marks.append("capture only")
        if page["taps"]:
            marks.append("taps: " + ", ".join(page["taps"]))
        if page["scrollable"] and not page["capture_only"]:
            marks.append("scrollable")
        reader = readers.get(name)
        if reader:
            marks.append(f"reader: {reader['workflow']} -> {reader['file']}")
        if page["note"]:
            marks.append(page["note"])
        print(f"{name:14} {'; '.join(marks)}")
    if not args.page:
        for name, why in body.get("forbidden", {}).items():
            print(f"{name:14} NOT REACHABLE: {why}")
    return OK


def parse_seen(value):
    """--seen "CAPTURE x1,y1,x2,y2[@x,y] why" : tap a rectangle an earlier
    capture shows, if it is still there. The capture is a name from this job
    ("archaeology") or "<job id>/<name>" from an earlier one."""
    head, _, why = value.strip().partition(" ")
    capture, _, numbers = head.partition(":")
    box, _, point = numbers.partition("@")
    try:
        rect = [int(n) for n in box.split(",")]
        at = [int(n) for n in point.split(",")] if point else None
    except ValueError:
        raise SystemExit(f"--seen: expected CAPTURE:x1,y1,x2,y2[@x,y] with whole numbers, got {value!r}")
    if len(rect) != 4 or (at is not None and len(at) != 2):
        raise SystemExit(f"--seen: expected CAPTURE:x1,y1,x2,y2[@x,y], got {value!r}")
    step = {"type": "tap_seen", "capture": capture, "rect": rect, "why": why.strip()}
    if at:
        step["at"] = at
    return step


def cmd_look(args):
    """Build the job. Names are left to the bot, which knows where the job
    actually is: after `--tap idols` its captures and scroll frames are
    "idols...", not "archaeology..." (the second live run still showed the
    page name, because this CLI was sending one and an explicit name wins)."""
    steps = [{"type": "goto", "page": args.page}, {"type": "capture"}]
    for tap in args.tap or []:
        steps.append({"type": "tap_named", "name": tap})
        steps.append({"type": "capture"})
    for seen in args.seen or []:
        step = parse_seen(seen)
        step["why"] = step["why"] or args.why
        steps.append(step)
        steps.append({"type": "capture"})
    if args.scroll:
        steps.append({"type": "scroll_capture", "max_frames": args.max_frames})
    if args.print_job:
        print(json.dumps(_job_payload(args, {"steps": steps}), indent=1))
        return OK
    return submit_and_wait(args, {"steps": steps})


def cmd_read(args):
    return submit_and_wait(args, {"steps": [{"type": "call_workflow", "target": args.reader}]})


def parse_probe_rect(value):
    try:
        rect = [int(n) for n in value.split(",")]
    except (AttributeError, ValueError):
        raise ValueError(f"expected X1,Y1,X2,Y2 with whole numbers, got {value!r}")
    if len(rect) != 4:
        raise ValueError(f"expected X1,Y1,X2,Y2 with whole numbers, got {value!r}")
    return rect


def parse_probe_grid(value):
    text = str(value).strip()
    box, sep, dims = text.partition(":")
    if not sep:
        raise ValueError(f"expected X1,Y1,X2,Y2:COLSxROWS, got {value!r}")
    rect = parse_probe_rect(box)
    match = re.fullmatch(r"(\d+)[xX](\d+)", dims.strip())
    if not match:
        raise ValueError(f"expected X1,Y1,X2,Y2:COLSxROWS, got {value!r}")
    cols, rows = int(match.group(1)), int(match.group(2))
    if cols < 1 or rows < 1:
        raise ValueError(f"cols and rows must be positive whole numbers, got {value!r}")
    return rect, cols, rows


def parse_probe_cell(value):
    match = re.fullmatch(r"(\d+)[xX](\d+)", str(value).strip())
    if not match:
        raise ValueError(f"expected WxH with whole numbers, got {value!r}")
    return [int(match.group(1)), int(match.group(2))]


def validate_cut_name(name):
    if not isinstance(name, str) or not name:
        raise ValueError("NAME must not be empty")
    if (not re.fullmatch(r"[A-Za-z0-9_/-]+", name) or name.startswith("/")
            or name.endswith("/") or "//" in name):
        raise ValueError("NAME may use only letters, digits, '_', '-' and '/' "
                         "and must stay under images/")
    if any(part in ("", ".", "..") for part in name.split("/")):
        raise ValueError("NAME must stay under images/")
    for part in name.split("/"):
        if re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", part):
            raise ValueError(f"{part!r} is a device name on Windows, where git could not check the repo "
                             f"out; use a prefix such as card_{part}")
    return name


def find_checkout(start):
    """The first folder from start upwards holding images/ and tools/agent_job.py."""
    for folder in (start, *start.parents):
        if (folder / "images").is_dir() and (folder / "tools" / "agent_job.py").is_file():
            return folder
    return None


def checkout_branch(root):
    """The checked-out branch, read from .git without running git."""
    git = root / ".git"
    try:
        if git.is_dir():
            head = git / "HEAD"
        elif git.is_file():
            text = git.read_text(encoding="utf-8", errors="replace").strip()
            if not text.startswith("gitdir:"):
                return None
            gitdir = Path(text.split(":", 1)[1].strip())
            if not gitdir.is_absolute():
                gitdir = (root / gitdir).resolve()
            head = gitdir / "HEAD"
        else:
            return None
        line = head.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if line.startswith("ref:"):
        ref = line.split(":", 1)[1].strip()
        if ref.startswith("refs/heads/"):
            return ref[len("refs/heads/"):]
    return None


def record_cut(provenance, file_name, job, capture, rect, cut_on, force):
    header = "file\tjob\tcapture\trect\tcut_on"
    line = "\t".join([file_name, job, capture, rect, cut_on])
    lines = provenance.read_text(encoding="utf-8").splitlines() if provenance.exists() else []
    if not lines or lines[0] != header:
        if header in lines:
            lines.remove(header)
        lines.insert(0, header)
    if force:
        lines = [entry for entry in lines if entry.split("\t", 1)[0] != file_name]
    lines.append(line)
    provenance.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _filter_glyphs(result):
    """Keep every glyph with --glyphs, else only the doubtful ones."""
    read = result.get("read")
    if not isinstance(read, dict):
        return
    for line in read.get("lines", []):
        glyphs = []
        for glyph in line.get("glyphs", []):
            margin = glyph.get("margin")
            if (glyph.get("char") != "?" and isinstance(margin, (int, float))
                    and margin >= GLYPH_DOUBT):
                continue
            glyphs.append(glyph)
        line["glyphs"] = glyphs


def _probe_call(args, payload, op=None):
    """POST one probe request, or return (None, exit code) after saying why."""
    status, body = call(args.url, "/api/agent_jobs/probe", body=payload)
    if status in (404, 405) and not (isinstance(body, dict) and "ok" in body):
        if op == "dry_run":
            note("the running bot does not have `probe` yet; restart it to load `dry_run`")
        else:
            note("the running bot does not have `probe` yet; restart it to load the route")
        return None, UNREACHABLE
    error = body.get("error") if isinstance(body, dict) else None
    if (op == "dry_run" and status == 400 and isinstance(error, str)
            and error.startswith("op: expected")):
        note("the running bot's `probe` does not have the `dry_run` op yet; restart it to load it")
        return None, UNREACHABLE
    if status in (400, 404):
        note(error or f"refused ({status})")
        return None, REFUSED
    if status >= 400:
        note(f"the bot answered with an error: {status} {error or ''}".strip())
        return None, UNREACHABLE
    if not isinstance(body, dict) or not body.get("ok"):
        note("the bot answered with something unexpected")
        return None, UNREACHABLE
    return body, OK


def cmd_probe_unknown(args, value):
    if args.against is None:
        note("--unknown: --against DIR is required")
        return REFUSED
    if args.cell is None:
        note("--unknown: --cell WxH is required")
        return REFUSED
    try:
        rect, cols, rows = parse_probe_grid(value)
        cell = parse_probe_cell(args.cell)
    except ValueError as exc:
        note(f"--unknown: {exc}")
        return REFUSED
    if args.count is not None and args.count < 1:
        note(f"--unknown: --count expects a positive whole number, got {args.count}")
        return REFUSED
    min_score = 0.95 if args.min_score is None else args.min_score
    if not (0.0 <= float(min_score) <= 1.0):
        note(f"--min-score: expected a number from 0 to 1, got {min_score!r}")
        return REFUSED
    folder = Path(args.against).expanduser()
    if not folder.is_dir():
        note(f"--against: no folder '{args.against}'")
        return REFUSED
    try:
        templates = []
        for path in sorted(folder.glob("*.png")):
            if not path.is_file():
                continue
            templates.append({"name": path.stem,
                              "png": base64.b64encode(path.read_bytes()).decode("ascii")})
    except OSError as exc:
        note(f"--against: could not read '{folder}': {exc}")
        return REFUSED
    grid = {"rect": rect, "cols": cols, "rows": rows, "cell": cell}
    if args.count is not None:
        grid["count"] = args.count
    payload = {"op": "unknown", "capture": args.capture,
               "grid": grid, "templates": templates}
    body, code = _probe_call(args, payload)
    if code != OK:
        return code
    cells = body.get("cells")
    if not isinstance(cells, list):
        note("the bot answered with something unexpected")
        return UNREACHABLE
    threshold = float(min_score)
    unknown_cells, known_cells = [], []
    for cell in cells:
        best = cell.get("best") if isinstance(cell, dict) else None
        second = cell.get("second") if isinstance(cell, dict) else None
        score = best.get("score") if isinstance(best, dict) else None
        if (isinstance(score, (int, float)) and not isinstance(score, bool)
                and score >= threshold):
            known_cells.append({"index": cell.get("index"),
                                "name": best.get("name"), "score": score})
        else:
            unknown_cells.append({"index": cell.get("index") if isinstance(cell, dict) else None,
                                  "rect": cell.get("rect") if isinstance(cell, dict) else None,
                                  "best": best, "second": second})
    print(json.dumps({"unknown": unknown_cells, "known": known_cells,
                      "min_score": threshold}, indent=1))
    return OK


def cmd_probe_cut(args, value):
    if args.as_name is None:
        note("--cut: --as NAME is required")
        return REFUSED
    try:
        rect = parse_probe_rect(value)
    except ValueError as exc:
        note(f"--cut: {exc}")
        return REFUSED
    if max(rect[2] - rect[0], rect[3] - rect[1]) > CUT_MAX_SIDE:
        note(f"--cut: a template may be at most {CUT_MAX_SIDE} px on a side, "
             f"got {rect[2] - rect[0]}x{rect[3] - rect[1]}")
        return REFUSED
    try:
        name = validate_cut_name(args.as_name)
    except ValueError as exc:
        note(f"--as: {exc}")
        return REFUSED
    root = find_checkout(Path.cwd())
    if root is None:
        note("--cut: no checkout found (no folder above with images/ and tools/agent_job.py)")
        return REFUSED
    if checkout_branch(root) == "runtime":
        note("--cut refused: this checkout is on branch 'runtime' (the live bot's); "
             "use a worktree instead")
        return REFUSED
    images = (root / "images").resolve()
    target = (images / f"{name}.png").resolve()
    if images not in target.parents:
        note("--as: NAME must stay under images/")
        return REFUSED
    if (target.exists() or target.is_symlink()) and not args.force:
        note(f"--cut: 'images/{name}.png' already exists; use --force to replace it")
        return REFUSED
    payload = {"op": "crop", "capture": args.capture, "rect": rect}
    body, code = _probe_call(args, payload)
    if code != OK:
        return code
    try:
        raw = base64.b64decode(str(body.get("crop_png") or ""), validate=True)
    except (TypeError, ValueError):
        raw = b""
    if not raw:
        note("the bot did not send a crop")
        return UNREACHABLE
    if body.get("flat"):
        note("--cut refused: the rectangle has one flat colour in grey, it would match every cell")
        return REFUSED
    job = args.capture.strip().partition("/")[0]
    # The file name, not the capture's name: a job may use one name twice.
    capture = str(body.get("file") or args.capture.strip().partition("/")[2])
    cut_rect = body.get("rect") if isinstance(body.get("rect"), list) else rect
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb" if args.force else "xb") as out:
            out.write(raw)
    except FileExistsError:
        note(f"--cut: 'images/{name}.png' was created meanwhile; use --force to replace it")
        return REFUSED
    except OSError as exc:
        note(f"--cut: could not write '{target}': {exc}")
        return UNREACHABLE
    file_rel = f"images/{name}.png"
    cut_on = time.strftime("%Y-%m-%d")
    rect_text = ",".join(str(int(v)) for v in cut_rect)
    provenance = target.parent / "provenance.tsv"
    try:
        record_cut(provenance, target.name, job, capture, rect_text, cut_on, args.force)
    except OSError as exc:
        note(f"--cut: wrote {file_rel} but could not update its provenance.tsv: {exc}")
        return UNREACHABLE
    result = {k: v for k, v in body.items() if k not in ("ok", "crop_png")}
    result["written"] = str(target)
    result["provenance"] = str(provenance)
    print(json.dumps(result, indent=1))
    return OK


def cmd_probe(args):
    modes = [("read", args.read), ("find", args.find),
             ("unknown", args.unknown), ("cut", args.cut)]
    active = [(mode, value) for mode, value in modes if value is not None]
    if len(active) != 1:
        note("probe: choose one of --read, --find, --unknown or --cut")
        return REFUSED
    mode, value = active[0]
    allowed = {
        "read": {"font", "out", "glyphs"},
        "find": {"out"},
        "unknown": {"cell", "count", "against", "min_score"},
        "cut": {"as_name", "force"},
    }[mode]
    present = {
        "font": args.font is not None,
        "out": args.out is not None,
        "glyphs": bool(args.glyphs),
        "cell": args.cell is not None,
        "count": args.count is not None,
        "against": args.against is not None,
        "min_score": args.min_score is not None,
        "as_name": args.as_name is not None,
        "force": bool(args.force),
    }
    flag = {"font": "--font", "out": "--out", "glyphs": "--glyphs", "cell": "--cell",
            "count": "--count", "against": "--against", "min_score": "--min-score",
            "as_name": "--as", "force": "--force"}
    owner = {"font": "--read", "out": "--read or --find", "glyphs": "--read",
             "cell": "--unknown", "count": "--unknown", "against": "--unknown",
             "min_score": "--unknown", "as_name": "--cut", "force": "--cut"}
    for key, used in present.items():
        if used and key not in allowed:
            note(f"{flag[key]}: only with {owner[key]}")
            return REFUSED
    if mode == "unknown":
        return cmd_probe_unknown(args, value)
    if mode == "cut":
        return cmd_probe_cut(args, value)
    op, flag_name = mode, f"--{mode}"
    try:
        rect = parse_probe_rect(value)
    except ValueError as exc:
        note(f"{flag_name}: {exc}")
        return REFUSED
    payload = {"op": op, "capture": args.capture, "rect": rect}
    if op == "read":
        payload["font"] = args.font or "auto"
    body, code = _probe_call(args, payload)
    if code != OK:
        return code
    result = {k: v for k, v in body.items() if k not in ("ok", "crop_png")}
    crop = Path(args.out).expanduser() if args.out else None
    if crop is None:
        job_id = args.capture.strip().partition("/")[0] or "capture"
        stem = Path(str(result.get("file") or "capture")).stem
        x1, y1, x2, y2 = rect
        crop_name = f"{job_id}_{stem}_{x1}-{y1}-{x2}-{y2}.png"
    try:
        raw = base64.b64decode(str(body.get("crop_png") or ""), validate=True)
    except (TypeError, ValueError):
        raw = b""
    if not raw:
        note("the bot did not send a crop")
        return UNREACHABLE
    try:
        if crop is None:
            # A new private folder each time: at a predictable path in a shared
            # temp folder another user could plant a link (CodeRabbit).
            crop = Path(tempfile.mkdtemp(prefix="obelisk-probe-")) / crop_name
        crop.parent.mkdir(parents=True, exist_ok=True)
        crop.write_bytes(raw)
    except OSError as exc:
        note(f"could not write the crop: {exc}")
        return UNREACHABLE
    result["crop"] = str(crop)
    if op == "read" and not args.glyphs:
        _filter_glyphs(result)
    print(json.dumps(result, indent=1))
    return OK


def cmd_run(args):
    if args.dry_run and args.print_job:
        note("run: --dry-run and --print cannot be combined")
        return REFUSED
    if args.file is not None and args.step:
        note("run: give either a FILE or --step, not both")
        return REFUSED
    if args.file is None and not args.step:
        note("run: give a FILE or at least one --step")
        return REFUSED
    if args.step:
        steps = []
        for index, raw in enumerate(args.step, 1):
            try:
                steps.append(json.loads(raw))
            except ValueError as exc:
                note(f"--step {index}: not JSON: {exc}")
                return REFUSED
        job = {"steps": steps}
    else:
        try:
            text = (sys.stdin.read() if args.file == "-"
                    else Path(args.file).read_text(encoding="utf-8"))
        except OSError as exc:
            note(f"could not read {args.file}: {exc}")
            return REFUSED
        try:
            job = json.loads(text)
        except ValueError as exc:
            note(f"not JSON: {exc}")
            return REFUSED
        if not isinstance(job, dict) or "steps" not in job:
            note("expected an object with a \"steps\" list")
            return REFUSED
    if args.print_job:
        print(json.dumps(_job_payload(args, job), indent=1))
        return OK
    if args.dry_run:
        checked_job = dict(job)
        checked_job.pop("id", None)
        body, code = _probe_call(
            args, {"op": "dry_run", "job": _job_payload(args, checked_job)}, op="dry_run")
        if code != OK:
            return code
        if body.get("op") != "dry_run" or not isinstance(body.get("problems"), list):
            note("the bot answered with something unexpected")
            return UNREACHABLE
        result = {k: v for k, v in body.items() if k != "ok"}
        print(json.dumps(result, indent=1))
        return OK if body.get("valid") and not body["problems"] else REFUSED
    return submit_and_wait(args, job)


def cmd_list(args):
    _status, body = ask(args.url, "/api/agent_jobs")
    for job in body.get("jobs", []):
        print(f"{job['id']}  {job['status']:9} {job.get('by', ''):28} {job.get('why', '')[:48]}")
    return OK


def cmd_wait(args):
    return wait_for(args, args.id)


def cmd_cancel(args):
    status, body = ask(args.url, f"/api/agent_jobs/{args.id}/cancel", allow=(404,), body={})
    if status == 404:
        note(body.get("error", "no such job"))
        return REFUSED
    print(json.dumps(body.get("job", body), indent=1))
    return OK


# --------------------------------------------------------------------- flow

def _job_payload(args, job):
    """The submitted job without its id: defaults filled, JSON fields kept."""
    job = dict(job)
    job.setdefault("by", args.by)
    job.setdefault("why", args.why or "")
    if args.max_s:
        job["max_s"] = args.max_s
    return job


def submit_and_wait(args, job):
    job = _job_payload(args, job)
    job.setdefault("id", new_id())
    status, body = call(args.url, "/api/agent_jobs", body=job)
    if status >= 400:
        note(body.get("error", f"refused ({status})"))
        return REFUSED
    # The bot's own id wins: a job file may carry one, and then the generated
    # id would be waited on for ever (CodeRabbit).
    job_id = body.get("job", {}).get("id") or job["id"]
    if not getattr(args, "quiet", False):
        note(f"queued {job_id}; waiting up to {args.timeout:.0f}s "
             f"(the bot keeps playing until the job's turn)")
    return wait_for(args, job_id)


def wait_for(args, job_id):
    deadline = time.monotonic() + args.timeout
    job = None
    while True:
        left = deadline - time.monotonic()
        status, body = ask(args.url, f"/api/agent_jobs/{job_id}"
                           f"?wait={max(0.0, min(WAIT_CHUNK_S, left)):.0f}", allow=(404,))
        if status == 404:
            note(body.get("error", "no such job"))
            return REFUSED
        job = body.get("job", {})
        if job.get("status") not in UNFINISHED or left <= 0:
            break
    if getattr(args, "quiet", False):
        print_quiet(job)
    else:
        print(json.dumps(job, indent=1))
    state = job.get("status")
    if state == "done":
        return OK
    if state == "inconclusive":
        note(f"the job {job_id} was inconclusive: it ran without error but could not answer; "
             "the result's stopped_by says why (not 'not there')")
        return FAILED
    if state in ("failed", "cancelled", "expired", "lost"):
        return FAILED
    if state not in UNFINISHED:
        note(f"the job {job_id} ended with a status this tool does not know: {state}; "
             "read the result, do not submit it again")
        return FAILED
    note(f"still {state} after {args.timeout:.0f}s: run "
         f"`agent_job.py wait {job_id}` later; do not submit it again")
    return WAITING


def _scan_pair_overlapped(capture):
    """Did this `scroll_capture` frame's pair overlap enough (features/agent_jobs.py
    `_scan_pair_overlaps`)? A capture without `overlap_px` is the first frame,
    which has no pair."""
    if "overlap_px" not in capture:
        return True
    moved, overlap = capture.get("moved_px"), capture.get("overlap_px")
    return (isinstance(moved, int) and not isinstance(moved, bool) and moved > 0
            and isinstance(overlap, int) and not isinstance(overlap, bool)
            and overlap >= SCAN_MIN_OVERLAP_PX)


def print_quiet(job):
    print(job.get("status", ""))
    for result in job.get("results") or []:
        if result.get("type") == "tap":
            x, y = result.get("at") or ("?", "?")
            line = f"tap\t{x},{y} {result.get('verified', '')} {result.get('identity', '')}".rstrip()
            effect = result.get("effect")
            if effect and effect != "not checked":
                line += f" effect={effect}"
                if result.get("settled") is False:
                    line += " (still changing)"
            print(line)
            continue
        if result.get("type") == "scroll_top":
            line = (f"scroll_top\tat_top={json.dumps(result.get('at_top'))} "
                    f"why={result.get('why', '')} drags={result.get('drags', 0)}")
            thumb = result.get("thumb")
            if thumb:
                line += f" thumb={thumb[0]},{thumb[1]}"
            print(line)
            continue
        if result.get("type") == "scroll_until":
            matched = result.get("matched")
            line = (f"scroll_until\t{result.get('name', '')} "
                    f"found={json.dumps(result.get('found'))} "
                    f"matched={matched if matched is not None else 'null'} "
                    f"stopped_by={result.get('stopped_by') or 'null'} "
                    f"drags={result.get('drags', 0)} "
                    f"from_end={json.dumps(result.get('from_end'))} "
                    f"covered={json.dumps(result.get('covered'))}")
            if result.get("box"):
                line += " box=" + ",".join(str(v) for v in result["box"])
            if result.get("score") is not None:
                line += f" score={result['score']}"
            nearest = result.get("nearest")
            if nearest:
                line += f" nearest={nearest.get('condition')}:{nearest.get('score')}"
            print(line)
            continue
        text = str(result.get("text", "")).replace("\n", " | ")
        print(f"{result.get('name', '')}\t{text}")
    for capture in job.get("captures") or []:
        line = f"{capture.get('name', '')}\t{capture.get('path', '')}"
        if "from_top" in capture and capture["from_top"] is not True:
            line += f"\tfrom_top={json.dumps(capture['from_top'])}"
        if "overlap_px" in capture and not _scan_pair_overlapped(capture):
            line += f"\toverlap_px={json.dumps(capture.get('overlap_px'))}"
        if capture.get("complete") is False:
            line += "\tcomplete=false"
        print(line)
    if job.get("error"):
        print(f"error\t{job['error']}")
    # The two things a reader must not miss, even in the short form.
    if job.get("ended_on") not in (None, "mine"):
        print(f"ended_on\t{job['ended_on']}")
    if (job.get("gems_delta") or 0) < 0:
        print(f"gems_delta\t{job['gems_delta']}")


def _shared(parser, defaults, why_help=None):
    """The options that make sense on every command. They are added twice, to
    the main parser and to each command, so `look PAGE --why ...` works as
    well as `--why ... look PAGE`: an agent should not have to know which.
    On a command they default to SUPPRESS, so an option given before the
    command is not overwritten by the command's own default."""
    hidden = argparse.SUPPRESS
    parser.add_argument("--url", default=DEFAULT_URL if defaults else hidden,
                        help=f"the bot (default {DEFAULT_URL})" if defaults else hidden)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S if defaults else hidden,
                        help="seconds to wait for the job" if defaults else hidden)
    parser.add_argument("--by", default=f"agent:{os.environ.get('USER', 'cli')}" if defaults else hidden,
                        help="who is asking; it goes in the log" if defaults else hidden)
    parser.add_argument("--why", default="" if defaults else hidden,
                        help=((why_help or "what the job is for; it goes in the log")
                              if defaults else (why_help or hidden)))
    parser.add_argument("--max-s", dest="max_s", type=float, default=None if defaults else hidden,
                        help="longest the job may hold the action lock" if defaults else hidden)
    return parser


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    _shared(parser, defaults=True)
    common = _shared(argparse.ArgumentParser(add_help=False), defaults=False)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("pages", help="pages, their taps and readers", parents=[common])
    p.add_argument("page", nargs="?")
    p.set_defaults(run=cmd_pages)

    p = sub.add_parser("look", help="go to a page and capture it", parents=[common])
    p.add_argument("page")
    p.add_argument("--tap", action="append", help="a named tap; repeatable, in order")
    p.add_argument("--seen", action="append", metavar='"CAPTURE:X1,Y1,X2,Y2[@X,Y] WHY"',
                   help="tap a rectangle an earlier capture shows, if it is still there; "
                        "repeatable, in order. Frame enough to tell it from its neighbours")
    p.add_argument("--scroll", action="store_true", help="capture the whole list")
    p.add_argument("--max-frames", dest="max_frames", type=int, default=DEFAULT_MAX_FRAMES)
    p.add_argument("--print", dest="print_job", action="store_true",
                   help="print the job JSON without contacting the bot")
    p.add_argument("--quiet", action="store_true",
                   help="print the status and one line per result or capture")
    p.set_defaults(run=cmd_look)

    p = sub.add_parser("read", help="run a reader the bot already has", parents=[common])
    p.add_argument("reader")
    p.add_argument("--quiet", action="store_true",
                   help="print the status and one line per result or capture")
    p.set_defaults(run=cmd_read)

    p = sub.add_parser("probe", help="read, match or cut a capture already on disk",
                       parents=[common])
    p.add_argument("capture", help="<job id>/<capture name or file name>")
    kind = p.add_mutually_exclusive_group(required=True)
    kind.add_argument("--read", metavar="X1,Y1,X2,Y2", help="read the text in this rectangle")
    kind.add_argument("--find", metavar="X1,Y1,X2,Y2",
                      help="where this rectangle matches best, and its second place")
    kind.add_argument("--unknown", metavar="X1,Y1,X2,Y2:COLSxROWS",
                      help="score every cell of this grid against templates")
    kind.add_argument("--cut", metavar="X1,Y1,X2,Y2",
                      help="write this rectangle as images/NAME.png")
    p.add_argument("--font", default=None, metavar="auto|large|small",
                   help="the monospaced font (reads only; default auto)")
    p.add_argument("--out", help="write the crop PNG here (read/find; default: a temp folder)")
    p.add_argument("--glyphs", action="store_true",
                   help="include every glyph of a read, not only the doubtful ones")
    p.add_argument("--cell", metavar="WxH", help="cell size (unknown only)")
    p.add_argument("--count", type=int, metavar="N",
                   help="cells to look at in reading order (unknown only)")
    p.add_argument("--against", metavar="DIR",
                   help="folder of *.png templates (unknown only)")
    p.add_argument("--min-score", dest="min_score", type=float, metavar="SCORE",
                   help="threshold for known, default 0.95 (unknown only)")
    p.add_argument("--as", dest="as_name", metavar="NAME",
                   help="template name under images/ (cut only)")
    p.add_argument("--force", action="store_true",
                   help="replace an existing template and its provenance line (cut only)")
    p.set_defaults(run=cmd_probe)

    run_common = _shared(argparse.ArgumentParser(add_help=False), defaults=False,
                         why_help="what the job is for; a \"why\" inside the JSON wins over --why")
    p = sub.add_parser("run", help="submit a job written as JSON", parents=[run_common])
    p.add_argument("file", nargs="?", help="a job JSON file, or - for stdin")
    p.add_argument("--step", action="append", metavar="JSON",
                   help="a step as a JSON object; repeatable, in order (instead of a file)")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="ask the bot to validate and check the job without queueing it")
    p.add_argument("--print", dest="print_job", action="store_true",
                   help="print the job JSON without contacting the bot")
    p.add_argument("--quiet", action="store_true",
                   help="print the status and one line per result or capture")
    p.set_defaults(run=cmd_run)

    p = sub.add_parser("wait", help="wait for a job", parents=[common])
    p.add_argument("id")
    p.add_argument("--quiet", action="store_true",
                   help="print the status and one line per result or capture")
    p.set_defaults(run=cmd_wait)

    p = sub.add_parser("list", help="recent jobs", parents=[common])
    p.set_defaults(run=cmd_list)

    p = sub.add_parser("cancel", help="cancel a job", parents=[common])
    p.add_argument("id")
    p.set_defaults(run=cmd_cancel)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.why and args.command in ("look", "read", "run"):
        args.why = "not said"
    try:
        return args.run(args)
    except Unreachable as exc:
        note(f"the bot did not answer ({exc}). Is it running?")
        return UNREACHABLE
    except ServerError as exc:
        note(f"the bot answered with an error: {exc}")
        return UNREACHABLE


if __name__ == "__main__":
    sys.exit(main())
