# EdgeGlide

Slide, tap or hold the edges and corners of your touchpad to control volume,
brightness, media, niri workspaces and more. A plugin for
[Noctalia](https://github.com/noctalia-dev/noctalia) on Linux.

![EdgeGlide](edgeglide/thumbnail.webp)

## Install

```sh
noctalia msg plugins source add edgeglide git https://github.com/VIKSIT-GARG/edgeglide
noctalia msg plugins enable viksit-garg/edgeglide
noctalia msg panel-toggle viksit-garg/edgeglide:panel
```

Enabling the plugin also sets up its background service. If something is missing,
such as `python-evdev` or permission to use the touchpad, the panel says what to do.

Everything else is in the [plugin's README](edgeglide/README.md).

## Development

```sh
python3 -m unittest
noctalia plugins lint edgeglide
```

`edgeglide/` is the plugin. `edgeglide/helper/` is the service it installs, written in
Python. The plugin tests need `luajit`. When you change the version, change it in
`plugin.toml`, `catalog.toml` and `helper/edgeglide/__init__.py`.

## Credits

The idea and gesture rules come from [SlideSense](https://github.com/shashvat1965/slidesense)
for macOS (MIT). The way it shares the touchpad with the desktop follows
[edgepad](https://github.com/assembledev/edgepad) (MIT/Apache-2.0). The code here is new.

MIT licensed.
