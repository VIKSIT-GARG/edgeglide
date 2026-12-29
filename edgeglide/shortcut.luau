--!nonstrict
-- Control-centre tile: click turns the edges on or off, right click opens the panel.
local S = require("./lib/shared.luau")

local function render(status)
    shortcut.setLabel(noctalia.tr("title"))
    shortcut.setIcon("hand-finger")
    shortcut.setActive(S.isOn(status))
end

noctalia.state.watch(S.STATUS, render)

function onClick()
    local status = noctalia.state.get(S.STATUS)
    if not status or status.state == "stopped" then
        S.send("unit", { "start" })
    else
        S.send("toggle")
    end
end

function onRightClick()
    noctalia.togglePanel(S.PANEL)
end

render(noctalia.state.get(S.STATUS))
