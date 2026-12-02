/* SPDX-License-Identifier: GPL-2.0-or-later */
/* The P1 AIO has no stock-runtime bootstrap: stock reaches fpvOS through the
 * install bundle run on stock over its USB network (board/p1-aio). */
#include <stdio.h>
#include "bootstrap.h"

int fpvos_bootstrap_main(int argc, char **argv)
{
    (void)argc; (void)argv;
    fprintf(stderr, "no bootstrap on this board\n");
    return 2;
}
