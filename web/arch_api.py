# web/arch_api.py - the Archaeology plan for agents and the dashboard
"""/api/arch: the Archaeology plan, the named builds and the optimizer.

  GET    /api/arch/plan    the plan with every field filled in, why the file
                           is not in use (if so), whether the accrual tick is
                           due, the last read and the last enactment, the
                           named builds and what the optimizer is doing
  PUT    /api/arch/plan    {"plan": {...}} or the plan itself: replaces it
  PATCH  /api/arch/plan    {field: value, ...}; null = back to the default

  GET    /api/arch/read    the saved Archaeology read, for display
  PUT    /api/arch/builds  {"builds": {...}}: replaces the named builds
  POST   /api/arch/build/<name>   set the plan's split to that build
  POST   /api/arch/search  {"jobs": n, "radius": r, "force": bool}: start the
                           optimizer; DELETE stops it

A change is saved at once and the next run of the `arch_apply` workflow uses
it. Every answer to a change is the new state; an error is
{"ok": false, "error": ...} and changes nothing.

A build is a candidate split, not policy: setting one writes the plan's
`split` (and `remainder`, so points the split does not name are still spent)
and queues `arch_apply` so it happens now rather than at the next accrual
tick. The plan is what the bot enacts; config/arch_builds.json only holds the
two splits the buttons offer.
"""
from functools import wraps

from flask import Blueprint, jsonify, request

from config import arch_builds, arch_plan as store

arch_bp = Blueprint("arch_api", __name__)


def _build_text(split):
    return "/".join(str(split[k]) for k in store.STAT_KEYS) if split else "none"


def _summary(data, keys):
    return {k: data.get(k) for k in keys} if isinstance(data, dict) else None


def _payload():
    from features import arch_actions, archaeology
    from config.json_store import read_json
    plan = store.current()
    read, path = None, archaeology.latest_path()
    if path is not None:
        try:
            read = _summary(read_json(path), ("read_at", "arch_level", "highest_stage", "split",
                                              "stat_points_unspent", "fragments", "complete", "failed"))
        except (OSError, ValueError):
            read = None
    last = arch_actions.previous()
    is_due, why = arch_actions.due()
    return {"ok": True, "plan": plan, "revision": store.revision(plan), "error": store.error(),
            "due": is_due, "due_reason": why,
            "builds": arch_builds.current(), "builds_error": arch_builds.error(),
            "build_names": list(arch_builds.BUILD_NAMES), "search": _search_status(),
            "last_apply": _summary(last, ("at", "enabled", "dry_run", "split", "buys", "balances",
                                          "failed", "ended_on", "next_due_ts", "next_due_reason")),
            "last_read": read}


def _log(text):
    from core.file_logger import bot_log
    from web.app import push_log
    bot_log(f"[ARCHPLAN] plan: {text}", "TXT")
    push_log(f"[ARCHPLAN] plan: {text}")


def _answer(change):
    @wraps(change)
    def route(*args, **kwargs):
        body = request.get_json(silent=True)
        # A DELETE carries nothing to say: "stop it" is the whole request.
        if body is None and request.method == "DELETE":
            body = {}
        try:
            if not isinstance(body, dict):
                raise ValueError("expected a JSON object")
            _log(change(body, *args, **kwargs))
            return jsonify(_payload())
        except (TypeError, ValueError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), 500
    return route


@arch_bp.route("/api/arch/plan", methods=["GET"])
def arch_plan_get():
    try:
        return jsonify(_payload())
    except Exception as exc:
        return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), 500


@arch_bp.route("/api/arch/plan", methods=["PUT"])
@_answer
def arch_plan_put(body):
    plan = body.get("plan") if "plan" in body else body
    store.save(plan)
    full = store.current()
    return (f"replaced: enabled={full['enabled']}, split={full['split']}, "
            f"{len(full['buys'])} buy(s)")


@arch_bp.route("/api/arch/plan", methods=["PATCH"])
@_answer
def arch_plan_patch(body):
    if not body:
        raise ValueError("expected at least one {field: value}")
    store.update(body)
    return ", ".join(f"{k}={v}" for k, v in body.items())


# --- the saved read -----------------------------------------------------------

READ_KEYS = ("read_at", "ts", "complete", "failed", "popup", "split",
             "stat_points_unspent", "fragments", "cards", "card_failed", "cards_read_at", "arch_level",
             "highest_stage", "engine_upgrades", "assumed_max", "tentative_rows",
             "cards_named_by_art")
ROW_KEYS = ("row", "kind", "level", "max", "box", "text", "effect", "tentative")


@arch_bp.route("/api/arch/read", methods=["GET"])
def arch_read_get():
    """The last Archaeology read, trimmed for the dashboard: the raw rows carry
    the whole Upgrades list and the frame paths, which nothing on screen uses."""
    from features import archaeology
    from config.json_store import read_json
    path = archaeology.latest_path()
    if path is None:
        return jsonify({"ok": True, "read": None, "error": "no read saved yet"})
    try:
        data = read_json(path)
    except (OSError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "the saved read is not an object"}), 500
    read = {k: data[k] for k in READ_KEYS if k in data}
    read["rows"] = [{k: row[k] for k in ROW_KEYS if k in row}
                    for row in data.get("rows") or [] if isinstance(row, dict)]
    return jsonify({"ok": True, "read": read})


# --- the named builds ----------------------------------------------------------

@arch_bp.route("/api/arch/builds", methods=["PUT"])
@_answer
def arch_builds_put(body):
    builds = body.get("builds") if "builds" in body else body
    arch_builds.save(builds)
    return "builds replaced: " + ", ".join(
        f"{name}={_build_text(b['split'])}" for name, b in arch_builds.current().items())


@arch_bp.route("/api/arch/build/<name>", methods=["POST"])
@_answer
def arch_build_apply(body, name):
    """Set the plan's split to a named build.

    `remainder` goes in with it: a build is worked out for the points the
    account had when it was calculated, so a level-up since then leaves points
    the split does not name. Without a remainder those stay unspent forever,
    and a point the owner placed by hand is tapped back out (owner 2026-12-28).
    """
    builds = arch_builds.current()
    if name not in builds:
        raise ValueError(f"unknown build {name!r} "
                         f"(known: {', '.join(arch_builds.BUILD_NAMES)})")
    # A file that does not load leaves every build at its default, which looks
    # exactly like "not worked out yet" - and running the optimizer would not
    # fix it, because its own write loads the same file. Say the real reason
    # (CodeRabbit #271).
    if arch_builds.error() and not builds[name].get("split"):
        raise ValueError(arch_builds.error())
    split = builds[name].get("split")
    if not split:
        raise ValueError(f"the {name} build has no split yet: run the optimizer first")
    remainder = body.get("remainder", "Str")
    store.update({"split": split, "remainder": remainder})
    queued = _queue_apply()
    return (f"split set to the {name} build {_build_text(split)}"
            + f", remainder {remainder}"
            + ("; arch_apply queued" if queued else "; arch_apply NOT queued"))


def _queue_apply():
    """Queue `arch_apply` so a pressed button acts now instead of at the next
    accrual tick (up to max_interval_s away). A queue failure is logged and
    never fails the save: the plan is written either way and the tick will
    enact it, because a changed plan is always due."""
    try:
        from features import workflows
        queued = workflows.queue_run("arch_apply", source="the Archaeology tab")
    except Exception as exc:
        _log(f"arch_apply not queued: {type(exc).__name__}: {exc}")
        return False
    if not queued:
        _log("arch_apply not queued: the workflow queue refused it")
    return bool(queued)


# --- the optimizer ---------------------------------------------------------------

def _search_status():
    try:
        from features import arch_search
        return arch_search.status()
    except Exception as exc:
        return {"state": "error", "error": f"{type(exc).__name__}: {exc}"}


@arch_bp.route("/api/arch/search", methods=["POST"])
@_answer
def arch_search_start(body):
    from features import arch_search
    state = arch_search.start(jobs=body.get("jobs", arch_search.DEFAULT_JOBS),
                              radius=body.get("radius", arch_search.DEFAULT_RADIUS),
                              runs=body.get("runs"), force=bool(body.get("force")))
    return (f"optimizer started (pid {state.get('pid')}, {state.get('jobs')} job(s), "
            f"targets {', '.join(state.get('targets') or ())})")


@arch_bp.route("/api/arch/search", methods=["DELETE"])
@_answer
def arch_search_cancel(body):
    from features import arch_search
    arch_search.cancel()
    return "optimizer stopped"
