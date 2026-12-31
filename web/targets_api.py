# web/targets_api.py - the build targets for the dashboard and for agents
"""/api/targets: read and change config/build_targets.json (docs/BUILD_TARGETS.md).

  GET    /api/targets                     the list with live progress, and what can be added
  PATCH  /api/targets/<upgrade>           {field: value, ...}; null = back to the default
  POST   /api/targets                     {"upgrade": ..., fields..., "position": 0, "current_level": n};
                                          without current_level the counted level stays
  DELETE /api/targets/<upgrade>
  POST   /api/targets/order               {"order": [upgrade, ...]}: every one, once
  PUT    /api/targets/<upgrade>/progress  {"level": n}: correct the level the bot counts;
                                          {"needs": [..]}: cost amounts the page read cannot give;
                                          {"done": true}: it is bought, the target is finished

Changes are saved at once and queue a pass, so a move they ask for is made
now. Every answer to a change is the new list; an error is {"ok": false, "error": ...}
and changes nothing.
"""
import math
from functools import wraps

from flask import Blueprint, jsonify, request

from config import build_targets as store

targets_bp = Blueprint("targets_api", __name__)


def _payload():
    from features import target_queue
    from web.resources import icon_of
    rows = target_queue.describe()
    for row in rows:
        row["costs"] = [{**cost, "icon": icon_of(cost["resource"])} for cost in row["costs"]]
    return {"ok": True, "targets": rows, "error": store.error()}


def _check_level(level):
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 1000:
        raise ValueError("level: expected a whole number from 0 to 1000")


def _log(text):
    from core.file_logger import bot_log
    from web.app import push_log
    bot_log(f"[TARGET] list: {text}", "TXT")
    push_log(f"[TARGET] list: {text}")


def _pass_now():
    """The change is saved: a failure here only leaves it to the next timed pass."""
    from features import target_queue
    try:
        target_queue.request_pass("a change to the target list")
    except Exception as exc:
        _log(f"no immediate pass ({type(exc).__name__}: {exc})")


def _answer(change):
    """Run a change; its text goes to the log, the new list to the client, and
    a pass is queued."""
    @wraps(change)
    def route(*args, **kwargs):
        body = request.get_json(silent=True)
        try:
            if not isinstance(body, dict) and request.method != "DELETE":
                raise ValueError("expected a JSON object")
            _log(change(body, *args, **kwargs))
            _pass_now()
            return jsonify(_payload())
        except KeyError as exc:
            return jsonify({"ok": False, "error": f"{exc.args[0]} is not in the list"}), 404
        except (TypeError, ValueError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), 500
    return route


@targets_bp.route("/api/targets", methods=["GET"])
def targets_get():
    from features import target_queue
    try:
        return jsonify({**_payload(), "catalog": target_queue.catalog_list()})
    except Exception as exc:
        return jsonify({"ok": False, "targets": [], "catalog": target_queue.catalog_list(), "error": str(exc)})


@targets_bp.route("/api/targets/<upgrade>", methods=["PATCH"])
@_answer
def target_update(body, upgrade):
    if not body:
        raise ValueError("expected at least one {field: value}")
    store.update(upgrade, body)
    if body.get("enabled") is True:
        # Switched on: look at the next pass, not after an old back-off.
        from features import target_queue, targets
        for target in store.load():
            if target["upgrade"] == upgrade:
                targets.forget_waits(target_queue.target_name(target))
    return f"{upgrade} " + ", ".join(f"{k}={v}" for k, v in body.items())


@targets_bp.route("/api/targets", methods=["POST"])
@_answer
def target_add(body):
    from features import target_queue, targets
    position, level = body.pop("position", None), body.pop("current_level", None)
    if level is not None:
        # Before the target is in the list: a pass must never see it at level 0.
        _check_level(level)
        if store.error():
            raise ValueError(store.error())
        store.validate(store.load() + [body])
        targets.set_level(target_queue.target_name(body), level)
    store.add(body, position)
    return f"{body['upgrade']} added"


@targets_bp.route("/api/targets/<upgrade>", methods=["DELETE"])
@_answer
def target_remove(_body, upgrade):
    store.remove(upgrade)
    return f"{upgrade} removed"


@targets_bp.route("/api/targets/order", methods=["POST"])
@_answer
def targets_order(body):
    store.reorder(body.get("order"))
    return "order " + ", ".join(body["order"])


@targets_bp.route("/api/targets/<upgrade>/progress", methods=["PUT"])
@_answer
def target_progress(body, upgrade):
    """`done` is the level the owner bought by hand: counting it as reached is
    what finishes a target, releases its hold and lets the next one farm."""
    from features import target_queue, targets
    listed = next((t for t in store.load() if t["upgrade"] == upgrade), None)
    if listed is None:
        raise KeyError(upgrade)
    done = body.get("done")
    if done is not None and done is not True:
        raise ValueError('done: expected true; {"level": n} sets another level')
    if done:
        level = target_queue.resolve(listed)["final_level"]
        text = f"{upgrade} marked as done (level {level})"
    elif "needs" in body:
        needs = body["needs"]
        resolved = target_queue.resolve(listed)
        costs = resolved["costs"]
        if resolved["page"] not in targets.LAYOUTS:
            # The Upgrades page keeps its own cost read (bar and gold of a level); a
            # given amount would replace that entry and never reach its checks.
            raise ValueError(f"needs: {upgrade} is on the {resolved['page']} page, which reads its own cost")
        if not isinstance(needs, list) or (needs and len(needs) != len(costs)) or any(
                v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))
                                      or not math.isfinite(v) or v <= 0)
                for v in needs):
            raise ValueError(f"needs: expected {len(costs)} amounts ({', '.join(costs)}), "
                             "null for one the page read gives, or [] to take them back")
        targets.give_needs(target_queue.target_name(listed), needs)
        return f"{upgrade} cost amounts given: {needs}"
    else:
        level = body.get("level")
        _check_level(level)
        text = f"{upgrade} current level set to {level}"
    targets.set_level(target_queue.target_name(listed), level)
    return text
