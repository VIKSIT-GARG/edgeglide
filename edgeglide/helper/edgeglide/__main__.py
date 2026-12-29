"""Command line: run the service, change settings, find problems."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, actions, config


def reload():
    """Ask a running service to pick up new settings."""
    from .daemon import request
    try:
        reply = request("reload")
    except OSError:
        return "Saved. The service is not running."
    if reply != "ok":
        raise ValueError(reply.removeprefix("error: "))
    return "Saved and applied."


def save(cfg):
    config.write(config.path(), cfg)
    print(reload())


def unit(*args):
    r = subprocess.run(["systemctl", "--user", *args, "edgeglide.service"], capture_output=True, text=True)
    return r.stdout.strip()


def access():
    """What stands between us and the touchpad: "", "permission" or "no_touchpad"."""
    from . import devices
    try:
        devices.find_touchpad(config.load()["device"]).close()
        found = True
    except (OSError, ValueError):
        found = False
    if found and os.access("/dev/uinput", os.W_OK):
        return ""
    nodes = list(Path("/dev/input").glob("event*"))
    if not os.access("/dev/uinput", os.W_OK) or any(not os.access(n, os.R_OK) for n in nodes):
        return "permission"
    return "no_touchpad"


def info():
    """Everything the Noctalia panel needs, in one call."""
    try:
        cfg, error = config.load(), ""
    except (ValueError, OSError) as err:
        cfg, error = config.preset("slidesense"), str(err)
    lights = Path("/sys/class/backlight")
    return {"version": __version__, "config": cfg, "error": error, "profiles": config.profiles(), "access": access(), "keyboard": keyboard(),
            "backlights": sorted(p.name for p in lights.iterdir()) if lights.exists() else [],
            "active": unit("is-active") == "active", "enabled": unit("is-enabled") == "enabled"}


def keyboard():
    """Whether held keys can be seen; modifiers and the typing check need it."""
    from . import devices
    keyboards = devices.Keyboards()
    try:
        keyboards.refresh()
    except OSError:
        return False
    return bool(keyboards.open)


def doctor():
    import evdev
    from . import desktop, devices
    failed = False

    def check(name, test, fatal=True):
        nonlocal failed
        try:
            good, detail = True, test()
        except Exception as err:
            good, detail = False, str(err) or type(err).__name__
        failed |= fatal and not good
        print(f"{'ok  ' if good else 'FAIL' if fatal else 'note'}  {name}: {detail}")

    def pad():
        dev = devices.find_touchpad(config.load()["device"])
        return f"{dev.name} ({dev.path})"

    def virtual():
        evdev.UInput({evdev.ecodes.EV_KEY: [evdev.ecodes.KEY_A]}, name=f"{devices.NAME} check").close()
        return "can create devices"

    def tool(name):
        if not shutil.which(name):
            raise OSError("not installed, so its actions will not work")
        return "found"

    def desk():
        sock = desktop.environment().get("NIRI_SOCKET")
        if not sock:
            raise OSError("niri is not running, so workspace and app features will not work")
        return sock

    def lock():
        state = desktop.lock_state()
        if state == "unknown":
            raise OSError("loginctl cannot tell, so commands and shortcuts stay off")
        return state

    check("settings", lambda: config.load() and str(config.path()))
    check("touchpad", pad)
    check("virtual touchpad", virtual)
    for t in ("wpctl", "brightnessctl", "playerctl", "niri", "noctalia"):
        check(t, lambda t=t: tool(t), fatal=False)
    check("desktop", desk, fatal=False)
    check("screen lock", lock, fatal=False)
    print(f"      service: {unit('is-active') or 'unknown'}")
    return 1 if failed else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="edgeglide", description="Touchpad edge and corner controls")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")
    sub.add_parser("run", help="run the service in this terminal")
    sub.add_parser("info", help="print settings and state as JSON")
    sub.add_parser("doctor", help="check permissions and tools")
    sub.add_parser("reload", help="make the service re-read its settings")
    sub.add_parser("on", help="turn edges on")
    sub.add_parser("off", help="turn edges off and release the touchpad")
    sub.add_parser("toggle", help="switch between on and off")
    a = sub.add_parser("apply", help="check a settings file, then save and use it")
    a.add_argument("file")
    a = sub.add_parser("preset", help="start again from a preset")
    a.add_argument("name", choices=config.PRESETS)
    a = sub.add_parser("profile", help="save, load or delete named settings")
    a.add_argument("verb", choices=("save", "load", "delete", "list"))
    a.add_argument("name", nargs="?", default="")
    a = sub.add_parser("do", help="run one tap action now, to try it out")
    a.add_argument("type", choices=config.TAPS[1:])
    a.add_argument("value", nargs="?", default="")
    o = p.parse_args(argv)

    try:
        if o.cmd == "run":
            from .daemon import Daemon
            Daemon().run()
        elif o.cmd == "info":
            print(json.dumps(info()))
        elif o.cmd == "doctor":
            return doctor()
        elif o.cmd == "reload":
            print(reload())
        elif o.cmd in ("on", "off", "toggle"):
            cfg = config.load()
            cfg["enabled"] = not cfg["enabled"] if o.cmd == "toggle" else o.cmd == "on"
            save(cfg)
        elif o.cmd == "apply":
            save(config.parse(Path(o.file).read_text()))
        elif o.cmd == "preset":
            save(config.preset(o.name))
        elif o.cmd == "profile":
            if o.verb == "list":
                print("\n".join(config.profiles()))
                return 0
            path = config.profile_path(o.name)
            if o.verb == "save":
                config.write(path, config.load())
                print(f"Saved profile {o.name}.")
            elif o.verb == "load":
                save(config.parse(path.read_text()))
            else:
                path.unlink()
                print(f"Deleted profile {o.name}.")
        elif o.cmd == "do":
            injector = None
            if o.type == "keys":
                import time
                from .devices import Injector
                injector = Injector()
                time.sleep(0.5)             # let the compositor notice the new keyboard
            actions.Runner(config.load(), injector=injector).do(o.type, o.value)
    except FileNotFoundError as err:
        print(f"edgeglide: not found: {err.filename}", file=sys.stderr)
        return 1
    except (ValueError, OSError, actions.ActionError) as err:
        print(f"edgeglide: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
