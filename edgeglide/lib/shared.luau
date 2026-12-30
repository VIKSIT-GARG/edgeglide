-- Names and small helpers used by every entry.
local M = {}

M.PANEL = "viksit-garg/edgeglide:panel"
M.STATUS = "status" -- live state read from the service's status file
M.INFO = "info" -- settings, profiles and service state from `edgeglide info`
M.RESULT = "result" -- outcome of the last command: { id, ok, text }
M.COMMAND = "command" -- requests from the panel, widget and tile
M.OPEN = "open" -- true while the panel is showing
M.STRIP = "strip" -- the button strip on screen: { index, done, buttons }; also its layer id

-- Icons for buttons that do not name their own.
local ICONS = { none = "ban", mute = "volume-off", mic_mute = "microphone-off", play_pause = "player-play", next = "player-track-next",
    previous = "player-track-prev", overview = "layout-grid", launcher = "rocket", control_center = "adjustments",
    screenshot = "screenshot", lock = "lock", dnd = "bell-off", night_light = "moon-stars", caffeine = "coffee", theme = "sun-moon",
    power_profile = "bolt", keyboard_backlight = "keyboard", keys = "command", command = "terminal-2", niri = "app-window",
    noctalia = "settings" }

function M.buttonIcon(b)
    return b.icon ~= "" and b.icon or ICONS[b.type] or "ban"
end

function M.buttonLabel(b)
    return b.label ~= "" and b.label or noctalia.tr("tap." .. b.type)
end

local serial = 0

-- Ask the plugin's service to do something. The serial makes every request a
-- change, so repeating the same request still wakes the watcher.
function M.send(action, args)
    serial = serial + 1
    noctalia.state.set(M.COMMAND, { action = action, args = args or {}, id = tostring(noctalia.nowMs()) .. "-" .. serial })
end

function M.isOn(status)
    return type(status) == "table" and (status.state == "running" or status.state == "waiting")
end

return M
