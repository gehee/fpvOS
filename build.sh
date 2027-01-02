#!/bin/bash
# fpvOS end-to-end build: Buildroot rootfs (with kestrel) -> SD image.
#
#   ./build.sh              # full build (the VRX Pro goggle; any of these VRX Pro
#                           # commands may also be spelled ./build.sh ascent-vrx-pro ...)
#   ./build.sh config       # configure the VRX Pro build in ./output/ascent-vrx-pro
#   ./build.sh kestrel      # rebuild only kestrel into the buildroot sysroot
#   ./build.sh image        # just assemble the SD image (rootfs already built)
#   ./build.sh air [config|kernel]   # the Ascent Lite and Lite+ air units, into ./output/ascent-lite
#   ./build.sh gt-pro [config|all]  # Ascent GT Pro 4W air unit (bring-up), into ./output/ascent-gt-pro
#   ./build.sh ascent-vrx [config|kernel|all] # Ascent VRX, into ./output/ascent-vrx
#   ./build.sh ascent-f401 [config|kernel|all] # Ascent Goggles CX10, into ./output/ascent-f401
#   ./build.sh p1-goggle [config|kernel|all] # P1 goggles RAM bring-up
#   ./build.sh p1-gnd [config|kernel|all|recovery]  # BETAFPV P1 goggles, goggles Pro + VRX, one image (.fwu each, experimental); recovery = slim HID-upload kernel
#   ./build.sh draco [config|kernel|all|recovery] # HGLRC Draco experimental NAND image; recovery = slim HID-upload kernel
#   ./build.sh skyzone-steadydigital-flash [config|kernel|all|recovery] # Skyzone SteadyDigital flashable NAND image (.fwu); recovery = slim HID-upload kernel
#   ./build.sh p1-air [config|all] # P1 stock-runtime development bundle
#
#   ./build.sh p1-air-source [config|all|recovery] # experimental source kernel, RAM rootfs; recovery = slim HID-upload kernel
#   ./build.sh draco-air-source [config|all|recovery] # HGLRC Draco A2 Pro Air source kernel, RAM rootfs; recovery = slim HID-upload kernel
#   ./build.sh draco-lite-air-source [config|all|recovery] # HGLRC Draco Lite Air source kernel, RAM rootfs; recovery = slim HID-upload kernel
#   ./build.sh p1-aio [config|kernel|all] # BETAFPV P1 AIO (SPI NOR; bank-1 install bundle, untested on hardware)
#
# Prerequisites:
#   - the Buildroot submodule is checked out (git clone --recurse-submodules,
#     or: git submodule update --init)
#   - vendor blobs extracted: scripts/extract-ascent-vrx-pro-firmware.py
set -e

ROOT=$(cd "$(dirname "$0")" && pwd)
BR="$ROOT/buildroot"
EXT="$ROOT/br-external"

# The Buildroot submodule is pinned to the version in br-external/BUILDROOT_VERSION.
if [ ! -f "$BR/Makefile" ]; then
    echo "Buildroot submodule not checked out - fetching it now..." >&2
    git -C "$ROOT" submodule update --init --depth 1 buildroot
fi

need_vendor() {
    [ -f "$ROOT/vendor/rootfs/ar8030soc/daemon" ] &&
    [ -f "$ROOT/vendor/stock/uboot.img" ] && [ -f "$ROOT/vendor/stock/boot.img" ] || {
        echo "vendor blobs missing - run:" >&2
        echo "  scripts/extract-ascent-vrx-pro-firmware.py        (downloads the stock firmware)" >&2
        exit 1; }
}

# The AR9311 receivers' kestrel-gnd runtime (kestrel-native): the pinned one
# (br-external/package/kestrel-native/runtime.hash) in output/kestrel-runtime/,
# built with scripts/native-runtime.sh when it is not there yet - which needs
# Docker. A KESTREL_NATIVE_IMAGE of your own is used as it is.
need_native_runtime() {
    [ -z "${KESTREL_NATIVE_IMAGE:-}" ] || return 0
    local board=$1 image=$ROOT/output/kestrel-runtime/runtime-$1.squashfs pin
    pin=$(awk -v b="$board" '$1 == b { print $2 }' "$EXT/package/kestrel-native/runtime.hash")
    [ -f "$image" ] && [ "$(sha256sum "$image" | cut -d' ' -f1)" = "$pin" ] && return 0
    command -v docker > /dev/null || {
        echo "$image is not the pinned $board runtime ($pin), and building it needs Docker:" >&2
        echo "  scripts/native-runtime.sh $board        (on a host with Docker, in this tree)" >&2
        exit 1; }
    "$ROOT/scripts/native-runtime.sh" "$board"
}

# A board's configuration: its defconfig, then its prebuilt cross toolchain
# (scripts/toolchain.sh: downloaded, or built once and shared by the boards
# with the same toolchain) in place of the one it would build itself.
# PREBUILT_TOOLCHAIN=0 builds the board's own, as before.
board_defconfig() {  # OUTPUT DEFCONFIG
    make -C "$BR" BR2_EXTERNAL="$EXT" O="$1" "$2"
    "$ROOT/scripts/toolchain.sh" use "$1"
}

# Each board has an independent Buildroot configuration, toolchain and images.
ASCENT_VRX_PRO_OUT="$ROOT/output/ascent-vrx-pro"
AIR_OUT="$ROOT/output/ascent-lite"
GT_PRO_OUT="$ROOT/output/ascent-gt-pro"
ASCENT_VRX_OUT="$ROOT/output/ascent-vrx"
ASCENT_F401_OUT="$ROOT/output/ascent-f401"
P1_GOGGLE_OUT="$ROOT/output/p1-goggle"
P1_GND_OUT="$ROOT/output/p1-gnd"
STEADYDIGITAL_FLASH_OUT="$ROOT/output/skyzone-steadydigital-flash"
P1_AIR_OUT="$ROOT/output/p1-air"
P1_AIR_SOURCE_OUT="$ROOT/output/p1-air-source"
DRACO_AIR_SOURCE_OUT="$ROOT/output/draco-air-source"
DRACO_LITE_AIR_SOURCE_OUT="$ROOT/output/draco-lite-air-source"
P1_AIO_OUT="$ROOT/output/p1-aio"

# The VRX Pro is the default board; ascent-vrx-pro names it like the others.
[ "${1:-}" = ascent-vrx-pro ] && shift

case "${1:-all}" in
  draco)
    [ "${2:-all}" != all ] || need_native_runtime ascent
    case "${2:-all}" in
      config|kernel|all)
        board_defconfig "$ROOT/output/draco" draco_defconfig
        case "${2:-all}" in
          # A reconfigured kernel needs its out-of-tree modules rebuilt too, or
          # they are rejected at load (struct module layout differs).
          kernel) make -C "$ROOT/output/draco" linux-reconfigure
                  for p in $(make -s -C "$ROOT/output/draco" linux-show-rdepends); do
                      make -C "$ROOT/output/draco" "$p-rebuild"; done ;;
          all) make -C "$ROOT/output/draco" ;;
        esac ;;
      # The slim upload recovery kernel the HID loader boots
      # (images/kernel-recovery.img), from a copy of the build's kernel, with
      # the receivers' shared recovery fragment.
      recovery) "$EXT/board/common/ar9311/recovery-kernel.sh" "$ROOT/output/draco" draco Draco fpvos-draco-recovery ;;
      *) echo "usage: $0 draco [config|kernel|all|recovery]" >&2; exit 1 ;;
    esac ;;

  p1-goggle)
    case "${2:-all}" in
      config) board_defconfig "$P1_GOGGLE_OUT" p1goggle_defconfig ;;
      kernel) board_defconfig "$P1_GOGGLE_OUT" p1goggle_defconfig
              make -C "$P1_GOGGLE_OUT" linux-reconfigure ;;
      all)    need_native_runtime p1goggle
              board_defconfig "$P1_GOGGLE_OUT" p1goggle_defconfig
              make -C "$P1_GOGGLE_OUT" ;;
      *) echo "usage: $0 p1-goggle [config|kernel|all]" >&2; exit 1 ;;
    esac ;;
  p1-gnd)
    case "${2:-all}" in
      config) board_defconfig "$P1_GND_OUT" p1gnd_defconfig ;;
      kernel) board_defconfig "$P1_GND_OUT" p1gnd_defconfig
              make -C "$P1_GND_OUT" linux-reconfigure ;;
      all)    need_native_runtime p1goggle
              board_defconfig "$P1_GND_OUT" p1gnd_defconfig
              make -C "$P1_GND_OUT" ;;
      # The slim upload recovery kernel the HID loader boots
      # (images/kernel-recovery.img), from a copy of the build's kernel.
      recovery) "$EXT/board/p1-gnd/recovery-kernel.sh" "$P1_GND_OUT" ;;
      *) echo "usage: $0 p1-gnd [config|kernel|all|recovery]" >&2; exit 1 ;;
    esac ;;
  p1-air-source)
    case "${2:-all}" in
      config) board_defconfig "$P1_AIR_SOURCE_OUT" p1air_source_defconfig ;;
      all)    board_defconfig "$P1_AIR_SOURCE_OUT" p1air_source_defconfig
              make -C "$P1_AIR_SOURCE_OUT" ;;
      # The slim upload recovery kernel the HID loader boots
      # (images/kernel-recovery.img), from a copy of the source build's kernel.
      recovery) "$EXT/board/p1-air/recovery-kernel.sh" "$P1_AIR_SOURCE_OUT" ;;
      *) echo "usage: $0 p1-air-source [config|all|recovery]" >&2; exit 1 ;;
    esac ;;

  draco-air-source)
    # The draco_air_pro profile lives beside the board until it is upstreamed.
    export OPEN8030_PRIVATE_DIR="$EXT/board/draco-air/open8030-profile"
    case "${2:-all}" in
      config) make -C "$BR" BR2_EXTERNAL="$EXT" O="$DRACO_AIR_SOURCE_OUT" dracoair_source_defconfig ;;
      all)    make -C "$BR" BR2_EXTERNAL="$EXT" O="$DRACO_AIR_SOURCE_OUT" dracoair_source_defconfig
              make -C "$DRACO_AIR_SOURCE_OUT" ;;
      # The slim upload recovery kernel the HID loader boots
      # (images/kernel-recovery.img), from a copy of the source build's kernel.
      recovery) "$EXT/board/draco-air/recovery-kernel.sh" "$DRACO_AIR_SOURCE_OUT" ;;
      *) echo "usage: $0 draco-air-source [config|all|recovery]" >&2; exit 1 ;;
    esac ;;
  draco-lite-air-source)
    # The draco_lite_air profile lives beside the board until it is upstreamed.
    export OPEN8030_PRIVATE_DIR="$EXT/board/draco-lite-air/open8030-profile"
    case "${2:-all}" in
      config) make -C "$BR" BR2_EXTERNAL="$EXT" O="$DRACO_LITE_AIR_SOURCE_OUT" dracoliteair_source_defconfig ;;
      all)    make -C "$BR" BR2_EXTERNAL="$EXT" O="$DRACO_LITE_AIR_SOURCE_OUT" dracoliteair_source_defconfig
              make -C "$DRACO_LITE_AIR_SOURCE_OUT" ;;
      # The slim upload recovery kernel the HID loader boots
      # (images/kernel-recovery.img), from a copy of the source build's kernel.
      recovery) "$EXT/board/draco-lite-air/recovery-kernel.sh" "$DRACO_LITE_AIR_SOURCE_OUT" ;;
      *) echo "usage: $0 draco-lite-air-source [config|all|recovery]" >&2; exit 1 ;;
    esac ;;
  p1-aio)
    case "${2:-all}" in
      config) board_defconfig "$P1_AIO_OUT" p1aio_defconfig ;;
      kernel) board_defconfig "$P1_AIO_OUT" p1aio_defconfig
              make -C "$P1_AIO_OUT" linux-reconfigure ;;
      all)    board_defconfig "$P1_AIO_OUT" p1aio_defconfig
              make -C "$P1_AIO_OUT" ;;
      *) echo "usage: $0 p1-aio [config|kernel|all]" >&2; exit 1 ;;
    esac ;;
  p1-air)
    case "${2:-all}" in
      config) board_defconfig "$P1_AIR_OUT" p1air_defconfig ;;
      all)    board_defconfig "$P1_AIR_OUT" p1air_defconfig
              make -C "$P1_AIR_OUT" ;;
      *) echo "usage: $0 p1-air [config|all]" >&2; exit 1 ;;
    esac ;;
  skyzone-steadydigital-flash)
    # Flashable NAND image: the installed kernel.img (for either bank) + packaged .fwu.
    # `recovery` then builds the slim upload recovery kernel the flasher boots
    # through the HID loader (images/kernel-recovery.img) from a copy of it.
    case "${2:-all}" in
      config) board_defconfig "$STEADYDIGITAL_FLASH_OUT" skyzonesteadydigital_flash_defconfig ;;
      # A reconfigured kernel needs its out-of-tree modules rebuilt too, or they
      # are rejected at load (struct module layout differs): no GPIO, no display.
      kernel) board_defconfig "$STEADYDIGITAL_FLASH_OUT" skyzonesteadydigital_flash_defconfig
              make -C "$STEADYDIGITAL_FLASH_OUT" linux-reconfigure
              for p in $(make -s -C "$STEADYDIGITAL_FLASH_OUT" linux-show-rdepends); do
                  make -C "$STEADYDIGITAL_FLASH_OUT" "$p-rebuild"; done ;;
      all)    need_native_runtime ascent
              board_defconfig "$STEADYDIGITAL_FLASH_OUT" skyzonesteadydigital_flash_defconfig
              make -C "$STEADYDIGITAL_FLASH_OUT" ;;
      recovery) "$EXT/board/common/ar9311/recovery-kernel.sh" "$STEADYDIGITAL_FLASH_OUT" skyzone-steadydigital-flash SteadyDigital fpvos-steadydigital-recovery ;;
      *) echo "usage: $0 skyzone-steadydigital-flash [config|kernel|all|recovery]" >&2; exit 1 ;;
    esac ;;
  ascent-vrx)
    # Kernel, board DTB and initramfs for RAM boot through the existing U-Boot.
    case "${2:-all}" in
      config) board_defconfig "$ASCENT_VRX_OUT" ascentvrx_defconfig ;;
      kernel) board_defconfig "$ASCENT_VRX_OUT" ascentvrx_defconfig
              make -C "$ASCENT_VRX_OUT" linux-reconfigure ;;
      all)    need_native_runtime ascent
              board_defconfig "$ASCENT_VRX_OUT" ascentvrx_defconfig
              make -C "$ASCENT_VRX_OUT" ;;
      *) echo "usage: $0 ascent-vrx [config|kernel|all]" >&2; exit 1 ;;
    esac ;;
  ascent-f401)
    # Experimental, build only (board/ascent-f401/README.md): its updater does
    # not write flash yet. Same native runtime as the Ascent VRX.
    case "${2:-all}" in
      config) board_defconfig "$ASCENT_F401_OUT" ascentf401_defconfig ;;
      kernel) board_defconfig "$ASCENT_F401_OUT" ascentf401_defconfig
              make -C "$ASCENT_F401_OUT" linux-reconfigure ;;
      all)    need_native_runtime ascent
              board_defconfig "$ASCENT_F401_OUT" ascentf401_defconfig
              make -C "$ASCENT_F401_OUT" ;;
      *) echo "usage: $0 ascent-f401 [config|kernel|all]" >&2; exit 1 ;;
    esac ;;
  air)
    case "${2:-all}" in
      config) board_defconfig "$AIR_OUT" ascentlite_defconfig ;;
      # reconfigure, so a change to the config fragment is picked up
      kernel) board_defconfig "$AIR_OUT" ascentlite_defconfig
              make -C "$AIR_OUT" linux-reconfigure ;;
      all)    board_defconfig "$AIR_OUT" ascentlite_defconfig
              make -C "$AIR_OUT" ;;
      *) echo "usage: $0 air [config|kernel|all]" >&2; exit 1 ;;
    esac ;;
  gt-pro)
    # The Ascent GT Pro 4W air unit: kernel, root filesystem and app volume,
    # in output/ascent-gt-pro/images/bank
    case "${2:-all}" in
      config) board_defconfig "$GT_PRO_OUT" ascentgtpro_defconfig ;;
      all)    board_defconfig "$GT_PRO_OUT" ascentgtpro_defconfig
              make -C "$GT_PRO_OUT" ;;
      *) echo "usage: $0 gt-pro [config|all]" >&2; exit 1 ;;
    esac ;;
  config)
    board_defconfig "$ASCENT_VRX_PRO_OUT" ascentvrxpro_defconfig ;;
  kestrel)
    make -C "$BR" BR2_EXTERNAL="$EXT" O="$ASCENT_VRX_PRO_OUT" kestrel-rebuild ;;
  # The boot chain is rebuilt right before every card: Buildroot rebuilds a
  # changed kernel without it, and the card would boot the old kernel with the
  # new modules (mk-sd-image.sh refuses such a pair).
  image)
    need_vendor
    make -C "$ASCENT_VRX_PRO_OUT" fpvos-bootchain-rebuild
    "$ROOT/boot/mk-sd-image.sh" ;;
  all)
    need_vendor
    board_defconfig "$ASCENT_VRX_PRO_OUT" ascentvrxpro_defconfig
    make -C "$BR" BR2_EXTERNAL="$EXT" O="$ASCENT_VRX_PRO_OUT"
    make -C "$ASCENT_VRX_PRO_OUT" fpvos-bootchain-rebuild
    "$ROOT/boot/mk-sd-image.sh" ;;
  *) echo "usage: $0 {[ascent-vrx-pro] {all|config|kestrel|image}|air [config|kernel|all]|gt-pro [config|all]|ascent-vrx [config|kernel|all]|ascent-f401 [config|kernel|all]|p1-goggle [config|kernel|all]|p1-gnd [config|kernel|all|recovery]|p1-air [config|all]|p1-air-source [config|all|recovery]|p1-aio [config|kernel|all]}" >&2; exit 1 ;;
esac
