#!/bin/sh
# The slim upload recovery kernel: images/kernel-recovery.img, the kernel a
# stock unit boots from RAM through the Artosyn HID loader (the browser-prepare
# step). Built from a copy of the build's kernel tree with
# linux-receiver-recovery.fragment (beside this script) merged in, so the installed kernel (kernel.img, in
# the .fwu) keeps the full driver set and is never touched. Same embedded
# fpvOS recovery initramfs as the installed kernel.
#   ./build.sh <board> recovery   (after a <board> build)
# Shared by the AR9311 NAND boards; build.sh calls it with
#   <output dir> <build target> <display name> <recovery name prefix>
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/../../../.." && pwd)
out=$1
fragment=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/linux-receiver-recovery.fragment
src="$out/build/linux-custom"
rec="$out/build/linux-recovery"
images="$out/images"
host="$out/host"

[ -f "$src/.config" ] && [ -f "$images/kernel.img" ] || {
    echo "build the image first: ./build.sh $2" >&2
    exit 1; }

gcc=$(ls "$host/bin/"*-linux-*-gcc | head -1)
cross=${gcc%gcc}
export PATH="$host/bin:$PATH"

# Mirror the full tree (objects too, so only what the fragment changes rebuilds).
rsync -a --delete "$src/" "$rec/"
cd "$rec"
./scripts/kconfig/merge_config.sh -m -O . .config "$fragment" >/dev/null
make ARCH=arm64 CROSS_COMPILE="$cross" olddefconfig >/dev/null
# Every fragment line must have taken, or this is not the kernel it claims. A
# disabled symbol may drop out of .config entirely (its dependency is off too),
# so for those check only that it is not enabled.
grep -E '^(# )?CONFIG_' "$fragment" | while read -r line; do
    case $line in
        "# CONFIG_"*) sym=${line#\# }; sym=${sym%% *}
                      ! grep -qE "^$sym=[ym]" .config ;;
        *)            grep -qxF "$line" .config ;;
    esac || { echo "recovery fragment not applied: $line" >&2; exit 1; }
done
make ARCH=arm64 CROSS_COMPILE="$cross" -j"$(nproc)" Image

# Wrapped exactly as post-image.sh wraps the installed kernel.
lz4 -f -q -9 -B7 -BI arch/arm64/boot/Image "$images/Image-recovery.lz4"
mkimage -A arm64 -O linux -T kernel -C lz4 -a 0x20200000 -e 0x20200000 \
    -n "fpvOS $3 recovery" \
    -d "$images/Image-recovery.lz4" "$images/kernel-recovery.uImage" >/dev/null
python3 "$repo_dir/boot/mkar9311img.py" "$images/kernel-recovery.uImage" "$images/kernel-recovery.img"
[ "$(stat -L -c %s "$images/kernel-recovery.img")" -le 6291456 ]
echo "kernel-recovery.img: $(stat -L -c %s "$images/kernel-recovery.img") bytes, sha256 $(sha256sum "$images/kernel-recovery.img" | cut -d' ' -f1)"
# Its release name carries the fpvOS version of the build it comes from.
"$repo_dir/boot/versioned-name.sh" "$images/kernel-recovery.img" "$(cat "$out/target/etc/fpvos-version")" "$4"
