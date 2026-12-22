"""Build a Frame for detector and watch-list tests."""
from core.frames import Frame


def make_frame(img, ts=100.0, on_mine=True, gray=None, before=None):
    ts = float(ts)
    return Frame(img, gray, bool(on_mine), ts - 0.1 if before is None else float(before), ts)


def isolate_temp(test, prefix="test-temp-"):
    """Point config.settings.TEMP_DIR at a scratch directory for one test."""
    import tempfile
    from pathlib import Path
    from unittest import mock
    import config.settings as settings
    tmp = tempfile.TemporaryDirectory(prefix=prefix)
    test.addCleanup(tmp.cleanup)
    patch = mock.patch.object(settings, "TEMP_DIR", Path(tmp.name))
    patch.start()
    test.addCleanup(patch.stop)
    return Path(tmp.name)
