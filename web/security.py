"""LAN access and exact browser origins; forwarded headers are untrusted."""
import os
import ipaddress
from urllib.parse import urlsplit
from flask import request, jsonify


def _get_client_ip() -> str:
    return (request.remote_addr or "").strip()


# Tailscale addresses (owner 2026-12-04: the dashboard from the phone over
# the tailnet). Python counts 100.64.0.0/10 (CGNAT) as neither private nor
# global, so it is listed explicitly; only tailnet members get these.
TAILNET_NETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def _is_private_or_local_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        if getattr(ip, "ipv4_mapped", None) is not None:
            ip = ip.ipv4_mapped
        if any(ip in net for net in TAILNET_NETS if net.version == ip.version):
            return True
        return bool(ip.is_loopback or ip.is_link_local or ip.is_private) and not (ip.is_unspecified or ip.is_multicast)
    except ValueError:
        return False


def _origin_tuple(url):
    try:
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            return None
        return (parsed.scheme, parsed.hostname.lower(),
                parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80))
    except (ValueError, TypeError):
        return None


def _trusted_origins():
    """OBELISKBOT_TRUSTED_ORIGINS: comma-separated exact origins of a reverse
    proxy in front of the dashboard (owner 2026-12-06: https://obelisk.wedrifid.dev,
    Caddy on ceres, tailnet-only). The proxy terminates TLS, so the server sees
    plain http and its own Host check cannot match the browser's https origin.
    The peer-IP restriction still applies to the proxy's address."""
    raw = os.environ.get("OBELISKBOT_TRUSTED_ORIGINS", "")
    return {t for t in (_origin_tuple(o.strip()) for o in raw.split(",") if o.strip()) if t is not None}


def socketio_origin_allowed(origin, environ):
    """Engine.IO callback, also used by HTTP and Socket.IO event checks.

    LAN clients open the server's URL; their own IPs are not origins.
    Missing Origin is allowed for local scripts, subject to IP restrictions.
    """
    if environ.get("HTTP_SEC_FETCH_SITE") == "cross-site":
        return False
    if origin is None:
        return True
    expected = _origin_tuple(f"{environ.get('wsgi.url_scheme', 'http')}://{environ.get('HTTP_HOST', '')}")
    actual = _origin_tuple(origin)
    if actual is None:
        return False
    if actual in _trusted_origins():
        return True
    return expected is not None and actual == expected


def _is_same_origin() -> bool:
    if not socketio_origin_allowed(request.headers.get("Origin"), request.environ):
        return False
    if "Origin" not in request.headers:
        referer = request.headers.get("Referer")
        if referer:
            try:
                parsed = urlsplit(referer)
                origin = f"{parsed.scheme}://{parsed.netloc}"
            except ValueError:
                return False
            if not socketio_origin_allowed(origin, request.environ):
                return False
        # Refuse originless HTML form mutations. JSON scripts remain usable.
        if request.method not in ("GET", "HEAD", "OPTIONS") and not request.is_json:
            return False
    return True


def _public_access_enabled() -> bool:
    return os.environ.get("OBELISKBOT_ALLOW_PUBLIC", "").strip() in ("1", "true", "True", "yes", "YES")


def enforce_dashboard_access_policy():
    p = request.path or ""
    protect = p.startswith("/api/") or p.startswith("/socket.io")
    if not protect:
        return None
    if not _is_same_origin():
        return jsonify({"ok": False, "error": "forbidden (origin)"}), 403
    if _public_access_enabled():
        return None
    client_ip = _get_client_ip()
    if not _is_private_or_local_ip(client_ip):
        return jsonify({"ok": False, "error": "forbidden (ip)"}), 403
    return None


def peer_may_read_state() -> bool:
    """May this client be given bot state? The dashboard page embeds the state,
    and only /api/ and /socket.io pass through enforce_dashboard_access_policy.
    The peer-IP restriction applies; the cross-site origin rule does not, because
    opening the dashboard from a link on another site is a top-level navigation
    and must still arrive at a working dashboard. An allowed peer therefore gets
    the state however it navigated here; a peer outside the rule gets the bare
    shell, which then loads its state over the socket (or shows Offline)."""
    try:
        return _public_access_enabled() or _is_private_or_local_ip(_get_client_ip())
    except Exception:
        return False


def check_socketio_access() -> bool:
    try:
        if (not _public_access_enabled()) and (not _is_private_or_local_ip(_get_client_ip())):
            return False
        if not _is_same_origin():
            return False
    except Exception:
        return False
    return True
