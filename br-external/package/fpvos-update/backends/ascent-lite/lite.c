/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Caddx Ascent Lite / Lite+ (Hi3516CV610): fpvos-update in place of the
 * stock updater, under its path and name (/usrdata/fpv/ar_fpvhs_upgrade) and
 * with its options, so the stock rootfs starts it in both systems: the
 * normal one (-c 1) and the clean one, which copies it to /tmp first (-c 0).
 *
 * It answers the vendor's PC tool, the fpvOS Flasher and fpvOS's client in
 * the stock dialect (FIND_DEVICE as stock fills it) and installs an ASW air
 * image. Unlike stock it reads every block back before it switches the boot
 * bank, and leaves U-Boot and its environment alone when the image's are the
 * ones on the flash. See lite-updater-re/stock-updater.md for the stock side.
 *
 * The bank: a first install from stock leaves stock on the other bank, and an
 * fpvOS update never writes over it, whichever bank that is: it rewrites the
 * bank it runs from (install, own_bank_ready), with the stock bank selected
 * meanwhile, so a power cut starts stock. Without stock on the other bank it
 * writes that one, as stock's updater does. The receiver's "stock" switches the
 * boot bank to stock when it is really there (stock_firmware).
 *
 * FPVOS_LITE_ROOT puts every path under a directory, for host tests: there
 * the MTD partitions are plain files with 128 KiB erase blocks, their bad
 * blocks listed in mtdN.bad, and FPVOS_LITE_CUT_AFTER=N stops the installer
 * dead after N block writes (a power cut). mtdN.weak lists blocks that do not
 * take the data ("B" always, "B N" the first N writes), mtdN.nomark blocks
 * that cannot be marked bad.
 *
 * FPVOS_ASCENT_GT_PRO: built into the GT Pro's (backends/ascent-gt-pro/gt.c),
 * which answers and switches back to stock but never installs.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <libgen.h>
#include <limits.h>
#include <mtd/mtd-user.h>
#include <mtd/ubi-user.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include "board.h"
#include "bootstrap.h"
#include "fpvos-bytes.h"

int fpvos_receiver_main(int, char **);
extern int fpvos_receiver_clean_at_start;

/* ----------------------------------------------------------- paths ---- */

static const char *root(void)
{
	const char *r = getenv("FPVOS_LITE_ROOT");
	return r ? r : "";
}
static int simulated(void)
{
	return root()[0] != 0;
}
static void at(char *out, size_t size, const char *path)
{
	snprintf(out, size, "%s%s", root(), path);
}
static int exists(const char *path)
{
	char p[PATH_MAX];
	at(p, sizeof(p), path);
	return access(p, F_OK) == 0;
}
static int read_text(const char *path, char *out, size_t size)
{
	char p[PATH_MAX];
	at(p, sizeof(p), path);
	FILE *f = fopen(p, "r");
	if (!f)
		return -1;
	size_t n = fread(out, 1, size - 1, f);
	out[n] = 0;
	fclose(f);
	return 0;
}

/* ---------------------------------------------------- what the unit is -- */

/* The options stock's scripts start it with: -t board type (472 Lite+, 482
 * Lite, 4722 Nexus X5), -b hardware and -e board version (two hex digits each, 0x13 is
 * "1.3"), -r RF board, -c 0 in the clean system. The rest are taken and
 * ignored. Stock's hardware string ends in the RF board when there is one
 * (-r 16 "1.0", -r 17 "1.1" on two Lite+ with -e 16), else in -e. */
static int opt_clean, opt_t, opt_b, opt_e, opt_r;

static const char *device_name(void)
{
	switch (opt_t) {
#ifdef FPVOS_ASCENT_GT_PRO
	case 486: return "Ascent_GT_pro";
#endif
	case 472: return "Ascent_lite_plus";
	case 482: return "Ascent_lite";
	case 492: return "Ascent_RC";
	case 4722: return "Ascent_Nexus_X5";	/* stock 18.21.17's name */
	default: return "Ascent";
	}
}

/* /etc/app.version's APP_VERSION and BOARD_TYPE (the stock rootfs's). The ASW
 * board id the image must carry goes with the board type. */
static int app_version[3], image_board = -1;
static char firmware_prefix[24] = "Ascent";

static void read_app_version(void)
{
#ifdef FPVOS_ASCENT_GT_PRO
	/* its root filesystem is fpvOS's, with no app.version: the version the
	 * image was installed under */
	app_version[0] = 17;
	app_version[1] = 5;
	app_version[2] = 16;
	image_board = 4;
	snprintf(firmware_prefix, sizeof(firmware_prefix), "Ascent_G_Sky");
	return;
#endif
	char text[1024], *p;
	if (read_text("/etc/app.version", text, sizeof(text)))
		return;
	if ((p = strstr(text, "APP_VERSION=")))
		sscanf(p + 12, "%d.%d.%d", &app_version[0], &app_version[1], &app_version[2]);
	if ((p = strstr(text, "BOARD_TYPE="))) {
		p += 11;
		if (!strncmp(p, "Sky482", 6) && (p[6] == '\n' || p[6] == '\r' || !p[6])) {
			image_board = 3;
			snprintf(firmware_prefix, sizeof(firmware_prefix), "Ascent_H_Sky");
		}
	}
}

/* The chip id: stock's register, or a /factory marker file overriding it; the
 * serial number's first field is its index in stock's table. */
static uint32_t chip_id(void)
{
	static const char *const markers[] = {
		"0x3516c613", "0x3516c610", "0x3516c616", "0x24a13", "0x24a10", "0x24a16"};
	for (unsigned i = 0; i < sizeof(markers) / sizeof(*markers); i++) {
		char p[64];
		snprintf(p, sizeof(p), "/factory/chip_id_%s", markers[i]);
		if (exists(p))
			return (uint32_t)strtoul(markers[i], NULL, 16);
	}
	if (simulated()) {
		char text[32];
		return read_text("/chip_id", text, sizeof(text)) ? 0 : (uint32_t)strtoul(text, NULL, 0);
	}
	int fd = open("/dev/mem", O_RDONLY | O_SYNC | O_CLOEXEC);
	if (fd < 0)
		return 0;
	long page = sysconf(_SC_PAGESIZE);
	off_t base = 0x11020ee0 & ~(off_t)(page - 1);
	volatile uint32_t *m = mmap(NULL, page, PROT_READ, MAP_SHARED, fd, base);
	close(fd);
	if (m == MAP_FAILED)
		return 0;
	uint32_t id = m[(0x11020ee0 - base) / 4];
	munmap((void *)m, page);
	return id;
}
static int chip_index(uint32_t id)
{
	static const uint32_t table[] = {0x3516c613, 0x3516c610, 0x3516c616, 0x24a13, 0x24a10, 0x24a16};
	for (unsigned i = 0; i < sizeof(table) / sizeof(*table); i++)
		if (table[i] == id)
			return (int)i + 1;
	return -1;
}

/* /factory/mp_cfg.json's "sn" (stock falls back to /usrdata/mp_cfg.json). */
static void read_sn(char *out, size_t size)
{
	char text[4096], *p, *q;
	out[0] = 0;
	if (read_text("/factory/mp_cfg.json", text, sizeof(text)) &&
	    read_text("/usrdata/mp_cfg.json", text, sizeof(text)))
		return;
	if (!(p = strstr(text, "\"sn\"")) || !(p = strchr(p + 4, ':')) || !(p = strchr(p, '"')) ||
	    !(q = strchr(p + 1, '"')))
		return;
	snprintf(out, size, "%.*s", (int)(q - p - 1), p + 1);
}

/* stock's temp_measure.sh prints tenths of a degree. */
static int cpu_temperature(void)
{
	if (simulated())
		return 0;
#ifdef FPVOS_ASCENT_GT_PRO
	return gt_temperature();
#endif
	FILE *f = popen("sh /usrdata/fpv/temp_measure.sh 1 2>/dev/null", "r");
	char line[64] = {0};
	if (!f)
		return 0;
	if (!fgets(line, sizeof(line), f))
		line[0] = 0;
	pclose(f);
	return (atoi(line) + 5) / 10;
}

static char serial_number[64], hardware[64];

/* The firmware field keeps stock's name and version for the vendor's PC tool;
 * fpvOS's own version (scripts/fpvos-version) goes in the SDK field, which
 * the PC tool does not check. */
#ifdef FPVOS_ASCENT_GT_PRO
#define VERSION_FILE "/etc/fpvos-version"
#else
#define VERSION_FILE "/usrdata/fpv/air/VERSION"
#endif

void fpvos_board_find_device(unsigned char b[300], const char *detail)
{
	char version[32];
	fpvos_put_le32(b, 1024 * 1024);
	if (!read_text(VERSION_FILE, version, sizeof(version))) {
		version[strcspn(version, "\r\n")] = 0;
		snprintf((char *)b + 4, 32, "%s", version);
	}
	snprintf((char *)b + 36, 64, "%s", device_name());
	fpvos_put_le32(b + 100, (uint32_t)cpu_temperature());
	snprintf((char *)b + 104, 64, "%s_%d_%d_%d", firmware_prefix,
		 app_version[0], app_version[1], app_version[2]);
	snprintf((char *)b + 168, 32, "%.31s", serial_number);
	snprintf((char *)b + 200, 32, "%.31s", hardware);
	fpvos_put_le32(b + 232, 0);
	snprintf((char *)b + 236, 64, "%s", detail);
}

/* Any /tmp/pc/<name>: what was sent is read from the file, never from its
 * name. fpvos.verify only checks it; fpvos.fwu (fpvOS's tools) waits for
 * their REBOOT; any other name is a vendor tool's, which never sends one. */
int fpvos_board_destination(const unsigned char path[128], int *install, int *self_reboot)
{
	const unsigned char *end = memchr(path, 0, 128);
	size_t n = end ? (size_t)(end - path) : 0;
	if (n <= 8 || memcmp(path, "/tmp/pc/", 8))
		return 0;
	*install = strcmp((const char *)path, "/tmp/pc/fpvos.verify") != 0;
	*self_reboot = *install && strcmp((const char *)path, "/tmp/pc/fpvos.fwu") != 0;
	return 1;
}

/* fpvOS_usb, which the receiver asks for the normal and bridge modes: in the
 * app volume on the Lite (a script that picks the board's settings), in the
 * GT Pro's own root filesystem. */
#ifdef FPVOS_ASCENT_GT_PRO
#define FPVOS_USB "/usr/sbin/fpvos-usb"
#else
#define FPVOS_USB "/usrdata/fpv/air/fpvos-usb"
#endif

/* Out of bridge mode before the serial gadget changes or goes (a reboot, the
 * switch to RNDIS): stock's shutdown knows nothing of it, and the gadget
 * unbound under the bridge's endpoints can hang the reboot (seen on the P1
 * Air). Does nothing in normal mode. */
static void leave_bridge(void)
{
	if (simulated() || access(FPVOS_USB, X_OK))
		return;
	pid_t p = fork();
	if (!p) {
		execl(FPVOS_USB, "fpvos-usb", "shutdown", (char *)NULL);
		_exit(127);
	}
	if (p > 0)
		while (waitpid(p, NULL, 0) < 0 && errno == EINTR)
			;
}

/* Commands 58 and 59, as stock: the stock scripts switch the gadget to RNDIS
 * live (the serial port goes until the unit comes back to it), or a flag
 * file does at the next boot. */
void fpvos_board_network(int reboot, int clean)
{
#ifdef FPVOS_ASCENT_GT_PRO
	(void)reboot;
	(void)clean;
	gt_network();
	return;
#endif
	pid_t child = fork();
	if (child)
		return;
	setsid();
	if (reboot) {
		sleep(2);
		leave_bridge();
		char p[PATH_MAX];
		at(p, sizeof(p), "/factory/run_rndis_flag");
		FILE *f = fopen(p, "w");
		if (f) {
			fputs("rndis\n", f);
			fclose(f);
		}
		sync();
		if (!simulated())
			execlp("reboot", "reboot", (char *)NULL);
		_exit(0);
	}
	sleep(1);
	leave_bridge();
	if (!simulated())
		execl("/bin/sh", "sh", "-c", clean
			? "/tmp/disable_config_serial.sh & usleep 500000; /tmp/config_ether.sh clean &"
			: "/usrdata/fpv/disable_config_serial.sh & /usrdata/fpv/config_ether.sh &",
		      (char *)NULL);
	_exit(0);
}

/* ------------------------------------------------------------- MTD ---- */

#define MAX_BLOCK (128 * 1024)
#define MAX_BLOCKS 512

struct mtd {
	int fd, number;
	uint32_t size, erasesize, writesize;
	unsigned char bad[MAX_BLOCKS];
	/* simulated only: writes left that go wrong (255 every one), and marks
	 * that do not stick */
	unsigned char weak[MAX_BLOCKS], nomark[MAX_BLOCKS];
};

static long cut_after = -1;
static void block_written(void)
{
	if (cut_after >= 0 && cut_after-- == 0)
		_exit(99);
}

static int mtd_open(struct mtd *m, int number)
{
	char p[PATH_MAX], dev[32];
	memset(m, 0, sizeof(*m));
	m->number = number;
	snprintf(dev, sizeof(dev), "/dev/mtd%d", number);
	at(p, sizeof(p), dev);
	m->fd = open(p, O_RDWR | O_CLOEXEC);
#ifdef FPVOS_ASCENT_GT_PRO
	/* Stock's bank has read-only nodes alone there (flash-guard). */
	if (m->fd < 0) {
		snprintf(dev, sizeof(dev), "/dev/mtd%dro", number);
		at(p, sizeof(p), dev);
		m->fd = open(p, O_RDONLY | O_CLOEXEC);
	}
#endif
	if (m->fd < 0)
		return -1;
	if (simulated()) {
		struct stat st;
		if (fstat(m->fd, &st))
			return -1;
		m->size = (uint32_t)st.st_size;
		m->erasesize = MAX_BLOCK;
		m->writesize = 2048;
		snprintf(dev, sizeof(dev), "/dev/mtd%d.bad", number);
		at(p, sizeof(p), dev);
		FILE *f = fopen(p, "r");
		unsigned b;
		while (f && fscanf(f, "%u", &b) == 1)
			if (b < MAX_BLOCKS)
				m->bad[b] = 1;
		if (f)
			fclose(f);
		snprintf(dev, sizeof(dev), "/dev/mtd%d.weak", number);
		at(p, sizeof(p), dev);
		char line[32];
		if ((f = fopen(p, "r"))) {
			while (fgets(line, sizeof(line), f)) {
				unsigned times = 255;
				if (sscanf(line, "%u %u", &b, &times) >= 1 && b < MAX_BLOCKS)
					m->weak[b] = times > 255 ? 255 : (unsigned char)times;
			}
			fclose(f);
		}
		snprintf(dev, sizeof(dev), "/dev/mtd%d.nomark", number);
		at(p, sizeof(p), dev);
		f = fopen(p, "r");
		while (f && fscanf(f, "%u", &b) == 1)
			if (b < MAX_BLOCKS)
				m->nomark[b] = 1;
		if (f)
			fclose(f);
	} else {
		struct mtd_info_user info;
		if (ioctl(m->fd, MEMGETINFO, &info))
			return -1;
		m->size = info.size;
		m->erasesize = info.erasesize;
		m->writesize = info.writesize;
	}
	if (!m->erasesize || m->erasesize > MAX_BLOCK || m->size % m->erasesize ||
	    m->size / m->erasesize > MAX_BLOCKS || !m->writesize || m->erasesize % m->writesize) {
		close(m->fd);
		return -1;
	}
	return 0;
}
static unsigned mtd_blocks(const struct mtd *m)
{
	return m->size / m->erasesize;
}
static int mtd_bad(struct mtd *m, unsigned block)
{
	if (simulated())
		return m->bad[block];
	loff_t o = (loff_t)block * m->erasesize;
	return ioctl(m->fd, MEMGETBADBLOCK, &o) > 0;
}
/* 0 once the block reads back as bad: a reader that skips marked blocks
 * (U-Boot, UBI, section_on_flash) would otherwise take whatever is left in it
 * for data. */
static int mtd_mark_bad(struct mtd *m, unsigned block)
{
	if (simulated()) {
		if (!m->nomark[block]) {
			char p[PATH_MAX], dev[32];
			snprintf(dev, sizeof(dev), "/dev/mtd%d.bad", m->number);
			at(p, sizeof(p), dev);
			FILE *f = fopen(p, "a");
			if (f && fprintf(f, "%u\n", block) > 0 && fclose(f) == 0)
				m->bad[block] = 1;
			else if (f)
				fclose(f);
		}
	} else {
		loff_t o = (loff_t)block * m->erasesize;
		if (ioctl(m->fd, MEMSETBADBLOCK, &o))
			return -1;
	}
	return mtd_bad(m, block) ? 0 : -1;
}
static int mtd_erase(struct mtd *m, unsigned block)
{
	if (simulated()) {
		static unsigned char ff[MAX_BLOCK];
		memset(ff, 0xff, sizeof(ff));
		int r = pwrite(m->fd, ff, m->erasesize, (off_t)block * m->erasesize) == (ssize_t)m->erasesize ? 0 : -1;
		block_written();
		return r;
	}
	struct erase_info_user e = {.start = block * m->erasesize, .length = m->erasesize};
	return ioctl(m->fd, MEMERASE, &e);
}
static int mtd_write(struct mtd *m, unsigned block, const unsigned char *buf, uint32_t n)
{
	int r = pwrite(m->fd, buf, n, (off_t)block * m->erasesize) == (ssize_t)n ? 0 : -1;
	if (simulated()) {
		if (m->weak[block]) {
			/* a block that does not take the data: one byte comes back
			 * wrong */
			unsigned char c = (unsigned char)(buf[n / 2] ^ 0x10);
			if (pwrite(m->fd, &c, 1, (off_t)block * m->erasesize + n / 2) != 1)
				r = -1;
			if (m->weak[block] != 255)
				m->weak[block]--;
		}
		block_written();
	}
	return r;
}
static int mtd_read(struct mtd *m, unsigned block, unsigned char *buf, uint32_t n)
{
	return pread(m->fd, buf, n, (off_t)block * m->erasesize) == (ssize_t)n ? 0 : -1;
}

/* An MTD partition the running system has attached (UBI) or mounted is never
 * written. */
static int mtd_in_use(int number)
{
	char p[PATH_MAX], text[32];
	for (int i = 0; i < 32; i++) {
		snprintf(p, sizeof(p), "/sys/class/ubi/ubi%d/mtd_num", i);
		if (!read_text(p, text, sizeof(text)) && atoi(text) == number)
			return 1;
	}
	char mounts[8192];
	snprintf(p, sizeof(p), "/dev/mtdblock%d ", number);
	return !read_text("/proc/mounts", mounts, sizeof(mounts)) && strstr(mounts, p);
}

/* ----------------------------------------------------------- image ---- */

/* The ASW container (boot/mkascentimg.py builds the same): 0x80 bytes of
 * header, magic "ASW\0", board id at 4, version at 8/12/16, five sections
 * {u8 type, u8 upgrade, u8 dual, u8 pad, u32 flash alloc, u32 file offset} at
 * 0x14, CRC-32 of 0x80..end at 0x70, the size at 0x74. Section i ends where
 * section i + 1 starts; 0 boot, 1 env, 2 kernel, 3 rootfs, 4 app volume, of
 * types 0, 1, 2, 4 and 5 (every stock image's, 18.21.10's included). */
#define SECTIONS 5
static const unsigned char section_types[SECTIONS] = {0, 1, 2, 4, 5};
struct image {
	int fd;
	uint32_t size, version[3];
	struct { uint32_t offset, length; int upgrade; } section[SECTIONS];
};
static const char *const section_names[SECTIONS] = {"U-Boot", "U-Boot environment", "kernel", "rootfs", "app volume"};

static int image_open(struct image *img, const char *path, char *why, size_t why_size)
{
	unsigned char h[0x80];
	struct stat st;
	memset(img, 0, sizeof(*img));
	img->fd = open(path, O_RDONLY | O_CLOEXEC);
	if (img->fd < 0 || fstat(img->fd, &st) || pread(img->fd, h, sizeof(h), 0) != sizeof(h)) {
		snprintf(why, why_size, "cannot read the image");
		return -1;
	}
	if (memcmp(h, "ASW", 4)) {
		snprintf(why, why_size, "not an air image (no ASW header)");
		return -1;
	}
	img->size = fpvos_get_le32(h + 0x74);
	if ((off_t)img->size != st.st_size) {
		snprintf(why, why_size, "image size %u, file %lld", img->size, (long long)st.st_size);
		return -1;
	}
	if (image_board < 0 || h[4] != image_board) {
		snprintf(why, why_size, "image for board %u, this unit %d", h[4], image_board);
		return -1;
	}
	for (int i = 0; i < 3; i++)
		img->version[i] = fpvos_get_le32(h + 8 + 4 * i);
	for (int i = 0; i < SECTIONS; i++) {
		/* Sections are taken by position: each must be the one stock puts
		 * there. */
		if (h[0x14 + 12 * i] != section_types[i]) {
			snprintf(why, why_size, "section %d has type %u, not %u", i,
				 h[0x14 + 12 * i], section_types[i]);
			return -1;
		}
		img->section[i].upgrade = h[0x14 + 12 * i + 1] != 0;
		img->section[i].offset = fpvos_get_le32(h + 0x14 + 12 * i + 8);
	}
	for (int i = 0; i < SECTIONS; i++) {
		uint32_t end = i + 1 < SECTIONS ? img->section[i + 1].offset : img->size;
		if (img->section[i].offset < 0x80 || end < img->section[i].offset || end > img->size) {
			snprintf(why, why_size, "section table out of order");
			return -1;
		}
		img->section[i].length = end - img->section[i].offset;
	}
	if (img->section[0].offset != 0x80) {
		snprintf(why, why_size, "section table out of order");
		return -1;
	}
	/* A bank is a kernel, a rootfs and an app volume: none may be empty. */
	for (int i = 2; i < SECTIONS; i++)
		if (!img->section[i].length) {
			snprintf(why, why_size, "the %s section is empty", section_names[i]);
			return -1;
		}
	static unsigned char buf[MAX_BLOCK];
	unsigned crc = ~0U;
	for (uint32_t at = 0x80; at < img->size;) {
		uint32_t n = img->size - at < sizeof(buf) ? img->size - at : sizeof(buf);
		if (pread(img->fd, buf, n, at) != (ssize_t)n) {
			snprintf(why, why_size, "cannot read the image");
			return -1;
		}
		crc = fpvos_crc32_update(crc, buf, n);
		at += n;
	}
	if (~crc != fpvos_get_le32(h + 0x70)) {
		snprintf(why, why_size, "image CRC mismatch");
		return -1;
	}
	return 0;
}

/* ----------------------------------------------------------- install --- */

static char status_path[PATH_MAX];
static void status(unsigned percent, int state, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
static void status(unsigned percent, int state, const char *fmt, ...)
{
	char message[64], tmp[PATH_MAX + 8];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(message, sizeof(message), fmt, ap);
	va_end(ap);
	fprintf(stderr, "fpvos-update: %u%% %s\n", percent, message);
	snprintf(tmp, sizeof(tmp), "%s.new", status_path);
	FILE *f = fopen(tmp, "w");
	if (!f)
		return;
	fprintf(f, "%u %d %s\n", percent, state, message);
	if (fclose(f) == 0)
		rename(tmp, status_path);
}

static unsigned char block[MAX_BLOCK], back[MAX_BLOCK];
static uint64_t done_bytes, all_bytes;

/* Blocks this run marked bad, and why it stopped when it did. A block that
 * fails twice in a row is marked bad; more than MAX_NEW_BAD in one run is a
 * fault of the flash or its driver, not worn blocks, and marks are forever: the
 * install stops there, before the boot bank is switched. */
#define MAX_NEW_BAD 4
static unsigned new_bad;
static char failure[64];

/* Erase block B and write N bytes of BUF to it, read back: twice before it
 * counts as failed. */
static int take_block(struct mtd *m, unsigned b, const unsigned char *buf, uint32_t n)
{
	for (int attempt = 0; attempt < 2; attempt++) {
		if (!mtd_erase(m, b) && !mtd_write(m, b, buf, n) && !mtd_read(m, b, back, n) &&
		    !memcmp(buf, back, n))
			return 0;
		fprintf(stderr, "fpvos-update: mtd%d block %u does not take the data%s\n", m->number, b,
			attempt ? "" : ": trying it again");
	}
	return -1;
}

/* Block B failed: erased and marked bad, or -1 (FAILURE says why) when the
 * mark does not stick or too many have gone this run. */
static int retire_block(struct mtd *m, unsigned b)
{
	if (new_bad >= MAX_NEW_BAD) {
		snprintf(failure, sizeof(failure), "more than %d blocks failed", MAX_NEW_BAD);
		fprintf(stderr, "fpvos-update: mtd%d block %u failed too: %s, stopping\n", m->number, b, failure);
		return -1;
	}
	mtd_erase(m, b);
	if (mtd_mark_bad(m, b)) {
		snprintf(failure, sizeof(failure), "mtd%d block %u cannot be marked bad", m->number, b);
		fprintf(stderr, "fpvos-update: %s\n", failure);
		return -1;
	}
	new_bad++;
	fprintf(stderr, "fpvos-update: mtd%d block %u marked bad\n", m->number, b);
	return 0;
}

/* One block of section INDEX, from OFFSET, into block B (padded with zeros,
 * read back): 0, 1 when B failed and was retired, -1 to stop. */
static int write_block(struct mtd *m, const struct image *img, int index, unsigned b, uint32_t offset, uint32_t n)
{
	if (pread(img->fd, block, n, img->section[index].offset + offset) != (ssize_t)n) {
		snprintf(failure, sizeof(failure), "cannot read the image");
		return -1;
	}
	memset(block + n, 0, m->erasesize - n);
	if (take_block(m, b, block, m->erasesize))
		return retire_block(m, b) ? -1 : 1;
	return 0;
}

/* Section INDEX into partition M as stock writes it (erase, write, bad blocks
 * skipped, the last block padded with zeros), each block read back; a block
 * that does not read back is marked bad and the data goes to the next one.
 * TAIL: the good blocks after the data are erased too, so UBI finds them
 * empty (stock leaves them as they were). PROGRESS: counted in the status.
 * FIRST_LAST: the first block stays erased until every other one is written,
 * so a bank cut off part way has no UBI header where one must be (see
 * stock_firmware); if it then does not take its data, the section is written
 * again from the next good block. */
static int write_section(struct mtd *m, const struct image *img, int index, int tail, int progress, int first_last)
{
	uint32_t length = img->section[index].length;
	uint64_t done_before = done_bytes;
	if (length > m->size)
		return -1;
	for (;;) {
		uint32_t used = 0, first_n = 0;
		int first = -1;
		done_bytes = done_before;
		for (unsigned b = 0; b < mtd_blocks(m); b++) {
			if (used >= length && !tail)
				break;
			if (mtd_bad(m, b))
				continue;
			if (used >= length) {
				if (mtd_erase(m, b) && mtd_erase(m, b) && retire_block(m, b))
					return -1;
				continue;
			}
			uint32_t n = length - used < m->erasesize ? length - used : m->erasesize;
			if (first_last && first < 0) {
				if (mtd_erase(m, b) && mtd_erase(m, b)) {
					if (retire_block(m, b))
						return -1;
					continue;
				}
				first = (int)b;
				first_n = n;
			} else {
				int r = write_block(m, img, index, b, used, n);
				if (r < 0)
					return -1;
				if (r)
					continue;
			}
			used += n;
			if (progress) {
				done_bytes += n;
				status(5 + (unsigned)(done_bytes * 85 / all_bytes), 3, "writing the %s", section_names[index]);
			}
		}
		if (used != length)
			return -1;
		if (first < 0)
			return 0;
		int r = write_block(m, img, index, (unsigned)first, 0, first_n);
		if (r <= 0)
			return r;
	}
}

/* Whether section INDEX is already what partition M starts with, reading it
 * the way it was written (bad blocks skipped). */
static int section_on_flash(struct mtd *m, const struct image *img, int index)
{
	uint32_t length = img->section[index].length, seen = 0;
	for (unsigned b = 0; b < mtd_blocks(m) && seen < length; b++) {
		if (mtd_bad(m, b))
			continue;
		uint32_t n = length - seen < m->erasesize ? length - seen : m->erasesize;
		if (mtd_read(m, b, back, m->erasesize) ||
		    pread(img->fd, block, n, img->section[index].offset + seen) != (ssize_t)n ||
		    memcmp(block, back, n))
			return 0;
		seen += n;
	}
	return seen == length;
}

/* The boot bank record stock's ar_bsel writes in the first page of every
 * erase block of the sel partition: "BSEL", the bank, its complement, a fixed
 * tag. */
static int select_bank(int bank)
{
	struct mtd m;
	unsigned good = 0;
	if (mtd_open(&m, 2))
		return -1;
	memset(block, 0xff, m.writesize);
	memcpy(block, "BSEL", 4);
	block[4] = (unsigned char)bank;
	block[5] = (unsigned char)(0xff ^ bank);
	memcpy(block + 6, "\xee\x98\x0c\x53", 4);
	for (unsigned b = 0; b < mtd_blocks(&m); b++) {
		if (mtd_bad(&m, b))
			continue;
		if (take_block(&m, b, block, m.writesize)) {
			if (retire_block(&m, b)) {
				close(m.fd);
				return -1;
			}
			continue;
		}
		good++;
	}
	close(m.fd);
	return good ? 0 : -1;
}

/* The bank the boot record names: the first intact record, as U-Boot and
 * ar_bsel read it; -1 when none is. */
static int selected_bank(void)
{
	struct mtd m;
	int bank = -1;
	if (mtd_open(&m, 2))
		return -1;
	for (unsigned b = 0; b < mtd_blocks(&m) && bank < 0; b++) {
		if (mtd_bad(&m, b) || mtd_read(&m, b, back, m.writesize))
			continue;
		if (!memcmp(back, "BSEL", 4) && back[4] < 2 && back[5] == (0xff ^ back[4]) &&
		    !memcmp(back + 6, "\xee\x98\x0c\x53", 4))
			bank = back[4];
	}
	close(m.fd);
	return bank;
}

/* Bank b's kernel, rootfs and app volume (stock's /proc/mtd). */
static const int bank_mtd[2][SECTIONS] = {{0, 1, 3, 6, 8}, {0, 1, 4, 7, 9}};

/* ---------------------------------------------------- back to stock ---- */

/* The first good block of M, or -1. */
static int first_good(struct mtd *m)
{
	for (unsigned b = 0; b < mtd_blocks(m); b++)
		if (!mtd_bad(m, b))
			return (int)b;
	return -1;
}

/* A UBI erase-counter header with its CRC (UBI's CRC-32: ~0 in, no final
 * complement), at the start of a block: its data offset, else 0. */
static uint32_t ubi_data_offset(const struct mtd *m, const unsigned char *b)
{
	if (memcmp(b, "UBI#", 4) || fpvos_get_be32(b + 60) != fpvos_crc32_update(~0U, b, 60))
		return 0;
	uint32_t d = fpvos_get_be32(b + 20);
	return d >= 64 && d < m->erasesize && !(d % 8) ? d : 0;
}

/* What every fpvOS app volume has and no stock one does: the air/ directory
 * (every fpvOS image since the first) and what is in it, and the stock
 * updater moved aside. */
static const char *const fpvos_names[] = {"air", "fpvos-usb", "kestrel-air.version", "ar_fpvhs_upgrade.stock"};

/* The names in the UBIFS directory entries of one block of an app volume, P,
 * its data at D: *fpvos 1 when one is fpvOS's, *updater 1 when stock's
 * ar_fpvhs_upgrade is there. Each entry's CRC is checked; obsolete entries
 * count too, so an fpvOS name anywhere is fpvOS. */
static void block_names(const unsigned char *b, uint32_t d, uint32_t size, int *fpvos, int *updater)
{
	/* UBIFS nodes are 8-byte aligned in the LEB; a directory entry (2) or an
	 * extended attribute entry (3) is 56 bytes, the name and its NUL. */
	for (uint32_t o = d; o + 57 <= size; o += 8) {
		const unsigned char *p = b + o;
		if (fpvos_get_le32(p) != 0x06101831 || (p[20] != 2 && p[20] != 3))
			continue;
		uint32_t len = fpvos_get_le32(p + 16), nlen = p[50] | p[51] << 8;
		if (len != 57 + nlen || len > size - o ||
		    fpvos_get_le32(p + 4) != fpvos_crc32_update(~0U, p + 8, len - 8))
			continue;
		for (unsigned i = 0; i < sizeof(fpvos_names) / sizeof(*fpvos_names); i++)
			if (nlen == strlen(fpvos_names[i]) && !memcmp(p + 56, fpvos_names[i], nlen))
				*fpvos = 1;
		if (nlen == 16 && !memcmp(p + 56, "ar_fpvhs_upgrade", 16))
			*updater = 1;
	}
}

/* Those of app volume M, read off the flash (nothing attached). -1 when the
 * volume's first good block has no UBI header. */
static int app_names(struct mtd *m, int *fpvos, int *updater)
{
	int first = first_good(m);
	*fpvos = *updater = 0;
	if (first < 0 || mtd_read(m, (unsigned)first, back, m->erasesize) || !ubi_data_offset(m, back))
		return -1;
	for (unsigned b = (unsigned)first; b < mtd_blocks(m); b++) {
		uint32_t d;
		if (mtd_bad(m, b) || mtd_read(m, b, back, m->erasesize) || !(d = ubi_data_offset(m, back)))
			continue;
		block_names(back, d, m->erasesize, fpvos, updater);
	}
	return 0;
}

/* Whether IMG is stock firmware (Caddx's, flashed from fpvOS to go back):
 * stock's updater in its app volume and nothing of fpvOS's. M: an app volume's
 * partition, for its geometry. */
static int image_is_stock(const struct image *img, const struct mtd *m)
{
	int fpvos = 0, updater = 0;
	for (uint32_t at = 0; at < img->section[4].length; at += m->erasesize) {
		uint32_t n = img->section[4].length - at, d;
		if (n > m->erasesize)
			n = m->erasesize;
		memset(back, 0xff, m->erasesize);
		if (pread(img->fd, back, n, img->section[4].offset + at) == (ssize_t)n && (d = ubi_data_offset(m, back)))
			block_names(back, d, m->erasesize, &fpvos, &updater);
	}
	return updater && !fpvos;
}

/* Whether BANK holds stock firmware, whole: a kernel (FIT or legacy uImage,
 * as far as its header goes), a UBI rootfs, and a UBI app volume with stock's
 * updater (the way back to fpvOS) and nothing of fpvOS's. 0 yes, 3 it holds
 * fpvOS, 4 no intact stock; WHY says what. A bank fpvOS's installer was cut
 * off writing has no UBI header in its app volume's first block (written
 * last), so it is never taken for stock. */
static int stock_firmware(int bank, char *why, size_t why_size)
{
	struct mtd m;
	int first, fpvos, updater;
	for (int i = 2; i < SECTIONS; i++)
		if (mtd_in_use(bank_mtd[bank][i])) {
			snprintf(why, why_size, "mtd%d is in use", bank_mtd[bank][i]);
			return 4;
		}
	if (mtd_open(&m, bank_mtd[bank][2])) {
		snprintf(why, why_size, "cannot open mtd%d", bank_mtd[bank][2]);
		return 4;
	}
	first = first_good(&m);
	int kernel = first >= 0 && !mtd_read(&m, (unsigned)first, back, m.erasesize) &&
		(!memcmp(back, "\xd0\x0d\xfe\xed", 4) || !memcmp(back, "\x27\x05\x19\x56", 4)) &&
		fpvos_get_be32(back + 4) >= 64 && fpvos_get_be32(back + 4) <= m.size;
	close(m.fd);
	if (!kernel) {
		snprintf(why, why_size, "no kernel in bank %d", bank);
		return 4;
	}
	if (mtd_open(&m, bank_mtd[bank][3])) {
		snprintf(why, why_size, "cannot open mtd%d", bank_mtd[bank][3]);
		return 4;
	}
	first = first_good(&m);
	int rootfs = first >= 0 && !mtd_read(&m, (unsigned)first, back, m.erasesize) && ubi_data_offset(&m, back);
	close(m.fd);
	if (!rootfs) {
		snprintf(why, why_size, "no root filesystem in bank %d", bank);
		return 4;
	}
	if (mtd_open(&m, bank_mtd[bank][4])) {
		snprintf(why, why_size, "cannot open mtd%d", bank_mtd[bank][4]);
		return 4;
	}
	int r = app_names(&m, &fpvos, &updater);
	close(m.fd);
	if (r) {
		snprintf(why, why_size, "no app volume in bank %d", bank);
		return 4;
	}
	if (fpvos) {
		snprintf(why, why_size, "bank %d holds fpvOS", bank);
		return 3;
	}
	if (!updater) {
		snprintf(why, why_size, "bank %d has no stock updater", bank);
		return 4;
	}
	snprintf(why, why_size, "bank %d holds stock firmware", bank);
	return 0;
}

/* The receiver's "stock": the boot bank switched to the other one, only when
 * that holds stock firmware (a first install from stock leaves it there, and
 * fpvOS updates keep it). The reboot follows the reply. */
static int stock_return(void)
{
	char why[96];
	if (exists("/run/bootsel0") == exists("/run/bootsel1")) {
		fprintf(stderr, "fpvos-update: stock: the booted bank is unknown\n");
		return 4;
	}
	int bank = !exists("/run/bootsel1");
	int r = stock_firmware(bank, why, sizeof(why));
	fprintf(stderr, "fpvos-update: stock: %s\n", why);
	if (r)
		return r;
	if (select_bank(bank)) {
		fprintf(stderr, "fpvos-update: stock: the boot bank record did not write\n");
		return 1;
	}
	fprintf(stderr, "fpvos-update: stock: bank %d selected\n", bank);
	return 0;
}

/* What the host asks before an install (command 211): that fpvOS updates keep
 * stock here, and what the other bank holds. */
int fpvos_board_banks(char *out, size_t size)
{
	char why[96];
	if (exists("/run/bootsel0") == exists("/run/bootsel1"))
		return -1;
	int bank = !exists("/run/bootsel1");
	int r = stock_firmware(bank, why, sizeof(why));
	return snprintf(out, size, "keeps-stock 1\nbank %d\nother %s\n", !bank, !r ? "stock" : r == 3 ? "fpvos" : "none");
}

/* ------------------------------------------ the bank it runs from ----- */

/* The UBI device partition NUMBER is attached as, or -1. */
static int ubi_of(int number)
{
	char p[PATH_MAX], text[32];
	for (int i = 0; i < 32; i++) {
		snprintf(p, sizeof(p), "/sys/class/ubi/ubi%d/mtd_num", i);
		if (!read_text(p, text, sizeof(text)) && atoi(text) == number)
			return i;
	}
	return -1;
}

/* Whether the volume the running system has open as UBI device UBI holds what
 * section INDEX would put there: every logical block of the image, read through
 * UBI (which moves blocks about and rewrites its own tables, so the partition
 * itself need not be the image any more). */
static int volume_is_image(int ubi, const struct mtd *m, const struct image *img, int index)
{
	char p[PATH_MAX];
	int same = 0;
	snprintf(p, sizeof(p), "/dev/ubi%d_0", ubi);
	char dev[PATH_MAX];
	at(dev, sizeof(dev), p);
	int fd = open(dev, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return 0;
	for (uint32_t o = 0; o < img->section[index].length; o += m->erasesize) {
		uint32_t n = img->section[index].length - o, d, v;
		if (n > m->erasesize)
			n = m->erasesize;
		memset(block, 0xff, m->erasesize);
		if (pread(img->fd, block, n, img->section[index].offset + o) != (ssize_t)n || !(d = ubi_data_offset(m, block)))
			goto no;
		v = fpvos_get_be32(block + 16);
		if (v < 64 || v > d - 64)
			goto no;
		if (memcmp(block + v, "UBI!", 4))
			continue;               /* a block with nothing in it */
		uint32_t volume = fpvos_get_be32(block + v + 8), lnum = fpvos_get_be32(block + v + 12), leb = m->erasesize - d;
		if (volume >= 0x7fffefff)
			continue;               /* UBI's own */
		if (volume || pread(fd, back, leb, (off_t)lnum * leb) != (ssize_t)leb || memcmp(back, block + d, leb))
			goto no;
		same = 1;
	}
	close(fd);
	return same;
no:
	close(fd);
	return 0;
}

/* Whether process PID has anything of DIR's open, runs from it or stands in
 * it. */
static int uses(const char *pid, const char *dir)
{
	static const char *const links[] = {"cwd", "exe", "root"};
	char p[PATH_MAX], to[PATH_MAX];
	size_t len = strlen(dir);
	ssize_t n;
	for (unsigned i = 0; i < 3; i++) {
		snprintf(p, sizeof(p), "/proc/%s/%s", pid, links[i]);
		if ((n = readlink(p, to, sizeof(to) - 1)) > 0 && (to[n] = 0, !strncmp(to, dir, len)) && (!to[len] || to[len] == '/'))
			return 1;
	}
	snprintf(p, sizeof(p), "/proc/%s/fd", pid);
	DIR *d = opendir(p);
	struct dirent *e;
	int found = 0;
	while (d && !found && (e = readdir(d))) {
		char f[PATH_MAX + 300];
		snprintf(f, sizeof(f), "%s/%s", p, e->d_name);
		found = (n = readlink(f, to, sizeof(to) - 1)) > 0 && (to[n] = 0, !strncmp(to, dir, len)) && to[len] == '/';
	}
	if (d)
		closedir(d);
	return found;
}

/* Lets go of app volume partition NUMBER: unmounted and detached, so that it
 * can be written. In the clean system only: nothing there needs it any more (the
 * updater runs from /tmp), but what stock's script started from its directory
 * still stands in it (telnetd) and is ended. -1 when it stays in use; nothing
 * has been written then. */
static int release_volume(int number)
{
	int ubi = ubi_of(number);
	if (ubi < 0)
		return mtd_in_use(number) ? -1 : 0;
	if (simulated()) {
		char p[PATH_MAX], q[64];
		if (exists("/usrdata.busy"))
			return -1;
		snprintf(q, sizeof(q), "/sys/class/ubi/ubi%d/mtd_num", ubi);
		at(p, sizeof(p), q);
		return unlink(p);
	}
	for (int attempt = 0; attempt < 20; attempt++) {
		char line[1024], device[64], where[256], mine[32];
		int mounted = 0;
		size_t len = (size_t)snprintf(mine, sizeof(mine), "/dev/ubi%d_", ubi);
		FILE *f = fopen("/proc/mounts", "r");
		if (!f)
			return -1;
		while (fgets(line, sizeof(line), f)) {
			if (sscanf(line, "%63s %255s", device, where) != 2 || strncmp(device, mine, len))
				continue;
			if (!umount2(where, 0))
				continue;
			mounted = 1;
			DIR *d = opendir("/proc");
			struct dirent *e;
			while (d && (e = readdir(d))) {
				pid_t pid = (pid_t)atoi(e->d_name);
				if (pid > 1 && pid != getpid() && pid != getppid() && uses(e->d_name, where)) {
					fprintf(stderr, "fpvos-update: process %d is in %s: ended\n", (int)pid, where);
					kill(pid, SIGKILL);
				}
			}
			if (d)
				closedir(d);
		}
		fclose(f);
		if (!mounted) {
			int32_t device_number = ubi, ctrl = open("/dev/ubi_ctrl", O_RDONLY | O_CLOEXEC);
			int r = ctrl < 0 ? -1 : ioctl(ctrl, UBI_IOCDET, &device_number);
			if (ctrl >= 0)
				close(ctrl);
			if (!r)
				return 0;
		}
		usleep(100000);
	}
	return -1;
}

/* Makes the bank the unit runs from writable: SKIP says which sections stay as
 * they are because the flash has them already. The root filesystem of the Lite
 * is in use throughout: fpvOS's images all carry stock's, unchanged, so it is
 * the one already there, or the image is refused. (The GT Pro's update system
 * is wholly in RAM and none of its bank is in use.) */
static int own_bank_ready(const struct image *img, int bank, int skip[SECTIONS], char *why, size_t why_size)
{
	for (int i = 2; i < 4; i++) {
		struct mtd m;
		if (mtd_open(&m, bank_mtd[bank][i])) {
			snprintf(why, why_size, "cannot open mtd%d", bank_mtd[bank][i]);
			return -1;
		}
		int ubi = ubi_of(bank_mtd[bank][i]), used = mtd_in_use(bank_mtd[bank][i]);
		skip[i] = ubi >= 0 ? volume_is_image(ubi, &m, img, i) : !used && section_on_flash(&m, img, i);
		close(m.fd);
		if (used && !skip[i]) {
			snprintf(why, why_size, "another %s: go back to stock, install there", section_names[i]);
			return -1;
		}
	}
	if (release_volume(bank_mtd[bank][4])) {
		snprintf(why, why_size, "the app volume is in use");
		return -1;
	}
	return 0;
}

static int install(const char *path)
{
	struct image img;
	char why[96];
	int booted;
	snprintf(status_path, sizeof(status_path), "%s/status", dirname(strdupa(path)));
	status(0, 3, "checking the image");
	if (exists("/run/bootsel0") == exists("/run/bootsel1")) {
		status(0, -1, "install failed: the booted bank is unknown");
		return 1;
	}
	booted = exists("/run/bootsel1");
	if (image_open(&img, path, why, sizeof(why))) {
		status(0, -1, "install failed: %s", why);
		return 1;
	}
	/* Stock on the other bank stays there: an fpvOS image goes over the
	 * fpvOS that is running. Stock's own image goes over the stock there. */
	int bank = !booted, own = 0, skip[SECTIONS] = {0};
	if (!stock_firmware(bank, why, sizeof(why))) {
		struct mtd m;
		if (mtd_open(&m, bank_mtd[bank][4])) {
			status(0, -1, "install failed: cannot open mtd%d", bank_mtd[bank][4]);
			return 1;
		}
		own = !image_is_stock(&img, &m);
		close(m.fd);
		if (own)
			bank = booted;
	}
	int fallback = !bank;           /* what a power cut meanwhile starts */
	fprintf(stderr, "fpvos-update: image %u.%u.%u, booted bank %d, writing bank %d%s\n",
		img.version[0], img.version[1], img.version[2], booted, bank, own ? ", stock stays on the other" : "");
	all_bytes = done_bytes = 0;
	new_bad = 0;
	failure[0] = 0;
	for (int i = 2; i < SECTIONS; i++) {
		if (!own && img.section[i].upgrade && mtd_in_use(bank_mtd[bank][i])) {
			status(0, -1, "install failed: mtd%d is in use", bank_mtd[bank][i]);
			return 1;
		}
		if (img.section[i].upgrade)
			all_bytes += img.section[i].length;
	}
	if (!all_bytes || !img.section[2].upgrade || !img.section[3].upgrade || !img.section[4].upgrade) {
		/* A bank is switched to whole or not at all. */
		status(0, -1, "install failed: the image lacks a kernel, rootfs or app volume");
		return 1;
	}
	for (int i = 2; i < SECTIONS; i++) {
		struct mtd m;
		if (mtd_open(&m, bank_mtd[bank][i])) {
			status(0, -1, "install failed: cannot open mtd%d", bank_mtd[bank][i]);
			return 1;
		}
		int fits = img.section[i].length <= m.size;
		close(m.fd);
		if (!fits) {
			status(0, -1, "install failed: the %s does not fit mtd%d", section_names[i], bank_mtd[bank][i]);
			return 1;
		}
	}
	if (own) {
		if (own_bank_ready(&img, bank, skip, why, sizeof(why))) {
			status(0, -1, "install failed: %.47s", why);
			return 1;
		}
		for (int i = 2; i < SECTIONS; i++)
			if (skip[i]) {
				fprintf(stderr, "fpvos-update: the %s on the flash is the image's: not written\n", section_names[i]);
				all_bytes -= img.section[i].length;
			}
	}
	/* The record names the bank that is not written, before anything is: stock's
	 * when fpvOS rewrites its own, else the booted one, which is running and so
	 * boots (an install with no restart since names the other). A power cut
	 * mid-write would boot a half-written bank otherwise. */
	int selected = selected_bank();
	if (selected != fallback) {
		fprintf(stderr, "fpvos-update: the boot record names bank %d: selecting bank %d before writing bank %d\n",
			selected, fallback, bank);
		status(4, 3, "selecting bank %d while bank %d is written", fallback, bank);
		if (select_bank(fallback)) {
			if (failure[0])
				status(0, -1, "install failed: %s", failure);
			else
				status(0, -1, "install failed: the boot bank record did not write");
			return 1;
		}
	}
	status(5, 3, "writing bank %d", bank);
	/* First the app volume's first block erased: from here until it is
	 * written, last, the bank is never taken for stock (stock_firmware). */
	{
		struct mtd m;
		int first;
		if (mtd_open(&m, bank_mtd[bank][4])) {
			status(0, -1, "install failed: cannot open mtd%d", bank_mtd[bank][4]);
			return 1;
		}
		while ((first = first_good(&m)) >= 0 && mtd_erase(&m, (unsigned)first))
			mtd_mark_bad(&m, (unsigned)first);
		close(m.fd);
	}
	for (int i = 2; i < SECTIONS; i++) {
		struct mtd m;
		if (skip[i])
			continue;
		if (mtd_open(&m, bank_mtd[bank][i])) {
			status(0, -1, "install failed: cannot open mtd%d", bank_mtd[bank][i]);
			return 1;
		}
		int r = write_section(&m, &img, i, 1, 1, i == 4);
		close(m.fd);
		if (r && failure[0]) {
			status(0, -1, "install failed: %s", failure);
			return 1;
		}
		if (r) {
			status(0, -1, "install failed: the %s did not fit mtd%d", section_names[i], bank_mtd[bank][i]);
			return 1;
		}
	}
	/* U-Boot and its environment have one copy each: written only when the
	 * image has one that differs from the flash's (fpvOS images keep the
	 * stock 18.21.10 U-Boot, and every stock image has the same
	 * environment). */
	for (int i = 0; i < 2; i++) {
		if (!img.section[i].upgrade || !img.section[i].length)
			continue;
		struct mtd m;
		if (mtd_open(&m, bank_mtd[bank][i])) {
			status(0, -1, "install failed: cannot open mtd%d", bank_mtd[bank][i]);
			return 1;
		}
		int same = section_on_flash(&m, &img, i), r = 0;
		if (same) {
			fprintf(stderr, "fpvos-update: the %s on the flash is the image's: not written\n",
				section_names[i]);
		} else {
			status(91 + i * 3, 3, "writing the %s", section_names[i]);
			r = write_section(&m, &img, i, 0, 0, 0);
		}
		close(m.fd);
		if (r) {
			if (failure[0])
				status(0, -1, "install failed: %s", failure);
			else
				status(0, -1, "install failed: the %s did not write", section_names[i]);
			return 1;
		}
	}
	status(97, 3, "switching to bank %d", bank);
	if (select_bank(bank)) {
		if (failure[0])
			status(0, -1, "install failed: %s", failure);
		else
			status(0, -1, "install failed: the boot bank record did not write");
		return 1;
	}
	close(img.fd);
	unlink(path);
	status(100, 4, "installed in bank %d", bank);
	return 0;
}

static int verify(const char *path)
{
	struct image img;
	char why[96];
	if (image_open(&img, path, why, sizeof(why))) {
		fprintf(stderr, "fpvos-update: %s\n", why);
		return 1;
	}
	return 0;
}

/* --------------------------------------------------------- helper ------ */

static int do_reboot(void)
{
	leave_bridge();
	sync();
	if (simulated()) {
		char p[PATH_MAX];
		at(p, sizeof(p), "/rebooted");
		FILE *f = fopen(p, "w");
		if (f)
			fclose(f);
		return 0;
	}
	/* The clean system runs from RAM, its reboot copied to /tmp by stock. */
	if (getenv("FPVOS_LITE_CLEAN") && access("/tmp/reboot", X_OK) == 0)
		execl("/tmp/reboot", "reboot", (char *)NULL);
	execlp("reboot", "reboot", (char *)NULL);
	reboot(RB_AUTOBOOT);
	return 1;
}

/* What the receiver asks its helper (it runs this executable again). */
static int helper(int argc, char **argv)
{
	const char *op = argc > 1 ? argv[1] : "", *file = argc > 2 ? argv[2] : "";
	cut_after = getenv("FPVOS_LITE_CUT_AFTER") ? atol(getenv("FPVOS_LITE_CUT_AFTER")) : -1;
	read_app_version();
	if (!strcmp(op, "clean")) {
		/* Stock's way into its clean system: a flag file and a reboot. */
		char p[PATH_MAX];
#ifdef FPVOS_ASCENT_GT_PRO
		/* fpvOS's own update system, in RAM (usr/sbin/ram-root) */
		if (exists("/run/update-mode"))
			return 0;
		if (!exists("/run/usrdata.mounted")) {
			fprintf(stderr, "the app volume is not mounted\n");
			return 1;
		}
		at(p, sizeof(p), "/usrdata/update-mode");
#else
		leave_bridge();
		at(p, sizeof(p), "/factory/sirius-clean-system-flag");
#endif
		FILE *f = fopen(p, "w");
		if (!f || fputs("usb\n", f) < 0 || fclose(f))
			return 1;
		sync();
		return 10;
	}
	if (!strcmp(op, "reboot"))
		return do_reboot();
	if (!strcmp(op, "install"))
		return install(file);
	if (!strcmp(op, "stock"))
		return stock_return();
	if (!strcmp(op, "verify"))
		return verify(file);
	if (!strcmp(op, "normal") || !strcmp(op, "bridge")) {
		if (access(FPVOS_USB, X_OK))
			return 1;
		execl(FPVOS_USB, "fpvos-usb", "mode", op, (char *)NULL);
		return 1;
	}
	return 2;
}

/* ---------------------------------------------------------- entry ------ */

/* The clean system starts the updater with -c 0 -m 1 only: the board's -t
 * -b -e -r come from what the normal system was started with, kept in the app
 * volume (written only when they change), else -t from fpv_board_type. A file
 * from an updater without -r has three numbers. */
#define BOARD_FILE "/usrdata/fpv/air/updater.board"
static void remember_board(void)
{
#ifdef FPVOS_ASCENT_GT_PRO
	return;
#endif
	char text[64], line[64];
	int t, b, e, r = 0;
	if (!opt_clean) {
		if (!opt_t)
			return;
		snprintf(line, sizeof(line), "%d %d %d %d\n", opt_t, opt_b, opt_e, opt_r);
		if (!read_text(BOARD_FILE, text, sizeof(text)) && !strcmp(text, line))
			return;
		char p[PATH_MAX], tmp[PATH_MAX + 8];
		at(p, sizeof(p), BOARD_FILE);
		snprintf(tmp, sizeof(tmp), "%s.new", p);
		FILE *f = fopen(tmp, "w");
		if (f && fputs(line, f) >= 0 && fclose(f) == 0) {
			rename(tmp, p);
			sync();
		} else if (f) {
			unlink(tmp);
		}
		return;
	}
	if (!opt_t && !read_text(BOARD_FILE, text, sizeof(text)) && sscanf(text, "%d %d %d %d", &t, &b, &e, &r) >= 3) {
		opt_t = t;
		opt_b = b;
		opt_e = e;
		opt_r = r;
	}
	if (!opt_t && (!read_text("/tmp/fpv_board_type", text, sizeof(text)) ||
		       !read_text("/usrdata/fpv/fpv_board_type", text, sizeof(text))))
		opt_t = atoi(text);
}

int fpvos_board_main(int argc, char **argv)
{
	if (getenv("FPVOS_LITE_HELPER"))
		return helper(argc, argv);
	const char *name = strrchr(argv[0], '/');
	name = name ? name + 1 : argv[0];
	if (strcmp(name, "ar_fpvhs_upgrade"))
		return -1;

	opt_clean = 0;
	int c;
	while ((c = getopt(argc, argv, "b:c:d:e:i:m:r:v:t:h")) != -1) {
		switch (c) {
		case 'c': opt_clean = atoi(optarg) == 0; break;
		case 't': opt_t = atoi(optarg); break;
		case 'b': opt_b = atoi(optarg); break;
		case 'e': opt_e = atoi(optarg); break;
		case 'r': opt_r = atoi(optarg); break;
		case 'h': fprintf(stderr, "usage: %s [-c 0|1] [-m 1] [-t 472|482|4722] [-b HW] [-e VER] [-r RF]\n", argv[0]); return 0;
		default: break;
		}
	}
	remember_board();
	read_app_version();
	char sn[24];
	read_sn(sn, sizeof(sn));
	snprintf(serial_number, sizeof(serial_number), "%d_%s", chip_index(chip_id()), sn);
	int last = opt_r ? opt_r : opt_e;
	char model[12];
	snprintf(model, sizeof(model), "%d", opt_t);
	snprintf(hardware, sizeof(hardware), "FPV-Ascent-Sky-%s-V%d.%d-%d.%d",
		 opt_t == 4722 ? "X5A" : model,	/* as stock names the Nexus X5 */
		 opt_b >> 4, opt_b & 15, last >> 4, last & 15);

	/* stock's clean system starts it standing in the app volume, which could
	 * then not be unmounted (release_volume) */
	if (chdir("/"))
		return 1;
	char self[PATH_MAX], tty[PATH_MAX], dir[PATH_MAX];
	ssize_t n = readlink("/proc/self/exe", self, sizeof(self) - 1);
	if (n <= 0)
		return 1;
	self[n] = 0;
	snprintf(tty, sizeof(tty), "%s", getenv("FPVOS_LITE_TTY") ? getenv("FPVOS_LITE_TTY") : "/dev/ttyGS0");
	at(dir, sizeof(dir), "/tmp/fpvos-update");
	mkdir(dir, 0700);
	chmod(dir, 0700);
	setenv("FPVOS_LITE_HELPER", "1", 1);
	if (opt_clean)
		setenv("FPVOS_LITE_CLEAN", "1", 1);
	signal(SIGCHLD, SIG_DFL);
	/* Stock's scripts start this once and never again: it outlives the
	 * serial port, which goes when the gadget switches to RNDIS (58) and a
	 * session that loses its port. */
	for (;;) {
		if (access(tty, F_OK) == 0) {
			pid_t p = fork();
			if (p == 0) {
				char *args[] = {"fpvos-update-receiver", tty, dir, self, NULL};
				fpvos_receiver_clean_at_start = opt_clean;
				_exit(fpvos_receiver_main(4, args));
			}
			while (p > 0 && waitpid(p, NULL, 0) < 0 && errno == EINTR) {
			}
		}
		sleep(1);
	}
}

/* No NAND tool or stock-runtime bootstrap on this board. */
int fpvos_board_image_valid(unsigned index, const unsigned char *data, size_t size, unsigned kind)
{
	(void)index; (void)data; (void)size; (void)kind;
	return 0;
}
int fpvos_nand_main(int argc, char **argv)
{
	(void)argc; (void)argv;
	fprintf(stderr, "no NAND tool on this board\n");
	return 2;
}
int fpvos_bootstrap_main(int argc, char **argv)
{
	(void)argc; (void)argv;
	fprintf(stderr, "no bootstrap on this board\n");
	return 2;
}
