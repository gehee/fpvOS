#!/bin/sh
# The bank 1 images of the Ascent GT Pro, in images/bank1/ (see mkbank1.py). The
# stock images they take parts from:
#   vendor/stock/air/Ascent_H_Sky_18_21_10.img  the Lite's, as for ./build.sh air
#   vendor/stock/gt/Ascent_G_Sky_17_5_15.img    the GT's, from Caddx's public
#                                               Caddx-Ascent-Firmware-Release V17.5.15
# FPVOS_GT_UNIT=DIR adds one unit's own factory files, for that unit's image only.
set -eu
BOARD=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$BOARD/../../.." && pwd)
LITE=$ROOT/vendor/stock/air/Ascent_H_Sky_18_21_10.img
GT=$ROOT/vendor/stock/gt/Ascent_G_Sky_17_5_15.img
for f in "$LITE" "$GT"; do
	[ -f "$f" ] || { echo "post-image (gt-pro): no $f" >&2; exit 1; }
done
rm -rf "$BINARIES_DIR/bank1"
python3 "$BOARD/mkbank1.py" --rootfs-tar "$BINARIES_DIR/rootfs.tar" \
	--lite "$LITE" --gt "$GT" ${FPVOS_GT_UNIT:+--unit "$FPVOS_GT_UNIT"} -o "$BINARIES_DIR/bank1"
