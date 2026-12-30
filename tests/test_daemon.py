"""The real service loop, with fake devices on real file descriptors."""
import contextlib
import io
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from unittest import mock

from evdev import AbsInfo, DeviceInfo, InputEvent, ecodes as e

from edgeglide import __main__ as cli, actions, config, daemon, devices
from edgeglide.pad import ID, X, Y
from tests.test_pad import Kernel


def unix_sockets():
    try:
        socket.socket(socket.AF_UNIX).close()
        return True
    except OSError:                 # some build sandboxes forbid them
        return False


def tcp_socket(port=[]):
    if not port:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port.append(s.getsockname()[1])
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    return s, ("127.0.0.1", port[0])


class FakePad:
    path, name = "/dev/input/event99", "Fake Touchpad"
    info = DeviceInfo(0x18, 1, 2, 3)

    def __init__(self):
        self.r, self.w = os.pipe()
        os.set_blocking(self.r, False)
        self.grabbed = self.closed = self.gone = False

    def fileno(self): return self.r
    def grab(self): self.grabbed = True
    def ungrab(self): self.grabbed = False

    def close(self):
        if not self.closed:
            self.closed = True
            os.close(self.r)

    def absinfo(self, code):
        return {X: AbsInfo(0, 0, 1200, 0, 0, 10), Y: AbsInfo(0, 0, 800, 0, 0, 10), e.ABS_MT_SLOT: AbsInfo(0, 0, 4, 0, 0, 0)}[code]

    def read(self):
        if self.gone:
            raise OSError(19, "No such device")
        data = os.read(self.r, 1200)
        return (InputEvent(0, 0, *struct.unpack("=HHi", data[i:i + 8])) for i in range(0, len(data), 8))

    def send(self, *evs):
        os.write(self.w, b"".join(struct.pack("=HHi", *ev) for ev in [*evs, (e.EV_SYN, e.SYN_REPORT, 0)]))


class FakeTwin:
    def __init__(self):
        self.kernel, self.frame, self.closed = Kernel(), [], False

    def write(self, *ev):
        self.frame.append(ev)
        if ev[0] == e.EV_SYN:
            self.kernel(self.frame)
            self.frame = []

    def close(self): self.closed = True


class DaemonTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pads, self.twins, self.done, self.touched = [], [], [], False

        def find(_):
            self.pads.append(FakePad())
            return self.pads[-1]

        def twin(_):
            self.twins.append(FakeTwin())
            return self.twins[-1]

        class Keyboards:
            held = staticmethod(set)
            refresh = staticmethod(lambda: None)

        def fake_run(argv):
            self.done.append(argv)
            return "Volume: 0.40" if "get-volume" in argv else ""

        self.notes = []
        patches = [mock.patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name, XDG_CONFIG_HOME=tmp.name),
                   mock.patch.object(daemon, "notify", self.notes.append),
                   mock.patch.multiple(devices, find_touchpad=find, make_twin=twin, Keyboards=Keyboards,
                                       touched=lambda _: self.touched, read_state=lambda _: (0, {}, set())),
                   mock.patch.object(actions, "run", fake_run), mock.patch.object(actions.osd, "show", lambda *a: fake_run(["noctalia", "msg", *a])), mock.patch.object(daemon.signal, "signal"),
                   mock.patch.object(daemon.time, "sleep"), contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO())]
        if not unix_sockets():
            patches.append(mock.patch.object(daemon, "open_socket", tcp_socket))
        for p in patches:
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def start(self):
        self.d = daemon.Daemon()
        once, self.stop, self.crash = self.d._once, False, None

        def step():
            if self.crash:
                raise self.crash
            if self.stop:
                raise SystemExit
            once()
        self.d._once = step

        def body():
            with contextlib.suppress(SystemExit, ZeroDivisionError):
                self.d.run()
        self.t = threading.Thread(target=body)
        self.t.start()
        self.addCleanup(self.finish)

    def finish(self):
        self.stop = True
        with contextlib.suppress(OSError):
            daemon.request("ping", 1)
        self.t.join(6)
        self.assertFalse(self.t.is_alive())

    def until(self, test):
        end = time.monotonic() + 3
        while not test():
            self.assertLess(time.monotonic(), end, "timed out")
            threading.Event().wait(0.005)

    def status(self):
        try:
            return json.loads((daemon.runtime() / "status.json").read_text())
        except FileNotFoundError:
            return {"state": ""}

    def running(self):
        self.until(lambda: self.status()["state"] == "running")

    def test_slide_changes_volume_and_pointer_stays_still(self):
        self.start(); self.running()
        self.assertEqual(self.notes[0], "READY=1")
        pad = self.pads[-1]
        self.assertTrue(pad.grabbed)
        pad.send((3, ID, 1), (3, X, 1190), (3, Y, 700))
        for y in range(690, 400, -10):
            pad.send((3, Y, y))
        pad.send((3, ID, -1))
        self.until(lambda: any("set-volume" in a for a in self.done))
        self.until(lambda: self.status()["text"].endswith("%"))
        self.assertEqual((self.status()["zone"], self.twins[-1].kernel.frames), ("right", 0))
        pad.send((3, ID, 2), (3, X, 500), (3, Y, 400))
        self.until(lambda: self.twins[-1].kernel.slots)

    def test_off_releases_the_touchpad_and_on_takes_it_again(self):
        self.start(); self.running()
        self.assertEqual(cli.main(["off"]), 0)
        self.assertEqual(self.status()["state"], "off")
        self.assertTrue(self.pads[-1].closed and not self.pads[-1].grabbed and self.twins[-1].closed)
        self.assertEqual(cli.main(["toggle"]), 0)
        self.running()
        self.assertEqual(len(self.pads), 2)

    def test_bad_settings_are_refused_and_the_old_ones_kept(self):
        self.start(); self.running()
        bad = daemon.runtime() / "bad.json"
        bad.write_text('{"edges": 3}')
        self.assertEqual(cli.main(["apply", str(bad)]), 1)
        self.assertFalse(config.path().exists())
        config.path().parent.mkdir(parents=True, exist_ok=True)
        config.path().write_text("{oops")
        self.assertTrue(daemon.request("reload").startswith("error"))
        self.assertEqual(self.d.cfg, config.preset("slidesense"))

    def test_unplugged_touchpad_is_picked_up_again(self):
        self.start(); self.running()
        self.pads[0].gone = True
        self.pads[0].send()
        self.until(lambda: len(self.pads) == 2 and self.status()["state"] == "running")

    def test_waits_for_fingers_to_lift(self):
        self.touched = True
        self.start()
        self.until(lambda: self.status()["state"] == "waiting")
        self.assertFalse(any(p.grabbed for p in self.pads))
        self.touched = False
        self.running()

    def test_crash_lets_go_of_everything(self):
        self.start(); self.running()
        self.pads[0].send((3, ID, 2), (3, X, 500), (3, Y, 400))
        self.until(lambda: self.twins[0].kernel.slots)
        self.crash = ZeroDivisionError()
        self.pads[0].send((3, X, 510))
        self.t.join(6)
        self.assertTrue(self.pads[0].closed and self.twins[0].closed)
        self.assertEqual(self.twins[0].kernel.slots, {})
        self.assertFalse((daemon.runtime() / "control.sock").exists())

    def test_only_one_copy_runs(self):
        self.start(); self.running()
        with self.assertRaises(SystemExit):
            daemon.Daemon()

    def test_profiles_and_presets(self):
        self.assertEqual(cli.main(["preset", "niri"]), 0)       # works with the service stopped
        self.assertEqual(cli.main(["profile", "save", "Work"]), 0)
        self.assertEqual(cli.main(["preset", "blank"]), 0)
        self.assertEqual(cli.main(["profile", "load", "Work"]), 0)
        self.assertEqual(config.load(), config.preset("niri"))
        self.assertEqual(cli.main(["profile", "load", "Nope"]), 1)
        self.assertEqual(cli.main(["profile", "delete", "Work"]), 0)
        self.assertEqual(config.profiles(), [])
