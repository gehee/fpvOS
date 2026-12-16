# HGLRC Draco VRX

Build with `./build.sh draco`; output goes to `output/draco/images`.
The receiver image includes Linux 6.18, Kestrel Ground, hardware decoding,
HDMI output, eight buttons, SD recording, internal settings/pairing storage,
USB networking, root SSH (`root:root`), and the updater/recovery service.
These are integrated, build-tested and verified on a Draco B07: HDMI
video, the radio link and the keys.
Do not select a P1 target in a flasher.

## Board support

The port reuses the shared AR9311 drivers, media pipeline, supervisor and
storage services. Board wiring stays in `dts/hglrc-draco.dts`:

- Direct RGB/DPI to an IT66121 at I2C0 address 0x4c; reset GPIO43,
  connector HPD GPIO67. DSI is disabled. The explicit
  `draco-dpi-1080p60` profile uses CEA-16 timing and the pixel PLL sequence
  recovered from B07's `dc_power_on` and clock routines, rather than the
  Ascent DSI timing. Additional resolutions are not enabled.
- Eight active-low GPIO buttons (3–10), exposed as `draco-keys` with
  semantic evdev codes. Kestrel shares its evdev panel implementation with
  P1 but selects Draco's input device; no P1 ADC or LED wiring is inherited.
- AR8030 SDIO on MMC0, reset GPIO23; SD storage on MMC1 with GPIO100 rail.
  GPIO66 enables the 5 V rail, matching B07 startup.
- ADC1 input-voltage divider and SoC temperature monitoring.
- The original factory volume mounts read-only. `usr_data` supplies
  `/var/lib/kestrel` through the shared UBIFS state service. Recording uses
  a writable SD card and never falls back to RAM when the card is absent.

The firmware package downloads the pinned official HGLRC B07 image and
checks the archive. It installs the low-memory Wave5 firmware. No vendor
binary is committed to Git.

The radio uses Draco's RF pin setup and power tables. Each boot merges that
device's `/factory/ar8030_pwr.json`; missing or invalid calibration leaves
the radio stopped while the UI and USB remain available. The protocol role
changes from stock AP to DEV to match fpvOS air units, and Kestrel manages
pairing in its own persistent state. Existing stock pairing is not imported.

The radio runs Open8030's Skyzone SteadyDigital profile - the same
c401_pro generation board init (pin list, RF front-end tail, bank-2 I/O
domain) Draco's stock radio uses - with Draco's own hardware file carrying
the stock B07 power table (closeloop, 5-32 dBm). Verified on a Draco B07 on
2026-12-14: bound to a Caddx Ascent Lite+ and streamed live video at MCS 8,
20 MHz, SNR about 16 dB with no lost frames. Open8030-specific features such
as spectator mode are not claimed. The initial radio interoperability target
is an fpvOS air unit, not stock HGLRC pairing.

Kestrel builds from its pinned upstream source plus the Draco integration
patch under `package/kestrel-native/patches/draco`. The runtime pin includes
the patch digest, preventing reuse of a stale runtime after a patch change.

## Flash layout and recovery

`fpvos-draco.fwu` contains the OTRA-wrapped recovery kernel, Draco DTB and
SquashFS root. `fpvos-update-draco` and `fpvos-draco-bootstrap.sh` provide
initial installation from official B07 stock Linux. This writes internal
NAND; it is not a RAM-only boot and must not be written directly to raw MTD.

The backend validates the measured Draco layout: 128 MiB NAND, 128 KiB erase,
2 KiB pages, 128-byte OOB, GPT backup LBA 0x3f7ff / last usable 0x3f7de,
erased gpt1, and coherent bit-47 selection across the five bank pairs. It
preserves the extra page through 0x5000 when rewriting gpt0. Unknown layouts
are rejected. The GPT rewrite is not power-fail atomic.

Installation preserves the stock kernel/DTB/root bank, writes and reads back
the custom bank, then changes selection. Neither bank number is permanently
assigned to stock or fpvOS. SPL, vendor data, factory, bootloaders and usr_log
are protected. The stock-bank operation changes selection; it does not
reconstruct stock firmware from a download.

**An independent Draco recovery or RAM-boot path is not yet validated.** A
preserved stock bank cannot recover a kernel that fails before USB without
a way to select that bank. Embedded recovery covers root-image failures only
after our kernel boots. The vendor release contains no SPL, so shared SoC
identity alone does not establish its loader behavior.

## First installation from B07

The install relies on stock's clean-boot hook: the Companion's Draco
profile (stock detection, the unit choice, its own recovery bundle) is in
review at fpvOS_companion, and until it lands this flow is manual.

Keep a complete off-device flash backup and stable power. Remove the SD card
for this first test. Use the newly built updater together with this image;
older test packages reject Draco's measured GPT or silently fail preflight.

1. Build with `./build.sh draco`. Retain `fpvos-draco.fwu`,
   `fpvos-update-draco`, and `fpvos-draco-bootstrap.sh` together.
2. Copy the updater to stock Linux as `/tmp/fpvos-update`, make it executable,
   and run `/tmp/fpvos-update nand preflight` as root. Success prints
   `Draco NAND layout verified (read-only; no installation performed)`.
   Stop on failure. Preflight does not need `/run` and makes no flash changes.
3. Copy the updater to `/usrdata/fpvos-update` and the bootstrap script to
   `/usrdata/fpvos-bootstrap.sh`, both mode 0700. Confirm there is no existing
   `/usrdata/sirius-clean-system-flag`.
4. Write `web:/usrdata/fpvos-bootstrap.sh` followed by a newline to that flag,
   sync, and reboot. Stock consumes the flag and starts the temporary updater
   with USB serial identity `fpvos-draco`. The bootstrap normally unmounts
   `/tmp/sdcard` if present; a busy mount is an error, never force-unmounted.
5. On the host, select the newly enumerated serial port and run
   `python3 tools/fpvos-update/client.py --board draco --port /dev/ttyACM<N> info`,
   then `python3 tools/fpvos-update/client.py --board draco --port /dev/ttyACM<N> install output/draco/images/fpvos-draco.fwu`.
   Substitute the actual serial port and image path. Do not select a P1 board.
6. Test cold boot, SSH, HDMI/UI, each key, binding and live H.264/H.265 video,
   SD recording, settings/pairing across power loss, clean-mode update and
   stock-bank restoration. Save logs before changing more than one variable.

Stock SSH may require `-o HostKeyAlgorithms=+ssh-rsa
-o PubkeyAcceptedAlgorithms=+ssh-rsa`; copying to stock also needs `scp -O`.
Use the tester's known stock credentials, not the fpvOS root password.

## Remaining hardware checks

The IT66121 driver does not automatically support IT66122; confirm the
physical chip ID. Its driver allows polling without an interrupt, although
its upstream binding requires an IRQ. GPIO67 is connector HPD, not an
assumed bridge interrupt. Fixed regulator nodes describe chip requirements;
board rails, DPI pinmux and the recovered PLL programming still need a cold
boot test. LED and buzzer wiring has not been established and is not guessed.
Radio initialization, calibrated power and video interoperability likewise
need physical validation; extraction and successful compilation cannot
prove those behaviors.
