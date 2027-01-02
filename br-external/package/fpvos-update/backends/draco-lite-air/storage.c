/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Draco Lite Air fixed-layout UBI storage, either bank. Factory contents are never written;
 * which bank an install may write is decided in nand.c. */
#define _GNU_SOURCE
#include "draco-lite-air.h"
#include "layout.h"
#include "board.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/loop.h>
#include <mtd/mtd-user.h>
#include <mtd/ubi-user.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <sys/wait.h>
#include <unistd.h>

static int stock;
/* The stock firmware the stock bootstrap runs on: sdk_version.json's product
 * and the versions it was tested on (a backend's config.h may name others). */
#ifndef DRACO_LITE_AIR_STOCK_PRODUCT
/* Every stock Draco Lite Air release surveyed (2.0.0 B02 LITE+ and 2.0.0 B01
 * TURBO on the bench unit, and 2.1.0 B01 LITE+ on hardware V1.1): the same
 * boot arguments and NAND map, verified from the live unit and its
 * full-flash backup. Quoted as sdk_version.json has them - B02 and V2.1.0 say
 * HGLRC_AirTurbo_..., B01 says HGLRC_TURBO_... - so a longer version never
 * matches. The product differs between them: P1_SKY for the 2.0.0 builds,
 * A1_SKY for V2.1.0's; the Draco A2 Pro Air's product is A1_SKY too, but its
 * versions never match here. */
#define DRACO_LITE_AIR_STOCK_PRODUCT "\"P1_SKY\""
#define DRACO_LITE_AIR_STOCK_PRODUCT_ALT "\"A1_SKY\""
#define DRACO_LITE_AIR_STOCK_VERSIONS { "\"HGLRC_AirTurbo_V2.0.0B02\"", "\"HGLRC_AirTurbo_V2.1.0B01\"", "\"HGLRC_TURBO_V2.0.0B01\"" }
#endif
static const char stock_map[] = "mtdparts=spi32766.1:256k@0(spl0),256k(spl1),256k(spl2),256k(spl3),256k(gpt0),256k(gpt1),512K(vendor),6M(factory),384K(env0),384K(env1),768K(uboot0),768K(uboot1),6M(kernel0),6M(kernel1),384K(dtb0),384K(dtb1),45M(userapp0),45M(userapp1),6M(usr_data),6M(usr_log)";

int draco_lite_air_read(const char *path, char *text, size_t size)
{
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) return -1;
    ssize_t n = read(fd, text, size-1);
    close(fd);
    if (n <= 0 || (size_t)n >= size-1) return -1;
    text[n] = 0;
    while (n > 0 && text[n-1] == '\n') text[--n] = 0;
    return 0;
}

int draco_lite_air_exact(int fd, void *buffer, size_t size, off_t offset)
{
    unsigned char *p = buffer;
    while (size) {
        ssize_t n = pread(fd, p, size, offset);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        p += n; size -= n; offset += n;
    }
    return 0;
}

/* mtdchar returns the data even where ECC could not correct it, so a plain
 * read cannot tell. Compare the partition's ECC failure count around each
 * read that decides or verifies a write: the SPL stops at a GPT page it
 * cannot read, and loads kernel/DTB as they are. */
int draco_lite_air_read_checked(int fd, void *buffer, size_t size, off_t offset)
{
    struct mtd_ecc_stats before, after;
    if (ioctl(fd, ECCGETSTATS, &before) || draco_lite_air_exact(fd, buffer, size, offset) ||
        ioctl(fd, ECCGETSTATS, &after)) return -1;
    return after.failed == before.failed ? 0 : -1;
}

int draco_lite_air_copy_n(int in, int out, size_t size)
{
    unsigned char buffer[16384];
    while (size) {
        ssize_t n = read(in, buffer, size < sizeof(buffer) ? size : sizeof(buffer));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        size_t done = 0;
        while (done < (size_t)n) {
            ssize_t w = write(out, buffer+done, n-done);
            if (w < 0 && errno == EINTR) continue;
            if (w <= 0) return -1;
            done += w;
        }
        size -= n;
    }
    return 0;
}

int draco_lite_air_hash(const char *path, char hash[65])
{
    int fds[2], status;
    if (pipe2(fds, O_CLOEXEC)) return -1;
    pid_t pid = fork();
    if (!pid) {
        if (dup2(fds[1], 1) < 0) _exit(127);
        close(fds[0]); close(fds[1]);
        execlp("sha256sum", "sha256sum", path, (char *)NULL);
        _exit(127);
    }
    close(fds[1]);
    if (pid < 0) { close(fds[0]); return -1; }
    size_t size = 0;
    while (size < 64) {
        ssize_t n = read(fds[0], hash+size, 64-size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        size += n;
    }
    char discard[256];
    while (read(fds[0], discard, sizeof(discard)) > 0) {}
    close(fds[0]);
    while (waitpid(pid, &status, 0) < 0) if (errno != EINTR) return -1;
    hash[64] = 0;
    return size == 64 && strspn(hash,"0123456789abcdef") == 64 &&
           WIFEXITED(status) && !WEXITSTATUS(status) ? 0 : -1;
}

static int token(const char *line, const char *word)
{
    size_t n = strlen(word);
    const char *p = strstr(line, word);
    return p && (p == line || p[-1] == ' ') && (!p[n] || p[n] == ' ');
}

int draco_lite_air_stock(void)
{
    char model[128], cmdline[4096], version[1024];
    struct utsname u;
    if (draco_lite_air_read("/proc/device-tree/model", model, sizeof(model)) || uname(&u)) return -1;
    /* fpvOS on this board: its device tree's model (any unit's, for a
     * backend covering several). */
    if ((!strcmp(model,DRACO_LITE_AIR_MODEL)
#ifdef DRACO_LITE_AIR_MODEL_ALT
         || !strcmp(model,DRACO_LITE_AIR_MODEL_ALT)
#endif
#ifdef DRACO_LITE_AIR_MODEL_ALT2
         || !strcmp(model,DRACO_LITE_AIR_MODEL_ALT2)
#endif
#ifdef DRACO_LITE_AIR_MODEL_ANY
         || !strcmp(model,DRACO_LITE_AIR_MODEL_ANY)     /* its RAM recovery on a stock unit */
#endif
        ) && !strncmp(u.release,"6.18.",5)) return 0;
    if (!DRACO_LITE_AIR_STOCK_BOOTSTRAP) return -1;
    /* Stock runs from either bank's userapp (mtd17 bank 0, mtd18 bank 1): a
     * vendor update may have left it on either. Its mounted root (ubiblock) is
     * never an install target - volume() refuses a volume in use. */
    if (strcmp(model,"Artosyn, Proxima Development Board") || strcmp(u.release,"4.9.38") ||
        draco_lite_air_read("/proc/cmdline",cmdline,sizeof(cmdline)) || !token(cmdline,stock_map) ||
        !(token(cmdline,"ubi.mtd=17,2048") || token(cmdline,"ubi.mtd=18,2048")) ||
        !token(cmdline,"root=/dev/ubiblock0_0")) return -1;
    if (draco_lite_air_read("/usr/usrdata/sdk_version.json",version,sizeof(version)) &&
        draco_lite_air_read("/etc/fpvos-stock-version",version,sizeof(version))) return -1;
    if (!strstr(version,DRACO_LITE_AIR_STOCK_PRODUCT)
#ifdef DRACO_LITE_AIR_STOCK_PRODUCT_ALT
        && !strstr(version,DRACO_LITE_AIR_STOCK_PRODUCT_ALT)
#endif
        ) return -1;
    static const char *const versions[] = DRACO_LITE_AIR_STOCK_VERSIONS;
    for (unsigned i = 0; i < sizeof(versions)/sizeof(versions[0]); i++)
        if (strstr(version,versions[i])) return 1;
    return -1;
}

int draco_lite_air_mtd(const char *name, unsigned offset, unsigned size, unsigned *number)
{
    DIR *d = opendir("/sys/class/mtd");
    if (!d) return -1;
    int found = 0;
    struct dirent *e;
    char path[256], text[128], extra;
    unsigned n;
    while ((e = readdir(d))) {
        if (sscanf(e->d_name,"mtd%u%c",&n,&extra) != 1) continue;
        snprintf(path,sizeof(path),"/sys/class/mtd/mtd%u/name",n);
        if (draco_lite_air_read(path,text,sizeof(text)) || strcmp(text,name)) continue;
        if (found++) { closedir(d); fprintf(stderr,"MTD partition %s twice\n",name); return -1; }
        *number = n;
        snprintf(path,sizeof(path),"/sys/class/mtd/mtd%u/offset",n);
        if (draco_lite_air_read(path,text,sizeof(text))) {
            if (!stock) { closedir(d); fprintf(stderr,"%s: no offset in sysfs\n",name); return -1; }
        } else if (strtoul(text,NULL,0) != offset) {
            closedir(d); fprintf(stderr,"%s at %s, not 0x%x\n",name,text,offset); return -1;
        }
    }
    closedir(d);
    if (!found) { fprintf(stderr,"no MTD partition %s\n",name); return -1; }
    snprintf(path,sizeof(path),"/dev/mtd%u",*number);
    int fd = open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    struct mtd_info_user info;
    if (fd < 0) { fprintf(stderr,"%s: cannot open %s\n",name,path); return -1; }
    if (ioctl(fd,MEMGETINFO,&info) || info.type != MTD_NANDFLASH || info.size != size ||
        info.erasesize != 0x20000 || info.writesize != 2048 || info.oobsize != 128) {
        fprintf(stderr,"%s: size 0x%x block 0x%x page %u oob %u type %u\n",name,
                (unsigned)info.size,(unsigned)info.erasesize,(unsigned)info.writesize,(unsigned)info.oobsize,(unsigned)info.type);
        close(fd); return -1;
    }
    return fd;
}

int draco_lite_air_gpt_read(unsigned char gpt[2][AR9311_GPT_BYTES])
{
    unsigned n;
    for (unsigned i = 0; i < 2; i++) {
        int fd = draco_lite_air_mtd(stock ? (i ? "gpt1" : "gpt0") : "boot-state",
                     stock ? 0x100000 + i*0x40000 : 0x100000, stock ? 0x40000 : 0x80000, &n);
        if (fd < 0) return -1;
        loff_t offset = stock ? 0 : i*0x40000;
        int bad = ioctl(fd,MEMGETBADBLOCK,&offset);
        int rc = bad || draco_lite_air_read_checked(fd,gpt[i],AR9311_GPT_BYTES,offset);
        close(fd);
        if (rc) {
            if (!bad) fprintf(stderr,"GPT record %u: uncorrectable ECC error\n",i);
            else fprintf(stderr,"GPT record %u: in a bad block\n",i);
            return -1;
        }
    }
    char why[160];
    if (draco_lite_air_layout_why(gpt,NULL,NULL,why,sizeof(why))) return 0;
    fprintf(stderr,"%s\n",why);
    return -1;
}

/* The bank the unit boots (0 or 1). */
int draco_lite_air_active_bank(unsigned *bank)
{
    unsigned char gpt[2][AR9311_GPT_BYTES];
    if (draco_lite_air_gpt_read(gpt)) return -1;
    return draco_lite_air_layout(gpt,NULL,bank) ? 0 : -1;
}

int draco_lite_air_preflight(void)
{
    stock = draco_lite_air_stock();
    if (stock < 0) {
        char model[128] = "?";
        struct utsname u;
        draco_lite_air_read("/proc/device-tree/model",model,sizeof(model));
        if (uname(&u)) strcpy(u.release,"?");
        fprintf(stderr,"unknown runtime: %s, kernel %s\n",model,u.release);
        fprintf(stderr,"Unrecognized Draco Lite Air runtime\n");
        return -1;
    }
    unsigned char gpt[2][AR9311_GPT_BYTES];
    if (draco_lite_air_gpt_read(gpt)) { fprintf(stderr,"Unrecognized P1 partition layout/selection\n"); return -1; }
    return 0;
}

static int ubi_for(unsigned mtd_number, int attach)
{
    DIR *d = opendir("/sys/class/ubi");
    if (!d) return -1;
    int found = -1;
    struct dirent *e;
    unsigned n;
    char extra,path[256],text[128];
    while ((e = readdir(d))) {
        if (sscanf(e->d_name,"ubi%u%c",&n,&extra) != 1) continue;
        snprintf(path,sizeof(path),"/sys/class/ubi/ubi%u/mtd_num",n);
        if (draco_lite_air_read(path,text,sizeof(text))) { closedir(d); return -1; }
        if (strtoul(text,NULL,10) != mtd_number) continue;
        if (found >= 0) { closedir(d); return -1; }
        found = (int)n;
    }
    closedir(d);
    if (found >= 0 || !attach) return found;
    int fd = open("/dev/ubi_ctrl",O_RDWR|O_CLOEXEC);
    if (fd < 0) return -1;
    struct ubi_attach_req request = {.ubi_num=UBI_DEV_NUM_AUTO,.mtd_num=mtd_number,.vid_hdr_offset=2048};
    int rc = ioctl(fd,UBI_IOCATT,&request);
    close(fd);
    return rc ? -1 : request.ubi_num;
}

/* The settings volume (data), or bank BANK's bundle volume. */
static int volume(int data, unsigned bank, int writing, char node[64])
{
    unsigned number;
    if (bank > 1) return -1;
    int fd = draco_lite_air_mtd(data ? "usr_data" : draco_lite_air_root_part(bank),data ? 0x7100000 : draco_lite_air_root_offset(bank),
                 data ? 0x600000 : 0x2d00000,&number);
    if (fd < 0) return -1;
    close(fd);
    int ubi = ubi_for(number,1);
    if (ubi < 0) return -1;
    char path[256],text[128];
    snprintf(path,sizeof(path),"/sys/class/ubi/ubi%d/ro_mode",ubi);
    if (draco_lite_air_read(path,text,sizeof(text)) || strcmp(text,"0")) return -1;
    /* Both usrdata and usr_data occur on Draco Lite Air units. The MTD geometry above
     * identifies the settings partition; keep the volume-name allowlist narrow. */
    snprintf(path,sizeof(path),"/sys/class/ubi/ubi%d_0/name",ubi);
    if (draco_lite_air_read(path,text,sizeof(text)) ||
        (data ? (strcmp(text,"usrdata") && strcmp(text,"usr_data")) : strcmp(text,"userapp"))) return -1;
    snprintf(path,sizeof(path),"/sys/class/ubi/ubi%d_0/type",ubi);
    if (draco_lite_air_read(path,text,sizeof(text)) || strcmp(text,"dynamic")) return -1;
    snprintf(node,64,"/dev/ubi%d_0",ubi);
    if (!data) {
        snprintf(path,sizeof(path),"/sys/class/ubi/ubi%d_0/reserved_ebs",ubi);
        if (draco_lite_air_read(path,text,sizeof(text)) || strtoul(text,NULL,10) < (fpvos_board.bundle_limits[0] + 126975U) / 126976U) return -1;
        snprintf(path,sizeof(path),"/sys/class/ubi/ubi%d_0/usable_eb_size",ubi);
        if (draco_lite_air_read(path,text,sizeof(text)) || strcmp(text,"126976")) return -1;
        /* Kernel UBI update also refuses a volume in use, including ubiblock. */
        char block[64];
        snprintf(block,sizeof(block),"/sys/class/block/ubiblock%d_0",ubi);
        if (access(block,F_OK) == 0) return -1;
    }
    /* Stock uses asynchronous mdev hotplug after UBI_IOCATT. Wait only
     * for its character node; all layout/volume checks above still apply. */
    for (unsigned attempt = 0; attempt < 50; attempt++) {
        int result = open(node,(writing ? O_RDWR : O_RDONLY)|O_CLOEXEC|O_NOFOLLOW);
        if (result >= 0 || errno != ENOENT) return result;
        usleep(100000);
    }
    perror(node);
    return -1;
}

int draco_lite_air_bundle_read(unsigned bank, const char *destination)
{
    char node[64];
    int in = volume(0,bank,0,node);
    if (in < 0) return -1;
    unsigned char header[512];
    if (draco_lite_air_exact(in,header,sizeof(header),0) || memcmp(header,"FPVOSUP1",8)) { close(in); return -1; }
    unsigned bytes = fpvos_get_le32(header+16);
    if (bytes < 512 || bytes > fpvos_board.bundle_limits[0]) { close(in); return -1; }
    int out = open(destination,O_CREAT|O_EXCL|O_WRONLY|O_CLOEXEC|O_NOFOLLOW,0600);
    int rc = out < 0 ? -1 : draco_lite_air_copy_n(in,out,bytes);
    close(in);
    if (out >= 0) close(out);
    return rc;
}

/* The bundle volume, read-only, for a boot that mounts the root where it lies
 * (*bytes: the volume's size; a dynamic volume does not record how much its
 * last update wrote). */
int draco_lite_air_bundle_open(unsigned bank, uint64_t *bytes, char node[64])
{
    int fd = volume(0,bank,0,node);
    if (fd < 0) return -1;
    char path[128],text[64];
    snprintf(path,sizeof(path),"/sys/class/ubi/%s/data_bytes",node+5);
    if (draco_lite_air_read(path,text,sizeof(text))) { close(fd); return -1; }
    *bytes = strtoull(text,NULL,10);
    return fd;
}

static int wait_open(const char *path, int flags)
{
    for (unsigned attempt = 0; attempt < 50; attempt++) {
        int fd = open(path,flags|O_CLOEXEC|O_NOFOLLOW);
        if (fd >= 0 || errno != ENOENT) return fd;
        usleep(20000);
    }
    return -1;
}

/* A read-only block device over size bytes at offset in the bundle volume
 * (opened by draco_lite_air_bundle_open as node): UBI's own block layer (ubiblock) for
 * the volume, a loop device for the root inside it. The volume cannot be
 * updated while ubiblock holds it: a boot that fails after this releases it
 * (draco_lite_air_root_release), and a clean boot never gets here. As the SteadyDigital. */
int draco_lite_air_root_attach(int volume_fd, const char *node, uint64_t offset, uint64_t size, char device[64])
{
    struct ubi_blkcreate_req request = {0};
    char block[64];
    if (strncmp(node,"/dev/ubi",8) || ioctl(volume_fd,UBI_IOCVOLCRBLK,&request)) return -1;
    snprintf(block,sizeof(block),"/dev/ubiblock%s",node+8);
    int in = wait_open(block,O_RDONLY), rc = -1;
    if (in < 0) return -1;
    int control = open("/dev/loop-control",O_RDWR|O_CLOEXEC);
    int number = control < 0 ? -1 : ioctl(control,LOOP_CTL_GET_FREE);
    if (control >= 0) close(control);
    if (number >= 0) {
        snprintf(device,64,"/dev/loop%d",number);
        int loop = wait_open(device,O_RDONLY);
        /* No autoclear: it would detach the device when this closes it,
         * before the recovery mounts it. */
        struct loop_config config = {.fd=(unsigned)in,
            .info={.lo_offset=offset,.lo_sizelimit=size,.lo_flags=LO_FLAGS_READ_ONLY}};
        if (loop >= 0) {
            rc = ioctl(loop,LOOP_CONFIGURE,&config);
            close(loop);
        }
    }
    close(in);
    return rc ? -1 : 0;
}

/* Whether anything is mounted from a loop or ubiblock device: 1 yes (the
 * running fpvOS's root, or stock's), 0 no, -1 unknown. */
static int flash_root_mounted(void)
{
    FILE *f = fopen("/proc/mounts","r");
    if (!f) return -1;
    char line[2048], device[512];
    int mounted = 0;
    while (fgets(line,sizeof(line),f))
        if (sscanf(line,"%511s",device) == 1 &&
            (!strncmp(device,"/dev/loop",9) || !strncmp(device,"/dev/ubiblock",13))) mounted = 1;
    fclose(f);
    return mounted;
}

/* Undo draco_lite_air_root_attach for a root that is not mounted: every loop device over
 * a ubiblock device, then every ubiblock device. A boot that failed after
 * attaching must not leave its bundle volume held, or the recovery it falls
 * to refuses to install on that bank (volume()). Refused while anything is
 * mounted from either kind of device: never the running root. */
int draco_lite_air_root_release(void)
{
    if (flash_root_mounted()) {
        fprintf(stderr,"Draco Lite Air: a root from flash is mounted (or /proc/mounts unreadable); nothing released\n");
        return -1;
    }
    DIR *d = opendir("/sys/block");
    if (!d) return -1;
    int rc = 0;
    struct dirent *e;
    unsigned a, b;
    char extra, path[256], text[256];
    while ((e = readdir(d))) {
        if (sscanf(e->d_name,"loop%u%c",&a,&extra) != 1) continue;
        snprintf(path,sizeof(path),"/sys/block/loop%u/loop/backing_file",a);
        if (draco_lite_air_read(path,text,sizeof(text)) || strncmp(text,"/dev/ubiblock",13)) continue;
        snprintf(path,sizeof(path),"/dev/loop%u",a);
        int fd = open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
        if (fd < 0 || ioctl(fd,LOOP_CLR_FD,0)) rc = -1;
        if (fd >= 0) close(fd);
    }
    rewinddir(d);
    while ((e = readdir(d))) {
        if (sscanf(e->d_name,"ubiblock%u_%u%c",&a,&b,&extra) != 2) continue;
        snprintf(path,sizeof(path),"/dev/ubi%u_%u",a,b);
        int fd = open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW), removed = 0;
        /* The loop device lets go of it as its last opener closes. */
        for (unsigned attempt = 0; fd >= 0 && attempt < 50 && !removed; attempt++) {
            if (!ioctl(fd,UBI_IOCVOLRMBLK)) removed = 1;
            else if (errno == EBUSY) usleep(20000);
            else break;
        }
        if (!removed) { fprintf(stderr,"Draco Lite Air: ubiblock%u_%u stays held\n",a,b); rc = -1; }
        if (fd >= 0) close(fd);
    }
    closedir(d);
    return rc;
}

/* What bank BANK's bundle volume holds, asked before anything is selected or
 * written: 1 an fpvOS bundle, 0 anything else (stock's own userapp), -1 the
 * volume is not the expected one or cannot be written. */
int draco_lite_air_bundle_present(unsigned bank)
{
    char node[64];
    int fd = volume(0,bank,1,node);
    if (fd < 0) return -1;
    unsigned char header[512];
    int present = !draco_lite_air_exact(fd,header,sizeof(header),0) && !memcmp(header,"FPVOSUP1",8);
    close(fd);
    return present;
}

int draco_lite_air_bundle_write(unsigned bank, const char *source)
{
    int in = open(source,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
    struct stat st;
    if (in < 0) return -1;
    if (fstat(in,&st) || !S_ISREG(st.st_mode) || st.st_size < 512 ||
        st.st_size > fpvos_board.bundle_limits[0]) { close(in); return -1; }
    char node[64];
    int out = volume(0,bank,1,node);
    if (out < 0) { close(in); return -1; }
    __s64 bytes = st.st_size;
    int rc = ioctl(out,UBI_IOCVOLUP,&bytes) || draco_lite_air_copy_n(in,out,(size_t)bytes) || fsync(out);
    close(out); close(in);
    return rc ? -1 : 0;
}

int draco_lite_air_state_mount(void)
{
    char node[64];
    int fd = volume(1,0,0,node);
    if (fd < 0) return -1;
    close(fd);
    if (mkdir(DRACO_LITE_AIR_STATE,0700) && errno != EEXIST) return -1;
    struct stat st;
    if (lstat(DRACO_LITE_AIR_STATE,&st) || !S_ISDIR(st.st_mode) || st.st_uid || (st.st_mode&077)) return -1;
    /* Never accept an existing mount at our private mountpoint. */
    FILE *f = fopen("/proc/mounts","r");
    if (!f) return -1;
    char line[2048], point[512];
    while (fgets(line,sizeof(line),f))
        if (sscanf(line,"%*s %511s",point)==1 && !strcmp(point,DRACO_LITE_AIR_STATE)) { fclose(f); return -1; }
    fclose(f);
    return mount(node,DRACO_LITE_AIR_STATE,"ubifs",MS_NODEV|MS_NOSUID|MS_NOEXEC,NULL);
}

int draco_lite_air_state_unmount(void) { return umount(DRACO_LITE_AIR_STATE); }

int draco_lite_air_atomic(const char *path, const void *data, size_t size, unsigned mode)
{
    char parent[512], temporary[600];
    if (strlen(path) >= sizeof(parent)) return -1;
    strcpy(parent,path);
    char *slash = strrchr(parent,'/');
    if (!slash) return -1;
    *slash = 0;
    int directory = open(parent,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if (directory < 0) return -1;
    snprintf(temporary,sizeof(temporary),"%s.tmp.XXXXXX",path);
    int fd = mkstemp(temporary), rc = fd < 0;
    if (fd >= 0) {
        const unsigned char *p = data;
        while (size && !rc) {
            ssize_t n = write(fd,p,size);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) rc = -1;
            else { p += n; size -= n; }
        }
        if (!rc) rc = fchmod(fd,mode) || fsync(fd);
        if (close(fd)) rc = -1;
        if (!rc) rc = rename(temporary,path) || fsync(directory);
        if (rc) unlink(temporary);
    }
    close(directory);
    return rc ? -1 : 0;
}
