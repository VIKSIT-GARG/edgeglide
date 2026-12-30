import unittest

from edgeglide import config, engine
from edgeglide.engine import Contact, Engine

ASPECT = 1.5


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.use("slidesense")

    def use(self, preset):
        self.e, self.c, self.id, self.now = Engine(), config.preset(preset), 0, 1000

    def f(self, *pts, dt=8, palm=False, button=False, blocked=False):
        self.now += dt
        return self.e.frame(self.now, [Contact(*p, palm) for p in pts], button, self.c, ASPECT, lambda: blocked)

    def drag(self, a, b, n=50):
        self.id += 1
        out = []
        for i in range(n + 1):
            t = i / n
            out += self.f((0, self.id, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        return out + self.f()

    def tap(self, x, y):
        self.id += 1
        return self.f((0, self.id, x, y), dt=50) + self.f(dt=60)

    @staticmethod
    def last(events):
        return [e[1] for e in events if e[0] == "slide"][-1]

    # Behaviour carried over from SlideSense's own tests.
    def test_right_edge_up_raises(self):
        v = self.drag((0.97, 0.8), (0.97, 0.2))
        self.assertEqual((v[0], v[-1]), (("begin", "right", "first"), ("end",)))
        self.assertAlmostEqual(self.last(v), 0.58 / 0.75, delta=0.03)

    def test_left_edge_is_its_own_zone(self):
        self.assertEqual(self.drag((0.03, 0.2), (0.03, 0.8))[0], ("begin", "left", "first"))

    def test_middle_is_left_alone(self):
        self.assertEqual(self.f((0, 1, 0.5, 0.5)), [])
        self.assertEqual(self.f((0, 1, 0.98, 0.5)), [])     # wandering onto an edge
        self.assertIsNone(self.e.withheld)

    def test_second_finger_cancels_for_good(self):
        self.f((0, 1, 0.98, 0.5)); self.f((0, 1, 0.98, 0.4))
        self.assertEqual(self.f((0, 1, 0.98, 0.35), (1, 2, 0.6, 0.4)), [("end",)])
        self.assertIsNone(self.e.withheld)
        self.assertEqual(self.f((0, 1, 0.98, 0.2)), [])

    def test_corner_double_tap(self):
        self.assertEqual(self.tap(0.98, 0.03), [])
        self.assertEqual(self.tap(0.98, 0.03), [("tap", "top_right", "first", "double_tap")])
        self.assertEqual(self.tap(0.98, 0.03), [])          # a third tap starts over

    def test_single_corner_tap_is_still_a_click(self):
        self.tap(0.98, 0.03)
        self.assertEqual(self.e.tick(self.e.deadline(self.c), self.c), [("replay", 0.98, 0.03)])

    def test_corner_drag_slides_the_edge(self):
        self.assertEqual(self.drag((0.98, 0.05), (0.98, 0.5))[0], ("begin", "right", "first"))

    def test_bottom_is_horizontal_and_reversible(self):
        self.assertLess(self.last(self.drag((0.7, 0.97), (0.3, 0.97))), 0)
        self.c["edges"]["bottom"]["first"]["slide"]["reverse"] = True
        self.assertGreater(self.last(self.drag((0.7, 0.97), (0.3, 0.97))), 0)

    # Behaviour that is new here.
    def test_inward_movement_goes_back_to_the_pointer(self):
        self.f((0, 1, 0.98, 0.5))
        self.assertEqual(self.e.withheld, (0, 1))
        self.assertEqual(self.f((0, 1, 0.90, 0.5)), [])
        self.assertIsNone(self.e.withheld)
        self.assertEqual(self.f((0, 1, 0.90, 0.2)), [])

    def test_returning_to_the_start_gives_zero(self):
        for y in (0.5, 0.45, 0.0):
            self.f((0, 1, 0.03, y))
        self.assertEqual(self.f((0, 1, 0.03, 0.45)), [("slide", 0.0)])

    def test_click_palm_and_block_are_not_gestures(self):
        self.f((0, 1, 0.98, 0.5)); self.f((0, 1, 0.98, 0.5), button=True)
        self.assertIsNone(self.e.withheld)
        self.f(); self.f((0, 2, 0.98, 0.5), palm=True)
        self.assertIsNone(self.e.withheld)
        self.f(); self.f((0, 3, 0.98, 0.5), blocked=True)
        self.assertIsNone(self.e.withheld)

    def test_unbound_edge_tap_is_replayed_at_once(self):
        self.assertEqual(self.tap(0.02, 0.5), [("replay", 0.02, 0.5)])

    def test_tap_waits_only_when_double_tap_is_bound(self):
        b = self.c["edges"]["left"]["first"]
        b["tap"] = config.tap("play_pause")
        one = [("tap", "left", "first", "tap")]
        self.assertEqual(self.tap(0.02, 0.5), one)
        b["double_tap"] = config.tap("mute")
        self.assertEqual(self.tap(0.02, 0.5), [])
        self.assertEqual(self.e.tick(self.now + 400, self.c), one)

    def test_tap_then_slide_keeps_both(self):
        self.c["corners"]["top_right"]["tap"] = config.tap("overview")
        self.tap(0.98, 0.03)
        v = self.drag((0.98, 0.03), (0.98, 0.5))
        self.assertEqual(v[:2], [("tap", "top_right", "first", "tap"), ("begin", "right", "first")])

    def test_hold_fires_once_and_swallows_the_touch(self):
        self.c["corners"]["top_left"] = config.corner(hold=config.tap("lock"))
        self.f((0, 1, 0.02, 0.02))
        self.now = self.e.deadline(self.c)
        self.assertEqual(self.e.tick(self.now, self.c), [("tap", "top_left", "first", "hold")])
        self.assertIsNone(self.e.deadline(self.c))
        self.assertEqual(self.f((0, 1, 0.02, 0.4)), [])
        self.assertIsNotNone(self.e.withheld)
        self.assertEqual(self.f(), [])

    def test_split_edge_keeps_the_half_it_started_in(self):
        self.use("niri")
        begins = [e for e in self.drag((0.98, 0.9), (0.98, 0.2)) if e[0] == "begin"]
        self.assertEqual(begins, [("begin", "right", "second")])

    def test_unassigned_edge_does_nothing(self):
        self.use("blank")
        self.c["edges"]["left"]["enabled"] = True
        self.assertEqual(self.drag((0.02, 0.9), (0.02, 0.1)), [])

    def test_reset_ends_a_slide(self):
        self.f((0, 1, 0.98, 0.5)); self.f((0, 1, 0.98, 0.4))
        self.assertEqual((self.e.reset(), self.e.reset()), ([("end",)], []))


class StripTest(EngineTest):
    """The button strip. Inherits the tests above: with a strip on top, every
    other edge and corner must still behave exactly the same."""
    def use(self, preset):
        super().use(preset)
        self.c["strip"]["enabled"] = True

    def at(self, n, y=0.05):
        lo, hi = engine.strip_span(self.c, ASPECT)
        return lo + (hi - lo) * (n + 0.5) / len(self.c["strip"]["buttons"]), y

    def test_slide_highlights_and_lifting_presses(self):
        v = self.drag(self.at(0), self.at(3))
        self.assertEqual(v, [("strip", 0), ("strip", 1), ("strip", 2), ("strip", 3), ("press", 3)])

    def test_tap_presses_the_button_under_it(self):
        self.assertEqual(self.tap(*self.at(2)), [("press", 2)])

    def test_resting_shows_the_strip_first(self):
        self.f((0, 1, *self.at(1)))
        self.assertEqual(self.e.tick(self.e.deadline(self.c), self.c), [("strip", 1)])
        self.assertIsNone(self.e.deadline(self.c))
        self.assertIsNotNone(self.e.withheld)
        self.assertEqual(self.f(), [("press", 1)])

    def test_leaving_the_strip_cancels_and_returning_does_not(self):
        x = self.at(2)[0]
        self.f((0, 1, *self.at(1))); self.f((0, 1, x, 0.05))
        self.assertEqual(self.f((0, 1, x, 0.5)), [("strip", -1)])
        self.assertEqual(self.f(), [("strip_end",)])
        self.f((0, 2, *self.at(1))); self.f((0, 2, x, 0.05)); self.f((0, 2, x, 0.5))
        self.assertEqual(self.f((0, 2, x, 0.05)), [("strip", 2)])
        self.assertEqual(self.f(), [("press", 2)])

    def test_moving_inward_is_the_pointer(self):
        self.assertEqual(self.drag(self.at(2), (self.at(2)[0], 0.6)), [])
        self.assertIsNone(self.e.withheld)

    def test_scroll_click_palm_and_typing_never_press(self):
        for i, kw in enumerate(({"second": True}, {"button": True}, {"palm": True}), 1):
            second = kw.pop("second", False)
            self.f((0, i, *self.at(1))); self.f((0, i, *self.at(2)))
            more = [(1, i + 50, 0.5, 0.5)] if second else []
            self.assertEqual(self.f((0, i, *self.at(2)), *more, **kw), [("strip_end",)])
            self.assertIsNone(self.e.withheld)
            self.assertEqual(self.f(), [])
        self.assertEqual(self.f((0, 9, *self.at(1)), blocked=True) + self.f(), [])

    def test_a_finger_on_the_line_does_not_flicker(self):
        a, b = self.at(1)[0], self.at(2)[0]
        line, w = (a + b) / 2, b - a
        self.f((0, 1, *self.at(0))); self.f((0, 1, a, 0.05))
        out = []
        for d in (0.05, -0.05) * 5:
            out += self.f((0, 1, line + d * w, 0.05))
        self.assertEqual(out, [])
        self.assertEqual(self.f((0, 1, line + 0.2 * w, 0.05)), [("strip", 2)])

    def test_covers_the_edge_it_sits_on(self):
        self.c["edges"]["top"] = config.edge(0.1, config.bindings("seek"))
        self.assertEqual({e[0] for e in self.drag(self.at(0), self.at(4))}, {"strip", "press"})
        self.c["strip"]["enabled"] = False
        self.assertIn(("begin", "top", "first"), self.drag((0.3, 0.05), (0.7, 0.05)))

    def test_sideways_from_a_corner_enters_the_strip(self):
        v = self.drag((0.98, 0.05), self.at(3))
        self.assertEqual((v[0], v[-1]), (("strip", 4), ("press", 3)))

    def test_bottom_strip(self):
        self.c["strip"]["edge"] = "bottom"
        self.assertEqual(self.tap(*self.at(0, 0.97)), [("press", 0)])
        self.assertEqual(self.tap(*self.at(0, 0.03)), [])

    def test_reset_closes_it(self):
        self.f((0, 1, *self.at(1))); self.f((0, 1, *self.at(2)))
        self.assertEqual((self.e.reset(), self.e.reset()), ([("strip_end",)], []))
