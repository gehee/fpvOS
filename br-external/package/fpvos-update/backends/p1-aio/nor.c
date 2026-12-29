/* SPDX-License-Identifier: GPL-2.0-or-later */
/* BETAFPV P1 AIO: fpvOS on one bank of the 32 MiB SPI NOR, stock on the other.
 *
 * What follows is the usual unit: stock on bank 0, fpvOS on bank 1. A unit
 * can be the other way round (the end of this comment).
 *
 * The SPL boots the bank a GPT record marks active, from the record with the
 * higher generation (board/p1-aio/README.md). Stock 2.1.2 keeps record 0
 * (bank 0, generation 1) at the gpt partition and leaves record 1, in the
 * flash's last 0x5000 bytes (the "tail"), erased. fpvOS is selected by
 * writing record 1 there (generation 2, bank 1): erasing the tail selects
 * stock again. Bank 0 and record 0 are never written. Each unit's record 0 is
 * stock's but for its GUIDs (random per unit) and the CRCs over them, and
 * record 1 carries the unit's own: it is made here from the unit's record 0,
 * as board/p1-aio/mkgptbank.py and the Flasher Companion make it.
 *
 *   nand preflight       the layout is stock 2.1.2's and its bank intact
 *   nand install PKG     a verified bundle onto bank 1, power-safely:
 *                        the tail is erased first (stock selected), bank 1
 *                        is written and read back, then the tail is written
 *                        (fpvOS selected) with the bundle's SHA-256 in it.
 *                        A power cut at any point boots stock or the new
 *                        fpvOS, never a half-written bank.
 *   nand stock           erase the tail: the next boot is stock
 *
 * Before the first erase above 16 MiB (the tail, userapp1), `addressing`
 * proves on two of bank 1's own sectors that an erase and a write up there
 * land where they should: this kernel's driver has never erased above
 * 16 MiB on an AIO, and one that dropped the address's top byte would hit
 * stock's bank, 16 MiB lower. The tail's header sector is erased first, so
 * no cut leaves a valid header over erased entries.
 *   nand loader          restart into stock's U-Boot USB loader (1d6b:0100),
 *                        through the kernel's "bootloader" reboot mode (the
 *                        device tree's syscon-reboot-mode writes 3 to the
 *                        boot-request word, as stock's fb_reboot 9311 does).
 *                        Writes nothing to the flash: the way back to stock
 *                        when this updater cannot do it, from the loader.
 *   nand boot            at startup: the installed bundle's SHA-256 (from
 *                        the tail) to /etc/fpvos-installed-sha256, which the
 *                        receiver reports, so the flasher can tell what runs
 *
 * fpvOS runs from RAM (board/p1-aio's /sbin/init copies its root into a
 * tmpfs), so nothing reads bank 1 while it is rewritten. The helper checks
 * that no flash filesystem is mounted before an install.
 *
 * A unit whose stock runs from bank 1 (a tester's, 2026-12-04): stock 2.1.2
 * is selected by record 1 in the tail (generation 1) and record 0 is erased.
 * fpvOS is then on bank 0, selected by record 0 (generation 2, bank 0), made
 * here from the unit's record 1 as mkgptbank.py --from-backup makes it, in
 * the gpt partition's first 0x5000 bytes (the "head": the record, then the
 * stamp). Erasing the head selects stock again; bank 1 and the tail are never
 * written. Everything fpvOS writes there is below 16 MiB, and nothing above
 * is ever erased or written on such a unit (a root that would reach past it
 * in userapp0 is refused), so the addressing check has nothing to prove.
 * unit() tells which way round a unit is, from its records. Record 1 there is
 * as stock's updater writes it, or in the factory's form (another tester's,
 * 2026-12-22); the head is made in the same form.
 *
 * Every NOR access is through the whole-flash MTD (mtd0) at fixed offsets;
 * the partitions are read-only. A test build (AIO_FILE_TEST) takes a plain
 * file for the flash: an erase writes 0xff.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/reboot.h>
#include <sys/syscall.h>
#include <linux/reboot.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#ifndef AIO_FILE_TEST
#include <mtd/mtd-user.h>
#endif
#include "board.h"
#include "fpvos-bytes.h"

#ifndef AIO_FLASH
#define AIO_FLASH "/dev/mtd0"
#endif
#ifndef AIO_SYSFS
#define AIO_SYSFS "/sys/class/mtd"
#endif
#ifndef AIO_WORK
#define AIO_WORK "/run/fpvos-update"
#endif
#ifndef AIO_IDENTITY
#define AIO_IDENTITY "/etc/fpvos-installed-sha256"
#endif
#ifndef AIO_VERIFY
#define AIO_VERIFY "/usr/libexec/fpvos-update-verify"
#endif

#define FLASH_SIZE 0x2000000u
#define SECTOR 0x1000u
#define TAIL 0x1ffb000u
#define TAIL_SIZE 0x5000u
/* GPT record 1 itself starts this far into the tail; before it, 0xff padding
 * the SPL never reads, where the installed bundle's stamp goes. */
#define RECORD_AT 0xe00u
#define RECORD0_SIZE 17408u /* 34 sectors: stock's record 0 as installed */
#define STAMP_SIZE 76u      /* "FPVOSHA1", 64 hex, CRC-32 */

struct part {
    unsigned mtd;
    const char *name;
    uint32_t offset, size;
};
static const struct part BANK0[3] = {
    {12, "kernel0", 0x3c0000, 0x3a0000}, {14, "dtb0", 0xb00000, 0x40000}, {16, "userapp0", 0xb80000, 0x830000}};
static const struct part BANK1[3] = {
    {13, "kernel1", 0x760000, 0x3a0000}, {15, "dtb1", 0xb40000, 0x40000}, {17, "userapp1", 0x13b0000, 0x830000}};
static const struct part GPT = {4, "gpt", 0x90000, 0x10000};

/* Generated at build from board/p1-aio (gen-gpt.py): the tail that selects
 * bank 1 (mkgptbank.py), and stock 2.1.2's record 0 it was made from (the
 * reference unit's). */
extern const unsigned char aio_gpt_tail[TAIL_SIZE];
extern const unsigned char aio_stock_record0[RECORD0_SIZE];
/* The same for a unit on bank 1: the head that selects bank 0, and the tail
 * of stock 2.1.2 on bank 1 it was made from (that tester's unit's). */
extern const unsigned char aio_gpt_head[TAIL_SIZE];
extern const unsigned char aio_stock1_tail[TAIL_SIZE];
/* And for a unit stock's own updater moved back to bank 0: its record 0 in
 * the updater's form (a tester's unit's), and the tail selecting bank 1 made
 * from it, in that form too. */
extern const unsigned char aio_stock_record0u[RECORD0_SIZE];
extern const unsigned char aio_gpt_tailu[TAIL_SIZE];
/* And for a unit on bank 1 by a record 1 in the factory's form (a tester's):
 * that tail, and the head selecting bank 0 made from it, in that form too. */
extern const unsigned char aio_stock1f_tail[TAIL_SIZE];
extern const unsigned char aio_gpt_headf[TAIL_SIZE];

/* Which way round the unit is, set by unit(): the bank stock runs from (-1
 * until known, and nothing is erasable until then), fpvOS's own bank, and
 * where fpvOS's boot record goes, OWN_SIZE bytes at own_at: the tail, or the
 * head. In them the record is at rec_at, and the stamp at stamp_at. */
#define OWN_SIZE TAIL_SIZE
#define ABOVE 0x1000000u /* 16 MiB */
static int stock_bank = -1;
static const struct part *own_bank, *stock_parts;
static uint32_t own_at;
static unsigned rec_at, rec_len, stamp_at;

/* fpvOS's boot record for this unit, as those OWN_SIZE bytes: aio_gpt_tail or
 * aio_gpt_head with the unit's GUIDs and the CRCs over them (unit() makes
 * it). */
static unsigned char unit_own[OWN_SIZE];

/* In record 0: the header (sector 1) and the 128 entries of 128 bytes
 * (sectors 2-33). In the tail: the entries at RECORD_AT, the header after. */
#define R0_HDR 512u
#define R0_ENTRIES 1024u
#define TAIL_HDR (RECORD_AT + 128u * 128u)
#define USED_ENTRIES 13u /* vendor ... userapp1; the other 115 are all zero */

static void say(const char *s)
{
    fprintf(stderr, "P1 AIO: %s\n", s);
}

/* Is [off, off+n) in the flash fpvOS's boot record goes to on this unit? */
static int in_own(uint32_t off, size_t n)
{
    return stock_bank >= 0 && off >= own_at && off + n <= own_at + OWN_SIZE;
}

/* ---- the flash ------------------------------------------------------------ */

static int rd(int fd, uint32_t off, void *buf, size_t n)
{
    unsigned char *p = buf;
    while (n) {
        ssize_t k = pread(fd, p, n, off);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) return -1;
        p += k; off += (uint32_t)k; n -= (size_t)k;
    }
    return 0;
}

#ifdef AIO_FILE_TEST
static int probing; /* the addressing check: a test's power cut is not in it */
#endif

static int wr(int fd, uint32_t off, const void *buf, size_t n)
{
#ifdef AIO_FILE_TEST
    /* A test's power cut: in bank 1, nothing is written at or past
     * AIO_FAIL_AT; with AIO_FAIL_TAIL, the tail can be erased but not
     * written (the cut comes as the boot record is written). */
    const char *cut = getenv("AIO_FAIL_AT");
    if (!probing && cut && !in_own(off, n) && off < 0x1ffb000u && off + n > strtoul(cut, NULL, 0)) return -1;
    if (getenv("AIO_FAIL_TAIL") && in_own(off, n)) {
        const unsigned char *b = buf;
        for (size_t i = 0; i < n; i++)
            if (b[i] != 0xff) return -1;
    }
    /* A driver that drops the address's top byte on erases and writes
     * (reads are right): what `addressing` is there to catch. A real NOR
     * write only clears bits; an erase (all 0xff here) sets them. */
    if (getenv("AIO_WRAP") && off >= 0x1000000u) {
        off -= 0x1000000u;
        const unsigned char *b = buf;
        unsigned char *m = malloc(n);
        int erasing = 1;
        for (size_t i = 0; i < n && erasing; i++)
            erasing = b[i] == 0xff;
        if (!m || pread(fd, m, n, off) != (ssize_t)n) {
            free(m);
            return -1;
        }
        for (size_t i = 0; i < n; i++)
            m[i] = erasing ? 0xff : (unsigned char)(m[i] & b[i]);
        int bad = pwrite(fd, m, n, off) != (ssize_t)n;
        free(m);
        return bad ? -1 : 0;
    }
#endif
    const unsigned char *p = buf;
    while (n) {
        ssize_t k = pwrite(fd, p, n, off);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) return -1;
        p += k; off += (uint32_t)k; n -= (size_t)k;
    }
    return 0;
}

/* Only fpvOS's own bank and its boot record are ever erased: never stock's
 * bank, its record, the factory data or the boot loaders. Which they are,
 * unit() has to have said. And on a unit whose stock is on bank 1, nothing
 * at or above 16 MiB. */
static int erasable(uint32_t off, uint32_t len)
{
    if (off % SECTOR || len % SECTOR || !len || off + len > FLASH_SIZE || off + len < off) return 0;
    if (stock_bank < 0) return 0;
    if (stock_bank == 1 && off + len > ABOVE) return 0;
    if (in_own(off, len)) return 1;
    for (unsigned i = 0; i < 3; i++)
        if (off >= own_bank[i].offset && off + len <= own_bank[i].offset + own_bank[i].size) return 1;
    return 0;
}

static int erase(int fd, uint32_t off, uint32_t len)
{
    if (!erasable(off, len)) {
        say("refusing to erase outside fpvOS's bank and its boot record");
        return -1;
    }
#ifdef AIO_FILE_TEST
    /* A test's power cut in the tail's erase: its first erase happens, no
     * other. */
    static int tail_erases;
    if (getenv("AIO_TAIL_CUT") && in_own(off, len) && tail_erases++) return -1;
    unsigned char ff[SECTOR];
    memset(ff, 0xff, sizeof(ff));
    for (uint32_t at = off; at < off + len; at += SECTOR)
        if (wr(fd, at, ff, SECTOR)) return -1;
    return 0;
#else
    struct erase_info_user e = {.start = off, .length = len};
    return ioctl(fd, MEMERASE, &e);
#endif
}

/* Erase, write and read back: `data` (n bytes) at `off` within `space`. */
static int program(int fd, uint32_t off, uint32_t space, const unsigned char *data, size_t n)
{
    uint32_t span = (uint32_t)((n + SECTOR - 1) / SECTOR * SECTOR);
    if (!n || span > space) return -1;
    if (erase(fd, off, span) || wr(fd, off, data, n)) return -1;
    unsigned char *back = malloc(span);
    if (!back) return -1;
    int bad = rd(fd, off, back, span) || memcmp(back, data, n);
    for (uint32_t i = (uint32_t)n; !bad && i < span; i++)
        bad = back[i] != 0xff;
    free(back);
    return bad ? -1 : 0;
}

static int blank(int fd, uint32_t off, uint32_t len)
{
    unsigned char b[SECTOR];
    for (uint32_t at = off; at < off + len; at += SECTOR) {
        if (rd(fd, at, b, SECTOR)) return -1;
        for (unsigned i = 0; i < SECTOR; i++)
            if (b[i] != 0xff) return 0;
    }
    return 1;
}

/* fpvOS's boot record, erased: the sector with the GPT header first. In the
 * tail that is the last one (the flash's last 512 bytes, the entries before
 * it); in the head the first (the header at byte 512, the entries after).
 * Once it is gone the record is no record, whatever is left of the rest. */
static int erase_own(int fd)
{
    uint32_t header = stock_bank ? own_at : own_at + OWN_SIZE - SECTOR;
    uint32_t rest = stock_bank ? own_at + SECTOR : own_at;
    if (erase(fd, header, SECTOR) || blank(fd, header, SECTOR) != 1) return -1;
    if (erase(fd, rest, OWN_SIZE - SECTOR) || blank(fd, own_at, OWN_SIZE) != 1) return -1;
    return 0;
}

/* fpvOS's boot record, written and read back. The tail as it comes: its
 * header is last. The head with its first 1024 bytes (the protective MBR and
 * the header) after everything else: until the header is there, there is no
 * record. */
static int write_own(int fd, const unsigned char *image)
{
    if (!stock_bank) return program(fd, own_at, OWN_SIZE, image, OWN_SIZE);
    unsigned char *back = malloc(OWN_SIZE);
    int bad = !back || erase_own(fd) || wr(fd, own_at + 1024, image + 1024, OWN_SIZE - 1024) ||
              wr(fd, own_at, image, 1024) || rd(fd, own_at, back, OWN_SIZE) || memcmp(back, image, OWN_SIZE);
    free(back);
    return bad ? -1 : 0;
}

static int all_ff(const unsigned char *b, size_t n)
{
    for (size_t i = 0; i < n; i++)
        if (b[i] != 0xff) return 0;
    return 1;
}

/* Do an erase and a write above 16 MiB land where they should? Tried on bank
 * 1's own flash before anything else is erased up there: sector LOW is
 * kernel1's last, HIGH the one 16 MiB above it, in userapp1. LOW is given
 * known content, HIGH is erased and written, and LOW must not change: with
 * an address cut to 24 bits it would. Both are left as they were found.
 * 0 sound; -1 not, with LOW (the only sector a wrong address reached) put
 * back. */
static int addressing(int fd)
{
    const uint32_t low = BANK1[0].offset + BANK1[0].size - SECTOR, high = low + 0x1000000u;
    static const char mark[] = "fpvOS P1 AIO: the NOR addressing check";
    unsigned char was_low[SECTOR], was_high[SECTOR], want_low[SECTOR], probe[SECTOR], now[SECTOR];
    int rc = -1;
#ifdef AIO_FILE_TEST
    probing = 1;
#endif
    if (high < BANK1[2].offset || high + SECTOR > BANK1[2].offset + BANK1[2].size) goto out;
    if (rd(fd, low, was_low, SECTOR) || rd(fd, high, was_high, SECTOR)) {
        say("the NOR could not be read for the addressing check");
        goto out;
    }
    /* LOW known and not blank: its own content, or a mark where it is blank
     * (the usual case: the kernel ends well before it). */
    memcpy(want_low, was_low, SECTOR);
    int low_blank = all_ff(was_low, SECTOR);
    if (low_blank) {
        memcpy(want_low, mark, sizeof(mark));
        if (wr(fd, low, want_low, SECTOR) || rd(fd, low, now, SECTOR) || memcmp(now, want_low, SECTOR)) {
            say("a write below 16 MiB did not read back; nothing else was touched");
            goto restore_low;
        }
    }
    /* HIGH erased, then written: LOW must stay as it is. */
    memset(probe, 0xff, SECTOR);
    memcpy(probe, mark, sizeof(mark));
    if (!all_ff(was_high, SECTOR)) memcpy(probe, was_high, SECTOR);
    int moved = 0;
    if (erase(fd, high, SECTOR)) {
        say("an erase above 16 MiB failed");
        moved = 1;
    }
    if (rd(fd, low, now, SECTOR) || memcmp(now, want_low, SECTOR)) {
        say("an erase above 16 MiB reached 16 MiB lower: this kernel's flash driver cuts the address");
        goto restore_low;
    }
    if (moved || blank(fd, high, SECTOR) != 1) {
        say("an erase above 16 MiB erased nothing");
        goto restore_low;
    }
    if (wr(fd, high, probe, SECTOR) || rd(fd, low, now, SECTOR) || memcmp(now, want_low, SECTOR)) {
        say("a write above 16 MiB reached 16 MiB lower: this kernel's flash driver cuts the address");
        goto restore_low;
    }
    if (rd(fd, high, now, SECTOR) || memcmp(now, probe, SECTOR)) {
        say("a write above 16 MiB did not read back");
        goto restore_low;
    }
    /* HIGH as it was found (blank again, unless it held something). */
    if (all_ff(was_high, SECTOR) && (erase(fd, high, SECTOR) || blank(fd, high, SECTOR) != 1)) {
        say("the addressing check's sector could not be erased again");
        goto restore_low;
    }
    rc = 0;
restore_low:
    /* LOW as it was found: below 16 MiB, where addresses are whole. */
    if (rd(fd, low, now, SECTOR) || memcmp(now, was_low, SECTOR)) {
        int bad = erase(fd, low, SECTOR);
        if (!bad && !low_blank) bad = wr(fd, low, was_low, SECTOR);
        if (bad || rd(fd, low, now, SECTOR) || memcmp(now, was_low, SECTOR)) {
            say("kernel1's last sector could not be put back");
            rc = -1;
        }
    }
out:
#ifdef AIO_FILE_TEST
    probing = 0;
#endif
    if (rc) say("the flash was not touched outside bank 1's own two check sectors; nothing was selected or erased");
    return rc;
}

/* ---- what the flash holds ----------------------------------------------------- */

static int sysfs_text(unsigned mtd, const char *what, char *out, size_t n)
{
    char path[256];
    snprintf(path, sizeof(path), AIO_SYSFS "/mtd%u/%s", mtd, what);
    FILE *f = fopen(path, "re");
    if (!f) return -1;
    int ok = fgets(out, (int)n, f) != NULL;
    fclose(f);
    if (!ok) return -1;
    out[strcspn(out, "\n")] = 0;
    return 0;
}

static int sysfs_number(unsigned mtd, const char *what, unsigned long *v)
{
    char t[64], *end;
    if (sysfs_text(mtd, what, t, sizeof(t))) return -1;
    errno = 0;
    *v = strtoul(t, &end, 0);
    return errno || end == t || *end ? -1 : 0;
}

static int part_matches(const struct part *p)
{
    char name[64];
    unsigned long offset, size;
    return !sysfs_text(p->mtd, "name", name, sizeof(name)) && !strcmp(name, p->name) &&
           !sysfs_number(p->mtd, "offset", &offset) && offset == p->offset &&
           !sysfs_number(p->mtd, "size", &size) && size == p->size;
}

/* The NOR is the AIO's, partitioned as the SPL numbers it. */
static int layout(void)
{
    unsigned long size, erasesize;
    char type[16];
    if (sysfs_number(0, "size", &size) || size != FLASH_SIZE || sysfs_number(0, "erasesize", &erasesize) ||
        erasesize != SECTOR || sysfs_text(0, "type", type, sizeof(type)) || strcmp(type, "nor")) {
        say("mtd0 is not the AIO's 32 MiB NOR with 4 KiB sectors");
        return -1;
    }
    for (unsigned i = 0; i < 3; i++)
        if (!part_matches(&BANK0[i]) || !part_matches(&BANK1[i])) {
            say("the NOR partitions are not the AIO's two banks");
            return -1;
        }
    if (!part_matches(&GPT)) {
        say("the gpt partition is not where the AIO keeps it");
        return -1;
    }
    return 0;
}

static uint32_t header_crc(const unsigned char *h);

/* Record 0 with what differs between units zeroed: the header's CRC, disk
 * GUID and entries' CRC, and the unique GUID of each entry in use
 * (mkgptbank.py's masked()); with `leftovers`, each such entry's last 4 bytes
 * too, as in a record stock's updater wrote (its UPDATER_MASK). */
static void mask_record0(unsigned char *r, int leftovers)
{
    memset(r + R0_HDR + 16, 0, 4);
    memset(r + R0_HDR + 56, 0, 16);
    memset(r + R0_HDR + 88, 0, 4);
    for (unsigned i = 0; i < USED_ENTRIES; i++) {
        memset(r + R0_ENTRIES + i * 128 + 16, 0, 16);
        if (leftovers) memset(r + R0_ENTRIES + i * 128 + 124, 0, 4);
    }
}

/* Record 0 `r` is `stock`'s, what differs between units aside, and whole. */
static int is_record0(const unsigned char *r, const unsigned char *stock, int leftovers, unsigned char *m,
                      unsigned char *s)
{
    memcpy(m, r, RECORD0_SIZE);
    memcpy(s, stock, RECORD0_SIZE);
    mask_record0(m, leftovers);
    mask_record0(s, leftovers);
    return !memcmp(m, s, RECORD0_SIZE) && header_crc(r + R0_HDR) == fpvos_get_le32(r + R0_HDR + 16) &&
           fpvos_crc32(r + R0_ENTRIES, 128 * 128) == fpvos_get_le32(r + R0_HDR + 88);
}

/* The header's CRC-32, over its 92 bytes with the CRC field as zero. */
static uint32_t header_crc(const unsigned char *h)
{
    unsigned char c[92];
    memcpy(c, h, 92);
    memset(c + 16, 0, 4);
    return fpvos_crc32(c, 92);
}

/* The same for a bank-1 unit's tail: its record's CRCs and GUIDs, and with
 * `leftovers`, as stock's updater writes it, each used entry's last 4 bytes
 * (mkgptbank.py's BACKUP_MASK; BACKUP_FACTORY_MASK without). */
static void mask_tail(unsigned char *t, int leftovers)
{
    memset(t + TAIL_HDR + 16, 0, 4);
    memset(t + TAIL_HDR + 56, 0, 16);
    memset(t + TAIL_HDR + 88, 0, 4);
    for (unsigned i = 0; i < USED_ENTRIES; i++) {
        memset(t + RECORD_AT + i * 128 + 16, 0, 16);
        if (leftovers) memset(t + RECORD_AT + i * 128 + 124, 0, 4);
    }
}

/* The tail `t` is `stock`'s, what differs between units aside, and whole. */
static int is_tail(const unsigned char *t, const unsigned char *stock, int leftovers, unsigned char *m,
                   unsigned char *s)
{
    memcpy(m, t, TAIL_SIZE);
    memcpy(s, stock, TAIL_SIZE);
    mask_tail(m, leftovers);
    mask_tail(s, leftovers);
    return !memcmp(m, s, TAIL_SIZE) && header_crc(t + TAIL_HDR) == fpvos_get_le32(t + TAIL_HDR + 16) &&
           fpvos_crc32(t + RECORD_AT, 128 * 128) == fpvos_get_le32(t + TAIL_HDR + 88);
}

/* Which way round this unit is, from its two records.
 *
 * Record 0 stock 2.1.2's, GUIDs aside, and whole (both CRCs hold): stock is
 * on bank 0, fpvOS's bank is 1 and its record the tail, stock's tail with the
 * unit's GUIDs. Likewise for a record 0 stock's updater wrote, with the tail
 * in its form and the entries' leftover bytes the unit's too. Else the tail a bank-1 stock 2.1.2 unit's, likewise: stock is
 * on bank 1, fpvOS's bank is 0 and its record the head, made the same way
 * (that unit's record 0 is erased, or fpvOS's own); its tail can be as
 * stock's updater writes it or in the factory's form, and the head is in the
 * same. Anything else is no unit
 * this knows, and nothing is erasable. */
static int unit(int fd)
{
    unsigned char *r = malloc(RECORD0_SIZE), *m = malloc(TAIL_SIZE), *s = malloc(TAIL_SIZE), *t = malloc(TAIL_SIZE);
    int ok = r && m && s && t && !rd(fd, GPT.offset, r, RECORD0_SIZE) && !rd(fd, TAIL, t, TAIL_SIZE);
    int bank = -1, updater = 0, factory1 = 0;
    if (ok && is_record0(r, aio_stock_record0, 0, m, s))
        bank = 0;
    else if (ok && is_record0(r, aio_stock_record0u, 1, m, s))
        bank = 0, updater = 1;
    else if (ok && is_tail(t, aio_stock1_tail, 1, m, s))
        bank = 1;
    else if (ok && is_tail(t, aio_stock1f_tail, 0, m, s))
        bank = 1, factory1 = 1;
    if (bank == 0) {
        memcpy(unit_own, updater ? aio_gpt_tailu : aio_gpt_tail, OWN_SIZE);
        memcpy(unit_own + TAIL_HDR + 56, r + R0_HDR + 56, 16);
        for (unsigned i = 0; i < USED_ENTRIES; i++) {
            memcpy(unit_own + RECORD_AT + i * 128 + 16, r + R0_ENTRIES + i * 128 + 16, 16);
            if (updater) memcpy(unit_own + RECORD_AT + i * 128 + 124, r + R0_ENTRIES + i * 128 + 124, 4);
        }
        fpvos_put_le32(unit_own + TAIL_HDR + 88, fpvos_crc32(unit_own + RECORD_AT, 128 * 128));
        fpvos_put_le32(unit_own + TAIL_HDR + 16, header_crc(unit_own + TAIL_HDR));
        own_bank = BANK1, stock_parts = BANK0;
        own_at = TAIL, rec_at = RECORD_AT, rec_len = TAIL_SIZE - RECORD_AT, stamp_at = 0;
    } else if (bank == 1) {
        memcpy(unit_own, factory1 ? aio_gpt_headf : aio_gpt_head, OWN_SIZE);
        memcpy(unit_own + R0_HDR + 56, t + TAIL_HDR + 56, 16);
        for (unsigned i = 0; i < USED_ENTRIES; i++) {
            memcpy(unit_own + R0_ENTRIES + i * 128 + 16, t + RECORD_AT + i * 128 + 16, 16);
            memcpy(unit_own + R0_ENTRIES + i * 128 + 124, t + RECORD_AT + i * 128 + 124, 4);
        }
        fpvos_put_le32(unit_own + R0_HDR + 88, fpvos_crc32(unit_own + R0_ENTRIES, 128 * 128));
        fpvos_put_le32(unit_own + R0_HDR + 16, header_crc(unit_own + R0_HDR));
        own_bank = BANK0, stock_parts = BANK1;
        own_at = GPT.offset, rec_at = 0, rec_len = RECORD0_SIZE, stamp_at = RECORD0_SIZE;
    }
    stock_bank = bank;
    free(r);
    free(m);
    free(s);
    free(t);
    if (bank < 0) say("neither GPT record is a stock 2.1.2 unit's");
    return bank < 0 ? -1 : 0;
}

/* Stock's bank looks intact: an OTRA kernel, a device tree, a squashfs. */
static int stock_intact(int fd)
{
    unsigned char k[4], d[4], u[4];
    if (stock_bank < 0 || rd(fd, stock_parts[0].offset, k, 4) || rd(fd, stock_parts[1].offset, d, 4) ||
        rd(fd, stock_parts[2].offset, u, 4))
        return 0;
    return !memcmp(k, "OTRA", 4) && !memcmp(d, "\xd0\x0d\xfe\xed", 4) && !memcmp(u, "hsqs", 4);
}

/* Where fpvOS's boot record goes (the tail, or the head): 0 erased (stock
 * boots), 1 fpvOS's record (its bank boots), 2 fpvOS's record in part (an
 * erase or a write of it was cut: every page is the record's or erased, and
 * nothing but a stamp is beside it; stock boots, and it may be erased), -1
 * anything else (left alone). */
static int own_state(int fd, unsigned char own[OWN_SIZE])
{
    if (stock_bank < 0 || rd(fd, own_at, own, OWN_SIZE)) return -1;
    if (all_ff(own, OWN_SIZE)) return 0;
    if (!memcmp(own + rec_at, unit_own + rec_at, rec_len)) return 1;
    for (unsigned i = 0; i < OWN_SIZE; i++) {
        int record = i >= rec_at && i < rec_at + rec_len, in_stamp = i >= stamp_at && i < stamp_at + STAMP_SIZE;
        if (!record && !in_stamp && own[i] != 0xff) return -1;
    }
    /* By NOR page (256 bytes), as an erase (whole sectors) or a write (page
     * after page) leaves it: each the record's own, or erased. */
    for (unsigned i = rec_at; i < rec_at + rec_len; i += 256)
        if (!all_ff(own + i, 256) && memcmp(own + i, unit_own + i, 256)) return -1;
    return 2;
}

/* The stamp beside the record (the tail's padding before it, or after it in
 * the head): "FPVOSHA1", the bundle's SHA-256 in hex, a CRC-32 of both. */
static void stamp(unsigned char *at, const char hex[64])
{
    memcpy(at, "FPVOSHA1", 8);
    memcpy(at + 8, hex, 64);
    fpvos_put_le32(at + 72, fpvos_crc32(at, 72));
}

static int stamped(const unsigned char *at, char hex[65])
{
    if (memcmp(at, "FPVOSHA1", 8) || fpvos_get_le32(at + 72) != fpvos_crc32(at, 72)) return 0;
    for (unsigned i = 0; i < 64; i++)
        if (!((at[8 + i] >= '0' && at[8 + i] <= '9') || (at[8 + i] >= 'a' && at[8 + i] <= 'f'))) return 0;
    memcpy(hex, at + 8, 64);
    hex[64] = 0;
    return 1;
}

/* ---- helpers --------------------------------------------------------------------- */

static int status(unsigned percent, int state, const char *detail)
{
    char tmp[512], text[128];
    snprintf(text, sizeof(text), "%u %d %.63s\n", percent, state, detail);
    snprintf(tmp, sizeof(tmp), AIO_WORK "/status.new");
    FILE *f = fopen(tmp, "we");
    if (!f) return -1;
    int bad = fputs(text, f) < 0;
    if (fclose(f) || bad || rename(tmp, AIO_WORK "/status")) return -1;
    return 0;
}

static int run(const char *prog, char *const argv[], char *out, size_t n)
{
    int pipes[2];
    if (out && pipe(pipes)) return -1;
    pid_t p = fork();
    if (p < 0) return -1;
    if (!p) {
        if (out) {
            dup2(pipes[1], STDOUT_FILENO);
            close(pipes[0]);
            close(pipes[1]);
        }
        execvp(prog, argv);
        _exit(127);
    }
    if (out) {
        close(pipes[1]);
        size_t got = 0;
        ssize_t k;
        while (got + 1 < n && ((k = read(pipes[0], out + got, n - 1 - got)) > 0 || (k < 0 && errno == EINTR)))
            if (k > 0) got += (size_t)k;
        out[got] = 0;
        close(pipes[0]);
    }
    int st;
    while (waitpid(p, &st, 0) < 0)
        if (errno != EINTR) return -1;
    return WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}

static unsigned char *slurp(const char *path, size_t *n)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size <= 0 || st.st_size > 16 * 1024 * 1024) {
        if (fd >= 0) close(fd);
        return NULL;
    }
    unsigned char *b = malloc((size_t)st.st_size);
    if (!b || rd(fd, 0, b, (size_t)st.st_size)) {
        free(b);
        close(fd);
        return NULL;
    }
    close(fd);
    *n = (size_t)st.st_size;
    return b;
}

/* Nothing interrupts a write of the boot record or of fpvOS's bank: a reboot asked for
 * meanwhile (SIGTERM from init) waits for its end. */
static void hold_signals(void)
{
    sigset_t s;
    sigemptyset(&s);
    sigaddset(&s, SIGTERM);
    sigaddset(&s, SIGINT);
    sigaddset(&s, SIGHUP);
    sigprocmask(SIG_BLOCK, &s, NULL);
}

/* ---- the commands ------------------------------------------------------------------ */

#define SOMETHING_ELSE                                                                                      \
    (stock_bank ? "the gpt partition's first 20 KiB hold something other than fpvOS's boot record; nothing was changed" \
                : "the flash's last 20 KiB hold something other than fpvOS's boot record; nothing was changed")

static int preflight(int fd)
{
    if (layout() || unit(fd)) return -1;
    if (!stock_intact(fd)) {
        say(stock_bank ? "bank 1 does not hold an intact stock system" : "bank 0 does not hold an intact stock system");
        return -1;
    }
    unsigned char own[OWN_SIZE];
    if (own_state(fd, own) < 0) {
        say(SOMETHING_ELSE);
        return -1;
    }
    return 0;
}

static int install(int fd, const char *package)
{
    char dir[] = AIO_WORK "/install.XXXXXX";
    unsigned char *image[3] = {0};
    size_t size[3] = {0}, total = 0, done = 0;
    int rc = -1, selected_stock = 0, record_unsure = 0;

    status(0, 3, "verifying the bundle");
    if (preflight(fd)) goto out;
    if (!mkdtemp(dir)) goto out;
    char *verify[] = {(char *)AIO_VERIFY, (char *)package, dir, NULL};
    if (run(AIO_VERIFY, verify, NULL, 0)) {
        say("the bundle did not verify");
        goto out;
    }
    for (unsigned i = 0; i < 3; i++) {
        char path[512];
        snprintf(path, sizeof(path), "%s/%s", dir, fpvos_board.names[i]);
        if (!(image[i] = slurp(path, &size[i])) || size[i] > own_bank[i].size) {
            say("a verified image is missing or too large");
            goto out;
        }
        /* Stock on bank 1: nothing of fpvOS's is written at or above 16 MiB,
         * which userapp0 crosses. Found here, before anything is erased. */
        if (stock_bank == 1 && own_bank[i].offset + (size[i] + SECTOR - 1) / SECTOR * SECTOR > ABOVE) {
            say("an image would reach past 16 MiB on bank 0, where nothing is written on this unit");
            goto out;
        }
        total += size[i];
    }
    char sum[128] = "";
    char *sha[] = {"sha256sum", (char *)package, NULL};
    if (run("sha256sum", sha, sum, sizeof(sum)) || strlen(sum) < 64) {
        say("the bundle's SHA-256 could not be taken");
        goto out;
    }

    hold_signals();
    /* 0. This kernel erases and writes above 16 MiB where it should. */
    status(3, 3, "checking the flash driver");
    if (!stock_bank && addressing(fd)) goto out;
    /* 1. Stock selected while fpvOS's bank is rewritten. */
    status(5, 3, stock_bank ? "selecting stock while bank 0 is written" : "selecting stock while bank 1 is written");
    record_unsure = 1;
    if (erase_own(fd)) {
        say("erasing fpvOS's boot record failed: it may be partly erased");
        goto out;
    }
    record_unsure = 0;
    selected_stock = 1;
    /* 2. fpvOS's bank, each part read back. */
    for (unsigned i = 0; i < 3; i++) {
        char what[64];
        snprintf(what, sizeof(what), "writing %s", own_bank[i].name);
        status((unsigned)(10 + 80 * done / total), 3, what);
        if (program(fd, own_bank[i].offset, own_bank[i].size, image[i], size[i])) {
            say("writing fpvOS's bank failed");
            goto out;
        }
        done += size[i];
    }
    /* 3. fpvOS selected, with what it is. */
    status(92, 3, "selecting fpvOS");
    unsigned char own[OWN_SIZE];
    memcpy(own, unit_own, OWN_SIZE);
    stamp(own + stamp_at, sum);
    /* From here the record may or may not be whole on the flash, whatever
     * the read-back says: fpvOS's bank is complete either way. */
    selected_stock = 0;
    record_unsure = 1;
    if (write_own(fd, own)) {
        say("writing fpvOS's boot record failed: stock or the new fpvOS starts next");
        goto out;
    }
    record_unsure = 0;
    rc = 0;
out:
    if (rc)
        status(0, -1,
               record_unsure    ? "install failed at the boot record: install again"
               : selected_stock ? "install failed; stock selected: install again"
                                : "install failed; nothing was changed");
    else
        status(100, 4, stock_bank == 1 ? "installed on bank 0; restart to run it" : "installed on bank 1; restart to run it");
    for (unsigned i = 0; i < 3; i++) {
        char path[512];
        snprintf(path, sizeof(path), "%s/%s", dir, fpvos_board.names[i]);
        unlink(path);
        free(image[i]);
    }
    rmdir(dir);
    return rc;
}

/* 0 stock selected (now or already), 4 no intact stock to return to, else 1. */
static int stock(int fd)
{
    if (layout() || unit(fd)) return 1;
    if (!stock_intact(fd)) {
        say(stock_bank ? "bank 1 does not hold an intact stock system: no stock to return to"
                       : "bank 0 does not hold an intact stock system: no stock to return to");
        return 4;
    }
    unsigned char own[OWN_SIZE];
    int t = own_state(fd, own);
    if (t == 0) return 0;
    if (t == 2) say("fpvOS's boot record is there in part (an erase or a write of it was cut): erasing the rest");
    if (t < 0) {
        say(SOMETHING_ELSE);
        return 1;
    }
    hold_signals();
    /* The tail is above 16 MiB; the head is not. */
    if (!stock_bank && addressing(fd)) return 1;
    if (erase_own(fd)) {
        say("erasing fpvOS's boot record failed: it may be partly erased, and stock may start next");
        return 1;
    }
    return 0;
}

/* Startup: what the receiver reports as installed. Never fails the boot. */
static int boot(int fd)
{
    unsigned char own[OWN_SIZE];
    char hex[65];
    if (unit(fd) || own_state(fd, own) != 1 || !stamped(own + stamp_at, hex)) return 0;
    char tmp[256];
    snprintf(tmp, sizeof(tmp), "%s.new", AIO_IDENTITY);
    FILE *f = fopen(tmp, "we");
    if (!f) return 0;
    int bad = fprintf(f, "%s\n", hex) < 0;
    if (fclose(f) || bad || rename(tmp, AIO_IDENTITY)) unlink(tmp);
    return 0;
}

/* Restart into the USB loader. A test build leaves a mark instead. */
static int loader(void)
{
    sync();
#ifdef AIO_FILE_TEST
    FILE *f = fopen(AIO_WORK "/restarted-into-loader", "we");
    if (!f) return 1;
    fclose(f);
    return 0;
#else
    syscall(SYS_reboot, LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2, LINUX_REBOOT_CMD_RESTART2, "bootloader");
    perror("reboot bootloader");
    return 1;
#endif
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "usage: nand {preflight|install PACKAGE|stock|boot|loader}\n");
        return 2;
    }
    const char *cmd = argv[1];
    if (!strcmp(cmd, "loader") && argc == 2) {
        mkdir(AIO_WORK, 0700);
        return loader();
    }
    int writing = !strcmp(cmd, "install") || !strcmp(cmd, "stock");
    int fd = open(AIO_FLASH, (writing ? O_RDWR : O_RDONLY) | O_CLOEXEC);
    if (fd < 0) {
        if (!strcmp(cmd, "boot")) return 0;
        perror(AIO_FLASH);
        return 1;
    }
    mkdir(AIO_WORK, 0700);
    int lock = open(AIO_WORK "/nor.lock", O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (lock < 0 || flock(lock, LOCK_EX)) {
        if (!strcmp(cmd, "boot")) return 0;
        say("cannot take the flash lock");
        return 1;
    }
    int rc = 2;
    if (!strcmp(cmd, "preflight") && argc == 2) {
        rc = preflight(fd) ? 1 : 0;
        if (!rc) puts("P1 AIO NOR verified: stock 2.1.2 layout, stock bank intact");
    } else if (!strcmp(cmd, "install") && argc == 3) {
        struct stat st;
        if (stat(AIO_WORK "/clean", &st) || !S_ISREG(st.st_mode)) {
            say("not in clean mode");
            rc = 1;
        } else {
            rc = install(fd, argv[2]) ? 1 : 0;
        }
    } else if (!strcmp(cmd, "stock") && argc == 2) {
        rc = stock(fd);
        if (!rc) puts("P1 AIO: stock selected; the next boot is stock");
    } else if (!strcmp(cmd, "boot") && argc == 2) {
        rc = boot(fd);
    } else {
        fprintf(stderr, "usage: nand {preflight|install PACKAGE|stock|boot|loader}\n");
    }
    close(fd);
    close(lock);
    return rc;
}
