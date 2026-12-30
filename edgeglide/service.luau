--!nonstrict
-- The only entry that talks to the edgeglide program. Commands run one at a
-- time; waiting saves collapse into the newest one.
local S = require("./lib/shared.luau")

local queue = {}
local busy = false
local statusPath = (noctalia.getenv("XDG_RUNTIME_DIR") or "") .. "/edgeglide/status.json"
local lastRaw = nil
local refresh

local home = noctalia.getenv("HOME") or ""
local dataDir = noctalia.getenv("XDG_DATA_HOME")
if not dataDir or dataDir == "" then dataDir = home .. "/.local/share" end
local program = home .. "/.local/bin/edgeglide"
local installed = dataDir .. "/edgeglide" -- where setup.sh puts the bundled program

local configDir = noctalia.getenv("XDG_CONFIG_HOME")
if not configDir or configDir == "" then configDir = home .. "/.config" end
local configPath = configDir .. "/edgeglide/config.json"

-- setup.sh exit codes that the panel can explain.
local SETUP_PROBLEMS = { [4] = "evdev", [5] = "name", [6] = "systemd" }
-- After a failed setup only another setup may run.
local ready = false

local function readStatus()
    local raw = noctalia.fileExists(statusPath) and noctalia.readFile(statusPath) or ""
    if raw == lastRaw then return end
    lastRaw = raw
    local ok, data = pcall(noctalia.json.decode, raw)
    noctalia.state.set(S.STATUS, ok and type(data) == "table" and data or { state = "stopped" })
end

local function nextJob()
    if busy or #queue == 0 then return end
    local job = table.remove(queue, 1)
    if not ready and not job.setup then
        if job.draft then noctalia.removeFile(job.draft) end
        return nextJob()
    end
    local argv = job.argv or { program }
    for _, a in ipairs(job.args or {}) do table.insert(argv, a) end
    busy = true
    local started = noctalia.runAsync(argv, function(r)
        busy = false
        readStatus()
        job.done(r)
        nextJob()
    end, job.timeout or 15000)
    if not started then
        busy = false
        noctalia.state.set(S.RESULT, { id = job.id, ok = false, text = noctalia.tr("error_start") })
    end
end

local function add(job)
    table.insert(queue, job)
    nextJob()
end

refresh = function()
    add({
        args = { "info" },
        done = function(r)
            local ok, info = pcall(noctalia.json.decode, r.stdout or "")
            if r.exitCode == 0 and ok and type(info) == "table" then
                noctalia.state.set(S.INFO, info)
            else
                noctalia.state.set(S.RESULT, { ok = false, text = noctalia.string.trim(r.stderr or "") })
            end
        end,
    })
end

local tried = nil -- the bundled version last handed to setup.sh

local function versionIn(folder)
    local path = folder .. "/edgeglide/__init__.py"
    return noctalia.fileExists(path) and noctalia.readFile(path) or nil
end

-- Install or update the bundled service. Quick and silent when nothing changed.
local function setup(start)
    tried = versionIn(noctalia.pluginDir() .. "/helper")
    local argv = { "sh", noctalia.pluginDir() .. "/helper/setup.sh", "install" }
    if start then table.insert(argv, "--start") end
    add({
        setup = true,
        argv = argv,
        timeout = 60000,
        done = function(r)
            ready = r.exitCode == 0
            if ready then
                refresh()
            else
                local detail = noctalia.string.trim(r.stderr or "")
                noctalia.state.set(S.INFO, { setup = SETUP_PROBLEMS[r.exitCode] or "other", detail = detail })
            end
        end,
    })
end

local function report(id, reload)
    return function(r)
        local text = r.exitCode == 0 and r.stdout or r.stderr
        if not text or text == "" then text = r.stdout end
        text = noctalia.string.trim(text or ""):gsub("^edgeglide: ", "")
        noctalia.state.set(S.RESULT, { id = id, ok = r.exitCode == 0, text = text })
        if reload then refresh() end
    end
end

local function save(cfg, id)
    for i = #queue, 1, -1 do
        if queue[i].draft then noctalia.removeFile(table.remove(queue, i).draft) end
    end
    local draft = noctalia.pluginDataDir() .. "/draft-" .. id .. ".json"
    local text = noctalia.json.encode(cfg)
    if not text or not noctalia.writeFile(draft, text) then
        noctalia.state.set(S.RESULT, { id = id, ok = false, text = noctalia.tr("error_draft") })
        return
    end
    local finish = report(id, false)
    add({
        draft = draft,
        args = { "apply", draft },
        done = function(r)
            noctalia.removeFile(draft)
            finish(r)
        end,
    })
end

-- What the panel may ask for. Everything except `save` maps to one command.
local CLI = { toggle = true, on = true, off = true, preset = true, profile = true, ["do"] = true, doctor = true }

local function handle(cmd)
    if type(cmd) ~= "table" then return end
    if cmd.action == "refresh" then
        refresh()
    elseif cmd.action == "save" then
        save(cmd.args, cmd.id)
    elseif cmd.action == "setup" then
        setup(false)
    elseif cmd.action == "unit" then
        -- "start" also turns on starting at login; "stop" turns both off.
        local verb = cmd.args[1] == "stop" and "disable" or "enable"
        add({ argv = { "systemctl", "--user", verb, "--now", "edgeglide.service" }, done = report(cmd.id, true) })
    elseif cmd.action == "restart" then
        add({ argv = { "systemctl", "--user", "restart", "edgeglide.service" }, done = report(cmd.id, true) })
    elseif CLI[cmd.action] then
        local args = { cmd.action }
        for _, a in ipairs(cmd.args) do table.insert(args, a) end
        add({ args = args, done = report(cmd.id, cmd.action ~= "do" and cmd.action ~= "doctor") })
    end
end

noctalia.state.watch(S.COMMAND, handle)

-- Quick updates only while someone is looking.
noctalia.state.watch(S.OPEN, function(open)
    noctalia.setUpdateInterval(open and 200 or 2000)
end)

-- Noctalia does not always restart this script after a plugin update, so look
-- now and then whether a new program has arrived.
local ticks = 0

function update()
    readStatus()
    ticks = ticks + 1
    if ticks % 15 == 0 then
        local bundled = versionIn(noctalia.pluginDir() .. "/helper")
        if bundled and bundled ~= tried and bundled ~= versionIn(installed) then setup(false) end
    end
end

-- The service belongs to the plugin: it comes and goes with it.
function onEnable()
    setup(true)
end

function onExit(_signal, reason)
    if reason == "disable" then
        noctalia.runAsync({ "systemctl", "--user", "disable", "--now", "edgeglide.service" })
    elseif reason == "uninstall" then
        -- The installed copy, because the plugin's own folder may already be gone.
        noctalia.runAsync({ "sh", installed .. "/setup.sh", "remove" })
    end
end

-- The program says where the finger is on the button strip. The buttons come
-- from the settings file, which it has just used itself.
local function showStrip(index, done)
    local ok, cfg = pcall(noctalia.json.decode, noctalia.readFile(configPath) or "")
    local s = ok and type(cfg) == "table" and cfg.strip
    if not s then return end
    noctalia.layer.configure(S.STRIP, { anchors = { s.edge } })
    noctalia.state.set(S.STRIP, { index = index, done = done, buttons = s.buttons })
    noctalia.layer.show(S.STRIP)
end

-- `noctalia msg plugin viksit-garg/edgeglide:link all toggle`
function onIpc(event, payload)
    if event == "strip-show" or event == "strip-run" then
        return showStrip(tonumber(payload) or 0, event == "strip-run")
    elseif event == "strip-hide" then
        return noctalia.layer.hide(S.STRIP)
    end
    if event == "toggle" or event == "on" or event == "off" then
        handle({ action = event, args = {}, id = "ipc" })
    end
end

noctalia.setUpdateInterval(2000)
readStatus()
setup(false)
