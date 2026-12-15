# RC Buttons: driving the menus from your radio

With two or three wires between your radio's external module bay and the
**Caddx Ascent VRX Pro**, the radio's own keys drive the fpvOS menus, and the
VRX Pro's beeps come back as buzzes on the radio. You keep your hands on the
sticks and never reach for the goggle's buttons.

It was set up and tested on a **RadioMaster Boxer** (EdgeTX 2.12.2), with its
internal ELRS module flying the quad at the same time. Any EdgeTX radio with
an external module bay should work the same way; see
[Other radios](#other-radios).

- [What you need](#what-you-need)
- [Wiring](#wiring)
- [Install the fpvOS Nav tool](#install-the-fpvos-nav-tool)
- [Set up the external RF module](#set-up-the-external-rf-module)
- [Using it](#using-it)
- [Haptics](#haptics)
- [On the VRX Pro](#on-the-vrx-pro)
- [Troubleshooting](#troubleshooting)
- [Other radios](#other-radios)
- [How it works](#how-it-works)

## What you need

- A VRX Pro running fpvOS with RC Buttons in it.
- An EdgeTX radio with an external module bay, and nothing in the bay.
- Three wires (two if you don't want haptics), with pins or a plug that fits
  the bay's header.
- The `fpvnav.lua` tool from this repository:
  [`tools/edgetx/SCRIPTS/TOOLS/fpvnav.lua`](../tools/edgetx/SCRIPTS/TOOLS/fpvnav.lua).

No extra parts are needed. No resistor, no inverter, no level shifter.

## Wiring

**The VRX Pro's port** has **TX**, **RX** and **GND** pads. They are 3.3 V
logic (they measure 3.2-3.3 V at rest). There is also an **SBUS** pad: leave it
alone, it goes to the radio chip, not to fpvOS.

**The Boxer's module bay** has a 5-pin header. From the top:

| Pin | Name | Connect to |
|---|---|---|
| 1 | **CPPM** | VRX Pro **RX** (the keys) |
| 2 | HB | nothing |
| 3 | **VBAT** | **nothing, ever** - this is the radio's battery voltage (7-8.4 V) |
| 4 | **GND** | VRX Pro **GND** |
| 5 | **SPort** | VRX Pro **TX** (the haptics; leave off if you don't want them) |

So:

```
Radio bay CPPM  ──────  VRX Pro RX
Radio bay GND   ──────  VRX Pro GND
Radio bay SPort ──────  VRX Pro TX     (haptics)
```

Other radios label the same pins **PPM**, **GND** and **S.Port** (or
**Signal/Data**), in a different order. Check your radio's pinout, and never
wire the battery pin.

## Install the fpvOS Nav tool

1. Connect the radio to a computer by USB and choose **USB Storage (SD)**.
2. Copy `fpvnav.lua` to the SD card's **`SCRIPTS/TOOLS/`** folder.
3. Delete `SCRIPTS/TOOLS/fpvnav.luac` if there is one (an older compiled copy).
4. Eject the card and unplug.

It then appears as **fpvOS Nav** in **SYS → Tools**.

## Set up the external RF module

This is per model. Do it on the model you fly with: the internal module keeps
flying the quad exactly as before, and the external module only talks to the
VRX Pro.

On the Boxer: **MDL**, the first page (**SETUP**), scroll down to **External
RF**, and set:

| Setting | Value | Why |
|---|---|---|
| **Mode** | **PPM** | The only form the Boxer sends that the VRX Pro can read (see [How it works](#how-it-works)). |
| **Channel range** | start **CH13**, **4 channels** (CH13-CH16) | The VRX Pro reads the **last** channel of the frame, and the tool sends on **CH16**. |
| **PPM frame** | **12.5 ms** | The shortest. Any value works; shorter is safer for quick presses. |
| **Polarity** | either | The VRX Pro times the pulses, not their levels. |
| **Telemetry** | **S.Port** | **Needed for haptics.** With it off, the keys work but the radio never buzzes. |

Then, on the same model:

- **MIXES**: no mixes on **CH13, CH14, CH15 or CH16**. The tool writes CH16
  itself, and the VRX Pro finds the PPM frame by its rhythm while CH13-CH15
  hold still.
- **OUTPUTS**: leave **CH16** as it is. The tool sets CH16's offset (its
  subtrim) while it runs; it keeps CH16's other output settings.

If your model already uses CH13-CH16 for something else, move those to other
channels first: the external module carries only CH13-CH16, and the internal
module still sends all 16 channels to the quad, so CH16 will move while the
tool runs. Don't put anything on CH16 that the quad acts on.

## Using it

Open **SYS → Tools → fpvOS Nav**. While it is open, the radio's keys are the
goggle's:

| Radio key | Goggle key |
|---|---|
| **PAGE >** | Up |
| **PAGE <** | Down |
| **Scroll wheel left** | Left |
| **Scroll wheel right** | Right |
| **Scroll wheel press** | OK (Enter) |
| **RTN** | ESC (Back) |
| **TELE** | REC: start or stop recording |

**Hold the scroll wheel press** to leave the tool. (A long RTN also closes it:
EdgeTX does that for every tool.)

The tool's screen shows the last key, CH16's level, the keys still queued, and
the buzzes received. Each press is a short pulse on CH16 followed by a pause,
so pressing the same key twice is two presses; presses faster than that are
queued and sent in turn.

## Haptics

With the third wire and **Telemetry: S.Port**, the radio buzzes whenever the VRX
Pro beeps, while the tool is open:

| The VRX Pro | The radio |
|---|---|
| a key (only with **ALERTS › Key Press** on) | one short tick |
| a recording starts | one long buzz |
| a recording stops | two short |
| a recording would not start | three short |
| a battery low | two medium |
| a battery critical | three long |

They follow the goggle's **ALERTS** settings exactly as its beeper does:
anything switched off there neither beeps nor buzzes. **Key Press** is off by
default; turn it on for a tick on every key (the goggle then clicks too).

The radio's own **SYS › Radio Setup › Haptic mode** must not be **Quiet**.

## On the VRX Pro

Nothing to set: fpvOS finds the radio by itself (PPM, or CRSF / SBUS from a
radio that sends them [non-inverted](#other-radios)), and lets go of it when the
wires go quiet.

One setting in `/etc/kestrel/kestrel-gnd.yaml` (see
[Settings files](GUIDE.md#settings-files)):

```yaml
rc_buttons_channel: 16
```

The channel the keys come on, 1-16 (the frame's last channel when the frame
is shorter, as CH13-CH16 is). `0` turns RC Buttons off and leaves the pins
alone.

The log (`/tmp/kestrel-gnd.log`) says what it sees:

```
rc buttons: receiving PPM (4 channels; the keys' channel, its 4, at 0%)
radio: key up
rc buttons: haptic 5 sent in 1 copy, the best with every edge within 0 us
rc buttons: no PPM frames
```

## Troubleshooting

**The keys do nothing.**
- Is the tool open? The keys only work while **fpvOS Nav** runs.
- Is the external module set to **PPM**, with **CH13-CH16**? The log's
  `receiving PPM (4 channels ...)` line says the VRX Pro has found it. No such
  line: check the CPPM and GND wires.
- Is there a mix on CH16, or on CH13-CH15? Remove it.
- On EdgeTX builds without global variables (the Boxer's), an older version
  of the tool, which used **GV9** and a mix, does nothing: copy the current
  `fpvnav.lua`.

**The keys work but the radio never buzzes.**
- **External RF › Telemetry** must be **S.Port**. This is the usual one.
- Check the SPort-to-TX wire.
- Look at **Buzzes** on the tool's screen: if it counts up, the radio gets
  them and its **Haptic mode** is off or quiet.
- A key only buzzes with **ALERTS › Key Press** on. Try **TELE** (recording
  start) instead.

**A press is missed now and then.** Set **PPM frame** to 12.5 ms. A press is
one 50 ms pulse, and the VRX Pro wants two frames of it.

## Other radios

The VRX Pro reads three forms on its RX pin, and finds which by itself:

- **PPM** (this guide): works with any radio, any polarity.
- **SBUS** on the bay's PPM pin, only where the radio offers **SBUS polarity:
  Normal**. The Boxer has no such setting and sends it inverted, which the VRX
  Pro's UART cannot read.
- **CRSF** on the bay's S.Port pin, only where the radio sends it non-inverted.
  The Boxer inverts it.

With SBUS or CRSF the module sends CH1-CH16, and the tool's CH16 is channel 16.
When in doubt, use PPM.

Haptics need **PPM with S.Port telemetry** and a radio that reads S.Port
inverted, as FrSky defined it (the Boxer and most EdgeTX radios do).

## How it works

The Boxer inverts both serial signals of its bay in hardware (SBUS on the PPM
pin, CRSF on S.Port), and the VRX Pro's UART cannot read an inverted signal.
PPM is not a UART signal: each channel is a pulse 1500 µs ± 512 µs long. So
fpvOS switches the RX pin to a plain GPIO and times the pulses with the
kernel's edge timestamps. While a radio is sending, it keeps the CPUs out of
their deepest idle state, which would otherwise delay the timestamps by up to
75 µs.

With an internal module running, EdgeTX starts each PPM frame on its mixer's
beat (every 8 ms on the Boxer), whatever the PPM frame setting. That leaves a
gap between frames no longer than a channel, so fpvOS finds the frame by its
repeating pattern, not by the gap.

The tool cannot write a channel directly, and the Boxer's EdgeTX has no global
variables, so it sets CH16's output offset: with no mix on CH16, that offset is
the channel. Each key is a level: Back −75 %, Left −50 %, Down −25 %, idle 0,
Up +25 %, Right +50 %, OK +75 %, REC +100 %.

The haptics go the other way as S.Port frames (frame ID `0x32`, data ID
`0x5F01`), which EdgeTX hands straight to the tool's `sportTelemetryPop()`.
S.Port is inverted on the wire, so fpvOS drives the TX pin as a GPIO and times
each bit itself at 57600 baud. It checks its own timing and sends a frame again
until one copy goes out clean.
