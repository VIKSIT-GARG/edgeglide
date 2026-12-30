import random
import unittest

from evdev import ecodes as e

from edgeglide import config
from edgeglide.pad import FINGERS, ID, X, Y, Proxy

W, H = 1200, 800


class Kernel:
    """Decodes the twin's output the way the kernel and libinput would, and
    fails on anything a real touchpad could never send."""
    def __init__(self):
        self.slot, self.slots, self.keys, self.frames, self.xy = 0, {}, set(), 0, {}

    def __call__(self, events):
        assert events[-1] == (e.EV_SYN, e.SYN_REPORT, 0) and len(events) > 1
        for t, c, v in events[:-1]:
            if (t, c) == (e.EV_ABS, e.ABS_MT_SLOT):
                assert 0 <= v < 5
                self.slot = v
            elif (t, c) == (e.EV_ABS, ID):
                if v < 0:
                    assert self.slot in self.slots, "lifted a finger that was not down"
                    del self.slots[self.slot]
                else:
                    self.slots[self.slot] = {}
            elif t == e.EV_ABS and c >= e.ABS_MT_SLOT:
                self.slots[self.slot][c] = v      # KeyError = axis without a finger
            elif t == e.EV_ABS:
                self.xy[c] = v
            elif t == e.EV_KEY:
                assert (c in self.keys) != bool(v), "repeated key state"
                (self.keys.add if v else self.keys.discard)(c)
        self.frames += 1
        n = len(self.slots)
        assert (e.BTN_TOUCH in self.keys) == (n > 0)
        assert self.keys & set(FINGERS.values()) == ({FINGERS[n]} if n else set())
        assert all(X in s and Y in s for s in self.slots.values())
        if n:
            assert (self.xy[e.ABS_X], self.xy[e.ABS_Y]) in [(s[X], s[Y]) for s in self.slots.values()]


class PadTest(unittest.TestCase):
    def setUp(self):
        self.use("slidesense")

    def use(self, preset, resync=None):
        self.k, self.events, self.now, self.cur, self.id = Kernel(), [], 0, 0, 0
        self.p = Proxy((0, W), (0, H), 5, W / H, config.preset(preset), self.k, self.events.append, resync=resync)

    def send(self, *evs, dt=8):
        self.now += dt
        for ev in evs:
            self.p.feed(*ev, self.now)
        self.p.feed(e.EV_SYN, e.SYN_REPORT, 0, self.now)

    def down(self, slot, x, y):
        self.id += 1
        self.send((e.EV_ABS, e.ABS_MT_SLOT, slot), (e.EV_ABS, ID, self.id), (e.EV_ABS, X, x), (e.EV_ABS, Y, y), (e.EV_KEY, e.BTN_TOUCH, 1))

    def move(self, slot, x, y):
        self.send((e.EV_ABS, e.ABS_MT_SLOT, slot), (e.EV_ABS, X, x), (e.EV_ABS, Y, y))

    def up(self, slot):
        self.send((e.EV_ABS, e.ABS_MT_SLOT, slot), (e.EV_ABS, ID, -1))

    def test_ordinary_touch_passes_through(self):
        self.down(0, 600, 400)
        self.move(0, 610, 420)
        self.assertEqual(self.k.slots, {0: {X: 610, Y: 420}})
        self.up(0)
        self.assertEqual((self.k.slots, self.k.keys), ({}, set()))

    def test_slide_never_reaches_the_pointer(self):
        self.down(0, 1190, 600)
        for y in range(590, 200, -10):
            self.move(0, 1190, y)
        self.up(0)
        self.assertEqual(self.k.frames, 0)
        self.assertEqual((self.events[0], self.events[-1]), (("begin", "right", "first"), ("end",)))

    def test_released_touch_starts_where_the_finger_is_now(self):
        self.down(0, 1190, 400)
        self.assertEqual(self.k.frames, 0)
        self.move(0, 1100, 400)
        self.assertEqual(self.k.slots, {0: {X: 1100, Y: 400}})

    def test_two_finger_scroll_from_the_edge(self):
        self.down(0, 1190, 400)
        self.down(1, 1000, 400)
        self.assertEqual(len(self.k.slots), 2)
        self.assertIn(e.BTN_TOOL_DOUBLETAP, self.k.keys)
        self.up(0)
        self.assertIn(e.BTN_TOOL_FINGER, self.k.keys)
        self.up(1)
        self.assertEqual(self.events, [])

    def test_physical_click_on_an_edge(self):
        self.down(0, 1190, 780)
        self.send((e.EV_KEY, e.BTN_LEFT, 1))
        self.assertEqual((self.k.slots, e.BTN_LEFT in self.k.keys), ({0: {X: 1190, Y: 780}}, True))
        self.send((e.EV_KEY, e.BTN_LEFT, 0))
        self.up(0)
        self.assertEqual(self.k.keys, set())

    def test_unassigned_edge_tap_becomes_a_click(self):
        self.down(0, 10, 400)
        self.up(0)
        self.assertEqual((self.k.frames, self.k.slots, self.k.keys), (2, {}, set()))

    def test_dropped_events_recover_from_the_kernel(self):
        self.use("slidesense", resync=lambda: (1, {1: {ID: 9, X: 1190, Y: 300}, 0: {ID: -1, X: 0, Y: 0}}, set()))
        self.down(0, 1190, 600)
        self.move(0, 1190, 500)
        self.p.feed(e.EV_SYN, e.SYN_DROPPED, 0, self.now)
        self.send((e.EV_ABS, X, 5))
        self.assertEqual(self.events[-1], ("end",))
        self.assertEqual(self.k.slots, {1: {X: 1190, Y: 300}})     # known finger, not a new gesture

    def test_close_lifts_everything(self):
        self.down(0, 600, 400)
        self.send((e.EV_KEY, e.BTN_LEFT, 1))
        self.p.close()
        self.assertEqual((self.k.slots, self.k.keys), ({}, set()))

    def test_timestamps_are_forwarded_only_with_real_changes(self):
        self.send((e.EV_MSC, e.MSC_TIMESTAMP, 5))
        self.assertEqual(self.k.frames, 0)

    def test_random_input_stays_consistent(self):
        """Thousands of random fingers, clicks, reloads and drops."""
        for seed in range(60):
            rnd = random.Random(seed)
            self.use(rnd.choice(config.PRESETS))
            c = self.p.cfg
            for z in config.CORNERS:
                c["corners"][z] = config.corner(double_tap=config.tap("mute"), hold=config.tap("lock"))
            if rnd.random() < 0.5:
                c["edges"]["top"] = config.edge(0.1, config.bindings("seek", tap=config.tap("next")))
            c["strip"].update(enabled=rnd.random() < 0.5, edge=rnd.choice(config.STRIP_EDGES))
            fingers, button = {}, False
            spot = lambda: (rnd.choice((rnd.randint(0, W), 5, W - 5)), rnd.choice((rnd.randint(0, H), 5, H - 5)))
            for _ in range(400):
                slot, roll = rnd.randrange(5), rnd.random()
                if roll < 0.02:
                    self.p.configure(self.p.cfg)
                elif roll < 0.06:
                    button = not button
                    self.send((e.EV_KEY, e.BTN_LEFT, int(button)))
                elif slot not in fingers and len(fingers) < rnd.choice((1, 1, 1, 3, 5)):
                    fingers[slot] = spot()
                    self.down(slot, *fingers[slot])
                elif slot in fingers and roll < 0.3:
                    del fingers[slot]
                    self.up(slot)
                elif slot in fingers:
                    x, y = fingers[slot]
                    fingers[slot] = min(max(x + rnd.randint(-40, 40), 0), W), min(max(y + rnd.randint(-40, 40), 0), H)
                    self.move(slot, *fingers[slot])
                self.now += rnd.choice((0, 0, 200))
                self.p.tick(self.now)
                hidden = self.p.engine.withheld
                shown = {s: (v[X], v[Y]) for s, v in self.k.slots.items()}
                self.assertEqual(shown, {s: p for s, p in fingers.items() if not hidden or s != hidden[0]})
                self.assertFalse(hidden and (len(fingers) > 1 or button), "hid a finger during a scroll or click")
                self.assertEqual(e.BTN_LEFT in self.k.keys, button)
            for slot in list(fingers):
                self.up(slot)
            if button:
                self.send((e.EV_KEY, e.BTN_LEFT, 0))
            self.assertEqual((self.k.slots, self.k.keys), ({}, set()))
            depth, strip = 0, False
            for ev in self.events:                                   # slides are always paired
                depth += {"begin": 1, "end": -1}.get(ev[0], 0)
                self.assertIn(depth, (0, 1))
                self.assertFalse(ev[0] == "slide" and not depth)
                strip = ev[0] == "strip" or strip and ev[0] not in ("press", "strip_end")
                self.assertFalse(strip and ev[0] in ("begin", "tap", "replay"), "left the strip open")
            self.assertFalse(strip, "left the strip open")
