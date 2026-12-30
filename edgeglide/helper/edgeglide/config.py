"""Settings: defaults, validation, presets and profiles.

A config is a plain nested dict. Its shape is defined once, by the defaults
below; `parse` fills gaps, rejects unknown keys and clamps numbers.
"""
import copy
import json
import math
import os
import re
from pathlib import Path

from . import keys

SLIDES = ("none", "volume", "mic", "brightness", "keyboard_backlight", "player_volume", "seek", "track",
          "workspace", "column", "scroll", "zoom", "keys", "command")
TAPS = ("none", "mute", "mic_mute", "play_pause", "next", "previous", "overview", "launcher", "control_center",
        "screenshot", "lock", "dnd", "night_light", "caffeine", "theme", "power_profile", "keyboard_backlight",
        "keys", "command", "niri", "noctalia")
EDGES = ("left", "right", "top", "bottom")
CORNERS = ("top_left", "top_right", "bottom_left", "bottom_right")
GESTURES = ("tap", "double_tap", "hold")

FEEL = {
    "travel": 0.75,            # fraction of the pad that covers a full 0-100% change
    "steps": 50,               # steps in 0-100%
    "fine_multiplier": 4,      # how much slower and finer while fine_modifier is held
    "fine_modifier": "shift+alt",
    "require_modifier": "",    # must be held before any edge responds; empty = none
    "threshold": 0.015,        # movement (fraction of pad height) that turns a touch into a slide
    "tap_ms": 220, "double_tap_ms": 300, "hold_ms": 500,
    "palm_rejection": True,
    "ignore_while_typing": True,
    "osd": True,
}


def slide(kind="none", **over):
    s = {"type": kind, "sensitivity": 1.0, "reverse": False, "min": 0, "max": 100, "step": 0.08, "up": "", "down": ""}
    if kind == "brightness":
        s["min"] = 2           # never slide the screen to black
    if kind in ("workspace", "column"):
        s["step"] = 0.18
    return s | over


def tap(kind="none", value=""):
    return {"type": kind, "value": value}


def bindings(kind="none", **taps):
    return {"slide": slide(kind)} | {g: taps.get(g, tap()) for g in GESTURES}


def edge(size=0.10, first=None, second=None, enabled=None):
    return {"enabled": first is not None if enabled is None else enabled, "size": size, "split": second is not None,
            "first": first or bindings(), "second": second or bindings()}


def corner(**taps):
    return {"enabled": bool(taps)} | {g: taps.get(g, tap()) for g in GESTURES}


def button(kind="none", value="", label="", icon=""):
    """One button of the strip. Without a label or icon it uses those of its action."""
    return {"type": kind, "value": value, "label": label, "icon": icon}


def _strip():
    """Covers one edge while enabled; that edge's own settings stay as they are."""
    return {"enabled": False, "edge": "top", "size": 0.14,
            "buttons": [button(k) for k in ("overview", "screenshot", "control_center", "play_pause", "mute")]}


def _config(edges=None, corners=None):
    return {
        "enabled": True, "device": "auto", "backlight": "auto",
        "edges": {e: (edges or {}).get(e, edge()) for e in EDGES},
        "corners": {"size": 0.16} | {c: (corners or {}).get(c, corner()) for c in CORNERS},
        "strip": _strip(),
        "feel": dict(FEEL),
        "disabled_apps": [],   # app ids; a trailing * matches a prefix
    }


def _presets():
    mute = {"top_right": corner(double_tap=tap("mute"))}
    return {
        # The original macOS app's defaults, with narrower side bands.
        "slidesense": _config({"left": edge(0.10, bindings("brightness")), "right": edge(0.10, bindings("volume")),
                               "bottom": edge(0.12, bindings("track"))}, mute),
        "media": _config({"left": edge(0.10, bindings("player_volume")), "right": edge(0.10, bindings("volume")),
                          "top": edge(0.10, bindings("seek")),
                          "bottom": edge(0.12, bindings("track", double_tap=tap("play_pause")))}, mute),
        "niri": _config({"left": edge(0.10, bindings("workspace")),
                         "right": edge(0.10, bindings("volume"), bindings("brightness")),
                         "bottom": edge(0.12, bindings("column"))},
                        {"top_left": corner(double_tap=tap("overview")),
                         "top_right": corner(double_tap=tap("control_center"))}),
        "blank": _config(),
    }


STRIP_EDGES = ("top", "bottom")
BUTTONS = (2, 8)               # fewest and most buttons on the strip

PRESETS = tuple(_presets())


def preset(name):
    try:
        return _presets()[name]
    except KeyError:
        raise ValueError(f"unknown preset \"{name}\" (choose from {', '.join(PRESETS)})") from None


RANGES = {
    "size": (0.03, 0.35), "sensitivity": (0.1, 5), "min": (0, 90), "max": (5, 150), "step": (0.02, 0.5),
    "travel": (0.2, 1.5), "steps": (5, 100), "fine_multiplier": (1, 10), "threshold": (0.005, 0.1),
    "tap_ms": (80, 600), "double_tap_ms": (120, 800), "hold_ms": (250, 2000),
}


def _merge(default, given, where):
    """`given` laid over `default`, insisting on the same shape."""
    if isinstance(default, dict):
        if given == []:        # Luau writes an empty table as []
            given = {}
        if not isinstance(given, dict):
            raise ValueError(f"{where or 'config'} must be an object")
        if extra := set(given) - set(default):
            raise ValueError(f"unknown setting {where}{'.' if where else ''}{sorted(extra)[0]}")
        return {k: _merge(v, given[k], f"{where}.{k}".lstrip(".")) if k in given else copy.deepcopy(v)
                for k, v in default.items()}
    if where == "strip.buttons":
        if not isinstance(given, list) or not BUTTONS[0] <= len(given) <= BUTTONS[1]:
            raise ValueError(f"the strip takes {BUTTONS[0]} to {BUTTONS[1]} buttons")
        return [_merge(button(), b, f"strip.button {n}") for n, b in enumerate(given, 1)]
    if isinstance(default, list):
        items = [] if given == {} else given
        if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
            raise ValueError(f"{where} must be a list of text")
        return [i.strip() for i in items if i.strip()]
    if isinstance(default, bool) or isinstance(given, bool):
        if type(default) is not type(given):
            raise ValueError(f"{where} must be {'true or false' if isinstance(default, bool) else 'a ' + ('number' if isinstance(default, (int, float)) else 'text')}")
        return given
    if isinstance(default, (int, float)):
        if not isinstance(given, (int, float)) or not math.isfinite(given):
            raise ValueError(f"{where} must be a number")
        lo, hi = RANGES[where.rsplit(".", 1)[-1]]
        return min(max(given, lo), hi)
    if not isinstance(given, str):
        raise ValueError(f"{where} must be text")
    return given


def validate(raw):
    c = _merge(_config(), raw, "")
    for name in EDGES:
        for half in ("first", "second"):
            b = c["edges"][name][half]
            s = b["slide"]
            if s["type"] not in SLIDES:
                raise ValueError(f"{name} edge: unknown slide action \"{s['type']}\"")
            s["max"] = max(s["max"], s["min"] + 5)
            if s["type"] == "keys":
                for k in filter(None, (s["up"], s["down"])):
                    keys.parse_chord(k, f"{name} edge")
            _check_taps(b, f"{name} edge")
    for name in CORNERS:
        _check_taps(c["corners"][name], name.replace("_", " ") + " corner")
    if c["strip"]["edge"] not in STRIP_EDGES:
        raise ValueError("the strip can be on the top or bottom edge")
    for n, b in enumerate(c["strip"]["buttons"], 1):
        _check_tap(b, f"button {n}")
        b["label"] = b["label"].strip()[:24]
        if not re.fullmatch(r"[a-z0-9-]*", b["icon"]):
            raise ValueError(f"button {n}: unknown icon \"{b['icon']}\"")
    c["feel"]["steps"] = round(c["feel"]["steps"])
    keys.parse_modifiers(c["feel"]["fine_modifier"])
    keys.parse_modifiers(c["feel"]["require_modifier"])
    if c["device"] != "auto" and not c["device"].startswith("/dev/input/"):
        raise ValueError('device must be "auto" or a /dev/input path')
    if "/" in c["backlight"] or not c["backlight"]:
        raise ValueError('backlight must be "auto" or a device name')
    return c


def _check_taps(group, where):
    for g in GESTURES:
        _check_tap(group[g], where)


def _check_tap(t, where):
    if t["type"] not in TAPS:
        raise ValueError(f"{where}: unknown tap action \"{t['type']}\"")
    if t["type"] == "keys" and t["value"]:
        keys.parse_chord(t["value"], where)


def parse(text):
    try:
        return validate(json.loads(text))
    except json.JSONDecodeError as e:
        raise ValueError(f"not valid JSON: {e}") from None


def app_blocked(cfg, app):
    return any(app.startswith(p[:-1]) if p.endswith("*") else app == p for p in cfg["disabled_apps"])


# --- files -----------------------------------------------------------------

def directory():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "edgeglide"


def path():
    return directory() / "config.json"


def load():
    try:
        return parse(path().read_text())
    except FileNotFoundError:
        return preset("slidesense")


def write(target, cfg):
    """Replace the file in one step, so a crash cannot leave half a config."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    os.replace(tmp, target)


def profile_path(name):
    if not name or len(name) > 40 or name[0] in ". -" or not all(ch.isalnum() or ch in " -_." for ch in name):
        raise ValueError("a profile name can use up to 40 letters, numbers, spaces, - and _")
    return directory() / "profiles" / f"{name}.json"


def profiles():
    return sorted(p.stem for p in (directory() / "profiles").glob("*.json"))
