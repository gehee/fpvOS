# HGLRC Draco VRX

Build with `./build.sh draco`; output goes to `output/draco/images`.
The receiver image includes Linux 6.18, Kestrel Ground, hardware decoding,
HDMI output, eight buttons, SD recording, internal settings/pairing storage,
USB networking, root SSH (`root:root`), and the updater/recovery service.
These are integrated, build-tested and verified on a Draco B07: HDMI
video, the radio binding and streaming, every front-panel key, the supply
readout, and the radio arming on subsequent boots.
Do not select a P1 target in a flasher.

The port is a SteadyDigital variant. Shared with it: the `ascent` runtime,
the receiver device tree (`board/common/ar9311/dts/ar9311-receiver.dtsi`),
the kernel and slim-recovery fragments
(`board/common/ar9311/linux-receiver.fragment`,
`linux-receiver-recovery.fragment`), the inittab and dropbear default
(`board/common/ar9311/receiver-overlay`), the packaging
(`board/common/ar9311/nand-post-image.sh`), the recovery-kernel script, the
Open8030 profile and the updater backend (its C sources, and the bootstrap
scripts and update helper as links to the SteadyDigital's; the Draco's values
for the bootstrap are `backends/draco/bootstrap-ram.env`). The Draco's own: `dts/hglrc-draco.dts`
(keys, the ADC rail and supply divider, the bridge reset, the SD slot), its
defconfig, its small `rootfs-overlay` (USB identity, state volume order) and
the updater's GPT constants.

## Board support

- DSI to an LT9611 HDMI bridge at I2C0 address 0x3b, the same part, quirks
  and 1080p60 attributes as the SteadyDigital's and the Ascent Gnd485's
  (`ascent-hdmi` profile). Reset GPIO107; no bridge IRQ is wired, the
  connector status is polled.
- Eight active-low GPIO keys (GPIO48-55), exposed as `draco-keys`
  (gpio-keys, 10 ms poll, 50 ms debounce) with semantic evdev codes. The
  runtime's panel for them is kestrel-gnd#41 (ascent panel), in the pinned
  runtime since kestrel-gnd dc1d39af.
- AR8030 SDIO on MMC0, reset GPIO23; SD storage on MMC1 with GPIO100 rail.
  GPIO66 enables the 5 V rail, matching B07 startup.
- Supply voltage and SoC temperature through `ar9311-temp`: the board's
  divider on the SAR ADC's channel 0, x20.200, reported as `in0_input`.
  The IIO ADC stack stays off.
- No beeper: the image drives no buzzer on this unit.
- `usr_data` supplies
  `/var/lib/kestrel` through the shared UBIFS state service. Recording uses
  a writable SD card and never falls back to RAM when the card is absent.

The firmware package installs the decoder from the pinned Ascent 17.5.15
release - the same `chagall.bin` the SteadyDigital and the Ascent use, from
the driver's own default. The Draco-specific B07 low-memory download is gone;
it returns if the pinned decoder proves wrong on this hardware. No vendor
binary is committed to Git.

The radio uses Draco's RF pin setup and power tables. Factory data is
optional (`BR2_PACKAGE_OPEN8030_FACTORY_OPTIONAL`, as on the SteadyDigital):
the verified unit has none, and the radio runs from the B07 power table in
Open8030's `hardware/draco.json`. The image never mounts the factory volume. The protocol role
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

Kestrel builds from the pinned upstream source with no board patch: the
shared `ascent` runtime, the same pins as the Ascent VRX and the
SteadyDigital.

## Flash layout and recovery

`fpvos-draco.fwu` contains the OTRA-wrapped installed kernel - with the
embedded recovery initramfs - the Draco DTB and the SquashFS root. The
static updater, with its bootstrap hook compiled in, provides initial
installation from official HGLRC stock Linux (the six releases
backends/draco/config.h lists). This writes internal
NAND; it is not a RAM-only boot and must not be written directly to raw MTD.
`./build.sh draco recovery` builds the slim upload recovery kernel
(`images/kernel-recovery.img`) the flasher boots through the HID loader, from
the shared AR9311 recovery script.

The backend validates the Draco layout: 128 MiB NAND, 128 KiB erase, 2 KiB
pages, 128-byte OOB, and coherent bit-47 selection across the five bank pairs,
from the record the SPL boots in `gpt0` or `gpt1`: a stock update moves it to
the other slot. The bank switch and its power-cut behaviour are the
SteadyDigital's (`../skyzone-steadydigital/README.md`); what follows the record
in its block (one measured unit has a zero page to 0x5000) is kept. Unknown
layouts are rejected.

A unit flashed with stock (`artosyn_upgrade`, a USB burn tool) can have no table
in either slot: `gpt0` erased, `gpt1` erased or all zeros. Stock starts without
one. Installed from stock, the bank to keep is then the one stock runs from
(`ubi.mtd=` on its command line). The preflight writes nothing. The install,
before it touches the other bank, writes the factory record of a retail unit
(`backends/draco/gpt-factory.h`) to `gpt0`, selecting stock's bank: only the
bank and the two CRCs differ from it. If that write is cut by a power loss the
slot is no longer blank and an install is refused until stock is flashed again. The USB recovery cannot
tell which bank stock runs from and refuses such a unit: install from stock.

Installation preserves the stock kernel/DTB/root bank, writes and reads back
the custom bank, then changes selection. Neither bank number is permanently
assigned to stock or fpvOS. SPL, vendor data, factory, bootloaders and usr_log
are protected. The stock-bank operation changes selection; it does not
reconstruct stock firmware from a download.

**The RAM recovery path is validated:** the verification flashes installed
through the flasher's clean-mode flow - the slim recovery kernel uploaded
over HID and installed from RAM. A preserved stock bank cannot recover a
kernel that fails before USB without a way to select that bank. Embedded recovery covers root-image failures only
after our kernel boots. The vendor release contains no SPL, so shared SoC
identity alone does not establish its loader behavior.

## First installation from B07

The install relies on stock's clean-boot hook: the Companion's Draco
profile (stock detection, the unit choice, its own recovery bundle) is in
review at fpvOS_companion, and until it lands this flow is manual.

Keep a complete off-device flash backup and stable power. Remove the SD card
for this first test. Use the newly built updater together with this image;
older test packages reject Draco's measured GPT or silently fail preflight.

1. Build with `./build.sh draco`. Retain `fpvos-draco.fwu` and the static
   updater (`output/draco/target/usr/sbin/fpvos-update`) together.
2. Copy the updater to stock Linux as `/tmp/fpvos-update`, make it executable,
   and run `/tmp/fpvos-update nand preflight` as root. Success prints
   `Draco NAND layout verified (read-only; no installation performed)`.
   Stop on failure. Preflight does not need `/run` and makes no flash changes.
3. Copy the updater to `/usrdata/fpvos-update` and the build's
   `output/draco/images/fpvos-draco-bootstrap.sh` to
   `/usrdata/fpvos-bootstrap.sh`, both mode 0700. Confirm there is no
   existing `/usrdata/sirius-clean-system-flag`. With little room on `/usrdata`,
   copy `output/draco/images/fpvos-update-draco.xz` to
   `/usrdata/fpvos-update.xz` instead: the launcher unpacks it in RAM.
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

## Bench status (2026-12-17)

Verified on the unit: the radio arms and the display comes up on subsequent
boots with no re-arm workaround - the dts-level LT9611 treatment (reset,
supplies, polled connector) is what brings HDMI up; the pinned
Ascent 17.5.15 decoder streams - bound to a Caddx Ascent Lite+ at MCS 8,
20 MHz, SNR about 16 dB with no lost frames; every key including REC,
through the #41 panel in a locally rebuilt runtime (the pinned runtime
carries the keys since kestrel-gnd dc1d39af; not run on the unit yet); the supply readout
(`vin: channel 0, reference code 433, x20.200`); and the clean-mode
flasher installation, twice.
