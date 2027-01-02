/* SPDX-License-Identifier: GPL-2.0-or-later */
#define _GNU_SOURCE
#include "draco-lite-air.h"
#include "board.h"
#include "bootstrap.h"
#include "ar9311-banks.h"
#include "ar9311-root.h"
#include "fpvos-bundle.h"
#include "layout.h"
#include <dirent.h>
#include <mtd/mtd-user.h>
#include <sys/ioctl.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/wait.h>
#include <linux/magic.h>
#include <unistd.h>

/* Where a boot leaves the root for the recovery init: rootfs.squashfs, a link
 * to the block device over the root in the bundle volume, and
 * installed-sha256. A host test points it into its own directory. */
#ifndef DRACO_LITE_AIR_ROOT
#define DRACO_LITE_AIR_ROOT "/run/fpvos-root"
#endif

static int execute(const char *program, const char *argv0, const char *a, const char *b)
{
    pid_t pid = fork(); int status;
    if (!pid) { execlp(program,argv0,a,b,(char *)NULL); _exit(127); }
    if (pid < 0) return -1;
    while (waitpid(pid,&status,0) < 0) if (errno != EINTR) return -1;
    return WIFEXITED(status) && !WEXITSTATUS(status) ? 0 : -1;
}

static int regular(const char *path)
{
    struct stat st;
    return !lstat(path,&st) && S_ISREG(st.st_mode) && !st.st_uid;
}

static void remove_images(const char *directory)
{
    for (unsigned i = 0; i < fpvos_board.counts[0]; i++) {
        char path[1024]; snprintf(path,sizeof(path),"%s/%s",directory,fpvos_board.names[i]); unlink(path);
    }
    rmdir(directory);
}

/* The bundle's header, each image's SHA-256 and the root's squashfs
 * superblock (fpvos-update-verify, through images.c). */
static int verify(const char *package, const char *directory)
{
    /* Self-exec: the verify entry is this same multicall binary, and
     * /usr/libexec/fpvos-update-verify exists neither on stock nor in the
     * bootstrap's RAM root. */
    return mkdir(directory,0700) || execute("/proc/self/exe","fpvos-update-verify",package,directory) ? -1 : 0;
}

/* What the last install put in bank BANK's bundle volume: the bundle's SHA-256
 * and its header's CRC, "<sha256> <crc32 hex>", in the settings volume. A boot
 * reads the header, not the whole bundle, and reports this hash as what is
 * installed. One record per bank: with fpvOS on both, each keeps its own. */
static void installed_path(unsigned bank, char path[256])
{
    snprintf(path,256,"%s/fpvos-installed-%u",DRACO_LITE_AIR_STATE,bank);
}

/* The clean flag with the state volume already mounted: action 1 sets it, 0
 * consumes it (10: it was set). */
static int clean_flag_mounted(int action)
{
    const char *path = DRACO_LITE_AIR_STATE "/fpvos-update-clean";
    char value[16]; int rc = 0;
    if (action == 1) rc = draco_lite_air_atomic(path,"1\n",2,0600);
    else if (access(path,F_OK) == 0) {
        if (!regular(path) || draco_lite_air_read(path,value,sizeof(value)) || strcmp(value,"1")) rc = -1;
        else if (unlink(path)) rc = -1;
        else rc = 10;
    } else if (errno != ENOENT) rc = -1;
    return rc;
}

static int clean_flag(int action)
{
    if (draco_lite_air_state_mount()) return -1;
    int rc = clean_flag_mounted(action);
    sync();
    if (draco_lite_air_state_unmount()) rc = -1;
    return rc;
}

static int installed_write(unsigned bank, const char *sha, unsigned crc)
{
    char text[80], path[256];
    snprintf(text,sizeof(text),"%s %08x\n",sha,crc);
    installed_path(bank,path);
    if (draco_lite_air_state_mount()) return -1;
    int rc = draco_lite_air_atomic(path,text,strlen(text),0600);
    sync();
    if (draco_lite_air_state_unmount()) rc = -1;
    return rc;
}

/* Before anything is written to the bank: its record goes first, so a bank
 * that is half written can never pass a boot's check, whatever selects it. */
static int installed_remove(unsigned bank)
{
    char path[256];
    installed_path(bank,path);
    if (draco_lite_air_state_mount()) return -1;
    int rc = unlink(path) && errno != ENOENT ? -1 : 0;
    sync();
    if (draco_lite_air_state_unmount()) rc = -1;
    return rc;
}

static int installed_read_mounted(unsigned bank, char sha[65], unsigned *crc)
{
    char text[128], path[256];
    installed_path(bank,path);
    if (!regular(path) || draco_lite_air_read(path,text,sizeof(text)) || strlen(text) != 73 ||
        strspn(text,"0123456789abcdef") != 64 || text[64] != ' ' ||
        strspn(text+65,"0123456789abcdef") != 8) return -1;
    memcpy(sha,text,64); sha[64] = 0;
    *crc = (unsigned)strtoul(text+65,NULL,16);
    return 0;
}

static int remove_stock_hook(void)
{
    if (draco_lite_air_state_mount()) return -1;
    int rc = 0; char value[256];
    if (access(DRACO_LITE_AIR_FLAG,F_OK) == 0) {
        if (!regular(DRACO_LITE_AIR_FLAG) || draco_lite_air_read(DRACO_LITE_AIR_FLAG,value,sizeof(value)) ||
            (strcmp(value,"web:/usrdata/fpvos-boot/boot.sh") && strcmp(value,"web:/usrdata/fpvos-boot/clean.sh"))) rc = -1;
        else rc = unlink(DRACO_LITE_AIR_FLAG);
    } else if (errno != ENOENT) rc = -1;
    sync();
    if (draco_lite_air_state_unmount()) rc = -1;
    return rc;
}

/* What each bank holds (ar9311-banks.h), which bank the unit boots, and
 * whether stock is what runs. Asked before anything is selected or written. */
static int banks(int *stock_runtime, unsigned *active, struct ar9311_bank held[2])
{
    *stock_runtime = draco_lite_air_stock();
    if (*stock_runtime < 0 || draco_lite_air_active_bank(active)) return -1;
    for (unsigned i = 0; i < 2; i++) {
        held[i].bundle = draco_lite_air_bundle_present(i);
        held[i].kernel = draco_lite_air_kernel_kind(i);
    }
    return 0;
}

static const char *holding(const struct ar9311_bank *b)
{
    return ar9311_bank_fpvos(b) ? "its fpvOS" : ar9311_bank_stock(b) ? "its stock" : "what it holds";
}

/* The bank an install writes: the booted fpvOS bank in place, else the bank
 * booted stock does not run from (ar9311_install_bank). The other bank keeps
 * what it holds and is selected while the target is written, so a power cut
 * boots it. */
static int target_bank(unsigned *target)
{
    unsigned active; int stock_runtime; struct ar9311_bank held[2];
    if (banks(&stock_runtime,&active,held)) return -1;
    switch (ar9311_install_bank(stock_runtime,active,held,target)) {
    case AR9311_CHOSEN: break;
    case AR9311_UNUSABLE:
        fprintf(stderr,"Draco Lite Air: bank %u's bundle volume cannot be used; nothing was changed%s\n",*target,
                *target == active && !stock_runtime ? " (it holds the booted fpvOS: boot into update mode)" : "");
        return -1;
    default:
        fprintf(stderr,"Draco Lite Air: booted bank %u holds neither fpvOS nor an intact stock system; "
                "which bank keeps stock cannot be told, so nothing was changed\n",active);
        return -1;
    }
    fprintf(stderr,"Draco Lite Air: booted bank %u; installing on bank %u, bank %u keeps %s\n",active,*target,
            *target ^ 1,holding(&held[*target ^ 1]));
    return 0;
}

/* The bank that holds stock (ar9311_stock_bank). */
static int stock_bank(unsigned *bank)
{
    unsigned active; int stock_runtime; struct ar9311_bank held[2];
    if (banks(&stock_runtime,&active,held)) return -1;
    if (ar9311_stock_bank(stock_runtime,active,held,bank) != AR9311_CHOSEN) {
        fprintf(stderr,"Draco Lite Air: neither bank holds an intact stock system; there is no stock bank to select\n");
        return -1;
    }
    return 0;
}

static int transaction(const char *source)
{
    char directory[] = DRACO_LITE_AIR_WORK "/transaction.XXXXXX", package[512], images[512], readback[512], path[1024];
    char before[65], after[65]; unsigned char header[512]; int rc = -1, fd = -1;
    if (!mkdtemp(directory)) return -1;
    snprintf(package,sizeof(package),"%s/package.fwu",directory);
    snprintf(images,sizeof(images),"%s/images",directory);
    snprintf(readback,sizeof(readback),"%s/readback.fwu",directory);
    if (fpvos_bootstrap_copy_limit(source,package,0400,fpvos_board.bundle_limits[0]) || verify(package,images) || draco_lite_air_hash(package,before) ||
        (fd = open(package,O_RDONLY|O_CLOEXEC|O_NOFOLLOW)) < 0) goto done;
    int got = draco_lite_air_exact(fd,header,sizeof(header),0);
    close(fd);
    if (got) goto done;
    /* Select the bank that is not written before modifying the target. Power
     * loss during installation then boots what it holds (stock); only verified
     * images select the target. No change to environment/U-Boot selection or
     * factory contents. */
    unsigned bank;
    if (target_bank(&bank) || remove_stock_hook() || draco_lite_air_select_bank(bank ^ 1) || installed_remove(bank)) goto done;
    for (unsigned i = 0; i < 2; i++) {
        snprintf(path,sizeof(path),"%s/%s",images,fpvos_board.names[i]);
        if (draco_lite_air_flash_image(bank,i,path,1)) goto done;
    }
    remove_images(images);
    /* The record goes last, after the readback: a boot trusts the header CRC
     * it names, so it may only name a bundle read back whole from flash. */
    if (draco_lite_air_bundle_write(bank,package) || draco_lite_air_bundle_read(bank,readback) || draco_lite_air_hash(readback,after) || strcmp(before,after) ||
        installed_write(bank,before,fpvos_get_le32(header+508))) goto done;
    int flag = clean_flag(0);
    if (flag < 0 || draco_lite_air_select_bank(bank)) goto done;
    printf("Verified kernel, DTB and UBI root; fpvOS bank %u selected\n",bank);
    rc = 0;
 done:
    remove_images(images); unlink(package); unlink(readback); rmdir(directory);
    return rc;
}

static int save(const char *path, const void *data, size_t size)
{
    int fd = open(path,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600), rc = fd < 0;
    if (fd >= 0) {
        const unsigned char *p = data;
        while (size && !rc) {
            ssize_t n = write(fd,p,size);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) rc = 1; else { p += n; size -= n; }
        }
        if (close(fd)) rc = 1;
    }
    return rc ? -1 : 0;
}

/* The root is mounted where it lies in the booted bank's bundle volume, as on
 * the SteadyDigital, so a boot reads only what proves the bundle is the one
 * installed there and fits this kernel: the header (CRC as recorded at
 * install), the DTB (hash, and the same as the bank's dtb), the kernel's
 * first 4 KiB (its image headers, with the data CRC, the same as the bank's
 * kernel) and the root's superblock. The whole bundle was hashed and read
 * back from flash when it was installed. Anything else leaves the recovery
 * running, with nothing held: an install to this bank still works. */
static int boot(void)
{
    char sha[65], hash[65], node[64], device[64], path[1024];
    unsigned crc, bank;
    if (draco_lite_air_state_mount()) return -1;
    int rc = clean_flag_mounted(0);
    /* The root comes from the bank SPL booted, and must match its kernel and DTB. */
    if (!rc && draco_lite_air_active_bank(&bank)) rc = -1;
    else if (!rc && installed_read_mounted(bank,sha,&crc)) {
        fprintf(stderr,"Draco Lite Air: no install record for bank %u\n",bank);
        rc = -1;
    }
    sync();
    if (draco_lite_air_state_unmount()) rc = -1;
    if (rc) return rc;

    uint64_t capacity;
    unsigned char header[512], head[4096], superblock[AR9311_ROOT_SUPERBLOCK], *dtb = NULL;
    int fd = draco_lite_air_bundle_open(bank,&capacity,node), attached = 0;
    if (fd < 0) return -1;
    rc = -1;
    /* A dynamic volume keeps no length of its last update: the header says
     * how long the bundle is, and it must fit. */
    if (draco_lite_air_exact(fd,header,sizeof(header),0) || fpvos_get_le32(header+16) > capacity ||
        !fpvos_bundle_header_valid(header,fpvos_get_le32(header+16)) ||
        fpvos_get_le32(header+88) || fpvos_get_le32(header+508) != crc) {
        fprintf(stderr,"Draco Lite Air: bank %u's bundle volume does not hold the bundle installed there\n",bank);
        goto done;
    }
    uint32_t kernel = fpvos_get_le32(FPVOS_BUNDLE_ENTRY(header,0)+32),
             tree = fpvos_get_le32(FPVOS_BUNDLE_ENTRY(header,1)+32),
             root = fpvos_get_le32(FPVOS_BUNDLE_ENTRY(header,2)+32);
    size_t first = kernel < sizeof(head) ? kernel : sizeof(head);
    if (mkdir(DRACO_LITE_AIR_ROOT,0700) || !(dtb = malloc(tree))) goto done;
    snprintf(path,sizeof(path),"%s/kernel-head",DRACO_LITE_AIR_ROOT);
    if (draco_lite_air_exact(fd,head,first,512) || save(path,head,first) || draco_lite_air_flash_image(bank,0,path,0)) goto done;
    unlink(path);
    snprintf(path,sizeof(path),"%s/%s",DRACO_LITE_AIR_ROOT,fpvos_board.names[1]);
    if (draco_lite_air_exact(fd,dtb,tree,512+(off_t)kernel) || !fpvos_board_image_valid(1,dtb,tree,0) ||
        save(path,dtb,tree) || draco_lite_air_hash(path,hash) || memcmp(hash,FPVOS_BUNDLE_ENTRY(header,1)+36,64) ||
        draco_lite_air_flash_image(bank,1,path,0)) goto done;
    unlink(path);
    off_t offset = 512+(off_t)kernel+tree;
    if (draco_lite_air_exact(fd,superblock,sizeof(superblock),offset) || !ar9311_root_valid(superblock,sizeof(superblock),root)) goto done;
    attached = 1;
    if (draco_lite_air_root_attach(fd,node,(uint64_t)offset,root,device)) goto done;
    snprintf(path,sizeof(path),"%s/%s",DRACO_LITE_AIR_ROOT,fpvos_board.names[2]);
    if (symlink(device,path)) goto done;
    snprintf(path,sizeof(path),"%s/installed-sha256",DRACO_LITE_AIR_ROOT);
    sha[64] = '\n';
    if (save(path,sha,65)) goto done;
    rc = 0;
 done:
    free(dtb);
    close(fd);
    if (rc && attached) {
        snprintf(path,sizeof(path),"%s/%s",DRACO_LITE_AIR_ROOT,fpvos_board.names[2]);
        unlink(path);
        draco_lite_air_root_release();
    }
    return rc;
}

int fpvos_stock_runtime_valid(void) { return draco_lite_air_stock() == 1; }

/* What writes the GPT or a bank runs to its end: a reboot from SSH (SIGTERM
 * to all) must not stop it between an erase and the write after it. As the
 * Ascent VRX's install. */
static void hold_signals(void)
{
    signal(SIGHUP,SIG_IGN); signal(SIGINT,SIG_IGN); signal(SIGTERM,SIG_IGN); signal(SIGPIPE,SIG_IGN);
}

/* "nand gpt": both boot-state GPT records as they are, read with no check
 * first (fpvos-diag; the preflight refuses exactly when this is wanted). */
static int print_gpt(void)
{
    DIR *d = opendir("/sys/class/mtd");
    struct dirent *e;
    char path[256], text[64], extra;
    unsigned n, number = 0;
    int found = 0;
    while (d && (e = readdir(d))) {
        if (sscanf(e->d_name,"mtd%u%c",&n,&extra) != 1) continue;
        snprintf(path,sizeof(path),"/sys/class/mtd/mtd%u/name",n);
        FILE *f = fopen(path,"r");
        if (!f) continue;
        int match = fgets(text,sizeof(text),f) && !strcmp(text,"boot-state\n");
        fclose(f);
        if (match) { number = n; found++; }
    }
    if (d) closedir(d);
    if (found != 1) { printf("boot-state: %d MTD partitions by that name\n",found); return 1; }
    snprintf(path,sizeof(path),"/dev/mtd%u",number);
    int fd = open(path,O_RDONLY|O_CLOEXEC);
    if (fd < 0) { printf("boot-state: cannot open %s\n",path); return 1; }
    static unsigned char records[2][AR9311_GPT_BYTES];
    printf("boot-state is %s\n",path);
    for (unsigned slot = 0; slot < 2; slot++) {
        loff_t offset = slot*0x40000;
        int bad = ioctl(fd,MEMGETBADBLOCK,&offset);
        ssize_t got = pread(fd,records[slot],AR9311_GPT_BYTES,offset);
        const unsigned char *g = records[slot], *h = g+512;
        char why[48];
        int valid = got == AR9311_GPT_BYTES && ar9311_gpt_valid(g,slot);
        if (!valid) draco_lite_air_gpt_problem(g,slot,why,sizeof(why));
        printf("record %u @0x%x: %s%s%s%s\n",slot,slot*0x40000,valid ? "valid" : "INVALID",
               valid ? "" : " (",valid ? "" : (got == AR9311_GPT_BYTES ? why : "read failed"),valid ? "" : ")");
        if (bad) printf("  in a bad block (%d)\n",bad);
        if (got != AR9311_GPT_BYTES) { memset(records[slot],0xff,AR9311_GPT_BYTES); continue; }
        if (memcmp(h,"EFI PART",8)) continue;
        printf("  generation %u  lba my 0x%llx alt 0x%llx usable 0x%llx-0x%llx entries 0x%llx x%u\n",
               (unsigned)fpvos_get_le32(h+20),(unsigned long long)fpvos_get_le64(h+24),(unsigned long long)fpvos_get_le64(h+32),
               (unsigned long long)fpvos_get_le64(h+40),(unsigned long long)fpvos_get_le64(h+48),
               (unsigned long long)fpvos_get_le64(h+72),(unsigned)fpvos_get_le32(h+80));
        for (unsigned i = 0; i < 128; i++) {
            const unsigned char *x = g+1024+128*i;
            int zero = 1, erased = 1;
            for (unsigned j = 0; j < 128; j++) { zero &= !x[j]; erased &= x[j] == 0xff; }
            if (zero || erased) continue;
            char name[37] = {0};
            for (unsigned j = 0; j < 36; j++) name[j] = x[57+2*j] ? '?' : (char)x[56+2*j];
            printf("  %3u %-12s 0x%08llx-0x%08llx flags 0x%llx\n",i,name,
                   (unsigned long long)fpvos_get_le64(x+32)*512,(unsigned long long)(fpvos_get_le64(x+40)+1)*512,
                   (unsigned long long)fpvos_get_le64(x+48));
        }
    }
    close(fd);
    char why[160];
    unsigned record, bank;
    if (draco_lite_air_layout_why(records,&record,&bank,why,sizeof(why)))
        printf("layout: accepted, record %u, booting bank %u\n",record,bank);
    else
        printf("layout: refused: %s\n",why);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 2 || geteuid()) return 2;
    umask(077);
    if (mkdir(DRACO_LITE_AIR_WORK,0700) && errno != EEXIST) return 1;
    struct stat st; struct statfs fs;
    if (lstat(DRACO_LITE_AIR_WORK,&st) || !S_ISDIR(st.st_mode) || st.st_uid || (st.st_mode&077) ||
        statfs(DRACO_LITE_AIR_WORK,&fs) || fs.f_type != TMPFS_MAGIC) return 1;
    int lock = open(DRACO_LITE_AIR_WORK "/storage.lock",O_CREAT|O_RDWR|O_NOFOLLOW|O_CLOEXEC,0600);
    if (lock < 0 || flock(lock,LOCK_EX|LOCK_NB)) return 1;
    int rc = -1;
    if (!strcmp(argv[1],"gpt") && argc == 2) { rc = print_gpt(); goto done; }
    /* What a boot attached for a root that then did not mount (the recovery
     * init, after a failed mount): never on stock, never a mounted root. */
    if (!strcmp(argv[1],"release") && argc == 2) { rc = draco_lite_air_stock() == 0 ? draco_lite_air_root_release() : -1; goto done; }
    if (draco_lite_air_preflight()) goto done;
    if (!strcmp(argv[1],"preflight") && argc == 2) {
        puts("Draco Lite Air NAND layout verified; stock bank and factory contents preserved"); rc = 0;
    } else if (!strcmp(argv[1],"install") && argc == 3) {
        if (!regular(DRACO_LITE_AIR_WORK "/clean")) goto done;
        hold_signals();
        const char *starting = "0 3 verifying and installing\n";
        if (draco_lite_air_atomic(DRACO_LITE_AIR_WORK "/status",starting,strlen(starting),0600)) goto done;
        rc = transaction(argv[2]);
        const char *finished = rc ? "0 -1 installation failed; inspect bank selection\n" :
                                    "100 4 verified direct NAND installation\n";
        if (draco_lite_air_atomic(DRACO_LITE_AIR_WORK "/status",finished,strlen(finished),0600)) rc = -1;
    } else if (!strcmp(argv[1],"boot") && argc == 2 && draco_lite_air_stock() == 0) {
        rc = boot();
    } else if (!strcmp(argv[1],"clean") && argc == 2 && draco_lite_air_stock() == 0) {
        rc = clean_flag(1);
    } else if (!strcmp(argv[1],"stock") && argc == 2) {
        unsigned bank;
        hold_signals();
        rc = stock_bank(&bank) || remove_stock_hook() || draco_lite_air_select_bank(bank);
    }
 done:
    if (rc && rc != 10) fprintf(stderr,"P1 %s failed\n",argv[1]);
    close(lock);
    return rc == 10 ? 10 : rc ? 1 : 0;
}
