--!nonstrict
-- Bar button: click opens the panel, right click turns the edges on or off.
local S = require("./lib/shared.luau")

local status = noctalia.state.get(S.STATUS) or {}

local function render()
    local on = S.isOn(status)
    local problem = status.state == "waiting" or (status.error or "") ~= ""
    barWidget.setGlyph(noctalia.getConfig("glyph") or "hand-finger")
    barWidget.setGlyphColor(problem and "error" or on and "primary" or "on_surface_variant")
    barWidget.setText(noctalia.getConfig("show_last") and on and status.text or "")
    local rows = { { key = noctalia.tr("title"), value = noctalia.tr("state." .. (status.state or "stopped")) } }
    if (status.message or "") ~= "" then table.insert(rows, { key = noctalia.tr("details"), value = status.message }) end
    if (status.error or "") ~= "" then table.insert(rows, { key = noctalia.tr("problem"), value = status.error }) end
    table.insert(rows, { key = noctalia.tr("right_click"), value = noctalia.tr(on and "turn_off" or "turn_on") })
    barWidget.setTooltip(rows)
end

noctalia.state.watch(S.STATUS, function(v)
    status = v or {}
    render()
end)

function onClick()
    noctalia.togglePanel(S.PANEL)
end

function onRightClick()
    if status.state == "stopped" or status.state == nil then
        S.send("unit", { "start" })
    else
        S.send("toggle")
    end
end

render()
