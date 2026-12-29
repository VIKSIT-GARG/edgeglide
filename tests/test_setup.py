"""Runs the plugin's setup script in a throwaway home with a stand-in systemctl."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HELPER = Path(__file__).parent.parent / "edgeglide" / "helper"
SYSTEMCTL = """#!/bin/sh
echo "$*" >> "$HOME/calls"
case "$*" in
    *show-environment*) [ ! -e "$HOME/no-systemd" ] ;;
    *is-enabled*) [ -e "$HOME/enabled" ] ;;
    *disable*) rm -f "$HOME/enabled" ;;
    *enable*) touch "$HOME/enabled" ;;
esac
"""


class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home dir"         # a space, to catch missing quotes
        self.plugin = Path(tmp.name) / "plugin dir" / "helper"
        shutil.copytree(HELPER, self.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        stub = self.home / "stub"
        stub.mkdir(parents=True)
        (stub / "systemctl").write_text(SYSTEMCTL)
        (stub / "systemctl").chmod(0o755)
        self.launcher = self.home / ".local/bin/edgeglide"
        self.program = self.home / ".local/share/edgeglide"
        self.unit = self.home / ".config/systemd/user/edgeglide.service"

    def run_it(self, *args, script=None, code=0):
        (self.home / "calls").unlink(missing_ok=True)
        env = {"HOME": str(self.home), "PATH": f"{self.home / 'stub'}:{os.environ['PATH']}", "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run(["sh", str(script or self.plugin / "setup.sh"), *args], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, code, r.stderr)
        calls = self.home / "calls"
        return calls.read_text() if calls.exists() else ""

    def test_first_install_starts_and_the_command_works(self):
        calls = self.run_it("install")
        self.assertIn("--user enable edgeglide.service", calls)
        self.assertIn("--user restart edgeglide.service", calls)
        r = subprocess.run([str(self.launcher), "--version"], cwd="/", capture_output=True, text=True, env={"HOME": str(self.home), "PATH": os.environ["PATH"]})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.unit.exists())

    def test_second_run_changes_nothing(self):
        self.run_it("install")
        calls = self.run_it("install")
        self.assertNotIn("restart", calls)
        self.assertNotIn("daemon-reload", calls)

    def test_update_replaces_files_and_restarts(self):
        self.run_it("install")
        (self.program / "edgeglide/old.py").write_text("")
        with open(self.plugin / "edgeglide/__init__.py", "a") as f:
            f.write("# newer\n")
        self.assertIn("restart", self.run_it("install"))
        self.assertFalse((self.program / "edgeglide/old.py").exists())
        self.assertIn("# newer", (self.program / "edgeglide/__init__.py").read_text())

    def test_turned_off_stays_off_until_enabled_again(self):
        self.run_it("install")
        (self.home / "enabled").unlink()
        calls = self.run_it("install")
        self.assertNotIn("--user start", calls)
        self.assertNotIn("--user enable", calls)
        self.assertIn("--user start", self.run_it("install", "--start"))

    def test_leaves_a_foreign_command_alone(self):
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text("mine")
        self.run_it("install", code=5)
        self.run_it("remove")
        self.assertEqual(self.launcher.read_text(), "mine")
        self.assertFalse(self.program.exists())

    def test_without_systemd_nothing_is_installed(self):
        (self.home / "no-systemd").touch()
        self.run_it("install", code=6)
        self.assertFalse(self.program.exists())

    def test_remove_from_the_installed_copy_keeps_settings(self):
        self.run_it("install")
        settings = self.home / ".config/edgeglide/config.json"
        settings.parent.mkdir(parents=True)
        settings.write_text("{}")
        calls = self.run_it("remove", script=self.program / "setup.sh")
        self.assertIn("disable --now edgeglide.service", calls)
        self.assertEqual([p.exists() for p in (self.program, self.launcher, self.unit, settings)], [False, False, False, True])


if __name__ == "__main__":
    unittest.main()
