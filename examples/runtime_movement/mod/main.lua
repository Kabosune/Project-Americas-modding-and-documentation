-- ViceMenu 0.9.0. One bounded, manually armed position trace.
local page = vh.page("Movement positions")
local run
local function status(text)
    pcall(vh.notify, "Movement: " .. text)
end

local function stop(reason)
    local r = run
    run = nil
    if not r then return end
    if #r.rows == 1 then
        status(reason .. ", no samples. File unchanged.")
        return
    end
    local ok = pcall(function()
        vh.write_file("positions.tsv", table.concat(r.rows))
    end)
    status(reason .. (ok and (", saved " .. (#r.rows - 1) .. " positions.") or ", save failed."))
end

page:action("Start recording", function()
    if run then return end
    local ok, version = pcall(vh.version)
    if not ok or version ~= "0.9.0" then
        status("Requires ViceHook 0.9.0.")
        return
    end
    run = {seq = 0, segment = 0, rows = {"segment\tcallback\tuptime_ms\tx\ty\tz\n"}}
    status("Recording. Stop replaces positions.tsv.")
end)
page:action("Stop and save", function() stop("Stopped") end)

local function finite(v)
    return type(v) == "number" and v > -math.huge and v < math.huge
end

local function sample(r)
    local ms = vh.ticks()
    if math.type(ms) ~= "integer" or ms < 0 then error("invalid clock") end
    local ped = vh.native("PLAYER::PLAYER_PED_ID")
    if not ped or vh.native("ENTITY::DOES_ENTITY_EXIST", ped) ~= true
        or vh.native("ENTITY::IS_ENTITY_DEAD", ped) ~= false
        or vh.native("PED::IS_PED_ON_FOOT", ped) ~= true then
        r.ped = nil
        return
    end
    local p = vh.native("ENTITY::GET_ENTITY_COORDS", ped, true)
    if type(p) ~= "table" or not finite(p.x) or not finite(p.y) or not finite(p.z) then
        r.ped = nil
        return
    end
    if ped ~= r.ped or ms <= r.ms or ms - r.ms > 250 then
        r.segment = r.segment + 1
    end
    r.ped, r.ms = ped, ms
    r.rows[#r.rows + 1] = string.format("%d\t%d\t%d\t%.9g\t%.9g\t%.9g\n",
        r.segment, r.seq, ms, p.x, p.y, p.z)
end

vh.on_frame(function()
    if not run then return end
    run.seq = run.seq + 1
    if not pcall(sample, run) then
        stop("Read error")
    elseif run.seq >= 1800 then
        stop("Callback limit")
    end
end)
