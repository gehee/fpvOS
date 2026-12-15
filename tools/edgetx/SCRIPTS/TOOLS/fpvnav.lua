local toolName = "TNS|fpvOS Nav|TNE"
-- fpvOS Nav: drive the fpvOS receiver menus from the radio's keys.
-- Setup (wiring, the external RF module): docs/RC_BUTTONS.md in fpvOS.
--
-- The receiver (VRX Pro UART RX) is wired to the external module bay's PPM
-- pin, the module set to PPM (or, on a radio that sends them non-inverted,
-- SBUS on that pin or CRSF on the S.Port pin; the receiver finds which).
-- While this tool is open, each key press is sent as a pulse on CH16:
--
--   RTN           -> BACK    -75%
--   SCROLL LEFT   -> LEFT    -50%
--   PAGE LEFT     -> DOWN    -25%
--   (nothing)     -> idle      0%
--   PAGE RIGHT    -> UP      +25%
--   SCROLL RIGHT  -> RIGHT   +50%
--   SCROLL PRESS  -> ENTER   +75%
--   TELE          -> RECORD +100%
--
-- Levels are 25% apart; -100% is free for a later key. The receiver should
-- take the nearest level (thresholds halfway between).
--
-- A press holds its level for HOLD ticks, then the channel goes back to idle
-- for GAP ticks, so two presses of the same key stay two presses. The
-- receiver acts on each change from idle to a key level. Presses that come
-- faster than that are queued, up to MAX_QUEUE.
--
-- Hold SCROLL PRESS to leave the tool.
--
-- Radio setup (once per model):
--   1. External module: PPM, channel range CH13-CH16 (CH16 last: the
--      receiver reads the frame's last channel). PPM pin to the receiver's
--      RX, GND to GND.
--   2. No mix on CH16, and CH13-CH15 left steady (no mixes either): the
--      receiver finds the PPM frame by its rhythm while they hold still.
--   3. For haptics: the PPM module's telemetry set to S.Port, and the
--      receiver's TX to the bay's S.Port pin. The receiver sends a frame
--      for each beep it plays (as its ALERTS settings have them) and the
--      radio buzzes for it while this tool is open.
--
-- A tool script cannot write a channel itself, so it sets CH16's output
-- offset (OUTPUTS page, its subtrim): with no mix on the channel, the offset
-- is all there is on it. It works on every EdgeTX build, global variables
-- or not. EdgeTX saves the model a few seconds after the last change, so a
-- burst of key presses costs one write.

local CH = 15       -- zero-based: 15 is CH16
local HOLD = 5      -- ticks of 10 ms a key level is held
local GAP = 5       -- ticks of 10 ms of idle between two keys
local MAX_QUEUE = 8

local IDLE, BACK, UP, DOWN, ENTER, LEFT, RIGHT, RECORD =
  0, -75, 25, -25, 75, -50, 50, 100

local NAMES = {
  [IDLE] = "-", [BACK] = "BACK", [UP] = "UP", [DOWN] = "DOWN",
  [ENTER] = "ENTER", [LEFT] = "LEFT", [RIGHT] = "RIGHT", [RECORD] = "REC",
}

-- The receiver's haptic frames (S.Port frame ID 0x32, data ID 0x5F01; value
-- = sequence * 256 + kind, each sent twice) and the buzz for each kind, the
-- receiver's tones: { on, off } in playHaptic's units, repeated.
local HAPTIC_FRAME, HAPTIC_ID = 0x32, 0x5F01
local BUZZ = {
  [1] = { 5, 0, 1 },     -- click (a key)
  [2] = { 10, 10, 3 },   -- failure (a recording that would not start)
  [3] = { 15, 15, 2 },   -- warning (a battery low)
  [4] = { 30, 15, 3 },   -- critical (a battery critical)
  [5] = { 30, 0, 1 },    -- recording started
  [6] = { 10, 10, 2 },   -- recording stopped
}
local lastSeq = -1
local buzzes = 0

local keymap = {}
-- Key queue as a ring buffer: EdgeTX on some radios (Boxer) has no
-- table library, so no table.remove.
local queue = {}
local qhead = 1
local qcount = 0
local current = IDLE
local untilTick = 0
local lastKey = IDLE

local function map(event, level)
  -- Some radios lack some events: skip the ones that are nil.
  if event then keymap[event] = level end
end

local function send(level)
  if level ~= current then
    -- setOutput clears what it is not given: write the output back whole.
    local out = model.getOutput(CH)
    out.offset = level * 10   -- in 0.1%
    model.setOutput(CH, out)
    current = level
  end
end

local function init()
  map(EVT_VIRTUAL_EXIT, BACK)
  map(EVT_VIRTUAL_PREV_PAGE, DOWN)
  map(EVT_VIRTUAL_NEXT_PAGE, UP)
  map(EVT_VIRTUAL_ENTER, ENTER)
  map(EVT_VIRTUAL_PREV, LEFT)
  map(EVT_VIRTUAL_NEXT, RIGHT)
  map(EVT_TELEM_BREAK, RECORD)
  current = nil
  send(IDLE)
  untilTick = getTime()
end

local function pump(now)
  if now < untilTick then return end
  if current ~= IDLE then
    send(IDLE)
    untilTick = now + GAP
  elseif qcount > 0 then
    send(queue[qhead])
    qhead = qhead % MAX_QUEUE + 1
    qcount = qcount - 1
    untilTick = now + HOLD
  end
end

local function haptics()
  if not sportTelemetryPop or not playHaptic then return end
  for _ = 1, 8 do
    local sensor, frame, id, value = sportTelemetryPop()
    if not sensor then return end
    if frame == HAPTIC_FRAME and id == HAPTIC_ID then
      local seq = math.floor(value / 256) % 256
      local b = BUZZ[value % 256]
      if seq ~= lastSeq and b then
        lastSeq = seq
        buzzes = buzzes + 1
        for _ = 1, b[3] do playHaptic(b[1], b[2]) end
      end
    end
  end
end

local function draw()
  lcd.clear()
  local big = LCD_W >= 400
  local dy = big and 30 or 10
  local x = big and 20 or 2
  local y = big and 20 or 2
  lcd.drawText(x, y, "fpvOS Nav", big and MIDSIZE or BOLD)
  y = y + dy + (big and 10 or 2)
  lcd.drawText(x, y, "Last key: " .. NAMES[lastKey])
  y = y + dy
  lcd.drawText(x, y, "CH" .. (CH + 1) .. " = " .. tostring(current) .. "%")
  y = y + dy
  lcd.drawText(x, y, "Queued: " .. qcount .. "  Buzzes: " .. buzzes)
  lcd.drawText(x, LCD_H - (big and 30 or 9), "Hold ENTER to exit", SMLSIZE)
end

local function run(event)
  if event == nil then
    error("fpvOS Nav is a tool script: put it in SCRIPTS/TOOLS")
    return 2
  end

  if EVT_VIRTUAL_ENTER_LONG and event == EVT_VIRTUAL_ENTER_LONG then
    qcount = 0
    send(IDLE)
    return 1
  end

  local level = keymap[event]
  if level then
    lastKey = level
    if qcount < MAX_QUEUE then
      queue[(qhead + qcount - 1) % MAX_QUEUE + 1] = level
      qcount = qcount + 1
    end
  end

  pump(getTime())
  haptics()
  draw()
  return 0
end

return { init = init, run = run }
