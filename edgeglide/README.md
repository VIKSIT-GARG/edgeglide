# EdgeGlide

Slide, tap or hold the edges and corners of your touchpad to control volume,
brightness, media, workspaces and more, without moving the pointer.

## Plugin

| Field | Value |
| --- | --- |
| ID | `viksit-garg/edgeglide` |
| Entries | Bar widget: `bar`; panel: `panel`; shortcut: `tile`; service: `link`; layer: `strip` |

## Requirements

- `python3` 3.9 or newer with `python-evdev` (called `python3-evdev` on Debian, Fedora, openSUSE and Void)
- `systemctl` and `loginctl`, with a systemd user session
- `wpctl` for volume and microphone, `brightnessctl` for brightness, `playerctl` for media.
  Each is only needed for its own actions.
- Permission to use the touchpad and `/dev/uinput`. If you do not have it, the panel offers
  commands that set it up once with `sudo`.

Workspace and column actions, and switching off per app, need niri.

## Usage

Enable the plugin and its background service is set up and started. Open the panel to
change what each edge and corner does:

```sh
noctalia msg panel-toggle viksit-garg/edgeglide:panel
```

To open it with a key in niri, add a line like this to your `binds`:

```kdl
Mod+Alt+E hotkey-overlay-title="EdgeGlide" { spawn "noctalia" "msg" "panel-toggle" "viksit-garg/edgeglide:panel"; }
```

Click an edge or corner on the touchpad map, then choose an action. Add the `bar` widget from
the bar settings: click it to open the panel, right-click it to turn the edges on or off. Add
the `tile` shortcut from the control center settings.

| Where | Default |
| --- | --- |
| Left edge, slide | Screen brightness |
| Right edge, slide | Volume |
| Bottom edge, swipe left or right | Next or previous track |
| Top right corner, double tap | Mute |
| Hold Shift+Alt while sliding | Finer steps |

### Button strip

Turn on **Buttons** in the panel to put a row of 2 to 8 buttons of your own on the top or bottom
edge. Slide along the edge and the row appears on screen with the button under your finger lit;
lift to use it, or slide off the edge to cancel. Tapping a button's place works without the
preview. Each button has an action, a name and an icon, and a command can open any app.

The strip takes the place of that edge's own actions, which return when you turn it off. Corners
in use keep their place and the strip fits between them. It is off until you turn it on.

If the touchpad ever misbehaves, this gives it straight back:

```sh
systemctl --user stop edgeglide
```

## Settings

Edges, corners, feel and profiles are set in the panel. The bar widget has two settings:

| Setting | Type | Default | Description |
| --- | --- | --- | --- |
| `glyph` | `glyph` | `hand-finger` | Icon shown in the bar. |
| `show_last` | `bool` | `false` | Shows the last change, such as the new volume, beside the icon. |

## IPC

```sh
noctalia msg plugin viksit-garg/edgeglide:link all toggle
```

`on` and `off` work too.

## Notes

- **How it works:** the service takes exclusive hold of the touchpad and gives the desktop a
  virtual copy. Touches that are not edge gestures are passed on. If the service crashes, the
  kernel hands the touchpad back; if it hangs, systemd ends it.
- **Files written:** the bundled `helper/` is copied to `~/.local/share/edgeglide`, a launcher to
  `~/.local/bin/edgeglide` and a unit to `~/.config/systemd/user/edgeglide.service`. Settings are in
  `~/.config/edgeglide`. The service runs outside Noctalia so that a shell restart cannot freeze
  the pointer.
- **Network:** none. Nothing is downloaded.
- **Commands run:** `sh`, `systemctl`, `loginctl`, `edgeglide`, `niri`, `wpctl`, `brightnessctl`, `playerctl`,
  `noctalia` for on-screen displays, and any command you assign yourself.
- **Permission:** if needed, the panel shows the exact `sudo` commands that add a udev rule for the
  person logged in at the computer. It covers touchpads and `/dev/uinput`, so any program you run
  can then create a virtual keyboard or mouse. Keyboards are left out, so held modifiers and the
  typing check do nothing. Members of the `input` group get those too, but every program they run
  can then read the keyboard. Uninstalling cannot undo the rule without your password; remove it with
  `sudo rm /etc/udev/rules.d/70-edgeglide.rules /etc/modules-load.d/edgeglide.conf` and restart.
- **Locked screen:** only volume, brightness, keyboard light, media and lock actions work. Everything
  else, including your own commands and shortcuts, waits until you unlock. The lock state comes from
  `loginctl`, which Noctalia and niri update when they lock. If it cannot be read, the screen counts
  as locked. A different lock program on a compositor that does not report locking is not noticed.
- **Privacy:** it never records what you type. It asks the kernel which keys are down only when a
  finger lands on an edge or slides.
- **Removing it:** disabling the plugin stops the service, and uninstalling it while enabled removes
  the files above except your settings. If you disabled it first, run
  `sh ~/.local/share/edgeglide/setup.sh remove`.
- **Checking a problem:** `~/.local/bin/edgeglide doctor` and `journalctl --user -u edgeglide`.
