"""features/floors.py keeps its state in one object, `floors.S`
(docs/SIMPLIFY_PLAN.md S7), and tools/floors_state_rewrite.py keeps every
user of it on that object."""
import importlib.util
import unittest
from pathlib import Path

from features import floors

ROOT = Path(__file__).resolve().parents[1]


def tool():
    spec = importlib.util.spec_from_file_location("floors_state_rewrite", ROOT / "tools/floors_state_rewrite.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StateObjectTest(unittest.TestCase):
    def test_every_piece_is_declared_and_no_module_global_is_left(self):
        t = tool()
        self.assertEqual(set(floors.S._defaults), set(t.STATE))
        for name in t.STATE:
            self.assertFalse(name in vars(floors), name)
        self.assertNotIn("\n    global ", (ROOT / "features/floors.py").read_text())

    def test_an_undeclared_name_cannot_be_set(self):
        with self.assertRaises(AttributeError):
            floors.S._no_such_state = 1

    def test_reset_restores_the_defaults_and_keeps_the_containers(self):
        state = floors._State()
        state.add(count=0, seen={"a": 1}, rows=[1], pair=(None, 0.0))
        seen, rows = state.seen, state.rows
        state.count, state.pair = 5, ("x", 2.0)
        seen.update(a=9, b=2)
        rows.append(2)
        state.reset()
        self.assertEqual((state.count, state.pair, state.seen, state.rows), (0, (None, 0.0), {"a": 1}, [1]))
        self.assertIs(state.seen, seen)
        self.assertIs(state.rows, rows)
        seen["a"] = 7                                   # the default itself is not shared
        state.reset()
        self.assertEqual(state.seen, {"a": 1})


    def test_there_is_one_state_object_whatever_copies_it(self):
        import copy
        self.assertIs(copy.copy(floors.S), floors.S)
        self.assertIs(copy.deepcopy(floors.S), floors.S)
        self.assertIs(copy.deepcopy({"s": floors.S})["s"], floors.S)


class RewriteToolTest(unittest.TestCase):
    def test_the_checkout_is_already_rewritten(self):
        # A new `floors._applied` anywhere (or a branch merged from before the
        # change) fails here; the fix is to run the tool, not to edit by hand.
        t = tool()
        stale = [str(p.relative_to(ROOT)) for p in t.files()
                 if p.resolve() not in t.SKIP and t.rewrite_user(p.read_text()) != p.read_text()]
        self.assertEqual(stale, [], "run: uv run python tools/floors_state_rewrite.py")
        src = (ROOT / "features/floors.py").read_text()
        self.assertEqual(t.rewrite_floors(src), src)

    def test_the_patterns(self):
        t = tool()
        before = '''from features import floors as fl
floors._applied = "exp"
x = fl.last_trace["slot"]
features.floors._max_floor
mock.patch.object(floors, "_sign_floors", ())
mock.patch("features.floors._world1_done", True)
self.floors._drones_paused = False
self.addCleanup(setattr, floors, "last_decision", None)
rows = ((floors, "_hud_sign", {}),)
floors.S._applied; floors.on_mine(gray); floors._applied_elsewhere; other._applied
'''
        after = '''from features import floors as fl
floors.S._applied = "exp"
x = fl.S.last_trace["slot"]
features.floors.S._max_floor
mock.patch.object(floors.S, "_sign_floors", ())
mock.patch("features.floors.S._world1_done", True)
self.floors.S._drones_paused = False
self.addCleanup(setattr, floors.S, "last_decision", None)
rows = ((floors.S, "_hud_sign", {}),)
floors.S._applied; floors.on_mine(gray); floors._applied_elsewhere; other._applied
'''
        self.assertEqual(t.rewrite_user(before), after)
        self.assertEqual(t.rewrite_user(after), after)

    def test_a_local_of_the_same_name_is_left_alone(self):
        t = tool()
        src = '''import time
_applied = None
last_trace = {}
def a():
    global _applied
    _applied = "exp"
    last_trace.update(x=1)
def b(_applied):
    return _applied
def c():
    last_trace = {}
    return [last_trace for _applied in (1,)]
'''
        names = t.STATE
        t.STATE = ("_applied", "last_trace")
        try:
            out = t.rewrite_floors(src)
        finally:
            t.STATE = names
        self.assertIn("S.add(_applied=None)", out)
        self.assertIn('def a():\n    S._applied = "exp"\n    S.last_trace.update(x=1)', out)
        self.assertIn("def b(_applied):\n    return _applied", out)
        self.assertIn("    last_trace = {}\n    return [last_trace for _applied in (1,)]", out)
        self.assertNotIn("global", out)
        compile(out, "rewritten", "exec")


def split_tool():
    spec = importlib.util.spec_from_file_location("floors_split", ROOT / "tools/floors_split.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SplitToolTest(unittest.TestCase):
    """tools/floors_split.py: the groups moved out of floors.py stay moved."""

    def test_every_move_is_done_and_nothing_reaches_a_moved_name_through_floors(self):
        import ast
        t = split_tool()
        skip = {t.FLOORS.resolve(), (ROOT / "tools/floors_split.py").resolve(),
                (ROOT / "tools/floors_state_rewrite.py").resolve(), Path(__file__).resolve()}
        for spec in t.MOVES:
            path = ROOT / spec["module"]
            self.assertTrue(path.exists(), spec["module"])
            if not spec.get("qualify"):
                continue
            short = path.stem
            names = set(t._defined(ast.parse(path.read_text())))
            for name in names:
                self.assertFalse(hasattr(floors, name), f"floors.{name} came back; it lives in {short}")
            stale = [str(p.relative_to(ROOT)) for p in t.users()
                     if p.resolve() not in skip | {path.resolve()}
                     and t.requalify_user(p.read_text(), short, names) != p.read_text()]
            self.assertEqual(stale, [], f"run: uv run python tools/floors_split.py (or use {short}.<name>)")

    def test_the_shared_state_object_is_one_object(self):
        from features import floor_base, floor_buffs
        self.assertIs(floors.S, floor_base.S)
        self.assertIs(floor_buffs.S, floor_base.S)
        self.assertIn("_buff_misses", floor_base.S._defaults)        # declared by floor_buffs

    def test_a_user_is_requalified_and_gets_its_import_in_scope(self):
        t = split_tool()
        before = '''import time
from features import floors, econ


def a():
    return floors.star_buff_active() and floors.on_mine(None)


def b():
    from features import floors as fl
    with mock.patch.object(fl, "buff_parked", return_value=True):
        return fl.star_buff(1)
'''
        after = t._drop_unused_floors(t._add_import(
            t.requalify_user(before, "floor_buffs", {"star_buff_active", "buff_parked", "star_buff"}), "floor_buffs"))
        self.assertIn("from features import floors, econ\nfrom features import floor_buffs\n", after)
        self.assertIn("return floor_buffs.star_buff_active() and floors.on_mine(None)", after)
        self.assertIn('mock.patch.object(floor_buffs, "buff_parked", return_value=True)', after)
        self.assertIn("return floor_buffs.star_buff(1)", after)
        self.assertNotIn("from features import floors as fl", after)       # nothing in b() uses it any more
        compile(after, "requalified", "exec")


if __name__ == "__main__":
    unittest.main()
