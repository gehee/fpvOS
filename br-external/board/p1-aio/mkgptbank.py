#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Make the P1 AIO's backup GPT record that boots bank 1 (fpvOS).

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


def entry_name(e):
    return e[56:128].decode("utf-16-le").rstrip("\0")


def masked(record):
    m = bytearray(record)
    for a, b in MASK:
        m[a:b] = bytes(b - a)
    return bytes(m)


def parse(record):
    if len(record) != 34 * SECTOR or hashlib.md5(masked(record)).hexdigest() != STOCK_MASKED_MD5:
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
    if (alt_lba + 1) * SECTOR + DISK != FLASH or alt_lba != last + 0x21:
        raise ValueError("backup header is not at the end of the 32 MiB flash")
    return hdr[:hsize], entries, gen, alt_lba, n, esize


def switch(entries, n, esize):
    seen = {}
    for i in range(n):
        e = entries[i * esize:(i + 1) * esize]
        if not any(e[:16]):
            continue
        name = entry_name(e)
        seen[name] = i
    for base in SWITCH:
        old, new = seen[base + "0"], seen[base + "1"]
        a_old = struct.unpack_from("<Q", entries, old * esize + 48)[0]
        a_new = struct.unpack_from("<Q", entries, new * esize + 48)[0]
        if not a_old & ACTIVE or a_new & ACTIVE:
            raise ValueError(f"{base}: stock is not running bank 0")
        struct.pack_into("<Q", entries, old * esize + 48, a_old & ~ACTIVE)
        struct.pack_into("<Q", entries, new * esize + 48, a_new | ACTIVE)
    return entries


def backup(record):
    hdr, entries, gen, alt_lba, n, esize = parse(record)
    entries = switch(entries, n, esize)
    ent_lba = alt_lba - (n * esize) // SECTOR
    h = bytearray(hdr)
    struct.pack_into("<I", h, 20, gen + 1)
    struct.pack_into("<QQ", h, 24, alt_lba, 1)      # my_lba, alternate_lba
    struct.pack_into("<Q", h, 72, ent_lba)
    struct.pack_into("<I", h, 88, zlib.crc32(entries))
    struct.pack_into("<I", h, 16, 0)
    struct.pack_into("<I", h, 16, zlib.crc32(h))
    rec = bytes(entries) + bytes(h) + bytes(SECTOR - len(h))
    if len(rec) != RECORD or ent_lba * SECTOR + DISK != FLASH - RECORD:
        raise ValueError("record does not end the flash")
    return b"\xff" * (TAIL - RECORD) + rec


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("primary", type=Path, help="the unit's record 0 (0x4400 bytes at 0x90000)")
    p.add_argument("output", type=Path, help="the flash's last 0x5000 bytes")
    a = p.parse_args()
    try:
        a.output.write_bytes(backup(a.primary.read_bytes()))
    except (ValueError, KeyError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
