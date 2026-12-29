"""Shortcut names such as "ctrl+shift+t"."""
from evdev import ecodes as e

MODIFIERS = {
    "ctrl": (e.KEY_LEFTCTRL, e.KEY_RIGHTCTRL), "shift": (e.KEY_LEFTSHIFT, e.KEY_RIGHTSHIFT),
    "alt": (e.KEY_LEFTALT, e.KEY_RIGHTALT), "super": (e.KEY_LEFTMETA, e.KEY_RIGHTMETA),
}
ALIASES = {
    "control": "leftctrl", "ctrl": "leftctrl", "shift": "leftshift", "alt": "leftalt",
    "super": "leftmeta", "meta": "leftmeta", "win": "leftmeta", "mod": "leftmeta",
    "escape": "esc", "return": "enter", "print": "sysrq", "del": "delete", "ins": "insert", "pgup": "pageup", "pgdn": "pagedown",
    "-": "minus", "=": "equal", "plus": "equal", ",": "comma", ".": "dot", "period": "dot", "/": "slash", ";": "semicolon",
    "'": "apostrophe", "`": "grave", "[": "leftbrace", "]": "rightbrace", "\\": "backslash",
    "next": "nextsong", "previous": "previoussong",
}


def parse_chord(text, where=""):
    """Key codes in press order."""
    codes = []
    for part in text.split("+"):
        name = part.strip().lower()
        code = getattr(e, "KEY_" + ALIASES.get(name, name).upper(), None) if name else None
        if not isinstance(code, int):
            raise ValueError(f"{where + ': ' if where else ''}unknown key \"{name}\" in shortcut \"{text}\"")
        codes.append(code)
    if len(codes) > 6:
        raise ValueError(f"too many keys in shortcut \"{text}\"")
    return codes


def parse_modifiers(text):
    """Left/right key pairs that must all be held."""
    out = []
    for name in filter(None, (p.strip().lower() for p in text.split("+"))):
        if name not in MODIFIERS:
            raise ValueError(f"unknown modifier \"{name}\" (use ctrl, shift, alt or super)")
        out.append(MODIFIERS[name])
    return out


def satisfied(wanted, held):
    return all(held.intersection(pair) for pair in wanted)


def typing(held):
    """An ordinary key is down (modifiers alone do not count)."""
    mods = {k for pair in MODIFIERS.values() for k in pair}
    return any(k < e.BTN_MISC and k not in mods for k in held)
