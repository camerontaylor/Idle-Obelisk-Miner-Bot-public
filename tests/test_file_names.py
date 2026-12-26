"""Every tracked path can be checked out on Windows (CI and the installers run
there). A name such as com1.png is a device name: git stops the whole checkout
with "invalid path", and nothing on macOS or Linux shows it."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_RESERVED = re.compile(r"(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])", re.IGNORECASE)


def windows_problem(path):
    """Why Windows cannot store this repository path, or None."""
    for part in path.split("/"):
        if _RESERVED.fullmatch(part.split(".")[0].rstrip(" ")):
            return f"{part}: reserved device name"
        if re.search(r'[<>:"\\|?*\x00-\x1f]', part):
            return f"{part}: character not allowed"
        if part.endswith((" ", ".")):
            return f"{part}: ends with a space or a dot"
    return None


class TestFileNames(unittest.TestCase):
    def test_tracked_paths_work_on_windows(self):
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
        paths = [p for p in out.decode("utf-8").split("\0") if p]
        self.assertGreater(len(paths), 100)
        self.assertEqual([p for p in paths if windows_problem(p)], [])

    def test_rule(self):
        for bad in ("images/cards/com1.png", "a/NUL", "aux.tar.gz", "COM¹", "a/lpt³.txt", "lpt9/x.py", "a/b:c.txt", "a/b.", "a /b"):
            self.assertIsNotNone(windows_problem(bad), bad)
        for good in ("images/cards/card_com1.png", "core/common.py", "com10.png", "docs/console.md", ".github/x.yml"):
            self.assertIsNone(windows_problem(good), good)


if __name__ == "__main__":
    unittest.main()
