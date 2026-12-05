#!/bin/sh
# P1 ground units: the root runs from RAM on 256 MiB units, beside a 107 MiB
# decoder carve-out. exfatprogs has no per-tool options: the card is made
# with mkfs.exfat (DVR > Format SD Card, fpvos-format-dvr) and checked with
# fsck.exfat by hand; its other tools are left out.
set -eu
for tool in dump.exfat exfat2img exfatlabel tune.exfat; do
    rm -f "$TARGET_DIR/usr/sbin/$tool"
done
