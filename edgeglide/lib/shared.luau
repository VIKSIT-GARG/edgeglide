-- Names and small helpers used by every entry.
local M = {}

M.PANEL = "viksit-garg/edgeglide:panel"
M.STATUS = "status" -- live state read from the service's status file
M.INFO = "info" -- settings, profiles and service state from `edgeglide info`
M.RESULT = "result" -- outcome of the last command: { id, ok, text }
M.COMMAND = "command" -- requests from the panel, widget and tile
M.OPEN = "open" -- true while the panel is showing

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
