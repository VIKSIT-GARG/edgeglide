"""Turns touch frames into edge gestures. No I/O, so it is fully testable.

Coordinates run 0..1 from the top left. A finger that lands alone on an active
zone is *withheld* from the pointer until its first movement shows what it is.

`Engine.frame` and `Engine.tick` return a list of events:
  ("begin", zone, half)          a slide started
  ("slide", offset)              travel so far; 1.0 = a full 0-100% change
  ("end",)                       the slide finished
  ("tap", zone, half, gesture)   gesture is tap, double_tap or hold
  ("replay", x, y)               nothing bound: hand this tap back to the system
  ("strip", n)                   the finger is over button n of the strip; -1 = off it
  ("press", n)                   button n was chosen, by tapping it or lifting over it
  ("strip_end",)                 the strip was left without choosing
"""
from collections import namedtuple
from dataclasses import dataclass
from math import hypot

from .config import CORNERS, EDGES, GESTURES, bindings

Contact = namedtuple("Contact", "slot id x y palm")

PENDING, SLIDING, CHOOSING, DONE = "pending", "sliding", "choosing", "done"
STRIP_REST_MS = 180     # a finger resting on the strip this long brings it up
STRIP_LEAVE = 2.0       # how many strip widths into the pad still count as on it
STRIP_STICK = 0.12      # how far past a button's border, in buttons, before moving on
UNBOUND = bindings()


def actions(cfg, zone, half):
    """The bindings of an edge half, or of a corner (which has no slide)."""
    if zone == "strip":
        return UNBOUND
    if zone in cfg["edges"]:
        e = cfg["edges"][zone]
        return e["second" if half == "second" and e["split"] else "first"]
    return cfg["corners"][zone]


def has(cfg, zone, half, gesture):
    return actions(cfg, zone, half)[gesture]["type"] != "none"


def _active(cfg, zone, half):
    a = actions(cfg, zone, half)
    return any(a[g]["type"] != "none" for g in GESTURES) or a.get("slide", {"type": "none"})["type"] != "none"


def _half(cfg, zone, x, y):
    along = y if zone in ("left", "right") else x
    return "second" if cfg["edges"][zone]["split"] and along >= 0.5 else "first"


def _strip_on(cfg, edge):
    return cfg["strip"]["enabled"] and cfg["strip"]["edge"] == edge


def strip_span(cfg, aspect):
    """Where the strip starts and stops: between the corners or side edges in use."""
    ends = []
    for side in ("left", "right"):
        corner, e = f"{cfg['strip']['edge']}_{side}", cfg["edges"][side]
        if cfg["corners"][corner]["enabled"] and _active(cfg, corner, "first"):
            ends.append(cfg["corners"]["size"] / aspect)
        else:
            ends.append(e["size"] if e["enabled"] else 0.0)
    return ends[0], 1 - ends[1]


def _strip_depth(cfg, y):
    """Distance from the pad's rim, in strip widths."""
    return (y if cfg["strip"]["edge"] == "top" else 1 - y) / cfg["strip"]["size"]


def strip_button(cfg, x, y, aspect, current=-1):
    """The button under a point, favouring the current one at its borders; -1 = none."""
    if _strip_depth(cfg, y) > STRIP_LEAVE:
        return -1
    lo, hi = strip_span(cfg, aspect)
    count = len(cfg["strip"]["buttons"])
    at = (x - lo) / (hi - lo) * count
    if current >= 0 and -STRIP_STICK <= at - current <= 1 + STRIP_STICK:
        return current
    return min(max(int(at), 0), count - 1)


def zone_at(cfg, x, y, aspect):
    """(zone, half) under a point, or None. `aspect` is pad width / height."""
    size = cfg["corners"]["size"]
    for z in CORNERS:
        dy = y if z.startswith("top") else 1 - y
        dx = x if z.endswith("left") else 1 - x
        if cfg["corners"][z]["enabled"] and dx * aspect <= size and dy <= size and _active(cfg, z, "first"):
            return z, "first"
    if cfg["strip"]["enabled"] and _strip_depth(cfg, y) <= 1:
        lo, hi = strip_span(cfg, aspect)
        if lo <= x <= hi:
            return "strip", "first"
    best = None
    for z, dist in zip(EDGES, (x, 1 - x, y, 1 - y)):
        e, half = cfg["edges"][z], _half(cfg, z, x, y)
        if e["enabled"] and not _strip_on(cfg, z) and dist <= e["size"] and _active(cfg, z, half):
            if best is None or dist / e["size"] < best[0]:
                best = dist / e["size"], z, half
    return best and best[1:]


def _slide_target(cfg, zone, vertical, x, y):
    """The edge that a movement in this direction slides, if any."""
    for z in ("left", "right") if vertical else ("top", "bottom"):
        if z in zone.split("_"):
            half = _half(cfg, z, x, y)
            if cfg["edges"][z]["enabled"] and not _strip_on(cfg, z) and actions(cfg, z, half)["slide"]["type"] != "none":
                return z, half
    return None


@dataclass
class Gesture:
    slot: int
    id: int
    zone: str
    half: str
    x: float
    y: float
    start: int
    second_tap: bool
    phase: str = PENDING
    vertical: bool = True
    scale: float = 1.0
    last: float = 0.0
    button: int = -1


@dataclass
class WaitingTap:
    zone: str
    half: str
    x: float
    y: float
    until: int


class Engine:
    def __init__(self):
        self.gesture = None
        self.waiting = None
        self.seen = set()

    @property
    def withheld(self):
        """(slot, id) of the touch to hide from the pointer, or None."""
        return self.gesture and (self.gesture.slot, self.gesture.id)

    def frame(self, now, contacts, button, cfg, aspect, blocked=lambda: False):
        """`blocked` is only asked when a finger lands on an active zone."""
        out = self.tick(now, cfg)
        seen, self.seen = self.seen, {(c.slot, c.id) for c in contacts}
        feel = cfg["feel"]
        is_palm = lambda c: c.palm and feel["palm_rejection"]

        if g := self.gesture:
            c = next((c for c in contacts if (c.slot, c.id) == (g.slot, g.id)), None)
            if c is None:
                self.gesture = None
                self._lift(g, now, cfg, out)
            elif len(contacts) > 1 or button or is_palm(c):
                # A scroll, a click or a palm: the system gets the touch back.
                self.gesture = None
                out += self._stop(g)
                self._first_tap_stands(g, cfg, out)
            else:
                self._move(g, c, cfg, aspect, out)

        if self.gesture is None and len(contacts) == 1 and not button:
            c = contacts[0]
            if (c.slot, c.id) not in seen and not is_palm(c):
                hit = zone_at(cfg, c.x, c.y, aspect)
                if hit and blocked():
                    hit = None
                w = self.waiting
                second = bool(w and hit == (w.zone, w.half))
                if second:
                    self.waiting = None
                else:
                    self._flush(cfg, out)
                if hit:
                    self.gesture = Gesture(c.slot, c.id, *hit, c.x, c.y, now, second)
                    if hit[0] == "strip":
                        self.gesture.button = strip_button(cfg, c.x, c.y, aspect)
        return out

    def tick(self, now, cfg):
        """Whatever is due without new input: holds and lone taps."""
        out = []
        if self.waiting and now >= self.waiting.until:
            self._flush(cfg, out)
        g = self.gesture
        if g and g.phase == PENDING and has(cfg, g.zone, g.half, "hold") and now >= g.start + cfg["feel"]["hold_ms"]:
            g.phase = DONE
            out.append(("tap", g.zone, g.half, "hold"))
        if g and g.phase == PENDING and g.zone == "strip" and now >= g.start + STRIP_REST_MS:
            g.phase = CHOOSING
            out.append(("strip", g.button))
        return out

    def deadline(self, cfg):
        due = [self.waiting.until] if self.waiting else []
        g = self.gesture
        if g and g.phase == PENDING and has(cfg, g.zone, g.half, "hold"):
            due.append(g.start + cfg["feel"]["hold_ms"])
        if g and g.phase == PENDING and g.zone == "strip":
            due.append(g.start + STRIP_REST_MS)
        return min(due, default=None)

    def reset(self):
        """Forget everything; a running slide is ended."""
        g, self.gesture, self.waiting = self.gesture, None, None
        return self._stop(g) if g else []

    @staticmethod
    def _stop(g):
        """What closes a gesture that was cut short."""
        return [("end",)] if g.phase == SLIDING else [("strip_end",)] if g.phase == CHOOSING else []

    def _move(self, g, c, cfg, aspect, out):
        if g.phase == PENDING:
            # In units of pad height, so both axes mean the same distance.
            dx, dy = (c.x - g.x) * aspect, c.y - g.y
            if hypot(dx, dy) < cfg["feel"]["threshold"]:
                return
            self._first_tap_stands(g, cfg, out)
            vertical = abs(dy) >= abs(dx)
            if not vertical and (g.zone == "strip" or cfg["strip"]["enabled"] and cfg["strip"]["edge"] in g.zone.split("_")):
                g.phase, g.button = CHOOSING, strip_button(cfg, c.x, c.y, aspect, g.button)
                out.append(("strip", g.button))
                return
            target = _slide_target(cfg, g.zone, vertical, g.x, g.y)
            if target is None:
                self.gesture = None      # ordinary pointer movement
                return
            s = actions(cfg, *target)["slide"]
            g.phase, g.vertical, g.x, g.y = SLIDING, vertical, c.x, c.y
            g.scale = s["sensitivity"] / cfg["feel"]["travel"] * (-1 if s["reverse"] else 1)
            out.append(("begin", *target))
        elif g.phase == CHOOSING:
            button = strip_button(cfg, c.x, c.y, aspect, g.button)
            if button != g.button:
                g.button = button
                out.append(("strip", button))
        elif g.phase == SLIDING:
            offset = (g.y - c.y if g.vertical else c.x - g.x) * g.scale
            if offset != g.last:
                g.last = offset
                out.append(("slide", offset))

    def _lift(self, g, now, cfg, out):
        if g.phase == SLIDING:
            out.append(("end",))
        elif g.phase == CHOOSING or g.zone == "strip":
            out.append(("press", g.button) if g.button >= 0 else ("strip_end",))
        elif g.phase == PENDING:
            if now - g.start > cfg["feel"]["tap_ms"]:
                self._first_tap_stands(g, cfg, out)
            elif g.second_tap:
                out.append(("tap", g.zone, g.half, "double_tap"))
            else:
                self.waiting = WaitingTap(g.zone, g.half, g.x, g.y, now + cfg["feel"]["double_tap_ms"])
                if not has(cfg, g.zone, g.half, "double_tap"):
                    self._flush(cfg, out)

    @staticmethod
    def _first_tap_stands(g, cfg, out):
        """The second touch of a possible double tap became something else."""
        if g.second_tap and has(cfg, g.zone, g.half, "tap"):
            out.append(("tap", g.zone, g.half, "tap"))

    def _flush(self, cfg, out):
        w, self.waiting = self.waiting, None
        if w:
            out.append(("tap", w.zone, w.half, "tap") if has(cfg, w.zone, w.half, "tap") else ("replay", w.x, w.y))
