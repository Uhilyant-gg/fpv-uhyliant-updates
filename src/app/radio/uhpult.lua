-- FPV Uhyliant: every channel of the radio to the ground station over USB.
-- On the radio: SD card SCRIPTS/FUNCTIONS/uhpult.lua; Radio setup -> Hardware -> USB-VCP = LUA;
-- Global functions -> ON -> Lua Script -> uhpult; connect USB as "USB Serial (VCP)".
-- Frame: "UP", count, count x int16 little-endian (the channel's output, -1024..1024 = 100%), sum of bytes.
local COUNT = 32

local function run()
  local parts = { "UP", string.char(COUNT) }
  local sum = COUNT
  for i = 0, COUNT - 1 do
    local v = math.floor(getOutputValue(i) or 0)
    if v < -2048 then v = -2048 elseif v > 2047 then v = 2047 end
    if v < 0 then v = v + 65536 end
    local lo = v % 256
    local hi = math.floor(v / 256)
    parts[#parts + 1] = string.char(lo, hi)
    sum = (sum + lo + hi) % 256
  end
  parts[#parts + 1] = string.char(sum)
  serialWrite(table.concat(parts))
end

return { run = run }
