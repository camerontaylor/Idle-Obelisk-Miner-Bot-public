"""/api/agent_jobs: an agent's short, read-only visits to a game page.

  GET   /api/agent_jobs/pages           pages, their named taps and the readers
  POST  /api/agent_jobs/probe           read, find, match a grid, crop or dry-run a job
  POST  /api/agent_jobs                 submit {"id"?, "by", "why", "steps": [...]}
  GET   /api/agent_jobs                 the recent jobs
  GET   /api/agent_jobs/<id>?wait=25    one job; answers early when it ends
  POST  /api/agent_jobs/<id>/cancel     cancel it, also while it runs
  GET   /api/agent_jobs/<id>/files/<name>   one capture as a PNG

The design is docs/AGENT_JOBS.md; tools/agent_job.py is the client. Every
route is under /api/, so web.security's origin and LAN checks apply as they
do to the workflow editor. The id comes from the client, so a repeated POST
(a retried request, a second CLI) answers with the job already queued instead
of running it twice.
"""
import json
import time

from flask import Blueprint, jsonify, request, send_file

from config import screens

agent_jobs_bp = Blueprint("agent_jobs_api", __name__)

WAIT_MAX_S = 60.0
POLL_S = 0.3
DONE = ("done", "inconclusive", "failed", "cancelled", "expired", "lost")
PROBE_MAX_BODY = 4 * 1024 * 1024
PROBE_FIELDS = {
    "read": {"op", "capture", "rect", "font"},
    "find": {"op", "capture", "rect"},
    "unknown": {"op", "capture", "grid", "templates"},
    "crop": {"op", "capture", "rect"},
    "dry_run": {"op", "job"},
}


def _probe_body():
    """The JSON body, or None when it is not JSON. The limit counts the raw
    bytes that arrive, before JSON and base64: a chunked request has no
    Content-Length, and neither Flask nor the web server limits it."""
    if (request.content_length or 0) > PROBE_MAX_BODY:
        raise ValueError("request body: at most 4 MB")
    if not request.is_json:
        return None
    raw = bytearray()
    while chunk := request.stream.read(min(65536, PROBE_MAX_BODY + 1 - len(raw))):
        raw += chunk
        if len(raw) > PROBE_MAX_BODY:
            raise ValueError("request body: at most 4 MB")
    try:
        return json.loads(bytes(raw))
    except (ValueError, RecursionError):
        return None


@agent_jobs_bp.get("/api/agent_jobs/pages")
def pages():
    return jsonify({"ok": True, "pages": screens.describe(),
                    "forbidden": screens.FORBIDDEN,
                    "readers": {page: {"workflow": slug, "file": path}
                                for page, (slug, path) in screens.READERS.items()}})


@agent_jobs_bp.post("/api/agent_jobs/probe")
def probe():
    """A lock-free question about a capture already on disk."""
    from features import agent_probe
    try:
        body = _probe_body()
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not isinstance(body, dict):
        return jsonify({"ok": False, "error": "expected a JSON object"}), 400
    op = body.get("op")
    if not isinstance(op, str) or op not in PROBE_FIELDS:
        return jsonify({"ok": False,
                        "error": "op: expected 'read', 'find', 'unknown', 'crop' or 'dry_run'"}), 400
    extra = sorted(set(body) - PROBE_FIELDS[op])
    if extra:
        return jsonify({"ok": False,
                        "error": f"field(s) not allowed for op '{op}': {', '.join(extra)}"}), 400
    if op == "dry_run" and not isinstance(body.get("job"), dict):
        return jsonify({"ok": False, "error": "job: expected a JSON object"}), 400
    try:
        if op == "read":
            result = agent_probe.read(body.get("capture"), body.get("rect"),
                                      font=body.get("font", "auto"))
        elif op == "find":
            result = agent_probe.find(body.get("capture"), body.get("rect"))
        elif op == "unknown":
            result = agent_probe.unknown(body.get("capture"), body.get("grid"),
                                         body.get("templates"))
        elif op == "dry_run":
            result = agent_probe.dry_run(body.get("job"))
        else:
            result = agent_probe.crop(body.get("capture"), body.get("rect"))
    except agent_probe.NotFound as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except agent_probe.Busy as exc:
        return jsonify({"ok": False, "error": str(exc)}), 503
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), 500
    return jsonify({"ok": True, **result})


@agent_jobs_bp.post("/api/agent_jobs")
def submit():
    from features import agent_jobs
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"ok": False, "error": "expected a JSON object"}), 400
    job_id = body.pop("id", None)
    try:
        record = agent_jobs.submit(body, job_id)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), 500
    return jsonify({"ok": True, "job": record}), 202


@agent_jobs_bp.get("/api/agent_jobs")
def listing():
    from features import agent_jobs
    return jsonify({"ok": True, "jobs": agent_jobs.describe()})


@agent_jobs_bp.get("/api/agent_jobs/<job_id>")
def one(job_id):
    """The job. `wait` seconds: answer as soon as it ends, else when the time
    is up with whatever it says now (the client decides to wait again)."""
    from features import agent_jobs
    wait = request.args.get("wait", default=0.0, type=float) or 0.0
    deadline = time.monotonic() + max(0.0, min(WAIT_MAX_S, wait))
    while True:
        record = agent_jobs.result(job_id)
        if record is None:
            return jsonify({"ok": False, "error": f"no job '{job_id}'"}), 404
        if record.get("status") in DONE or time.monotonic() >= deadline:
            return jsonify({"ok": True, "job": record})
        time.sleep(POLL_S)


@agent_jobs_bp.post("/api/agent_jobs/<job_id>/cancel")
def cancel(job_id):
    from features import agent_jobs
    if agent_jobs.result(job_id) is None:
        return jsonify({"ok": False, "error": f"no job '{job_id}'"}), 404
    cancelled = agent_jobs.cancel(job_id)
    return jsonify({"ok": True, "cancelled": cancelled, "job": agent_jobs.result(job_id)})


@agent_jobs_bp.get("/api/agent_jobs/<job_id>/files/<name>")
def capture(job_id, name):
    """A capture, looked up in the job's own result: a name that is not listed
    there is not served, whatever it looks like."""
    from features import agent_jobs
    path = agent_jobs.capture_path(job_id, name)
    if path is None or not path.is_file():
        return jsonify({"ok": False, "error": f"no capture '{name}' in job '{job_id}'"}), 404
    return send_file(str(path), mimetype="image/png", max_age=0)
