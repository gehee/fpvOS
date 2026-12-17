/* SPDX-License-Identifier: GPL-2.0-or-later */
/* p1_stock() on fixture files: /proc, /usr and /etc are read below the
 * current directory, uname's release is TEST_RELEASE. Prints its answer. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/utsname.h>
int p1_stock(void);
int __real_open(const char *, int, ...);
int __wrap_open(const char *path, int flags, ...)
{
    char buffer[1024];
    if (!strncmp(path, "/proc/", 6) || !strncmp(path, "/usr/", 5) || !strncmp(path, "/etc/", 5)) {
        snprintf(buffer, sizeof(buffer), ".%s", path);
        path = buffer;
    }
    return __real_open(path, flags);
}
int __wrap___open_2(const char *path, int flags) { return __wrap_open(path, flags); }
int __wrap_uname(struct utsname *uts)
{
    memset(uts, 0, sizeof(*uts));
    snprintf(uts->release, sizeof(uts->release), "%s", getenv("TEST_RELEASE") ? getenv("TEST_RELEASE") : "4.9.38");
    return 0;
}
int main(void) { printf("%d\n", p1_stock()); return 0; }
