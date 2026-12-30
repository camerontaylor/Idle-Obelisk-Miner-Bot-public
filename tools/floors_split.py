#!/usr/bin/env python3
"""Move groups of code out of features/floors.py, one module per group.

Phase S7 of docs/SIMPLIFY_PLAN.md (old R11), after tools/floors_state_rewrite.py
put the module state on one object. Each entry of MOVES names a new module and
the blocks of floors.py that go there, by the text their first line starts
with and the text of the first line that stays. The blocks are moved as they
are (comments included) and the new module gets the imports its code needs.

A move is done in one of two ways. The base module (the state object and the
template finder) is imported back into floors.py under the same names. Every
other group is a real move ("qualify"): floors.py and every other file call
`floor_buffs.star_buff_active()` instead of `floors.star_buff_active()`, and a
test's `patch.object(floors, "star_buff_active")` becomes
`patch.object(floor_buffs, ...)`, so a patch reaches every caller, inside the
new module too. The import of the new module is added next to the file's
import of floors, in the same scope.

    uv run python tools/floors_split.py            # do the moves that are not done yet
    uv run python tools/floors_split.py --check    # exit 1 if a move is still to do

A move whose module exists is not repeated, but its users are checked again on
every run, so the tool is safe to repeat and a branch from before a move is
brought across by merging main and running it (after
tools/floors_state_rewrite.py). What a script cannot know is which module a
test meant when it patched a shared helper (`floors._found`, `floors.on_mine`,
`floors.bot_log`): the sites on main are listed per move under "retarget". A
branch's OWN test that patches such a helper to steer a moved function has to
be pointed at the new module by hand (`floor_buffs._found`), or the patch no
longer reaches the function and the test runs the real template match.
"""
import ast
import builtins
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOORS = ROOT / "features" / "floors.py"

MOVES = (
    {
        "module": "features/floor_base.py",
        "title": "what every floor module shares: the state object and the template finder",
        "doc": '''`S` holds what the floor check, the star park, the panel reads and the buff
reads remember between calls (docs/SIMPLIFY_PLAN.md S7); each module declares
its own pieces with `S.add(name=default)`. `_found` is the one template look
they all use. features/floors.py imports both back under the same names.''',
        "blocks": (("class _State:", "PANEL_RECHECK_S = "),          # the class and `S = _State()`
                   ("def _found(gray, tpl, roi, thr):", "def _wait_template(")),
        "keep_between": ("S.add(",),                                  # declarations inside the first block stay in floors.py
        "unimport": ("copy", "find_template"),
        "retarget": (),
    },
    {
        "module": "features/floor_buffs.py",
        "title": "the buff icons of the left HUD column and the star-buff park",
        "doc": '''Moved out of features/floors.py as they were (docs/SIMPLIFY_PLAN.md S7): the
star generation buff, the Super Star and 3x Experience buffs, the Starburst
buff, what counts as "the buff is on" between two looks, and the end of a
star-buff park (`star_buff_end_detect`, the watcher `star_buff_end`). Call
them here: `floor_buffs.star_buff_active()`. features/floors.py no longer has
these names.''',
        "blocks": (("# Owner 2026-12-08: star chasing follows the star generation buff", "AUTOCATCH_ROI = "),
                   ("S.add(_buff_misses=0)", "S.add(_world1_done="),
                   ("S.add(_super_tpl=", "def log_line(msg):")),
        "unimport": ("IMG_DIR", "os"),
        "qualify": True,
        # helpers of floors.py that these tests patched to steer the buff reads
        "retarget": (
            ("tests/test_buff_zone.py", "mock.patch.object(floors.os.path,", "mock.patch.object(floor_buffs.os.path,"),
            ("tests/test_buff_zone.py", 'mock.patch.object(floors, "bot_log") as log,',
             'mock.patch.object(floor_buffs, "bot_log") as log,'),
            ("tests/test_buff_zone.py", 'mock.patch.object(floors, "_found", return_value={"found": True}) as found',
             'mock.patch.object(floor_buffs, "_found", return_value={"found": True}) as found'),
            ("tests/test_autoplay.py", 'self.patches = [mock.patch.object(floors, "_found", side_effect=self.found)]',
             'self.patches = [mock.patch.object(floor_buffs, "_found", side_effect=self.found)]'),
            # the watch list's table of detectors, by module name
            ("tests/test_watch_list.py", '"star_buff_end": ("features.floors", "star_buff_end_detect",',
             '"star_buff_end": ("features.floor_buffs", "star_buff_end_detect",'),
            ("tests/test_watch_list.py", '                    (floors, "bot_log", lambda *a, **k: None),\n',
             '                    (floors, "bot_log", lambda *a, **k: None),\n'
             '                    (floor_buffs, "bot_log", lambda *a, **k: None),\n'),
            # a stand-in passed as `floors`: the buff is now asked of floor_buffs
            ("tests/test_buff_no_park_log.py",
             "        with patch.object(workflows, \"_log_step\", lambda m, wf=None: logs.append(m)), \\\n",
             "        with patch.object(workflows, \"_log_step\", lambda m, wf=None: logs.append(m)), \\\n"
             "                patch.object(workflows.floor_buffs, \"star_buff_active\", lambda *a: buff), \\\n"),
        ),
    },
    {
        # step C: what the drone module needs and floors.py shares with it
        "module": "features/floor_base.py",
        "append": True,
        "blocks": (("HUD_UP = ", "HUD_DOWN = "),
                   ("HUD_ROI = ", "TELESCOPE = "),
                   ("BOMB_CLOSED = ", "AF_STOP = "),
                   ("def on_mine(gray):", "def deepest_floor(gray):")),
        "title": "", "doc": "",
        "retarget": (),
    },
    {
        "module": "features/floor_drones.py",
        "title": "the drone pause mode and the right drone toggle around the mine",
        "doc": '''Moved out of features/floors.py as they were (docs/SIMPLIFY_PLAN.md S7): the
drone pause mode the floor check keeps (`_manage_drone_mode`), what the right
toggle was last seen as (`drones_paused`, `note_drones_look`), and switching
the drones back on before a tap leaves the mine (`resume_drones_for_leaving`,
registered as the tapper's leave hook when this module is imported).''',
        "blocks": (("class _Unset:", "def _table_fallback("),
                   ("S.add(_drones_paused=False)", "def deep_hold_floor():")),
        "qualify": True,
        "retarget": (
            # the module under a short local name: these tests steer and call the leave hook
            ("tests/test_drone_pause.py", "        f = self.floors\n        f.S._drones_paused = True",
             "        f = floor_drones\n        f.S._drones_paused = True"),
        ),
    },
    {
        "module": "features/floor_panel.py",
        "title": "what a Floor Select frame shows: floors, world tabs and the star signs",
        "doc": '''Moved out of features/floors.py as they were (docs/SIMPLIFY_PLAN.md S7): the
pure readers of the Floor Select panel and of the HUD's floor arrows. Each
takes a frame and returns what it shows; none of them taps, waits or
remembers. The wait for a drawn panel (`settled_sign_frame`) and the visits
that open the panel and keep what was read (`_read_max_floor`,
`refresh_sign_floors`) stay in features/floors.py.''',
        "blocks": (("def deepest_floor(gray):", "def settled_sign_frame("),
                   ("def _blobs(", "def _read_max_floor(")),
        "names": ("HUD_DOWN", "SIGN_X", "SIGN_SCAN_Y", "SIGN_SETTLE_S", "SIGN_SETTLE_STEP_S", "WORLD_TABS",
                  "FLOOR_X", "WORLD1_TAB", "WORLD2_TAB", "WORLD3_TAB", "FLOOR_ROW0_Y", "FLOOR_PITCH", "FLOOR_ROWS"),
        "qualify": True,
        "retarget": (),
    },
    {
        "module": "features/floor_slot.py",
        "title": "what the bomb panel shows: the auto-fire slot and the charge counts",
        "doc": '''Moved out of features/floors.py as they were (docs/SIMPLIFY_PLAN.md S7): the
pure readers of the bomb panel. `slot_bomb` names the bomb on auto-fire,
`slot_hidden` says a game message covers the slot, `_bomb_count` reads one
bomb's charges; the Cherry and Veinmorpher reads sit beside them. Switching
the slot is still `floors._manage_autofire`.''',
        "blocks": (("def slot_bomb(gray):", "def current_floor():"),),
        "unimport": ("np",),
        "names": ("AF_SLOT", "AF_SLOT_VARIANTS", "AF_SLOT_THR", "AF_SLOT_ROI", "AF_BOMBS",
                  "VEIN_ICON_ROI", "VEIN_ICON", "VEIN_ICON_THR"),
        "qualify": True,
        "retarget": (),
    },
)


def _find(lines, prefix, start=0):
    for i in range(start, len(lines)):
        if lines[i].startswith(prefix):
            return i
    raise SystemExit(f"floors.py: no line starts with {prefix!r}")


def _defined(tree):
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names += [e.id for e in (target.elts if isinstance(target, ast.Tuple) else [target])
                          if isinstance(e, ast.Name)]
    return names


def _loaded(tree):
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}


def _bound_anywhere(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
        elif isinstance(n, ast.arg):
            out.add(n.arg)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.alias):
            out.add((n.asname or n.name).split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.add(n.name)
    return out


def _imports(floors_tree, floors_src, used, shared):
    """The import lines of floors.py that bind a name the moved code uses,
    cut down to those names, plus the shared names from floor_base."""
    out = []
    for node in floors_tree.body:
        if isinstance(node, ast.Import):
            keep = [a for a in node.names if (a.asname or a.name).split(".")[0] in used]
            out += ["import " + a.name + (f" as {a.asname}" if a.asname else "") for a in keep]
        elif isinstance(node, ast.ImportFrom) and node.module != "features.floor_base":
            keep = [a for a in node.names if (a.asname or a.name) in used]
            if keep:
                out.append(f"from {node.module} import " +
                           ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in keep))
    if shared:
        out.append("from features.floor_base import " + ", ".join(sorted(shared)))
    return out


def _prune_imports(src, names):
    """Drop the single-line imports of `names` that nothing in the module uses any more."""
    tree = ast.parse(src)
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    lines = src.split("\n")
    for node in tree.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)) or node.lineno != node.end_lineno:
            continue
        keep = [a for a in node.names
                if (a.asname or a.name).split(".")[0] not in names or (a.asname or a.name).split(".")[0] in used]
        if len(keep) == len(node.names):
            continue
        text = ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in keep)
        if not keep:
            lines[node.lineno - 1] = None
        elif isinstance(node, ast.Import):
            lines[node.lineno - 1] = "import " + text
        else:
            lines[node.lineno - 1] = f"from {node.module} import {text}"
    return "\n".join(ln for ln in lines if ln is not None)


def move(src, spec):
    lines = src.split("\n")
    pieces, cuts = [], []
    for start_text, stop_text in spec["blocks"]:
        a = _find(lines, start_text)
        b = _find(lines, stop_text, a + 1)
        block = lines[a:b]
        stay = [ln for ln in block if any(ln.startswith(k) for k in spec.get("keep_between", ()))]
        gone = [ln for ln in block if ln not in stay]
        while gone and not gone[-1].strip():
            gone.pop()
        pieces.append("\n".join(gone))
        cuts.append((a, b, stay))
    consts = []
    if spec.get("names"):
        wanted = set(spec["names"])
        for node in ast.parse(src).body:
            targets = []
            if isinstance(node, ast.Assign):
                for tg in node.targets:              # `A = ...` and `A, B, C = ...`
                    targets += [e.id for e in (tg.elts if isinstance(tg, ast.Tuple) else [tg])
                                if isinstance(e, ast.Name)]
            if not targets or not set(targets) <= wanted:
                continue
            a, b = node.lineno - 1, node.end_lineno
            while a > 0 and lines[a - 1].startswith("#"):
                a -= 1                                   # the comment above a constant goes with it
            if any(a < cb and ca < b for ca, cb, _stay in cuts):
                wanted -= set(targets)                   # already inside a moved block
                continue
            consts.append("\n".join(lines[a:b]))
            cuts.append((a, b, []))
            wanted -= set(targets)
        if wanted:
            raise SystemExit(f"{spec['module']}: no module-level assignment for {sorted(wanted)}")
    if consts:
        pieces.insert(0, "\n".join(consts))
    body = "\n\n\n".join(pieces) + "\n"
    body_tree = ast.parse(body)
    names = _defined(body_tree)
    floors_tree = ast.parse(src)
    used = _loaded(body_tree)
    bound = _bound_anywhere(body_tree)
    base = ROOT / "features" / "floor_base.py"
    base_names = {"S", "_State", "_found", "_gray"} | (set(_defined(ast.parse(base.read_text()))) if base.exists() else set())
    shared = sorted(n for n in used if n in base_names and n not in bound)
    imports = _imports(floors_tree, src, used - bound, shared if spec["module"] != "features/floor_base.py" else [])
    imported = set()
    for line in imports:
        names_part = line[len("import "):] if line.startswith("import ") else line.split(" import ", 1)[-1]
        for part in names_part.split(","):
            imported.add(part.split(" as ")[-1].strip().split(".")[0])
    target = ROOT / spec["module"]
    known = set(_defined(ast.parse(target.read_text()))) if spec.get("append") and target.exists() else set()
    missing = sorted(n for n in used - bound - imported - known if not hasattr(builtins, n))
    if missing:
        raise SystemExit(f"{spec['module']}: the moved code uses {missing}, which nothing it imports provides")
    name = spec["module"].split("/", 1)[1]
    module = (f"# {spec['module']} - {spec['title']}\n\"\"\"{spec['doc']}\n\"\"\"\n"
              + "\n".join(imports) + "\n\n\n" + body)
    for a, b, stay in sorted(cuts, reverse=True):
        lines[a:b] = stay + ([""] * 2 if stay and lines[b:b + 1] and lines[b].startswith(("def ", "class ")) else [])
    out = "\n".join(lines)
    back = [n for n in names if not n.startswith("__")]
    short = name[:-3]
    if spec.get("qualify"):
        out = _qualify_names(out, short, set(back))
        stmt = f"from features import {short}\n"
    else:
        existing = re.search(rf"from features\.{short} import \(  # noqa: F401[^\n]*\n(.*?)\n\)\n", out, re.S)
        if existing:
            back = [n.strip() for n in existing.group(1).replace("\n", " ").split(",") if n.strip()] + back
            out = out.replace(existing.group(0), "")
        stmt = f"from features.{short} import (  # noqa: F401 (moved; kept importable from here)\n"
        row = "   "
        for n in back:
            if len(row) + len(n) + 2 > 100:
                stmt += row.rstrip() + "\n"
                row = "   "
            row += f" {n},"
        stmt += row.rstrip() + "\n)\n"
    anchor = "from features.policy import strategy as policy\n"
    if anchor not in out:
        raise SystemExit("floors.py: import anchor not found")
    out = out.replace(anchor, anchor + stmt, 1)
    out = _prune_imports(out, spec.get("unimport", ()))
    # three or more blank lines left by a cut become two
    while "\n\n\n\n" in out:
        out = out.replace("\n\n\n\n", "\n\n\n")
    return out, module, back


def _qualify_names(src, short, names):
    """In floors.py: a bare use of a moved name becomes `module.name` (not
    where a function has a parameter or local of that name)."""
    tree = ast.parse(src)
    lines = src.split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)

    def pos(lineno, col):
        return starts[lineno - 1] + len(lines[lineno - 1].encode()[:col].decode())
    edits = []

    def walk(node, shadowed):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                local = {a.arg for a in ast.walk(child.args) if isinstance(a, ast.arg)}
                local |= {n.id for n in ast.walk(child) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
                walk(child, shadowed | (local & names))
                continue
            if isinstance(child, ast.Name) and child.id in names and child.id not in shadowed \
                    and isinstance(child.ctx, ast.Load):
                edits.append((pos(child.lineno, child.col_offset), pos(child.end_lineno, child.end_col_offset),
                              f"{short}.{child.id}"))
            walk(child, shadowed)
    walk(tree, frozenset())
    for start, end, text in sorted(set(edits), reverse=True):
        src = src[:start] + text + src[end:]
    return src


def _floors_aliases(text):
    names = {"floors"}
    for m in re.finditer(r"from features import [^\n]*?\bfloors as (\w+)", text):
        names.add(m.group(1))
    for m in re.finditer(r"import features\.floors as (\w+)", text):
        names.add(m.group(1))
    return names


def _add_import(text, short):
    """`from features import <short>` wherever a use of it has no import in
    scope: beside the file's import of floors in that scope, else at the top."""
    tree = ast.parse(text)
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def scope(node):
        node = parents.get(node)
        while node is not None and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            node = parents.get(node)
        return node

    def chain(node):
        out, sc = [], scope(node)
        while sc is not None:
            out.append(sc)
            sc = scope(sc) if not isinstance(sc, ast.Module) else None
        return out
    have, beside = set(), {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "features":
            bound = {a.asname or a.name for a in node.names}
            if short in bound:
                have.add(scope(node))
            if any(a.name == "floors" for a in node.names):
                beside.setdefault(scope(node), node)
        elif isinstance(node, ast.Import) and any(a.name == "features.floors" for a in node.names):
            beside.setdefault(scope(node), node)
    inserts = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Name) and node.id == short):
            continue
        scopes = chain(node)
        if any(sc in have for sc in scopes):
            continue
        target = next((sc for sc in scopes if sc in beside), None)
        if target is None:
            target = tree
        have.add(target)
        if target in beside:
            stmt = beside[target]
            inserts[stmt.end_lineno] = " " * stmt.col_offset + f"from features import {short}"
        else:
            last = max((n.end_lineno for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))), default=0)
            if not last and tree.body and isinstance(tree.body[0], ast.Expr):
                last = tree.body[0].end_lineno
            inserts[last] = f"from features import {short}"
    lines = text.split("\n")
    for lineno in sorted(inserts, reverse=True):
        lines.insert(lineno, inserts[lineno])
    return "\n".join(lines)


def _drop_unused_floors(text):
    """A single-line `from features import ... floors ...` whose scope no
    longer uses floors loses that name (the whole line if it was alone)."""
    tree = ast.parse(text)
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    lines = text.split("\n")
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ImportFrom) and node.module == "features" and node.lineno == node.end_lineno):
            continue
        mine = [a for a in node.names if a.name == "floors"]
        if not mine:
            continue
        bound = mine[0].asname or "floors"
        scope = parents.get(node)
        while scope is not None and not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            scope = parents.get(scope)
        used = any(isinstance(n, ast.Name) and n.id == bound for n in ast.walk(scope))
        if used:
            continue
        keep = [a for a in node.names if a is not mine[0]]
        indent = " " * node.col_offset
        tail = lines[node.lineno - 1][node.end_col_offset:]
        if keep:
            lines[node.lineno - 1] = indent + "from features import " + ", ".join(
                a.name + (f" as {a.asname}" if a.asname else "") for a in keep) + tail
        else:
            lines[node.lineno - 1] = None
    return "\n".join(ln for ln in lines if ln is not None)


def requalify_user(text, short, names):
    """Another file: `floors.<moved>` -> `<short>.<moved>`, patches and dotted strings alike."""
    if "floors" not in text:
        return text
    alias = "|".join(sorted(_floors_aliases(text), key=len, reverse=True))
    group = "|".join(sorted(names, key=len, reverse=True))
    # dotted string targets first: the bare-name rule would eat their "features." prefix
    new = re.sub(rf"([\"']features\.)floors\.({group})([\"'])", rf"\1{short}.\2\3", text)
    new = re.sub(rf"(?<![\w.])(?:features\.)?(?:self\.)?(?:{alias})\.({group})\b", rf"{short}.\1", new)
    new = re.sub(rf"(\b(?:patch\.object|getattr|setattr|hasattr|delattr)\(\s*)(?:self\.)?(?:{alias})(\s*,\s*[\"'](?:{group})[\"'])",
                 rf"\1{short}\2", new)
    return new


def users():
    for entry in ("features", "core", "config", "web", "tools", "tests", "bot_app.py", "main.py", "tray_runner.py"):
        path = ROOT / entry
        if path.is_file():
            yield path
        elif path.is_dir():
            yield from sorted(p for p in path.rglob("*.py") if "__pycache__" not in p.parts)


def _append(existing, generated):
    """Add a generated module's imports and code to a module that exists."""
    head, body = generated.split("\n\n\n", 1)
    new_imports = [ln for ln in head.split("\n") if ln.startswith(("import ", "from "))]
    lines = existing.split("\n")
    last = max(i for i, ln in enumerate(lines) if ln.startswith(("import ", "from ")))
    have = set(lines)
    lines[last + 1:last + 1] = [ln for ln in new_imports if ln not in have]
    return "\n".join(lines).rstrip("\n") + "\n\n\n" + body


def _requalify_all(spec, names=None):
    """Point every other file at the moved names of one finished move.
    Returns the files changed. Safe to repeat: it is how a branch merged from
    before the move is brought across."""
    if not spec.get("qualify"):
        return []
    module_path = ROOT / spec["module"]
    short = module_path.stem
    if names is None:
        names = _defined(ast.parse(module_path.read_text()))
    skip = {p.resolve() for p in (FLOORS, module_path, Path(__file__),
                                  ROOT / "tools" / "floors_state_rewrite.py", ROOT / "tests" / "test_floors_state.py")}
    changed = []
    for path in users():
        if path.resolve() in skip:
            continue
        text = path.read_text()
        new = requalify_user(text, short, set(names))
        for rel, old, repl in spec["retarget"]:
            if path == ROOT / rel and old in new and repl not in new:
                new = new.replace(old, repl)
        if new != text:
            path.write_text(_drop_unused_floors(_add_import(new, short)))
            changed.append(path)
    return changed


def main(argv):
    check = "--check" in argv
    floors_lines = FLOORS.read_text().split("\n")
    todo = [spec for spec in MOVES
            if any(line.startswith(spec["blocks"][0][0]) for line in floors_lines)]
    # a move by constant names only has no block: it is to do while its module is missing
    for spec in todo:
        if check:
            print("to do: " + spec["module"])
            continue
        src = FLOORS.read_text()
        out, module, names = move(src, spec)
        target = ROOT / spec["module"]
        if spec.get("append"):
            module = _append(target.read_text(), module)
        target.write_text(module)
        FLOORS.write_text(out)
        _requalify_all(spec, names)
        print("moved: " + spec["module"])
    if not check:
        for spec in MOVES:
            if spec in todo or not (ROOT / spec["module"]).exists() or spec.get("append"):
                continue
            for path in _requalify_all(spec):
                print("requalified: " + str(path.relative_to(ROOT)))
            if spec.get("qualify"):
                # a branch from before the move may have added a bare call in floors.py
                module_path = ROOT / spec["module"]
                src = FLOORS.read_text()
                here = set(_defined(ast.parse(src)))
                names = set(_defined(ast.parse(module_path.read_text()))) - here
                out = _qualify_names(src, module_path.stem, names)
                if out != src:
                    if f"from features import {module_path.stem}\n" not in out:
                        anchor = "from features.policy import strategy as policy\n"
                        out = out.replace(anchor, anchor + f"from features import {module_path.stem}\n", 1)
                    FLOORS.write_text(out)
                    print("requalified: features/floors.py")
    print(f"{len(todo)} move(s)" + (" to do" if check else ""))
    return 1 if check and todo else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
