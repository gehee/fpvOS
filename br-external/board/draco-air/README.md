# HGLRC Draco A2 Pro Air — source bring-up

The Draco A2 Pro Air is an AR9311 (Proxima) video transmitter built around the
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
| `dts/hglrc-draco-pro-air.dts` | The board's device tree (compatible `hglrc,draco-pro-air`, `artosyn,proxima-9311`), over `board/common/ar9311/dts` |
| `source-rootfs-overlay/` | `/etc/default/ar9311-camera*` sensor configs, init.d scripts, radio and USB gadget settings |
| `open8030-profile/` | The `draco_air_pro.c` Open8030 profile (with `bb_defaults.inc`); `build.sh` exports `OPEN8030_PRIVATE_DIR` to it and the defconfig selects it |
| `tests/` | Host-side tests: factory data, init.d wiring, radio check, settings |
| `linux.fragment`, `linux-recovery.fragment`, `busybox.fragment` | Kernel and busybox config fragments |
| `source-post-image.sh` | Wraps the kernel (bootguard + lz4 + uImage + `mkar9311img.py`) and packages `images/fpvos-draco-air.fwu` |
| `recovery-kernel.sh` | The slim HID-upload recovery kernel the USB loader boots |

Packages that carry Draco-specific pieces live under `br-external/package/`:
`draco-air-vendor` (image extraction), `draco-air-camera-firmware` (tuning
bins), `draco-air-radio-config` (the radio profile), and the `fpvos-update`
`draco-air` backend.

## Build

```sh
./build.sh draco-air-source config   # dracoair_source_defconfig
./build.sh draco-air-source all      # the full image
```

The vendor image is fetched, not shipped: put HGLRC's
`A1_SKY_DRACO_PRO_V2.0.0_2007.img` (sha256
`7ebe86ec941442c7f74d6a56d906565657f59809873a85b81242be0b6079e241`) into the
download directory and point `DRACO_AIR_VENDOR_DL_DIR` at it. The build
extracts the camera firmware and radio profile from it, byte-patches the
tuning bins, and records only their sha256s — the blob itself never enters
the repository or the image's source tree.

Outputs land in `output/draco-air-source/`: `images/fpvos-draco-air.fwu` is
the flashable bundle, `images/kernel-recovery.img` the recovery kernel.
`./build.sh draco-air-source recovery` rebuilds the recovery kernel from the
source build's kernel.

## Installing on a unit

The unit exposes a USB CDC gadget in clean mode (`1d6b:0104`, serial
`fpvos-draco-air`, manufacturer `HGLRC`). From a host:

```sh
python3 tools/fpvos-update/client.py --board draco-air --port /dev/ttyACM0 clean
# the unit reboots into clean RAM mode; then:
python3 tools/fpvos-update/client.py --board draco-air --port /dev/ttyACM0 \
    install output/draco-air-source/images/fpvos-draco-air.fwu
```

`install` verifies the bundle against the profile (`board_id` `DA2P`, the
image names `kernel.img`, `hglrc-draco-pro-air.dtb`, `rootfs.squashfs`),
writes the NAND through the on-unit helper, and reboots into the new
firmware. The helper works in `/run/fpvos-update/` — the same place the
receiver reports its state, so a successful install reports success.

On the unit itself the same flow is `fpvos-update nand clean`, a reboot into
the initramfs, then `fpvos-update nand install /tmp/package.fwu`.

## Camera

One device-tree node (`camera@30`) answers for either module the unit carries:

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
  (damping 32, tolerance 5) shipped in `draco-air-camera-firmware` keeps the
  AE from limit-cycling against its own noise floor.
- The NT99235 runs `WB_MODE=fixed` at x1 gains, as stock does — its tuning
  file has the AWB off.

## Tests

```sh
python3 br-external/board/draco-air/tests/test_factory.py -v
python3 br-external/board/draco-air/tests/test_inittab.py -v
python3 br-external/board/draco-air/tests/test_radio_check.py -v
python3 br-external/board/draco-air/tests/test_settings.py -v
python3 -m unittest discover -s br-external/package/draco-air-vendor/tests -v
```

The GitHub `checks` workflow runs these (and shell-syntax checks over the
board's scripts) on every push and pull request.

## Bench verification

Verified end-to-end on a production unit (kernel 6.18.36-fpvos-ar9311,
firmware 2026.12.alpha11): the camera reaches live in ~20 ms, the chain
completes at 60 fps (`ar-cvisp/completions` +120 per 2 s, wave5 `frame_rate
60`), the radio links at MCS 8 with zero send failures over a 19.4 Mbps
video stream, and the AE converges to within ~3 luma steps of its held set
point. The full measurement record lives in the porting snapshot's
`BENCH-VERIFICATION.md`; build and environment notes in `BUILD-NOTES.md`.