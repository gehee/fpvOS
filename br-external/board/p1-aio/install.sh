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
#
# A unit can run stock the other way round: from bank 1, selected by the
# backup record, with record 0 erased (a tester's, 2026-12-04). fpvOS then
# takes bank 0, the bank stock is not on: stage 1 writes kernel0, dtb0 and
# userapp0, and stage 2 writes record 0 (gpt-head.bin: generation 2, bank 0
# active, made from that unit's backup record, whose SHA-256 is gpt1.sha256)
# to the gpt partition, which stock leaves erased there. Stock's bank 1 and
# its backup record are never written, and erasing the gpt partition's first
# 20 KiB ("sf erase 90000 5000" in U-Boot) brings stock back. The kernel's
# command line says which way round a unit is (its root), and the bundle must
# be the one made for it.
#
# Stock's own updater writes the record of the bank it moves stock to in
# another form (a 32 MiB disk's LBAs, flags and leftover bytes in each entry)
# and erases the other: a unit it updated twice runs stock from bank 0 by a
# record 0 in that form (a tester's, 2026-12-05). fpvOS takes bank 1 there as
# on the factory's record 0, and its backup record is in that form too
# (mkgptbank.py makes it); going back to stock is the same.
#
# And a unit can run stock from bank 1 by a backup record in the factory's form
# (a tester's, 2026-12-22): fpvOS takes bank 0 there as on the other bank-1
# units, by a record 0 in the factory's form.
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
# Stock 2.1.2's GPT record 0 without its GUIDs and CRCs (layout(), below), and
# what a backup record's header says of its place: generation 2, the LBAs.
STOCK_LAYOUT_MD5=86ccae44954422fa10af1faf2a108239
TAIL_PLACE_MD5=618d5de90048f79842e7285f3b8b6efb
# The same for a record 0 stock's updater wrote: without its GUIDs, its CRCs
# and each entry's last 4 bytes (layoutu(), below); the backup record's place.
STOCKU_LAYOUT_MD5=1c964d052438977c506250c9f113b2ba
TAILU_PLACE_MD5=9ee6bbc4dde2c691c47112752dd51f61
# The same for a unit on bank 1: its backup record without its GUIDs, its CRCs
# and each entry's last 4 bytes (layout1(), below); what a record 0's header
# says of its place (generation 2, LBA 1, the backup's LBA, the entries at
# LBA 2); and its protective MBR.
STOCK1_LAYOUT_MD5=115b44526d95bfd4043fb99acc9d885c
HEAD_PLACE_MD5=bc76a0cce80eccc30651b8817b60ba27
HEAD_MBR_MD5=0848e3ebe7979a6b8577bff1eaaeff0c
# The same for a bank-1 unit whose backup record is in the factory's form
# (without its GUIDs and CRCs only).
STOCK1F_LAYOUT_MD5=bf6272da36c64f629ab0c71b89081d90
HEADF_PLACE_MD5=686c48ae07b2e2fcd58220a56e07b3db
HEADF_MBR_MD5=fe571696b8e39e17e73a5b31bb0d48d6
TAIL=33533952          # 0x1ffb000: the flash's last five 4 KiB sectors
TAIL_BLOCKS=5
BLOCK=4096

case "$mode" in check|bank1|select) ;; *) die "usage: sh install.sh check|bank1|select" ;; esac

# --- checks: the unit is stock 2.1.2, on a bank and by a record fpvOS knows --
say "checking the bundle"
sha256sum -c SHA256SUMS >/dev/null 2>&1 || die "bundle damaged: sha256sum -c SHA256SUMS fails"
say "checking the unit"
[ -r /usr/usrdata/sdk_version.json ] && grep -q '"2.1.2' /usr/usrdata/sdk_version.json ||
    die "not stock 2.1.2 (/usr/usrdata/sdk_version.json)"
cmp -s /proc/mtd proc-mtd.expected || die "flash layout differs from stock 2.1.2's (/proc/mtd)"
# The bank stock runs from. fpvOS gets the other one, and its boot record the
# place stock's is not in.
if grep -q 'root=/dev/mtdblock16 ' /proc/cmdline; then
    stock=0
    [ -r gpt-tail.bin ] && [ -r gpt0.sha256 ] ||
        die "stock runs from bank 0 here, and this bundle is for a unit on bank 1 (the Flasher Companion makes the bundle for the unit plugged in)"
elif grep -q 'root=/dev/mtdblock17 ' /proc/cmdline; then
    stock=1
    [ -r gpt-head.bin ] && [ -r gpt1.sha256 ] ||
        die "stock runs from bank 1 here, and this bundle is for a unit on bank 0 (the Flasher Companion makes the bundle for the unit plugged in)"
else
    die "stock is not running from bank 0 or bank 1 (userapp0, userapp1)"
fi
own=$((1 - stock))
# GPT record 0 and the backup record made for it, checked here on the unit as
# well as where the bundle was made (mkgptbank.py's checks, in stock's shell).
sum() { md5sum | cut -d' ' -f1; }
hex() { od -A n -t x1 | tr -d ' \n'; }
crc() { gzip -c | tail -c 8 | head -c 4 | hex; }      # a CRC-32, from gzip's trailer
piece() { dd if="$1" bs=4 skip=$(($2 / 4)) count=$(($3 / 4)) 2>/dev/null; }   # file offset length
header_crc() { { piece "$1" "$2" 16; head -c 4 /dev/zero; piece "$1" $(($2 + 20)) 72; } | crc; }
whole() { # file header-offset entries-offset: both of a record's CRCs hold
    [ "$(header_crc "$1" "$2")" = "$(piece "$1" $(($2 + 16)) 4 | hex)" ] &&
        [ "$(piece "$1" "$3" 16384 | crc)" = "$(piece "$1" $(($2 + 88)) 4 | hex)" ]
}
layout() { # record 0 without what differs between units: its GUIDs and CRCs
    piece "$1" 0 528; piece "$1" 532 36; piece "$1" 584 16; piece "$1" 604 420
    i=0
    while [ $i -lt 13 ]; do
        piece "$1" $((1024 + i * 128)) 16; piece "$1" $((1056 + i * 128)) 96
        i=$((i + 1))
    done
    piece "$1" 2688 14720
}
layoutu() { # a record 0 stock's updater wrote: also without each entry's last 4 bytes
    piece "$1" 0 528; piece "$1" 532 36; piece "$1" 584 16; piece "$1" 604 420
    i=0
    while [ $i -lt 13 ]; do
        piece "$1" $((1024 + i * 128)) 16; piece "$1" $((1056 + i * 128)) 92
        i=$((i + 1))
    done
    piece "$1" 2688 14720
}
ones() { tr '\000' '\377' < /dev/zero | head -c "$1" | md5sum | cut -d' ' -f1; }
if [ $stock = 0 ]; then
dd if=/dev/mtd4 bs=512 count=34 2>/dev/null > gpt0.now
gpt0=$(sha256sum < gpt0.now | cut -d' ' -f1)
# The factory's record 0, or the one stock's updater wrote; and where each
# puts the backup record.
form=none place=none
if [ "$(layout gpt0.now | sum)" = "$STOCK_LAYOUT_MD5" ]; then form=factory place=$TAIL_PLACE_MD5
elif [ "$(layoutu gpt0.now | sum)" = "$STOCKU_LAYOUT_MD5" ]; then form=updater place=$TAILU_PLACE_MD5
fi
if [ "$gpt0" != "$(cat gpt0.sha256)" ] || [ $form = none ] || ! whole gpt0.now 512 1024; then
    # What this unit's record is, for a bug report: its SHA-256, then its 34
    # sectors in hex (od folds runs of identical lines into "*").
    say "GPT record 0 SHA-256 $gpt0, this bundle's $(cat gpt0.sha256); this unit's record:"
    { od -A x -t x1 gpt0.now 2>/dev/null || hexdump -C gpt0.now; } | sed 's/^/fpvOS: gpt0 /'
    [ "$gpt0" = "$(cat gpt0.sha256)" ] ||
        { rm -f gpt0.now; die "GPT record 0 is not the one this bundle was made for (the Flasher Companion makes the bundle for the unit plugged in)"; }
    rm -f gpt0.now
    die "GPT record 0 is not stock 2.1.2's (its layout, or a CRC of it)"
fi
# The backup record (gpt-tail.bin: 0xe00 bytes of 0xff, the entries, the
# header) is this unit's record 0 with the bank moved and nothing else: the
# same entries but for bit 47 of kernel, dtb and userapp 0 and 1; the same
# header but for its place (generation 2, its own and the other's LBA, the
# entries' LBA) and CRCs, which hold.
piece gpt0.now 1024 16384 > gpt0.entries
piece gpt-tail.bin 3584 16384 > gpt1.entries
set -- $(cmp -l gpt0.entries gpt1.entries)
moved="$*"
same_header() { piece "$1" "$2" 16; piece "$1" $(($2 + 40)) 32; piece "$1" $(($2 + 80)) 8; piece "$1" $(($2 + 92)) 420; }
[ "$(wc -c < gpt-tail.bin)" = 20480 ] && [ "$(piece gpt-tail.bin 0 3584 | sum)" = "$(tr '\000' '\377' < /dev/zero | head -c 3584 | sum)" ] &&
    [ "$moved" = "950 200 0 1078 0 200 1206 200 0 1334 0 200 1462 200 0 1590 0 200" ] &&
    [ "$(same_header gpt0.now 512 | sum)" = "$(same_header gpt-tail.bin 19968 | sum)" ] &&
    [ "$({ piece gpt-tail.bin 19988 20; piece gpt-tail.bin 20040 8; } | sum)" = "$place" ] &&
    whole gpt-tail.bin 19968 3584 ||
    { rm -f gpt0.now gpt0.entries gpt1.entries; die "the bundle's boot record (gpt-tail.bin) is not this unit's GPT record 0 with bank 1 selected"; }
rm -f gpt0.now gpt0.entries gpt1.entries
# The backup record area (the flash's last 20 KiB): erased on stock. Or it
# holds fpvOS's own record in part, left by an erase or a write of it that was
# cut (going back to stock, or selecting): no record to the boot loader, so
# stock runs, and the install erases it first. Its own: nothing before the
# record but an install's 76-byte stamp, and every 256-byte page of the record
# either this bundle's or erased. Anything else is not fpvOS's: left alone.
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
else
# --- stock on bank 1: its backup record, and the record 0 made for it -------
dd if=/dev/mtd0 bs=$BLOCK skip=$((TAIL / BLOCK)) count=$TAIL_BLOCKS 2>/dev/null > gpt1.now
gpt1=$(sha256sum < gpt1.now | cut -d' ' -f1)
layout1() { # the flash's last 20 KiB without what differs between units; $2: the
    # bytes checked after each entry's GUIDs: 92, or 96 with its last 4 too
    piece "$1" 0 3584
    i=0
    while [ $i -lt 13 ]; do
        piece "$1" $((3584 + i * 128)) 16; piece "$1" $((3616 + i * 128)) "$2"
        i=$((i + 1))
    done
    piece "$1" 5248 14720
    piece "$1" 19968 16; piece "$1" 19988 36; piece "$1" 20040 16; piece "$1" 20060 420
}
# As stock's updater writes it, or in the factory's form; and what the record
# 0 made from each says of its place.
form=none place=none mbr=none
if [ "$(layout1 gpt1.now 92 | sum)" = "$STOCK1_LAYOUT_MD5" ]; then form=updater place=$HEAD_PLACE_MD5 mbr=$HEAD_MBR_MD5
elif [ "$(layout1 gpt1.now 96 | sum)" = "$STOCK1F_LAYOUT_MD5" ]; then form=factory place=$HEADF_PLACE_MD5 mbr=$HEADF_MBR_MD5
fi
if [ "$gpt1" != "$(cat gpt1.sha256)" ] || [ $form = none ] || ! whole gpt1.now 19968 3584; then
    say "GPT record 1 SHA-256 $gpt1, this bundle's $(cat gpt1.sha256); the flash's last 20 KiB:"
    { od -A x -t x1 gpt1.now 2>/dev/null || hexdump -C gpt1.now; } | sed 's/^/fpvOS: gpt1 /'
    [ "$gpt1" = "$(cat gpt1.sha256)" ] ||
        { rm -f gpt1.now; die "GPT record 1 is not the one this bundle was made for (the Flasher Companion makes the bundle for the unit plugged in)"; }
    rm -f gpt1.now
    die "GPT record 1 is not a bank-1 stock 2.1.2 unit's (its layout, or a CRC of it)"
fi
# Record 0 (gpt-head.bin: a protective MBR, the header, the entries, then
# 0xff to 20 KiB) is this unit's backup record with the bank moved and nothing
# else: the same entries but for bit 47 of kernel, dtb and userapp 1 and 0;
# the same header but for its place and CRCs, which hold.
piece gpt1.now 3584 16384 > gpt1.entries
piece gpt-head.bin 1024 16384 > gpt0.entries
set -- $(cmp -l gpt1.entries gpt0.entries)
moved="$*"
same_header1() { piece "$1" "$2" 16; piece "$1" $(($2 + 40)) 32; piece "$1" $(($2 + 80)) 8; }
[ "$(wc -c < gpt-head.bin)" = 20480 ] && [ "$(piece gpt-head.bin 17408 3072 | sum)" = "$(ones 3072)" ] &&
    [ "$(piece gpt-head.bin 0 512 | sum)" = "$mbr" ] &&
    [ "$(piece gpt-head.bin 604 420 | sum)" = "$(head -c 420 /dev/zero | sum)" ] &&
    [ "$moved" = "950 0 200 1078 200 0 1206 0 200 1334 200 0 1462 0 200 1590 200 0" ] &&
    [ "$(same_header1 gpt1.now 19968 | sum)" = "$(same_header1 gpt-head.bin 512 | sum)" ] &&
    [ "$({ piece gpt-head.bin 532 20; piece gpt-head.bin 584 8; } | sum)" = "$place" ] &&
    whole gpt-head.bin 512 1024 ||
    { rm -f gpt1.now gpt0.entries gpt1.entries; die "the bundle's boot record (gpt-head.bin) is not this unit's GPT record 1 with bank 0 selected"; }
rm -f gpt1.now gpt0.entries gpt1.entries
# Where record 0 goes (the gpt partition's first 20 KiB): erased on such a
# unit. Or it holds fpvOS's own record in part, as above: every 256-byte page
# of the record either this bundle's or erased, and nothing after the record
# but an install's 76-byte stamp. Anything else is not fpvOS's: left alone.
dd if=/dev/mtd4 bs=$BLOCK count=$TAIL_BLOCKS 2>/dev/null > tail.now
tail_is=erased
if [ "$(sum < tail.now)" != "$(ones $((TAIL_BLOCKS * BLOCK)))" ]; then
    tail_is=partial
    [ "$(dd if=tail.now bs=4 skip=4371 count=749 2>/dev/null | sum)" = "$(ones 2996)" ] || tail_is=other
    page=0 blank=$(ones 256)
    while [ $page -lt 68 ] && [ $tail_is = partial ]; do
        have=$(dd if=tail.now bs=256 skip=$page count=1 2>/dev/null | sum)
        [ "$have" = "$blank" ] ||
            [ "$have" = "$(dd if=gpt-head.bin bs=256 skip=$page count=1 2>/dev/null | sum)" ] || tail_is=other
        page=$((page + 1))
    done
fi
[ $tail_is != other ] || rm -f tail.now
[ $tail_is != other ] || die "the gpt partition holds something that is not fpvOS's: another install, or not stock"
if [ $tail_is = partial ]; then
    if [ "$(dd if=tail.now bs=512 count=34 2>/dev/null | sum)" = "$(dd if=gpt-head.bin bs=512 count=34 2>/dev/null | sum)" ]; then
        say "  the gpt partition holds fpvOS's whole boot record, yet stock is running: the boot loader did not take it. The install erases it"
    else
        say "  the gpt partition holds part of fpvOS's boot record (an erase or a write of it was cut): the install erases it"
    fi
fi
rm -f tail.now
set -- kernel.img 12 3801088  betafpv-p1-aio.dtb 14 262144  rootfs.squashfs 16 8585216
fi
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

# --- install: fpvOS's bank, read back, then its GPT record -------------------
write() { # file mtd offset-bytes
    n=$(( $(wc -c < "$1") / BLOCK ))
    "$ERASE" -q /dev/mtd$2 "$3" "$n" || die "erasing mtd$2 failed"
    dd if="$1" of=/dev/mtd$2 bs=$BLOCK conv=notrunc seek=$(( $3 / BLOCK )) 2>/dev/null || die "writing mtd$2 failed"
    sync
    [ "$(dd if=/dev/mtd$2 bs=$BLOCK skip=$(( $3 / BLOCK )) count="$n" 2>/dev/null | md5sum | cut -d' ' -f1)" = \
      "$(md5sum < "$1" | cut -d' ' -f1)" ] || die "mtd$2 reads back wrong"
}
if [ $stock = 0 ]; then
    stage="Stock still boots: bank 0 and GPT record 0 are untouched, and bank 1 is not selected."
else
    stage="Stock still boots: bank 1 and the backup GPT record are untouched, and bank 0 is not selected."
fi
# The gpt partition's first 20 KiB, erased: the first sector first, which
# holds record 0's header.
erase_head() {
    "$ERASE" -q /dev/mtd4 0 1 || die "erasing the gpt partition failed"
    "$ERASE" -q /dev/mtd4 $BLOCK $((TAIL_BLOCKS - 1)) || die "erasing the gpt partition failed"
    [ "$(dd if=/dev/mtd4 bs=$BLOCK count=$TAIL_BLOCKS 2>/dev/null | sum)" = "$(ones $((TAIL_BLOCKS * BLOCK)))" ] ||
        die "the gpt partition did not erase"
}
if [ $tail_is = partial ] && [ $stock = 0 ]; then
    # The record's header is in the last sector: that one first.
    say "erasing what is left of fpvOS's boot record"
    "$ERASE" -q /dev/mtd0 $((TAIL + (TAIL_BLOCKS - 1) * BLOCK)) 1 || die "erasing the backup GPT area failed"
    "$ERASE" -q /dev/mtd0 $TAIL $((TAIL_BLOCKS - 1)) || die "erasing the backup GPT area failed"
    [ "$(dd if=/dev/mtd0 bs=$BLOCK skip=$((TAIL / BLOCK)) count=$TAIL_BLOCKS 2>/dev/null | sum)" = \
      "$(ones $((TAIL_BLOCKS * BLOCK)))" ] || die "the backup GPT area did not erase"
elif [ $tail_is = partial ]; then
    say "erasing what is left of fpvOS's boot record"
    erase_head
fi
if [ "$mode" = bank1 ]; then
    set -- $images
    while [ $# -gt 0 ]; do
        say "writing $1 to $(cat /sys/class/mtd/mtd$2/name)"
        write "$1" "$2" 0
        shift 3
    done
    say "bank $own written and verified. Nothing selects it: the unit still boots stock."
    say "Stage 2 selects it: sh install.sh select"
    exit 0
fi

# --- select: fpvOS's bank must hold exactly this bundle ----------------------
set -- $images
while [ $# -gt 0 ]; do
    n=$(( $(wc -c < "$1") / BLOCK ))
    [ "$(dd if=/dev/mtd$2 bs=$BLOCK count="$n" 2>/dev/null | md5sum | cut -d' ' -f1)" = \
      "$(md5sum < "$1" | cut -d' ' -f1)" ] || die "$(cat /sys/class/mtd/mtd$2/name) does not hold this bundle's $1: run stage 1 (bank1) first"
    shift 3
done
if [ $stock = 0 ]; then
    say "bank 1 holds this bundle; selecting it (GPT backup record, generation 2)"
    stage="The backup GPT record may be half written: if the unit doesn't boot stock, erase it (README.txt)."
    write gpt-tail.bin 0 $TAIL
else
    say "bank 0 holds this bundle; selecting it (GPT record 0, generation 2)"
    stage="GPT record 0 may be half written: if the unit doesn't boot stock, erase it (README.txt)."
    # The entries first, the MBR and the header (the first two 512-byte
    # sectors) last: until the header is there, there is no record.
    erase_head
    dd if=gpt-head.bin of=/dev/mtd4 bs=512 skip=2 seek=2 conv=notrunc 2>/dev/null || die "writing the gpt partition failed"
    sync
    dd if=gpt-head.bin of=/dev/mtd4 bs=512 count=2 conv=notrunc 2>/dev/null || die "writing the gpt partition failed"
    sync
    [ "$(dd if=/dev/mtd4 bs=$BLOCK count=$TAIL_BLOCKS 2>/dev/null | sum)" = "$(sum < gpt-head.bin)" ] ||
        die "the gpt partition reads back wrong"
fi
say "selected. Power-cycle the AIO: it boots fpvOS (USB Ethernet 192.168.2.1, root/root)."
say "Stock stays on bank $stock: README.txt has the way back."
