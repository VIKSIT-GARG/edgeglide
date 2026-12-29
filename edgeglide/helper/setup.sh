#!/bin/sh
# Puts the bundled background service in place for the current user. Needs no
# root and downloads nothing. The plugin runs it each time it loads.
#
#   setup.sh install           install or update; starts it the first time
#   setup.sh install --start   also turn it on if it was turned off
#   setup.sh remove            remove the program and service, keep settings
#
# Exit codes the plugin understands: 4 python-evdev missing, 5 name taken,
# 6 no systemd user session.

main() {
    set -eu
    here=$(cd "$(dirname "$0")" && pwd)
    dest="${XDG_DATA_HOME:-$HOME/.local/share}/edgeglide"
    unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/edgeglide.service"
    launcher="$HOME/.local/bin/edgeglide"
    case "${1:-}" in
        install) install_service "${2:-}" ;;
        remove) remove_service ;;
        *) echo "usage: setup.sh install [--start] | remove" >&2; exit 2 ;;
    esac
}

find_python() {
    for python in /usr/bin/python3 "$(command -v python3 || true)"; do
        if [ -x "$python" ] && "$python" -c 'import sys, evdev; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
            return 0
        fi
    done
    echo "python-evdev is not installed" >&2
    exit 4
}

ours() { grep -q 'EdgeGlide launcher' "$launcher" 2>/dev/null; }

install_service() {
    find_python
    systemctl --user show-environment >/dev/null 2>&1 || { echo "there is no systemd user session" >&2; exit 6; }
    if [ -e "$launcher" ] && ! ours; then
        echo "$launcher belongs to something else" >&2
        exit 5
    fi

    fresh=no changed=no
    [ -e "$unit" ] || fresh=yes
    if ! diff -rq -x __pycache__ "$here" "$dest" >/dev/null 2>&1; then
        changed=yes
        rm -rf "$dest.new"
        mkdir -p "$(dirname "$dest")"
        cp -r "$here" "$dest.new"
        rm -rf "$dest"
        mv "$dest.new" "$dest"
    fi
    text="#!$python
# EdgeGlide launcher
import sys
sys.path.insert(0, \"$dest\")
from edgeglide.__main__ import main
sys.exit(main())"
    if [ "$text" != "$(cat "$launcher" 2>/dev/null || true)" ]; then
        changed=yes
        mkdir -p "$(dirname "$launcher")"
        printf '%s\n' "$text" > "$launcher"
        chmod 755 "$launcher"
    fi
    if ! cmp -s "$dest/edgeglide.service" "$unit"; then
        changed=yes
        mkdir -p "$(dirname "$unit")"
        cp "$dest/edgeglide.service" "$unit"
        systemctl --user daemon-reload
    fi

    if [ "$fresh" = yes ] || [ "${1:-}" = --start ]; then
        systemctl --user enable edgeglide.service
    fi
    # Turned off on purpose (systemctl --user disable) means it stays off.
    if systemctl --user is-enabled --quiet edgeglide.service; then
        if [ "$changed" = yes ]; then
            systemctl --user reset-failed edgeglide.service 2>/dev/null || true
            systemctl --user restart edgeglide.service
        else
            systemctl --user start edgeglide.service
        fi
    fi
}

remove_service() {
    systemctl --user disable --now edgeglide.service || true
    rm -f "$unit"
    if ours; then rm -f "$launcher"; fi
    rm -rf "$dest"
    systemctl --user daemon-reload || true
}

main "$@"
exit
