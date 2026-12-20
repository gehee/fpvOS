# Open8030 ground configuration

Every fpvOS ground that runs Open8030 gets its `open8030.json` from two files
here, merged at build time by `gnd-config.py`:

- **`bb_config_fpvos_gnd.json`**: fpvOS's own configuration, the same on every
  ground. It holds the receive MCS table and its timing, the link profiles,
  the channel plan, the frame settings and the LNA mode. Change link behaviour
  here, once, and every receiver gets it.
- **`hardware/<family>.json`**: the values that really belong to the receiver's
  hardware, and nothing else: the PA calibration table, the starting power,
  and the ranging offset. A setting may live in only one of the two files, or
  the build stops.

| Family | File | Receivers | Automatic width |
| --- | --- | --- | --- |
| BETAFPV | `hardware/betafpv.json` | P1 goggles, Goggles Pro, Nano VRX | on |
| Caddx | `hardware/caddx.json` | Ascent VRX, VRX Pro | on |
| SkyZone | `hardware/skyzone.json` | SkyZone SteadyDigital | on |
| HGLRC | `hardware/draco.json` | HGLRC Draco VRX | on |

Automatic width is `BR2_PACKAGE_OPEN8030_AUTO_WIDTH` in the defconfig, and
every ground has it: the ground radio steps the link from 40 to 20 MHz when the
signal weakens and back when it recovers. Without it the link stays at Max
Bandwidth, and a weak stretch at 40 MHz costs resends and late pictures.

A defconfig picks its family with `BR2_PACKAGE_OPEN8030_HARDWARE`. The P1
ground image builds one Open8030 image and one configuration for all its units,
as stock does.

## What is in the shared file

Only what a ground reads. Open8030's parser (`src/config.c`, `src/power_config.c`)
and P1's `radio-calibrate` are the only readers of this file. Stock's files
carry much more (the air unit's own `ap` block and table, UART, Ethernet and
repeater settings, power-save, automatic power policies, and so on). A ground
never reads any of it, so it is left out. When this file was made, every
receiver's configuration parsed to the same bytes in Open8030 as before.

The air unit's settings, its clock among them, come from the air unit's own
configuration, not from the ground's.

### Link profiles (`dev.mcs.slot.open8030`)

The three profiles differ only in Open8030's own rules (Open8030
`docs/configuration.md`): the errored-frame rule and the top MCS at 40 MHz.
They are in kestrel-gnd's RADIO > Link Profile order (0 LOW LATENCY,
1 BALANCED, 2 QUALITY). The radio starts on BALANCED, and kestrel-gnd switches
it live with request 0x0c5a0038, no restart.

- **lowlatency**: errored frames kept rare, so resends and their latency too.
  A row losing more than 2 of 256 frames is left and barred for 10 s, doubling
  to 80 s; MCS 8 at 40 MHz. This is the rule as it was built in until
  2026-11-16. Indoors it can hold the MCS at its lowest.
- **balanced**: no errored-frame rule; MCS 8 at 40 MHz. Indoors (2026-11-16),
  a limit on errored frames only parked the link where the room's errors
  reached it (2.5%: 8.3 Mbit/s, 5%: 9.1), while resends repaired every errored
  frame. Most of QUALITY's errors and late pictures come from MCS 10.
- **quality**: no errored-frame rule (as beta4): the MCS follows the SNR rows
  and resends repair what is lost; MCS 10 at 40 MHz.

### The MCS table

The thresholds are the stock vendor table, in Open8030's SNR units
(dB = 10 log10(raw / 36)). A row is climbed after 300 ms of good samples with
none errored; a row is left after 4 errored samples in 8, or 2 in a row. Each
MCS request is followed by 50 ms before the next decision (`hold_time`). The
link starts on the MCS -1 row (`init`). This is the table the P1 goggles flew
in fpvOS PR #54.

## The hardware files

- **`betafpv.json`** holds the P1 ground units' radio hardware values. Its PA
  calibration table and ranging offset are those of the stock
  `usr/usrdata/ar813x/bb_config_gnd.json`, which stock 2.0.6-2.1.4 ships
  unchanged on every P1 ground unit (VR04, VR04 Pro, Nano VRX, VRX), with one
  radio image (`bb_demo_gnd.img`) for all of them. P1's
  `radio-calibrate` merges each unit's factory offsets from
  `/factory/ar8030_pwr.json` into it at start, using `pwr_init` and
  `pwr_offset`.
- **`caddx.json`** comes from Ascent 17.5.8's
  `usr_data/fpv/boot_ar8030/bb_config_gnd.json` (SHA-256
  `57937939f46d039e015aa3d8d55ecfb2012de4b3a13dd45b9af652d96a3ab391`), which
  matches the stock VRX Pro's `bb_config_gnd_pro.json` in every value a ground
  reads. It is for the standard Gnd485 / CX486-RF-2PA receiver. Stock also has
  CX420 variants with different RF tables; those need their own validated
  file. On the Caddx receivers, Open8030 reads each unit's power offsets from
  the radio's factory flash.
- **`skyzone.json`** is a copy of `betafpv.json`: the SteadyDigital carries
  the same radio module as the BETAFPV P1 ground units. A test keeps the two
  identical. Until 2026-12-11 it ran on the Caddx values. It has no
  `radio-calibrate` step, so `pwr_init` is unused there; Open8030 reads the
  unit's power offsets from the radio's factory flash when it has them.
- **`draco.json`** carries the Draco's stock (B07) power table: closed loop
  only, 5 to 32 dBm, starting at 20 dBm. The Draco runs the SteadyDigital's
  board profile; this file is what differs. The unit it was checked on has no
  factory data, so the table is what the radio runs from.

The values a family file sets:

| | BETAFPV, SkyZone | Caddx |
| --- | --- | --- |
| `power_calibration` | its PA's table | the 2-PA table |
| `power.manu_init` (uplink TX power at start, dBm) | 14 | 25 |
| `dist_calc.offset` (distance = (raw − offset) × 1.5 m) | 76 | 20 |
| `power.pwr_init`, `power.pwr_offset` (for `radio-calibrate`) | 14, zeros | — |

## A configuration of your own

`OPEN8030_CONFIG_DIR` (by default `OPEN8030_PRIVATE_DIR`) at make time names a
directory whose `bb_config_fpvos_gnd.json` is used instead of this one; the
family's hardware file is still laid over it. `BR2_PACKAGE_OPEN8030_HARDWARE`
also takes an absolute path to a hardware file of your own.
