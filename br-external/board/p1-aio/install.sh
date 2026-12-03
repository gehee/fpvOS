#!/bin/sh
# fpvOS P1 AIO installer. Runs on the unit's stock 2.1.2 firmware, over SSH,
# from the unpacked bundle (README.txt):
#   sh install.sh check     every check, nothing written (the default)
#   sh install.sh bank1     stage 1: writes fpvOS to bank 1; stock still boots
#   sh install.sh select    stage 2: selects bank 1; the unit then boots fpvOS
#
# Stock runs from bank 0 and stays there untouched. Stage 1 writes kernel1,
# dtb1 and userapp1 and reads each back: the unit still boots stock, and fpvOS
# can be RAM-booted with its root on userapp1 to test what was written. Stage 2
# checks bank 1 again and writes the GPT's backup record (generation 2, bank 1
# active) in the flash's last 20 KiB, which stock leaves erased. Stock's own
# record 0 is never written. That backup record (gpt-tail.bin) carries the
# unit's own GUIDs: it is made from this unit's record 0 (the Flasher
# Companion reads it and makes the bundle for it; the build's bundle is for
# the reference unit), whose SHA-256 is gpt0.sha256. Any other record stops. Erasing the backup record ("sf erase 1ff0000
# 10000" in U-Boot: the flash's last 64 KiB, otherwise unused) brings stock
# back.
set -eu
export PATH=/sbin:/usr/sbin:/bin:/usr/bin
cd "$(dirname "$0")"
mode=${1:-check}
say() { echo "fpvOS: $*"; }
stage="Nothing was written."
die() { echo "fpvOS: STOP: $*" >&2; echo "fpvOS: $stage" >&2; exit 1; }

# Stock keeps its mtd-utils flash_erase in /etc, off every PATH (its own
# artosyn-upgrade.sh calls it there).
ERASE=/etc/flash_erase
TAIL=33533952          # 0x1ffb000: the flash's last five 4 KiB sectors
TAIL_BLOCKS=5
BLOCK=4096

case "$mode" in check|bank1|select) ;; *) die "usage: sh install.sh check|bank1|select" ;; esac

# --- checks: the unit is stock 2.1.2 on bank 0, as fpvOS expects ----------
say "checking the bundle"
sha256sum -c SHA256SUMS >/dev/null 2>&1 || die "bundle damaged: sha256sum -c SHA256SUMS fails"
say "checking the unit"
[ -r /usr/usrdata/sdk_version.json ] && grep -q '"2.1.2' /usr/usrdata/sdk_version.json ||
    die "not stock 2.1.2 (/usr/usrdata/sdk_version.json)"
cmp -s /proc/mtd proc-mtd.expected || die "flash layout differs from stock 2.1.2's (/proc/mtd)"
grep -q 'root=/dev/mtdblock16 ' /proc/cmdline || die "stock is not running from bank 0 (userapp0)"
gpt0=$(dd if=/dev/mtd4 bs=512 count=34 2>/dev/null | sha256sum | cut -d' ' -f1)
if [ "$gpt0" != "$(cat gpt0.sha256)" ]; then
    # What this unit's record is, for a bug report: its SHA-256, then its 34
    # sectors in hex (od folds runs of identical lines into "*").
    say "GPT record 0 SHA-256 $gpt0, this bundle's $(cat gpt0.sha256); this unit's record:"
    dd if=/dev/mtd4 bs=512 count=34 2>/dev/null > /tmp/fpvos-gpt0.bin
    { od -A x -t x1 /tmp/fpvos-gpt0.bin 2>/dev/null || hexdump -C /tmp/fpvos-gpt0.bin; } | sed 's/^/fpvOS: gpt0 /'
    rm -f /tmp/fpvos-gpt0.bin
    die "GPT record 0 is not the one this bundle was made for (the Flasher Companion makes the bundle for the unit plugged in)"
fi
# The backup record area (the flash's last 20 KiB): erased on stock. Or it
# holds fpvOS's own record in part, left by an erase or a write of it that was
# cut (going back to stock, or selecting): no record to the boot loader, so
# stock runs, and the install erases it first. Its own: nothing before the
# record but an install's 76-byte stamp, and every 256-byte page of the record
# either this bundle's or erased. Anything else is not fpvOS's: left alone.
ones() { tr '\000' '\377' < /dev/zero | head -c "$1" | md5sum | cut -d' ' -f1; }
sum() { md5sum | cut -d' ' -f1; }
dd if=/dev/mtd0 bs=$BLOCK skip=$((TAIL / BLOCK)) count=$TAIL_BLOCKS 2>/dev/null > tail.now
tail_is=erased
if [ "$(sum < tail.now)" != "$(ones $((TAIL_BLOCKS * BLOCK)))" ]; then
    tail_is=partial
    [ "$(dd if=tail.now bs=4 skip=19 count=877 2>/dev/null | sum)" = "$(ones 3508)" ] || tail_is=other
    page=14 blank=$(ones 256)
    while [ $page -lt 80 ] && [ $tail_is = partial ]; do
        have=$(dd if=tail.now bs=256 skip=$page count=1 2>/dev/null | sum)
        [ "$have" = "$blank" ] ||
            [ "$have" = "$(dd if=gpt-tail.bin bs=256 skip=$page count=1 2>/dev/null | sum)" ] || tail_is=other
        page=$((page + 1))
    done
fi
[ $tail_is != other ] || rm -f tail.now
[ $tail_is != other ] || die "the backup GPT area holds something that is not fpvOS's: another install, or not stock"
if [ $tail_is = partial ]; then
    if cmp -s gpt-tail.bin tail.now; then
        # whole, and stock still runs: worth knowing before it is erased
        say "  the backup GPT area holds fpvOS's whole boot record, yet stock is running: the boot loader did not take it. The install erases it"
    else
        say "  the backup GPT area holds part of fpvOS's boot record (an erase or a write of it was cut): the install erases it"
    fi
fi
rm -f tail.now

# image partition mtd-number size-limit
set -- kernel.img 13 3801088  betafpv-p1-aio.dtb 15 262144  rootfs.squashfs 17 8585216
images="$*"
while [ $# -gt 0 ]; do
    size=$(wc -c < "$1")
    [ "$size" -le "$3" ] || die "$1 is larger than its partition"
    [ $((size % BLOCK)) = 0 ] || die "$1 is not padded to 4 KiB"
    [ -w /dev/mtd$2 ] || die "/dev/mtd$2 is not writable"
    say "  $1: $size bytes for $(cat /sys/class/mtd/mtd$2/name)"
    shift 3
done
[ -x "$ERASE" ] || die "stock's erase tool is missing ($ERASE)"
[ "$mode" != check ] || { say "all checks pass; nothing written. Stage 1: sh install.sh bank1"; exit 0; }

# --- install: bank 1, read back, then the backup GPT record ----------------
write() { # file mtd offset-bytes
    n=$(( $(wc -c < "$1") / BLOCK ))
    "$ERASE" -q /dev/mtd$2 "$3" "$n" || die "erasing mtd$2 failed"
    dd if="$1" of=/dev/mtd$2 bs=$BLOCK conv=notrunc seek=$(( $3 / BLOCK )) 2>/dev/null || die "writing mtd$2 failed"
    sync
    [ "$(dd if=/dev/mtd$2 bs=$BLOCK skip=$(( $3 / BLOCK )) count="$n" 2>/dev/null | md5sum | cut -d' ' -f1)" = \
      "$(md5sum < "$1" | cut -d' ' -f1)" ] || die "mtd$2 reads back wrong"
}
stage="Stock still boots: bank 0 and GPT record 0 are untouched, and bank 1 is not selected."
if [ $tail_is = partial ]; then
    # The record's header is in the last sector: that one first.
    say "erasing what is left of fpvOS's boot record"
    "$ERASE" -q /dev/mtd0 $((TAIL + (TAIL_BLOCKS - 1) * BLOCK)) 1 || die "erasing the backup GPT area failed"
    "$ERASE" -q /dev/mtd0 $TAIL $((TAIL_BLOCKS - 1)) || die "erasing the backup GPT area failed"
    [ "$(dd if=/dev/mtd0 bs=$BLOCK skip=$((TAIL / BLOCK)) count=$TAIL_BLOCKS 2>/dev/null | sum)" = \
      "$(ones $((TAIL_BLOCKS * BLOCK)))" ] || die "the backup GPT area did not erase"
fi
if [ "$mode" = bank1 ]; then
    set -- $images
    while [ $# -gt 0 ]; do
        say "writing $1 to $(cat /sys/class/mtd/mtd$2/name)"
        write "$1" "$2" 0
        shift 3
    done
    say "bank 1 written and verified. Nothing selects it: the unit still boots stock."
    say "Test it from RAM (README.txt), then stage 2: sh install.sh select"
    exit 0
fi

# --- select: bank 1 must hold exactly this bundle ---------------------------
set -- $images
while [ $# -gt 0 ]; do
    n=$(( $(wc -c < "$1") / BLOCK ))
    [ "$(dd if=/dev/mtd$2 bs=$BLOCK count="$n" 2>/dev/null | md5sum | cut -d' ' -f1)" = \
      "$(md5sum < "$1" | cut -d' ' -f1)" ] || die "$(cat /sys/class/mtd/mtd$2/name) does not hold this bundle's $1: run stage 1 (bank1) first"
    shift 3
done
say "bank 1 holds this bundle; selecting it (GPT backup record, generation 2)"
stage="The backup GPT record may be half written: if the unit doesn't boot stock, erase it (README.txt)."
write gpt-tail.bin 0 $TAIL
say "selected. Power-cycle the AIO: it boots fpvOS (USB Ethernet 192.168.2.1, root/root)."
say "Stock stays on bank 0: README.txt has the way back."
