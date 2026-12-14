-- Run from examples/runtime_movement/. All host output stays in memory.
local actions, frame, notices = {}, nil, {}
local version, ms, ped, pos = "0.9.0", 100, {}, {x=1.25, y=-2, z=3}
local exists, dead, foot = true, false, true
local reads, writes, data = 0, 0, nil
local failRead, failWrite
vh = {
    page = function() return {action=function(_, label, fn) actions[label]=fn end} end,
    on_frame = function(fn) frame=fn end,
    notify = function(s) notices[#notices+1]=s end,
    version = function() return version end,
    ticks = function() reads=reads+1 return ms end,
    write_file = function(name, s)
        writes=writes+1
        assert(name=="positions.tsv" and not failWrite)
        data=s
    end,
    native = function(name, entity, flag)
        if failRead then error("native failed") end
        if name=="PLAYER::PLAYER_PED_ID" then return ped end
        assert(entity and entity==ped)
        if name=="ENTITY::DOES_ENTITY_EXIST" then return exists end
        if name=="ENTITY::IS_ENTITY_DEAD" then return dead end
        if name=="PED::IS_PED_ON_FOOT" then return foot end
        assert(name=="ENTITY::GET_ENTITY_COORDS" and flag==true and exists and not dead and foot)
        return pos
    end
}
dofile("mod/main.lua")
local start, stop = actions["Start recording"], actions["Stop and save"]
frame(); stop()
version="0.8.0"; start(); frame()
assert(reads==0 and writes==0)
version="0.9.0"; start(); frame(); start()
ms=350; pos.z=4; frame()
frame() -- equal timestamp
ms=349; frame()
ms=600; frame()
ped={}; ms=615; frame()
ped=nil; frame()
ped={}; exists=false; frame()
exists=true; dead=true; frame()
dead=false; foot=false; frame()
foot=true; pos.z=0/0; frame()
pos.z=math.huge; frame()
pos.z=5; ms=630; frame()
assert(writes==0)
stop(); stop(); frame()
assert(reads==13 and writes==1)
assert(data==([[segment callback uptime_ms x y z
1 1 100 1.25 -2 3
1 2 350 1.25 -2 4
2 3 350 1.25 -2 4
3 4 349 1.25 -2 4
4 5 600 1.25 -2 4
5 6 615 1.25 -2 4
6 13 630 1.25 -2 5
]]):gsub(" ", "\t"))
start(); frame(); failRead=true; frame(); frame()
assert(writes==2 and reads==15 and notices[#notices]:find("Read error"))
failRead=false; failWrite=true; start(); frame(); stop(); frame()
assert(writes==3 and reads==16 and notices[#notices]:find("save failed"))
failWrite=false; ms=nil; start(); frame(); frame()
assert(reads==17 and writes==3)
ms=100; start()
for i=1,1801 do ms=ms+16; frame() end
assert(reads==1817 and writes==4 and data:find("1\t1800\t28900\t"))
ped=nil; start()
for i=1,1801 do frame() end
assert(reads==3617 and writes==4)
print(_VERSION, "recorder mock passed")
