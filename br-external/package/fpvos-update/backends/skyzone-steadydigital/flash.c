/* SPDX-License-Identifier: GPL-2.0-or-later */
#define _GNU_SOURCE
#include "p1.h"
#include "layout.h"
#include "fpvos-bytes.h"
#include <errno.h>
#include <fcntl.h>
#include <mtd/mtd-user.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>

static int write_exact(int fd, const void *data, size_t size, off_t offset)
{
    const unsigned char *p = data;
    while (size) {
        ssize_t n = pwrite(fd,p,size,offset);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        p += n; size -= n; offset += n;
    }
    return 0;
}

static int writable(int readonly, unsigned number)
{
    char path[64]; struct stat before, after;
    if (fstat(readonly,&before)) return -1;
    snprintf(path,sizeof(path),"/dev/mtd%u",number);
    int fd = open(path,O_RDWR|O_NOFOLLOW|O_CLOEXEC);
    if (fd >= 0 && (fstat(fd,&after) || before.st_rdev != after.st_rdev)) {
        close(fd); return -1;
    }
    return fd;
}

/* Opens SLOT's partition: gpt0/gpt1 under stock, both in "boot-state" under
 * fpvOS. *offset is the slot's first good block, where the SPL and stock's
 * updater look for the record. */
static int gpt_open(unsigned slot, int writing, loff_t *offset)
{
    unsigned number;
    int stock = p1_stock();
    if (stock < 0) return -1;
    int fd = p1_mtd(stock ? (slot ? "gpt1" : "gpt0") : "boot-state",
                    stock ? 0x100000+slot*SD_GPT_SLOT : 0x100000,
                    stock ? SD_GPT_SLOT : 2*SD_GPT_SLOT,&number);
    if (fd >= 0 && writing) { int ro = fd; fd = writable(ro,number); close(ro); }
    if (fd < 0) return -1;
    loff_t start = stock ? 0 : slot*SD_GPT_SLOT;
    for (*offset = start; *offset < start+SD_GPT_SLOT; *offset += SD_GPT_BLOCK) {
        int bad = ioctl(fd,MEMGETBADBLOCK,offset);
        if (bad < 0) break;
        if (!bad) return fd;
    }
    fprintf(stderr,"GPT slot %u: no usable block\n",slot);
    close(fd);
    return -1;
}

/* Both slots' records as they are, the slot the SPL boots and the bank it
 * selects. Refused, with the reason first on stderr (what the receiver
 * reports), when a slot cannot be read or the booted one is not the expected
 * table. With no table in either slot, SD_NO_SLOT and the bank stock runs from,
 * on a board whose factory table is known. Reads only. */
int p1_gpt_read(unsigned char records[2][AR9311_GPT_BYTES], unsigned *slot, unsigned *bank)
{
    for (unsigned i = 0; i < 2; i++) {
        loff_t offset;
        int fd = gpt_open(i,0,&offset);
        if (fd < 0) return -1;
        int rc = p1_read_checked(fd,records[i],AR9311_GPT_BYTES,offset);
        close(fd);
        if (rc) { fprintf(stderr,"GPT slot %u: uncorrectable ECC error\n",i); return -1; }
    }
#ifdef SD_FACTORY_GPT
    /* The boot chain starts stock without a table too: the bank is then the
     * one it runs from, which only a running stock can tell. */
    if (sd_blank(records[0]) && sd_blank(records[1]) && p1_stock() == 1 && !p1_running_bank(bank)) {
        *slot = SD_NO_SLOT;
        return 0;
    }
#endif
    char why[96];
    if (sd_layout(records,slot,bank,why,sizeof(why))) return 0;
    fprintf(stderr,"%s\n",why);
    return -1;
}

static int erase_slot(int fd, loff_t offset)
{
    struct erase_info_user erase = {.start=offset,.length=SD_GPT_BLOCK};
    unsigned char page[2048];
    if (ioctl(fd,MEMERASE,&erase)) return -1;
    for (unsigned at = 0; at < SD_GPT_BLOCK; at += sizeof(page)) {
        if (p1_read_checked(fd,page,sizeof(page),offset+at)) return -1;
        for (size_t i = 0; i < sizeof(page); i++) if (page[i] != 0xff) return -1;
    }
    return 0;
}

/* Writes BLOCK over SLOT and reads it back, or with NULL only erases it. A
 * failed write leaves the slot erased. */
static int slot_write(unsigned slot, const unsigned char *block)
{
    loff_t offset;
    int fd = gpt_open(slot,1,&offset);
    if (fd < 0) return -1;
    /* MTD character writes are synchronous; mtdchar has no fsync method. */
    int rc = erase_slot(fd,offset);
    for (unsigned at = 0; block && !rc && at < SD_GPT_BLOCK; at += 2048) {
        unsigned char check[2048];
        unsigned blank = 1;
        for (unsigned i = 0; i < 2048; i++) blank &= block[at+i] == 0xff;
        rc = (!blank && write_exact(fd,block+at,2048,offset+at)) ||
             p1_read_checked(fd,check,2048,offset+at) || memcmp(check,block+at,2048);
    }
    if (rc && erase_slot(fd,offset))
        fprintf(stderr,SD_LABEL ": GPT slot %u cannot be written or erased; keep the unit powered: it may not boot\n",slot);
    close(fd);
    return rc ? -1 : 0;
}

#ifdef SD_FACTORY_GPT
/* A unit with no table: the factory record goes to gpt0, selecting BANK (the
 * one stock runs from), and gpt1 is erased, as shipped. An install does this
 * before it writes the other bank, so a power cut from then on boots stock by
 * a table and not by what the boot chain does without one. A failed write
 * leaves gpt0 erased again. */
static int factory_table(unsigned bank)
{
    unsigned char records[2][AR9311_GPT_BYTES];
    unsigned slot, current;
    unsigned char *block = malloc(SD_GPT_BLOCK);
    if (!block) return -1;
    memset(block,0xff,SD_GPT_BLOCK);
    memset(block,0,SD_FACTORY_GPT_BYTES);
    memcpy(block,sd_factory_gpt,sizeof(sd_factory_gpt));
    sd_make_record(block,0,0,bank,sd_generation(block));
    int rc = !ar9311_gpt_valid(block,0) || !sd_entries(block,&current) || current != bank ||
             slot_write(0,block) || p1_gpt_read(records,&slot,&current) || slot || current != bank;
    free(block);
    if (rc) return -1;
    /* All of gpt1: the zeros can fill it, and fpvOS up to 2026.12.beta2 wants
     * every page of it erased. What is left there does not stop the boot. */
    loff_t offset;
    int fd = gpt_open(1,1,&offset);
    if (fd >= 0) {
        for (loff_t end = (offset/SD_GPT_SLOT+1)*SD_GPT_SLOT; offset < end; offset += SD_GPT_BLOCK)
            if (!ioctl(fd,MEMGETBADBLOCK,&offset)) erase_slot(fd,offset);
        close(fd);
    }
    return p1_gpt_read(records,&slot,&current) || slot || current != bank ? -1 : 0;
}
#endif

/* The booted record is never erased before another valid one with a higher
 * generation has been written and read back, so a power cut at any point leaves
 * a valid table: the old selection or the new one. (A cut in the middle of a
 * page can still leave that page unreadable, which stops the SPL: keep the
 * power on, as for stock's own updater.)
 *
 * The switch ends as a unit ships, one record in gpt0 and gpt1 erased,
 * whichever slot stock left it in: fpvOS up to 2026.12.beta2 reads gpt0 only,
 * so an older recovery or a downgrade still finds the table. From gpt0 it
 * therefore goes by way of gpt1. The rest of the record's block (stock keeps
 * a table after the record) carries over byte for byte. */
int p1_select_bank(unsigned bank)
{
    unsigned char records[2][AR9311_GPT_BYTES];
    unsigned slot, current;
    char why[96];
    if (bank > 1 || p1_gpt_read(records,&slot,&current)) return -1;
#ifdef SD_FACTORY_GPT
    if (slot == SD_NO_SLOT && factory_table(current)) return -1;
    if (slot == SD_NO_SLOT && p1_gpt_read(records,&slot,&current)) return -1;
#endif
    if (current == bank) return 0;
    unsigned from = slot, generation = sd_generation(records[slot]);
    if (generation >= UINT32_MAX-1) return -1;

    unsigned char *now = malloc(2*SD_GPT_BLOCK), *next = now ? now+SD_GPT_BLOCK : NULL;
    loff_t offset;
    int fd = now ? gpt_open(slot,0,&offset) : -1;
    int rc = fd < 0 || p1_read_checked(fd,now,SD_GPT_BLOCK,offset) || memcmp(now,records[slot],AR9311_GPT_BYTES);
    if (fd >= 0) close(fd);

    if (!rc && !slot) {
        memcpy(next,now,SD_GPT_BLOCK);
        sd_make_record(next,0,1,bank,++generation);
        memcpy(records[1],next,AR9311_GPT_BYTES);
        rc = !sd_layout(records,&slot,&current,why,sizeof(why)) || slot != 1 || current != bank ||
             slot_write(1,next) || p1_gpt_read(records,&slot,&current) || slot != 1 || current != bank;
    }
    if (!rc) {
        memcpy(next,now,SD_GPT_BLOCK);
        sd_make_record(next,from,0,bank,++generation);
        memcpy(records[0],next,AR9311_GPT_BYTES);
        rc = !sd_layout(records,&slot,&current,why,sizeof(why)) || slot || current != bank;
        /* gpt1 selects the bank by itself until gpt0 is whole again; if gpt0
         * cannot be written, what gpt1 says is what counts. */
        if (!rc && !slot_write(0,next) && !p1_gpt_read(records,&slot,&current) && !slot && current == bank)
            slot_write(1,NULL);
    }
    free(now);
    if (!rc) rc = p1_gpt_read(records,&slot,&current) || current != bank;
    return rc ? -1 : 0;
}

int p1_flash_image(unsigned bank, unsigned index, const char *path, int writing)
{
    if (bank > 1 || index > 1) return -1;
    unsigned number, size = index ? 0x60000 : 0x600000;
    int ro = p1_mtd(index ? p1_dtb_part(bank) : p1_kernel_part(bank),
                    index ? p1_dtb_offset(bank) : p1_kernel_offset(bank),size,&number);
    if (ro < 0) return -1;
    int fd = writing ? writable(ro,number) : ro;
    if (writing) close(ro);
    if (fd < 0) return -1;
    int in = open(path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);
    struct stat st; int rc = -1;
    if (in < 0 || fstat(in,&st) || !S_ISREG(st.st_mode) || st.st_size <= 0 || st.st_size > size) goto done;
    unsigned capacity = 0;
    for (loff_t off = 0; off < size; off += 0x20000) {
        int bad = ioctl(fd,MEMGETBADBLOCK,&off);
        if (bad < 0) goto done;
        if (!bad) capacity += 0x20000;
    }
    if ((uint64_t)st.st_size > capacity) goto done;
    unsigned char *data = malloc(0x40000);
    if (!data) goto done;
    size_t consumed = 0;
    rc = 0;
    for (loff_t off = 0; off < size && consumed < (size_t)st.st_size; off += 0x20000) {
        int bad = ioctl(fd,MEMGETBADBLOCK,&off);
        if (bad < 0) { rc = -1; break; }
        if (bad) continue;
        size_t n = st.st_size-consumed;
        if (n > 0x20000) n = 0x20000;
        memset(data,0xff,0x20000);
        if (p1_exact(in,data,n,consumed)) { rc = -1; break; }
        if (writing) {
            struct erase_info_user erase = {.start=off,.length=0x20000};
            if (ioctl(fd,MEMERASE,&erase) || write_exact(fd,data,0x20000,off)) { rc = -1; break; }
        }
        if (p1_read_checked(fd,data+0x20000,writing ? 0x20000 : n,off) ||
            memcmp(data,data+0x20000,writing ? 0x20000 : n)) { rc = -1; break; }
        consumed += n;
    }
    free(data);
    if (consumed != (size_t)st.st_size) rc = -1;
done:
    if (in >= 0) close(in);
    close(fd);
    return rc ? -1 : 0;
}

/* What BANK's kernel partition holds, from its first good block: 1 the fpvOS
 * kernel (P1_KERNEL_NAME in its uImage header), 0 another OTRA/uImage kernel
 * (stock's: SPL boots nothing else), -1 none, or a header ECC cannot read. */
int p1_kernel_kind(unsigned bank)
{
    unsigned number; unsigned char header[128];
    if (bank > 1) return -1;
    int fd = p1_mtd(p1_kernel_part(bank),p1_kernel_offset(bank),0x600000,&number);
    if (fd < 0) return -1;
    int kind = -1;
    for (loff_t off = 0; off < 0x600000; off += 0x20000) {
        int bad = ioctl(fd,MEMGETBADBLOCK,&off);
        if (bad < 0) break;
        if (bad) continue;
        if (!p1_read_checked(fd,header,sizeof(header),off) && !memcmp(header,"OTRA",4) &&
            fpvos_get_be32(header+64) == 0x27051956)
            kind = !memcmp(header+96,P1_KERNEL_NAME,sizeof(P1_KERNEL_NAME));
        break;
    }
    close(fd);
    return kind;
}
