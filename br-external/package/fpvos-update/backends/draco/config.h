/* SPDX-License-Identifier: GPL-2.0-or-later */
#define P1_KERNEL_NAME "fpvOS Draco recovery"
#define SD_MODEL "HGLRC Draco VRX (AR9311)"
#define SD_COMPATIBLE "hglrc,draco-vrx"
/* The official HGLRC releases this goggle's stock is, not the generic
 * A1_GND product name. B07 was verified on a unit (2026-12-14); the other
 * five are the builds HGLRC's own packages carry for it - the same flash
 * layout, and one byte-identical clean-mode script across all six (the
 * 2025-12 to 2026-06 packages, parsed). */
#define SD_STOCK_VERSION "HGLRC_VRXPro_V2.0.0B07"
#define SD_STOCK_VERSIONS SD_STOCK_VERSION, \
    "HGL_AirPro_V1.0.0B02", "HGL_GndPro_V2.0.0B02", \
    "HGLRC_PRO_V2.0.0B03", "HGLRC_VRXPro_V2.0.0B04", "HGLRC_VRXPro_V2.0.0B05"
#define SD_LABEL "Draco"
#define SD_REQUIRE_EMPTY_GPT1 1
/* No stock image carries a GPT and artosyn_upgrade erases both copies, so a
 * freshly flashed unit has a blank gpt0: seed the factory record into it. */
#define SD_SEED_FACTORY_GPT 1
#define SD_KERNEL_MATCH_BYTES sizeof(P1_KERNEL_NAME)

/* Verified tester GPT: 127 MiB logical disk; extra zero-filled page. */
#define SD_GPT_BYTES 0x5000
#define SD_BACKUP_LBA 0x3f7ff
#define SD_LAST_USABLE_LBA 0x3f7de
/* Retail units also ship the 128 MiB geometry (the SteadyDigital header):
 * the GPT is factory-written once and no OTA image carries one, so the
 * preflight accepts either. Last usable is backup - 0x21 in both. */
#define SD_ALT_BACKUP_LBA 0x3ffff
#define SD_ALT_LAST_USABLE_LBA 0x3ffde
