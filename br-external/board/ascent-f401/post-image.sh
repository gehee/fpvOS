#!/bin/sh
# F401 post-image: mirrors ascent-vrx/post-image.sh, retargeted at
# board ascent-f401. The .fwu it packs is a host-side artifact of an
# experimental target; see README.md before flashing anything.
set -eu

board_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_dir=$(CDPATH= cd -- "$board_dir/../../.." && pwd)
images=$1

# Independent 4 MiB LZ4 blocks match the vendor U-Boot decompressor.
"$HOST_DIR/bin/lz4" -f -q -9 -B7 -BI "$images/Image" "$images/Image.lz4"
"$HOST_DIR/bin/mkimage" -A arm64 -O linux -T kernel -C lz4 \
    -a 0x20200000 -e 0x20200000 -n 'fpvOS AR9311' \
    -d "$images/Image.lz4" "$images/kernel.uImage"
python3 "$repo_dir/boot/mkar9311img.py" \
    "$images/kernel.uImage" "$images/kernel.img"

# Development bundle uses vendor USB framing, without release/signature policy.
# Its label and its file name carry the fpvOS version (scripts/fpvos-version).
version=$(cat "$TARGET_DIR/etc/fpvos-version")
python3 "$repo_dir/tools/fpvos-update/package.py" --release "$version" \
    --board ascent-f401 "$images" "$images/fpvos-ascent-f401.fwu" --replace
"$repo_dir/boot/versioned-name.sh" "$images/fpvos-ascent-f401.fwu" "$version"
