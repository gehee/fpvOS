# Caddx Ascent Goggles CX10 (F401, AR9311) — experimental board target

Board 401 / Gnd401: 4.5-inch 1080p box goggles, Artosyn AR9311,
16-bit BT.1120 VO through a GM8827C TTL-to-LVDS bridge to the
internal LCD (no DSI, no LT9611/HDMI), SDIO AR8030 radio, NAND
with the same dual-bank layout family as the Ascent VRX.

**Status: experimental, build only.** The updater in this image
refuses to write flash on this board (`NAND_WRITES` in the
`ascent-f401` backend), so it cannot be installed. What has to
happen first is under [Before it can be installed](#before-it-can-be-installed).
The wiring below follows stock 18.21.17 evidence, and
this DTB plus runtime run daily on a CX10 — but on top of a
third-party kernel/rootfs base (lou's build, whose binary displays
with normal colours and links on this hardware, proving the panel
and board are fine). Images built from this port's own sources have
shown garbled (posterized) colours; the root cause is not found yet.
Excluded so far: DTB, LCD straps, VO register values, GE2D,
modeset/panel delays, runtime settings, ADC/MMC built-in vs
module. Not yet tested: a RESET pulse on i2c4, GM8827C detection.
Bisect help and CX10 owners willing to RAM-boot are very welcome.
A RAM-booted image still keeps its settings in stock's `fpv_data`
partition, in a directory of its own, as on the VRX. To leave the
flash alone entirely, build with `STATE_PARTITION=none` in the
overlay's `etc/default/kestrel-state`: settings then stay in RAM.

This supersedes the defconfig-only PR #55 (thanks lou — that PR
referenced board files that did not exist in it or upstream, so it
could not configure; this adds the board directory, registration,
backend and kernel patches, and corrects the keys from stock
evidence: they are the I2C-1 0x54 ladder, not the SoC ADC).

## Hardware evidence (stock 18.21.17 unless noted)

- NAND: kernel 0xb40000/6 MiB, dtb 0x1140000/384 KiB, userapp0
  0x11a0000/21 MiB, userapp1 0x26a0000/21 MiB, boot-protected
  0–0xb40000. Live GPT read on hardware: GPT0 generation 1, active
  bank userapp0. Stock stays in its bank; never flash non-stock
  images through the stock updater (it enforces an RSA signature
  and recreates all partitions).
- Display: BT.1120 raster 2200x1125 (Hpw 280, Vpw 45, 148.5 MHz),
  kernel patch 0049. LCD bias IC on i2c4 0x3e (regs 0x00/0x01 =
  0x14, VPOS/VNEG ±6 V), rails VCC_EN 19 / VS_EN 17 / RST 109 /
  STBYB 107, straps UPDN 105 / SHLR 106 / ROM 108 at 0/0/1, PWM5
  backlight, GM8827C PDWN on GPIO20 (a clean-mode stock script
  labels GPIO68 instead; not driven). Sequencing is replayed by
  `rootfs-overlay/etc/init.d/S45ascent-f401-panel`.
- GM8827C I2C: **bus/address unidentified.** i2c4/0x39 was tried
  on hardware and excluded (writes ACK, readback 0, ID 0x0000,
  picture unchanged). The stock 15-entry init table is kept as
  derived data (`gm8827c-init.json`); no driver is carried until
  the bus/address is identified. The build that
  displays normally sends no bridge init at all.
- Keys: front-panel ADC ladder on I2C-1 0x54, 8 keys, ±89 mV
  windows (`keys.json`). The SoC-ADC ladder is dead code in stock.
  The reader is kestrel-gnd's gnd401 block (separate repo).
- Clock: external PCF8563 on i2c1 0x51, verified keeping time
  across power-off. The SoC RTC never ticks and is disabled.
- Battery/supply: SoC ADC ch 1, read by ar9311_temp as hwmon
  in0_input (`artosyn,vin-channel = <1>`,
  `artosyn,vin-ratio-permille = <15216>` on `&soc_temp`). The
  ratio was calibrated on hardware against a multimeter
  (14771 permille read 7.865 V at a measured 8.102 V;
  14771 * 8.102 / 7.865 = 15216), but through a userspace SAR
  ADC reader, so it is approximate until in0_input is checked
  against a meter on this DT. No other board's fit is copied.
  `&adc` (IIO) stays disabled so ar9311_temp is the SAR ADC's
  only sampler, as on the VRX.
- Radio: pin-mux differs from the VRX in 10 of 29 pins
  (`radio.md`, `radio-pinmux.json`, `radio.json` derived from the
  stock ground config; the MACs in it are vendor placeholders,
  not a device identity). The build uses `ascent-vrx.c`, which CX10
  units link with today, until Open8030's `profiles/ascent-f401.c`
  has passed a link test.
- Codec: the stock 18.21.17 `chagall.bin` (998,144 bytes) is
  byte-identical to the VRX blob (SHA-256 `99bc74cd…fd8ac`,
  verified by extraction and comparison), so the defconfig uses
  the existing `ASCENT_17_5_15` firmware profile. No vendor
  binary, stock image or device identity is in this tree; the
  blob is extracted at build time from Caddx's official image
  and hash-checked, as on the VRX.

## Verified / not verified

Verified: a full `./build.sh ascent-f401 all` of this tree
(2026-12-29; that image has not run on the goggles), board host tests
(`tests/test_board401.py`), DTB compiles, live GPT read, and —
with the third-party kernel/rootfs base — link, boot, clock,
pairing persistence and recording on real CX10 hardware.

Not verified: own-build colours (garbled, above), GM8827C I2C,
supply ratio through the hwmon path (above), the updater's install
path, off for now (the backend's `BOARD_TYPE=Gnd` gate is weaker than the
VRX's and its `stock_mtd_prefix` form is unconfirmed on the live
cmdline), bridge mode over USB, TX power table (none shipped;
the VRX table is board-485 specific and the CX10 is
single-antenna), head tracking / AV-in (out of scope; GPIO65 is
claimed by both the MPU6509 CS and the ADV7280 interrupt in
stock).

## Before it can be installed

- Correct colours from a build of this tree. Next step: dump the VO
  block (`0x08810000`, about `0x2000` bytes), the MIPI TX PLL and the
  pixel clock register right after modeset on both kernels, and compare.
- The full round trip with this backend: stock, fpvOS, restore, stock,
  with the `.before` images supplied by the Companion, and a recovery
  from an interrupted install.
- `mtdparts` read from `/proc/cmdline` under stock itself, and a
  stronger board check than `BOARD_TYPE=Gnd` (stock root hash, GPT
  consistency).

Then set `NAND_WRITES` to 1 in the backend and drop the refusal at the
top of its `update-helper`.

## Follow-ups

- A link test of Open8030's `profiles/ascent-f401.c` against
  `ascent-vrx.c`.
- `in0_input` against a meter, for the 15216 permille ratio.
- A binding for `artosyn,ar9311-mipi-tx-pll`.
- `boards/ascent-f401/` in gehee/fpvOS_usb (carried here as
  `package/fpvos-usb/0002-boards-ascent-f401.patch` until then), and
  its board id on the host side.
- One ascent backend with a per-board header, instead of this copy of
  the VRX's.
- A Companion entry, once it can be installed.

Build: `./build.sh ascent-f401 [config|kernel|all]`. The `.fwu`
must stay within the fpvos partition limit (21,757,952 bytes).
