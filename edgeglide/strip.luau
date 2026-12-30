--!nonstrict
-- The button strip as it appears on screen while a finger is on it. It only
-- shows; the edgeglide program decides what is pressed. Hiding a layer ends its
-- script, so everything drawn here comes from shared state.
local S = require("./lib/shared.luau")

local HOLD, FADE = 350, 150 -- ms the chosen button stays, then fades
local FORGOTTEN = 15 -- seconds without news before the strip gives up

local strip = noctalia.state.get(S.STRIP) or {}
local since = 0 -- ms since a button was chosen
local quiet = 0 -- seconds since the last news

local function render()
    local cells = {}
    for i, b in ipairs(strip.buttons or {}) do
        local on = strip.index == i
        local color = on and "on_primary" or "on_surface"
        cells[i] = ui.column({ key = "button-" .. i, width = 112, height = 64, gap = 5, padding = 6, radius = 12,
            align = "center", justify = "center", fill = on and "primary" or "on_surface/0.08" }, {
            ui.glyph({ name = S.buttonIcon(b), size = 22, color = color }),
            ui.label({ text = S.buttonLabel(b), fontSize = 12, fontWeight = on and "bold" or "medium", color = color,
                maxWidth = 100, maxLines = 1, textAlign = "center" }),
        })
    end
    layer.render(ui.row({ gap = 6, padding = 8, radius = 18, fill = "surface", border = "outline_variant", borderWidth = 1,
        opacity = math.max(0, math.min(1, 1 - (since - HOLD) / FADE)) }, cells))
end

local function hide()
    layer.setNeedsFrameTick(false)
    noctalia.layer.hide(S.STRIP)
end

local function show(v)
    strip, since, quiet = v or {}, 0, 0
    layer.setNeedsFrameTick(strip.done == true)
    render()
end

noctalia.state.watch(S.STRIP, show)

function onFrameTick(deltaMs)
    if not strip.done then return end
    since = since + deltaMs
    if since >= HOLD + FADE then
        hide()
    elseif since > HOLD then
        render()
    end
end

-- In case the program stopped while the strip was up.
function update()
    quiet = quiet + 1
    if quiet >= FORGOTTEN then hide() end
end

noctalia.setUpdateInterval(1000)
show(strip)
