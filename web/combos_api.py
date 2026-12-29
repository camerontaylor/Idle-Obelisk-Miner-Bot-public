# web/combos_api.py - the Bombs & drones card's rows and saved combos
"""/api/combos: the combo rows of the active strategy preset
(docs/COMBO_ROWS_PLAN.md sections 11.2 and 11.3).

  GET    /api/combos                       full payload (rows, choices, now, saved)
  PUT    /api/combos/<row>                 {"preset", "value"}; save one whole row
  DELETE /api/combos/<row>                 {"preset"}; back to the preset's row
  DELETE /api/combos                       {"preset"}; back to all four preset rows
  PUT    /api/combos/saved/<name>          {"value"}; save or replace a named combo
  DELETE /api/combos/saved/<name>          delete a named combo

Answers to a change are the full GET payload. A row change is refused with 409
while COMBO_ROWS_ACTUATE is off: the card is read-only then, and the old rules
decide. Rows are stored beside the preset overrides and never touch a prestige
field; all writes go through features.policy.strategy._commit.
"""
from flask import Blueprint, jsonify, request

import json
from pathlib import Path

GAME_ICONS = Path(__file__).resolve().parent / "static" / "images" / "game"

combos_bp = Blueprint("combos_api", __name__)


def _actuate():
    """Read at call time: COMBO_ROWS_ACTUATE is a live key."""
    from config import settings as s
    return bool(getattr(s, "COMBO_ROWS_ACTUATE", False))


def _suit_icon(suit):
    """The suit's icon file name without ".png", or "" while the game has not
    shown the suit in full colour (tools/cut_resource_icons.py SUIT_FRAMES):
    the card then shows the name alone."""
    name = f"suit_{suit}"
    return name if (GAME_ICONS / f"{name}.png").is_file() else ""


def _log(text):
    try:
        from core.file_logger import bot_log
        bot_log(f"[COMBOS] card: {text}", "TXT")
    except Exception:
        pass


def _queue_floor_manager():
    """Queue a floor check after a row change so the new row acts at once.
    A queue failure is logged and never fails the save."""
    if not _actuate():
        return False
    try:
        from features import workflows
        queued = workflows.queue_run("floor_manager", priority="urgent",
                                     expires_s=60.0,
                                     source="the Bombs & drones card")
    except Exception as exc:
        _log(f"floor_manager not queued: {type(exc).__name__}: {exc}")
        return False
    if not queued:
        _log("floor_manager not queued: the workflow queue refused it")
    return bool(queued)


def _vein_last_floor():
    try:
        from features import beliefs, floors
        return beliefs.veins_last_floor(floors.star_max_floor())
    except Exception:
        return None


def _suit_status(drones, switching, labels):
    if not switching:
        return "drone swapping off: suits left as they are"
    if isinstance(drones, (list, tuple)) and drones:
        names = [labels.get(suit, str(suit)) for suit in drones]
        return " + ".join(names) + " (drone swapping on)"
    return "suits left as they are (drone swapping on)"


def _now_payload(record):
    """The last arbiter decision's combo answer, or null while it is not
    filled in (Decision.combo arrives with another PR). Defensive: a missing
    or malformed decision reads as null, never a 500."""
    try:
        from features import arbiter
        latest = arbiter.latest()
        decision = latest.get("decision") if isinstance(latest, dict) else None
        combo = decision.get("combo") if isinstance(decision, dict) else None
    except Exception:
        return None
    if not isinstance(combo, dict):
        return None
    from config import strategies
    labels = getattr(strategies, "SUIT_LABELS", {})
    drones = combo.get("drones")
    if isinstance(drones, (list, tuple)):
        drones = list(drones)
    else:
        drones = None
    extra = combo.get("extra")
    extra = dict(extra) if isinstance(extra, dict) else {}
    clicks = extra.get("clicks")
    if not isinstance(clicks, int) or isinstance(clicks, bool):
        clicks = combo.get("clicks")
    if isinstance(clicks, bool) or not isinstance(clicks, int):
        clicks = 0
    pulse = bool(combo.get("pulse"))
    backup = bool(combo.get("backup"))
    switching = bool(record.drones.switching)
    suit_status = combo.get("suit_status")
    if not isinstance(suit_status, str):
        suit_status = _suit_status(drones, switching, labels)
    floor = decision.get("floor")
    exact = bool(decision.get("floor_exact", False))
    return {
        "row": combo.get("row"),
        "floor": floor,
        "exact": exact,
        "auto": combo.get("auto"),
        "pulse": pulse,
        "clicks": clicks,
        "backup": backup,
        "drones": drones,
        "suit_status": suit_status,
        "why": combo.get("why") if isinstance(combo.get("why"), str) else "",
    }


def _payload():
    from config import strategies
    from features.policy import combos, strategy
    from game import bombs as bomb_facts
    record = strategy.current()
    preset = record.name
    bombs = [{"id": bomb, "label": bomb_facts.BOMB_NAMES.get(bomb, bomb),
              "icon": bomb_facts.BOMB_ICONS.get(bomb, f"bomb_{bomb}")}
             for bomb in combos.AUTO_CHOICES]
    suits = [{"id": suit, "label": getattr(strategies, "SUIT_LABELS", {}).get(suit, suit),
              "icon": _suit_icon(suit)}
             for suit in strategies.SUITS]
    pause_below = getattr(record.drones, "pause_below_floor", 0)
    try:
        pause_below = max(0, int(pause_below))
    except (TypeError, ValueError):
        pause_below = 0
    rows = strategy.payload_rows(preset)
    if not strategy.rows_stored():
        # Carried over from the old settings: no stored row has changed
        # from what the bot would do today.
        for row in rows:
            row["changed"] = False
    return {
        "ok": True,
        "actuate": _actuate(),
        "preset": preset,
        "bombs": bombs,
        "suits": suits,
        "pulses": list(combos.PULSE_CHOICES),
        "clicks_max": combos.CLICKS_MAX,
        "max_suits": strategies.MAX_SUITS,
        "max_steps": combos.MAX_STEPS,
        "rows": rows,
        # The card's own settings, not a row's (owner 2026-12-28): the clicks
        # every row without its own takes, and the bomb that replaces the
        # Veinmorpher past the last vein floor.
        "defaults": strategy.combo_defaults(),
        "defaults_repo": combos.repo_defaults(),
        "vein_swaps": list(combos.VEIN_SWAP_CHOICES),
        "saved": strategy.saved_combos(),
        "now": _now_payload(record),
        "vein_last_floor": _vein_last_floor(),
        "drone_pause_below": pause_below,
        "switching": bool(getattr(record.drones, "switching", False)),
    }


def _json_body(required=True):
    body = request.get_json(silent=True)
    if body is None and not required:
        return {}
    if not isinstance(body, dict):
        raise ValueError("expected a JSON object")
    return body


def _preset_from(body):
    preset = body.get("preset")
    if not isinstance(preset, str) or not preset:
        raise ValueError("preset: required")
    return preset


def _readonly_error():
    if _actuate():
        return None
    return jsonify({"ok": False,
                    "error": "the Bombs & drones card is read-only: COMBO_ROWS_ACTUATE is off"}), 409


def _error(exc):
    from features.policy import strategy
    if isinstance(exc, strategy.StalePreset):
        return jsonify({"ok": False, "stale": True, "error": str(exc)}), 409
    if isinstance(exc, strategy.ComboNotFound):
        return jsonify({"ok": False, "error": str(exc.args[0]) if exc.args else str(exc)}), 404
    if (isinstance(exc, (strategy.StoreReadError, OSError, json.JSONDecodeError))
            or str(exc) == "settings: expected an object"):
        _log(f"write failed: saved strategy unreadable: {type(exc).__name__}: {exc}")
        return jsonify({"ok": False,
                        "error": "The saved strategy file cannot be read, so nothing was changed."}), 500
    if isinstance(exc, (TypeError, ValueError)):
        return jsonify({"ok": False, "error": str(exc)}), 400
    _log(f"write failed: {type(exc).__name__}: {exc}")
    return jsonify({"ok": False,
                    "error": "The change could not be saved. Nothing was changed."}), 500


@combos_bp.route("/api/combos", methods=["GET"])
def combos_get():
    try:
        return jsonify(_payload())
    except Exception as exc:
        _log(f"load failed: {type(exc).__name__}: {exc}")
        return jsonify({"ok": False,
                        "error": "Could not read the combo rows from the saved strategy. Retrying."}), 500


@combos_bp.route("/api/combos/defaults", methods=["PUT"])
def combo_defaults_put():
    """The card's own settings, whole. Registered before `/<row>`, which also
    refuses the name "defaults" as an unknown row."""
    from features.policy import strategy
    readonly = _readonly_error()
    if readonly is not None:
        return readonly
    try:
        body = _json_body()
        strategy.set_combo_defaults(body.get("value"), preset=_preset_from(body))
    except Exception as exc:
        return _error(exc)
    _queue_floor_manager()
    return jsonify(_payload())


@combos_bp.route("/api/combos/defaults", methods=["DELETE"])
def combo_defaults_delete():
    from features.policy import strategy
    readonly = _readonly_error()
    if readonly is not None:
        return readonly
    try:
        body = _json_body()
        strategy.reset_combo_defaults(preset=_preset_from(body))
    except Exception as exc:
        return _error(exc)
    _queue_floor_manager()
    return jsonify(_payload())


@combos_bp.route("/api/combos/<row>", methods=["PUT"])
def combo_row_put(row):
    from features.policy import combos, strategy
    if row not in combos.ROWS:
        return jsonify({"ok": False, "error": f"{row}: unknown combo row"}), 404
    readonly = _readonly_error()
    if readonly is not None:
        return readonly
    try:
        body = _json_body()
        strategy.set_row(row, body.get("value"), preset=_preset_from(body))
    except Exception as exc:
        return _error(exc)
    _queue_floor_manager()
    return jsonify(_payload())


@combos_bp.route("/api/combos/<row>", methods=["DELETE"])
def combo_row_delete(row):
    from features.policy import combos, strategy
    if row not in combos.ROWS:
        return jsonify({"ok": False, "error": f"{row}: unknown combo row"}), 404
    readonly = _readonly_error()
    if readonly is not None:
        return readonly
    try:
        body = _json_body()
        strategy.reset_row(row, preset=_preset_from(body))
    except Exception as exc:
        return _error(exc)
    _queue_floor_manager()
    return jsonify(_payload())


@combos_bp.route("/api/combos", methods=["DELETE"])
def combos_reset_all():
    from features.policy import strategy
    readonly = _readonly_error()
    if readonly is not None:
        return readonly
    try:
        body = _json_body()
        strategy.reset_rows(preset=_preset_from(body))
    except Exception as exc:
        return _error(exc)
    _queue_floor_manager()
    return jsonify(_payload())


@combos_bp.route("/api/combos/saved/<path:name>", methods=["PUT"])
def combo_saved_put(name):
    from features.policy import strategy
    readonly = _readonly_error()
    if readonly is not None:
        return readonly
    try:
        body = _json_body()
        strategy.save_combo(name, body.get("value"))
    except Exception as exc:
        return _error(exc)
    return jsonify(_payload())


@combos_bp.route("/api/combos/saved/<path:name>", methods=["DELETE"])
def combo_saved_delete(name):
    from features.policy import strategy
    readonly = _readonly_error()
    if readonly is not None:
        return readonly
    try:
        _json_body(required=False)
        strategy.delete_combo(name)
    except Exception as exc:
        return _error(exc)
    return jsonify(_payload())
