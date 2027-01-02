/* SPDX-License-Identifier: GPL-2.0-or-later */
/* The VRX Pro runs fpvOS from its SD card, so an update cannot write over what
 * is running. The card holds two copies instead, and the partition table says
 * which one starts:
 *
 *   root  slot A  sector  163840, 619 MB   the card image's p2
 *         slot B  sector 1431552, 278 MB   the gap the image leaves after p2
 *   boot  slot X  sector 2000896,  32 MB   first half of the image's p3
 *         slot Y  sector 2066432,  32 MB   its second half
 *
 * Entry 2 of the GPT ("rootfs") is on A or B and entry 3 ("boot") on X or Y.
 * U-Boot finds "boot" by name and starts the FIT there; the kernel mounts
 * /dev/mmcblk1p2. An update writes the two slots not in use while fpvOS runs,
 * reads them back from the card, has the settings copied into the new root,
 * and only then moves the two entries. Both are in one 512-byte sector, so no
 * card ever starts one version's kernel with the other's root.
 *
 * Power lost before the table is touched: the card starts as before. The
 * backup table is written first; while the main one is half written (its
 * entries in, its header not) it is invalid, U-Boot takes the backup, and the
 * new kernel, started with "gpt", does too.
 *
 * Nothing here writes outside the two slots not in use and the two tables:
 * not p1, not the recordings partition, never the unit's own flash (stock).
 * A card laid out any other way than the image's is refused, untouched.
 *
 *   fpvos-update card preflight        can this card be updated (why not, on stderr)
 *   fpvos-update card slots            the slots in use, as command 211 answers
 *   fpvos-update card verify PACKAGE   check a bundle, write nothing
 *   fpvos-update card install PACKAGE  the update; progress in PACKAGE's
 *                                      directory, file "status"
 */
#define _GNU_SOURCE
#define _FILE_OFFSET_BITS 64
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#ifdef __linux__
#include <linux/blkpg.h>
#include <linux/fs.h>
#include <sys/mount.h>
#endif

#include "board.h"
#include "fpvos-bytes.h"
#include "fpvos-bundle.h"

#define SECTOR 512ULL
#define ROOT_A_START 163840ULL
#define ROOT_A_SIZE 1267712ULL
#define ROOT_B_START 1431552ULL
#define ROOT_B_SIZE 569344ULL
#define BOOT_START 2000896ULL
#define BOOT_FULL 131072ULL
#define BOOT_HALF 65536ULL
#define BOOT_Y_START (BOOT_START + BOOT_HALF)
/* Everything from slot A to the end of the image's p3 belongs to entries 2
 * and 3: any other partition reaching in is a card this cannot update. */
#define SLOTS_START ROOT_A_START
#define SLOTS_END (BOOT_START + BOOT_FULL)
#define ROOT_ENTRY 1 /* GPT entry 2, mmcblk1p2 */
#define BOOT_ENTRY 2 /* GPT entry 3, mmcblk1p3 */
#define GPT_ENTRIES_MAX 128
#define ENTRY 128
#define BLOCK (1024U * 1024)
/* The partition number the new root is mounted under while the settings are
 * copied into it: in the kernel only, never in the table. */
#define KEEP_PARTITION 7

/* A test build (CARD_TEST) takes the card, the kernel's view of it and its
 * command line from the environment, counts its writes to the card and stops
 * dead at the one FPVOS_CARD_CUT names: power lost there. Its card is a file,
 * so the settings step is a hook; CARD_TEST_MOUNT keeps the real one, for a
 * loop device. */
#ifdef CARD_TEST
#define env_or(name, fallback) (getenv(name) ? getenv(name) : (fallback))
#else
#define env_or(name, fallback) (fallback)
#endif
#define card_device() env_or("FPVOS_CARD_DEVICE", "/dev/mmcblk1")
#define card_sys() env_or("FPVOS_CARD_SYS", "/sys/class/block")
#define card_cmdline() env_or("FPVOS_CARD_CMDLINE", "/proc/cmdline")
#define keep_helper() env_or("FPVOS_CARD_KEEP", "/usr/libexec/fpvos-update-keep")
#define keep_mount() env_or("FPVOS_CARD_MOUNT", "/run/fpvos-update/new-root")
#define running_root() env_or("FPVOS_CARD_ROOT", "/")
/* The card's name to the kernel: "mmcblk1", whose partition N is mmcblk1pN. */
static const char *card_name(void)
{
	const char *slash = strrchr(card_device(), '/');
	return slash ? slash + 1 : card_device();
}

static char why[160];
static int fail(const char *format, ...)
{
	va_list a;
	va_start(a, format);
	vsnprintf(why, sizeof(why), format, a);
	va_end(a);
	return -1;
}

/* ---- SHA-256 ------------------------------------------------------------ */

struct sha256 {
	uint32_t h[8];
	uint64_t n;
	unsigned char block[64];
};
static const uint32_t sha256_k[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
	0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
	0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
	0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
	0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
	0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
	0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
	0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))
static void sha256_block(struct sha256 *s, const unsigned char *p)
{
	uint32_t w[64], v[8];
	for (int i = 0; i < 16; i++)
		w[i] = fpvos_get_be32(p + 4 * i);
	for (int i = 16; i < 64; i++)
		w[i] = w[i - 16] + (ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3)) + w[i - 7] +
		       (ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10));
	memcpy(v, s->h, sizeof(v));
	for (int i = 0; i < 64; i++) {
		uint32_t t1 = v[7] + (ROR(v[4], 6) ^ ROR(v[4], 11) ^ ROR(v[4], 25)) +
			      ((v[4] & v[5]) ^ (~v[4] & v[6])) + sha256_k[i] + w[i];
		uint32_t t2 = (ROR(v[0], 2) ^ ROR(v[0], 13) ^ ROR(v[0], 22)) +
			      ((v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]));
		memmove(v + 1, v, 7 * sizeof(v[0]));
		v[4] += t1;
		v[0] = t1 + t2;
	}
	for (int i = 0; i < 8; i++)
		s->h[i] += v[i];
}
static void sha256_start(struct sha256 *s)
{
	static const uint32_t start[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
					  0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
	memcpy(s->h, start, sizeof(start));
	s->n = 0;
}
static void sha256_add(struct sha256 *s, const unsigned char *p, size_t n)
{
	while (n) {
		size_t at = s->n % 64, k = 64 - at < n ? 64 - at : n;
		memcpy(s->block + at, p, k);
		s->n += k;
		p += k;
		n -= k;
		if (s->n % 64 == 0)
			sha256_block(s, s->block);
	}
}
static void sha256_hex(struct sha256 *s, char out[65])
{
	uint64_t bits = s->n * 8;
	unsigned char pad[72] = {0x80}, length[8];
	for (int i = 0; i < 8; i++)
		length[i] = bits >> (56 - 8 * i);
	sha256_add(s, pad, (s->n % 64 < 56 ? 56 : 120) - s->n % 64);
	sha256_add(s, length, 8);
	for (int i = 0; i < 8; i++)
		snprintf(out + 8 * i, 9, "%08x", (unsigned)s->h[i]);
}

/* ---- the card ----------------------------------------------------------- */

static int card = -1;
static uint64_t card_sectors;
static long writes;

static int card_open(void)
{
	struct stat st;
	card = open(card_device(), O_RDWR | O_CLOEXEC);
	if (card < 0 || fstat(card, &st))
		return fail("no SD card (%s)", card_device());
	uint64_t bytes = 0;
#ifdef BLKGETSIZE64
	if (S_ISBLK(st.st_mode) && ioctl(card, BLKGETSIZE64, &bytes))
		bytes = 0;
#endif
	if (S_ISREG(st.st_mode))
		bytes = (uint64_t)st.st_size;
#ifndef CARD_TEST
	if (!S_ISBLK(st.st_mode))
		return fail("%s is not a card", card_device());
#endif
	card_sectors = bytes / SECTOR;
	if (card_sectors < SLOTS_END + 34)
		return fail("the card is too small");
	return 0;
}
static int read_all(int fd, void *buf, size_t n, off_t off)
{
	unsigned char *p = buf;
	while (n) {
		ssize_t k = pread(fd, p, n, off);
		if (k < 0 && errno == EINTR)
			continue;
		if (k <= 0)
			return -1;
		p += k;
		n -= (size_t)k;
		off += k;
	}
	return 0;
}
/* Every write to the card goes through here. */
static int card_write(const void *buf, size_t n, uint64_t sector)
{
	const unsigned char *p = buf;
	off_t off = (off_t)(sector * SECTOR);
#ifdef CARD_TEST
	const char *cut = getenv("FPVOS_CARD_CUT");
	if (cut && writes + 1 == atol(cut)) {
		/* power lost in this write: of several sectors, the first half
		 * got there; one sector is written whole or not at all */
		size_t part = n / 2 / SECTOR * SECTOR;
		if (part && pwrite(card, p, part, off) < 0) {
		}
		fsync(card);
		_exit(99);
	}
#endif
	writes++;
	while (n) {
		ssize_t k = pwrite(card, p, n, off);
		if (k < 0 && errno == EINTR)
			continue;
		if (k <= 0)
			return fail("the card refused a write (sector %llu)", (unsigned long long)sector);
		p += k;
		n -= (size_t)k;
		off += k;
	}
	return 0;
}
static int card_sync(void)
{
	if (fsync(card))
		return fail("the card did not take the data");
#ifdef POSIX_FADV_DONTNEED
	posix_fadvise(card, 0, 0, POSIX_FADV_DONTNEED);
#endif
	return 0;
}
/* The SHA-256 of BYTES from SECTOR on, read from the card itself where the
 * kernel can (O_DIRECT), not from what was just written to its cache. */
static int card_hash(uint64_t sector, uint64_t bytes, char hex[65], void (*progress)(uint64_t, uint64_t))
{
	int fd = -1;
	void *buf = NULL;
	struct sha256 s;
#ifdef O_DIRECT
	fd = open(card_device(), O_RDONLY | O_DIRECT | O_CLOEXEC);
#endif
	if (fd < 0)
		fd = open(card_device(), O_RDONLY | O_CLOEXEC);
	if (fd < 0 || posix_memalign(&buf, 4096, BLOCK)) {
		if (fd >= 0)
			close(fd);
		return fail("the card cannot be read back");
	}
	sha256_start(&s);
	for (uint64_t done = 0; done < bytes;) {
		uint64_t left = bytes - done;
		/* whole sectors for O_DIRECT; only the bytes written count */
		size_t want = left > BLOCK ? BLOCK : (size_t)((left + SECTOR - 1) / SECTOR * SECTOR);
		if (read_all(fd, buf, want, (off_t)(sector * SECTOR + done))) {
			free(buf);
			close(fd);
			return fail("the card cannot be read back (sector %llu)",
				    (unsigned long long)(sector + done / SECTOR));
		}
		sha256_add(&s, buf, left > want ? want : (size_t)left);
		done += left > want ? want : left;
		if (progress)
			progress(done, bytes);
	}
	free(buf);
	close(fd);
	sha256_hex(&s, hex);
	return 0;
}

/* ---- the partition table ------------------------------------------------- */

struct table {
	unsigned char header[SECTOR];
	unsigned char entries[GPT_ENTRIES_MAX * ENTRY];
	uint64_t at, entries_at, other;
	uint32_t count;
};
/* The table whose header is at sector AT: 0 when it is whole (signature, both
 * checksums, entries of the size and number this handles). */
static int table_read(struct table *t, uint64_t at)
{
	unsigned char h[SECTOR];
	if (at >= card_sectors || read_all(card, t->header, SECTOR, (off_t)(at * SECTOR)))
		return -1;
	memcpy(h, t->header, SECTOR);
	uint32_t size = fpvos_get_le32(h + 12), crc = fpvos_get_le32(h + 16);
	if (memcmp(h, "EFI PART", 8) || size < 92 || size > SECTOR)
		return -1;
	memset(h + 16, 0, 4);
	if (fpvos_crc32(h, size) != crc || fpvos_get_le64(h + 24) != at)
		return -1;
	t->at = at;
	t->other = fpvos_get_le64(h + 32);
	t->entries_at = fpvos_get_le64(h + 72);
	t->count = fpvos_get_le32(h + 80);
	if (fpvos_get_le32(h + 84) != ENTRY || t->count < 4 || t->count > GPT_ENTRIES_MAX ||
	    t->entries_at >= card_sectors ||
	    read_all(card, t->entries, (size_t)t->count * ENTRY, (off_t)(t->entries_at * SECTOR)) ||
	    fpvos_crc32(t->entries, (size_t)t->count * ENTRY) != fpvos_get_le32(h + 88))
		return -1;
	return 0;
}
static void table_seal(struct table *t)
{
	uint32_t size = fpvos_get_le32(t->header + 12);
	fpvos_put_le32(t->header + 88, fpvos_crc32(t->entries, (size_t)t->count * ENTRY));
	memset(t->header + 16, 0, 4);
	fpvos_put_le32(t->header + 16, fpvos_crc32(t->header, size));
}
static uint64_t entry_first(const struct table *t, unsigned i)
{
	return fpvos_get_le64(t->entries + i * ENTRY + 32);
}
static uint64_t entry_sectors(const struct table *t, unsigned i)
{
	return fpvos_get_le64(t->entries + i * ENTRY + 40) + 1 - entry_first(t, i);
}
static int entry_used(const struct table *t, unsigned i)
{
	return !fpvos_bundle_zeros(t->entries + i * ENTRY, 16);
}
/* Entry I's name is NAME (UTF-16, as the table keeps it). */
static int entry_named(const struct table *t, unsigned i, const char *name)
{
	const unsigned char *p = t->entries + i * ENTRY + 56;
	size_t n = strlen(name);
	for (size_t k = 0; k <= n; k++)
		if (p[2 * k] != (unsigned char)name[k] || p[2 * k + 1])
			return 0;
	return 1;
}
static void entry_place(struct table *t, unsigned i, uint64_t first, uint64_t sectors)
{
	fpvos_put_le64(t->entries + i * ENTRY + 32, first);
	fpvos_put_le64(t->entries + i * ENTRY + 40, first + sectors - 1);
}

struct layout {
	struct table main, backup;
	int backup_good; /* whole, and the same entries as the main one */
	int main_torn;	 /* the main one is not whole: MAIN is the backup's twin */
	char root, boot; /* the slots in use: 'A' or 'B', 'X' or 'Y' */
};
/* A short file's number, or -1. */
static long long file_number(const char *path)
{
	char text[32] = {0};
	FILE *f = fopen(path, "r");
	if (!f)
		return -1;
	if (!fgets(text, sizeof(text), f))
		text[0] = 0;
	fclose(f);
	char *end;
	long long n = strtoll(text, &end, 10);
	return end == text ? -1 : n;
}
/* What the running kernel holds partition N to be, against the table: after
 * an update the two differ until the restart, and nothing more is installed
 * on top. */
static int kernel_agrees(const struct table *t, unsigned i)
{
	char path[256];
	snprintf(path, sizeof(path), "%s/%sp%u/start", card_sys(), card_name(), i + 1);
	long long start = file_number(path);
	snprintf(path, sizeof(path), "%s/%sp%u/size", card_sys(), card_name(), i + 1);
	long long size = file_number(path);
	return start >= 0 && size >= 0 && (uint64_t)start == entry_first(t, i) &&
	       (uint64_t)size == entry_sectors(t, i);
}
/* How far the FIT at SECTOR reaches, in bytes: its tree, and every image the
 * tree places after itself. 0 when there is no FIT, or one this cannot
 * follow. LIMIT bounds what is read. */
static uint64_t fit_extent(int fd, off_t at, uint64_t limit)
{
	unsigned char h[40], *tree = NULL;
	uint64_t extent = 0;
	if (read_all(fd, h, sizeof(h), at) || fpvos_get_be32(h) != 0xd00dfeed)
		return 0;
	uint32_t total = fpvos_get_be32(h + 4), structs = fpvos_get_be32(h + 8),
		 strings = fpvos_get_be32(h + 12);
	if (total < sizeof(h) || total > limit || structs >= total || strings >= total)
		return 0;
	tree = malloc(total);
	if (!tree || read_all(fd, tree, total, at)) {
		free(tree);
		return 0;
	}
	uint64_t base = ((uint64_t)total + 3) & ~3ULL, size = 0, offset = 0, position = 0;
	int depth = 0, have = 0;
	extent = total;
	for (uint32_t p = structs; p + 4 <= total;) {
		uint32_t token = fpvos_get_be32(tree + p);
		p += 4;
		if (token == 1 || token == 2) {
			/* a node's own properties come before its children: the
			 * image it places, if it places one, is known here */
			if (have & 1) {
				uint64_t start = have & 4 ? position : base + offset;
				if (!(have & 6) || start + size > limit)
					goto bad;
				if (start + size > extent)
					extent = start + size;
			}
			have = 0;
			size = offset = position = 0;
		}
		if (token == 1) { /* a node: its name */
			const unsigned char *end = memchr(tree + p, 0, total - p);
			if (!end)
				goto bad;
			p = (uint32_t)((end - tree + 4) & ~3U);
			depth++;
		} else if (token == 2) { /* its end */
			if (--depth < 0)
				goto bad;
		} else if (token == 3) { /* a property */
			if (p + 8 > total)
				goto bad;
			uint32_t length = fpvos_get_be32(tree + p), name = fpvos_get_be32(tree + p + 4);
			p += 8;
			/* STRINGS is inside the tree (checked above): NAME is
			 * held against what is left after it, as the sum of
			 * the two would wrap in 32 bits */
			if (length > total - p || name >= total - strings ||
			    !memchr(tree + strings + name, 0, total - strings - name))
				goto bad;
			const char *key = (const char *)tree + strings + name;
			if (length == 4 && !strcmp(key, "data-size")) {
				size = fpvos_get_be32(tree + p);
				have |= 1;
			} else if (length == 4 && !strcmp(key, "data-offset")) {
				offset = fpvos_get_be32(tree + p);
				have |= 2;
			} else if (length == 4 && !strcmp(key, "data-position")) {
				position = fpvos_get_be32(tree + p);
				have |= 4;
			}
			p = (p + length + 3) & ~3U;
		} else if (token == 9) {
			free(tree);
			return depth ? 0 : extent;
		} else if (token != 4) {
			goto bad;
		}
	}
bad:
	free(tree);
	return 0;
}
/* The card as it is, or why it cannot be updated. */
static int layout_read(struct layout *l)
{
	struct table *t = &l->main;
	l->main_torn = 0;
	if (table_read(t, 1)) {
		/* Power was lost while an update rewrote the main table: the
		 * card started from the backup, which is whole. MAIN is what
		 * the main table will be once it is put back (install does,
		 * before anything else). */
		if (table_read(t, card_sectors - 1) || t->other != 1)
			return fail("the card's partition table is damaged");
		t->at = 1;
		t->other = card_sectors - 1;
		t->entries_at = 2;
		fpvos_put_le64(t->header + 24, t->at);
		fpvos_put_le64(t->header + 32, t->other);
		fpvos_put_le64(t->header + 72, t->entries_at);
		table_seal(t);
		l->main_torn = 1;
	}
	if (t->other != card_sectors - 1)
		return fail("start the goggles once with this card, then update");
	l->backup_good = !table_read(&l->backup, t->other) && l->backup.other == 1 &&
			 l->backup.count == t->count &&
			 !memcmp(l->backup.entries, t->entries, (size_t)t->count * ENTRY);
	if (!entry_used(t, ROOT_ENTRY) || !entry_named(t, ROOT_ENTRY, "rootfs") ||
	    !entry_used(t, BOOT_ENTRY) || !entry_named(t, BOOT_ENTRY, "boot"))
		return fail("not an fpvOS card as this update knows it");
	uint64_t root = entry_first(t, ROOT_ENTRY), root_size = entry_sectors(t, ROOT_ENTRY),
		 boot = entry_first(t, BOOT_ENTRY), boot_size = entry_sectors(t, BOOT_ENTRY);
	if (root == ROOT_A_START && root_size == ROOT_A_SIZE)
		l->root = 'A';
	else if (root == ROOT_B_START && root_size == ROOT_B_SIZE)
		l->root = 'B';
	else
		return fail("the card's system partition is not where fpvOS put it");
	if (boot == BOOT_START && (boot_size == BOOT_FULL || boot_size == BOOT_HALF))
		l->boot = 'X';
	else if (boot == BOOT_Y_START && boot_size == BOOT_HALF)
		l->boot = 'Y';
	else
		return fail("the card's boot partition is not where fpvOS put it");
	for (unsigned i = 0; i < t->count; i++) {
		if (i == ROOT_ENTRY || i == BOOT_ENTRY || !entry_used(t, i))
			continue;
		uint64_t first = entry_first(t, i), end = first + entry_sectors(t, i);
		if (first < SLOTS_END && end > SLOTS_START)
			return fail("partition %u is where the update would go", i + 1);
	}
	if (!kernel_agrees(t, ROOT_ENTRY) || !kernel_agrees(t, BOOT_ENTRY))
		return fail("an update is already installed: restart the goggles first");
	/* The kernel's root is this card's entry 2. */
	char line[1024] = {0}, root_arg[96];
	FILE *f = fopen(card_cmdline(), "r");
	if (f) {
		if (!fgets(line, sizeof(line), f))
			line[0] = 0;
		fclose(f);
	}
	size_t arg_len = (size_t)snprintf(root_arg, sizeof(root_arg), "root=/dev/%sp%d", card_name(), ROOT_ENTRY + 1);
	const char *arg = arg_len < sizeof(root_arg) ? strstr(line, root_arg) : NULL;
	if (!arg || (arg != line && arg[-1] != ' ') ||
	    (arg[arg_len] && arg[arg_len] != ' ' && arg[arg_len] != '\n'))
		return fail("fpvOS is not running from this card's second partition");
	/* A boot image filling the whole of the image's p3 would reach into
	 * slot Y: it is what runs, and is never written over. */
	if (l->boot == 'X' && boot_size == BOOT_FULL) {
		uint64_t reach = fit_extent(card, (off_t)(BOOT_START * SECTOR), BOOT_FULL * SECTOR);
		if (!reach || reach > BOOT_HALF * SECTOR)
			return fail("the card's boot image is not one this update can keep");
	}
	return 0;
}

/* ---- the bundle ----------------------------------------------------------- */

struct bundle {
	int fd;
	char sha256[65];
	uint64_t at[3];
	uint32_t size[3];
	char boot_sha256[65], root_sha256[65], version[64];
	uint64_t root_bytes;
};
static int hash_file(int fd, uint64_t at, uint64_t bytes, char hex[65])
{
	static unsigned char buf[BLOCK];
	struct sha256 s;
	sha256_start(&s);
	while (bytes) {
		size_t want = bytes > BLOCK ? BLOCK : (size_t)bytes;
		if (read_all(fd, buf, want, (off_t)at))
			return -1;
		sha256_add(&s, buf, want);
		at += want;
		bytes -= want;
	}
	sha256_hex(&s, hex);
	return 0;
}
/* A manifest line "KEY VALUE": VALUE into out, or -1. */
static int manifest_value(const char *text, const char *key, char *out, size_t size)
{
	size_t n = strlen(key);
	for (const char *line = text; line && *line; line = strchr(line, '\n') ? strchr(line, '\n') + 1 : NULL) {
		if (strncmp(line, key, n) || line[n] != ' ')
			continue;
		size_t length = strcspn(line + n + 1, "\n");
		if (!length || length >= size)
			return -1;
		memcpy(out, line + n + 1, length);
		out[length] = 0;
		return 0;
	}
	return -1;
}
static int hex64(const char *s)
{
	return strlen(s) == 64 && strspn(s, "0123456789abcdef") == 64;
}
/* The bundle, checked as far as reading it goes: the envelope, every part's
 * SHA-256, the manifest, the boot image's shape and the root's packing. */
static int bundle_open(struct bundle *b, const char *path)
{
	unsigned char h[512];
	struct stat st;
	char text[4097] = {0}, number[32], hash[65];
	b->fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
	if (b->fd < 0 || fstat(b->fd, &st) || !S_ISREG(st.st_mode))
		return fail("no update file");
	if (read_all(b->fd, h, sizeof(h), 0) || !fpvos_bundle_header_valid(h, (uint64_t)st.st_size) ||
	    fpvos_get_le32(h + 88) != 0)
		return fail("not an update for this unit");
	uint64_t at = 512;
	for (unsigned i = 0; i < 3; i++) {
		const unsigned char *entry = FPVOS_BUNDLE_ENTRY(h, i);
		b->at[i] = at;
		b->size[i] = fpvos_get_le32(entry + 32);
		if (hash_file(b->fd, at, b->size[i], hash) || memcmp(hash, entry + 36, 64))
			return fail("the update file is damaged (%s)", fpvos_board.names[i]);
		if (i == 1)
			memcpy(b->boot_sha256, hash, sizeof(hash));
		at += b->size[i];
	}
	if (hash_file(b->fd, 0, (uint64_t)st.st_size, b->sha256))
		return fail("the update file cannot be read");
	if (b->size[0] >= sizeof(text) || read_all(b->fd, text, b->size[0], (off_t)b->at[0]) ||
	    strlen(text) != b->size[0] || strncmp(text, "fpvos-card-update 1\n", 20))
		return fail("the update's manifest is not one this fpvOS reads");
	if (manifest_value(text, "boot-sha256", hash, sizeof(hash)) || strcmp(hash, b->boot_sha256) ||
	    manifest_value(text, "boot-size", number, sizeof(number)) ||
	    strtoull(number, NULL, 10) != b->size[1] ||
	    manifest_value(text, "root-sha256", b->root_sha256, sizeof(b->root_sha256)) ||
	    !hex64(b->root_sha256) || manifest_value(text, "root-size", number, sizeof(number)) ||
	    manifest_value(text, "version", b->version, sizeof(b->version)))
		return fail("the update's manifest does not match its parts");
	b->root_bytes = strtoull(number, NULL, 10);
	if (!b->root_bytes || b->root_bytes % SECTOR || b->root_bytes > ROOT_B_SIZE * SECTOR)
		return fail("the update's system is too large for the card's second slot");
	if (b->size[1] > BOOT_HALF * SECTOR ||
	    fit_extent(b->fd, (off_t)b->at[1], b->size[1]) != b->size[1])
		return fail("the update's boot image is not a whole FIT");
	static const unsigned char xz[6] = {0xfd, '7', 'z', 'X', 'Z', 0};
	unsigned char magic[6];
	if (b->size[2] < 32 || read_all(b->fd, magic, sizeof(magic), (off_t)b->at[2]) || memcmp(magic, xz, 6))
		return fail("the update's system is not packed as this fpvOS unpacks it");
	return 0;
}

/* ---- installing ----------------------------------------------------------- */

static char status_path[512];
static void status(unsigned percent, int state, const char *text)
{
	char tmp[520];
	fprintf(stderr, "card: %s\n", text);
	if (!status_path[0])
		return;
	snprintf(tmp, sizeof(tmp), "%s.new", status_path);
	FILE *f = fopen(tmp, "w");
	if (!f)
		return;
	int bad = fprintf(f, "%u %d %.60s\n", percent, state, text) < 0 || fflush(f) || fsync(fileno(f));
	if (fclose(f) || bad || rename(tmp, status_path))
		unlink(tmp);
}
static unsigned progress_from, progress_to, progress_shown;
static const char *progress_text;
static void progress(uint64_t done, uint64_t all)
{
	unsigned percent = progress_from + (unsigned)((progress_to - progress_from) * done / (all ? all : 1));
	if (percent != progress_shown)
		status(progress_shown = percent, 3, progress_text);
}
static void phase(unsigned from, unsigned to, const char *text)
{
	progress_from = from;
	progress_to = to;
	progress_text = text;
	status(progress_shown = from, 3, text);
}

/* The boot image into the slot at SECTOR, then read back from the card. */
static int write_boot(struct bundle *b, uint64_t sector)
{
	static unsigned char buf[BLOCK];
	char hex[65];
	for (uint64_t done = 0; done < b->size[1];) {
		size_t want = b->size[1] - done > BLOCK ? BLOCK : (size_t)(b->size[1] - done);
		size_t padded = (want + SECTOR - 1) / SECTOR * SECTOR;
		memset(buf, 0, padded);
		if (read_all(b->fd, buf, want, (off_t)(b->at[1] + done)))
			return fail("the update file cannot be read");
		if (card_write(buf, padded, sector + done / SECTOR))
			return -1;
		done += want;
		progress(done, 2ULL * b->size[1]);
	}
	if (card_sync() || card_hash(sector, b->size[1], hex, NULL))
		return -1;
	if (strcmp(hex, b->boot_sha256))
		return fail("the card did not keep the boot image: it may be worn out");
	return 0;
}
/* The root, unpacked by xz as it comes, into the slot at SECTOR. */
static int write_root(struct bundle *b, uint64_t sector)
{
	static unsigned char buf[BLOCK];
	int pipes[2], code = 0;
	char hex[65];
	struct sha256 s;
	if (pipe(pipes))
		return fail("no pipe");
	pid_t xz = fork();
	if (xz < 0) {
		close(pipes[0]);
		close(pipes[1]);
		return fail("cannot start xz");
	}
	if (!xz) {
		/* the root is the bundle's last part: xz reads to its end */
		if (lseek(b->fd, (off_t)b->at[2], SEEK_SET) < 0 || dup2(b->fd, 0) < 0 || dup2(pipes[1], 1) < 0)
			_exit(126);
		close(pipes[0]);
		close(pipes[1]);
		execlp("xz", "xz", "-dc", (char *)NULL);
		_exit(127);
	}
	close(pipes[1]);
	sha256_start(&s);
	uint64_t done = 0;
	int bad = 0, odd = 0;
	for (;;) {
		size_t have = 0;
		while (have < BLOCK) {
			ssize_t k = read(pipes[0], buf + have, BLOCK - have);
			if (k < 0 && errno == EINTR)
				continue;
			if (k < 0)
				bad = fail("xz stopped");
			if (k <= 0)
				break;
			have += (size_t)k;
		}
		if (bad || !have)
			break;
		if (done + have > b->root_bytes) {
			bad = fail("the update's system is not the size its manifest says");
			break;
		}
		if (have % SECTOR) {
			/* the end of what xz gave: how it ended says why */
			odd = 1;
			break;
		}
		sha256_add(&s, buf, have);
		if (card_write(buf, have, sector + done / SECTOR)) {
			bad = -1;
			break;
		}
		done += have;
		progress(done, b->root_bytes);
	}
	close(pipes[0]);
	if (bad)
		kill(xz, SIGKILL);
	while (waitpid(xz, &code, 0) < 0)
		if (errno != EINTR)
			break;
	if (bad)
		return -1;
	if (!WIFEXITED(code) || WEXITSTATUS(code))
		return fail("the update's system did not unpack");
	if (odd)
		return fail("the update's system is not the size its manifest says");
	sha256_hex(&s, hex);
	if (done != b->root_bytes || strcmp(hex, b->root_sha256))
		return fail("the update's system is not what its manifest says");
	return card_sync();
}

static int run(const char *program, const char *a, const char *b, const char *c)
{
	int code;
	pid_t p = fork();
	if (p < 0)
		return -1;
	if (!p) {
		execl(program, program, a, b, c, (char *)NULL);
		_exit(127);
	}
	while (waitpid(p, &code, 0) < 0)
		if (errno != EINTR)
			return -1;
	return WIFEXITED(code) && !WEXITSTATUS(code) ? 0 : -1;
}
/* The settings into the new root, and the bundle's SHA-256 as what it is: the
 * slot is given to the kernel as a partition of its own (never to the table),
 * mounted, filled by the keep helper, and taken away again. */
static int keep_settings(uint64_t sector, uint64_t sectors, const char *sha256)
{
#if defined(CARD_TEST) && !defined(CARD_TEST_MOUNT)
	/* no mount in a test: the helper gets the card and where the root is */
	char at[32], size[32];
	snprintf(at, sizeof(at), "%llu", (unsigned long long)(sector * SECTOR));
	snprintf(size, sizeof(size), "%llu", (unsigned long long)(sectors * SECTOR));
	(void)sha256;
	if (getenv("FPVOS_CARD_KEEP") && run(keep_helper(), card_device(), at, size))
		return fail("the settings could not be copied to the new system");
	return 0;
#else
	struct blkpg_partition part = {.start = (long long)(sector * SECTOR),
				       .length = (long long)(sectors * SECTOR),
				       .pno = KEEP_PARTITION};
	struct blkpg_ioctl_arg arg = {.op = BLKPG_ADD_PARTITION, .datalen = sizeof(part), .data = &part};
	char node[256], path[320];
	const char *at = keep_mount();
	int rc = -1;
	snprintf(node, sizeof(node), "%sp%d", card_device(), KEEP_PARTITION);
	/* one left by a try that was cut short */
	umount2(at, MNT_DETACH);
	arg.op = BLKPG_DEL_PARTITION;
	ioctl(card, BLKPG, &arg);
	arg.op = BLKPG_ADD_PARTITION;
	if (ioctl(card, BLKPG, &arg))
		return fail("the new system cannot be opened (%s)", strerror(errno));
	for (int i = 0; i < 50 && access(node, F_OK); i++)
		usleep(100000);
	mkdir(at, 0700);
	if (mount(node, at, "ext4", MS_NOATIME, NULL)) {
		fail("the new system does not mount (%s)", strerror(errno));
		goto gone;
	}
	if (run(keep_helper(), running_root(), at, NULL)) {
		fail("the settings could not be copied to the new system");
		goto unmount;
	}
	snprintf(path, sizeof(path), "%s/etc/fpvos-installed-sha256", at);
	FILE *f = fopen(path, "w");
	if (!f || fprintf(f, "%s\n", sha256) < 0 || fflush(f) || fsync(fileno(f)) || fclose(f)) {
		fail("the new system cannot be written");
		goto unmount;
	}
	rc = 0;
unmount:
	sync();
	if (umount(at) && !rc)
		rc = fail("the new system did not close (%s)", strerror(errno));
gone:
	arg.op = BLKPG_DEL_PARTITION;
	ioctl(card, BLKPG, &arg);
	rmdir(at);
	return rc;
#endif
}

/* One table, written so that it is whole or plainly not: the sectors of its
 * entries that change, then its header. */
static int table_write(const struct table *t, const struct table *was)
{
	size_t bytes = (size_t)t->count * ENTRY;
	for (size_t at = 0; at < bytes; at += SECTOR) {
		unsigned char sector[SECTOR] = {0};
		size_t n = bytes - at < SECTOR ? bytes - at : SECTOR;
		if (was && !memcmp(t->entries + at, was->entries + at, n))
			continue;
		memcpy(sector, t->entries + at, n);
		if (card_write(sector, SECTOR, t->entries_at + at / SECTOR))
			return -1;
	}
	return card_write(t->header, SECTOR, t->at);
}
/* Entries 2 and 3 onto the new slots: the backup table first, then the main
 * one, each read back. From the first write of the main table on, the card
 * starts the new system. */
static int switch_slots(struct layout *l, char root, char boot)
{
	struct table main = l->main, backup, check;
	entry_place(&main, ROOT_ENTRY, root == 'A' ? ROOT_A_START : ROOT_B_START,
		    root == 'A' ? ROOT_A_SIZE : ROOT_B_SIZE);
	entry_place(&main, BOOT_ENTRY, boot == 'X' ? BOOT_START : BOOT_Y_START, BOOT_HALF);
	table_seal(&main);
	/* The backup: the main one's twin at the card's last sector, its
	 * entries right before it. */
	backup = main;
	backup.at = l->main.other;
	backup.other = 1;
	backup.entries_at = backup.at - ((uint64_t)main.count * ENTRY + SECTOR - 1) / SECTOR;
	fpvos_put_le64(backup.header + 24, backup.at);
	fpvos_put_le64(backup.header + 32, 1);
	fpvos_put_le64(backup.header + 72, backup.entries_at);
	table_seal(&backup);
	if (backup.entries_at <= SLOTS_END)
		return fail("the card is too small");
	/* a backup that was not the main one's twin is written whole */
	if (table_write(&backup, l->backup_good && l->backup.entries_at == backup.entries_at ? &l->backup : NULL) ||
	    card_sync())
		return -1;
	if (table_read(&check, backup.at) || memcmp(check.entries, main.entries, (size_t)main.count * ENTRY))
		return fail("the card did not keep its backup table; nothing changed");
	if (table_write(&main, &l->main) || card_sync() || table_read(&check, 1) ||
	    memcmp(check.entries, main.entries, (size_t)main.count * ENTRY)) {
		/* Put the old one back; if that fails too, the backup table
		 * (the new system) is what the card starts from. */
		struct table old = l->main;
		if (!table_write(&old, NULL) && !card_sync() && !table_read(&check, 1))
			return fail("the card refused its new partition table; nothing changed");
		return fail("the card refused its table: write it again from a computer");
	}
	return 0;
}

static int install(const char *package)
{
	struct layout l;
	struct bundle b;
	char hex[65];
	if (card_open() || layout_read(&l))
		return -1;
	status(0, 3, "checking the update");
	if (bundle_open(&b, package))
		return -1;
	if (l.main_torn) {
		struct table check;
		fprintf(stderr, "card: the main partition table is put back from the backup\n");
		if (table_write(&l.main, NULL) || card_sync())
			return -1;
		if (table_read(&check, 1))
			return fail("the card's partition table cannot be put back");
	}
	char root = l.root == 'A' ? 'B' : 'A', boot = l.boot == 'X' ? 'Y' : 'X';
	uint64_t root_at = root == 'A' ? ROOT_A_START : ROOT_B_START,
		 root_sectors = root == 'A' ? ROOT_A_SIZE : ROOT_B_SIZE,
		 boot_at = boot == 'X' ? BOOT_START : BOOT_Y_START;
	fprintf(stderr, "card: fpvOS %s into root %c and boot %c (in use: %c, %c)\n", b.version, root, boot,
		l.root, l.boot);
	phase(3, 10, "writing the boot image");
	if (write_boot(&b, boot_at))
		return -1;
	phase(10, 62, "writing the system");
	if (write_root(&b, root_at))
		return -1;
	phase(62, 88, "checking what the card holds");
	if (card_hash(root_at, b.root_bytes, hex, progress))
		return -1;
	if (strcmp(hex, b.root_sha256))
		return fail("the card did not keep the system: it may be worn out");
	phase(88, 95, "copying the settings");
	if (keep_settings(root_at, root_sectors, b.sha256))
		return -1;
	phase(95, 99, "switching to the new system");
	if (switch_slots(&l, root, boot))
		return -1;
#ifdef CARD_TEST
	fprintf(stderr, "card: %ld writes\n", writes);
#endif
	status(100, 4, "installed: restart to run it");
	return 0;
}

/* Command 211's answer on this board: stock is on the unit's own flash, which
 * no update touches; "card-update 1" says this fpvOS updates over USB, and
 * the rest which slots it runs from. The length, or -1 for a card that cannot
 * be updated. */
int fpvos_board_banks(char *out, size_t size)
{
	struct layout l;
	int n = -1;
	if (!card_open() && !layout_read(&l))
		n = snprintf(out, size, "keeps-stock 1\ncard-update 1\nroot %c\nboot %c\n", l.root, l.boot);
	if (card >= 0)
		close(card);
	card = -1;
	return n > 0 && (size_t)n < size ? n : -1;
}

static int card_main(int argc, char **argv)
{
	int rc = 2;
	if (argc == 2 && (!strcmp(argv[1], "preflight") || !strcmp(argv[1], "slots"))) {
		struct layout l;
		rc = card_open() || layout_read(&l) ? 1 : 0;
		if (!rc && !strcmp(argv[1], "slots"))
			printf("root %c\nboot %c\nmain-table %s\nbackup-table %s\n", l.root, l.boot,
			       l.main_torn ? "torn" : "good", l.backup_good ? "good" : "stale");
	} else if (argc == 3 && !strcmp(argv[1], "verify")) {
		struct bundle b;
		rc = bundle_open(&b, argv[2]) ? 1 : 0;
		if (!rc)
			printf("fpvOS %s for the VRX Pro's card; unsigned, no version-order policy\n", b.version);
	} else if (argc == 3 && !strcmp(argv[1], "install")) {
		/* progress beside the package, where the receiver reads it */
		const char *slash = strrchr(argv[2], '/');
		if (slash && (size_t)(slash - argv[2]) + 8 < sizeof(status_path))
			snprintf(status_path, sizeof(status_path), "%.*s/status", (int)(slash - argv[2]), argv[2]);
		rc = install(argv[2]) ? 1 : 0;
		if (rc)
			status(0, -1, why);
		return rc;
	} else {
		fprintf(stderr, "usage: fpvos-update card {preflight|slots|verify PACKAGE|install PACKAGE}\n");
		return 2;
	}
	if (rc)
		fprintf(stderr, "%s\n", why);
	return rc;
}

/* main.c asks every board first: "fpvos-update card ..." is this one's. */
int fpvos_board_main(int argc, char **argv)
{
	if (argc > 1 && !strcmp(argv[1], "card"))
		return card_main(argc - 1, argv + 1);
	return -1;
}
