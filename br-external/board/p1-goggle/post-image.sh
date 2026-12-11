#!/bin/sh
set -eu
boot="$BR2_EXTERNAL_FPVOS_PATH/../boot"
"$HOST_DIR/bin/aarch64-buildroot-linux-musl-gcc" -c "$boot/p1-bootguard.S" -o "$BINARIES_DIR/p1-bootguard.o"
"$HOST_DIR/bin/aarch64-buildroot-linux-musl-objcopy" -O binary -j .text "$BINARIES_DIR/p1-bootguard.o" "$BINARIES_DIR/p1-bootguard.bin"
python3 "$boot/p1-bootguard.py" "$BINARIES_DIR/Image" "$BINARIES_DIR/p1-bootguard.bin" "$BINARIES_DIR/Image.guarded"
"$HOST_DIR/bin/lz4" -9 -B7 -BI -f "$BINARIES_DIR/Image.guarded" "$BINARIES_DIR/Image.guarded.lz4"
"$HOST_DIR/bin/mkimage" -A arm64 -O linux -T kernel -C lz4 -a 0x20200000 -e 0x20200000 \
    -n 'fpvOS P1 goggles recovery' -d "$BINARIES_DIR/Image.guarded.lz4" "$BINARIES_DIR/uImage"
python3 "$boot/mkar9311img.py" "$BINARIES_DIR/uImage" "$BINARIES_DIR/kernel.img"
[ "$(stat -c %s "$BINARIES_DIR/kernel.img")" -le 6291456 ]
# Its label and its file name carry the fpvOS version (scripts/fpvos-version).
version=$(cat "$TARGET_DIR/etc/fpvos-version")
python3 "$BR2_EXTERNAL_FPVOS_PATH/../tools/fpvos-update/package.py" --board p1-goggle --release "$version" \
    "$BINARIES_DIR" "$BINARIES_DIR/fpvos-p1-goggle.fwu" --replace
"$boot/versioned-name.sh" "$BINARIES_DIR/fpvos-p1-goggle.fwu" "$version"
# The bridge: the same kernel and DTB with the root as the RAM cpio, the only
# format the recovery of a unit installed before the root moved to flash
# takes. That recovery installs it; the new kernel's recovery then finds no
# install record, stays in the update service, and installs the bundle above.
python3 "$BR2_EXTERNAL_FPVOS_PATH/../tools/fpvos-update/package.py" --board p1-goggle --release "$version" \
    --root-name rootfs.cpio.gz "$BINARIES_DIR" "$BINARIES_DIR/fpvos-p1-goggle-bridge.fwu" --replace
"$boot/versioned-name.sh" "$BINARIES_DIR/fpvos-p1-goggle-bridge.fwu" "$version"
