/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef FPVOS_P1_H
#define FPVOS_P1_H
#include <stddef.h>
#include <stdint.h>
#include "layout.h"
/* The installed kernel's uImage name (images.c checks the same). */
#ifndef P1_KERNEL_NAME
#define P1_KERNEL_NAME "fpvOS SteadyDigital recovery"
#endif
#ifndef SD_KERNEL_MATCH_BYTES
#define SD_KERNEL_MATCH_BYTES 28
#endif
#ifndef SD_LABEL
#define SD_LABEL "SteadyDigital"
#endif
/* Why a unit that is another receiver's is refused (layout.h, sd_other_unit),
 * with that unit's label. The helper's first line on stderr is the reason the
 * receiver sends (59 characters at most), and the Flasher reads "wrong unit: "
 * and the name after "flash is a ". */
#define SD_WRONG_UNIT "wrong unit: flash is a %s's, not a " SD_LABEL "'s\n"
#ifndef SD_REQUIRE_EMPTY_GPT1
#define SD_REQUIRE_EMPTY_GPT1 0
#endif
#ifndef SD_MODEL
#define SD_MODEL "Skyzone SteadyDigital (AR9311)"
#endif
#ifndef SD_COMPATIBLE
#define SD_COMPATIBLE "skyzone,steadydigital"
#endif
#ifndef SD_STOCK_VERSION
#define SD_STOCK_VERSION "A1_GND"
#endif
/* The stock releases p1_stock takes: one string, or a comma-separated list
 * for a board whose stock ships in several official builds. */
#ifndef SD_STOCK_VERSIONS
#define SD_STOCK_VERSIONS SD_STOCK_VERSION
#endif
#include <sys/types.h>
#ifndef P1_WORK
#define P1_WORK "/run/fpvos-update"
#endif
#define P1_STATE P1_WORK "/state"
#define P1_FLAG P1_STATE "/sirius-clean-system-flag"
/* No bank is fpvOS's or stock's for good: each install writes the bank the
 * choice in nand.c picks (the one already holding fpvOS, else the one not
 * booted), and the other keeps what it holds. Both banks sit at the standard
 * NAND offsets (layout.h), so a bank number is all a write needs. */
static inline const char *p1_kernel_part(unsigned bank) { return bank ? "kernel1" : "kernel0"; }
static inline unsigned p1_kernel_offset(unsigned bank) { return bank ? 0x1040000 : 0xa40000; }
static inline const char *p1_dtb_part(unsigned bank) { return bank ? "dtb1" : "dtb0"; }
static inline unsigned p1_dtb_offset(unsigned bank) { return bank ? 0x16a0000 : 0x1640000; }
static inline const char *p1_root_part(unsigned bank) { return bank ? "userapp1" : "userapp0"; }
static inline unsigned p1_root_offset(unsigned bank) { return bank ? 0x4400000 : 0x1700000; }
int p1_stock(void);
int p1_preflight(void);
int p1_state_mount(void);
int p1_state_unmount(void);
int p1_bundle_read(unsigned bank, const char *destination);
int p1_bundle_write(unsigned bank, const char *source);
int p1_bundle_present(unsigned bank);
int p1_bundle_open(unsigned bank, uint64_t *bytes, char node[64]);
int p1_root_attach(int volume_fd, const char *node, uint64_t offset, uint64_t size, char device[64]);
int p1_active_bank(unsigned *bank);
int p1_hash(const char *path, char hash[65]);
int p1_read(const char *path, char *text, size_t size);
int p1_copy_n(int in, int out, size_t size);
int p1_exact(int fd, void *buffer, size_t size, off_t offset);
int p1_read_checked(int fd, void *buffer, size_t size, off_t offset);
int p1_atomic(const char *path, const void *data, size_t size, unsigned mode);
int p1_mtd(const char *name, unsigned offset, unsigned size, unsigned *number);
int p1_gpt_read(unsigned char gpt[SD_GPT_BYTES]);
int p1_gpt_seed(void);
int p1_select_bank(unsigned bank);
int p1_flash_image(unsigned bank, unsigned index, const char *path, int writing);
int p1_kernel_kind(unsigned bank);
#endif
