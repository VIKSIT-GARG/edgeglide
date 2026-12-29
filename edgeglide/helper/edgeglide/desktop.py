"""Finding the running desktop session, what is focused, and whether it is locked."""
import json
import os
import socket
import subprocess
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


def _logind(*args):
    r = subprocess.run(["loginctl", *args, "--value"], capture_output=True, text=True, timeout=2, stdin=subprocess.DEVNULL)
    return r.stdout.strip() if r.returncode == 0 else ""


def locked():
    """Whether the screen is locked. Counts as locked when logind cannot say."""
    try:
        session = _logind("show-user", str(os.getuid()), "-p", "Display")
        return not session or _logind("show-session", session, "-p", "LockedHint") != "no"
    except (OSError, subprocess.SubprocessError):
        return True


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
