# HGLRC Draco Lite Air — source bring-up

The Draco Lite Air is an AR9311 (Proxima) video transmitter built around the
same camera chain as the P1 Air: a MIPI-CSI sensor into the Artosyn capture
block (csi2 → vif → isp → cvisp), a wave5 encoder, and the AR9311's own radio.
This board port runs the open-source stack on it — a source-built kernel with a
squashfs RAM rootfs — against the vendor's proprietary camera firmware, which
is extracted from HGLRC's image at build time and never committed.

The unit's stock firmware is a single NAND image; fpvOS installs alongside it
through the unit's USB gadget, and the stock boot stays preservable through the
update backend's bank handling.

## Layout

| Path | What it is |
| --- | --- |
| `dts/hglrc-draco-lite-air.dts` | The board's device tree (compatible `hglrc,draco-lite-air`, `artosyn,proxima-9311`), over `board/common/ar9311/dts` |
| `source-rootfs-overlay/` | `/etc/default/ar9311-camera*` sensor configs, init.d scripts, radio and USB gadget settings |
| `open8030-profile/` | The `draco_lite_air.c` Open8030 profile (with `bb_defaults.inc`); `build.sh` exports `OPEN8030_PRIVATE_DIR` to it and the defconfig selects it |
| `tests/` | Host-side tests: factory data, init.d wiring, radio check, settings |
| `linux.fragment`, `linux-recovery.fragment`, `busybox.fragment` | Kernel and busybox config fragments |
| `source-post-image.sh` | Wraps the kernel (bootguard + lz4 + uImage + `mkar9311img.py`) and packages `images/fpvos-draco-lite-air.fwu` |
| `recovery-kernel.sh` | The slim HID-upload recovery kernel the USB loader boots |

Packages that carry Draco-specific pieces live under `br-external/package/`:
`draco-lite-air-vendor` (image extraction), `draco-lite-air-camera-firmware` (tuning
bins), `draco-lite-air-radio-config` (the radio profile), and the `fpvos-update`
`draco-lite-air` backend.

## Build

```sh
./build.sh draco-lite-air-source config   # dracoliteair_source_defconfig
./build.sh draco-lite-air-source all      # the full image
```

The vendor image is fetched, not shipped: put HGLRC's
`A1_SKY_DRACO_LITE_PLUS_V2.0.0_2002.img` (sha256
`9cf77510de7c7127495ef0b035525de57a16bb82ce4437d2d39fb2a7dd8dd872`) into the
download directory and point `DRACO_LITE_AIR_VENDOR_DL_DIR` at it. The build
extracts the camera firmware and radio profile from it, byte-patches the
tuning bins, and records only their sha256s — the blob itself never enters
the repository or the image's source tree.

Outputs land in `output/draco-lite-air-source/`: `images/fpvos-draco-lite-air.fwu` is
the flashable bundle, `images/kernel-recovery.img` the recovery kernel.
`./build.sh draco-lite-air-source recovery` rebuilds the recovery kernel from the
source build's kernel.

## Installing on a unit

The unit exposes a USB CDC gadget in clean mode (`1d6b:0104`, serial
`fpvos-draco-lite-air`, manufacturer `HGLRC`). From a host:

```sh
python3 tools/fpvos-update/client.py --board draco-lite-air --port /dev/ttyACM0 clean
# the unit reboots into clean RAM mode; then:
python3 tools/fpvos-update/client.py --board draco-lite-air --port /dev/ttyACM0 \
    install output/draco-lite-air-source/images/fpvos-draco-lite-air.fwu
```

`install` verifies the bundle against the profile (`board_id` `DA2L`, the
image names `kernel.img`, `hglrc-draco-lite-air.dtb`, `rootfs.squashfs`),
writes the NAND through the on-unit helper, and reboots into the new
firmware. The helper works in `/run/fpvos-update/` — the same place the
receiver reports its state, so a successful install reports success.

On the unit itself the same flow is `fpvos-update nand clean`, a reboot into
the initramfs, then `fpvos-update nand install /tmp/package.fwu`.

## Camera

One device-tree node (`camera@30`) answers for whichever module the unit
carries; the bench unit's is the **SC231AI**, and its fpv tuning is the
default:

- **SC231AI** (SmartSens, i2c `0x30`, board SMX-231-V5): 1920x1080@60, the
  bench unit's fitted sensor (runtime probe success verified 2026-12-31,
  power/reset GPIOs 104/107); `sc231-tuning-preview-fpv.bin` is the default
  tuning (the `draco-lite-air-camera-tuning.bin` symlink points at it), with
  night and race variants installed alongside for bench selection.
- **OS04J10** (OmniVision, RAW10, i2c `0x3c`): its full 2560x1440@60 linear
  readout; the capture chain takes a 1920x1080 window over it and output 3 of
  the cvisp block scales to the encode size. The sensor's single mode is
  recovered register-for-register from the vendor library.
- **NT99235** (Novatek, RAW12 RGGB, i2c `0x1a`, board M25007): 1920x1080@60,
  its only mode here (the 720p90 table is four-lane).

`ar9311-camera-load` probes each in turn, keeps the one that answers in
`/run/ar9311-camera.sensor`, and `ar9311-camera-env` then sources, in order:
the board's `/etc/default/ar9311-camera`, that sensor's
`/etc/default/ar9311-camera.<module>`, and finally a unit's own
`/persist/fpvos/camera.env` for bench experiments without a reflash.

The sensor files carry the chain's arguments (`CSI_ARGS`, `VIF_ARGS`,
`ISP_ARGS`, `CVIS_ARGS` — all quoted, all defaulted empty by the env script),
the tuning bin (`TUNING`), and the white-balance anchors. Notable Draco
settings, all bench-verified 2026-12-22:

- `frame_w_ovr=1920 frame_h_ovr=1080` keeps the P1's 1080p-native replay
  tables coherent (the remapped 1440p path did not complete frames on the
  bench), and `ar_isp_de3d_hts=0` restores the vendor's line length.
- `src_width=1920 src_height=1080` makes the front-end geometry, the ISP's
  replay and the encoder agree on the window; the sensor keeps its full
  readout.
- `CVIS_ARGS="s3_aa=1"` opts this board into the scaled output's anti-alias
  filter (the vendor's control word carries it; the default `0` is the P1's
  tested value, so no other board changes).
- The OS04J10's race-tuning file caps exposure at 893 lines; the AE patch
  (damping 32, tolerance 5) shipped in `draco-lite-air-camera-firmware` keeps the
  AE from limit-cycling against its own noise floor.
- The NT99235 runs `WB_MODE=fixed` at x1 gains, as stock does — its tuning
  file has the AWB off.

## Tests

```sh
python3 br-external/board/draco-lite-air/tests/test_factory.py -v
python3 br-external/board/draco-lite-air/tests/test_inittab.py -v
python3 br-external/board/draco-lite-air/tests/test_radio_check.py -v
python3 br-external/board/draco-lite-air/tests/test_settings.py -v
python3 -m unittest discover -s br-external/package/draco-lite-air-vendor/tests -v
```

The GitHub `checks` workflow runs these (and shell-syntax checks over the
board's scripts) on every push and pull request.

## Bench verification

Pending on the Draco Lite Air bench unit (stock LITE+ 2002 / TURBO 20260421):
install from stock without reflashing, camera live on the SC231AI (OS04J10 as
the option), radio link with the 20/24/28 power levels and the factory
`pwr_offset` honored, and stock return. The Pro Air port's measurement record
(`BENCH-VERIFICATION.md`, `BUILD-NOTES.md` in its porting snapshot) is the
format to follow.