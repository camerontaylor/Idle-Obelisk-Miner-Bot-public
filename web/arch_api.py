# web/arch_api.py - the Archaeology plan for agents and the dashboard
"""/api/arch: read and change config/arch_plan.json (docs/ARCH_PLAN.md).

  GET    /api/arch/plan    the plan with every field filled in, why the file
                           is not in use (if so), whether the accrual tick is
                           due, and the last read and the last enactment
  PUT    /api/arch/plan    {"plan": {...}} or the plan itself: replaces it
  PATCH  /api/arch/plan    {field: value, ...}; null = back to the default

A change is saved at once and the next run of the `arch_apply` workflow uses
it. Every answer to a change is the new state; an error is
{"ok": false, "error": ...} and changes nothing.
"""
from functools import wraps

from flask import Blueprint, jsonify, request

from config import arch_plan as store

arch_bp = Blueprint("arch_api", __name__)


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
