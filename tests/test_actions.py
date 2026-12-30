import contextlib
import io
import subprocess
import threading
import time
import unittest
from unittest import mock

from edgeglide import actions, config, desktop


class Machine:
    """Stands in for wpctl, brightnessctl and friends."""
    def __init__(self):
        self.volume, self.muted, self.light, self.light_max, self.log = 0.43, False, 35, 100, []

    def __call__(self, argv):
        self.log.append(argv)
        if argv[:2] == ["wpctl", "get-volume"]:
            return f"Volume: {self.volume}{' [MUTED]' if self.muted else ''}\n"
        if argv[:2] == ["wpctl", "set-volume"]:
            self.volume = float(argv[3])
        if argv[:2] == ["wpctl", "set-mute"]:
            self.muted = {"0": False, "1": True}.get(argv[3], not self.muted)
        if argv[0] == "brightnessctl":
            if argv[-1] == "info":
                return f"x,backlight,{self.light},{self.light}%,{self.light_max}\n"
            self.light = round(int(argv[-1][:-1]) * self.light_max / 100)
        return ""

    def count(self, *words):
        return sum(all(w in a for w in words) for a in self.log)


class LockTest(unittest.TestCase):
    def state(self, *answers, code=0):
        results = [subprocess.CompletedProcess([], code, a + "\n", "") for a in answers]
        with mock.patch.object(desktop.subprocess, "run", side_effect=results):
            return desktop.locked()

    def test_only_a_clear_no_counts_as_unlocked(self):
        self.assertFalse(self.state("2", "no"))
        self.assertFalse(self.state("2 5", "no\n\nno"))
        self.assertTrue(self.state("2 5", "no\n\nyes"))
        self.assertTrue(self.state("2 5", "no"))
        self.assertTrue(self.state("2", ""))
        self.assertTrue(self.state(""))
        self.assertTrue(self.state("2", "no", code=1))
        with mock.patch.object(desktop.subprocess, "run", side_effect=FileNotFoundError):
            self.assertTrue(desktop.locked())


class NoctaliaTest(unittest.TestCase):
    MSG = ["noctalia", "msg", "volume-osd", "40"]

    def test_speaks_to_the_socket_like_the_real_client(self):
        with mock.patch.object(desktop.socket, "socket") as sock, mock.patch.object(desktop, "environment", lambda: {"WAYLAND_DISPLAY": "wayland-7"}):
            s = sock.return_value.__enter__.return_value
            s.makefile.return_value.read.return_value = "ok\n"
            self.assertEqual(actions.run(self.MSG), "ok\n")
        self.assertTrue(s.connect.call_args.args[0].endswith("/noctalia-wayland-7.sock"))
        s.sendall.assert_called_once_with(b"volume-osd 40")
        s.shutdown.assert_called_once()

    def test_falls_back_only_when_nothing_was_sent(self):
        done = subprocess.CompletedProcess([], 0, "client", "")
        with mock.patch.object(actions.subprocess, "run", return_value=done) as client, mock.patch.object(desktop, "ask_noctalia") as ask:
            ask.side_effect = FileNotFoundError
            self.assertEqual(actions.run(self.MSG), "client")
            client.reset_mock()
            for problem in (TimeoutError(), ConnectionResetError()):
                ask.side_effect = problem
                self.assertRaises(actions.ActionError, actions.run, self.MSG)
            ask.side_effect, ask.return_value = None, "error: no player\n"
            self.assertRaisesRegex(actions.ActionError, "no player", actions.run, self.MSG)
            client.assert_not_called()
            ask.reset_mock()
            actions.run(["noctalia", "msg", "notify", "two words"])     # quoting is the client's job
            ask.assert_not_called()

    def test_slow_display_never_delays_and_ends_on_the_latest(self):
        shown, gate = [], threading.Event()

        def slow(argv):
            gate.wait(5)
            shown.append(argv[-1])
        with mock.patch.object(actions, "run", slow):
            osd, start = actions.Osd(), time.monotonic()
            for n in range(50):
                osd.show("volume-osd", str(n))
            self.assertLess(time.monotonic() - start, 0.5)
            gate.set()
            while shown[-1:] != ["49"] and time.monotonic() - start < 5:
                time.sleep(0.005)
        self.assertEqual(shown[-1], "49")
        self.assertLessEqual(len(shown), 2)


class ActionsTest(unittest.TestCase):
    def setUp(self):
        self.m, self.held, self.reports, self.inj = Machine(), set(), [], mock.Mock()
        self.cfg = config.preset("slidesense")
        p = mock.patch.object(actions, "run", self.m)
        p.start(); self.addCleanup(p.stop)
        self.cfg["feel"]["steps"] = 20                  # round numbers for the sums below
        p = mock.patch.object(actions.osd, "show", lambda *a: self.m(["noctalia", "msg", *a]))
        p.start(); self.addCleanup(p.stop)
        self.locked = False
        p = mock.patch.object(desktop, "locked", lambda: self.locked)
        p.start(); self.addCleanup(p.stop)
        self.r = actions.Runner(self.cfg, lambda: self.held, self.inj, lambda **kw: self.reports.append(kw))

    def slide(self, zone, *offsets, half="first"):
        self.r.handle(("begin", zone, half))
        for o in offsets:
            self.r.handle(("slide", o))
        self.r.handle(("end",))

    def opts(self, zone):
        return self.cfg["edges"][zone]["first"]["slide"]

    def test_locked_screen_only_allows_media_keys(self):
        self.locked = True
        self.slide("right", 0.1, 0.2)
        self.assertAlmostEqual(self.m.volume, 0.65)
        self.m.log.clear()
        tap = self.cfg["corners"]["top_right"]["double_tap"]
        with mock.patch.object(actions, "spawn") as spawn:
            for kind in config.TAPS:
                tap.update(type=kind, value="x")
                self.r.handle(("tap", "top_right", "first", "double_tap"))
            for kind in ("mic", "workspace", "column", "scroll", "zoom", "keys", "command"):
                self.opts("right").update(type=kind, up="x", down="x")
                self.slide("right", 0.3, 0.6)
        spawn.assert_not_called()
        self.assertEqual(self.inj.mock_calls, [])
        used = {tuple(a) for a in self.m.log if "osd" not in a[2]}
        allowed = {tuple(actions.TAP_COMMANDS[k]) for k in actions.WHEN_LOCKED & set(actions.TAP_COMMANDS)}
        self.assertEqual(used, allowed)

    def test_volume_moves_from_the_live_level_in_steps(self):
        self.slide("right", 0.1, 0.2)
        self.assertAlmostEqual(self.m.volume, 0.65)
        self.assertEqual(self.m.count("volume-osd"), 2)

    def test_small_move_down_never_jumps_up(self):
        self.slide("right", -0.001)
        self.assertEqual(self.m.volume, 0.43)
        self.slide("right", -0.01, -0.03, -0.06)
        self.assertLess(self.m.volume, 0.43)

    def test_limits_and_instant_turnaround(self):
        self.slide("right", 5.0)
        self.assertEqual(self.m.volume, 1.0)
        self.slide("right", 5.0, 4.9)             # overshoot leaves no dead zone
        self.assertAlmostEqual(self.m.volume, 0.9)
        self.opts("right")["max"] = 150
        self.slide("right", 5.0)
        self.assertEqual(self.m.volume, 1.5)

    def test_volume_above_the_limit_is_not_pulled_down_by_sliding_up(self):
        self.m.volume = 1.3
        self.slide("right", 0.1)
        self.assertEqual(self.m.volume, 1.3)

    def test_sliding_unmutes(self):
        self.m.muted = True
        self.slide("right", 0.2)
        self.assertFalse(self.m.muted)

    def test_brightness_floor(self):
        self.slide("left", -5.0)
        self.assertEqual(self.m.light, 2)

    def test_keyboard_light_uses_its_own_levels(self):
        self.m.light, self.m.light_max = 0, 2
        self.opts("left").update(type="keyboard_backlight", min=0)
        self.slide("left", 0.1, 0.3)
        self.assertEqual(self.m.light, 1)
        self.slide("left", 0.6)
        self.assertEqual(self.m.light, 2)

    def test_fine_control_is_slower_and_finer(self):
        self.held = {42, 56}
        self.m.volume = 0.40
        self.slide("right", 0.06)
        self.assertAlmostEqual(self.m.volume, 0.4125)

    def test_osd_can_be_off(self):
        self.cfg["feel"]["osd"] = False
        self.slide("right", 0.3)
        self.assertEqual(self.m.count("volume-osd"), 0)

    def test_track_swipe_fires_once_and_left_is_next(self):
        self.slide("bottom", -0.2, -0.5, -1.0)
        self.assertEqual((self.m.count("media", "next"), self.m.count("media", "previous")), (1, 0))

    def test_steps_go_both_ways(self):
        self.opts("left").update(type="workspace", step=0.2)
        self.slide("left", 0.6, 0.0)              # 0.45 of the pad up, then back
        self.assertEqual((self.m.count("focus-workspace-up"), self.m.count("focus-workspace-down")), (2, 2))

    def test_wheel_and_zoom(self):
        self.opts("left").update(type="scroll")
        self.slide("left", 0.5, 1.0)
        self.assertEqual(sum(c.args[0] for c in self.inj.wheel.call_args_list), 0.75 * 15 * 120)
        self.opts("left").update(type="zoom")
        self.slide("left", 0.1)
        self.assertEqual(self.inj.key.call_args_list, [mock.call(29, 1), mock.call(29, 0)])

    def test_every_action_type_runs(self):
        with mock.patch.object(actions, "spawn") as spawn:
            for t in config.TAPS:
                self.r.do(t, "ctrl+t" if t == "keys" else "x")
            spawn.assert_called_once_with("x")
            for s in config.SLIDES[1:]:
                self.opts("left").update(type=s, up="ctrl+t", down="ctrl+w")
                if s != "player_volume":          # reads a number the fake does not provide
                    self.slide("left", 0.5)
        self.assertEqual([r["error"] for r in self.reports if r.get("error")], [])

    def strip(self, *events):
        shown = []
        with mock.patch.object(actions.strip_view, "show", lambda *a: shown.append(" ".join(a[3:]))), \
             mock.patch.object(actions.time, "sleep") as sleep:
            for ev in events:
                self.r.handle(ev)
        self.slept = sleep.called
        return shown

    def test_strip_shows_then_runs_what_was_pressed(self):
        self.cfg["strip"].update(enabled=True, buttons=[config.button("overview"), config.button("next", label="Skip")])
        self.assertEqual(self.strip(("strip", 0), ("strip", 1), ("strip", -1), ("strip", 1), ("press", 1)),
                         ["strip-show 1", "strip-show 2", "strip-show 0", "strip-show 2", "strip-run 2"])
        self.assertEqual((self.m.count("next"), self.m.count("toggle-overview")), (1, 0))
        self.assertEqual(self.reports, [{"zone": "top", "half": "first", "text": "Skip", "error": ""}])
        self.assertEqual(self.strip(("strip_end",)), ["strip-hide"])

    def test_strip_is_out_of_the_way_of_a_screenshot(self):
        self.cfg["strip"]["buttons"] = [config.button("screenshot"), config.button("command", "grim x.png")]
        self.assertEqual(self.strip(("press", 0)), ["strip-hide"])
        self.assertTrue(self.slept)
        with mock.patch.object(actions, "spawn"):
            self.assertEqual(self.strip(("press", 1)), ["strip-hide"])

    def test_strip_on_a_locked_screen(self):
        self.locked = True
        self.cfg["strip"]["buttons"] = [config.button("command", "x"), config.button("play_pause")]
        with mock.patch.object(actions, "spawn") as spawn:
            self.strip(("press", 0), ("press", 1))
        spawn.assert_not_called()
        self.assertEqual(self.m.count("media", "toggle"), 1)

    def test_a_button_that_is_gone_is_ignored(self):
        self.assertEqual(self.strip(("press", 7)), ["strip-hide"])
        self.assertEqual(self.m.log, [])

    def test_shortcut_buttons_need_the_virtual_keyboard(self):
        self.cfg["strip"]["buttons"][0] = config.button("keys", "ctrl+t")
        self.assertFalse(actions.needs_injector(self.cfg))
        self.cfg["strip"]["enabled"] = True
        self.assertTrue(actions.needs_injector(self.cfg))

    def test_failure_is_reported_and_survived(self):
        with mock.patch.object(actions, "run", side_effect=actions.ActionError("no audio")), contextlib.redirect_stderr(io.StringIO()):
            self.slide("right", 0.5)
        self.assertEqual(self.reports, [{"error": "no audio"}])
        self.slide("right", 0.5)
        self.assertGreater(self.m.volume, 0.8)

    def test_backlog_collapses_to_the_latest_position(self):
        for ev in [("begin", "right", "first"), ("slide", 0.1), ("slide", 0.2), ("slide", 0.3), ("end",), ("slide", 9), None]:
            self.r.post(ev)
        got = []
        while (ev := self.r._next()) is not None:
            got.append(ev)
        self.assertEqual(got, [("begin", "right", "first"), ("slide", 0.3), ("end",), ("slide", 9)])
