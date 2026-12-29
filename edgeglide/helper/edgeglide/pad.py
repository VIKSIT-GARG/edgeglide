"""The touchpad proxy: raw kernel events in, a cleaned event stream out.

The physical pad is grabbed and a virtual twin stands in for it. Touches the
engine withholds are simply absent from the twin; everything else passes
through. No devices are opened here, so the whole path is testable.
"""
from evdev import ecodes as e

from .engine import Contact, Engine

MT_AXES = range(e.ABS_MT_TOUCH_MAJOR, e.ABS_MT_TOOL_Y + 1)
BUTTONS = range(e.BTN_MOUSE, e.BTN_TASK + 1)
FINGERS = {1: e.BTN_TOOL_FINGER, 2: e.BTN_TOOL_DOUBLETAP, 3: e.BTN_TOOL_TRIPLETAP, 4: e.BTN_TOOL_QUADTAP, 5: e.BTN_TOOL_QUINTTAP}
MT_TOOL_PALM = 2
X, Y, ID, TOOL = e.ABS_MT_POSITION_X, e.ABS_MT_POSITION_Y, e.ABS_MT_TRACKING_ID, e.ABS_MT_TOOL_TYPE


class Output:
    """Works out the events that move the twin to a wanted state."""

    def __init__(self, emit):
        self.emit = emit          # called with one list of (type, code, value) per frame
        self.slot = None
        self.touches = {}         # slot -> (source, own tracking id, axes)
        self.next_id = 0
        self.keys = set()
        self.xy = None

    def show(self, touches, buttons, timestamp=None):
        """`touches` maps slot -> (source, axes); `source` identifies one finger."""
        ev = []

        def put(slot, code, value):
            if slot != self.slot:
                ev.append((e.EV_ABS, e.ABS_MT_SLOT, slot))
                self.slot = slot
            ev.append((e.EV_ABS, code, value))

        for slot in [s for s in self.touches if s not in touches]:
            put(slot, ID, -1)
            del self.touches[slot]
        for slot, (source, axes) in touches.items():
            old = self.touches.get(slot)
            if old is None or old[0] != source:
                own, before = self.next_id, {}
                self.next_id = (own + 1) & 0xFFFF
                put(slot, ID, own)
            else:
                own, before = old[1], old[2]
            for code, value in axes.items():
                if before.get(code) != value:
                    put(slot, code, value)
            self.touches[slot] = source, own, dict(axes)

        keys = set(buttons)
        if self.touches:
            keys |= {e.BTN_TOUCH, FINGERS[min(len(self.touches), 5)]}
        ev += [(e.EV_KEY, k, 0) for k in sorted(self.keys - keys)]
        ev += [(e.EV_KEY, k, 1) for k in sorted(keys - self.keys)]
        self.keys = keys
        if self.touches:
            # The single-pointer axes follow the oldest finger, as the kernel does.
            axes = min(self.touches.values(), key=lambda t: (t[1] - self.next_id) & 0xFFFF)[2]
            if (xy := (axes.get(X, 0), axes.get(Y, 0))) != self.xy:
                ev += [(e.EV_ABS, e.ABS_X, xy[0]), (e.EV_ABS, e.ABS_Y, xy[1])]
                self.xy = xy
        if ev:
            if timestamp is not None:
                ev.append((e.EV_MSC, e.MSC_TIMESTAMP, timestamp))
            self.emit(ev + [(e.EV_SYN, e.SYN_REPORT, 0)])


class Proxy:
    def __init__(self, x_range, y_range, slots, aspect, cfg, emit, on_event, blocked=lambda: False, resync=None):
        self.x0, self.xs = x_range[0], max(x_range[1] - x_range[0], 1)
        self.y0, self.ys = y_range[0], max(y_range[1] - y_range[0], 1)
        self.spare_slot = slots - 1
        self.aspect, self.cfg = aspect, cfg
        self.on_event, self.blocked, self.resync = on_event, blocked, resync
        self.engine, self.out = Engine(), Output(emit)
        self.slot, self.slots, self.buttons = 0, {}, set()
        self.timestamp, self.dropped = None, False

    def feed(self, type_, code, value, now):
        if type_ == e.EV_SYN:
            if code == e.SYN_DROPPED:
                self.dropped = True
            elif code == e.SYN_REPORT:
                if self.dropped:
                    self.recover()
                self._frame(now)
        elif self.dropped:
            return                      # stale until the next report
        elif type_ == e.EV_ABS:
            if code == e.ABS_MT_SLOT:
                self.slot = value
            elif code in MT_AXES:
                self.slots.setdefault(self.slot, {})[code] = value
        elif type_ == e.EV_KEY and code in BUTTONS:
            (self.buttons.add if value else self.buttons.discard)(code)
        elif (type_, code) == (e.EV_MSC, e.MSC_TIMESTAMP):
            self.timestamp = value

    def _active(self):
        return {s: a for s, a in self.slots.items() if a.get(ID, -1) >= 0 and X in a and Y in a}

    def recover(self):
        """At start, or after the kernel dropped events: read the true state and start clean."""
        self.dropped = False
        if self.resync:
            self.slot, self.slots, self.buttons = self.resync()
        self._dispatch(self.engine.reset())
        self.engine.seen = {(s, a[ID]) for s, a in self._active().items()}

    def _frame(self, now):
        active = self._active()
        contacts = [Contact(s, a[ID], (a[X] - self.x0) / self.xs, (a[Y] - self.y0) / self.ys, a.get(TOOL) == MT_TOOL_PALM)
                    for s, a in active.items()]
        self._dispatch(self.engine.frame(now, contacts, bool(self.buttons), self.cfg, self.aspect, self.blocked))
        self._show(active)

    def _show(self, active):
        hidden = self.engine.withheld
        touches = {s: (a[ID], {k: v for k, v in a.items() if k != ID}) for s, a in active.items() if (s, a[ID]) != hidden}
        self.out.show(touches, self.buttons, self.timestamp)
        self.timestamp = None

    def _dispatch(self, events):
        for ev in events:
            if ev[0] == "replay":
                self._replay(ev[1], ev[2])
            else:
                self.on_event(ev)

    def _replay(self, x, y):
        """Give an unassigned tap back as a real one: finger down, finger up."""
        if self.out.touches or self.out.keys:
            return
        axes = {X: round(self.x0 + x * self.xs), Y: round(self.y0 + y * self.ys)}
        self.out.show({self.spare_slot: ("replay", axes)}, ())
        self.out.show({}, ())

    def tick(self, now):
        self._dispatch(self.engine.tick(now, self.cfg))

    def deadline(self):
        return self.engine.deadline(self.cfg)

    @property
    def idle(self):
        return not self._active() and not self.buttons

    def configure(self, cfg):
        self._dispatch(self.engine.reset())
        self.cfg = cfg
        self._show(self._active())      # a finger that was withheld is the pointer's again

    def close(self):
        """Lift every virtual finger and button."""
        self._dispatch(self.engine.reset())
        self.out.show({}, ())
