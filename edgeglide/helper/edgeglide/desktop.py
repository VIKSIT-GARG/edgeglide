"""Finding the running desktop session, and asking niri what is focused."""
import json
import os
import socket
from pathlib import Path


def runtime_dir():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def _newest(pattern):
    found = [p for p in runtime_dir().glob(pattern) if p.is_socket()]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


def environment():
    """The environment for commands. A service can outlive a login, so the
    addresses it inherited may be stale; replace any that no longer exist."""
    env = dict(os.environ)
    if not os.path.exists(env.get("NIRI_SOCKET", "")):
        env.pop("NIRI_SOCKET", None)
        if sock := _newest("niri.*.sock"):
            env["NIRI_SOCKET"] = str(sock)
    if not (runtime_dir() / env.get("WAYLAND_DISPLAY", "missing")).exists():
        env.pop("WAYLAND_DISPLAY", None)
        if sock := _newest("wayland-[0-9]*"):
            env["WAYLAND_DISPLAY"] = sock.name
    return env


def focused_app():
    """App id of the focused window, or "" if there is none or niri is not running."""
    path = environment().get("NIRI_SOCKET")
    if not path:
        return ""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(0.05)
            s.connect(path)
            s.sendall(b'"FocusedWindow"\n')
            window = json.loads(s.makefile().readline())["Ok"]["FocusedWindow"]
        return (window or {}).get("app_id") or ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""
