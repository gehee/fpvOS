#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Make the P1 AIO's GPT record that boots fpvOS from the bank stock is not on.

The AIO's SPL reads two GPT records: record 0 at 0x90000 (a protective MBR,
the header and 16 KiB of entries) and record 1, a standard backup GPT at the
end of the 32 MiB NOR (entries at size - 0x4200, header in the last 512 bytes).
When both are valid it takes the one with the higher u32 generation at header
byte 20 (record byte 532); a tie goes to record 0. Stock 2.1.2 writes record 0
only (generation 1) and leaves record 1 erased.

This writes record 1 from a unit's own record 0: the same entries with attribute
bit 47 (active) moved from kernel0, dtb0 and userapp0 to kernel1, dtb1 and
userapp1, and generation + 1. Everything else stays on bank 0, uboot0 and
env0 included (the SPL's USB-loader path uses U-Boot from them). Stock's
record 0 is never written, so erasing record 1 returns the unit to stock.

Every unit's record 0 is stock 2.1.2's but for its GUIDs (the disk's and
each partition's own, random per unit) and the two CRCs over them: a second
unit's (2026-12-03, tests/stock-2.1.2-gpt-primary-unit2.bin) differs from the
first's in those bytes only. Record 1 carries the unit's own GUIDs, so it is
made from that unit's record 0: the build makes the reference unit's, and the
Flasher Companion makes each unit's from the record it reads off the unit,
the same way (its aio_gpt.rs; fpvOS's updater, nor.c, likewise).

The output is the flash's last 0x5000 bytes, 0x1ffb000-0x2000000: five
4 KiB erase sectors, 0xe00 bytes of 0xff and then record 1, so the
installer can erase and write whole sectors.

A unit can also run stock the other way round (a tester's, 2026-12-04,
stock-2.1.2-gpt-backup-bank1.bin): stock 2.1.2 on bank 1, selected by
record 1 (generation 1), with record 0 erased and an older stock on bank 0.
fpvOS then takes bank 0, and --from-backup makes its record 0 from the unit's
record 1 the same way: the same entries with the active bit moved from
kernel1, dtb1 and userapp1 to kernel0, dtb0 and userapp0, generation + 1, in
a primary record's place (LBA 1, entries at LBA 2, after a protective MBR).
Stock's record 1 is never written, so erasing record 0 returns that unit to
stock. The SPL (read from stock 2.1.2's) takes a record whose signature,
header CRC, own LBA (1 for record 0) and entries CRC hold, and of two, the
one with the higher generation. That output is the gpt partition's first
0x5000 bytes: record 0 (0x4400), then 0xff.

Such a unit's record 1 has, in each entry's last 8 name bytes (past the
name's end, which nothing reads), two 16-bit flags and 4 bytes left over
from whatever made it. The flags are part of the layout checked; the 4
bytes are carried over as they are, like the GUIDs.

That is the record stock's own updater writes when it moves stock to the
other bank (and it erases the one it leaves). Updated once more, a unit runs
stock from bank 0 again by a record 0 in that same form (a tester's,
2026-12-05, stock-2.1.2-gpt-primary-updater.bin): the entries' flags and
leftover bytes, its header's LBAs counted as a 32 MiB disk (the alternate
LBA 0xffff), 0xff after the header, and the protective MBR to match. fpvOS
takes bank 1 there as on the factory's record 0, and its record 1 is made
from it the same way, in that form too: the record stock's updater would
write for bank 1, generation + 1.

And a unit can run stock from bank 1 by a record 1 in the factory's form (a
tester's, 2026-12-22, stock-2.1.2-gpt-backup-bank1-factory.bin): the factory's
record 0 with every active bit on bank 1, in a backup record's place (LBA
0xfb7f, entries at 0xfb5f), no flags or leftover bytes, zeros after the
header; record 0 is erased. fpvOS takes bank 0 there too, by a record 0 in the
factory's form.
"""
import argparse
import hashlib
from pathlib import Path
import struct
import zlib

FLASH = 0x2000000          # py25q256lc, 32 MiB
DISK = 0x90000             # the GPT's LBA 0 (the gpt partition)
SECTOR = 512
TAIL = 0x5000              # erase-sector aligned span written at the end
RECORD = 0x4200            # backup entries + header
ACTIVE = 1 << 47
SWITCH = ("kernel", "dtb", "userapp")
# Stock P1_SKY_AIO 2.1.2's record 0 (read from a unit, 2026-11-29) with its
# GUIDs and CRCs zeroed (masked()). Any other record is refused: the device
# tree's partition numbering is built on it.
STOCK_MASKED_MD5 = "ec767e5d60d77830f550454d403fc3df"
# What masked() zeroes: the header's CRC, disk GUID and entries' CRC, and the
# unique GUID of each of the 13 entries in use (record offsets, end exclusive).
# The 115 unused entries are all zero, GUIDs included.
MASK = [(SECTOR + 16, SECTOR + 20), (SECTOR + 56, SECTOR + 72), (SECTOR + 88, SECTOR + 92)] + [
    (2 * SECTOR + i * 128 + 16, 2 * SECTOR + i * 128 + 32) for i in range(13)]
# The same for a unit that runs stock from bank 1: its record 1, as the
# flash's last 0x5000 bytes (0xe00 of 0xff, the entries, the header, 0xff),
# with its GUIDs, CRCs and each used entry's last 4 bytes zeroed.
BACKUP_AT = TAIL - RECORD   # where record 1's entries start in those bytes
BACKUP_HDR = TAIL - SECTOR
STOCK_BACKUP_MASKED_MD5 = "c65d384d5bd75edce5abb7ce8c2a559b"
# The same in the factory's form (a tester's, 2026-12-22), masked without the
# last 4 bytes: they are zero there, and checked.
STOCK_BACKUP_FACTORY_MASKED_MD5 = "d347c0e5b150600064ff29034204005a"
# Stock 2.1.2's record 0 as its updater writes it (bank 0, generation 1),
# masked as above and with each used entry's last 4 bytes zeroed.
STOCK_UPDATER_MASKED_MD5 = "3d0e2beb6633a0cf457f5381f7976df5"
BACKUP_MASK = [(BACKUP_HDR + 16, BACKUP_HDR + 20), (BACKUP_HDR + 56, BACKUP_HDR + 72),
               (BACKUP_HDR + 88, BACKUP_HDR + 92)] + [
    (BACKUP_AT + i * 128 + a, BACKUP_AT + i * 128 + b) for i in range(13) for a, b in ((16, 32), (124, 128))]
BACKUP_FACTORY_MASK = [(BACKUP_HDR + 16, BACKUP_HDR + 20), (BACKUP_HDR + 56, BACKUP_HDR + 72),
                       (BACKUP_HDR + 88, BACKUP_HDR + 92)] + [
    (BACKUP_AT + i * 128 + 16, BACKUP_AT + i * 128 + 32) for i in range(13)]
UPDATER_MASK = MASK + [(2 * SECTOR + i * 128 + 124, 2 * SECTOR + i * 128 + 128) for i in range(13)]


def entry_name(e):
    """The name up to its end: a bank-1 stock unit's entries have other bytes
    after it."""
    return e[56:128].decode("utf-16-le", "replace").split("\0")[0]


def masked(record, mask=None):
    m = bytearray(record)
    for a, b in MASK if mask is None else mask:
        m[a:b] = bytes(b - a)
    return bytes(m)


def kind(record):
    """Which stock 2.1.2 record 0 this is: "factory", "updater", or None."""
    if len(record) != 34 * SECTOR:
        return None
    if hashlib.md5(masked(record)).hexdigest() == STOCK_MASKED_MD5:
        return "factory"
    if hashlib.md5(masked(record, UPDATER_MASK)).hexdigest() == STOCK_UPDATER_MASKED_MD5:
        return "updater"
    return None


def kind_backup(tail):
    """Which bank-1 stock 2.1.2 record 1 this is: "updater", "factory", or None."""
    if len(tail) != TAIL:
        return None
    if hashlib.md5(masked(tail, BACKUP_MASK)).hexdigest() == STOCK_BACKUP_MASKED_MD5:
        return "updater"
    if hashlib.md5(masked(tail, BACKUP_FACTORY_MASK)).hexdigest() == STOCK_BACKUP_FACTORY_MASKED_MD5:
        return "factory"
    return None


def parse(record):
    k = kind(record)
    if k is None:
        raise ValueError("not stock 2.1.2's GPT record 0 (its layout, GUIDs aside)")
    hdr = bytearray(record[SECTOR:2 * SECTOR])
    (sig, rev, hsize, hcrc, gen, my_lba, alt_lba, first, last, guid,
     ent_lba, n, esize, ecrc) = struct.unpack_from("<8sIIII QQQQ 16s QIII", hdr)
    if sig != b"EFI PART" or hsize != 92 or my_lba != 1 or ent_lba != 2 or esize != 128:
        raise ValueError("unexpected GPT header")
    check = bytearray(hdr[:hsize])
    check[16:20] = bytes(4)
    if zlib.crc32(check) != hcrc:
        raise ValueError("GPT header CRC mismatch")
    entries = bytearray(record[2 * SECTOR:2 * SECTOR + n * esize])
    if len(entries) != n * esize or zlib.crc32(entries) != ecrc:
        raise ValueError("GPT entries CRC mismatch")
    if (alt_lba + 1) * SECTOR + (DISK if k == "factory" else 0) != FLASH or alt_lba != last + 0x21:
        raise ValueError("backup header is not at the end of the 32 MiB flash")
    return hdr[:hsize], entries, gen, alt_lba, n, esize, k


def switch(entries, n, esize, to=1):
    """Move the active bit of kernel, dtb and userapp to bank `to`."""
    seen = {}
    for i in range(n):
        e = entries[i * esize:(i + 1) * esize]
        if not any(e[:16]):
            continue
        name = entry_name(e)
        seen[name] = i
    for base in SWITCH:
        old, new = seen[base + str(1 - to)], seen[base + str(to)]
        a_old = struct.unpack_from("<Q", entries, old * esize + 48)[0]
        a_new = struct.unpack_from("<Q", entries, new * esize + 48)[0]
        if not a_old & ACTIVE or a_new & ACTIVE:
            raise ValueError(f"{base}: stock is not running bank {1 - to}")
        struct.pack_into("<Q", entries, old * esize + 48, a_old & ~ACTIVE)
        struct.pack_into("<Q", entries, new * esize + 48, a_new | ACTIVE)
    return entries


def backup(record):
    hdr, entries, gen, alt_lba, n, esize, k = parse(record)
    entries = switch(entries, n, esize)
    ent_lba = alt_lba - (n * esize) // SECTOR
    h = bytearray(hdr)
    struct.pack_into("<I", h, 20, gen + 1)
    struct.pack_into("<QQ", h, 24, alt_lba, 1)      # my_lba, alternate_lba
    struct.pack_into("<Q", h, 72, ent_lba)
    struct.pack_into("<I", h, 88, zlib.crc32(entries))
    struct.pack_into("<I", h, 16, 0)
    struct.pack_into("<I", h, 16, zlib.crc32(h))
    # after the header: zeros, or 0xff as stock's updater leaves it
    rec = bytes(entries) + bytes(h) + (b"\xff" if k == "updater" else b"\0") * (SECTOR - len(h))
    if len(rec) != RECORD or ent_lba * SECTOR + (DISK if k == "factory" else 0) != FLASH - RECORD:
        raise ValueError("record does not end the flash")
    return b"\xff" * (TAIL - RECORD) + rec


def parse_backup(tail):
    """A bank-1 stock unit's record 1, as the flash's last 0x5000 bytes."""
    if kind_backup(tail) is None:
        raise ValueError("not a bank-1 stock 2.1.2 unit's GPT record 1 (its layout, GUIDs aside)")
    hdr = bytearray(tail[BACKUP_HDR:BACKUP_HDR + 92])
    (sig, rev, hsize, hcrc, gen, my_lba, alt_lba, first, last, guid,
     ent_lba, n, esize, ecrc) = struct.unpack_from("<8sIIII QQQQ 16s QIII", hdr)
    if (sig != b"EFI PART" or hsize != 92 or alt_lba != 1 or my_lba != last + 0x21 or n != 128 or esize != 128 or
            ent_lba != my_lba - (n * esize) // SECTOR):
        raise ValueError("unexpected GPT header")
    check = bytearray(hdr)
    check[16:20] = bytes(4)
    if zlib.crc32(check) != hcrc:
        raise ValueError("GPT header CRC mismatch")
    entries = bytearray(tail[BACKUP_AT:BACKUP_HDR])
    if zlib.crc32(entries) != ecrc:
        raise ValueError("GPT entries CRC mismatch")
    return hdr, entries, gen, my_lba, n, esize


def protective_mbr(last_lba):
    """Stock's own: one 0xEE partition from LBA 1, as long as the header's
    alternate LBA."""
    m = bytearray(SECTOR)
    m[450] = 0xEE
    struct.pack_into("<II", m, 454, 1, last_lba)
    m[510:512] = b"\x55\xaa"
    return bytes(m)


def primary(tail):
    """The gpt partition's first 0x5000 bytes that select bank 0, for a unit
    whose stock runs from bank 1 by the record 1 in `tail`."""
    hdr, entries, gen, backup_lba, n, esize = parse_backup(tail)
    entries = switch(entries, n, esize, to=0)
    h = bytearray(hdr)
    struct.pack_into("<I", h, 20, gen + 1)
    struct.pack_into("<QQ", h, 24, 1, backup_lba)   # my_lba, alternate_lba
    struct.pack_into("<Q", h, 72, 2)
    struct.pack_into("<I", h, 88, zlib.crc32(entries))
    struct.pack_into("<I", h, 16, 0)
    struct.pack_into("<I", h, 16, zlib.crc32(h))
    rec = protective_mbr(backup_lba) + bytes(h) + bytes(SECTOR - len(h)) + bytes(entries)
    if len(rec) != 34 * SECTOR:
        raise ValueError("record 0 is not 34 sectors")
    return rec + b"\xff" * (TAIL - len(rec))


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--from-backup", action="store_true",
                   help="the unit runs stock from bank 1: the input is its record 1 (the flash's last 0x5000 "
                        "bytes), the output the gpt partition's first 0x5000 bytes, selecting bank 0")
    p.add_argument("primary", type=Path, help="the unit's record 0 (0x4400 bytes at 0x90000)")
    p.add_argument("output", type=Path, help="the flash's last 0x5000 bytes")
    a = p.parse_args()
    try:
        a.output.write_bytes((primary if a.from_backup else backup)(a.primary.read_bytes()))
    except (ValueError, KeyError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
