"""Runs the Noctalia plugin under a strict simulated host (needs luajit)."""
import json
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import edgeglide
from edgeglide import __main__ as cli, config

ROOT = Path(__file__).parent.parent
PLUGIN = ROOT / "edgeglide"


def flat(d, prefix=""):
    for k, v in d.items():
        yield from flat(v, f"{prefix}{k}.") if isinstance(v, dict) else [(prefix + k, v)]


def lua(v):
    if isinstance(v, dict):
        return "{" + ",".join(f"[{json.dumps(k)}]={lua(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "{" + ",".join(map(lua, v)) + "}"
    if isinstance(v, bool):
        return str(v).lower()
    return json.dumps(v, ensure_ascii=False)


class PluginTest(unittest.TestCase):
    def test_version_and_catalog_agree(self):
        plugin = tomllib.loads((PLUGIN / "plugin.toml").read_text())
        row, = tomllib.loads((ROOT / "catalog.toml").read_text())["plugin"]
        for key in ("id", "name", "version", "description", "plugin_api", "tags"):
            self.assertEqual(row[key], plugin[key], key)
        self.assertEqual(edgeglide.__version__, plugin["version"])

    def test_every_action_has_a_name(self):
        text = dict(flat(json.loads((PLUGIN / "translations/en.json").read_text())))
        panel = (PLUGIN / "panel.luau").read_text()
        for kind, names in (("slide", config.SLIDES), ("tap", config.TAPS), ("preset", config.PRESETS)):
            for n in names:
                self.assertIn(f"{kind}.{n}", text)
                self.assertIn(f'"{n}"', panel)

    def test_every_icon_exists(self):
        font = Path("/usr/share/noctalia/assets/fonts/tabler.json")
        if not font.exists():
            self.skipTest("Noctalia is not installed")
        known = json.loads(font.read_text())
        panel, shared = ((PLUGIN / f).read_text() for f in ("panel.luau", "lib/shared.luau"))
        used = re.findall(r'"([^"]*)"', re.search(r"local ICONS = {(.*?)}", panel, re.S)[1])
        own = dict(re.findall(r'(\w+) = "([^"]*)"', re.search(r"local ICONS = {(.*?)}", shared, re.S)[1]))
        self.assertEqual(set(own), set(config.TAPS))
        self.assertEqual([n for n in [*used, *own.values()] if n and n not in known], [])

    @unittest.skipUnless(shutil.which("luajit"), "luajit is not installed")
    def test_random_use_always_saves_valid_settings(self):
        start = config.preset("niri")
        start["strip"]["enabled"] = True
        info = {"version": "x", "config": start, "error": "", "profiles": ["Work", "Games"], "backlights": ["nvidia_0"],
                "access": "", "keyboard": True, "active": True, "enabled": True}
        text = dict(flat(json.loads((PLUGIN / "translations/en.json").read_text())))
        with tempfile.TemporaryDirectory() as d:
            data = Path(d) / "data.lua"
            data.write_text(f"return {{ tr = {lua(text)}, info = {lua(info)} }}")
            play = lambda seed: subprocess.run(["luajit", str(ROOT / "tests/plugin_host.lua"), str(PLUGIN), str(seed), str(data)],
                                               capture_output=True, text=True, timeout=60)
            with ThreadPoolExecutor() as pool:
                runs = list(pool.map(play, range(16)))
        seen, refused, strips = set(), 0, set()
        for seed, r in enumerate(runs):
            self.assertEqual(r.returncode, 0, f"seed {seed}: {r.stderr}")
            for line in r.stdout.splitlines():
                try:
                    c = config.parse(line)
                except ValueError as err:       # only a mistyped shortcut may be refused
                    self.assertIn("unknown key", str(err))
                    refused += 1
                    continue
                strips.add((len(c["strip"]["buttons"]), c["strip"]["edge"]))
                seen |= {c["edges"][z][h]["slide"]["type"] for z in config.EDGES for h in ("first", "second")}
        self.assertEqual(seen, set(config.SLIDES))
        self.assertEqual({n for n, _ in strips}, set(range(config.BUTTONS[0], config.BUTTONS[1] + 1)))
        self.assertEqual({edge for _, edge in strips}, set(config.STRIP_EDGES))
