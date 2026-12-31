/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef FPVOS_SD_LAYOUT_H
#define FPVOS_SD_LAYOUT_H
#include <stdio.h>
#include <string.h>
#include "ar9311-gpt.h"
/* The AR9311 NAND receivers (SteadyDigital, Draco): the stock Artosyn A/B GPT,
 * no conversion. For each pair env, uboot, kernel, dtb and userapp the vendor
 * boot chain starts the member with attribute bit 47, and the vendor's own
 * slot flip moves all five pairs together; the singletons (vendor, factory,
 * usr_data, usr_log) always carry bit 47.
 *
 * The table has two slots, gpt0 (0x100000) and gpt1 (0x140000), read in both
 * units' stock libraries (libar_gpt, libar_ota: the same code) and in the
 * Draco's SPL (stock V2.0.0B03):
 *   - a unit ships with one record in gpt0 and gpt1 erased. Each stock update
 *     writes the other slot, generation (header byte 20) + 1, then erases the
 *     one it leaves, so a unit updated once has its only record in gpt1;
 *   - the SPL boots the valid record with the higher generation, gpt0 on a
 *     tie. A slot starts at its first good block. A slot whose read fails
 *     (an uncorrectable ECC error) stops the boot;
 *   - a gpt1 record has its own and the alternate LBA swapped, its entries at
 *     the last usable LBA + 1, and zeros for the protective MBR, which stock's
 *     updater requires of a gpt0 record.
 * The disk's last LBA (0x3f7ff or 0x3ffff) is whatever size the software that
 * wrote the record saw. It does not tell one unit from another. */
#define SD_GPT_SLOT 0x40000
#define SD_GPT_BLOCK 0x20000
#define SD_NO_SLOT 2     /* neither slot holds a table (p1_gpt_read) */
#define SD_ACTIVE (1ULL << 47)

static const struct { const char *name; unsigned start, size; } sd_partitions[] = {
    {"vendor",0x180000,0x80000}, {"factory",0x200000,0x600000},
    {"env0",0x800000,0x60000}, {"env1",0x860000,0x60000},
    {"uboot0",0x8c0000,0xc0000}, {"uboot1",0x980000,0xc0000},
    {"kernel0",0xa40000,0x600000}, {"kernel1",0x1040000,0x600000},
    {"dtb0",0x1640000,0x60000}, {"dtb1",0x16a0000,0x60000},
    {"userapp0",0x1700000,0x2d00000}, {"userapp1",0x4400000,0x2d00000},
    {"usr_data",0x7100000,0x600000}, {"usr_log",0x7700000,0x600000}
};
/* Entries 2..11 are the pairs; even = bank A (suffix 0), odd = bank B. */
#define SD_PAIR(j) ((j) >= 2 && (j) <= 11)

/* Index into sd_partitions of a used entry, -1 for an empty one, -2 for an
 * unknown or malformed one. The name is read up to its NUL: stock leaves
 * non-zero bytes after it. */
static inline int sd_entry(const unsigned char *e)
{
    unsigned nonzero = 0;
    for (unsigned j = 0; j < 128; j++) nonzero |= e[j];
    if (!nonzero) return -1;
    char name[37] = {0};
    for (unsigned j = 0; j < 36 && (e[56+2*j] || e[57+2*j]); j++) {
        if (e[57+2*j]) return -2;
        name[j] = e[56+2*j];
    }
    for (unsigned j = 0; j < sizeof(sd_partitions)/sizeof(sd_partitions[0]); j++)
        if (!strcmp(name,sd_partitions[j].name)) return (int)j;
    return -2;
}

/* 1 when g, a valid record, holds the expected table with one whole bank
 * selected (*bank: 0 = A, 1 = B), else 0. */
static inline int sd_entries(const unsigned char *g, unsigned *bank)
{
    unsigned found = 0, active = 0;
    for (unsigned i = 0; i < 128; i++) {
        const unsigned char *e = g + 1024 + 128*i;
        int j = sd_entry(e);
        if (j == -1) continue;
        if (j < 0 || (found & (1U<<j))) return 0;
        unsigned long long attr = fpvos_get_le64(e+48);
        if (fpvos_get_le64(e+32) != sd_partitions[j].start/512 ||
            fpvos_get_le64(e+40) != (sd_partitions[j].start+sd_partitions[j].size)/512-1 ||
            (SD_PAIR(j) ? (attr & ~SD_ACTIVE) != 0 : attr != SD_ACTIVE)) return 0;
        if (SD_PAIR(j) && attr) active |= 1U << (j-2);
        found |= 1U << j;
    }
    if (found != (1U<<14)-1 || (active != 0x155 && active != 0x2aa)) return 0;
    if (bank) *bank = active == 0x2aa;
    return 1;
}

/* 1 when a slot holds no record at all: erased, or the zeros HGLRC's
 * artosyn_upgrade leaves in gpt1. Anything else is not taken for blank. */
static inline int sd_blank(const unsigned char *g)
{
    if (g[0] != 0xff && g[0] != 0) return 0;
    for (unsigned i = 1; i < AR9311_GPT_BYTES; i++) if (g[i] != g[0]) return 0;
    return 1;
}

static inline unsigned sd_generation(const unsigned char *g) { return fpvos_get_le32(g+532); }

/* What is wrong with the record in SLOT, in a few words. */
static inline const char *sd_problem(const unsigned char *g, unsigned slot)
{
    unsigned erased = 1;
    for (unsigned i = 512; i < 604; i++) erased &= g[i] == 0xff;
    if (erased) return "erased";
    if (memcmp(g+512,"EFI PART",8)) return "no GPT header";
    unsigned long long last = ar9311_gpt_last(g,slot);
    return last != 0x3f7ffU && last != 0x3ffffU ? "unknown disk size" : "bad header or CRC";
}

/* The record the SPL boots (*slot) and the bank it selects (*bank). 0, with
 * WHY saying what failed, when there is none or it is not the expected table:
 * the other record then does not count, since the SPL would not boot it. */
static inline int sd_layout(const unsigned char records[2][AR9311_GPT_BYTES], unsigned *slot, unsigned *bank,
                            char *why, size_t n)
{
    int valid[2] = {ar9311_gpt_valid(records[0],0), ar9311_gpt_valid(records[1],1)};
    if (!valid[0] && !valid[1]) {
        snprintf(why,n,"GPT: 0 %s; 1 %s",sd_problem(records[0],0),sd_problem(records[1],1));
        return 0;
    }
    *slot = valid[1] && (!valid[0] || sd_generation(records[1]) > sd_generation(records[0]));
    if (sd_entries(records[*slot],bank)) return 1;
    snprintf(why,n,"GPT %u: not the stock partitions, or no whole bank",*slot);
    return 0;
}

/* Turn g, the record of slot FROM, into the one slot TO boots BANK with (0 = A,
 * 1 = B): all five pairs moved, the generation, the header's form in that slot
 * and both CRCs. The disk size carries over. The caller checks the result
 * before writing it. */
static inline void sd_make_record(unsigned char *g, unsigned from, unsigned to, unsigned bank, unsigned generation)
{
    unsigned long long last = ar9311_gpt_last(g,from);
    for (unsigned i = 0; i < 128; i++) {
        unsigned char *e = g + 1024 + 128*i;
        int j = sd_entry(e);
        if (j >= 0 && SD_PAIR(j)) {
            unsigned long long attr = fpvos_get_le64(e+48) & ~SD_ACTIVE;
            fpvos_put_le64(e+48, attr | ((unsigned)(j-2)%2 == bank ? SD_ACTIVE : 0));
        }
    }
    if (from != to) {
        memset(g,0,512);
        if (!to) {          /* the protective MBR, as stock's updater writes it */
            g[450] = 0xee;
            fpvos_put_le32(g+454,1);
            fpvos_put_le32(g+458,(unsigned)last);
            g[510] = 0x55; g[511] = 0xaa;
        }
        fpvos_put_le64(g+512+24,to ? last : 1);
        fpvos_put_le64(g+512+32,to ? 1 : last);
        fpvos_put_le64(g+512+72,to ? last-0x20 : 2);
    }
    fpvos_put_le32(g+512+20,generation);
    fpvos_put_le32(g+512+88,fpvos_crc32(g+1024,16384));
    fpvos_put_le32(g+512+16,0);
    fpvos_put_le32(g+512+16,fpvos_crc32(g+512,92));
}
#endif
