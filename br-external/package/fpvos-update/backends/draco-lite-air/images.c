/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "board.h"
#include "config.h"
#include "fpvos-bytes.h"
#include "ar9311-image.h"
#include "ar9311-root.h"
#include <libfdt.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#ifndef DRACO_LITE_AIR_UNIT_TREE
#define DRACO_LITE_AIR_UNIT_TREE "/proc/device-tree/compatible"
#endif
#ifndef DRACO_LITE_AIR_STOCK_MARKER
#define DRACO_LITE_AIR_STOCK_MARKER "/etc/fpvos-stock-bootstrap"
#endif
/* The board's device tree: DRACO_LITE_AIR_COMPATIBLE. A backend covering several units
 * (the P1 ground units: DRACO_LITE_AIR_COMPATIBLE the goggles' tree, DRACO_LITE_AIR_COMPATIBLE_ALT the
 * Nano VRX's, DRACO_LITE_AIR_COMPATIBLE_ALT2 the goggles Pro's) takes only the tree of
 * the unit it runs on - another unit's bundle differs in nothing else, and
 * its tree would start this one with the wrong screen. A stock unit's RAM
 * recovery runs on none of theirs (DRACO_LITE_AIR_COMPATIBLE_ANY, any unit of the
 * backend) and takes any: the bundle chosen names the unit. */
#ifdef DRACO_LITE_AIR_COMPATIBLE_ALT
#ifndef DRACO_LITE_AIR_COMPATIBLE_ALT2
#define DRACO_LITE_AIR_COMPATIBLE_ALT2 DRACO_LITE_AIR_COMPATIBLE_ALT
#endif
static int unit_tree(const char *name)
{
    return !strcmp(name, DRACO_LITE_AIR_COMPATIBLE) || !strcmp(name, DRACO_LITE_AIR_COMPATIBLE_ALT) ||
           !strcmp(name, DRACO_LITE_AIR_COMPATIBLE_ALT2);
}
#endif
static int board_tree(const unsigned char *data)
{
#ifdef DRACO_LITE_AIR_COMPATIBLE_ALT
    char unit[64] = {0};
    FILE *f = fopen(DRACO_LITE_AIR_UNIT_TREE, "rb");
    size_t n = f ? fread(unit, 1, sizeof(unit)-1, f) : 0;
    if (f) fclose(f);
    int any = 0;
#ifdef DRACO_LITE_AIR_COMPATIBLE_ANY
    any = n && !strcmp(unit, DRACO_LITE_AIR_COMPATIBLE_ANY);
#endif
#if DRACO_LITE_AIR_STOCK_BOOTSTRAP
    /* The stock bootstrap (its RAM root carries the marker) runs on stock's
     * kernel and tree, none of ours: like the RAM recovery it takes any. */
    any |= (!n || !unit_tree(unit)) && !access(DRACO_LITE_AIR_STOCK_MARKER, F_OK);
#endif
    if (any)
        return !fdt_node_check_compatible(data, 0, DRACO_LITE_AIR_COMPATIBLE) ||
               !fdt_node_check_compatible(data, 0, DRACO_LITE_AIR_COMPATIBLE_ALT) ||
               !fdt_node_check_compatible(data, 0, DRACO_LITE_AIR_COMPATIBLE_ALT2);
    if (!n || !unit_tree(unit)) return 0;
    return !fdt_node_check_compatible(data, 0, unit);
#else
    return !fdt_node_check_compatible(data, 0, DRACO_LITE_AIR_COMPATIBLE);
#endif
}

int fpvos_board_image_valid(unsigned index, const unsigned char *data, size_t size, unsigned kind)
{
    if (kind || index > 2) return 0;
    if (index == 0) {
        return size >= 135 && size <= 0x600000 && ar9311_kernel_valid(data,size,0x20200000) &&
               !memcmp(data+128,"\x04\x22\x4d\x18",4) && (data[132]&0xe0) == 0x60 &&
               !memcmp(data+96,DRACO_LITE_AIR_KERNEL_NAME,sizeof(DRACO_LITE_AIR_KERNEL_NAME));
    }
    if (index == 1) {
        return size >= 40 && size <= 0xf000 && !fdt_check_full(data, size) &&
               (size_t)fdt_totalsize(data) == size &&
               board_tree(data);
    }
    /* The root: a squashfs the recovery mounts where it lies (ar9311-root.h). */
    return size <= DRACO_LITE_AIR_ROOT_LIMIT && ar9311_root_valid(data,size,size);
}
