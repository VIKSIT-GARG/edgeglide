-- A strict stand-in for Noctalia: runs the plugin's entries under LuaJIT,
-- rejects anything the 5.8 docs do not list, then presses controls at random.
-- Usage: luajit plugin_host.lua <plugin dir> <seed>; prints one JSON config per save.
local dir, seed = arg[1], tonumber(arg[2])
math.randomseed(seed)
local data = dofile(arg[3]) -- { tr = {flat strings}, info = {...} }

local function words(s) local t = {} for w in s:gmatch("%S+") do t[w] = true end return t end
local COMMON = words("key width height flexGrow opacity visible translateX translateY scale scaleX scaleY rotation")
local FLEX = "gap padding paddingH paddingV align justify fill radius border borderWidth minWidth minHeight "
local PROPS = {
    column = words(FLEX .. "clip onClick onHover tooltip"), row = words(FLEX .. "clip onClick onHover tooltip"),
    scroll = words(FLEX .. "stickToBottom onScroll scrollToBottomRev revealKey"),
    label = words("text fontSize color fontWeight fontFamily baseline maxWidth maxLines textAlign shadow"),
    glyph = words("name size color"), box = words("fill radius border borderWidth softness onClick onHover tooltip"),
    separator = words("thickness color spacing orientation"), spacer = {},
    button = words("text glyph fontSize glyphSize variant contentAlign controlSize tooltip enabled selected onClick onRightClick onHover"),
    toggle = words("checked enabled onChange"), slider = words("min max step value controlSize enabled onChange onDragEnd"),
    select = words("options selectedIndex placeholder controlSize enabled onChange"), segmented = words("options selectedIndex enabled onChange"),
    input = words("value placeholder fontSize controlSize password multiline submitOnEnter frameVisible focus selectAll enabled onChange onSubmit"),
}
local TYPES = { text = "string", placeholder = "string", tooltip = "string", value_input = "string", checked = "boolean", enabled = "boolean",
    selectedIndex = "number", width = "number", height = "number", min = "number", max = "number", step = "number" }

local function json(v)
    if type(v) == "string" then return string.format("%q", v):gsub("\\\n", "\\n") end
    if type(v) ~= "table" then return tostring(v) end
    local out = {}
    if #v > 0 then for i, x in ipairs(v) do out[i] = json(x) end return "[" .. table.concat(out, ",") .. "]" end
    for k, x in pairs(v) do out[#out + 1] = json(tostring(k)) .. ":" .. json(x) end
    return "{" .. table.concat(out, ",") .. "}"
end
local function copy(v) if type(v) ~= "table" then assert(type(v) ~= "function", "function in shared state") return v end
    local o = {} for k, x in pairs(v) do o[k] = copy(x) end return o end

local installed = false
local store, watchers, files, jobs, saves = {}, {}, {}, {}, 0
local INFO, STATUS, CONFIG = "<info>", "<status>", "<config>"
local strip = nil -- the layer on screen, if any
local LAYER = words("anchors margins width height output layer keyboard clickThrough exclusiveZone")
local entry
local statusCount = 0

entry = function(file)
    local env = setmetatable({}, { __index = _G })
    env._G = env
    env.noctalia = setmetatable({
        state = {
            set = function(k, v) store[k] = copy(v) for _, w in ipairs(watchers[k] or {}) do w(copy(v)) end end,
            get = function(k) return copy(store[k]) end,
            watch = function(k, f) watchers[k] = watchers[k] or {} table.insert(watchers[k], function(v) if not env.dead then f(v) end end) end,
        },
        json = { encode = function(v) return json(v) end, decode = function(s)
            if s == INFO then return copy(data.info) end
            if s == CONFIG then return copy(data.info.config) end
            if s == "<denied>" then local i = copy(data.info) i.access = "permission" return i end
            if s == STATUS then
                local zones = { "left", "top_right", "" }
                return { state = ({ "running", "off", "waiting" })[math.random(3)], message = "", device = "Pad", zone = zones[math.random(3)], half = "first",
                    text = "45%", error = math.random() < 0.2 and "oops" or "", count = statusCount }
            end
            if s == "<windows>" then return { { app_id = "mpv" }, { app_id = "firefox" }, { app_id = "mpv" }, { app_id = nil } } end
            error("bad json")
        end },
        string = { trim = function(s) return (s:gsub("^%s+", ""):gsub("%s+$", "")) end },
        tr = function(k) return data.tr[k] or error("missing text: " .. k, 2) end,
        nowMs = function() return 1 end, getenv = function(k) return "/env/" .. k end,
        getConfig = function(k) return ({ glyph = "hand-finger", show_last = true })[k] end,
        pluginDir = function() return "/plugin" end, runInTerminal = function(c) assert(type(c) == "string") end,
        commandExists = function() return true end, fileExists = function(p) return p:find("status.json", 1, true) ~= nil or files[p] ~= nil end,
        layer = {
            show = function(id) assert(id == "strip") if not strip then strip = { entry("strip.luau") } end end,
            hide = function(id) assert(id == "strip") if strip then strip[1].dead, strip = true, nil end end,
            configure = function(id, p) assert(id == "strip") for k in pairs(p) do assert(LAYER[k], k) end end,
        },
        readFile = function(p) if p:find("config.json", 1, true) then return CONFIG end if files[p] then return files[p] end statusCount = statusCount + math.random(0, 1) return STATUS, nil end, -- raw text always "changes" below
        writeFile = function(p, s) files[p] = s return true end, removeFile = function(p) assert(files[p], "removed twice") files[p] = nil end,
        pluginDataDir = function() return "/data" end, setUpdateInterval = function(n) assert(type(n) == "number") end, togglePanel = function() end,
        runAsync = function(argv, cb) jobs[#jobs + 1] = { argv = argv, cb = cb } return true end,
    }, { __index = function(_, k) error("noctalia." .. k .. " is not mocked") end })
    env.require = function(p) local f = assert(loadfile(dir .. "/" .. p:gsub("^%./", ""))) setfenv(f, env) return f() end
    env.ui = setmetatable({}, { __index = function(_, kind)
        local allowed = PROPS[kind] or error("unknown control ui." .. kind)
        return function(props, children)
            for k, v in pairs(props) do
                if not (allowed[k] or COMMON[k]) then error("ui." .. kind .. " has no prop " .. k, 2) end
                if TYPES[k] and type(v) ~= TYPES[k] then error("ui." .. kind .. "." .. k .. " is a " .. type(v), 2) end
            end
            if kind == "input" and type(props.value or "") ~= "string" then error("input value", 2) end
            if props.selectedIndex then assert(props.selectedIndex >= 0 and props.selectedIndex < #props.options, "index out of range") end
            local n = 0
            for i, c in pairs(children or {}) do assert(type(i) == "number" and c.kind, "bad child") n = n + 1 end
            assert(n == #(children or {}), "gap in children")
            return { kind = kind, props = props, children = children or {} }
        end
    end })
    local tree
    env.panel = { render = function(t) tree = t end, close = function() end, setWantsSecondTicks = function() end }
    env.layer = { render = function(t) assert(not env.dead, "drew on a hidden layer") tree = t end, setNeedsFrameTick = function(on) env.ticking = on end }
    env.barWidget = setmetatable({}, { __index = function() return function() end end })
    env.shortcut = env.barWidget
    local f = assert(loadfile(dir .. "/" .. file))
    setfenv(f, env)
    f()
    return env, function() return tree end
end

local setups = 0
local function work()
    while #jobs > 0 do
        local j = table.remove(jobs, 1)
        local a, r = j.argv, { exitCode = 0, stdout = "ok", stderr = "" }
        if a[1] == "niri" then r.stdout = "<windows>"
        elseif a[2] == "info" then
            assert(installed, "asked the program before setting it up")
            r.stdout = math.random() < 0.05 and "<denied>" or INFO
        elseif a[1] == "sh" then
            assert(a[2] == "/plugin/helper/setup.sh" and a[3] == "install")
            setups = setups + 1
            r.exitCode, installed = 0, true
            if math.random() < 0.3 then r.exitCode, r.stderr, installed = math.random(1, 6), "why", false end
        elseif a[2] == "apply" then saves = saves + 1 print(files[a[3]]) end
        if math.random() < 0.1 and a[2] ~= "info" and a[1] ~= "sh" then r.exitCode, r.stderr = 1, "edgeglide: no" end
        j.cb(r)
    end
end

local service = entry("service.luau")
local bar, tile = entry("widget.luau"), entry("shortcut.luau")
local env, tree = entry("panel.luau")
env.onOpen()
work()

local function controls(node, out, keys)
    if node.props.key then
        assert(not keys[node.props.key], "duplicate key " .. node.props.key)
        keys[node.props.key] = true
    end
    if node.props.enabled ~= false then
        for name, f in pairs(node.props) do if type(f) == "function" then out[#out + 1] = { node, name, f } end end
    end
    for _, c in ipairs(node.children) do controls(c, out, keys) end
    return out
end
local TEXT = { "", "ctrl+t", "notify-send \"hi\" 'x'", "mpv", "Work" }
local pressed = {}
for step = 1, 1500 do
    local list = controls(tree(), {}, {})
    table.sort(list, function(a, b) return tostring(a[1].props.key) .. a[2] < tostring(b[1].props.key) .. b[2] end)
    if math.random() < 0.5 then -- the strip has many controls behind one tab, so seek them out
        local own = {}
        for _, c in ipairs(list) do if tostring(c[1].props.key):find("strip", 1, true) or tostring(c[1].props.key):find("^select") then own[#own + 1] = c end end
        if #own > 0 then list = own end
    end
    local node, name, f = unpack(list[math.random(#list)])
    pressed[node.kind .. "." .. name] = true
    local p = node.props
    if name == "onChange" and node.kind == "toggle" then f(tostring(not p.checked))
    elseif name == "onChange" and node.kind == "slider" then f(tostring(p.min + math.random() * (p.max - p.min)))
    elseif name == "onChange" and node.kind == "select" then f(tostring(math.random(0, #p.options - 1)))
    elseif name == "onChange" and node.kind == "segmented" then local i = math.random(#p.options) f(tostring(i - 1), p.options[i].value)
    elseif name == "onChange" then f(TEXT[math.random(#TEXT)])
    else f("") end
    if math.random() < 0.5 then work() end
    if math.random() < 0.1 then service.update() end
    if math.random() < 0.1 then env.update() end
    if math.random() < 0.01 then service.onEnable() end
    if math.random() < 0.02 then bar.onRightClick() tile.onClick() service.onIpc("toggle") end
end
env.onClose()
work()

-- The strip: shown, moved along, chosen, faded out.
local list = data.info.config.strip.buttons
service.onIpc("strip-show", "2")
local function lit() local n = {} for i, c in ipairs(strip[2]().children) do if c.props.fill == "primary" then n[#n + 1] = i end end return table.concat(n, ",") end
assert(#strip[2]().children == #list and lit() == "2")
service.onIpc("strip-show", "3") assert(lit() == "3")
service.onIpc("strip-show", "0") assert(lit() == "" and not strip[1].ticking)
service.onIpc("strip-run", "1") assert(lit() == "1" and strip[1].ticking)
strip[1].onFrameTick(400) assert(strip[2]().props.opacity < 1)
service.onIpc("strip-show", "2") assert(strip[2]().props.opacity == 1 and not strip[1].ticking) -- a new touch during the fade
service.onIpc("strip-run", "2") strip[1].onFrameTick(600) assert(not strip)
service.onIpc("strip-run", "4") assert(lit() == "4") service.onIpc("strip-hide") assert(not strip) -- a tap shows it at once
service.onIpc("strip-show", "1") for _ = 1, 15 do if strip then strip[1].update() end end assert(not strip) -- the program died

for _, k in ipairs({ "toggle.onChange", "slider.onChange", "slider.onDragEnd", "select.onChange", "segmented.onChange", "input.onChange", "input.onSubmit", "button.onClick", "column.onClick" }) do
    assert(pressed[k], "never pressed " .. k)
end
assert(next(files) == nil, "left a draft behind")
assert(saves > 100, "only " .. saves .. " saves")

-- An updated plugin brings its new program along, once, even if this script was not restarted.
local function later() for _ = 1, 40 do service.update() work() end end
local new, old = "/plugin/helper/edgeglide/__init__.py", "/env/XDG_DATA_HOME/edgeglide/edgeglide/__init__.py"
files[new], files[old] = "1", "1"
later()
local before = setups
later() assert(setups == before, "set up again for nothing")
files[new] = "2"
later() assert(setups == before + 1, "missed an update, or kept retrying")
