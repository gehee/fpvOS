#!/bin/sh
# Package the installed kernel with embedded recovery and the NAND root.
# The updater writes and verifies these components before selecting the bank.
set -eu

board_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_dir=$(CDPATH= cd -- "$board_dir/../../.." && pwd)
images=$1

# Refuse a headless recovery configuration as the installed display kernel.
kconfig="$BUILD_DIR/linux-custom/.config"
for sym in CONFIG_DRM CONFIG_DRM_ARTOSYN CONFIG_DRM_LONTIUM_LT9611 CONFIG_DRM_DISPLAY_CONNECTOR CONFIG_MFD_SYSCON CONFIG_RESET_CONTROLLER; do
    grep -qx "$sym=y" "$kconfig" || {
        echo "installed kernel lacks $sym=y ($kconfig): refusing to package the .fwu;" \
             "reconfigure with ./build.sh draco kernel" >&2
        exit 1; }
done
# Modules must have been rebuilt against this kernel configuration.
stale=$(find "$TARGET_DIR/lib/modules" -name '*.ko' ! -newer "$BUILD_DIR/linux-custom/vmlinux" 2>/dev/null)
[ -z "$stale" ] || {
    echo "kernel modules older than the kernel, refusing to package the .fwu:" $stale >&2
    echo "rebuild them with ./build.sh draco kernel" >&2
    exit 1; }

# Independent 4 MiB LZ4 blocks match the vendor U-Boot decompressor.
"$HOST_DIR/bin/lz4" -f -q -9 -B7 -BI "$images/Image" "$images/Image.lz4"
"$HOST_DIR/bin/mkimage" -A arm64 -O linux -T kernel -C lz4 \
    -a 0x20200000 -e 0x20200000 -n 'fpvOS Draco recovery' \
    -d "$images/Image.lz4" "$images/kernel.uImage"
python3 "$repo_dir/boot/mkar9311img.py" "$images/kernel.uImage" "$images/kernel.img"
# kernel.img must fit the GPT kernel1 partition (0x600000).
[ "$(stat -c %s "$images/kernel.img")" -le 6291456 ]

# Its label and its file name carry the fpvOS version (scripts/fpvos-version).
version=$(cat "$TARGET_DIR/etc/fpvos-version")
python3 "$repo_dir/tools/fpvos-update/package.py" --board draco --release "$version" \
    "$images" "$images/fpvos-draco.fwu" --replace
"$repo_dir/boot/versioned-name.sh" "$images/fpvos-draco.fwu" "$version"
