-- Wireshark dissector for the MSI Mystic Light 185-byte controller (USB 0db0:0076).
-- Written from the protocol in NOTES.md ("Mystic Light protocol", "USB evidence"); there is no checksum.
-- Load it with a capture:
--   wireshark -X lua_script:docs/usb/mystic-light.lua docs/usb/mystic2.pcapng
--   tshark -X lua_script:docs/usb/mystic-light.lua -r capture.pcapng -Y mysticlight
-- Filter fields: mysticlight.report, mysticlight.colour, mysticlight.colours, mysticlight.led, mysticlight.mode

local P = Proto("mysticlight", "MSI Mystic Light")
local f_report = ProtoField.uint8("mysticlight.report", "Report", base.HEX,
  { [0x52] = "enable (per-LED mode)", [0x53] = "frame (240 LEDs)" })
local f_mode = ProtoField.uint8("mysticlight.mode", "On-board zone effect (byte 74)", base.HEX,
  { [0x25] = "direct (per-LED)" })
local f_colour = ProtoField.string("mysticlight.colour", "Colour (all LEDs)")
local f_colours = ProtoField.uint16("mysticlight.colours", "Distinct colours")
local f_led = ProtoField.string("mysticlight.led", "LED")
P.fields = { f_report, f_mode, f_colour, f_colours, f_led }

local report_type = Field.new("usbhid.setup.ReportType")
local report_id = Field.new("usbhid.setup.ReportID")
local hid_data = Field.new("usbhid.data")

local FEATURE, ENABLE, FRAME = 3, 0x52, 0x53
local SIZE = { [ENABLE] = 185, [FRAME] = 725 }

function P.dissector(_, pinfo, tree)
  local rtype, rid, data = report_type(), report_id(), hid_data()
  if not (rtype and rid and data) or rtype.value ~= FEATURE or data.len ~= SIZE[rid.value] then return end
  local r = data.range
  local sub = tree:add(P, r)
  sub:add(f_report, r(0, 1))
  if rid.value == ENABLE then
    sub:add(f_mode, r(74, 1))
    pinfo.cols.info:append(": Mystic Light enable")
    return
  end
  local seen, order, leds = {}, {}, sub:add(P, r(5, 720), "LEDs")
  for i = 0, 239 do
    local slot = r(5 + 3 * i, 3)
    local hex = string.format("#%02x%02x%02x", slot(0, 1):uint(), slot(1, 1):uint(), slot(2, 1):uint())
    if not seen[hex] then seen[hex] = true; order[#order + 1] = hex end
    leds:add(f_led, slot, hex):prepend_text(string.format("%3d: ", i + 1))
  end
  sub:add(f_colours, r(5, 720), #order)
  if #order == 1 then
    sub:add(f_colour, r(5, 720), order[1])
    pinfo.cols.info:append(": Mystic Light frame " .. order[1])
  else
    pinfo.cols.info:append(string.format(": Mystic Light frame, %d colours", #order))
  end
end

register_postdissector(P)
