import json
import os
import tempfile
import unittest
from unittest import mock

from edgeglide import config, keys


class ConfigTest(unittest.TestCase):
    def test_presets_are_valid_and_round_trip(self):
        for p in config.PRESETS:
            c = config.preset(p)
            self.assertEqual(config.parse(json.dumps(c)), c, p)

    def test_accepts_what_luau_writes(self):
        c = config.parse('{"disabled_apps":{},"edges":[],"feel":{"steps":20.0}}')
        self.assertEqual((c["disabled_apps"], c["feel"]["steps"]), ([], 20))

    def test_clamps_numbers(self):
        c = config.parse('{"edges":{"left":{"size":9,"first":{"slide":{"min":90,"max":10}}}}}')
        self.assertEqual(c["edges"]["left"]["size"], 0.35)
        self.assertEqual(c["edges"]["left"]["first"]["slide"]["max"], 95)

    def test_rejects_with_a_useful_message(self):
        for bad, words in {
            '{"nonsense":1}': "unknown setting nonsense",
            '{"enabled":1}': "enabled must be true or false",
            '{"feel":{"steps":true}}': "feel.steps must be a number",
            '{"feel":{"steps":NaN}}': "feel.steps must be a number",
            '{"backlight":"../x"}': "backlight",
            '{"device":"/etc/passwd"}': "device",
            '{"edges":{"top":{"first":{"slide":{"type":"fly"}}}}}': "top edge: unknown slide action",
            '{"corners":{"top_left":{"tap":{"type":"keys","value":"ctrl+banana"}}}}': "top left corner: unknown key",
            '{': "not valid JSON",
        }.items():
            with self.assertRaises(ValueError) as e:
                config.parse(bad)
            self.assertIn(words, str(e.exception))

    def test_strip(self):
        old = config.preset("media")
        del old["strip"]                          # settings from before there was a strip
        c = config.parse(json.dumps(old))
        self.assertFalse(c["strip"]["enabled"])
        c["strip"]["buttons"] = [{"type": "mute"}, {"type": "command", "value": "foot", "label": "x" * 99}]
        got = config.validate(c)["strip"]["buttons"]
        self.assertEqual(got[0], {"type": "mute", "value": "", "label": "", "icon": ""})
        self.assertEqual(len(got[1]["label"]), 24)
        for bad, words in ((dict(edge="left"), "top or bottom"), (dict(buttons=[]), "2 to 8"), (dict(buttons={}), "2 to 8"),
                           (dict(buttons=[{}] * 9), "2 to 8"), (dict(buttons=[{}, 3]), "must be an object"),
                           (dict(buttons=[{}, {"type": "fly"}]), "button 2: unknown tap action"),
                           (dict(buttons=[{}, {"icon": "../x"}]), "button 2: unknown icon"),
                           (dict(buttons=[{"type": "keys", "value": "banana"}, {}]), "button 1: unknown key")):
            with self.assertRaises(ValueError) as e:
                config.validate({"strip": bad})
            self.assertIn(words, str(e.exception))

    def test_profile_names_cannot_leave_the_folder(self):
        for bad in ("", "../x", "a/b", ".hidden", "-x", "x" * 41):
            with self.assertRaises(ValueError):
                config.profile_path(bad)
        config.profile_path("My work-1")

    def test_files(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, XDG_CONFIG_HOME=d):
            self.assertEqual(config.load(), config.preset("slidesense"))
            config.write(config.path(), config.preset("niri"))
            self.assertEqual(config.load(), config.preset("niri"))
            config.write(config.profile_path("Work"), config.preset("media"))
            self.assertEqual(config.profiles(), ["Work"])

    def test_app_matching(self):
        c = config.preset("blank") | {"disabled_apps": ["steam_app*", "mpv"]}
        self.assertEqual([config.app_blocked(c, a) for a in ("steam_app_42", "mpv", "mpvx", "")], [True, True, False, False])

    def test_keys(self):
        self.assertEqual(keys.parse_chord("Ctrl+Shift+T"), [29, 42, 20])
        self.assertEqual(keys.parse_chord("super+1"), [125, 2])
        self.assertEqual(keys.parse_chord("ctrl+-"), [29, 12])
        for bad in ("", "ctrl+", "f99", "é"):
            with self.assertRaises(ValueError):
                keys.parse_chord(bad)
        mods = keys.parse_modifiers("shift+alt")
        self.assertTrue(keys.satisfied(mods, {54, 56}))
        self.assertFalse(keys.satisfied(mods, {54}))
        self.assertTrue(keys.satisfied([], set()))
        self.assertTrue(keys.typing({30, 42}))
        self.assertFalse(keys.typing({29, 272}))
