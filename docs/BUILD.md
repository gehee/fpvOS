# Building fpvOS

fpvOS builds a complete SD-card image for the goggle, and an image for the
Ascent air units, from source, with one manual step: extracting the proprietary
vendor blobs from firmware you own. Nothing proprietary ships in this repo.

> **Just want to fly it?** You don't need to build anything: the images are on
> the [releases page](https://github.com/gehee/fpvOS/releases/latest), and
> [INSTALL.md](INSTALL.md) takes you from download to flying.

## Dependencies

A Linux host. On Debian / Ubuntu, everything except the one Python package:

```sh
sudo apt install -y build-essential git wget cpio unzip rsync bc file \
    libncurses-dev libssl-dev python3 python3-pip mtools gdisk fdisk xz-utils
pip install ubi_reader          # or: pip install --break-system-packages ubi_reader
```

What each group is for:

- **build-essential, git, wget, cpio, unzip, rsync, bc, file, libncurses-dev,
  libssl-dev** — Buildroot's host prerequisites. Buildroot builds its own
  cross-toolchain, so you do **not** need a cross-gcc.
- **mtools, gdisk, fdisk** — SD-image assembly (`mformat`/`mcopy`/`mmd`,
  `sgdisk`, `sfdisk`; `sfdisk` left util-linux for its own `fdisk` package in
  Debian 11 / Ubuntu 22.04). The image is built **rootless** — no loop mounts, no
  sudo. (sudo is only needed to `dd` the finished image onto a card.)
- **xz-utils** — compresses the image to `sdcard.img.xz` for balenaEtcher.
- **python3 + `ubi_reader`** — vendor-blob extraction. `ubi_reader` unpacks the
  UBIFS rootfs out of the Caddx firmware. If it gives you trouble, `ubidump`
  is a lighter single-file UBIFS reader; the kernel route (`nandsim` +
  `ubiattach` + `mount -t ubifs`) also works but needs root and kernel modules.
  Only `--from-device` uses `ssh` instead of `ubi_reader`.

Also: **~30 GB free disk** and a long coffee's worth of time for the first
Buildroot build (the cross-toolchain, the kernel, Mesa and the LLVM it builds
with all compile from source once).

The applications and the radio's host stack are fetched from GitHub at the
commits this tree pins: kestrel, `ar-libre` and, for the air image,
`kestrel-air`. To build against a fork or a local checkout instead, set
`KESTREL_SITE`, `AR_LIBRE_SITE` or `KESTREL_AIR_SITE` to another git URL, or
`AR_LIBRE_OVERRIDE_SRCDIR=<path>` (and the matching `*_OVERRIDE_SRCDIR`) to a
checkout.

## 1. Get the source

Buildroot is a submodule pinned to the version in `br-external/BUILDROOT_VERSION`,
so a recursive clone brings it down automatically:

```sh
git clone --recurse-submodules https://github.com/gehee/fpvOS && cd fpvOS
```

Already cloned without `--recurse-submodules`? Fetch it after the fact:

```sh
git submodule update --init --depth 1
```

## 2. Extract the vendor blobs

fpvOS needs the AR8030's firmware, Rockchip's `librga` and the stock boot
images. These are Caddx's own firmware — fpvOS never hosts them. By
default the script downloads the stock Caddx firmware from the official source,
caches it under `~/.cache/fpvos`, and extracts:

```sh
# Default: download stock Caddx firmware (cached) and extract
scripts/extract-ascent-vrx-pro-firmware.py

# ...or the runtime files from a goggle you can SSH into (stock or fpvOS);
# the boot images still come from a firmware image, so run one of the others
# once as well:
scripts/extract-ascent-vrx-pro-firmware.py --from-device root@192.168.3.1

# ...or from a firmware image you already downloaded:
scripts/extract-ascent-vrx-pro-firmware.py --from-ota Ascent_..._.img
```

The download URL is set by `FPVOS_FIRMWARE_URL` (or the `FIRMWARE_URL` constant
in the script); it needs `ubireader` (`pip install ubi_reader`) to unpack.

The blobs land in `vendor/` (git-ignored). Re-run any time; the script reports
exactly what it found and what's missing. See [`vendor/MANIFEST`](../vendor/MANIFEST)
for the full list and where each file comes from.

The Ascent VRX (AR9311) image needs no `extract-ascent-vrx-pro-firmware.py` run: its only
vendor file, the codec firmware `chagall.bin`, is downloaded and extracted by
the `ar9311-firmware` Buildroot package itself, from a pinned Caddx release
with both the image and the file hash-checked (see [AR9311.md](AR9311.md)).
That firmware ships as an OTRA image with a SquashFS root, a different format
from the goggle firmware this script unpacks, so the two extractors share no
code.

### `/factory` — which air units your goggle is paired with

Everything above is code shared by every VRX Pro. The pairing list is not:
`/factory/user_cfg.json` holds the MAC addresses of the air units this goggle
is paired with (`bb_mac_addr_N`, a ring of up to 100). kestrel pushes them to
the baseband at startup, and its bind menu adds to them. The goggle's own
AR8030 MAC is not in there - the chip supplies it - which is why an air unit
bound under stock links to fpvOS without being bound again.

No firmware download contains the list, because it is written per unit. It
does not have to come from the build either. Stock keeps its copy on the
goggle's internal NAND, and at every boot `S50factory` reads it and adds any
air unit the card's list is missing:

- nothing is written back: the partition is attached for the copy and
  detached again, and the volume is mounted read-only. UBI is attached as stock
  attaches it, so its own upkeep (refreshing a block with bitflips) can still
  run while it is attached, as it would under stock
- an air unit bound in fpvOS is saved on the card, so stock does not see it
- a goggle never paired under stock starts with an empty list: bind the air
  unit once from the menu

`--from-device` still copies the list into `vendor/rootfs/factory/`, and the
build then bakes it into the image. That is only useful for a build meant for
that one goggle. The file is personal: do not put it in a public repo or hand
someone an image built with yours, and never ship it in a release.
`post-build.sh` says so whenever a build carries one.

The vendor's own `factory_mount.sh` is deliberately not used, and not shipped:
when a mount fails it reformats the volume, which would destroy the list it
exists to protect.

### The boot chain

The card boots through the stock U-Boot and kernel, adapted for the SD card at
build time: the `fpvos-bootchain` package runs
[`boot/mkbootchain.py`](../boot/mkbootchain.py) on the stock `uboot.img` and
`boot.img` that `extract-ascent-vrx-pro-firmware.py` saves under `vendor/stock/` (from the
download or `--from-ota`). Everything it changes is in that script: three
U-Boot functions stubbed out so it can boot from SD, and a device tree whose
kernel command line mounts the card. It refuses a U-Boot build it does not
know, rather than patch it blind.

### Open8030, the open radio firmware (optional)

Both images can carry [Open8030](https://github.com/gehee/Open8030), an
open-source firmware for the AR8030 radio chip, next to stock's. It is built
from source (Zephyr, with the Zephyr SDK's RISC-V compiler; Buildroot downloads
both) with the board profiles in its own `profiles/`, reverse engineered from
the stock radio firmware. Every ground's radio config is fpvOS's own
`package/open8030/bb_config_fpvos_gnd.json` (MCS table, link profiles, channel
plan) with its receiver family's hardware values over it (`hardware/betafpv.json`
or `hardware/caddx.json`: PA calibration, starting power, ranging offset);
see `package/open8030/README.md`. To build with new or changed
profiles, build Open8030 from a local checkout (`OPEN8030_OVERRIDE_SRCDIR` in
`output/<board>/local.mk`).

Board defconfigs select `BR2_PACKAGE_OPEN8030_PROFILE`, a transport choice,
the optional `BR2_PACKAGE_OPEN8030_ROLE_AP` air role and factory-data policy.
The firmware recipe does not infer these from a host application or board name.

| Board | Profile | Transport | Role |
| --- | --- | --- | --- |
| VRX Pro | `ascent-vrx-pro.c` | USB | Ground/station |
| Ascent Lite/Lite+ | `ascent-lite-plus.c` | SDIO | Air/AP; factory data optional |
| Ascent VRX | `ascent-vrx.c` | SDIO | Ground/station |
| BETAFPV P1 Air | `betafpv-p1-air.c` | SDIO | Air/AP; factory data optional |

Bare profile filenames resolve in Open8030's `profiles/`; absolute paths select
private inputs. `OPEN8030_PRIVATE_DIR` overrides the profile directory using its
basename, and supplies a `bb_config_fpvos_gnd.json` of its own too. A ground
picks its hardware family with `BR2_PACKAGE_OPEN8030_HARDWARE` (`betafpv`,
`caddx`, or an absolute path) and automatic width with
`BR2_PACKAGE_OPEN8030_AUTO_WIDTH`; set `OPEN8030_CONFIG_DIR` to take the shared
file from another directory than `OPEN8030_PRIVATE_DIR`. SDIO keeps the pinned firmware's active-bus
detection; USB adds `AR_FORCE_USB`. The source pin and existing role flags stay
the same for all four boards. `BR2_PACKAGE_OPEN8030_PROFILE_P1_STOCK` still
generates the P1 profile from the stock image instead, to check it against
Open8030's.

The images then carry:

- the goggle gets `/lib/firmware/open8030.img` and `open8030.json`,
  and runs it by default; kestrel-gnd's RADIO > VRX Radio Firmware switches
  between it and stock's at the next radio start (the goggle's radio only, not
  the air unit's).
- the air unit gets `/usrdata/fpv/air/open8030/open8030.img`. A Lite, Lite+ or
  Nexus X5 uses it when `/usrdata/fpv/air/open8030/always` exists, which the air image
  ships (`BR2_PACKAGE_OPEN8030_AIR_DEFAULT=y` in `ascentlite_defconfig`); remove
  the file over ssh to go back to stock's. Both ends must run the same firmware
  family: an Open8030 air unit needs an Open8030 goggle.

Compatibility links retain the published USB and air firmware filenames;
Kestrel still probes `open8030-vrxpro-usb.img` directly. Loaders use the stable
`open8030.img` basename regardless of the selected board profile. Reapply the
board defconfig when updating an existing output directory, then rebuild the
Open8030 and affected host-radio packages.

`OPEN8030_OVERRIDE_SRCDIR` (in the board output directory's `local.mk`) builds a local Open8030 checkout
instead of the pinned commit.

## 3. Build

```sh
./build.sh            # defconfig -> full Buildroot build -> SD image
```

Sub-commands for iterating:

```sh
./build.sh config     # (re)generate the Buildroot .config from the defconfig
./build.sh kestrel    # rebuild only kestrel into the sysroot
./build.sh image      # re-assemble the image (rootfs already built)
./build.sh air        # the air unit's image, into output/ascent-lite/ (see below)
```

The VRX Pro images are in `output/ascent-vrx-pro/images/`:

- `sdcard.img` — the raw image, for `dd`
- `fpvos-ascent-vrxpro-<version>.img.xz` — the same image compressed, for balenaEtcher
  or Raspberry Pi Imager, and the one to copy around (`sdcard.img.xz` is a link
  to it)

Every image an fpvOS build hands out carries the fpvOS version in its name
(`scripts/fpvos-version`: `2026.11.beta1` on the tag, `2026.11.beta1+g<commit>`
between tags): `fpvos-ascent-vrx-<version>.fwu`, `fpvos-p1-air-<version>.fwu`,
`fpvos-p1-goggle-<version>.fwu`, the P1 ground image's `fpvos-vr04-hd-<version>.fwu`,
`fpvos-vr04-hd-pro-<version>.fwu` and `fpvos-p1-hd-vrx-<version>.fwu`,
`fpvos-steadydigital-<version>.fwu`, `fpvos-draco-<version>.fwu`, and the recovery
kernels `fpvos-p1-air-recovery-<version>.img`, `fpvos-p1-gnd-recovery-<version>.img`,
`fpvos-steadydigital-recovery-<version>.img` and `fpvos-draco-recovery-<version>.img`. The plain names (`fpvos-p1-air.fwu`,
`kernel-recovery.img`, `sdcard.img.xz`) are links to them, and a build removes
the earlier versions' copies. The Ascent Lite's `Ascent_H_Sky_18_21_10.img`
keeps its name: the Flasher and Caddx's PC tool match it. A bundle's release
label is the same version.

`COMPRESS=0 ./build.sh` skips the `.xz` when you're iterating and only `dd`.

Each board uses a separate output directory:

| Build command | Output directory |
| --- | --- |
| `./build.sh` (or `./build.sh ascent-vrx-pro`) | `output/ascent-vrx-pro/` |
| `./build.sh air` | `output/ascent-lite/` |
| `./build.sh gt-pro` | `output/ascent-gt-pro/` |
| `./build.sh ascent-vrx` | `output/ascent-vrx/` |

Each contains its own `.config`, `build/`, `host/`, `target/` and `images/`.
Build outputs are Git-ignored. Run package and configuration commands against
that board's directory, for example `make -C output/ascent-vrx-pro menuconfig`, after
`./build.sh config`. Put local package overrides in that directory's `local.mk`.

Older checkouts used `buildroot/output/`, `output-air/` and `output-ar9311/`.
`output/ascent-gnd485/` was also used before the product-name rename, and
`output/vrxpro/` before the VRX Pro's board folder became `ascent-vrx-pro`.
Those folders are left untouched and remain ignored. Start a fresh build at the
new location; moving an existing Buildroot output can leave embedded absolute
paths pointing to the old directory. Copy any intentional `local.mk` overrides
separately. Release archives continue to be assembled under `out/`.

## 4. Flash and boot

See [INSTALL.md](INSTALL.md) for flashing, first boot, and recovery back to
stock. The easy way is balenaEtcher with `sdcard.img.xz`; from a Linux shell:

```sh
sudo dd if=output/ascent-vrx-pro/images/sdcard.img of=/dev/sdX bs=4M conv=fsync
# If the card is larger than the image, extend the backup GPT:
sudo sgdisk -e /dev/sdX
```

## How the image boots

The three-partition SD layout (a FAT fallback, the ext4 root, and a FIT boot
partition) and the loader/init sequence it needs are all handled by
`boot/mk-sd-image.sh`, using boot artifacts extracted from your own device.
You don't need to assemble any of it by hand — `./build.sh` does it.

## The air unit

fpvOS also builds firmware for the Caddx Ascent Lite and Lite+ air units
(Hi3516CV610), as an image the Caddx PC tool or the
[fpvOS Companion](https://gehee.github.io/fpvOS_companion/#flasher) flashes, and can always
reflash with Caddx's own update.

```sh
scripts/extract-ascent-vrx-pro-firmware.py      # also saves the stock Ascent_H_Sky_*.img to vendor/stock/air/
./build.sh air                 # -> output/ascent-lite/images/Ascent_H_Sky_18_21_10.img
./build.sh air kernel          # just the toolchain and the kernel
boot/ascent-kernel-check.py    # compare our kernel with the stock one
```

**The image** is the stock one with a new app volume (`/usrdata`): U-Boot, env,
kernel and rootfs stay byte-identical to stock. The app volume is the stock
one plus `fpv/air/`, holding kestrel-air, the CV2004, OS02K10 and PS5280 sensor drivers (they read their
tuning from the stock air app, which stays, and kestrel-air picks the one that
matches the camera),
ar_libre's driver and library, and the HiSilicon MPI libraries kestrel-air
links. A hook added to the stock
`fpv_run_cx482.sh`, after everything the PC tool needs, runs `air/start.sh`,
which starts kestrel-air where the stock script would start the stock air app.
`touch /usrdata/fpv/air/disable` on the unit gives the stock app from the next
boot.

The app volume also carries fpvOS's own versions of a few stock files: the
updater (`ar_fpvhs_upgrade`, stock's kept beside it as
`ar_fpvhs_upgrade.stock`), the USB serial gadget's name (`config_serial.sh`),
and the USB network (`config_ether.sh`, `disable_config_ether.sh` and
`usb_ip.sh`: CDC-NCM at 192.168.2.1 with a DHCP server, in place of stock's
RNDIS at 192.168.3.104).

**Lite or Lite+:** one stock image serves both, and so does ours. The stock
board script tells them apart by a voltage on the board (board type 482 is the
Lite, 472 the Lite+), and `air/start.sh` follows it: the Lite+ gets its own radio
chip firmware and config, as on stock, and kestrel-air is told the board type
(`KA_BOARD_TYPE`) for what its air app does differently (power offsets, the
high-power front end). Any other board type keeps the stock air app.

**Nexus X5:** board type 4722, new in stock 18.21.17 (its product name
`Ascent_Nexus_X5`, 1.8-2.0 V on that board pin), runs on the same image. The
18.21.10 base does not know it, so the build adds what 18.21.17 has for it:
the board script's voltage range, and its radio config,
`bb_config_sky_cx4722.json` (the Lite+'s chip firmware with both RF paths in
STBC and its own power table), which
[`nexus-x5-radio.py`](../br-external/board/ascent-lite/nexus-x5-radio.py)
makes from the Lite+'s config and checks against 18.21.17's SHA-256. kestrel-air
treats it as stock does (its project number 10): the Lite+'s four power
offsets and its front end set low, never switched to high power. Run on a Nexus
X5S (OS02K10 camera, 128 MiB SPI NAND) that came with 18.21.17, from an image built
on that version with `FPVOS_AIR_STOCK`: U-Boot, kernel and rootfs then stay the
unit's own. The radio runs Open8030, as on the Lites; stock's firmware, the
fallback, is then 18.21.17's (18.21.10's has not been run on a Nexus). The computer sees the
video side with the USB board's switch on VTX. [`boot/mkascentimg.py`](../boot/mkascentimg.py) packs it, and refuses an
app volume that would lose the PC tool's updater.

**SSH**: `air/start.sh` starts a statically linked dropbear on port 22, with
the login `root` / `root` by default. `FPVOS_AIR_ROOT_PASSWORD` sets another
password at build time, and an empty one (`FPVOS_AIR_ROOT_PASSWORD=
./build.sh air`) turns password login off. `FPVOS_AIR_SSH_KEYS` adds public
keys (`FPVOS_AIR_SSH_KEYS=~/.ssh/id_ed25519.pub ./build.sh air`); an image
built with keys carries them, so do not share it. The stock rootfs is not
changed: the password goes in a copy of `/etc/shadow` mounted over it at boot.
The unit speaks network once its USB link is switched from the Caddx serial
gadget to network, at 192.168.2.1, with a DHCP server for the computer. The
host key is made on the first boot, in the app volume.

**The stock base:** `./build.sh air` builds on exactly
`vendor/stock/air/Ascent_H_Sky_18_21_10.img` and checks its SHA-256 (the
radio driver, the SDK libraries and the run script are matched to it).
`FPVOS_AIR_STOCK=path/to/image` builds on another stock image on purpose, with
a warning.

**A release build:** `FPVOS_RELEASE=1 ./build.sh air` refuses personal SSH keys
(`FPVOS_AIR_SSH_KEYS`), `FPVOS_AIR_STOCK`, uncommitted changes, and a tree that
is not exactly on a tag, so the image's `air/VERSION` is the release's name.

The MPI libraries are proprietary and only exist prebuilt (the stock firmware
links them statically into its own app); `hi3516cv610-sdk` fetches them and
the three sensor drivers as one archive, pinned by commit and checked by hash.
They are the same SDK build as the stock kernel modules the image keeps.

**The kernel** in the image is the stock one, byte for byte. The build still
builds a kernel, kernel.org's 5.10.221 (the stock version) with
[`linux.defconfig`](../br-external/board/ascent-lite/linux.defconfig): it is
what `arlink.ko` is built against and where the toolchain's headers come from,
and nothing boots it. The config is HiSilicon's Hi3516CV610 SDK 1.0.2.0 one
(the SDK's `hi3516cv610_defconfig` plus
[`linux.fragment`](../br-external/board/ascent-lite/linux.fragment)) without
the options only HiSilicon's tree has, so `arlink.ko` gets the stock modules'
vermagic; built against either tree it is the same file, byte for byte. Two
limits: HiSilicon adds fields to `struct mmc_host` after `detect_change`, so a
driver that reads past them needs HiSilicon's tree, and so does a kernel of our
own to boot (its NAND, MMC and USB drivers; the device tree, decompiled from
the stock one, and `ascent-kernel-check.py` are for that).

## The Ascent GT Pro 4W

Bring-up, not a release. `./build.sh gt-pro` makes `output/ascent-gt-pro/images/bank/`:
`Ascent_G_Sky_17_5_16.img`, the update image for the Companion and Caddx's PC tool,
and its parts in `raw/`.

| Part | Partition | Contents |
| --- | --- | --- |
| `raw/kernel.bin` | `kernel0` or `kernel1`, 4 MB | the 18.21.10 kernel (5.10.221), byte for byte |
| `raw/rootfs.ubi` | `rootfs0` or `rootfs1`, 16 MB | fpvOS's own root filesystem |
| `raw/usrdata.ubi` | `usrdata0` or `usrdata1`, 32 MB | kestrel-air, the MPP modules, tuning and radio firmware |

One image for either bank. fpvOS goes on the bank stock is not on, as on the P1
Air, and stock's bank is never written: stock's updater writes the bank it was not
started from, and fpvOS's rewrites its own, from RAM (`usr/sbin/ram-root`), with
stock selected meanwhile, so a power cut starts stock. From fpvOS, `boot-stock
--yes` and a reboot go back to stock.

The build needs `vendor/stock/air/Ascent_H_Sky_18_21_10.img` (as for `air`) and
`vendor/stock/gt/Ascent_G_Sky_17_5_15.img`, from Caddx's public
Caddx-Ascent-Firmware-Release. USB comes up from the root filesystem alone, with
a root shell on its serial port, before the app volume and the apps. The radio
starts at every power-up with a battery, so fit the antennas first; `gtpro-app
disable` leaves it to `gtpro-app start`. After three starts in a row that lasted
less than 45 s one boot leaves it off. It sends at 25 mW until a receiver asks
for more, and at most 4 W, stock's top for this unit; a number in
`/usrdata/fpv/air/max_dbm` holds it lower (11 is 25 mW, 20 200 mW, 24 500 mW,
27 1 W, 30 2.5 W) from the next start, and is carried over an install.

Bridge mode (fpvOS_usb, board `ascent-gt-pro`; the Companion's Device mode, or
`fpvos-usb mode bridge`) puts the unit's AR8030 on USB next to the serial port,
for another device to use as its radio. It starts only from a radio that started
at this boot, so with a battery, and is kept across power cycles until `fpvos-usb
mode normal`. kestrel-air is stopped meanwhile, and with it its heat protection
and the `max_dbm` limit: the other device sets the power, up to 4 W. fpvos-usb's
heat guard takes over: it reads the SoC's sensor every 2 s, does not start
bridge mode at 90 C or more, and at 100 C goes back to normal mode by itself.
`fpvos-usb temperature` prints the reading; the other device can read it over
USB (fpvOS_usb `docs/protocol.md`). `usb-up serial` and `usb-up net` leave
bridge mode first. Not run on a unit yet.

An install erases the app volume, the pairing with it. The fpvOS Companion reads
the settings before an install and gives them back to the same unit
afterwards (`gtpro-settings`); another tool has to do the same.
`br-external/board/ascent-gt-pro/check-bank.py` checks the images offline.

## The DJI Goggles 3

Experimental, and not a release. The goggles keep DJI's Android system: what this
builds is a mod for [TinkerGlass](https://github.com/tinkerglass-org/tinkerglass),
which receives fpvOS video with the goggles' own radio. While a session runs, the mod
loads its programs into that radio's RAM; it writes no DJI firmware. It is for DJI
firmware 01.00.1600 (platform `zv902`) only.

```sh
./build.sh dji-goggles-3          # -> output/dji-goggles-3/images/fpvos-dji-goggles-3-<version>-g<commit>.zip
./build.sh dji-goggles-3 config   # only fetch the sources
./build.sh dji-goggles-3 publish  # push the last build to the mod's repository
```

There is no Buildroot in it, so the submodule and the vendor blobs are not needed.
It needs Docker and about 6 GB of disk, on x86-64 or arm64. On arm64 (an Apple Silicon Mac)
Docker emulates the Android compiler, which Google publishes for x86-64 only. With
Colima, the tree has to be in a folder it shares, your home by default.

**What it is made of**, all pinned in
[`scripts/tinkerglass-mod/pins.mk`](../scripts/tinkerglass-mod/pins.mk):

- kestrel-gnd, for the HUD, the menus, the pages and the AR games: the ones of the AR9311 receivers,
  built as a library (`KESTREL_HAL=goggles3`, `app/goggles.h`).
- fpvOS's copy of [bkleiner's mod](https://github.com/bkleiner/tinkerglass-mod-fpvos),
  for the Open8030 radio, the video, the session and the way back to DJI. One file,
  `service/fpvos_kestrel.c`, joins it to kestrel-gnd.
- TinkerGlass's packer, checker and mod SDK.

[`scripts/tinkerglass-mod.sh`](../scripts/tinkerglass-mod.sh) drives the UI through its
simulator on the build computer, packs the ZIP, runs the mod's host tests and
TinkerGlass's static check for the Goggles 3, and puts the ZIP in `images/` only if all of
them pass. Beside it are its SHA-256, a `.pins` file (what it was built from) and the
licences. Whoever passes a ZIP on has to offer its source too: the commits in `.pins`.

Each build is also committed to a local clone of the mod's repository
(`output/dji-goggles-3/builds`), on a branch of its own, `builds`. Only `publish`
pushes it, and only a build from the pinned sites.

To build a fork or a local checkout, set its site and pin (a commit, tag or branch;
only what is committed is built):

```sh
TINKERGLASS_MOD_SITE=~/src/fpvOS_tinkerglass_mod TINKERGLASS_MOD_PIN=my-branch ./build.sh dji-goggles-3
```

`KESTREL_GOGGLES_SITE`, `KESTREL_GOGGLES_PIN`, `TINKERGLASS_SITE` and `TINKERGLASS_PIN` do
the same for the other two.

**The mod transmits** on 5.8 GHz: the replies an air unit needs to send its video. The
build refuses a mod without the transmit power limits (`include/fpvos_tx_pwr.h`,
`service/fpvos_tx_cal.c`). They hold the power to a regional and a calibrated limit,
and cut it back for heat and duty cycle.

**The app has to be new enough.** TinkerGlass installs a ZIP only if the app's mod SDK
is the same major version as the ZIP's and not older (`sdk` in `.pins`).

What is checked is the build. Earlier builds have run on one pair of goggles, on the
bench. How to install it, what the risks are and what is open to work on:
[the mod's README and CONTRIBUTING](https://github.com/gehee/fpvOS_tinkerglass_mod).

## Troubleshooting

- **`vendor blobs missing`** — run `extract-ascent-vrx-pro-firmware.py` (step 2); it prints what
  it couldn't find.
- **Buildroot fails on first package** — confirm you cloned the exact pinned
  version from `br-external/BUILDROOT_VERSION`.
- **Boots to a black screen** — almost always the loader; confirm
  `output/ascent-vrx-pro/images/uboot-patched.bin` exists (the fpvos-bootchain
  package makes it from `vendor/stock/uboot.img`).

## AR9311 / Ascent Gnd485

The experimental `ascentvrx_defconfig` (`./build.sh ascent-vrx`) builds Linux 6.18 with decoder, HDMI,
SDIO radio and USB recovery/update support. See the [AR9311 board guide](AR9311.md)
for dependencies, building, RAM boot, NAND installation and known limitations.
Shared SoC support lives under `br-external/board/common/ar9311`; Gnd485 wiring,
display and NAND policy live under `br-external/board/ascent-vrx`.
