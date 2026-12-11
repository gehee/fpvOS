/* SPDX-License-Identifier: GPL-2.0-or-later */
/* p1_root_release over a /proc, /sys and /dev tree under the working
 * directory: which loop devices it clears and which ubiblock devices it
 * removes, in order (the file "ioctls"). argv[1]: how many removals fail with
 * EBUSY before one succeeds, -1 for every one. */
#include "../../../br-external/package/fpvos-update/backends/p1-air/storage.c"
#include <assert.h>
#include <stdarg.h>
const struct fpvos_update_board fpvos_board = { .bundle_limits={P1_ROOT_LIMIT+0x800000,512} };
int __real_open(const char *,int,...);
DIR *__real_opendir(const char *);
FILE *__real_fopen(const char *,const char *);
static int busy;
static char opened[1024][64];
static const char *local(const char *path) {
    assert(!strncmp(path,"/sys/",5) || !strncmp(path,"/dev/",5) || !strncmp(path,"/proc/",6));
    return path+1;
}
static void record(const char *what,int fd) {
    FILE *f=__real_fopen("ioctls","a"); assert(f);
    fprintf(f,"%s %s\n",what,opened[fd]); fclose(f);
}
int __wrap_open(const char *path,int flags,...) {
    int fd=__real_open(local(path),flags);
    if (fd>=0 && fd<1024) snprintf(opened[fd],sizeof(opened[fd]),"%s",local(path));
    return fd;
}
int __wrap___open_2(const char *path,int flags) { return __wrap_open(path,flags); }
DIR *__wrap_opendir(const char *path) { return __real_opendir(local(path)); }
FILE *__wrap_fopen(const char *path,const char *mode) { return __real_fopen(local(path),mode); }
int __wrap_usleep(unsigned us) { (void)us; return 0; }
int __wrap_ioctl(int fd,unsigned long request,...) {
    if (request==LOOP_CLR_FD) { record("clear",fd); return 0; }
    assert(request==UBI_IOCVOLRMBLK);
    if (busy) {
        if (busy>0) busy--;
        record("busy",fd); errno=EBUSY; return -1;
    }
    record("remove",fd);
    return 0;
}
int main(int argc,char **argv) {
    assert(argc==2); busy=atoi(argv[1]);
    return p1_root_release() ? 1 : 0;
}
