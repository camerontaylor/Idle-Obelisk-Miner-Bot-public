"""tools/changelog_split.py: docs/CHANGELOG.md by month (docs/SIMPLIFY_PLAN.md S7)."""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("changelog_split", ROOT / "tools" / "changelog_split.py")
split = importlib.util.module_from_spec(spec)
sys.modules["changelog_split"] = split
spec.loader.exec_module(split)

LOG = """# Change Log (fork)

Intro with a [link](DEVELOPMENT_NOTES.md).

## 2027-01-02
### Newest (`abc`)
- kept, see [plan](SIMPLIFY_PLAN.md).

## 2026-12-31
### Second entry
- text with [a doc](AUTOPLAY.md#deploy), [the archive](archive/README.md),
  [the web](https://example.org/x.md), [an anchor](#local) and [up](../README.md).

```text
## 2026-11-01 is not a heading inside a fence, nor is [this](X.md) a link
```

### First entry
- more

## 2026-12-30
- a day

## 2026-11-29

### Old (`def`)
- old, see [December](changelog/2026-12.md)

## Local Configuration Changes (not versioned)

| Date | File | Change |
| --- | --- | --- |
| 2026-11-23 | `user_workflows.json` | something |
"""


class SplitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "docs").mkdir()
        self.log = self.root / "docs" / "CHANGELOG.md"
        self.log.write_text(LOG, encoding="utf-8")

    def read(self, name):
        return (self.root / "docs" / name).read_text(encoding="utf-8")

    def test_the_current_month_the_index_and_the_table_stay(self):
        changed = split.run(self.root, "2027-01")
        self.assertEqual(sorted(changed), ["docs/CHANGELOG.md", "docs/changelog/2026-11.md",
                                           "docs/changelog/2026-12.md"])
        log = self.read("CHANGELOG.md")
        self.assertTrue(log.startswith("# Change Log (fork)\n\nIntro with a [link](DEVELOPMENT_NOTES.md).\n"))
        self.assertIn("## 2027-01-02\n### Newest (`abc`)\n- kept, see [plan](SIMPLIFY_PLAN.md).\n", log)
        self.assertNotIn("## 2026-12-31", log)
        self.assertNotIn("## 2026-11-29", log)
        self.assertIn("| 2026-12 | 2 | [changelog/2026-12.md](changelog/2026-12.md) |\n"
                      "| 2026-11 | 1 | [changelog/2026-11.md](changelog/2026-11.md) |", log)
        self.assertLess(log.index("## Earlier months"), log.index("## 2027-01-02"))
        self.assertTrue(log.endswith("| 2026-11-23 | `user_workflows.json` | something |\n"))
        self.assertLess(log.index("## 2027-01-02"), log.index("## Local Configuration Changes"))

    def test_a_moved_month_is_whole_newest_first_and_its_links_are_rebased(self):
        split.run(self.root, "2027-01")
        december = self.read("changelog/2026-12.md")
        self.assertTrue(december.startswith("# Change Log 2026-12 (fork)\n"))
        self.assertLess(december.index("## 2026-12-31"), december.index("## 2026-12-30"))
        self.assertIn("### Second entry", december)
        self.assertIn("### First entry\n- more\n", december)
        self.assertIn("[a doc](../AUTOPLAY.md#deploy), [the archive](../archive/README.md),", december)
        self.assertIn("[the web](https://example.org/x.md), [an anchor](#local) and [up](../../README.md).",
                      december)
        # A fence is copied as it is and does not start a section.
        self.assertIn("## 2026-11-01 is not a heading inside a fence, nor is [this](X.md) a link", december)
        november = self.read("changelog/2026-11.md")
        self.assertIn("- old, see [December](2026-12.md)", november)
        self.assertNotIn("2026-11-01", november)

    def test_a_second_run_changes_nothing_and_check_says_so(self):
        self.assertEqual(split.main(["--root", str(self.root), "--month", "2027-01", "--check"]), 1)
        self.assertEqual(self.read("CHANGELOG.md"), LOG)             # --check wrote nothing
        self.assertEqual(split.main(["--root", str(self.root), "--month", "2027-01"]), 0)
        before = {path: path.read_text(encoding="utf-8") for path in (self.root / "docs").rglob("*.md")}
        self.assertEqual(split.run(self.root, "2027-01"), [])
        self.assertEqual(split.main(["--root", str(self.root), "--month", "2027-01", "--check"]), 0)
        self.assertEqual(before, {path: path.read_text(encoding="utf-8")
                                  for path in (self.root / "docs").rglob("*.md")})

    def test_a_later_month_joins_the_files_already_split(self):
        split.run(self.root, "2026-12")                       # November leaves first
        self.assertIn("## 2026-12-31", self.read("CHANGELOG.md"))
        self.assertFalse((self.root / "docs/changelog/2026-12.md").exists())
        november = self.read("changelog/2026-11.md")
        # A new entry of the old month, written on top before the next split.
        log = self.read("CHANGELOG.md").replace("## 2026-12-31\n", "## 2026-12-31\n### Late\n- late\n\n", 1)
        self.log.write_text(log, encoding="utf-8")
        split.run(self.root, "2027-01")
        december = self.read("changelog/2026-12.md")
        self.assertLess(december.index("### Late"), december.index("### Second entry"))
        self.assertEqual(self.read("changelog/2026-11.md"), november)      # untouched
        self.assertEqual(split.run(self.root, "2027-01"), [])
        # A day added later for a month that already has a file is merged in, by date.
        log = self.read("CHANGELOG.md").replace("## 2027-01-02\n", "## 2027-01-02\n- x\n\n## 2026-12-31\n### Latest\n- y\n\n", 1)
        self.log.write_text(log, encoding="utf-8")
        split.run(self.root, "2027-01")
        december = self.read("changelog/2026-12.md")
        self.assertLess(december.index("### Latest"), december.index("### Late\n"))
        self.assertLess(december.index("### Late\n"), december.index("## 2026-12-30"))
        self.assertEqual(december.count("### Second entry"), 1)

    def test_an_entry_newer_than_the_kept_month_never_leaves_the_file(self):
        split.run(self.root, "2026-12")
        log = self.read("CHANGELOG.md")
        self.assertIn("## 2027-01-02", log)
        self.assertIn("## 2026-12-31", log)
        self.assertEqual(sorted(p.name for p in (self.root / "docs/changelog").iterdir()), ["2026-11.md"])

    def test_nothing_is_lost(self):
        split.run(self.root, "2027-01")
        everything = "".join(self.read(name) for name in
                             ("CHANGELOG.md", "changelog/2026-12.md", "changelog/2026-11.md"))
        for line in LOG.split("\n"):
            if line.strip() and "](" not in line:
                self.assertIn(line, everything, line)

    def test_conflict_markers_stop_the_run(self):
        for marker in ("<<<<<<< HEAD", "=======", "=========", ">>>>>>> abc", "||||||| base"):
            with self.subTest(marker=marker):
                self.log.write_text(LOG.replace("## 2026-12-30\n", f"{marker}\n## 2026-12-30\n"), encoding="utf-8")
                self.assertEqual(split.main(["--root", str(self.root), "--month", "2027-01"]), 2)
                self.assertFalse((self.root / "docs" / "changelog").exists())

    def test_the_kept_month_follows_the_file_not_the_clock(self):
        """Owner of the plan, 2026-12-31: the guard must not turn red at
        midnight. After the split left the file without entries, a later
        entry of the old month passes; the first entry of a new month beside
        it is what asks for the move."""
        split.run(self.root, "2027-02")                       # every month out: no entry left
        empty = self.read("CHANGELOG.md")
        self.assertNotIn("\n## 20", empty)
        self.assertEqual(split.newest_month(empty), "9999-12")
        self.assertEqual(split.run(self.root, check=True), [])
        table = "## Local Configuration Changes"
        one = empty.replace(table, "## 2026-12-31\n### A later PR of the same day\n- x\n\n" + table)
        self.log.write_text(one, encoding="utf-8")
        self.assertEqual(split.newest_month(one), "2026-12")
        self.assertEqual(split.run(self.root, check=True), [])               # passes, whatever the date
        two = one.replace("## 2026-12-31\n", "## 2027-01-01\n### First of the year\n- y\n\n## 2026-12-31\n")
        self.log.write_text(two, encoding="utf-8")
        self.assertEqual(split.run(self.root, check=True),
                         ["docs/CHANGELOG.md", "docs/changelog/2026-12.md"])   # two months: fails
        self.assertEqual(split.main(["--root", str(self.root)]), 0)           # the command of the message
        log = self.read("CHANGELOG.md")
        self.assertIn("## 2027-01-01", log)
        self.assertNotIn("## 2026-12-31", log)
        december = self.read("changelog/2026-12.md")
        self.assertLess(december.index("### A later PR of the same day"), december.index("### Second entry"))
        self.assertEqual(split.run(self.root, check=True), [])

    def test_the_repository_changelog_holds_one_month(self):
        """Fails when docs/CHANGELOG.md holds entries of two months (the
        first entry of a new month was added without the move) or a month
        file was edited by hand. It reads the month from the file, never
        from the clock."""
        if not (ROOT / "docs" / "changelog").is_dir():
            self.skipTest("docs/CHANGELOG.md is not split yet")
        self.assertEqual(
            split.run(ROOT, check=True), [],
            "docs/CHANGELOG.md holds entries of more than one month (or a month file was edited "
            "by hand): run `uv run python tools/changelog_split.py` and commit what it writes")

if __name__ == "__main__":
    unittest.main()
