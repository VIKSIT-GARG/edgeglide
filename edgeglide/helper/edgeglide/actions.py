"""What gestures do. Slides run on a worker thread so that a slow command can
never delay the pointer; pending movement collapses to its latest position."""
import queue
import re
import shlex
import subprocess
import sys
import threading
import time
from collections import deque

from evdev import ecodes as e

from . import config, desktop, engine, keys

NOTCH = 120        # one wheel click in high-resolution units
SCROLL_RANGE = 15  # wheel clicks for a slide across the whole pad

TAP_COMMANDS = {
    "mute": ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
    "mic_mute": ["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"],
    "play_pause": ["noctalia", "msg", "media", "toggle"],
    "next": ["noctalia", "msg", "media", "next"],
    "previous": ["noctalia", "msg", "media", "previous"],
    "overview": ["niri", "msg", "action", "toggle-overview"],
    "launcher": ["noctalia", "msg", "panel-toggle", "launcher"],
    "control_center": ["noctalia", "msg", "panel-toggle", "control-center"],
    "screenshot": ["noctalia", "msg", "screenshot-region"],
    "lock": ["noctalia", "msg", "session", "lock"],
    "dnd": ["noctalia", "msg", "notification-dnd-toggle"],
    "night_light": ["noctalia", "msg", "nightlight-toggle"],
    "caffeine": ["noctalia", "msg", "caffeine-toggle"],
    "theme": ["noctalia", "msg", "theme-mode-toggle"],
    "power_profile": ["noctalia", "msg", "power-cycle"],
    "keyboard_backlight": ["noctalia", "msg", "keyboard-backlight-toggle"],
}
# The only actions that work on a locked screen, as media keys usually do.
WHEN_LOCKED = {"volume", "brightness", "keyboard_backlight", "player_volume", "seek", "track",
               "mute", "play_pause", "next", "previous", "lock", "none"}
TAP_OSD = {"mute": "volume-osd", "mic_mute": "mic-volume-osd"}


class ActionError(Exception):
    pass


def run(argv):
    """Run a short command and return its output."""
    if argv[:2] == ["noctalia", "msg"] and all(re.fullmatch(r"[^\s'\"\\]+", a) for a in argv[2:]):
        try:
            answer = desktop.ask_noctalia(" ".join(argv[2:]))
        except (TimeoutError, ConnectionResetError, BrokenPipeError):
            # It may have acted already, so never send a toggle twice.
            raise ActionError("Noctalia did not answer") from None
        except OSError:
            pass                       # not reachable: let the real client try, and explain
        else:
            if answer.startswith("error:"):
                raise ActionError(f"{shlex.join(argv)}: {answer.strip()[:200]}")
            return answer
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=3, env=desktop.environment(), stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise ActionError(f"{argv[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise ActionError(f"{argv[0]} did not answer") from None
    if r.returncode:
        raise ActionError(f"{shlex.join(argv)}: {(r.stderr or r.stdout).strip()[:200] or 'failed'}")
    return r.stdout


def spawn(command):
    """Start a user's own shell command and let it live on its own."""
    subprocess.Popen(["/bin/sh", "-c", command], env=desktop.environment(), start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Osd:
    """Shows on-screen levels from a thread of its own, newest first, so that
    a busy desktop shell never holds back the level itself."""
    def __init__(self):
        self.wake, self.latest, self.thread = threading.Condition(), None, None

    def show(self, *command):
        with self.wake:
            self.latest = ["noctalia", "msg", *command]
            if not self.thread:
                self.thread = threading.Thread(target=self._loop, daemon=True, name="osd")
                self.thread.start()
            self.wake.notify()

    def _loop(self):
        while True:
            with self.wake:
                self.wake.wait_for(lambda: self.latest)
                command, self.latest = self.latest, None
            try:
                run(command)
            except Exception as err:   # the level itself did change
                print(f"edgeglide: {err}", file=sys.stderr, flush=True)


osd = Osd()
strip_view = Osd()                     # the button strip, drawn by the plugin
STRIP_VIEW = ("plugin", "viksit-garg/edgeglide:link", "all")


# --- levels ----------------------------------------------------------------

class Volume:
    """Speaker or microphone level through PipeWire."""
    def __init__(self, target, osd):
        self.target, self.osd_name, self.muted, self.steps = target, osd, False, None

    def read(self):
        text = run(["wpctl", "get-volume", self.target])
        m = re.search(r"([\d.]+)", text)
        if not m:
            raise ActionError("no audio device")
        self.muted = "MUTED" in text
        return float(m[1]) * 100

    def write(self, level):
        run(["wpctl", "set-volume", self.target, f"{level / 100:.4f}"])
        if self.muted and level > 0:
            run(["wpctl", "set-mute", self.target, "0"])
            self.muted = False

    def osd(self, level):
        # With the number: Noctalia may not have noticed the change yet.
        osd.show(self.osd_name, str(round(level)))


class Light:
    """Screen or keyboard backlight through brightnessctl."""
    def __init__(self, select, osd):
        self.base, self.osd_name, self.steps = ["brightnessctl", "-m", *select], osd, None

    def read(self):
        fields = run([*self.base, "info"]).splitlines()[0].split(",")
        self.steps = int(fields[4])         # a keyboard may only have 2 levels
        return 100 * int(fields[2]) / self.steps

    def write(self, level):
        run([*self.base, "set", f"{round(level)}%"])

    def osd(self, level):
        osd.show(self.osd_name, str(round(level)))


class PlayerVolume:
    steps = None

    def read(self):
        return float(run(["playerctl", "volume"])) * 100

    def write(self, level):
        run(["playerctl", "volume", f"{level / 100:.4f}"])

    def osd(self, level):
        osd.show("osd-show", "music", f"{round(level)}%")


def make_level(kind, cfg):
    if kind == "volume":
        return Volume("@DEFAULT_AUDIO_SINK@", "volume-osd")
    if kind == "mic":
        return Volume("@DEFAULT_AUDIO_SOURCE@", "mic-volume-osd")
    if kind == "brightness":
        chosen = [] if cfg["backlight"] == "auto" else ["-d", cfg["backlight"]]
        return Light(["-c", "backlight", *chosen], "brightness-osd")
    if kind == "keyboard_backlight":
        return Light(["-d", "*kbd_backlight"], "keyboard-backlight-osd")
    if kind == "player_volume":
        return PlayerVolume()
    return None


class LevelSlide:
    def __init__(self, level, opts, feel):
        self.level, self.opts, self.feel = level, opts, feel
        self.at = self.shown = level.read()

    def move(self, delta, fine):
        lo, hi = self.opts["min"], self.opts["max"]
        steps = self.feel["steps"] * (self.feel["fine_multiplier"] if fine else 1)
        size = 100 / min(steps, self.level.steps or steps)
        self.at = min(max(self.at + delta * 100, lo), hi)
        target = min(max(round(self.at / size) * size, lo), hi)
        # Only step the way the finger moves, so an off-grid start never jumps back.
        if (target - self.shown) * delta <= 0 or abs(target - self.shown) < 0.01:
            return None
        self.level.write(target)
        self.shown = target
        if self.feel["osd"]:
            self.level.osd(target)
        return f"{round(target)}%"

    def end(self):
        pass


# --- everything else --------------------------------------------------------

class StepSlide:
    """Fires `up` or `down` each time the finger covers another step."""
    def __init__(self, up, down, opts, feel, once=False):
        self.act, self.size, self.travel, self.once = (up, down), opts["step"], feel["travel"], once
        self.at, self.count = 0.0, 0

    def move(self, delta, fine):
        self.at += delta * self.travel
        target = int(self.at / self.size)
        if self.once and self.count:
            return None
        text = None
        while self.count != target:
            up = target > self.count
            self.count += 1 if up else -1
            text = self.act[0 if up else 1]() or ("up" if up else "down")
            if self.once:
                break
        return text

    def end(self):
        pass


class WheelSlide:
    def __init__(self, injector, opts, feel, horizontal, zoom):
        self.inject, self.travel, self.horizontal, self.zoom = injector, feel["travel"], horizontal and not zoom, zoom
        self.rest = 0.0
        if zoom:
            injector.key(e.KEY_LEFTCTRL, 1)

    def move(self, delta, fine):
        self.rest += delta * self.travel * SCROLL_RANGE * NOTCH
        whole = int(self.rest)
        if whole:
            self.rest -= whole
            self.inject.wheel(whole, self.horizontal)
        return None

    def end(self):
        if self.zoom:
            self.inject.key(e.KEY_LEFTCTRL, 0)


class Runner(threading.Thread):
    """Carries out gesture events in order."""

    def __init__(self, cfg, held=set, injector=None, report=lambda **kw: None):
        super().__init__(daemon=True, name="actions")
        self.cfg, self.held, self.injector, self.report = cfg, held, injector, report
        self.queue, self.pending = queue.SimpleQueue(), deque()
        self.slide, self.last, self.where = None, 0.0, None

    def post(self, event):
        self.queue.put(event)

    def run(self):
        while (ev := self._next()) is not None:
            self.handle(ev)

    def _next(self):
        ev = self.pending.popleft() if self.pending else self.queue.get()
        # Skip positions that are already out of date.
        while ev and ev[0] == "slide":
            if not self.pending:
                try:
                    self.pending.append(self.queue.get_nowait())
                except queue.Empty:
                    break
            if not self.pending[0] or self.pending[0][0] != "slide":
                break
            ev = self.pending.popleft()
        return ev

    def handle(self, ev):
        try:
            text = getattr(self, "_" + ev[0])(*ev[1:])
            if text:
                self.report(zone=self.where[0], half=self.where[1], text=text, error="")
        except Exception as err:       # a failed action must never end the thread
            if ev[0] in ("begin", "slide"):
                self._end()
            print(f"edgeglide: {err}", file=sys.stderr, flush=True)
            self.report(error=str(err))

    @staticmethod
    def _allowed(kind):
        return kind in WHEN_LOCKED or not desktop.locked()

    # Slides
    def _begin(self, zone, half):
        self.where, self.last, self.slide = (zone, half), 0.0, None
        opts = engine.actions(self.cfg, zone, half)["slide"]
        kind, feel = opts["type"], self.cfg["feel"]
        if not self._allowed(kind):
            return None
        if level := make_level(kind, self.cfg):
            self.slide = LevelSlide(level, opts, feel)
        elif kind in ("scroll", "zoom"):
            self.slide = WheelSlide(self._need_injector(), opts, feel, zone in ("top", "bottom"), kind == "zoom")
        else:
            up, down = self._step_actions(kind, opts)
            self.slide = StepSlide(up, down, opts, feel, once=kind == "track")
        return kind.replace("_", " ")

    def _step_actions(self, kind, opts):
        cmd = lambda *argv: lambda: run(list(argv)) and None
        niri = lambda name: cmd("niri", "msg", "action", name)
        if kind == "seek":
            return cmd("playerctl", "position", "5+"), cmd("playerctl", "position", "5-")
        if kind == "track":        # like SlideSense: swipe left for the next track
            return cmd("noctalia", "msg", "media", "previous"), cmd("noctalia", "msg", "media", "next")
        if kind == "workspace":
            return niri("focus-workspace-up"), niri("focus-workspace-down")
        if kind == "column":
            return niri("focus-column-right"), niri("focus-column-left")
        if kind == "keys":
            return tuple((lambda k=k: self._chord(k)) for k in (opts["up"], opts["down"]))
        return tuple((lambda c=c: spawn(c) if c.strip() else None) for c in (opts["up"], opts["down"]))

    def _slide(self, offset):
        if not self.slide:
            return None
        delta, self.last = offset - self.last, offset
        feel = self.cfg["feel"]
        wanted = keys.parse_modifiers(feel["fine_modifier"])
        fine = bool(wanted) and keys.satisfied(wanted, self.held())
        return self.slide.move(delta / feel["fine_multiplier"] if fine else delta, fine)

    def _end(self):
        slide, self.slide = self.slide, None
        if slide:
            slide.end()

    # Taps
    def _tap(self, zone, half, gesture):
        self.where = zone, half
        t = engine.actions(self.cfg, zone, half)[gesture]
        if not self._allowed(t["type"]):
            return None
        return self.do(t["type"], t["value"])

    # The button strip. Every message says all there is to show, so any may be skipped.
    def _strip(self, n):
        strip_view.show(*STRIP_VIEW, "strip-show", str(n + 1))

    def _strip_end(self):
        strip_view.show(*STRIP_VIEW, "strip-hide")

    def _press(self, n):
        buttons = self.cfg["strip"]["buttons"]
        b = buttons[n] if n < len(buttons) else config.button()
        if b["type"] == "none" or not self._allowed(b["type"]):
            return self._strip_end()
        self.where = self.cfg["strip"]["edge"], "first"
        if b["type"] == "screenshot" or re.search(r"screenshot|\bgrim\b", b["value"]):
            self._strip_end()
            time.sleep(0.25)           # so that the strip is not in the picture
        else:
            strip_view.show(*STRIP_VIEW, "strip-run", str(n + 1))
        done = self.do(b["type"], b["value"])
        return b["label"] or done

    def do(self, kind, value=""):
        if kind == "keys":
            self._chord(value)
        elif kind == "command":
            if value.strip():
                spawn(value)
        elif kind == "niri":
            run(["niri", "msg", "action", *shlex.split(value)])
        elif kind == "noctalia":
            run(["noctalia", "msg", *shlex.split(value)])
        elif kind != "none":
            run(TAP_COMMANDS[kind])
            if kind in TAP_OSD and self.cfg["feel"]["osd"]:
                time.sleep(0.05)       # let Noctalia notice the change first
                run(["noctalia", "msg", TAP_OSD[kind]])
        return kind.replace("_", " ")

    def _chord(self, text):
        if text.strip():
            self._need_injector().chord(keys.parse_chord(text))

    def _need_injector(self):
        if not self.injector:
            raise ActionError("the virtual keyboard is not available")
        return self.injector

    def _configure(self, cfg, injector):
        self._end()
        self.cfg, self.injector = cfg, injector


def needs_injector(cfg):
    slides = [cfg["edges"][n][h]["slide"]["type"] for n in config.EDGES for h in ("first", "second")]
    groups = [cfg["edges"][n][h] for n in config.EDGES for h in ("first", "second")] + [cfg["corners"][n] for n in config.CORNERS]
    taps = [g[t]["type"] for g in groups for t in config.GESTURES]
    if cfg["strip"]["enabled"]:
        taps += [b["type"] for b in cfg["strip"]["buttons"]]
    return bool({"scroll", "zoom", "keys"} & set(slides)) or "keys" in taps
