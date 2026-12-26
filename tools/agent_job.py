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
    python3 tools/agent_job.py read READER            arch_read | currency_panel | stats_export
    python3 tools/agent_job.py run FILE | -           a job as JSON
    python3 tools/agent_job.py run --step JSON [--step JSON ...]   one job from steps
    python3 tools/agent_job.py wait ID | list | cancel ID

Exit codes: 0 done, 1 the job ran and failed, 2 refused before queueing,
3 still queued or running when the wait ran out (run `wait ID` later; do NOT
submit it again), 4 the bot could not be reached or answered with an error.
"""
import argparse
import base64
import json
import os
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
DONE = ("done", "failed", "cancelled", "expired", "lost")

OK, FAILED, REFUSED, WAITING, UNREACHABLE = 0, 1, 2, 3, 4
GLYPH_DOUBT = 0.10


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
    return time.strftime("%m%d-%H%M") + "-" + os.urandom(2).hex()[:3]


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


def cmd_probe(args):
    op, value, flag = (("read", args.read, "--read") if args.read is not None
                       else ("find", args.find, "--find"))
    try:
        rect = parse_probe_rect(value)
    except ValueError as exc:
        note(f"{flag}: {exc}")
        return REFUSED
    payload = {"op": op, "capture": args.capture, "rect": rect}
    if op == "read":
        payload["font"] = args.font
    status, body = call(args.url, "/api/agent_jobs/probe", body=payload)
    if status in (404, 405) and not (isinstance(body, dict) and "ok" in body):
        note("the running bot does not have `probe` yet; restart it to load the route")
        return UNREACHABLE
    if status in (400, 404):
        note((body.get("error") if isinstance(body, dict) else None) or f"refused ({status})")
        return REFUSED
    if status >= 400:
        error = body.get("error") if isinstance(body, dict) else None
        note(f"the bot answered with an error: {status} {error or ''}".strip())
        return UNREACHABLE
    if not isinstance(body, dict) or not body.get("ok"):
        note("the bot answered with something unexpected")
        return UNREACHABLE
    result = {k: v for k, v in body.items() if k not in ("ok", "crop_png")}
    crop = Path(args.out).expanduser() if args.out else None
    if crop is None:
        job_id = args.capture.strip().partition("/")[0] or "capture"
        stem = Path(str(result.get("file") or "capture")).stem
        x1, y1, x2, y2 = result["rect"]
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
        if job.get("status") in DONE or left <= 0:
            break
    if getattr(args, "quiet", False):
        print_quiet(job)
    else:
        print(json.dumps(job, indent=1))
    state = job.get("status")
    if state == "done":
        return OK
    if state in ("failed", "cancelled", "expired", "lost"):
        return FAILED
    note(f"still {state} after {args.timeout:.0f}s: run "
         f"`agent_job.py wait {job_id}` later; do not submit it again")
    return WAITING


def print_quiet(job):
    print(job.get("status", ""))
    for result in job.get("results") or []:
        text = str(result.get("text", "")).replace("\n", " | ")
        print(f"{result.get('name', '')}\t{text}")
    for capture in job.get("captures") or []:
        print(f"{capture.get('name', '')}\t{capture.get('path', '')}")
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
    p.add_argument("--max-frames", dest="max_frames", type=int, default=6)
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

    p = sub.add_parser("probe", help="read or check a capture already on disk", parents=[common])
    p.add_argument("capture", help="<job id>/<capture name or file name>")
    kind = p.add_mutually_exclusive_group(required=True)
    kind.add_argument("--read", metavar="X1,Y1,X2,Y2", help="read the text in this rectangle")
    kind.add_argument("--find", metavar="X1,Y1,X2,Y2",
                      help="where this rectangle matches best, and its second place")
    p.add_argument("--font", default="auto", metavar="auto|large|small",
                   help="the monospaced font (reads only; default auto)")
    p.add_argument("--out", help="write the crop PNG here (default: a temp folder)")
    p.add_argument("--glyphs", action="store_true",
                   help="include every glyph of a read, not only the doubtful ones")
    p.set_defaults(run=cmd_probe)

    run_common = _shared(argparse.ArgumentParser(add_help=False), defaults=False,
                         why_help="what the job is for; a \"why\" inside the JSON wins over --why")
    p = sub.add_parser("run", help="submit a job written as JSON", parents=[run_common])
    p.add_argument("file", nargs="?", help="a job JSON file, or - for stdin")
    p.add_argument("--step", action="append", metavar="JSON",
                   help="a step as a JSON object; repeatable, in order (instead of a file)")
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
