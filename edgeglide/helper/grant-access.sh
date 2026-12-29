#!/bin/sh
# Run as root, once: lets the person sitting at this computer use the touchpad
# and create virtual input devices. Keyboards are deliberately left out.
# Undo: rm /etc/udev/rules.d/70-edgeglide.rules /etc/modules-load.d/edgeglide.conf
set -eu
if [ "$(id -u)" != 0 ]; then echo "Run this with sudo." >&2; exit 1; fi

cat > /etc/udev/rules.d/70-edgeglide.rules <<'RULES'
# EdgeGlide: access for the active local user.
SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_INPUT_TOUCHPAD}=="1", TAG+="uaccess"
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{name}=="EdgeGlide virtual*", TAG+="uaccess"
KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"
RULES
echo uinput > /etc/modules-load.d/edgeglide.conf

modprobe uinput
udevadm control --reload
udevadm trigger --action=change --subsystem-match=input
udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput
udevadm settle
echo "Done. EdgeGlide starts by itself in a few seconds."
