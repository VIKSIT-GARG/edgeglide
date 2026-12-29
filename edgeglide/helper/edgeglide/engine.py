"""Turns touch frames into edge gestures. No I/O, so it is fully testable.

Coordinates run 0..1 from the top left. A finger that lands alone on an active
zone is *withheld* from the pointer until its first movement shows what it is.

`Engine.frame` and `Engine.tick` return a list of events:
  ("begin", zone, half)          a slide started
  ("slide", offset)              travel so far; 1.0 = a full 0-100% change
  ("end",)                       the slide finished
  ("tap", zone, half, gesture)   gesture is tap, double_tap or hold
  ("replay", x, y)               nothing bound: hand this tap back to the system
"""
from collections import namedtuple
from dataclasses import dataclass
from math import hypot

from .config import CORNERS, EDGES, GESTURES

Contact = namedtuple("Contact", "slot id x y palm")

PENDING, SLIDING, DONE = "pending", "sliding", "done"


def actions(cfg, zone, half):
    """The bindings of an edge half, or of a corner (which has no slide)."""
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


def zone_at(cfg, x, y, aspect):
    """(zone, half) under a point, or None. `aspect` is pad width / height."""
    size = cfg["corners"]["size"]
    for z in CORNERS:
        dy = y if z.startswith("top") else 1 - y
        dx = x if z.endswith("left") else 1 - x
        if cfg["corners"][z]["enabled"] and dx * aspect <= size and dy <= size and _active(cfg, z, "first"):
            return z, "first"
    best = None
    for z, dist in zip(EDGES, (x, 1 - x, y, 1 - y)):
        e, half = cfg["edges"][z], _half(cfg, z, x, y)
        if e["enabled"] and dist <= e["size"] and _active(cfg, z, half):
            if best is None or dist / e["size"] < best[0]:
                best = dist / e["size"], z, half
    return best and best[1:]


def _slide_target(cfg, zone, vertical, x, y):
    """The edge that a movement in this direction slides, if any."""
    for z in ("left", "right") if vertical else ("top", "bottom"):
        if z in zone.split("_"):
            half = _half(cfg, z, x, y)
            if cfg["edges"][z]["enabled"] and actions(cfg, z, half)["slide"]["type"] != "none":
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
                if g.phase == SLIDING:
                    out.append(("end",))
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
        return out

    def deadline(self, cfg):
        due = [self.waiting.until] if self.waiting else []
        g = self.gesture
        if g and g.phase == PENDING and has(cfg, g.zone, g.half, "hold"):
            due.append(g.start + cfg["feel"]["hold_ms"])
        return min(due, default=None)

    def reset(self):
        """Forget everything; a running slide is ended."""
        g, self.gesture, self.waiting = self.gesture, None, None
        return [("end",)] if g and g.phase == SLIDING else []

    def _move(self, g, c, cfg, aspect, out):
        if g.phase == PENDING:
            # In units of pad height, so both axes mean the same distance.
            dx, dy = (c.x - g.x) * aspect, c.y - g.y
            if hypot(dx, dy) < cfg["feel"]["threshold"]:
                return
            self._first_tap_stands(g, cfg, out)
            vertical = abs(dy) >= abs(dx)
            target = _slide_target(cfg, g.zone, vertical, g.x, g.y)
            if target is None:
                self.gesture = None      # ordinary pointer movement
                return
            s = actions(cfg, *target)["slide"]
            g.phase, g.vertical, g.x, g.y = SLIDING, vertical, c.x, c.y
            g.scale = s["sensitivity"] / cfg["feel"]["travel"] * (-1 if s["reverse"] else 1)
            out.append(("begin", *target))
        elif g.phase == SLIDING:
            offset = (g.y - c.y if g.vertical else c.x - g.x) * g.scale
            if offset != g.last:
                g.last = offset
                out.append(("slide", offset))

    def _lift(self, g, now, cfg, out):
        if g.phase == SLIDING:
            out.append(("end",))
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
