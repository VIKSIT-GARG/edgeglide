--!nonstrict
-- The settings panel: a map of the touchpad on the left, options on the right.
local S = require("./lib/shared.luau")

local SLIDES = { "none", "volume", "mic", "brightness", "keyboard_backlight", "player_volume", "seek", "track",
    "workspace", "column", "scroll", "zoom", "keys", "command" }
local TAPS = { "none", "mute", "mic_mute", "play_pause", "next", "previous", "overview", "launcher", "control_center",
    "screenshot", "lock", "dnd", "night_light", "caffeine", "theme", "power_profile", "keyboard_backlight",
    "keys", "command", "niri", "noctalia" }
local PRESETS = { "slidesense", "media", "niri", "blank" }
local MODIFIERS = { "", "shift", "ctrl", "alt", "super", "shift+alt", "ctrl+shift", "ctrl+alt", "super+shift", "super+alt" }
local LEVELS = { volume = 150, mic = 100, brightness = 100, keyboard_backlight = 100, player_volume = 100 }
local STEPPED = { seek = true, track = true, workspace = true, column = true, keys = true, command = true }
local TYPED = { keys = true, command = true, niri = true, noctalia = true }
local PACKAGES = {
    { "pacman", "sudo pacman -S python-evdev" },
    { "apt", "sudo apt install python3-evdev" },
    { "dnf", "sudo dnf install python3-evdev" },
    { "zypper", "sudo zypper install python3-evdev" },
    { "xbps-install", "sudo xbps-install python3-evdev" },
}
-- Offered for buttons; "" means the icon of the action.
local ICONS = { "", "app-window", "world", "brand-chrome", "terminal-2", "code", "brand-vscode", "folder", "file-text", "notes",
    "notebook", "mail", "calendar", "calculator", "message", "brand-whatsapp", "brand-discord", "brand-github", "brand-spotify",
    "brand-youtube", "music", "video", "photo", "camera", "color-picker", "device-gamepad-2", "robot", "search", "home", "star",
    "heart", "settings", "clipboard", "download", "wifi", "bluetooth", "bulb", "power" }
local MIN_BUTTONS, MAX_BUTTONS = 2, 8
local TABS = { "zone", "strip", "feel", "profiles", "more" }

local info = noctalia.state.get(S.INFO) or {}
local status = noctalia.state.get(S.STATUS) or {}
local cfg = info.config
local tab, zone, half = "zone", "right", "first"
local picked = 1 -- the strip button being edited
local typed = {} -- text the user has entered but not saved yet
local seed = 0 -- changes when settings are replaced, so text fields refill
local undo = nil
local saving = false -- a save is on its way; do not let older settings overwrite it
local message = nil
local checkText = nil
local waitingFor = nil
local windows = {}
local flash = { count = status.count }

local render
local tr = noctalia.tr

local function copy(v)
    if type(v) ~= "table" then return v end
    local out = {}
    for k, x in pairs(v) do out[k] = copy(x) end
    return out
end

local function indexOf(list, value)
    for i, v in ipairs(list) do
        if v == value then return i - 1 end
    end
    return 0
end

local function save()
    saving = true
    S.send("save", copy(cfg))
    render()
end

local function send(action, args, replaces)
    if replaces then undo = copy(cfg) end
    typed = {}
    message = nil
    S.send(action, args)
end

-- Small building blocks ----------------------------------------------------

local function text(s, props)
    props = props or {}
    props.text = s
    props.fontSize = props.fontSize or 13
    return ui.label(props)
end

local function hint(s)
    return text(s, { fontSize = 11, color = "on_surface_variant" })
end

local function heading(s)
    return text(s, { fontSize = 14, fontWeight = "bold", color = "primary" })
end

local function row(label, control, note)
    local left = { text(label) }
    if note then table.insert(left, hint(note)) end
    return ui.row({ key = "row-" .. label, gap = 12, align = "center" }, {
        ui.column({ flexGrow = 1, gap = 1 }, left),
        control,
    })
end

local function toggle(label, tbl, field, note)
    return row(label, ui.toggle({
        checked = tbl[field],
        onChange = function(v)
            tbl[field] = v == "true"
            save()
        end,
    }), note)
end

-- `show` turns a stored number into text; `scale` maps stored -> slider units.
local function slider(label, tbl, field, lo, hi, step, scale, unit, note)
    local value = tbl[field] * scale
    local digits = step < 1 and "%.1f" or "%.0f"
    return row(label, ui.row({ gap = 8, align = "center" }, {
        ui.slider({
            key = "slider-" .. label,
            min = lo, max = hi, step = step, value = value, width = 170, controlSize = "sm",
            onChange = function(v)
                tbl[field] = tonumber(v) / scale
                render()
            end,
            onDragEnd = save,
        }),
        text(string.format(digits, value) .. unit, { width = 52, textAlign = "end", fontSize = 12 }),
    }), note)
end

local function choice(label, list, value, names, onPick, note)
    local options = {}
    for i, v in ipairs(list) do options[i] = names(v) end
    return row(label, ui.select({
        key = "select-" .. label,
        options = options, selectedIndex = indexOf(list, value), width = 220, controlSize = "sm",
        onChange = function(i)
            onPick(list[tonumber(i) + 1])
            save()
        end,
    }), note)
end

-- Commands and shortcuts are saved with Enter or the tick, never while typing:
-- a half-typed command must not become a live gesture.
local function field(id, label, tbl, name, placeholder)
    local key = seed .. "/" .. zone .. "/" .. half .. "/" .. id
    local function commit()
        if typed[key] ~= nil then
            tbl[name] = typed[key]
            typed[key] = nil
            save()
        end
    end
    local changed = typed[key] ~= nil and typed[key] ~= tbl[name]
    return ui.row({ key = "field-" .. key, gap = 8, align = "center" }, {
        text(label, { width = 90, fontSize = 12, color = "on_surface_variant" }),
        ui.input({
            key = key, value = typed[key] or tbl[name], placeholder = placeholder, flexGrow = 1, controlSize = "sm",
            onChange = function(v)
                local before = typed[key] ~= nil and typed[key] ~= tbl[name]
                typed[key] = v
                if (v ~= tbl[name]) ~= before then render() end
            end,
            onSubmit = commit,
        }),
        ui.button({ key = "ok-" .. key, glyph = "check", controlSize = "sm", variant = changed and "primary" or "ghost",
            enabled = changed, tooltip = tr("save"), onClick = commit }),
    })
end

-- The touchpad map ---------------------------------------------------------

local function bindings(z, h)
    local e = cfg.edges[z]
    if e then return h == "second" and e.split and e.second or e.first end
    return cfg.corners[z]
end

local function isStrip(z)
    return cfg.strip.enabled and cfg.strip.edge == z
end

local function summary(z, h)
    local b = bindings(z, h)
    if b.slide and b.slide.type ~= "none" then return tr("slide." .. b.slide.type) end
    for _, g in ipairs({ "double_tap", "tap", "hold" }) do
        if b[g].type ~= "none" then return tr("tap." .. b[g].type) end
    end
    return "–"
end

local function zoneName(z, h)
    local name = tr("zone." .. z)
    if cfg.edges[z] and cfg.edges[z].split then
        local vertical = z == "left" or z == "right"
        name = name .. " · " .. tr("half." .. (vertical and "v_" or "h_") .. h)
    end
    return name
end

local function cell(z, h, width, height)
    local strip = isStrip(z)
    local shown = strip or (cfg.edges[z] or cfg.corners[z]).enabled
    local what = strip and tr("tab.strip") or shown and summary(z, h)
    local on = shown and cfg.enabled
    local selected = strip and tab == "strip" or not strip and tab == "zone" and zone == z and half == h
    local lit = flash.zone == z and flash.half == h
    local fill = lit and "primary" or on and "primary/0.22" or "on_surface/0.08"
    return ui.column({
        key = "cell-" .. z .. h, width = width, height = height, flexGrow = (not width or not height) and 1 or 0,
        align = "center", justify = "center", radius = 6, clip = true, fill = fill,
        border = selected and "primary" or "outline_variant/0.4", borderWidth = selected and 2 or 1,
        tooltip = zoneName(z, h) .. ": " .. (what or tr("off")),
        onClick = function()
            tab, zone, half = strip and "strip" or "zone", z, h
            render()
        end,
    }, {
        text(what or "", { fontSize = 9, maxLines = 2, textAlign = "center",
            maxWidth = (width or 80) - 6, color = lit and "on_primary" or "on_surface" }),
    })
end

local function edgeCells(z, vertical, thick)
    local parts = { "first" }
    if cfg.edges[z].split and not isStrip(z) then parts[2] = "second" end
    local cells = {}
    for i, h in ipairs(parts) do
        cells[i] = vertical and cell(z, h, thick, nil) or cell(z, h, nil, thick)
    end
    return (vertical and ui.column or ui.row)({ key = "edge-" .. z, gap = 3, flexGrow = vertical and 0 or 1,
        width = vertical and thick or nil, height = not vertical and thick or nil }, cells)
end

local function map()
    local W, H = 52, 34
    return ui.column({ key = "map", width = 300, height = 200, gap = 3, padding = 6, radius = 14,
        fill = "surface_container", border = "outline_variant", borderWidth = 1 }, {
        ui.row({ gap = 3, height = H }, { cell("top_left", "first", W, H), edgeCells("top", false, H), cell("top_right", "first", W, H) }),
        ui.row({ gap = 3, flexGrow = 1 }, {
            edgeCells("left", true, W),
            ui.column({ flexGrow = 1, align = "center", justify = "center", gap = 2 }, {
                text(flash.zone and flash.text or "", { fontSize = 20, fontWeight = "bold", color = "primary" }),
                hint(flash.zone and "" or tr("map_hint")),
            }),
            edgeCells("right", true, W),
        }),
        ui.row({ gap = 3, height = H }, { cell("bottom_left", "first", W, H), edgeCells("bottom", false, H), cell("bottom_right", "first", W, H) }),
    })
end

-- Options for one edge or corner -------------------------------------------

-- One action to choose, with its text if it needs any, and a way to try it.
local function actionRows(id, label, t, out)
    table.insert(out, choice(label, TAPS, t.type, function(v) return tr("tap." .. v) end, function(v)
        if t.type ~= v then t.value = "" end
        t.type = v
        seed = seed + 1
    end))
    if TYPED[t.type] then
        table.insert(out, field(id, tr("typed." .. t.type), t, "value", tr("example." .. t.type)))
    end
    if t.type ~= "none" and (not TYPED[t.type] or t.value ~= "") then
        table.insert(out, ui.row({ key = "try-" .. id, justify = "end" }, {
            ui.button({ key = "try-button-" .. id, text = tr("try"), glyph = "player-play", controlSize = "sm", variant = "ghost",
                onClick = function()
                    message = nil
                    S.send("do", { t.type, t.value })
                end }),
        }))
    end
end

local function tapRows(b, out)
    for _, g in ipairs({ "tap", "double_tap", "hold" }) do actionRows(g, tr("gesture." .. g), b[g], out) end
end

local function slideRows(s, out)
    table.insert(out, choice(tr("slide_action"), SLIDES, s.type, function(v) return tr("slide." .. v) end, function(v)
        s.type, s.up, s.down = v, "", ""
        s.min = v == "brightness" and 2 or 0
        s.max = 100
        s.step = (v == "workspace" or v == "column") and 0.18 or v == "track" and 0.12 or 0.08
        seed = seed + 1
    end))
    if s.type == "none" then return end
    if s.type == "keys" or s.type == "command" then
        local horizontal = zone == "top" or zone == "bottom"
        table.insert(out, field("up", tr(horizontal and "slide_right" or "slide_up"), s, "up", tr("example." .. s.type)))
        table.insert(out, field("down", tr(horizontal and "slide_left" or "slide_down"), s, "down", tr("example." .. s.type)))
    end
    if LEVELS[s.type] then
        table.insert(out, slider(tr("min"), s, "min", 0, 90, 1, 1, "%"))
        table.insert(out, slider(tr("max"), s, "max", 5, LEVELS[s.type], 5, 1, "%"))
    end
    if STEPPED[s.type] then
        table.insert(out, slider(tr("step"), s, "step", 2, 50, 1, 100, "%", tr("step_note")))
    end
    table.insert(out, slider(tr("sensitivity"), s, "sensitivity", 0.1, 5, 0.1, 1, "×"))
    table.insert(out, toggle(tr("reverse"), s, "reverse"))
end

local function zoneTab()
    if isStrip(zone) then
        return { text(tr("zone." .. zone), { fontSize = 16, fontWeight = "bold" }), hint(tr("strip.covers")) }
    end
    local e = cfg.edges[zone]
    if not (e and e.split) then half = "first" end
    local group = e or cfg.corners[zone]
    local out = {
        ui.row({ gap = 8, align = "center" }, {
            text(tr("zone." .. zone), { fontSize = 16, fontWeight = "bold", flexGrow = 1 }),
            ui.toggle({ key = "zone-on", checked = group.enabled, onChange = function(v)
                group.enabled = v == "true"
                save()
            end }),
        }),
    }
    if not group.enabled then
        table.insert(out, hint(tr("zone_off")))
        return out
    end
    if e then
        table.insert(out, slider(tr("edge_size"), e, "size", 3, 35, 1, 100, "%", tr("edge_size_note")))
        table.insert(out, toggle(tr("split"), e, "split", tr("split_note")))
        if e.split then
            local p = (zone == "left" or zone == "right") and "half.v_" or "half.h_"
            table.insert(out, ui.segmented({
                key = "half", options = { { label = tr(p .. "first"), value = "first" }, { label = tr(p .. "second"), value = "second" } },
                selectedIndex = half == "second" and 1 or 0,
                onChange = function(_, v)
                    half = v
                    render()
                end,
            }))
        end
        table.insert(out, ui.separator({}))
        slideRows(bindings(zone, half).slide, out)
        table.insert(out, ui.separator({}))
    else
        table.insert(out, slider(tr("corner_size"), cfg.corners, "size", 5, 35, 1, 100, "%", tr("corner_size_note")))
    end
    tapRows(bindings(zone, half), out)
    return out
end

-- The button strip ---------------------------------------------------------

local function stripTab()
    local s = cfg.strip
    local list = s.buttons
    local out = {
        ui.row({ gap = 8, align = "center" }, {
            text(tr("strip.title"), { fontSize = 16, fontWeight = "bold", flexGrow = 1 }),
            ui.toggle({ key = "strip-on", checked = s.enabled, onChange = function(v)
                s.enabled = v == "true"
                save()
            end }),
        }),
        hint(tr("strip.note")),
    }
    if not s.enabled then return out end
    picked = math.max(1, math.min(picked, #list))
    local b = list[picked]

    -- Buttons moved, so text fields must follow them.
    local function rearranged(now)
        picked, typed, seed = now, {}, seed + 1
        save()
    end
    local function move(by)
        table.insert(list, picked + by, table.remove(list, picked))
        rearranged(picked + by)
    end

    local cells = {}
    for i, x in ipairs(list) do
        local here = i == picked
        cells[i] = ui.column({ key = "strip-" .. i, flexGrow = 1, height = 52, gap = 3, padding = 3, radius = 8, clip = true,
            align = "center", justify = "center", fill = here and "primary" or "on_surface/0.08", tooltip = S.buttonLabel(x),
            onClick = function()
                picked = i
                render()
            end }, {
            ui.glyph({ name = S.buttonIcon(x), size = 17, color = here and "on_primary" or "on_surface" }),
            text(S.buttonLabel(x), { fontSize = 9, maxLines = 1, maxWidth = math.floor(430 / #list) - 8, textAlign = "center",
                color = here and "on_primary" or "on_surface" }),
        })
    end
    table.insert(out, ui.row({ key = "strip-buttons", gap = 4, padding = 5, radius = 12, fill = "surface_container",
        border = "outline_variant", borderWidth = 1 }, cells))

    local function tool(name, glyph, enabled, onClick)
        return ui.button({ key = "strip-" .. name, glyph = glyph, controlSize = "sm", variant = "ghost", enabled = enabled,
            tooltip = tr("strip." .. name), onClick = onClick })
    end
    table.insert(out, ui.row({ key = "strip-tools", gap = 6, align = "center" }, {
        text(string.format("%s %d", tr("strip.button"), picked), { fontWeight = "bold", flexGrow = 1 }),
        tool("left", "chevron-left", picked > 1, function() move(-1) end),
        tool("right", "chevron-right", picked < #list, function() move(1) end),
        tool("add", "plus", #list < MAX_BUTTONS, function()
            table.insert(list, picked + 1, { type = "launcher", value = "", label = "", icon = "" })
            rearranged(picked + 1)
        end),
        tool("remove", "trash", #list > MIN_BUTTONS, function()
            table.remove(list, picked)
            rearranged(math.min(picked, #list))
        end),
    }))

    local id = "strip" .. picked
    actionRows(id, tr("strip.action"), b, out)
    if b.type == "command" then table.insert(out, hint(tr("strip.command_note"))) end
    table.insert(out, field(id .. "label", tr("strip.label"), b, "label", tr("tap." .. b.type)))

    table.insert(out, text(tr("strip.icon")))
    local rows, icons = {}, {}
    for i, name in ipairs(ICONS) do
        local chosen = b.icon == name
        table.insert(icons, ui.button({ key = "icon-" .. i, glyph = S.buttonIcon({ type = b.type, icon = name }), controlSize = "sm",
            variant = chosen and "primary" or "ghost", tooltip = name == "" and tr("automatic") or name,
            onClick = function()
                b.icon = name
                save()
            end }))
        if #icons == 13 or i == #ICONS then
            table.insert(rows, ui.row({ key = "icons-" .. i, gap = 2 }, icons))
            icons = {}
        end
    end
    table.insert(out, ui.column({ key = "icons", gap = 2 }, rows))

    table.insert(out, ui.separator({}))
    table.insert(out, choice(tr("strip.edge"), { "top", "bottom" }, s.edge, function(v) return tr("zone." .. v) end,
        function(v) s.edge = v end, tr("strip.edge_note")))
    table.insert(out, slider(tr("strip.size"), s, "size", 3, 35, 1, 100, "%", tr("edge_size_note")))
    return out
end

local function modifier(label, name, note)
    local f, list = cfg.feel, copy(MODIFIERS)
    if indexOf(list, f[name]) == 0 and f[name] ~= "" then table.insert(list, f[name]) end
    return choice(label, list, f[name], function(v) return v == "" and tr("nothing") or v end, function(v) f[name] = v end, note)
end

local function feelTab()
    local f = cfg.feel
    return {
        heading(tr("feel_slide")),
        slider(tr("travel"), f, "travel", 20, 150, 5, 100, "%", tr("travel_note")),
        slider(tr("steps"), f, "steps", 5, 100, 1, 1, "", tr("steps_note")),
        slider(tr("threshold"), f, "threshold", 0.5, 10, 0.5, 100, "%", tr("threshold_note")),
        toggle(tr("osd"), f, "osd"),
        ui.separator({}),
        heading(tr("feel_fine")),
        modifier(tr("fine_modifier"), "fine_modifier", tr("fine_note")),
        slider(tr("fine_multiplier"), f, "fine_multiplier", 1, 10, 1, 1, "×"),
        ui.separator({}),
        heading(tr("feel_accidents")),
        hint(info.keyboard == false and tr("no_keyboard") or tr("accidents_note")),
        modifier(tr("require_modifier"), "require_modifier", tr("require_note")),
        toggle(tr("palm"), f, "palm_rejection"),
        toggle(tr("typing"), f, "ignore_while_typing"),
        ui.separator({}),
        heading(tr("feel_taps")),
        slider(tr("tap_ms"), f, "tap_ms", 80, 600, 10, 1, " ms"),
        slider(tr("double_tap_ms"), f, "double_tap_ms", 120, 800, 10, 1, " ms", tr("double_tap_note")),
        slider(tr("hold_ms"), f, "hold_ms", 250, 2000, 50, 1, " ms"),
    }
end

local function profilesTab()
    local out = { heading(tr("presets")), hint(tr("presets_note")) }
    for _, p in ipairs(PRESETS) do
        table.insert(out, row(tr("preset." .. p), ui.button({ key = "preset-" .. p, text = tr("use"), controlSize = "sm", variant = "outline",
            onClick = function() send("preset", { p }, true) end }), tr("preset_note." .. p)))
    end
    table.insert(out, ui.separator({}))
    table.insert(out, heading(tr("profiles")))
    local function saveProfile()
        local name = noctalia.string.trim(typed.profile or "")
        if name ~= "" then
            seed = seed + 1
            send("profile", { "save", name })
        end
    end
    table.insert(out, ui.row({ gap = 8, align = "center" }, {
        ui.input({ key = "profile-" .. seed, placeholder = tr("profile_name"), flexGrow = 1, controlSize = "sm",
            onChange = function(v) typed.profile = v end, onSubmit = saveProfile }),
        ui.button({ key = "profile-save", text = tr("save_current"), glyph = "device-floppy", controlSize = "sm", onClick = saveProfile }),
    }))
    for _, name in ipairs(info.profiles or {}) do
        table.insert(out, ui.row({ key = "profile-row-" .. name, gap = 8, align = "center" }, {
            text(name, { flexGrow = 1 }),
            ui.button({ key = "load-" .. name, text = tr("use"), controlSize = "sm", variant = "outline",
                onClick = function() send("profile", { "load", name }, true) end }),
            ui.button({ key = "delete-" .. name, glyph = "trash", controlSize = "sm", variant = "ghost", tooltip = tr("delete"),
                onClick = function() send("profile", { "delete", name }) end }),
        }))
    end
    if #(info.profiles or {}) == 0 then table.insert(out, hint(tr("no_profiles"))) end
    return out
end

local function moreTab()
    local function blockApp(app)
        app = noctalia.string.trim(app or "")
        for _, a in ipairs(cfg.disabled_apps) do
            if a == app then return end
        end
        if app ~= "" then
            table.insert(cfg.disabled_apps, app)
            typed.app = nil
            seed = seed + 1
            save()
        end
    end
    local out = {
        heading(tr("apps")), hint(tr("apps_note")),
        ui.row({ gap = 8, align = "center" }, {
            ui.input({ key = "app-" .. seed, placeholder = tr("app_id"), flexGrow = 1, controlSize = "sm",
                onChange = function(v) typed.app = v end, onSubmit = function() blockApp(typed.app) end }),
            ui.button({ key = "app-add", glyph = "plus", controlSize = "sm", tooltip = tr("add"), onClick = function() blockApp(typed.app) end }),
        }),
    }
    local blocked = {}
    for i, app in ipairs(cfg.disabled_apps) do
        blocked[app] = true
        table.insert(out, ui.row({ key = "blocked-" .. app, gap = 8, align = "center" }, {
            text(app, { flexGrow = 1 }),
            ui.button({ key = "unblock-" .. app, glyph = "x", controlSize = "sm", variant = "ghost", tooltip = tr("remove"),
                onClick = function()
                    table.remove(cfg.disabled_apps, i)
                    save()
                end }),
        }))
    end
    for _, app in ipairs(windows) do
        if not blocked[app] then
            table.insert(out, ui.button({ key = "open-" .. app, text = app, glyph = "plus", controlSize = "sm", variant = "ghost",
                contentAlign = "start", tooltip = tr("open_now"), onClick = function() blockApp(app) end }))
        end
    end
    table.insert(out, ui.separator({}))
    table.insert(out, heading(tr("system")))
    local lights = { "auto" }
    for _, b in ipairs(info.backlights or {}) do table.insert(lights, b) end
    table.insert(out, choice(tr("backlight"), lights, cfg.backlight, function(v) return v == "auto" and tr("automatic") or v end,
        function(v) cfg.backlight = v end))
    table.insert(out, row(tr("service"), ui.row({ gap = 6 }, {
        ui.button({ key = "restart", text = tr("restart"), controlSize = "sm", variant = "outline", onClick = function() send("restart") end }),
        ui.button({ key = "stop", text = tr("stop"), controlSize = "sm", variant = "destructive", onClick = function() send("unit", { "stop" }) end }),
    }), tr("service_note")))
    table.insert(out, row(tr("check"), ui.button({ key = "check", text = tr("run_check"), controlSize = "sm", variant = "outline",
        onClick = function()
            checkText = tr("checking")
            waitingFor = "doctor"
            S.send("doctor")
            render()
        end })))
    if checkText then table.insert(out, text(checkText, { fontSize = 11, fontFamily = "monospace" })) end
    return out
end

-- Layout -------------------------------------------------------------------

local function notice(title, body, button)
    return ui.column({ flexGrow = 1, align = "center", justify = "center", gap = 10, padding = 40 }, {
        ui.glyph({ name = "hand-finger", size = 40, color = "primary" }),
        text(title, { fontSize = 16, fontWeight = "bold" }),
        text(body, { color = "on_surface_variant", textAlign = "center", maxWidth = 520 }),
        button or ui.spacer({}),
    })
end

-- Shown until the bundled service is in place.
local function setupProblem()
    local retry = ui.button({ key = "retry", text = tr("retry"), glyph = "refresh", variant = "outline", onClick = function()
        info = {}
        S.send("setup")
        render()
    end })
    local command = nil
    if info.setup == "evdev" then
        for _, m in ipairs(PACKAGES) do
            if noctalia.commandExists(m[1]) then
                command = m[2]
                break
            end
        end
    end
    local buttons = { retry }
    if command then
        table.insert(buttons, 1, ui.button({ key = "install-evdev", text = tr("open_terminal"), glyph = "terminal-2", variant = "primary",
            onClick = function() noctalia.runInTerminal(command) end }))
    end
    local body = tr("setup." .. info.setup)
    if command then body = body .. "\n\n" .. command end
    if info.setup == "other" and (info.detail or "") ~= "" then body = body .. "\n\n" .. info.detail end
    return notice(tr("setup.title"), body, ui.row({ gap = 8 }, buttons))
end

-- Most people cannot use input devices directly until root allows it once.
-- Root gets these literal commands, never a file that other programs could change.
local ACCESS_COMMAND = table.concat({
    "printf '%s\\n'",
    [['SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_INPUT_TOUCHPAD}=="1", TAG+="uaccess"']],
    [['SUBSYSTEM=="input", KERNEL=="event*", ATTRS{name}=="EdgeGlide virtual*", TAG+="uaccess"']],
    [['KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"']],
    "| sudo tee /etc/udev/rules.d/70-edgeglide.rules",
    "&& echo uinput | sudo tee /etc/modules-load.d/edgeglide.conf",
    "&& sudo modprobe uinput && sudo udevadm control --reload",
    "&& sudo udevadm trigger --action=change --subsystem-match=input",
    "&& sudo udevadm trigger --action=change --subsystem-match=misc --sysname-match=uinput",
}, " ")

local function accessNotice()
    local command = ACCESS_COMMAND
    return notice(tr("access.title"), tr("access.body") .. "\n\n" .. command, ui.row({ gap = 8 }, {
        ui.button({ key = "grant", text = tr("open_terminal"), glyph = "terminal-2", variant = "primary",
            onClick = function() noctalia.runInTerminal(command .. "; printf 'Press Enter to close. '; read -r _") end }),
        ui.button({ key = "recheck", text = tr("retry"), glyph = "refresh", variant = "outline", onClick = function() S.send("refresh") end }),
    }))
end

local function leftSide()
    local state = status.state or "stopped"
    local lines = {
        map(),
        ui.row({ gap = 8, align = "center" }, {
            ui.box({ width = 8, height = 8, radius = 4, fill = state == "running" and "primary" or state == "waiting" and "error" or "outline" }),
            text(tr("state." .. state), { flexGrow = 1 }),
        }),
    }
    if state == "stopped" then
        table.insert(lines, ui.button({ key = "start", text = tr("start"), glyph = "player-play", variant = "primary",
            onClick = function() send("unit", { "start" }) end }))
    end
    for _, s in ipairs({ status.message or "", status.device or "" }) do
        if s ~= "" then table.insert(lines, text(s, { fontSize = 11, color = "on_surface_variant", maxWidth = 300, maxLines = 3 })) end
    end
    local problem = message and not message.ok and message.text or (info.error or "") ~= "" and info.error or status.error or ""
    if problem ~= "" then
        table.insert(lines, ui.column({ key = "problem", padding = 8, radius = 8, fill = "error/0.15" }, {
            text(problem, { fontSize = 11, color = "error", maxWidth = 280, maxLines = 6 }),
        }))
    end
    if undo then
        table.insert(lines, ui.button({ key = "undo", text = tr("undo"), glyph = "arrow-back-up", variant = "outline", controlSize = "sm",
            onClick = function()
                cfg, undo, typed, seed = undo, nil, {}, seed + 1
                save()
            end }))
    end
    table.insert(lines, ui.spacer({ flexGrow = 1 }))
    table.insert(lines, hint(tr("tip")))
    return ui.column({ width = 300, gap = 10 }, lines)
end

render = function()
    local header = ui.row({ gap = 10, align = "center" }, {
        ui.glyph({ name = "hand-finger", size = 20, color = "primary" }),
        text(tr("title"), { fontSize = 17, fontWeight = "bold", flexGrow = 1 }),
        ui.toggle({ key = "master", checked = cfg ~= nil and cfg.enabled, enabled = cfg ~= nil, onChange = function(v)
            cfg.enabled = v == "true"
            save()
        end }),
        ui.button({ key = "close", glyph = "x", variant = "ghost", controlSize = "sm", onClick = function() panel.close() end }),
    })
    local body
    if info.setup then
        body = setupProblem()
    elseif info.access == "permission" then
        body = accessNotice()
    elseif not cfg then
        body = notice(tr("loading"), "")
    else
        local content = tab == "zone" and zoneTab() or tab == "strip" and stripTab() or tab == "feel" and feelTab() or tab == "profiles" and profilesTab() or moreTab()
        local options = {}
        for i, t in ipairs(TABS) do options[i] = { label = tr("tab." .. t), value = t } end
        body = ui.row({ flexGrow = 1, gap = 18 }, {
            leftSide(),
            ui.column({ flexGrow = 1, gap = 10 }, {
                ui.segmented({ key = "tabs", options = options, selectedIndex = indexOf(TABS, tab), onChange = function(_, v)
                    tab = v
                    render()
                end }),
                ui.scroll({ key = "scroll-" .. tab, flexGrow = 1, gap = 10, padding = 4 }, content),
            }),
        })
    end
    panel.render(ui.column({ flexGrow = 1, gap = 14, padding = 16 }, { header, body }))
end

-- Updates ------------------------------------------------------------------

noctalia.state.watch(S.INFO, function(v)
    info = v or {}
    -- Settings replaced from outside (a preset, a profile, the command line).
    if info.config and not saving then cfg, seed = copy(info.config), seed + 1 end
    render()
end)

noctalia.state.watch(S.RESULT, function(v)
    saving = false
    if waitingFor == "doctor" then
        waitingFor, checkText = nil, v.text
    else
        message = v
    end
    render()
end)

noctalia.state.watch(S.STATUS, function(v)
    status = v or {}
    if status.count ~= flash.count then
        flash = { count = status.count, zone = status.zone ~= "" and status.zone or nil, half = status.half, text = status.text, ticks = 0 }
    end
    render()
end)

-- Clear the highlight a moment after the last gesture.
function update()
    if flash.zone then
        flash.ticks = flash.ticks + 1
        if flash.ticks >= 2 then
            flash = { count = flash.count }
            render()
        end
    end
end

function onOpen()
    noctalia.state.set(S.OPEN, true)
    panel.setWantsSecondTicks(true)
    typed, message, checkText, waitingFor = {}, nil, nil, nil
    S.send("refresh")
    render()
    noctalia.runAsync({ "niri", "msg", "-j", "windows" }, function(r)
        local ok, list = pcall(noctalia.json.decode, r.stdout or "")
        local seen = {}
        windows = {}
        for _, w in ipairs(ok and type(list) == "table" and list or {}) do
            if type(w.app_id) == "string" and w.app_id ~= "" and not seen[w.app_id] then
                seen[w.app_id] = true
                table.insert(windows, w.app_id)
            end
        end
        table.sort(windows)
        render()
    end)
end

function onClose()
    noctalia.state.set(S.OPEN, false)
end
