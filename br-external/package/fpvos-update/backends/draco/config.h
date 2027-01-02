/* SPDX-License-Identifier: GPL-2.0-or-later */
#define P1_KERNEL_NAME "fpvOS Draco recovery"
#define SD_MODEL "HGLRC Draco VRX (AR9311)"
#define SD_COMPATIBLE "hglrc,draco-vrx"
/* The official HGLRC releases this goggle's stock is, not the generic
 * A1_GND product name. B07 was verified on a unit (2026-12-14); the other
 * four are the builds HGLRC's own packages carry for it - the same flash
 * layout, and one byte-identical clean-mode script across all five (the
 * 2025-12 to 2026-06 packages, parsed). HGLRC's official GND Drive folder
 * links the wrong V1 image - an AirPro-named build with no product field
 * (https://drive.google.com/drive/folders/17oWYyitNMPw8Vgb2flyqTw-jtG28yuV_);
 * the real V1 package reports HGL_GndPro_V2.0.0B02, which is listed here. */
#define SD_STOCK_VERSION "HGLRC_VRXPro_V2.0.0B07"
#define SD_STOCK_VERSIONS SD_STOCK_VERSION, \
    "HGL_GndPro_V2.0.0B02", \
    "HGLRC_PRO_V2.0.0B03", "HGLRC_VRXPro_V2.0.0B04", \
    "HGLRC_VRXPro_V2.0.0B05"
#define SD_LABEL "Draco"
/* A unit flashed with stock can have no table in either slot; an install
 * then starts by writing the factory one (gpt-factory.h). */
#define SD_FACTORY_GPT 1
#define SD_KERNEL_MATCH_BYTES sizeof(P1_KERNEL_NAME)