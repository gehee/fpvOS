/* SPDX-License-Identifier: GPL-2.0-or-later */
#define P1_KERNEL_NAME "fpvOS Draco recovery"
#define SD_MODEL "HGLRC Draco VRX (AR9311)"
#define SD_COMPATIBLE "hglrc,draco-vrx"
/* Exact official HGLRC release, not the generic A1_GND product name. */
#define SD_STOCK_VERSION "HGLRC_VRXPro_V2.0.0B07"
#define SD_STOCK_ALLOWED 1
#define SD_LABEL "Draco"
#define SD_REQUIRE_EMPTY_GPT1 1
#define SD_KERNEL_MATCH_BYTES sizeof(P1_KERNEL_NAME)

/* Verified tester GPT: 127 MiB logical disk; extra zero-filled page. */
#define SD_GPT_BYTES 0x5000
#define SD_BACKUP_LBA 0x3f7ff
#define SD_LAST_USABLE_LBA 0x3f7de
