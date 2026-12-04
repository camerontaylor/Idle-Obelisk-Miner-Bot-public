"""Incident viewer endpoints (experiment): read-only access to temp/incidents.

Everything is confined to <TEMP_DIR>/incidents. Bundle and frame names are
validated by regex before any path is built, symlinks are refused at every
level, and the resolved path must stay inside the real incidents directory.
All requests pass through the application's access policy (web/security).
"""
import json
import os
import re
import stat
import zipfile

from flask import Blueprint, Response, jsonify, send_file

from config import settings as s

incidents_bp = Blueprint("incidents_api", __name__)

BUNDLE_RE = re.compile(r"^\d{8}_\d{9}_[A-Za-z0-9_-]{1,100}$")
FRAME_RE = re.compile(r"^\d{4,6}_\d{9}_[A-Za-z0-9_-]{1,40}\.png$")
MAX_JSON_BYTES = 8 * 1024 * 1024        # per manifest/state/jsonl file read into memory
MAX_ROWS = 8000                         # jsonl rows returned per file
MAX_ZIP_BYTES = 256 * 1024 * 1024       # uncompressed bundle size streamed as a zip
LIST_LIMIT = 200


def incidents_root() -> str:
    return os.path.join(str(s.TEMP_DIR), "incidents")


def _real_root():
    root = incidents_root()
    if os.path.islink(root) or not os.path.isdir(root):
        return None
    return os.path.realpath(root)


def _inside(real_root: str, path: str) -> bool:
    real = os.path.realpath(path)
    return real == real_root or real.startswith(real_root + os.sep)


def _plain(path: str, want_dir: bool):
    """True for an existing non-symlink directory (or regular file)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) if want_dir else stat.S_ISREG(st.st_mode)


def bundle_path(name: str):
    """Absolute bundle directory for a validated name, or None."""
    if not isinstance(name, str) or not BUNDLE_RE.match(name):
        return None
    root = _real_root()
    if root is None:
        return None
    path = os.path.join(root, name)
    if not _plain(path, True) or not _inside(root, path):
        return None
    return path


def frame_path(bundle: str, frame: str):
    if not isinstance(frame, str) or not FRAME_RE.match(frame):
        return None
    base = bundle_path(bundle)
    if base is None:
        return None
    frames = os.path.join(base, "frames")
    path = os.path.join(frames, frame)
    root = _real_root()
    if not _plain(frames, True) or not _plain(path, False) or not _inside(root, path):
        return None
    return path


def _frames_visible() -> bool:
    try:
        import config.app_state as state
        return bool(getattr(state, "screenshot_visible", True))
    except Exception:
        return True


def _dir_stats(base: str):
    """(frame count, total bytes) counting regular files only, no symlinks."""
    frames = size = 0
    stack = [(base, False)]
    while stack:
        cur, is_frames = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if e.name == "frames" and cur == base:
                                stack.append((e.path, True))
                            continue
                        if e.is_file(follow_symlinks=False):
                            size += e.stat(follow_symlinks=False).st_size
                            if is_frames and FRAME_RE.match(e.name):
                                frames += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return frames, size


def _read_json(path: str, default):
    try:
        if not _plain(path, False) or os.path.getsize(path) > MAX_JSON_BYTES:
            return default
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _read_jsonl(path: str):
    rows = []
    try:
        if not _plain(path, False):
            return rows
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            data = fh.read(MAX_JSON_BYTES)
    except OSError:
        return rows
    for line in data.splitlines():
        if len(rows) >= MAX_ROWS:
            break
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _stamp_to_time(name: str) -> str:
    d, t = name.split("_", 2)[:2]
    return f"{d[:4]}-{d[4:6]}-{d[6:8]} {t[:2]}:{t[2:4]}:{t[4:6]}"


@incidents_bp.get("/api/incidents")
def list_incidents():
    root = _real_root()
    if root is None:
        return jsonify({"bundles": []})
    try:
        names = [n for n in os.listdir(root) if BUNDLE_RE.match(n)]
    except OSError:
        return jsonify({"error": "Cannot read incidents directory"}), 503
    out = []
    for name in sorted(names, reverse=True):
        path = os.path.join(root, name)
        if not _plain(path, True) or not _inside(root, path):
            continue
        frames, size = _dir_stats(path)
        parts = name.split("_", 3)
        out.append({"name": name, "time": _stamp_to_time(name),
                    "auto": len(parts) > 2 and parts[2] == "auto",
                    "reason": parts[3] if len(parts) > 3 else "",
                    "frames": frames, "bytes": size})
        if len(out) >= LIST_LIMIT:
            break
    return jsonify({"bundles": out})


@incidents_bp.get("/api/incidents/<name>")
def incident_detail(name):
    base = bundle_path(name)
    if base is None:
        return jsonify({"error": "Unknown incident"}), 404
    manifest = _read_json(os.path.join(base, "manifest.json"), {})
    if not isinstance(manifest, dict):
        manifest = {}
    frames = manifest.get("frames")
    clean = []
    for f in frames if isinstance(frames, list) else []:
        if not isinstance(f, dict):
            continue
        fname = os.path.basename(str(f.get("file", "")))
        if FRAME_RE.match(fname):
            clean.append({"name": fname, "ts": f.get("ts"), "slot": f.get("slot"),
                          "w": f.get("w"), "h": f.get("h")})
    manifest["frames"] = clean
    return jsonify({"name": name, "manifest": manifest,
                    "state": _read_json(os.path.join(base, "state.json"), {}),
                    "inputs": _read_jsonl(os.path.join(base, "inputs.jsonl")),
                    "log": _read_jsonl(os.path.join(base, "log.jsonl")),
                    "frames_visible": _frames_visible()})


@incidents_bp.get("/api/incidents/<name>/frames/<frame>")
def incident_frame(name, frame):
    if not _frames_visible():
        return jsonify({"error": "Screenshots are hidden"}), 403
    path = frame_path(name, frame)
    if path is None:
        return jsonify({"error": "Unknown frame"}), 404
    return send_file(path, mimetype="image/png", max_age=3600)


class _Sink:
    """Unseekable write buffer so zipfile streams with data descriptors."""

    def __init__(self):
        self.chunks = []
        self.pos = 0

    def write(self, data):
        self.chunks.append(bytes(data))
        self.pos += len(data)
        return len(data)

    def tell(self):
        return self.pos

    def flush(self):
        pass

    def take(self):
        out, self.chunks = b"".join(self.chunks), []
        return out


def _zip_members(base: str, with_frames: bool):
    """[(abs path, arcname, size)] of regular files in the bundle."""
    members = []
    for sub in ("", "frames"):
        if sub == "frames" and not with_frames:
            continue
        folder = os.path.join(base, sub) if sub else base
        if sub and not _plain(folder, True):
            continue
        try:
            with os.scandir(folder) as it:
                for e in sorted(it, key=lambda x: x.name):
                    if e.is_file(follow_symlinks=False) and not e.is_symlink():
                        members.append((e.path, f"{sub}/{e.name}" if sub else e.name,
                                        e.stat(follow_symlinks=False).st_size))
        except OSError:
            continue
    return members


@incidents_bp.get("/api/incidents/<name>/zip")
def incident_zip(name):
    base = bundle_path(name)
    if base is None:
        return jsonify({"error": "Unknown incident"}), 404
    members = _zip_members(base, _frames_visible())
    if sum(m[2] for m in members) > MAX_ZIP_BYTES:
        return jsonify({"error": "Bundle too large to download"}), 413

    def generate():
        sink = _Sink()
        with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as zf:
            for path, arc, _size in members:
                try:
                    with open(path, "rb") as src, zf.open(arc, "w", force_zip64=True) as dst:
                        while True:
                            chunk = src.read(256 * 1024)
                            if not chunk:
                                break
                            dst.write(chunk)
                            part = sink.take()
                            if part:
                                yield part
                except OSError:
                    continue
                part = sink.take()
                if part:
                    yield part
        part = sink.take()
        if part:
            yield part

    resp = Response(generate(), mimetype="application/zip")
    resp.headers["Content-Disposition"] = f'attachment; filename="{name}.zip"'
    resp.headers["Cache-Control"] = "no-store"
    return resp
