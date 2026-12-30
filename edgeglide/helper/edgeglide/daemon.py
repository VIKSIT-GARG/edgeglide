"""The background service."""
import json
import os
import selectors
import signal
import socket
import sys
import threading
import time

from . import __version__, actions, config, desktop, devices, keys
from .pad import Proxy


def runtime():
    return desktop.runtime_dir() / "edgeglide"


def open_socket():
    """(socket, address) for talking to the service."""
    return socket.socket(socket.AF_UNIX), str(runtime() / "control.sock")


def request(command, timeout=8):
    """Send a command to the running service. Raises OSError if there is none."""
    s, address = open_socket()
    with s:
        s.settimeout(timeout)
        s.connect(address)
        s.sendall(command.encode() + b"\n")
        return s.makefile().readline().strip()


def now_ms():
    return time.monotonic_ns() // 1_000_000


def notify(message):
    """Tell systemd we are ready or still alive."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if addr:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            try:
                s.connect("\0" + addr[1:] if addr[0] == "@" else addr)
                s.sendall(message.encode())
            except OSError:
                pass


class Status:
    """A small file in memory that the Noctalia plugin reads."""
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.data = {"version": __version__, "state": "starting", "message": "", "device": "",
                     "zone": "", "half": "", "text": "", "error": "", "count": 0}

    def set(self, **kw):
        with self.lock:
            if "text" in kw or "error" in kw and kw["error"]:
                self.data["count"] += 1
            elif all(self.data.get(k) == v for k, v in kw.items()):
                return
            self.data |= kw
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data))
            os.replace(tmp, self.path)


class Daemon:
    def __init__(self):
        runtime().mkdir(mode=0o700, parents=True, exist_ok=True)
        self.status = Status(runtime() / "status.json")
        self.cfg, problem = self._load()
        self.keyboards = devices.Keyboards()
        self.injector = None
        self.runner = actions.Runner(self.cfg, self.keyboards.held, None, self.status.set)
        self.sel = selectors.DefaultSelector()
        self.dev = self.twin = self.proxy = None
        self.retry = 0
        self.sock_path = runtime() / "control.sock"
        self.sock = self._listen()
        self.sel.register(self.sock, selectors.EVENT_READ)
        self.status.set(error=problem)

    @staticmethod
    def _load():
        try:
            return config.load(), ""
        except (ValueError, OSError) as err:
            print(f"edgeglide: {config.path()}: {err}; using defaults", file=sys.stderr, flush=True)
            return config.preset("slidesense"), f"Settings file ignored: {err}"

    def _listen(self):
        try:
            request("ping", 1)
        except OSError:
            self.sock_path.unlink(missing_ok=True)
        else:
            raise SystemExit("edgeglide is already running")
        s, address = open_socket()
        s.bind(address)
        s.listen(4)
        return s

    # --- main loop

    def run(self):
        def stop(*_):
            raise SystemExit(0)
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        self.runner.start()
        try:
            self._apply()
            notify("READY=1")
            while True:
                self._once()
        finally:
            self._release()
            if self.injector:
                self.injector.close()
            self.sock.close()
            self.sock_path.unlink(missing_ok=True)
            self.status.path.unlink(missing_ok=True)

    def _once(self):
        now = now_ms()
        if self._wanted() and not self.proxy and now >= self.retry:
            self._acquire()
            now = now_ms()
        if not self.proxy or self.proxy.idle:
            self.keyboards.refresh()
        due = [now + 5000]                     # wake at least this often for the watchdog
        if self._wanted() and not self.proxy:
            due.append(self.retry)
        if self.proxy and (d := self.proxy.deadline()) is not None:
            due.append(d)
        for key, _ in self.sel.select(max(min(due) - now, 0) / 1000):
            self._serve() if key.fileobj is self.sock else self._read()
        if self.proxy:
            self.proxy.tick(now_ms())
        notify("WATCHDOG=1")

    def _read(self):
        try:
            now = now_ms()
            for ev in self.dev.read():
                self.proxy.feed(ev.type, ev.code, ev.value, now)
        except BlockingIOError:
            pass
        except OSError as err:
            self._release()
            self._waiting(f"Touchpad went away: {err.strerror}", 1000)

    def _serve(self):
        try:
            conn, _ = self.sock.accept()
            with conn:
                conn.settimeout(0.3)
                command = conn.recv(200).decode(errors="replace").strip()
                conn.sendall((self._command(command) + "\n").encode())
        except OSError:
            pass

    def _command(self, command):
        if command == "ping":
            return "ok"
        if command == "reload":
            try:
                self.cfg = config.load()
            except (ValueError, OSError) as err:
                return f"error: {err}"
            self.status.set(error="")
            self._apply()
            return "ok"
        return "error: unknown command"

    # --- devices

    def _wanted(self):
        """With nothing to do, stay out of the touchpad's way entirely."""
        c = self.cfg
        return c["enabled"] and (c["strip"]["enabled"] or any(c["edges"][n]["enabled"] for n in config.EDGES) or any(c["corners"][n]["enabled"] for n in config.CORNERS))

    def _waiting(self, message, delay):
        if self.status.data["message"] != message:
            print(f"edgeglide: {message}", file=sys.stderr, flush=True)
        self.status.set(state="waiting", message=message, device="")
        self.retry = now_ms() + delay

    def _apply(self):
        """Bring devices in line with the current settings."""
        if actions.needs_injector(self.cfg) and not self.injector:
            try:
                self.injector = devices.Injector()
            except Exception as err:           # evdev raises its own error types here
                self.status.set(error=f"Shortcuts unavailable: {err}")
        self.runner.post(("configure", self.cfg, self.injector))
        if self.proxy and (not self._wanted() or self.cfg["device"] not in ("auto", self.dev.path)):
            self._release()
        if self.proxy:
            self.proxy.configure(self.cfg)
        elif self._wanted():
            self.retry = 0
        else:
            self.status.set(state="off", message="", device="")

    def _acquire(self):
        dev = twin = None
        try:
            dev = devices.find_touchpad(self.cfg["device"])
            if devices.touched(dev):
                dev.close()
                return self._waiting("Lift your fingers from the touchpad to start", 100)
            twin = devices.make_twin(dev)
            time.sleep(0.3)                    # let the compositor pick up the twin
            dev.grab()
            if devices.touched(dev):           # a finger landed meanwhile; try again
                raise BlockingIOError("Lift your fingers from the touchpad to start")
            x, y, slots, aspect = devices.geometry(dev)
        except Exception as err:
            for d in (dev, twin):
                if d:
                    d.close()
            return self._waiting(str(err), 100 if isinstance(err, BlockingIOError) else 3000)
        self.dev, self.twin = dev, twin
        self.proxy = Proxy(x, y, slots, aspect, self.cfg, self._emit, self.runner.post, self._blocked, lambda: devices.read_state(dev))
        try:
            list(dev.read())                   # discard what happened before the grab
        except BlockingIOError:
            pass
        self.proxy.recover()
        self.sel.register(dev, selectors.EVENT_READ)
        self.status.set(state="running", message="", device=dev.name)
        print(f"edgeglide: using {dev.name} ({dev.path})", file=sys.stderr, flush=True)

    def _release(self):
        if not self.proxy:
            return
        self.sel.unregister(self.dev)
        for step in (self.proxy.close, self.dev.ungrab, self.dev.close, self.twin.close):
            try:
                step()
            except OSError:
                pass                           # already gone
        self.proxy = self.dev = self.twin = None

    def _emit(self, events):
        for ev in events:
            self.twin.write(*ev)

    def _blocked(self):
        """Asked once as a finger lands on an active zone."""
        feel = self.cfg["feel"]
        if feel["ignore_while_typing"] or feel["require_modifier"]:
            held = self.keyboards.held()
            if feel["ignore_while_typing"] and keys.typing(held):
                return True
            if not keys.satisfied(keys.parse_modifiers(feel["require_modifier"]), held):
                return True
        return bool(self.cfg["disabled_apps"]) and config.app_blocked(self.cfg, desktop.focused_app())
