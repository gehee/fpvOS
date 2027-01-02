/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef FPVOS_DRACO_LITE_AIR_CONFIG_H
#define FPVOS_DRACO_LITE_AIR_CONFIG_H
/* Draco-air units use either matched env/U-Boot pair; preserve the existing choice. */
#define DRACO_LITE_AIR_BOOT_BANK -1
#define DRACO_LITE_AIR_MODEL "HGLRC Draco Lite Air (AR9311) source bring-up"
#define DRACO_LITE_AIR_COMPATIBLE "hglrc,draco-lite-air"
#define DRACO_LITE_AIR_KERNEL_NAME "fpvOS Draco recovery"
#define DRACO_LITE_AIR_ROOT_LIMIT 0x800000
#define DRACO_LITE_AIR_STOCK_BOOTSTRAP 1
#endif
