"""Opening the real touchpad, its virtual twin, keyboards and the injector."""
import array
import fcntl
import os

import evdev
from evdev import ecodes as e

NAME = "EdgeGlide virtual"


def _open_all():
    for path in sorted(evdev.list_devices()):
        try:
            yield evdev.InputDevice(path)
        except OSError:
            continue


def is_touchpad(dev):
    axes = {code for code, _ in dev.capabilities().get(e.EV_ABS, [])}
    props = dev.input_props()
    return (not dev.name.startswith(NAME) and e.INPUT_PROP_POINTER in props and e.INPUT_PROP_DIRECT not in props
            and {e.ABS_MT_SLOT, e.ABS_MT_TRACKING_ID, e.ABS_MT_POSITION_X, e.ABS_MT_POSITION_Y} <= axes)


def find_touchpad(wanted="auto"):
    if wanted != "auto":
        dev = evdev.InputDevice(wanted)
        if not is_touchpad(dev):
            raise OSError(f"{wanted} ({dev.name}) is not a multitouch touchpad")
        return dev
    pick = None
    for dev in _open_all():
        if pick is None and is_touchpad(dev):
            pick = dev
        else:
            dev.close()
    if pick is None:
        raise OSError("no touchpad found, or no permission to use it")
    return pick


def make_twin(dev):
    """A virtual touchpad identical to the real one. Same bus, ids and
    resolution, so libinput keeps your speed, palm and typing settings."""
    caps = {t: codes for t, codes in dev.capabilities().items() if t not in (e.EV_SYN, e.EV_FF)}
    caps[e.EV_ABS] = [(code, info._replace(value=0)) for code, info in caps[e.EV_ABS]]
    i = dev.info
    return evdev.UInput(caps, name=f"{NAME} touchpad", vendor=i.vendor, product=i.product, version=i.version,
                        bustype=i.bustype, phys="edgeglide/touchpad", input_props=dev.input_props(), max_effects=0)


def geometry(dev):
    """(x range, y range, slot count, width / height)."""
    x, y = dev.absinfo(e.ABS_MT_POSITION_X), dev.absinfo(e.ABS_MT_POSITION_Y)
    w, h = (x.max - x.min) / (x.resolution or 1), (y.max - y.min) / (y.resolution or 1)
    return (x.min, x.max), (y.min, y.max), dev.absinfo(e.ABS_MT_SLOT).max + 1, w / h if h else 1.5


def read_state(dev):
    """Current (slot, slots, buttons), asked directly from the kernel."""
    slot = dev.absinfo(e.ABS_MT_SLOT)
    count, slots = slot.max + 1, {}
    axes = [c for c, _ in dev.capabilities()[e.EV_ABS] if e.ABS_MT_TOUCH_MAJOR <= c <= e.ABS_MT_TOOL_Y]
    for code in axes:
        buf = array.array("i", [code] + [0] * count)
        size = len(buf) * buf.itemsize
        fcntl.ioctl(dev.fd, 2 << 30 | size << 16 | ord("E") << 8 | 0x0A, buf, True)     # EVIOCGMTSLOTS
        for i in range(count):
            slots.setdefault(i, {})[code] = buf[i + 1]
    return slot.value, slots, {k for k in dev.active_keys() if e.BTN_MOUSE <= k <= e.BTN_TASK}


def touched(dev):
    return any(k == e.BTN_TOUCH or e.BTN_MOUSE <= k <= e.BTN_TASK for k in dev.active_keys())


class Injector:
    """Virtual keyboard and wheel for shortcuts, scrolling and zooming."""
    def __init__(self):
        rel = [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_HWHEEL, e.REL_WHEEL_HI_RES, e.REL_HWHEEL_HI_RES]
        self.ui = evdev.UInput({e.EV_KEY: [*range(1, 248), e.BTN_LEFT], e.EV_REL: rel}, name=f"{NAME} keys", phys="edgeglide/keys")
        self.rest = {False: 0, True: 0}

    def key(self, code, value):
        self.ui.write(e.EV_KEY, code, value)
        self.ui.syn()

    def chord(self, codes):
        for c in codes:
            self.key(c, 1)
        for c in reversed(codes):
            self.key(c, 0)

    def wheel(self, units, horizontal):
        self.ui.write(e.EV_REL, e.REL_HWHEEL_HI_RES if horizontal else e.REL_WHEEL_HI_RES, units)
        self.rest[horizontal] += units
        clicks = int(self.rest[horizontal] / 120)
        if clicks:
            self.rest[horizontal] -= clicks * 120
            self.ui.write(e.EV_REL, e.REL_HWHEEL if horizontal else e.REL_WHEEL, clicks)
        self.ui.syn()

    def close(self):
        self.ui.close()


class Keyboards:
    """Asks which keys are down, only at the moment it matters. Key events are
    never read, so nothing you type passes through this program."""
    def __init__(self):
        self.nodes, self.open = None, []

    def refresh(self):
        nodes = sorted(n for n in os.listdir("/dev/input") if n.startswith("event"))
        if nodes == self.nodes:
            return
        self.nodes, old, new = nodes, self.open, []
        for dev in _open_all():
            keys = dev.capabilities().get(e.EV_KEY, [])
            if e.KEY_A in keys and e.KEY_LEFTSHIFT in keys and not dev.name.startswith(NAME):
                new.append(dev)
            else:
                dev.close()
        self.open = new         # `old` is closed when the last reader lets go of it
        del old

    def held(self):
        out = set()
        for dev in self.open:
            try:
                out.update(dev.active_keys())
            except OSError:
                pass            # unplugged
        return out
