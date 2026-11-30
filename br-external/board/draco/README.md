# HGLRC Draco VRX — experimental bring-up

Build with `./build.sh draco`; output goes to `output/draco/images`.
It produces `fpvos-draco.fwu` (kernel, Draco DTB and SquashFS root),
`kernel.img` with embedded USB/SSH recovery, and `fpvos-update-draco`.
This is an experimental bring-up image, not a complete video receiver.
Do not select a P1 target in a flasher.

**Hardware validation pending: hold off on installation until the Draco boot
metadata and an independent recovery or RAM-boot path are verified.** The
installer writes internal NAND and changes boot selection; it is not a
RAM-only test. A preserved stock bank is not sufficient recovery if the
custom kernel fails before USB starts.

Initial installation uses the B07 stock one-shot clean flag and the supplied
`fpvos-draco-bootstrap.sh` plus `fpvos-update-draco`. The official startup
script sources a `web:<script>` flag after consuming it. The backend checks
the exact B07 SDK version, stock kernel, command line and NAND geometry.
Other releases are rejected. This route is implemented but untested on
hardware; it does not depend on guessed USB bootloader addresses.

The standalone recovery kernel/DTB can also be used once a Draco USB RAM
loader is validated. The web flasher still needs a Draco target. Do not write
the bundle directly to a raw MTD partition.

The profile reuses the shared AR9311 kernel, MMC/GPIO, decoder and media
tools. The board tree describes eight GPIO keys, SD, USB peripheral mode,
and the parallel RGB connection to an IT66121 HDMI bridge. DSI is disabled.
GPIO66 enables the 5 V rail as in the official B07 startup script.

The firmware package downloads the official HGLRC B07 image, verifies its
SHA-256, extracts the compressed low-memory Wave5 firmware from userapp0,
and verifies the extracted file before installing it. No vendor binary is
stored in Git.

## Bring-up limitations

- SPL, vendor data, factory calibration, bootloaders and usr_log remain
  read-only. The updater checks the shared Artosyn NAND geometry and GPT,
  preserves the stock bank, verifies writes before activating fpvOS, and
  provides a stock-bank selection operation. Boot-state and usr_data are
  writable for bank selection and clean-mode state.
- The backend currently requires the SteadyDigital-style single GPT record,
  an erased gpt1, coherent bit-47 selection across all five bank pairs, 128 KiB eraseblocks,
  2 KiB pages and 128-byte OOB. These are runtime checks, not a claim that
  Draco's actual boot chain has been verified. A mismatch stops installation.
  GPT selection is an in-place erase/write, so it is not power-fail atomic.
- Radio startup is disabled. Draco's stock radio binary differs from P1;
  its defaults, calibration source and power tables need an independent
  Open8030 profile comparison before enabling transmission.
- Kestrel is not included yet. Its Draco BSP must use the semantic evdev
  codes from `draco-keys`, rather than the P1 ADC keypad or stock ASCII codes.
- The bridge's precise part number needs checking: the mainline IT66121
  driver does not automatically support IT66122. Its driver permits polling
  without an IRQ, though the upstream binding currently requires an IRQ.
  GPIO67 is the connector HPD input, not an assumed bridge interrupt.
- The fixed supply nodes describe IT66121's required voltages, not measured
  board rails. DPI pinmux, clocks and the shared 1080p60 programming still
  require hardware validation.
- The stock image contains no SPL. Neither its USB loader entry nor safe
  bank switching is established merely by sharing the AR9311 chipset.

First validate boot/USB, bridge identity and HDMI, the eight keys, SD and
decoder output. Then integrate Kestrel and the verified radio profile.
Hardware boot, install, clean update and stock restoration remain untested.

## Tester installation (official B07 only)

Keep a complete off-device flash backup and stable power. The first custom
boot and recovery path are not hardware-proven. The image currently provides
SSH, update/recovery and media diagnostics, not Kestrel or a radio link.

1. Build with `./build.sh draco`. In `output/draco/images`, retain the
   `.fwu`, updater executable and bootstrap script together.
2. Copy `fpvos-update-draco` to stock Linux as `/tmp/fpvos-update`, make it
   executable, then run `/tmp/fpvos-update nand preflight` as root. Stop if
   it fails; do not bypass identity or geometry checks.
3. Copy that executable to `/usrdata/fpvos-update` and
   `fpvos-draco-bootstrap.sh` to `/usrdata/fpvos-bootstrap.sh`, both mode
   0700. Confirm there is no existing `/usrdata/sirius-clean-system-flag`.
4. Write exactly `web:/usrdata/fpvos-bootstrap.sh` followed by a newline to
   that flag, sync, and reboot. Stock consumes the flag and starts the
   temporary updater with USB serial identity `fpvos-draco`.
5. Select the newly enumerated Draco serial port and run:
   `python3 tools/fpvos-update/client.py --board draco --port /dev/ttyACM<N> install output/draco/images/fpvos-draco.fwu`.
   Replace `<N>` with its actual port number. Do not select a P1 board.
6. Confirm boot, SSH (root:root), then test a clean-mode update and stock-bank
   restoration before distributing the image.

If preparation fails before installation, the one-shot flag has already
been consumed; power cycling returns to the unchanged stock boot selection.
That does not guarantee recovery from a bad installed kernel. Embedded
recovery can handle root-image failures only after the custom kernel boots.
