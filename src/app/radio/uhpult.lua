-- FPV Uhyliant: every channel of the radio to the ground station over USB.
-- On the radio: SD card SCRIPTS/FUNCTIONS/uhpult.lua; Radio setup -> Hardware -> USB-VCP = LUA;
-- Global functions -> ON -> Lua Script -> uhpult; connect USB as "USB Serial (VCP)".
-- Frame: "UP", count, count x int16 little-endian (the channel's output, -1024..1024 = 100%), sum of bytes.
-- Then "US", 4, the four sticks as they are (ail, ele, thr, rud; same int16 and sum): the station learns from
-- them which channel each stick drives, whatever the radio's channel order (owner, 2026-12-08: RETA radios).
-- First of all "UI", its length, text, sum: the radio's model and the number the station wrote beside this script. The
-- switch actions are kept by it, so they never act on another radio. No number, no "UI".
local COUNT = 32
local STICKS = { "ail", "ele", "thr", "rud" }
local NUMBER = "/SCRIPTS/FUNCTIONS/uhpult.id"

local function frame(tag, values)
  local parts = { tag, string.char(#values) }
  local sum = #values
  for i = 1, #values do
    local v = math.floor(values[i] or 0)
    if v < -2048 then v = -2048 elseif v > 2047 then v = 2047 end
    if v < 0 then v = v + 65536 end
    local lo = v % 256
    local hi = math.floor(v / 256)
    parts[#parts + 1] = string.char(lo, hi)
    sum = (sum + lo + hi) % 256
  end
  parts[#parts + 1] = string.char(sum)
  return table.concat(parts)
end

local function name()
  local file = io and io.open(NUMBER, "r")
  if not file then return "" end
  local number = io.read(file, 16)
  io.close(file)
  if type(number) ~= "string" or #number ~= 16 then return "" end
  local _, model = getVersion()
  local text = string.lower(string.sub(tostring(model), 1, 24)) .. " " .. number
  local sum = #text
  for i = 1, #text do
    sum = sum + string.byte(text, i)
  end
  return "UI" .. string.char(#text) .. text .. string.char(sum % 256)
end

local NAME = name()

local function run()
  local out = {}
  for i = 0, COUNT - 1 do
    out[#out + 1] = getOutputValue(i) or 0
  end
  local sticks = {}
  for i = 1, #STICKS do
    sticks[i] = getValue(STICKS[i]) or 0
  end
  serialWrite(NAME .. frame("UP", out) .. frame("US", sticks))
end

return { run = run }
