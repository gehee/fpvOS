# P1 Air profiles

The `p1-air` stock-runtime reference keeps BETAFPV's Linux 4.9.38, device tree,
modules, camera libraries, ISP tuning and codec firmware together. It starts
from official P1_SKY 1.0.44, matching the hardware used for development.
It does not select the Ascent VRX kernel or NAND updater.

That target is a **development bundle**, not a complete Kestrel Air port
or a flashable firmware release. The stock camera application remains in use.

## Build

```
./build.sh p1-air
```

Output is under `output/p1-air/images/`:

- `p1-air-stock/manifest.json`: source version and hashes of the stock
  firmware the bundle was extracted from. The vendor root filesystem itself
  stays in `output/p1-air/build/p1-air-vendor-1.0.44/stock/`, so publishing the
  images directory does not redistribute it.
- `p1-air-app.tar.gz`: the application overlay, containing the temporary
  login helper, password hash and source-built Open8030 AP firmware.

The vendor package handles downloading and extraction. Google Drive requires
a confirmation query, so a package download hook fills Buildroot's cache
atomically after checking SHA-256. Buildroot verifies the cached file again.
The extractor reuses the shared OTRA/UBI implementation. No vendor executable
is run during extraction, and no per-device calibration or pairing is bundled.

The Open8030 profile is generated from the pinned radio image. P1's stock
SDIO driver requires the opt-in DD block-tail envelope; it is incompatible
with the normal ar_libre framing. Keep the host transport and firmware mode
matched. Building the radio image does not load it or change the running unit.

## Root login

Like the other fpvOS air images, the default password is `root` for user
`root`. `FPVOS_AIR_ROOT_PASSWORD` overrides it at build time; an empty value
omits the override and leaves stock authentication in place.

For a temporary test, decompress the bundle on the host, copy the resulting
tar to `/tmp` on the verified P1 and unpack it into a new private directory.
Stock P1's BusyBox tar does not support `-z`. Run:

```
sh /tmp/TEST/air/root-login.sh apply /tmp/TEST/air/ssh/root.hash
```

The helper bind-mounts a RAM copy of the account database. P1 uses a password
hash in `/etc/passwd`; a stock runtime using shadow passwords is also handled.
It does not restart SSH, change USB networking or write the stock filesystem.
Keep the existing SSH session open while verifying a second login.

Restore the original account database with:

```
sh /tmp/TEST/air/root-login.sh restore
```

A reboot also discards the override. Persistent activation and public-key
provisioning are not implemented yet; `FPVOS_AIR_SSH_KEYS` is rejected rather
than silently ignored. The stock USB address remains `192.168.3.100`.

## Stock-runtime reference

The stock-runtime bundle remains a radio/login reference. The separate source
profile below builds Kestrel with its AArch64 Artosyn camera/encoder backend.

Before persistent activation, verify the application/media interface, cold
boot, USB recovery and a stock-return path. The P1 has no independent hardware
UART in the current setup. Its paired partitions alone do not prove automatic
rollback. Never install Ascent's bootloader or partition layout on this board.

## Source camera development

`./build.sh p1-air-source` is the separate, experimental source-kernel target.
It builds Linux 6.18, a RAM root filesystem and the SC231AI module into
`output/p1-air-source/`. The original `p1-air` target remains the stock-runtime
reference. The source target also produces a P1-specific updater and firmware
bundle; see persistent installation below.

The source DT uses P1's measured memory layout and SPL `ar-spin-table` CPU
handoff. USB gadget code is shared with Ascent VRX; identity, addresses and
MACs are board configuration. The source image provides root:root SSH at
192.168.2.1, the address of every fpvOS air unit, and gives the host PC an
address from .200-.209 (a goggle is 192.168.3.1).
Persistent boot uses the P1 SPL directly; development can load the same
kernel and DTB into RAM through U-Boot USB. Booting a test image does not
select or flash it. Do not use the Ascent updater for P1.

### Camera pipeline

The source target builds the SC231AI sensor driver, CSI receiver, VIF, ISP,
CVISP capture and Wave5 encoder. The sensor uses standard I2C, GPIO, clock,
runtime PM and V4L2 controls, RAW10, with grouped exposure and
analogue/digital gain updates. Board timing, wiring and the tuning filename
live in the P1 device tree.

Two sensor modes, chosen by the V4L2 format and frame interval or by the
module's `mode` parameter (`1080p60`, `1080p50`, `1080p30`, `720p90`,
`720p60`):

| Mode | Sensor readout | Measured on the P1 |
|---|---|---|
| 1080p60 | 1920x1080, line 2240, frame 1125 | 60.02 fps |
| 1080p50 | 1920x1080, line 2240, frame 1350 | not run yet |
| 720p90 | 1920x720 (rows 180-907), line 2240, frame 750 | 90.03 fps captured, ~90 fps encoded, no drops |
| 720p60 | 1920x720, frame 1125 | 59.98 fps |

Stock P1 firmware (1.0.44, 2.0.5, 2.0.6) has one sensor table, 1080p60, and
only lowers the frame rate by lengthening the frame. The 720p rows are that
table with a shorter row window and frame, in the SmartSens register layout
the table itself uses. The lines stay 1920 wide: the sensor's column window
does shorten them, but the VIF front end then never measures a frame
(VIF 0x1ec/0x1f0 read 0) and nothing reaches the ISP, at every width and
padding tried. A 1920-pixel RAW10 line takes 12.7 us on the two 756 Mbit/s
lanes, so 720 rows top out near 90 fps. The receiver is not the cause: it
takes a gated MIPI clock (full-width lines of 3200 gate it and still capture),
and the cropped sensor still sends a packet per line, which the VIF never
accepts as a frame. The sibling SmartSens drivers narrow their output by
binning or skipping (Rockchip sc200ai 960x540, sc230ai 640x480), not by a
column window; a faster mode would be that, not 720p. kestrel-air codes the centre 1280 columns (the encoder reads from an
offset into each line), so 720p is the centre of the 1080p picture.

The ISP and CVISP replays were recorded at 1080p. `0011-frame-from-the-sensor`
rewrites the registers the provenance audit attributes to the frame for the
sensor's frame size, in the spellings the audit recognises. It takes fewer
rows of the 1920 line only, which is the line de3d's recovered delay is for.
The AE (`0005-exposure-in-the-sensor-mode`) reads the mode's line and longest
exposure from the sensor's subdevice.

The capture chain is brought up once per driver load. Another mode is another
load: `ar9311-camera-load MODE` reloads the camera drivers in it, with nothing
holding them open. kestrel-air does this itself when the receiver asks for
another mode.

`p1-air-camera-firmware` extracts and verifies the SC231 tuning and P1's
low-memory codec microcode from the pinned official firmware: the microcode
from 1.0.44, the tuning from stock 2.1.2 (`p1-air-212-vendor`; it looks better
than 1.0.44's). BETAFPV's `P1_SKY_v2.1.2_20260817_1c34cf1.img` has no download
link here: put it in the download directory's `p1-air-212-vendor/`. These remain
proprietary data inputs; vendor camera applications and media libraries are
not used by the source pipeline.

`ar9311-camera-control` builds automatic exposure from pinned source, adapts
the 478-entry P1 exposure table to the SC231AI V4L2 controls, and drives the
ISP's gain-dependent tuning. A source-built white-balance controller uses
the ISP's raw channel statistics, rejects dark/clipped or strongly coloured
zones, and gradually adjusts red/blue gains toward a robust neutral estimate.
P1 selects its measured statistics channel order through board configuration;
this order is distinct from the sensor's bus Bayer order.

After booting the development image:

```
ar9311-camera-record /tmp/short.h265 120
```

For longer recordings, stream to the host rather than filling the small RAM
filesystem. `ar9311-camera-record - 600` writes only HEVC data to stdout and
status to stderr. The wrapper discovers video nodes by name, owns its encoder
and exposure/white-balance processes, and prevents concurrent recordings. Driver-owned
scratch buffers keep idle capture DMA away from released application buffers.
Drivers stay initialized between recordings.

The underlying `ar9311-camera-test` imports camera DMA-BUFs directly into the
hardware encoder and returns each camera buffer only after encoder completion.
No CPU pixel copies or vendor media libraries are required. The default is
1080p60 HEVC, an 8 Mbit/s bitrate request and a 60-frame GOP. This is a camera
validation tool, not a Kestrel Air backend or a wireless video transmitter.

Cold-start capture, automatic exposure and hardware encoding produce
1080p video at approximately 60 fps. Validation includes 6,000-frame recordings,
recording interruption/restart, and complete camera-module unload/reload.
Receiver hardware decoding matches the host decoder byte for byte.

The VIF driver preserves its shared AXI enable/run state across restarts;
clearing those bits can leave frame interrupts running while pixel output stops.
The sensor and camera drivers still remain initialized between recordings.

`WB_MODE=auto` in `/etc/default/ar9311-camera` enables automatic white balance.
`WB_RED` and `WB_BLUE` are initial Q8 gains and anchor the neutral-selection
window. If insufficient neutral regions are available, the controller holds
its last valid gains. Set `WB_MODE=fixed` to use the configured gains directly.
The NT99235 camera (board M25007) is `fixed` at x1, as on stock.
Automatic gain changes are bounded and rate limited; stale statistics cause
the controller to fail and the recorder to report an error.

Automatic exposure and white balance have been exercised on the P1 in the
lit bench scene. This conservative neutral-selection algorithm is not the
vendor's AWB implementation, and is not colour-chart calibration or validation
under every illuminant. A scene dominated by a single colour may require
fixed gains. Host estimator tests run with
`python3 br-external/package/ar9311-camera-control/tests/test_awb.py`.

### Kestrel Air development

The source profile selects Kestrel's AR9311 backend and native SDIO radio
transport. It uses the same source camera drivers and DMA-BUF encoder path as
the recorder, with Kestrel owning encoded frame packetization, bitrate control,
receiver commands and AE/AWB lifecycle. No vendor media libraries are linked.
HEVC goes out at 1920x1080 and 60 fps, or 1280x720 at 90 or 60, sent as 4
slices, with intra refresh: a band of CTU rows sweeps the picture every 17 frames, so keyframes
come only when the receiver asks for one (the Wave5 control of
`0019-media-wave5-hevc-intra-refresh.patch`, its band kept at 2 rows or more by
`0027-media-wave5-intra-refresh-band.patch`; strips refresh by columns,
`0028-media-wave5-intra-refresh-columns.patch`). A kestrel-air that knows
`0053-media-wave5-intra-refresh-scattered.patch` refreshes a ninth of the 64x64
blocks in every picture instead, spread over it. A receiver's 720p request
at 60 fps or below runs 720p60: the sensor at 1080p60 and the whole picture
scaled down to 1280x720 by the CVISP's output 3 (`0014-cvisp-scaled-output.patch`:
the capture node takes a 1280x720 format). The CVISP's output 1, which carries
every other mode, only windows: its output size, set to 1280x720 with its
input at 1080p, writes the top-left 1280x720 unscaled (tried 2026-11-18).
Above 60 a 720p request runs 720p90, and the Ascent goggles' "720p100" (sent
as 120) runs at 100 where the sensor has the faster link clock, else at 90:
those are the sensor's centre 720 rows, the encoder the centre 1280 columns,
67% of the width. At 50 fps, for a 100 Hz screen, 1080p and 720p run the
sensor's 1080p50, with either camera (the NT99235's: `ar9311-capture` 0016);
not run on a unit yet. Everything else runs 1080p60. It stores and reports the
mode that runs (a 720p100 request without the faster clock: 1280x720@90).
kestrel-air says `720p90=1` and `modes=1920x1080@60,1280x720@60,1280x720@90`
(and `1280x720@120` with the faster clock) in its info: a kestrel-gnd that
knows them offers those alone, each with its field of view (`fov=`:
"720p60 (100%)", "720p90 (67%)").

Until the backend is published and the package revision is updated, use a local
Kestrel checkout containing the AR9311 backend. After configuring the source
profile, add this to the ignored `output/p1-air-source/local.mk`:

```make
KESTREL_AIR_OVERRIDE_SRCDIR = /absolute/path/to/kestrel-air
```

Build with `./build.sh p1-air-source`. After changing Kestrel source, run
`make -C output/p1-air-source kestrel-air-rebuild all`.

The build extracts the pinned stock radio defaults and adapts them for
Open8030 AP operation. At boot, `S43factory` mounts this unit's factory data
read-only, then `S44ar9311-radio` validates and merges its power offsets into
`/run/ar9311-radio/config.json`. The firmware loader uses that RAM file through
`/lib/firmware/p1-air-radio.json`. No private radio JSON needs to be uploaded.
Use matching, validated Open8030 builds on air and receiver, with native SDIO
framing. After fixing a provisioning failure, retry
`/etc/init.d/S44ar9311-radio start`. Provide the paired
receiver's four-byte `bb_mac_addr_0` array in
`/var/lib/kestrel-air/peer.json`. The source profile starts Kestrel automatically.

The launcher shares the recorder's camera lock and supplies board tuning and
initial white-balance settings. Kestrel currently uses automatic white balance.
Kestrel, radio provisioning and firmware loading start automatically.
Pairing and application settings persist in the existing `usrdata` volume of
the `usr_data` partition.

### Bind button and status LEDs

The source DT declares GPIO42 as an active-low, 20ms-debounced bind input.
`gpio-keys-polled` supplies `KEY_WPS_BUTTON` through an input named
`p1-air-bind`, using 20ms polling until GPIO interrupt support is available.
GPIO0/1 are LED-class outputs named `p1-air:status-0` and `p1-air:status-1`.
Kestrel accesses these standard interfaces; it does not export board GPIOs.
A press/release starts pairing; long holds do not start a firmware upgrade.
Pairing is saved in the persistent fpvOS settings directory.

Physical checks on P1 confirm output 0 is red and output 1 is green, with
active-low control. Press/release successfully pairs and saves the receiver; red lights during pairing, green blinks when disconnected, and green is
steady with red off during video. An 11.6-second continuous hold leaves Kestrel
running and triggers pairing only on release, without an upgrade or reboot.
These checks complement the software-triggered pairing and input-state tests.

### Factory partition preservation

Both P1 profiles preserve the unit's existing `factory` partition in place.
It remains the authoritative source of factory calibration, including
`/factory/ar8030_pwr.json`; calibration is not copied from another unit or
bundled into a generic firmware image. The installer/updater must exclude
this partition from erase, format, replacement and migration operations.
Do not run the vendor startup fallback that formats an unavailable factory
filesystem.

The source profile accesses factory storage read-only. The shared optional
`radio-calibrate` helper takes only `baseband.basic.power.pwr_offset` from the
factory file: exactly four integers in Open8030's supported range of -6 through
+6. Any other key in the file is named in the log and ignored, never merged, so
a unit whose file carries more than the stock template still starts. Duplicate
keys, malformed JSON and oversized inputs are rejected. Board calibration
tables, identity, channel policy and pairing cannot be overwritten by the
factory file. Every stock `ar8030_pwr.json` seen so far is the template (only
`pwr_offset`, all zero); a real unit's own file is not in the repository.

The helper replaces the offsets in the extracted board configuration and
atomically publishes a mode-0600 file in RAM. Calibrated startup requires the
factory mount to be read-only and the firmware loader path to resolve to that
generated file. Without usable factory data (`S43factory` failed, or no valid
offsets), the P1 starts the radio anyway, as stock firmware does without its
factory file: board defaults, offsets 0, and at most
`calibration_fallback_power` (14 dBm, about 25 mW) at start-up, with a warning
on the console and in the kernel log. Kestrel's TX power setting still applies
once it runs, uncalibrated. With `calibration_fallback_power` empty, a failure
stops startup before loading SDIO, as before. A previous runtime configuration
is never reused, storage is never formatted, and generic offsets never replace
a unit's own. A running radio is left alone; applying changed calibration
requires a cold boot. VRX boards without host provisioning retain Open8030's radio-side factory
reader; the helper and JSON library are selected only where needed.

**When the radio does not start.** `S44ar9311-radio` waits 20 s for
`/dev/arlink0`; if the firmware has not come up it resets the chip (the SDIO
host unbound, the power sequencer rebound, the host bound again) and loads it
once more. If there is still no radio, `S47radio-check` (after the settings
volume) reboots the unit, at most twice in a row: the count is kept in
`/persist/fpvos/radio-reboots` and cleared by the next radio that comes up.
With no settings volume it does not reboot, and after two it stays up for USB
and SSH.

**Heat.** kestrel-air backs off from 95 C on the SoC (`sys_thermal_c`) until it
is 8 C cooler: on the bench the radio and the sensor go to their low-power
level, whatever the standby setting; flying, TX power is capped at 20 dBm
(`sys_thermal_cap_dbm`). It still reboots at 110 C, as stock does.

**Both CPUs.** The installed kernel runs on both Cortex-A53s with warnings and
worse on the console (`loglevel=4`; `dmesg` has everything). Only the HID-upload
recovery kernel keeps the bring-up `maxcpus=1 loglevel=7`.

Host tests (a C compiler and Jansson development headers are required):

```sh
python3 br-external/package/ar9311-radio/tests/test_calibration.py -v
```

Pairing and user preferences use the existing `usr_data` partition, separate
from factory calibration. A verified pre-installation backup remains part of
recovery preparation. Firmware updates must preserve both factory and user data.

The source profile builds the shared Artosyn QSPI driver and mainline SPI-NAND,
UBI and UBIFS into the recovery kernel. Its device tree exposes the existing 6 MiB factory partition at offset 2 MiB,
marked read-only, and the existing 6 MiB `usr_data` partition at `0x7100000`,
writable. The partitioned master device and command-line partition overrides
are disabled. Bootloader and environment are not exposed for writes. Both
banks' kernel/DTB/rootfs (`kernel0/1`, `dtb0/1`, `userapp0/1`) and the two GPT
records are exposed: no bank is fpvOS's or stock's for good, and the updater's
checks, not the DT, keep the stock bank unwritten.

`S43factory` runs after USB/SSH startup. It checks the factory partition name,
offset, size, erase/page geometry and write protection, attaches UBI in read-only
mode, finds the volume named `factory`, and mounts `/factory` with
`ro,nodev,nosuid,noexec`. It never formats, repairs or resizes storage. Failure
leaves USB/SSH available and reports calibration unavailable. To retry:

```sh
/etc/init.d/S43factory start
```

Host guard tests run with
`python3 br-external/board/p1-air/tests/test_factory.py`.
The hardware test compares every factory byte before/after attach and remount,
checks calibration hashes against stock and verifies that writable opens of
MTD and factory files are rejected. The factory path remains read-only;
the firmware updater preserves factory and the stock bank.

### Persistent application settings

`S45settings` validates the stock `usr_data` partition geometry and discovers its
existing UBI volume by name: units name it `usrdata` or `usr_data` (two matching
volumes are refused). It mounts UBIFS at `/persist`, creates only
`/persist/fpvos/kestrel-air`, and bind-mounts that directory at
`/var/lib/kestrel-air`. Vendor files under `lowdelay` are left intact. The existing
filesystem is reused without formatting, resizing, repartitioning or changing
its format. On a failure SSH stays available and Kestrel still starts, on
default settings in `/run/kestrel-air-settings` (RAM): changes made then are
not saved, and both the supervisor's log and the kernel log say so
(`persistent settings unavailable`). The fallback never writes to the empty
`/var/lib/kestrel-air` mountpoint, so `S45settings` can still mount the volume
afterwards (stop Kestrel first). The unit then also has no saved pairing.

Kestrel writes `settings.json` and `peer.json` there. Saves write a complete
temporary file, sync it, rename it over the previous file and sync the directory.
An interrupted save leaves the old or new complete file. An interrupted writer
can leave a temporary file; Kestrel does not read it as settings. New files use
mode 0600. The writers return an error when saving fails, including when durability
cannot be confirmed after a rename; pairing logs report failed saves.

```sh
/etc/init.d/S45settings start
/etc/init.d/S60kestrel-air start
```

Stop Kestrel with `/etc/init.d/S60kestrel-air stop` before
`/etc/init.d/S45settings stop`. The shutdown entry unmounts
the bind and underlying volume. Stock settings are not automatically imported;
fpvOS owns its separate directory. Pair once under fpvOS to populate its peer
file. Settings persist across power cycles, stock boots and firmware updates.
The NAND installer below handles firmware persistence separately.

Host storage guards: `python3 br-external/board/p1-air/tests/test_settings.py -v`.
Kestrel's `make test` includes injected save failures and a killed-writer test.

Hardware validation saved a paired receiver and a changed preference using
Kestrel's writers, then power-cycled without a global sync after the saves.
Stock Linux mounted the same volume and both files matched byte-for-byte.
A second fpvOS RAM boot loaded them automatically and resumed wireless video
without re-pairing. The test preference was restored afterward; the pairing
remains saved. Factory bytes and the vendor's user configuration were preserved.

### Autostart and supervision

The source profile starts the shared `S60kestrel-air` service after factory
calibration, radio initialization and persistent settings. The launcher refuses
to start without the radio device; without the settings mount it starts on
defaults in RAM (see above). Startup failures leave USB and SSH available. No radio reflash, system reboot or NAND
firmware write is part of recovery.

The supervisor gives each launcher, Kestrel and its AE/AWB helpers a process
group. It reaps orphaned helpers after crashes before restarting. A shared kernel
file lock excludes the standalone camera recorder and releases automatically
when the last worker exits. Stop the service before using `ar9311-camera-record`
or running `kestrel-air-run` manually.

Exited applications restart after two seconds. Each further run shorter than
60 seconds doubles the wait, up to 10 seconds; a longer run resets it. The
supervisor never gives up: in flight, video must come back whenever it can.
Normal shutdown sends TERM to the launcher and Kestrel for camera cleanup,
then terminates surviving helpers. After five seconds it escalates to KILL.
A group that still exists five seconds after that never gets a competing
camera owner: during a stop the supervisor exits (`failed-cleanup`);
after a crash it reports `stuck-cleanup`, keeps killing, and restarts once
the group is gone. This is process supervision, not a general
kernel-hang watchdog; the encoder's existing stall and helper-exit checks still
provide application-level fault detection.

```sh
/etc/init.d/S60kestrel-air status
/etc/init.d/S60kestrel-air stop
/etc/init.d/S60kestrel-air start
/etc/init.d/S60kestrel-air restart
cat /run/kestrel-air/status
tail /run/kestrel-air/current.log
```

`current.log` and `previous.log` are each capped at 1 MiB in RAM. Shutdown stops
Kestrel before unmounting settings. The service is installed for the AR9311
backend; each board chooses whether to invoke it from init. Other air backends
retain their existing startup scripts.

Host supervision checks: `python3 br-external/package/kestrel-air/tests/test_supervise.py -v`.

Hardware checks covered cold-boot autostart, Kestrel SIGKILL during video,
an exposure-worker SIGKILL, restart cleanup, retries with the settings storage
missing, and clean stop during streaming. (The retries were checked when the
supervisor still gave up after a budget; it now retries without limit, with a
capped backoff, and log, status, pipe or fork failures do not stop it - those
are covered by the host tests only.) Recovered HEVC streams decoded successfully;
the receiver repeated its stream-setup exchange after application restarts.
Continuous playback across a crash has not been validated. The standalone
recorder was excluded while Kestrel owned the camera and worked after service
stop. Factory and vendor configuration remained unchanged.

### USB modes

The source profile carries fpvOS_usb (`fpvos-usb` package). The serial port
(CDC-ACM) is there in every mode, and the updater on it changes the mode
(command 3 `normal`, `bridge` or `update`; fpvOS_usb `docs/protocol.md`):

- normal: USB Ethernet at 192.168.2.1 and SSH, as booted.
- update: the updater's clean mode, in RAM, for flashing.
- bridge: Kestrel stops and the USB network becomes the unit's AR8030, as an
  AR8030 on USB, for a host running ar_libre's `arlink.ko`. The host's
  upload is loaded into the chip over SDIO (it must be an SDIO build).
  `normal` reboots the unit back to its own firmware.

`tools/fpvos-update/client.py --board p1-air --port /dev/ttyACM0 bridge`
switches from the host. Bridge mode needs the FunctionFS gadget in the
kernel, so the stock-runtime profile has no bridge mode. The chosen mode is
saved in `/persist/fpvos/usb-saved-mode` (`S61fpvos-usb` restores it at boot,
after the settings volume and Kestrel). Checked on a unit: bridge mode starts,
and after a reboot or a power cycle the unit comes up in normal mode and is in
bridge mode about 6 s later; `normal` clears the saved mode.

### Persistent installation and USB recovery

The source profile boots fpvOS Linux 6.18 directly from NAND, from whichever
bank the updater installed it on (below), using the original SPL/U-Boot. It does not boot stock Linux or need a stock userspace hook
for normal operation or updates. The kernel embeds a small fpvOS recovery
root with USB Ethernet, SSH and the shared CDC-ACM update service.

The fixed P1_SKY partition geometry is validated before writes. The updater
picks the target bank at install time (`src/ar9311-banks.h`): the booted
bank when it holds fpvOS - its bundle, or its kernel when the bundle is
damaged (a repair) - else the bank booted stock does not run from. Stock, on
whichever bank a vendor update left it (1.0.44 runs from bank 1, a 2.x update
from bank 0), is never written; when fpvOS runs and the booted bank is neither
fpvOS nor stock, the install refuses rather than guess. It first selects the other bank, writes and
reads back the target's kernel and DTB, then updates the target's `userapp`
UBI volume with the full `FPVOSUP1` bundle. Only a successful full readback
permits GPT activation of the target. `fpvos-update nand stock` selects the
bank that holds stock (its kernel and a readable root), never one that may
not boot. GPT updates erase the nonselected copy, increment its generation,
recompute CRCs and verify the new record. Every readback that decides or
verifies a write (both GPT records, the target's kernel and DTB) also checks the partition's
ECC failure count, since a read returns the data even when ECC could not
correct it. A failed GPT write is erased again and read back clean, which
leaves the previous valid selection. No formatting, resizing, repartitioning,
bootloader update, or factory write is performed. Settings remain in their
existing directory. **Keep the unit powered during installation.** A power cut
in the middle of a GPT write can leave a page ECC cannot correct, and the SPL
then does not boot at all.

What the stock 1.0.44 SPL does, from its code (the same in 2.0.5): it reads
both GPT records and boots the valid one with the higher 32-bit generation at
record byte 532 (a tie goes to `gpt0`); the reserved field is not checked. It
stops, waiting for a reset, when both records are invalid or when a record
cannot be read (an uncorrectable ECC error). Each record's second erase block
is a spare, read only once the first is marked bad, so only the first block is
written. Every load (GPT, U-Boot, kernel, DTB) skips bad blocks from the start
of the partition, as the installer writes them. That holds for the compressed
kernel the installer requires; an uncompressed uImage would be read from
another offset.

At boot, embedded recovery checks the stored bundle against what its install
recorded and that its kernel/DTB match NAND, then mounts the squashfs root
where it lies in the bank, with a RAM overlay on top
([docs/P1-ROOT-FROM-FLASH.md](../../../docs/P1-ROOT-FROM-FLASH.md)). A
clean-mode request is consumed once. Missing, damaged or mismatched bundles
remain in USB recovery instead of starting Kestrel. Clean mode therefore uses the same source-built
kernel and requires no stock services.

The kernel entry guard arms the hardware watchdog and counts its boots in the
SPL's volatile scratch word. Recovery adopts the watchdog; a normal Linux
reboot and a power cycle clear the count. A panic or hang resets with the count
kept, and the SPL boots fpvOS again, so a crash in flight gets video back. Only
the third reset in a row without a clean reboot requests the USB boot, so a
kernel that keeps failing ends in U-Boot's USB downloader (about 4.5 minutes
when each try hangs until the 89-second watchdog). Leave the unit powered for
that: a power cycle starts the count over. This is not recovery from damaged SPL, U-Boot or a kernel that fails before
entry. It is also not A/B fpvOS: the other bank remains the stock system. Loss of power
during installation leaves stock selected until activation completes.

`./build.sh p1-air-source` produces these files under
`output/p1-air-source/images/`:

- `kernel.img`: OTRA/uImage with LZ4-compressed guarded kernel and recovery.
- `betafpv-p1-air.dtb`: source device tree.
- `fpvos-p1-air.fwu`: kernel, board DTB and squashfs root filesystem.
- `fpvos-update-p1-air`: standalone initial installer for stock clean mode.
- `fpvos-p1-air-bootstrap.sh`: one-time stock clean-mode launcher.

`./build.sh p1-air-source recovery` then adds `kernel-recovery.img`: the slim
kernel a stock unit boots from RAM through the Artosyn HID loader (the browser
flasher's and the fpvOS Recovery app's `kernel.img`). It is built from a copy of
the kernel tree with `linux-recovery.fragment` (no camera, encoder, input or
debug; XZ initramfs), 5.33 -> 4.19 MB, ~6.1 -> ~4.7 min over the loader;
`kernel.img` in the .fwu keeps the full driver set.

For initial installation, back up the device first. On the supported stock
release, copy the standalone installer to `/usrdata/fpvos-update` and launcher
to `/usrdata/fpvos-bootstrap.sh`, verify hashes and mark them executable. Refuse
to overwrite an existing clean flag or another installer. Write
`web:/usrdata/fpvos-bootstrap.sh` plus a newline to
`/usrdata/sirius-clean-system-flag`, sync, then reboot. The launcher removes its
staging files after copying the installer to RAM. This is a one-time installer,
not a persistent stock patch. Its diagnostic SSH retains stock credentials;
source recovery uses root:root, as does the default normal fpvOS profile.

Use the P1's native USB port, identified by serial `fpvos-p1-air`:

```sh
python3 tools/fpvos-update/client.py --board p1-air --port /dev/ttyACM<N> info
python3 tools/fpvos-update/client.py --board p1-air --port /dev/ttyACM<N> verify output/p1-air-source/images/fpvos-p1-air.fwu
python3 tools/fpvos-update/client.py --board p1-air --port /dev/ttyACM<N> install output/p1-air-source/images/fpvos-p1-air.fwu
```

`install` enters clean recovery, transfers and verifies the bundle, installs it,
reboots and checks the running image hash. `--no-reboot` leaves the completed
installation in recovery for inspection. Updates are unsigned development
bundles with integrity checks, without signature or version-order enforcement.

To select the preserved stock kernel, DTB and rootfs and reboot:

```sh
python3 tools/fpvos-update/client.py --board p1-air --port /dev/ttyACM<N> stock
```

Stock has a different USB identity; verify its boot separately. The custom bank
remains stored but inactive. Stock reflashing may replace either bank or the GPT flags;
reinstall fpvOS through the initial installer afterward. It must not depend on
old hooks surviving a vendor reflash.
