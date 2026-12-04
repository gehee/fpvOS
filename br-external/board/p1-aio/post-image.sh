#!/bin/sh
# P1 AIO: the kernel (OTRA/uImage, LZ4) for kernel1, the device tree for dtb1,
# the root as an XZ squashfs for userapp1, each refused unless it fits its NOR
# partition; the GPT backup record that selects bank 1; and the install
# bundle that writes them from stock (fpvos-p1-aio-install.tar, README.txt in
# it). The XZ cpio is the same root as a RAM boot's initrd.
set -eu
board="$BR2_EXTERNAL_FPVOS_PATH/board/p1-aio"
boot="$BR2_EXTERNAL_FPVOS_PATH/../boot"
"$HOST_DIR/bin/aarch64-buildroot-linux-musl-gcc" -c "$boot/p1-bootguard.S" -o "$BINARIES_DIR/p1-bootguard.o"
"$HOST_DIR/bin/aarch64-buildroot-linux-musl-objcopy" -O binary -j .text "$BINARIES_DIR/p1-bootguard.o" "$BINARIES_DIR/p1-bootguard.bin"
python3 "$boot/p1-bootguard.py" "$BINARIES_DIR/Image" "$BINARIES_DIR/p1-bootguard.bin" "$BINARIES_DIR/Image.guarded"
"$HOST_DIR/bin/lz4" -9 -B7 -BI -f "$BINARIES_DIR/Image.guarded" "$BINARIES_DIR/Image.guarded.lz4"
"$HOST_DIR/bin/mkimage" -A arm64 -O linux -T kernel -C lz4 -a 0x20200000 -e 0x20200000 \
    -n 'fpvOS P1 AIO' -d "$BINARIES_DIR/Image.guarded.lz4" "$BINARIES_DIR/uImage"
python3 "$boot/mkar9311img.py" "$BINARIES_DIR/uImage" "$BINARIES_DIR/kernel.img"

# The NOR partitions (board/p1-aio/dts/betafpv-p1-aio.dts), in bytes.
kernel_part=$((0x3a0000))    # kernel0, kernel1
dtb_part=$((0x40000))        # dtb0, dtb1
userapp_part=$((0x830000))   # userapp0, userapp1

over=0
fits() { # name file partition-bytes
    size=$(stat -c %s "$2")
    if [ "$size" -le "$3" ]; then
        echo "p1-aio: $1 $(basename "$2"): $size of $3 bytes, $(( $3 - size )) free"
    else
        echo "p1-aio: $1 $(basename "$2"): $size bytes, $(( size - $3 )) OVER its $3-byte partition" >&2
        over=1
    fi
}
fits kernel "$BINARIES_DIR/kernel.img" "$kernel_part"
fits dtb "$BINARIES_DIR/betafpv-p1-aio.dtb" "$dtb_part"
fits userapp "$BINARIES_DIR/rootfs.squashfs" "$userapp_part"
[ "$over" = 0 ] || { echo "p1-aio: an image does not fit the NOR" >&2; exit 1; }
# On a unit whose stock runs from bank 1, fpvOS goes to bank 0, and nothing
# of fpvOS's is written at or above 16 MiB there (nor.c): the root must end
# below it in userapp0 (0xb80000), 4.5 MiB at most, or such a unit refuses
# every install and update of this image.
userapp0_below=$((0x1000000 - 0xb80000))
root=$(stat -c %s "$BINARIES_DIR/rootfs.squashfs")
if [ "$(( (root + 4095) / 4096 * 4096 ))" -gt "$userapp0_below" ]; then
    echo "p1-aio: rootfs.squashfs: $root bytes, over the $userapp0_below a unit with stock on bank 1 takes in userapp0 below 16 MiB" >&2
    exit 1
fi
echo "p1-aio: rootfs.squashfs fits userapp0 below 16 MiB: $(( userapp0_below - root )) bytes to spare"

# The install bundle. Images are padded with 0xff (erased NOR) to whole 4 KiB
# erase sectors, which the installer erases, writes and reads back.
out="$BINARIES_DIR/fpvos-p1-aio-install"
rm -rf "$out" "$out.tar"
mkdir -p "$out"
pad() { # in out
    size=$(stat -c %s "$1")
    cp "$1" "$2"
    head -c $(( (4096 - size % 4096) % 4096 )) /dev/zero | tr '\000' '\377' >> "$2"
}
pad "$BINARIES_DIR/kernel.img" "$out/kernel.img"
pad "$BINARIES_DIR/betafpv-p1-aio.dtb" "$out/betafpv-p1-aio.dtb"
pad "$BINARIES_DIR/rootfs.squashfs" "$out/rootfs.squashfs"
# The backup GPT record and the record 0 it is for: the reference unit's
# (the Flasher Companion makes both for the unit it installs on).
python3 "$board/mkgptbank.py" "$board/stock-2.1.2-gpt-primary.bin" "$out/gpt-tail.bin"
echo "$(sha256sum < "$board/stock-2.1.2-gpt-primary.bin" | cut -d' ' -f1)" > "$out/gpt0.sha256"
cp "$board/install.sh" "$board/install-README.txt" "$board/proc-mtd.expected" "$out/"
mv "$out/install-README.txt" "$out/README.txt"
(cd "$out" && sha256sum kernel.img betafpv-p1-aio.dtb rootfs.squashfs gpt-tail.bin gpt0.sha256 install.sh proc-mtd.expected > SHA256SUMS)
# Plain ustar, owned by root, no host metadata: stock's busybox 1.25 tar unpacks it.
tar --format=ustar --owner=0 --group=0 --numeric-owner --mtime=@0 --sort=name \
    -C "$BINARIES_DIR" -cf "$out.tar" fpvos-p1-aio-install
echo "p1-aio: install bundle $(basename "$out").tar, $(stat -c %s "$out.tar") bytes"

# The fpvOS web flasher's bundle, for a unit already on fpvOS: its updater
# (backends/p1-aio) checks it, writes bank 1 and selects it. Its label and its
# file name carry the fpvOS version, as the P1 Air's.
version=$(cat "$TARGET_DIR/etc/fpvos-version" 2>/dev/null || echo development)
python3 "$BR2_EXTERNAL_FPVOS_PATH/../tools/fpvos-update/package.py" --board p1-aio --release "$version" \
    "$BINARIES_DIR" "$BINARIES_DIR/fpvos-p1-aio.fwu" --replace
"$boot/versioned-name.sh" "$BINARIES_DIR/fpvos-p1-aio.fwu" "$version"
echo "p1-aio: update bundle fpvos-p1-aio.fwu ($version), $(stat -c %s "$BINARIES_DIR/fpvos-p1-aio.fwu") bytes"
