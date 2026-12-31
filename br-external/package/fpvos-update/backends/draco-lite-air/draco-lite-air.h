/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef FPVOS_DRACO_LITE_AIR_H
#define FPVOS_DRACO_LITE_AIR_H
#include <stddef.h>
#include <stdint.h>
#include "config.h"
#include "ar9311-gpt.h"
#include <sys/types.h>
#ifndef DRACO_LITE_AIR_WORK
#define DRACO_LITE_AIR_WORK "/run/fpvos-update"
#endif
#define DRACO_LITE_AIR_STATE DRACO_LITE_AIR_WORK "/state"
#define DRACO_LITE_AIR_FLAG DRACO_LITE_AIR_STATE "/sirius-clean-system-flag"
/* No bank is fpvOS's or stock's for good: each install writes the bank the
 * choice in nand.c picks (the one already holding fpvOS, else the one not
 * booted), and the other keeps what it holds. Both banks sit at the standard
 * P1 NAND offsets (layout.h), so a bank number is all a write needs. */
static inline const char *draco_lite_air_kernel_part(unsigned bank) { return bank ? "kernel1" : "kernel0"; }
static inline unsigned draco_lite_air_kernel_offset(unsigned bank) { return bank ? 0x1040000 : 0xa40000; }
static inline const char *draco_lite_air_dtb_part(unsigned bank) { return bank ? "dtb1" : "dtb0"; }
static inline unsigned draco_lite_air_dtb_offset(unsigned bank) { return bank ? 0x16a0000 : 0x1640000; }
static inline const char *draco_lite_air_root_part(unsigned bank) { return bank ? "userapp1" : "userapp0"; }
static inline unsigned draco_lite_air_root_offset(unsigned bank) { return bank ? 0x4400000 : 0x1700000; }
int draco_lite_air_stock(void);
int draco_lite_air_preflight(void);
int draco_lite_air_state_mount(void);
int draco_lite_air_state_unmount(void);
int draco_lite_air_bundle_read(unsigned bank, const char *destination);
int draco_lite_air_bundle_write(unsigned bank, const char *source);
int draco_lite_air_bundle_present(unsigned bank);
int draco_lite_air_bundle_open(unsigned bank, uint64_t *bytes, char node[64]);
int draco_lite_air_root_attach(int volume_fd, const char *node, uint64_t offset, uint64_t size, char device[64]);
int draco_lite_air_root_release(void);
int draco_lite_air_active_bank(unsigned *bank);
int draco_lite_air_hash(const char *path, char hash[65]);
int draco_lite_air_read(const char *path, char *text, size_t size);
int draco_lite_air_copy_n(int in, int out, size_t size);
int draco_lite_air_exact(int fd, void *buffer, size_t size, off_t offset);
int draco_lite_air_read_checked(int fd, void *buffer, size_t size, off_t offset);
int draco_lite_air_atomic(const char *path, const void *data, size_t size, unsigned mode);
int draco_lite_air_mtd(const char *name, unsigned offset, unsigned size, unsigned *number);
int draco_lite_air_gpt_read(unsigned char gpt[2][AR9311_GPT_BYTES]);
int draco_lite_air_select_bank(unsigned bank);
int draco_lite_air_flash_image(unsigned bank, unsigned index, const char *path, int writing);
int draco_lite_air_kernel_kind(unsigned bank);
#endif
