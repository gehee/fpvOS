/* SPDX-License-Identifier: GPL-2.0-or-later */
/* The P1 AIO bundle's three images, as the unit's bank 1 takes them: the
 * kernel in the AR9311 OTRA container (an LZ4 uImage named for this board,
 * loaded at 0x20200000, what the SPL boots and what stock's own kernel0
 * holds), the board's device tree, and the root as a squashfs, each within
 * its NOR partition. */
#include "board.h"
#include "fpvos-bytes.h"
#include "ar9311-image.h"
#include <libfdt.h>
#include <string.h>

#define AIO_KERNEL_NAME "fpvOS P1 AIO"

int fpvos_board_image_valid(unsigned index, const unsigned char *data, size_t size, unsigned kind)
{
    if (kind || index > 2) return 0;
    if (index == 0)
        return size >= 135 && size <= 0x3a0000 && ar9311_kernel_valid(data, size, 0x20200000) &&
               !memcmp(data + 128, "\x04\x22\x4d\x18", 4) && (data[132] & 0xe0) == 0x60 &&
               !memcmp(data + 96, AIO_KERNEL_NAME, sizeof(AIO_KERNEL_NAME));
    if (index == 1)
        return size >= 40 && size <= 0x40000 && !fdt_check_full(data, size) &&
               (size_t)fdt_totalsize(data) == size &&
               !fdt_node_check_compatible(data, 0, "betafpv,p1-aio");
    return size >= 96 && size <= 0x830000 && !memcmp(data, "hsqs", 4);
}
