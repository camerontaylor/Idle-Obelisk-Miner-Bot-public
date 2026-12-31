#!/usr/bin/env python3
"""Rewrite features/floors.py module state into one object, and every user of it.

Phase S7 of docs/SIMPLIFY_PLAN.md (old R11), step A. features/floors.py kept
34 pieces of state as module globals (`_applied`, `_max_floor`, `last_trace`,
...), written through `global` statements and poked from tests and other
modules as `floors._applied = ...`. This tool moves them onto one object,
`floors.S`, without moving any function:

    features/floors.py   `_applied = None`      -> `S.add(_applied=None)`
                         `_applied` in code     -> `S._applied`
                         `global _applied`      -> removed
    everything else      `floors._applied`      -> `floors.S._applied`
                         patch.object(floors, "_applied", ...)
                                                -> patch.object(floors.S, "_applied", ...)
                         "features.floors._applied" -> "features.floors.S._applied"

It is idempotent: a second run changes nothing. So a branch written before the
change is brought across by merging and running it again:

    uv run python tools/floors_state_rewrite.py          # rewrite in place
    uv run python tools/floors_state_rewrite.py --check  # exit 1 if a run would change a file

Only the names in STATE are touched. A string that builds a name at run time
(`getattr(floors, name)` in a loop) is not found; EXTRA lists those by hand.
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOORS = ROOT / "features" / "floors.py"
STATE = (
    "_applied", "_max_floor", "_floor_checked", "_buff_misses", "_world1_done", "_climb_logged",
    "_last_exp_count", "_last_early", "_last_destruct", "_last_vein", "_delve_live", "last_trace",
    "_panel_read_ts", "_decision_check", "_decision_published", "last_decision", "_mine_unseen",
    "last_decision_ts", "_arbiter_fallback_logged", "_hold_seen", "_sign_looked", "_sign_floors",
    "_sign_floors_ts", "_sign_read_max", "_sign_missing", "_sign_names", "_hud_sign", "_drones_paused",
    "_last_decide_line", "_suit_pending", "_super_tpl", "_exp_tpl", "_buff_miss_since", "_buff_eval_ts",
)
NAMES = "|".join(sorted(STATE, key=len, reverse=True))
SCAN = ("features", "core", "config", "web", "tools", "tests", "bot_app.py", "main.py", "tray_runner.py")
# the tool's own tests hold the patterns before the rewrite, as text
SKIP = {Path(__file__).resolve(), FLOORS, (ROOT / "tests" / "test_floors_state.py").resolve()}

CLASS = '''class _State:
    """The module's state in one object (docs/SIMPLIFY_PLAN.md S7): what the
    floor check, the star park and the panel reads remember between calls.
    Each piece is declared where it always was, with `S.add(name=default)`;
    `reset()` puts every one back to its default (a dict or list is emptied
    and refilled in place, so a reference somebody holds stays valid)."""

    def __init__(self):
        object.__setattr__(self, "_defaults", {})

    def add(self, **defaults):
        for name, value in defaults.items():
            self._defaults[name] = copy.deepcopy(value)
            object.__setattr__(self, name, value)

    def __setattr__(self, name, value):
        if name not in self._defaults:
            raise AttributeError(f"floors.S has no state {name!r}; declare it with S.add()")
        object.__setattr__(self, name, value)

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def reset(self):
        for name, value in self._defaults.items():
            now, fresh = getattr(self, name), copy.deepcopy(value)
            if isinstance(now, dict) and isinstance(fresh, dict):
                now.clear()
                now.update(fresh)
            elif isinstance(now, list) and isinstance(fresh, list):
                now[:] = fresh
            else:
                object.__setattr__(self, name, fresh)


S = _State()
'''


def _locals(func):
    """Names bound inside one function body (not its nested functions)."""
    bound, declared_global = set(), set()
    args = func.args
    for a in args.posonlyargs + args.args + args.kwonlyargs + [x for x in (args.vararg, args.kwarg) if x]:
        bound.add(a.arg)

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                if not isinstance(child, ast.Lambda):
                    bound.add(child.name)
                continue
            if isinstance(child, ast.Global):
                declared_global.update(child.names)
            elif isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                bound.add(child.id)
            elif isinstance(child, ast.alias):
                bound.add((child.asname or child.name).split(".")[0])
            elif isinstance(child, ast.ExceptHandler) and child.name:
                bound.add(child.name)
            visit(child)
    for stmt in (func.body if not isinstance(func, ast.Lambda) else [func.body]):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(stmt.name)
            continue
        if isinstance(stmt, ast.Global):
            declared_global.update(stmt.names)
        elif isinstance(stmt, ast.Name) and isinstance(stmt.ctx, (ast.Store, ast.Del)):
            bound.add(stmt.id)
        visit(stmt)
    return bound - declared_global


def rewrite_floors(src):
    if "S.add(" in src:              # already rewritten (the class itself may live in floor_base.py)
        return src
    tree = ast.parse(src)
    lines = src.split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)

    def pos(lineno, col):
        # ast columns are UTF-8 byte offsets
        return starts[lineno - 1] + len(lines[lineno - 1].encode()[:col].decode())

    edits = []                       # (start, end, text)
    first = None
    for node in tree.body:
        target = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
        if target in STATE:
            value = ast.get_source_segment(src, node.value)
            edits.append((pos(node.lineno, node.col_offset), pos(node.end_lineno, node.end_col_offset),
                          f"S.add({target}={value})"))
            first = first if first is not None else node.lineno
    declared = {e[2].split("(", 1)[1].split("=", 1)[0] for e in edits}
    missing = set(STATE) - declared
    if missing:
        raise SystemExit(f"floors.py: no module-level assignment for {sorted(missing)}")

    def walk(node, shadowed):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                walk(child, shadowed | (_locals(child) & set(STATE)))
                continue
            if isinstance(child, ast.Global):
                keep = [n for n in child.names if n not in STATE]
                start, end = pos(child.lineno, child.col_offset), pos(child.end_lineno, child.end_col_offset)
                if keep:
                    edits.append((start, end, "global " + ", ".join(keep)))
                else:
                    line_start = starts[child.lineno - 1]
                    edits.append((line_start, starts[child.end_lineno], ""))     # the whole line
                continue
            if isinstance(child, ast.Name) and child.id in STATE and child.id not in shadowed:
                if not (node is tree or False) or not isinstance(child.ctx, ast.Store):
                    edits.append((pos(child.lineno, child.col_offset),
                                  pos(child.end_lineno, child.end_col_offset), "S." + child.id))
            walk(child, shadowed)

    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in STATE:
            continue                 # the declaration itself, already rewritten
        walk(ast.Module(body=[node], type_ignores=[]), frozenset())
    out = src
    for start, end, text in sorted(set(edits), reverse=True):
        out = out[:start] + text + out[end:]
    head = "\n".join(lines[:first - 1])
    cut = len(head) + 1 if first > 1 else 0
    # the edits above only touched text at or after the first declaration or
    # inside functions; find the declaration again in the rewritten text
    marker = "S.add("
    at = out.index(marker)
    at = out.rfind("\n", 0, at) + 1
    out = out[:at] + CLASS + "\n" + out[at:]
    if not re.search(r"^import copy$", out, re.M):
        out = re.sub(r"^(import \w+\n)", "import copy\n\\1", out, count=1, flags=re.M)
    del cut
    return out


def _aliases(text):
    names = {"floors"}
    for m in re.finditer(r"from features import [^\n]*?\bfloors as (\w+)", text):
        names.add(m.group(1))
    for m in re.finditer(r"import features\.floors as (\w+)", text):
        names.add(m.group(1))
    return names


def rewrite_user(text):
    """A module or test that reaches into floors."""
    if "floors" not in text:
        return text
    alias = "|".join(sorted(_aliases(text), key=len, reverse=True))
    # attribute access through the module or an alias of it
    text = re.sub(rf"(?<![\w.])((?:features\.)?(?:{alias}))\.({NAMES})\b", r"\1.S.\2", text)
    # patch.object(floors, "_x", ...) / getattr(floors, "_x") / setattr / hasattr / delattr
    text = re.sub(rf"(\b(?:patch\.object|getattr|setattr|hasattr|delattr)\(\s*(?:{alias}))(\s*,\s*[\"'](?:{NAMES})[\"'])",
                  r"\1.S\2", text)
    # the module kept on a test case: self.floors._x
    text = re.sub(rf"\bself\.floors\.({NAMES})\b", r"self.floors.S.\1", text)
    # addCleanup(setattr, floors, "_x", value)
    text = re.sub(rf"(\b(?:setattr|getattr|delattr)\s*,\s*(?:self\.)?(?:{alias}))(\s*,\s*[\"'](?:{NAMES})[\"'])",
                  r"\1.S\2", text)
    # rows of (module, name, value) that a loop patches: (floors, "_x", ...)
    text = re.sub(rf"(\(\s*(?:{alias}))(\s*,\s*[\"'](?:{NAMES})[\"']\s*,)", r"\1.S\2", text)
    # dotted string targets: patch("features.floors._x"), patch.dict("features.floors._x", ...)
    text = re.sub(rf"([\"']features\.floors)\.({NAMES})([\"'])", r"\1.S.\2\3", text)
    return text


# Sites the patterns cannot see: (file, old, new). Each is applied when `old` is present.
EXTRA = (
    # loops over state names
    ("tests/test_star_parity.py", "getattr(floors, name)", "getattr(floors.S, name)"),
    ("tests/test_star_parity.py", "setattr(floors, name, value)", "setattr(floors.S, name, value)"),
    ("tests/test_star_parity.py", "setattr, floors, name,", "setattr, floors.S, name,"),
    ("tests/test_econ.py", "p = mock.patch.object(floors, name, value)", "p = mock.patch.object(floors.S, name, value)"),
    # the module under a short local name
    ("tests/test_drone_pause.py", "        f._drones_paused = True", "        f.S._drones_paused = True"),
    # a stand-in for the module needs the state object too
    ("tests/test_buff_no_park_log.py",
     "SimpleNamespace(star_buff_active=lambda *a: buff, _sign_floors=(), _sign_floors_ts=0.0)",
     "SimpleNamespace(star_buff_active=lambda *a: buff,\n"
     "                                             S=SimpleNamespace(_sign_floors=(), _sign_floors_ts=0.0))"),
)


def files():
    for entry in SCAN:
        path = ROOT / entry
        if path.is_file():
            yield path
        elif path.is_dir():
            yield from sorted(p for p in path.rglob("*.py") if "__pycache__" not in p.parts)


def main(argv):
    check = "--check" in argv
    changed = []
    src = FLOORS.read_text()
    new = rewrite_floors(src)
    if new != src:
        changed.append(FLOORS)
        if not check:
            FLOORS.write_text(new)
    for path in files():
        if path.resolve() in SKIP:
            continue
        src = path.read_text()
        new = rewrite_user(src)
        for rel, old, repl in EXTRA:
            if path == ROOT / rel and old in new:
                new = new.replace(old, repl)
        if new != src:
            changed.append(path)
            if not check:
                path.write_text(new)
    for path in changed:
        print(("would change " if check else "rewrote ") + str(path.relative_to(ROOT)))
    print(f"{len(changed)} file(s)")
    return 1 if check and changed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
