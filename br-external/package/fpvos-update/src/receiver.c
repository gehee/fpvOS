/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Vendor OTRA serial framing. Receiving is confined to a private RAM directory.
 * FileEnd verifies the transfer; a separate, fixed helper checks the package.
 * Never interpret host-supplied paths or commands.
 */
#define _GNU_SOURCE
#define _FILE_OFFSET_BITS 64   /* DVR_READ: recordings past 2 GiB on 32-bit units */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <linux/rtc.h>

#include "board.h"
#include "fpvos-bytes.h"

#define CHUNK (1024U * 1024)
#define HEADER 36
#ifndef CLEAN_BOOT_MARKER
#define CLEAN_BOOT_MARKER "/run/fpvos-clean-boot"
#endif
/* The fpvOS version of this image (scripts/fpvos-version, written at build):
 * FIND_DEVICE's SDK field, which the Flasher shows for every board. */
#ifndef VERSION_FILE
#define VERSION_FILE "/etc/fpvos-version"
#endif
/* The profile's location file; a test build puts it elsewhere. */
#ifdef LOCATION_FILE
#define location_file() LOCATION_FILE
#else
#define location_file() fpvos_board.location_file
#endif
/* STOCK_ROOT's answer, from the board helper's stock-root. */
#ifndef STOCK_ROOT_FILE
#define STOCK_ROOT_FILE "/run/fpvos-update/stock-root"
#endif
/* SET_TIME's battery-backed clock; a test build writes the time it would set
 * to CLOCK_FILE instead, and has no RTC_DEVICE unless it names one. */
#ifndef RTC_DEVICE
#define RTC_DEVICE "/dev/rtc0"
#endif
/* GET_CONFIG and SET_CONFIG's meeting place with the receiver app
 * (kestrel-gnd's ui/remote_config.hpp): it publishes "current", takes "set"
 * and answers in "result". A test build puts it elsewhere. */
#ifndef CONFIG_DIR
#define CONFIG_DIR "/run/kestrel-config"
#endif
/* How long SET_CONFIG waits for the app's answer (it looks every 250 ms). */
#ifndef CONFIG_WAIT_MS
#define CONFIG_WAIT_MS 3000
#endif
#define CONFIG_MAX 4000   /* a reply, status included, within a host's 4 KiB */
/* An upload with no data for this long is abandoned: the host went away
 * between chunks, and a stale transfer must not refuse clean, reboot and the
 * USB modes until a power cycle. */
#ifndef TRANSFER_IDLE_SECONDS
#define TRANSFER_IDLE_SECONDS 60
#endif
/* DVR_LIST and DVR_READ's folder: kestrel-gnd's dvr_dir setting, read from
 * its settings file as it reads it, /media/dvr unless set. A test build names
 * another file, and with DVR_ANY_FOLDER takes a folder that is not a mount. */
#ifndef KESTREL_SETTINGS
#define KESTREL_SETTINGS "/etc/kestrel/kestrel-gnd.yaml"
#endif
#define DVR_DEFAULT "/media/dvr"
#define DVR_LIST_MAX (60U * 1024)   /* bytes of lines in a DVR_LIST reply */
#define DVR_READ_MAX (256U * 1024)  /* bytes a DVR_READ returns at most */
#define DVR_NAME_MAX 128
/* REPORT_LIST and REPORT_READ's files. A test build puts the unit's own logs
 * under REPORT_ROOT (in place of "/"), what it makes in REPORT_DIR, and names
 * the two programs it runs. */
#ifndef REPORT_ROOT
#define REPORT_ROOT ""
#endif
#ifndef REPORT_DIR
#define REPORT_DIR "/run/fpvos-update-report"
#endif
#ifndef REPORT_DIAG
#define REPORT_DIAG "/usr/sbin/fpvos-diag"
#endif
#ifndef REPORT_DMESG
#define REPORT_DMESG "dmesg"
#endif
/* How long one of the two may run before it is ended, and how much it may
 * write: the report then holds what it had said. */
#ifndef REPORT_RUN_SECONDS
#define REPORT_RUN_SECONDS 20
#endif
#ifndef REPORT_MADE_MAX
#define REPORT_MADE_MAX (2U * 1024 * 1024)
#endif
#define REPORT_READ_MAX (60U * 1024)   /* a reply, status included, within a host's 64 KiB */
#define REPORT_NAME_MAX 64
/* fpvos-usb (fpvOS_usb) keeps the USB mode here: normal or bridge. */
#ifndef USB_MODE_FILE
#define USB_MODE_FILE "/run/fpvos-usb/mode"
#endif
/* sysfs's classes, for the SoC temperature; a test build fakes them. */
#ifndef SYS_CLASS_DIR
#define SYS_CLASS_DIR "/sys/class"
#endif
/* The device tree the unit booted with: its first compatible names the unit
 * (FIND_DEVICE reports it, see unit_tree). */
#ifndef UNIT_TREE_FILE
#define UNIT_TREE_FILE "/proc/device-tree/compatible"
#endif
/* Board hooks, for a board whose host tools speak its vendor's dialect (the
 * Ascent Lite's stock updater): absent, the receiver answers as fpvOS. */
/* FIND_DEVICE's 300 bytes, DETAIL the mode text. */
void fpvos_board_find_device(unsigned char out[300], const char *detail) __attribute__((weak));
/* SENDFILE_START's 128-byte destination: 1 to accept it, *install 1 to install
 * the file (0: verify only), *self_reboot 1 to reboot without a REBOOT after
 * the install (the vendor's tools never send one). */
int fpvos_board_destination(const unsigned char path[128], int *install, int *self_reboot)
	__attribute__((weak));
/* Commands 58 and 59, the vendor's USB network switch, after their reply:
 * REBOOT 0 live, 1 with a reboot. */
void fpvos_board_network(int reboot, int clean) __attribute__((weak));
/* KEEP_SAVE (209) and KEEP_RESTORE (210), on a board whose install erases its
 * settings: them as text for the host to keep, and back again after it. The
 * first gives the length or -1, the second 0; WHY gets the reason otherwise. */
int fpvos_board_settings_save(char *out, size_t size, char why[64]) __attribute__((weak));
int fpvos_board_settings_restore(const unsigned char *in, size_t n, char why[64]) __attribute__((weak));
#define KEEP_MAX (32U * 1024)
/* BANKS (211), on a two-bank board: lines of text, "keeps-stock 1" when an
 * fpvOS update leaves the stock on the other bank alone, "bank N" the one it
 * runs from, "other stock|fpvos|none". The length, or -1. */
int fpvos_board_banks(char *out, size_t size) __attribute__((weak));
/* Set by a board's entry point when the unit runs its update system already. */
int fpvos_receiver_clean_at_start;

static unsigned char payload[CHUNK];
static int port, file = -1, clean, prepared, state;
static uint32_t total, received, last_seq, last_crc, last_len;
static int have_last, install_requested, self_reboot, end_done, rebooting;
static pid_t worker;
static int lock = -1;
static long long last_data;
static unsigned install_progress;
static volatile sig_atomic_t stopping;
static char status_file[512];
static char expected_md5[33], staging[512], detail[64] = "normal mode";
static const char *helper;
static int io(int fd, void *buf, size_t n, int writing)
{
	unsigned char *p = buf;
	while (n) {
		struct pollfd f = {.fd = fd, .events = writing ? POLLOUT : POLLIN};
		int r = poll(&f, 1, 30000);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0 || !(f.revents & f.events))
			return -1;
		ssize_t k = writing ? write(fd, p, n) : read(fd, p, n);
		if (k < 0 && (errno == EINTR || errno == EAGAIN))
			continue;
		if (k <= 0)
			return -1;
		p += k;
		n -= k;
	}
	return 0;
}
static int reply(const unsigned char *request, const void *body, uint32_t n)
{
	unsigned char h[HEADER];
	memcpy(h, request, HEADER);
	h[6] = 2;
	h[7] = 0;
	fpvos_put_le32(h + 20, n);
	fpvos_put_le32(h + 32, 0);
	fpvos_put_le32(h + 32, ~fpvos_crc32_update(fpvos_crc32_update(~0U, h, HEADER), body, n));
	return io(port, h, sizeof(h), 1) || io(port, (void *)body, n, 1);
}
static int ack(const unsigned char *h, int status, const char *text)
{
	unsigned char body[80] = {0};
	uint32_t cmd = fpvos_get_le32(h + 12);
	int data = (cmd == 0x74 || cmd == 0x75), off = data ? 12 : 0;
	if (data) {
		fpvos_put_le32(body, fpvos_get_le32(h + 20));
		fpvos_put_le32(body + 4, received);
		fpvos_put_le32(body + 8, total);
	}
	fpvos_put_le32(body + off, (uint32_t)status);
	snprintf((char *)body + off + 4, 64, "%s", text);
	return reply(h, body, data ? 80 : 68);
}
static void reset_transfer(void)
{
	if (file >= 0)
		close(file);
	file = -1;
	unlink(staging);
	received = total = 0;
	have_last = end_done = 0;
	expected_md5[0] = 0;
}
/* Milliseconds, monotonic. */
static long long now(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}
/* The first line a checking helper (clean, verify, stock) wrote to stderr:
 * why it refused, sent as the reply's reason in place of a generic one. Its
 * whole stderr still reaches ours, and the last run's goes to HELPER_LOG. */
#define HELPER_LOG "/run/fpvos-update-helper.log"
static char helper_reason[60];
static void keep_reason(char *line, int *have)
{
	while (*line == ' ' || *line == '\t')
		line++;
	if (*have || !*line)
		return;
	size_t i = 0;
	for (; line[i] && i < sizeof(helper_reason) - 1; i++)
		helper_reason[i] = line[i];
	helper_reason[i] = 0;
	*have = 1;
}
static int run_helper(const char *operation)
{
	int capture = !strcmp(operation, "clean") || !strcmp(operation, "verify") ||
		      !strcmp(operation, "stock") || !strcmp(operation, "stock-root");
	int pipes[2] = {-1, -1}, status;
	helper_reason[0] = 0;
	if (capture && pipe(pipes))
		capture = 0;
	pid_t p = fork();
	if (p < 0) {
		if (capture) {
			close(pipes[0]);
			close(pipes[1]);
		}
		return -1;
	}
	if (!p) {
		if (capture) {
			dup2(pipes[1], STDERR_FILENO);
			close(pipes[0]);
			close(pipes[1]);
		}
		execl(helper, helper, operation, staging, (char *)NULL);
		_exit(127);
	}
	if (capture) {
		/* Read until the helper exits, never past it: something it left
		 * running may hold the pipe open. */
		close(pipes[1]);
		fcntl(pipes[0], F_SETFL, fcntl(pipes[0], F_GETFL) | O_NONBLOCK);
		FILE *log = fopen(HELPER_LOG, "we");
		char line[256];
		size_t used = 0;
		int have = 0, exited = 0;
		for (;;) {
			struct pollfd pfd = {pipes[0], POLLIN, 0};
			if (!exited) {
				pid_t w = waitpid(p, &status, WNOHANG);
				if (w == p)
					exited = 1;
				else if (w < 0 && errno != EINTR)
					break;
			}
			if (!exited)
				poll(&pfd, 1, 100);
			char buf[256];
			ssize_t n = read(pipes[0], buf, sizeof(buf));
			if (n > 0) {
				if (write(STDERR_FILENO, buf, (size_t)n) < 0) {
				}
				if (log)
					fwrite(buf, 1, (size_t)n, log);
				for (ssize_t i = 0; i < n; i++) {
					if (buf[i] == '\n' || used == sizeof(line) - 1) {
						line[used] = 0;
						keep_reason(line, &have);
						used = 0;
					}
					if (buf[i] != '\n')
						line[used++] = buf[i];
				}
				continue;
			}
			if (exited && (n == 0 || (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))))
				break;
			if (n < 0 && errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)
				break;
		}
		line[used] = 0;
		keep_reason(line, &have);
		if (log)
			fclose(log);
		close(pipes[0]);
		if (exited)
			return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
	}
	while (waitpid(p, &status, 0) < 0)
		if (errno != EINTR)
			return -1;
	return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}
/* A refusal's reason: the helper's own when it gave one. */
static const char *reason_or(const char *generic)
{
	return helper_reason[0] ? helper_reason : generic;
}
static int check_md5(void)
{
	int pipes[2], status;
	char buf[33] = {0};
	if (pipe(pipes))
		return -1;
	pid_t p = fork();
	if (p < 0) {
		close(pipes[0]);
		close(pipes[1]);
		return -1;
	}
	if (!p) {
		dup2(pipes[1], STDOUT_FILENO);
		close(pipes[0]);
		close(pipes[1]);
		execlp("md5sum", "md5sum", staging, (char *)NULL);
		_exit(127);
	}
	close(pipes[1]);
	int result = io(pipes[0], buf, 32, 0);
	char discard[256];
	while (read(pipes[0], discard, sizeof(discard)) > 0) {
	}
	close(pipes[0]);
	while (waitpid(p, &status, 0) < 0)
		if (errno != EINTR)
			return -1;
	if (result || !WIFEXITED(status) || WEXITSTATUS(status)) return -1;
	return strcmp(buf, expected_md5) ? 1 : 0;
}
static void stop_requested(int signum)
{
	(void)signum;
	stopping = 1;
}
/* The receiver's own verdict, kept in the status file so that a restart (a
 * USB reconnect, the bootstrap's respawn) still reports it. */
static void save_status(void)
{
	char tmp[520];
	snprintf(tmp, sizeof(tmp), "%s.new", status_file);
	FILE *f = fopen(tmp, "w");
	if (!f)
		return;
	int bad = fprintf(f, "%u %d %s\n", install_progress, state, detail) < 0 ||
		  fflush(f) || fsync(fileno(f));
	if (fclose(f) || bad || rename(tmp, status_file))
		unlink(tmp);
}
static void refresh_worker(void)
{
	if (!worker)
		return;
	/* Reap first, then read: an installer that renames in its last status
	 * ("100 4", "0 -2 ...") and exits between a read and the reap would
	 * otherwise be judged by the status before it. */
	int status;
	pid_t done = waitpid(worker, &status, WNOHANG);
#ifdef REFRESH_GAP_US
	usleep(REFRESH_GAP_US); /* tests: widen the window between the two */
#endif
	FILE *f = fopen(status_file, "r");
	int reported = 3, have_report = 0;
	if (f) {
		unsigned percent;
		int saved;
		char message[64];
		if (fscanf(f, "%u %d %63[^\n]", &percent, &saved, message) == 3 &&
		    percent <= 100) {
			reported = saved;
			have_report = 1;
			install_progress = percent;
			snprintf(detail, sizeof(detail), "%s", message);
		}
		fclose(f);
	}
	if (done != worker)
		return;
	worker = 0;
	if (WIFEXITED(status) && WEXITSTATUS(status) == 0 && reported == 4) {
		state = 4;
		install_progress = 100;
	} else if (WIFSIGNALED(status) && have_report && reported == 3) {
		/* Killed (SIGSEGV, the OOM killer, SIGKILL) while it said it was
		 * writing: the shared kernel/DTB may be half written and its RAM
		 * backups go with a reboot, so the reboot is blocked as for a
		 * failed restoration, across a receiver restart too. */
		state = -2;
		install_progress = 0;
		snprintf(detail, sizeof(detail), "installer killed while writing; KEEP POWER ON");
		save_status();
	} else {
		state = reported == -2 ? -2 : -1;
		if (reported >= 0)
			snprintf(detail, sizeof(detail),
				 "installer failed; see console log");
	}
}
static void restore_status(void)
{
	FILE *f = fopen(status_file, "r");
	if (!f)
		return;
	unsigned percent;
	int saved;
	char message[64];
	if (fscanf(f, "%u %d %63[^\n]", &percent, &saved, message) == 3 &&
	    percent <= 100 && (saved == 4 || saved < 0)) {
		state = saved;
		install_progress = percent;
		snprintf(detail, sizeof(detail), "%s", message);
	}
	fclose(f);
}
static void helper_after_ack(const char *operation)
{
	pid_t child = fork();
	if (!child) {
		setsid();
		sleep(1);
		_exit(run_helper(operation) ? 1 : 0);
	}
}
static void reboot_after_ack(void)
{
	helper_after_ack("reboot");
}
static int destination_matches(const unsigned char *name, const char *current, const char *legacy)
{
    return !memcmp(name, current, strlen(current) + 1) ||
           (legacy[0] && !memcmp(name, legacy, strlen(legacy) + 1));
}
/* A command 3 name: the 32-byte payload is NAME, zero padded. */
static int named(uint32_t n, const char *name)
{
	size_t len = strlen(name);
	if (n != 32 || memcmp(payload, name, len))
		return 0;
	for (size_t i = len; i < 32; i++)
		if (payload[i])
			return 0;
	return 1;
}
static int bridge_mode(void)
{
	char mode[16] = {0};
	FILE *f = fopen(USB_MODE_FILE, "r");
	if (!f)
		return 0;
	int bridge = fgets(mode, sizeof(mode), f) && !strcmp(mode, "bridge\n");
	fclose(f);
	return bridge;
}
/* Why fpvos-usb did not start bridge mode (too hot for it, no temperature
 * reading, no radio to hand over): one line it leaves next to its mode file,
 * for the reply. NULL when it left none. */
static const char *bridge_refusal(int forget)
{
	static char why[64];
	char path[sizeof(USB_MODE_FILE) + sizeof("refused")];
	snprintf(path, sizeof(path), "%s", USB_MODE_FILE);
	char *slash = strrchr(path, '/');
	if (!slash)
		return NULL;
	strcpy(slash + 1, "refused");
	if (forget) {
		unlink(path);
		return NULL;
	}
	FILE *f = fopen(path, "r");
	if (!f)
		return NULL;
	if (!fgets(why, sizeof(why), f))
		why[0] = 0;
	fclose(f);
	why[strcspn(why, "\n")] = 0;
	for (char *p = why; *p; p++)
		if (*p < 0x20 || *p > 0x7e)
			*p = '?';
	return why[0] ? why : NULL;
}
/* normal and bridge: fpvos-usb's USB modes, through the helper. Update mode
 * is clean mode, under its protocol name. */
static int usb_mode(const unsigned char *h, const char *name)
{
	if (file >= 0)
		return ack(h, -1, "transfer active");
	int bridge = !strcmp(name, "bridge");
	if (clean) {
		if (bridge)
			return ack(h, -1, "bridge mode is not available in update mode; switch to normal first");
		int result = ack(h, 0, "rebooting into normal mode");
		if (!result)
			reboot_after_ack();
		return result;
	}
	/* Both start 1 s after the helper returns, so this reply gets out
	 * first; normal: 10 when only a reboot gets there. */
	if (bridge)
		bridge_refusal(1);      /* not an earlier try's reason */
	int r = run_helper(name);
	if (!bridge && r == 10) {
		snprintf(detail, sizeof(detail), "rebooting into normal mode");
		int result = ack(h, 0, detail);
		if (!result)
			reboot_after_ack();
		return result;
	}
	if (r) {
		const char *why = bridge ? bridge_refusal(0) : NULL;
		return ack(h, -1, why ? why : bridge ? "bridge mode unsupported or failed to start"
						     : "mode change failed");
	}
	if (bridge)
		snprintf(detail, sizeof(detail), "bridge mode");
	return ack(h, 0, "OK");
}
/* SET_LOCATION's payload: three NUL-terminated ASCII fields of 64, 64 and 8
 * bytes, each only of the characters its kind uses (so a file of them is
 * safe to read from a shell script), then from the Companion's Sync time one
 * byte of flags: LOCATION_FORCE, the pilot asked (an older Companion sends
 * none). */
#define LOCATION_LEN 136
#define LOCATION_FORCE 0x01
static const char *location_field(unsigned off, unsigned size, const char *allowed, unsigned min)
{
	const char *s = (const char *)payload + off;
	size_t len = strnlen(s, size);
	if (len == size || len < min || strspn(s, allowed) != len)
		return NULL;
	for (size_t i = len; i < size; i++)
		if (payload[off + i]) return NULL;
	return s;
}
/* SET_LOCATION (200), from the Companion after a flash and from its Sync
 * time: where its computer is (TZ a POSIX TZ string, ZONE its tzdata name,
 * COUNTRY its ISO 3166 code; ZONE and COUNTRY may be empty), and FORCE='1'
 * when the pilot asked. A goggle's profile names the file it is kept in, for
 * kestrel-gnd, which takes the zone when none is set (or, forced, in place of
 * the one set), at once if it is running, and removes the file. The fields
 * hold no quote or shell character, so a script may read it with ".".
 * Written only when it changes. */
static int keep_location(const char *tz, const char *zone, const char *country, int force)
{
	char line[256], old[256] = {0}, tmp[512];
	snprintf(line, sizeof(line), "TZ='%s'\nZONE='%s'\nCOUNTRY='%s'\n%s", tz, zone, country,
		 force ? "FORCE='1'\n" : "");
	FILE *f = fopen(location_file(), "r");
	if (f) {
		size_t got = fread(old, 1, sizeof(old) - 1, f);
		old[got] = 0;
		fclose(f);
		if (!strcmp(old, line))
			return 0;
	}
	/* its directory, on a board whose app has not made it yet (the VRX
	 * Pro's kestrel-gnd keeps its own state elsewhere) */
	snprintf(tmp, sizeof(tmp), "%s", location_file());
	char *slash = strrchr(tmp, '/');
	if (slash && slash != tmp) {
		*slash = 0;
		mkdir(tmp, 0755);
	}
	snprintf(tmp, sizeof(tmp), "%s.new", location_file());
	if (!(f = fopen(tmp, "w")))
		return -1;
	int bad = fputs(line, f) < 0 || fflush(f) || fsync(fileno(f));
	if (fclose(f) || bad || rename(tmp, location_file())) {
		unlink(tmp);
		return -1;
	}
	sync();
	return 0;
}
static int set_location(const unsigned char *h, uint32_t n)
{
	static const char alnum[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
	char tz_chars[80], zone_chars[80];
	snprintf(tz_chars, sizeof(tz_chars), "%s+-,.:/<>", alnum);
	snprintf(zone_chars, sizeof(zone_chars), "%s+-_/", alnum);
	if (!location_file() || !location_file()[0])
		return ack(h, -1, "location not kept on this unit");
	const int flags = n == LOCATION_LEN + 1 ? payload[LOCATION_LEN] : 0;
	const char *tz = (n == LOCATION_LEN || n == LOCATION_LEN + 1) && !(flags & ~LOCATION_FORCE)
		? location_field(0, 64, tz_chars, 4) : NULL;
	const char *zone = tz ? location_field(64, 64, zone_chars, 0) : NULL;
	const char *country = zone ? location_field(128, 8, "ABCDEFGHIJKLMNOPQRSTUVWXYZ", 0) : NULL;
	if (!country || (country[0] && strlen(country) != 2))
		return ack(h, -1, "invalid location");
	if (keep_location(tz, zone, country, flags & LOCATION_FORCE))
		return ack(h, -1, "location not saved");
	return ack(h, 0, "OK");
}

/* SET_TIME (201), from the Flasher after a flash or from its Sync time button:
 * the computer's clock, as milliseconds since 1970 UTC (little-endian, 8
 * bytes). Sets the system clock, then the battery-backed one where the unit
 * has it (the P1 ground units' DS1307), in UTC as the kernel reads it back at
 * boot. Without one, the time holds until the unit is switched off, and the
 * reply says so. */
static int set_time(const unsigned char *h, uint32_t n)
{
	if (n != 8)
		return ack(h, -1, "invalid time");
	uint64_t ms = (uint64_t)fpvos_get_le32(payload) | (uint64_t)fpvos_get_le32(payload + 4) << 32;
	/* 2024-01-01 to 2100-01-01: anything else is a computer's clock gone wrong. */
	if (ms < 1704067200000ULL || ms >= 4102444800000ULL)
		return ack(h, -1, "invalid time");
	struct timespec ts = { .tv_sec = (time_t)(ms / 1000), .tv_nsec = (long)(ms % 1000) * 1000000L };
#ifdef CLOCK_FILE
	FILE *f = fopen(CLOCK_FILE, "w");
	if (!f || fprintf(f, "%lld.%03ld\n", (long long)ts.tv_sec, ts.tv_nsec / 1000000L) < 0 || fclose(f))
		return ack(h, -1, "clock not set");
#else
	if (clock_settime(CLOCK_REALTIME, &ts))
		return ack(h, -1, "clock not set");
#endif
	if (fpvos_board.clock_helper)
		return run_helper("clock") ? ack(h, 0, "set until power-off: battery clock not written")
					   : ack(h, 0, "set, and kept by the battery clock");
	int rtc = open(RTC_DEVICE, O_RDWR | O_CLOEXEC);
	if (rtc < 0)
		return ack(h, 0, "set until power-off: no battery clock");
	struct tm tm;
	struct rtc_time rt = {0};
	time_t sec = ts.tv_sec;
	gmtime_r(&sec, &tm);
	rt.tm_sec = tm.tm_sec; rt.tm_min = tm.tm_min; rt.tm_hour = tm.tm_hour;
	rt.tm_mday = tm.tm_mday; rt.tm_mon = tm.tm_mon; rt.tm_year = tm.tm_year;
	rt.tm_wday = tm.tm_wday; rt.tm_yday = tm.tm_yday;
	int bad = ioctl(rtc, RTC_SET_TIME, &rt);
	close(rtc);
	return bad ? ack(h, 0, "set until power-off: battery clock not written")
		   : ack(h, 0, "set, and kept by the battery clock");
}

/* The fpvOS Companion's DVR view reads the receiver's recordings card with
 * DVR_LIST and DVR_READ: read-only, and only the recordings kestrel-gnd
 * writes, by name, in its one folder. A name is a file of that folder, never
 * a path: 1 to 128 bytes ending in .mp4 or .mp4.telemetry.jsonl, not starting
 * with "." (so never ".."), with no "/", "\" or control characters. */
static int dvr_name(const char *name, size_t n)
{
	static const char *const ends[] = {".mp4", ".mp4.telemetry.jsonl"};
	if (!n || n > DVR_NAME_MAX || name[0] == '.')
		return 0;
	for (size_t i = 0; i < n; i++) {
		unsigned char c = (unsigned char)name[i];
		if (c < 0x20 || c == 0x7f || c == '/' || c == '\\')
			return 0;
	}
	for (unsigned i = 0; i < 2; i++) {
		size_t k = strlen(ends[i]);
		if (n > k && !memcmp(name + n - k, ends[i], k))
			return 1;
	}
	return 0;
}

/* The DVR folder, opened: -1 when there is no card. kestrel-gnd's settings are
 * "key: value" lines (the last one of a key counts, "#" starts a comment
 * line); a folder that is not a mounted filesystem of its own is no card, as
 * kestrel-gnd judges it before it records (S35dvrpart makes the mount point
 * whether or not the card mounts). */
static int dvr_open(void)
{
	char dir[256] = DVR_DEFAULT, line[512];
	FILE *f = fopen(KESTREL_SETTINGS, "re");
	while (f && fgets(line, sizeof(line), f)) {
		char *key = line + strspn(line, " \t"), *colon = strchr(key, ':');
		if (*key == '#' || !colon)
			continue;
		char *end = colon;
		while (end > key && (end[-1] == ' ' || end[-1] == '\t'))
			end--;
		if (end - key != 7 || memcmp(key, "dvr_dir", 7))
			continue;
		char *value = colon + 1 + strspn(colon + 1, " \t");
		size_t n = strcspn(value, "\r\n");
		while (n && (value[n - 1] == ' ' || value[n - 1] == '\t'))
			n--;
		if (n < sizeof(dir))
			snprintf(dir, sizeof(dir), "%.*s", (int)n, value);
		else
			dir[0] = 0;
	}
	if (f)
		fclose(f);
	if (dir[0] != '/')
		return -1;
	int fd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
	struct stat st, parent;
	if (fd < 0 || fstat(fd, &st) || fstatat(fd, "..", &parent, 0)) {
		if (fd >= 0)
			close(fd);
		return -1;
	}
#ifndef DVR_ANY_FOLDER
	if (st.st_dev == parent.st_dev) {
		close(fd);
		return -1;
	}
#endif
	return fd;
}

struct dvr_file {
	char name[DVR_NAME_MAX + 1];
	unsigned long long bytes;
	long long mtime;
};
static int dvr_newer(const void *a, const void *b)
{
	const struct dvr_file *x = a, *y = b;
	if (x->mtime != y->mtime)
		return x->mtime < y->mtime ? 1 : -1;
	return -strcmp(x->name, y->name);
}

/* DVR_LIST (205): the recordings on the card, newest first (same time: name
 * descending), one "name\tbytes\tmtime\n" line each (mtime in seconds since
 * 1970 UTC) after the status: only regular files with a name as dvr_name
 * takes. At most DVR_LIST_MAX bytes of lines: a line that does not fit is
 * left out, and a last line "more\tN" counts those. No card: -1, "no DVR
 * card". */
static int dvr_list(const unsigned char *h)
{
	int fd = dvr_open();
	DIR *d = fd < 0 ? NULL : fdopendir(fd);
	if (!d) {
		if (fd >= 0)
			close(fd);
		return ack(h, -1, "no DVR card");
	}
	struct dvr_file *files = NULL;
	size_t count = 0, room = 0;
	struct dirent *e;
	while ((e = readdir(d))) {
		struct stat st;
		size_t n = strlen(e->d_name);
		if (!dvr_name(e->d_name, n) ||
		    fstatat(dirfd(d), e->d_name, &st, AT_SYMLINK_NOFOLLOW) || !S_ISREG(st.st_mode))
			continue;
		if (count == room) {
			struct dvr_file *more = realloc(files, (room = room ? room * 2 : 64) * sizeof(*files));
			if (!more) {
				free(files);
				closedir(d);
				return ack(h, -1, "DVR card not readable");
			}
			files = more;
		}
		memcpy(files[count].name, e->d_name, n + 1);
		files[count].bytes = (unsigned long long)st.st_size;
		files[count++].mtime = (long long)st.st_mtime;
	}
	closedir(d);
	if (count)
		qsort(files, count, sizeof(*files), dvr_newer);
	/* The reply is built where the request was: the payload buffer, far
	 * larger than any list. */
	uint32_t used = 0, left_out = 0;
	for (size_t i = 0; i < count; i++) {
		char line[DVR_NAME_MAX + 48];
		int k = snprintf(line, sizeof(line), "%s\t%llu\t%lld\n", files[i].name, files[i].bytes, files[i].mtime);
		if (used + (uint32_t)k > DVR_LIST_MAX) {
			left_out++;
			continue;
		}
		memcpy(payload + 4 + used, line, (size_t)k);
		used += (uint32_t)k;
	}
	free(files);
	if (left_out)
		used += (uint32_t)snprintf((char *)payload + 4 + used, 32, "more\t%u\n", left_out);
	fpvos_put_le32(payload, 0);
	return reply(h, payload, 4 + used);
}

/* DVR_READ (206): payload u64 offset, u32 length (1 to DVR_READ_MAX), then a
 * name DVR_LIST would list, NUL-terminated. Reply: status 0, then the file's
 * bytes from offset: length of them, fewer at its end, none past it. A request
 * not shaped so or a bad length: -1, "invalid read"; a name not as dvr_name
 * takes, or no such regular file: -1, "no such recording". */
static int dvr_read(const unsigned char *h, uint32_t n)
{
	if (n < 14 || payload[n - 1])
		return ack(h, -1, "invalid read");
	uint64_t offset = (uint64_t)fpvos_get_le32(payload) | (uint64_t)fpvos_get_le32(payload + 4) << 32;
	uint32_t length = fpvos_get_le32(payload + 8);
	size_t name_length = n - 13;
	char name[DVR_NAME_MAX + 1];
	if (name_length > DVR_NAME_MAX || memchr(payload + 12, 0, name_length) ||
	    !dvr_name((const char *)payload + 12, name_length))
		return ack(h, -1, "no such recording");
	memcpy(name, payload + 12, name_length + 1);
	if (!length || length > DVR_READ_MAX)
		return ack(h, -1, "invalid read");
	int dir = dvr_open();
	if (dir < 0)
		return ack(h, -1, "no DVR card");
	/* O_NONBLOCK: a FIFO by that name must not hold the open. */
	int fd = openat(dir, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
	close(dir);
	struct stat st;
	if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode)) {
		if (fd >= 0)
			close(fd);
		return ack(h, -1, "no such recording");
	}
	/* The bytes go after the status in the payload buffer (CHUNK, 1 MiB),
	 * the request being taken apart already. */
	uint32_t got = 0;
	if (offset < (uint64_t)st.st_size) {
		uint64_t left = (uint64_t)st.st_size - offset;
		uint32_t want = left < length ? (uint32_t)left : length;
		while (got < want) {
			ssize_t k = pread(fd, payload + 4 + got, want - got, (off_t)(offset + got));
			if (k < 0 && errno == EINTR)
				continue;
			if (k < 0) {
				close(fd);
				return ack(h, -1, "recording not readable");
			}
			if (!k)
				break;   /* shorter now than when it was looked at */
			got += (uint32_t)k;
		}
	}
	close(fd);
	fpvos_put_le32(payload, 0);
	return reply(h, payload, 4 + got);
}

/* What a bug report needs from the unit, for the fpvOS Companion's Save logs
 * (REPORT_LIST and REPORT_READ): the logs it keeps in RAM, which are gone at
 * power-off and are all an air unit has (kestrel-air keeps none on its flash;
 * a receiver keeps its own on the card only while SYSTEM > Debug is on),
 * fpvos-diag's report and the kernel's log. Read-only, and only these: a
 * name is one of this table's or one of the two made here, never a path.
 * Each is the first of its paths that is a regular file:
 *   kestrel-gnd's log   the AR9311 receivers' supervisor (kestrel-common
 *                       supervise.c: 1 MiB, then previous.log), the VRX
 *                       Pro's S70kestrel (.prev the run before, .first the
 *                       first that ended since boot)
 *   kestrel-air's log   the P1 air units' supervisor, the Ascent Lite's
 *                       start.sh (/tmp/air.log, 1 MiB, then air.log.1)
 *   the radio's logs    the VRX Pro's S60ar8030 and S70kestrel
 *   the updater's       the last checking helper's stderr (HELPER_LOG)
 * Nothing in them is left out here: the Companion takes out what a report
 * should not carry (the serial number), and says so in its manifest. */
static const struct report_file {
	const char *name, *paths[2];
} report_files[] = {
	{"kestrel-gnd.log", {"/run/kestrel-gnd/current.log", "/var/log/kestrel-gnd.log"}},
	{"kestrel-gnd.previous.log", {"/run/kestrel-gnd/previous.log", "/var/log/kestrel-gnd.log.prev"}},
	{"kestrel-gnd.first.log", {"/var/log/kestrel-gnd.log.first", NULL}},
	{"kestrel-air.log", {"/run/kestrel-air/current.log", "/tmp/air.log"}},
	{"kestrel-air.previous.log", {"/run/kestrel-air/previous.log", "/tmp/air.log.1"}},
	{"radio-boot.log", {"/var/log/ar8030-boot.log", NULL}},
	{"radio-chip.log", {"/var/log/ar8030-chip.log", NULL}},
	{"updater-helper.log", {HELPER_LOG, NULL}},
};
/* The two made at each REPORT_LIST, in REPORT_DIR (RAM). */
static const char *const report_made[] = {"diag.txt", "dmesg.txt"};
#define REPORT_FILES (sizeof(report_files) / sizeof(report_files[0]))
#define REPORT_MADE (sizeof(report_made) / sizeof(report_made[0]))

/* One of the report's files, opened for reading: -1 when NAME is not one of
 * them, or the unit has no such file. O_NONBLOCK: a FIFO by that name must
 * not hold the open; O_NOFOLLOW: never a link someone left in its place. */
static int report_open(const char *name)
{
	char path[320];
	const char *candidates[2] = {NULL, NULL};
	int made = 0;
	for (unsigned i = 0; i < REPORT_MADE; i++)
		if (!strcmp(name, report_made[i]))
			made = 1;
	for (unsigned i = 0; !made && i < REPORT_FILES; i++)
		if (!strcmp(name, report_files[i].name)) {
			candidates[0] = report_files[i].paths[0];
			candidates[1] = report_files[i].paths[1];
		}
	for (unsigned i = 0; i < 2; i++) {
		if (made && i)
			break;
		if (made)
			snprintf(path, sizeof(path), REPORT_DIR "/%s", name);
		else if (candidates[i])
			snprintf(path, sizeof(path), REPORT_ROOT "%s", candidates[i]);
		else
			continue;
		int fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
		struct stat st;
		if (fd >= 0 && !fstat(fd, &st) && S_ISREG(st.st_mode))
			return fd;
		if (fd >= 0)
			close(fd);
	}
	return -1;
}

/* COMMAND's output, both streams, as REPORT_DIR/NAME, anew: at most
 * REPORT_MADE_MAX bytes of it, and REPORT_RUN_SECONDS to say it (nothing
 * waits on a hung /proc or NAND read); its whole process group is ended with
 * it either way, and a last line says which limit cut it short. A program
 * the unit does not have leaves its one line saying so. */
static void report_make(const char *name, const char *command)
{
	char path[320];
	snprintf(path, sizeof(path), REPORT_DIR "/%s", name);
	unlink(path);
	int out = open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (out < 0)
		return;
	pid_t p = fork();
	if (p < 0) {
		close(out);
		return;
	}
	if (!p) {
		setpgid(0, 0);
		signal(SIGHUP, SIG_DFL);
		signal(SIGINT, SIG_DFL);
		signal(SIGTERM, SIG_DFL);
		signal(SIGPIPE, SIG_DFL);
		struct rlimit most = {REPORT_MADE_MAX, REPORT_MADE_MAX};
		setrlimit(RLIMIT_FSIZE, &most);
		int null = open("/dev/null", O_RDONLY);
		if (null >= 0)
			dup2(null, STDIN_FILENO);
		if (dup2(out, STDOUT_FILENO) < 0 || dup2(out, STDERR_FILENO) < 0)
			_exit(126);
		execlp(command, command, (char *)NULL);
		dprintf(STDERR_FILENO, "%s: not on this unit (%s)\n", command, strerror(errno));
		_exit(127);
	}
	close(out);
	setpgid(p, p);
	long long end = now() + REPORT_RUN_SECONDS * 1000LL;
	int status, late = 0;
	for (;;) {
		pid_t w = waitpid(p, &status, WNOHANG);
		if (w == p || (w < 0 && errno != EINTR))
			break;
		if (now() >= end) {
			late = 1;
			kill(p, SIGKILL);
			while (waitpid(p, &status, 0) < 0 && errno == EINTR) {
			}
			break;
		}
		poll(NULL, 0, 20);
	}
	/* Whatever it left running goes with it (a script that wrote past the
	 * limit dies of it, its children still at work). */
	kill(-p, SIGKILL);
	struct stat st;
	int note = open(path, O_WRONLY | O_APPEND | O_NOFOLLOW | O_CLOEXEC);
	if (note >= 0 && late)
		dprintf(note, "\n(%s: ended after %d s)\n", command, REPORT_RUN_SECONDS);
	else if (note >= 0 && !fstat(note, &st) && st.st_size >= (off_t)REPORT_MADE_MAX)
		dprintf(note, "\n(%s: cut at %u bytes)\n", command, REPORT_MADE_MAX);
	if (note >= 0)
		close(note);
}

/* REPORT_LIST (207): fpvos-diag's report and the kernel's log are made anew
 * (diag.txt, dmesg.txt), then every file of the report this unit has is
 * listed, one "name\tbytes\n" line each after the status, in the table's
 * order, the two made here last. A log goes on growing: the bytes are as of
 * now, and REPORT_READ gives what there is when it is asked. */
static int report_list(const unsigned char *h)
{
	struct stat st;
	if (mkdir(REPORT_DIR, 0700) && errno != EEXIST)
		return ack(h, -1, "no room for the report");
	if (lstat(REPORT_DIR, &st) || !S_ISDIR(st.st_mode))
		return ack(h, -1, "no room for the report");
	report_make("diag.txt", REPORT_DIAG);
	report_make("dmesg.txt", REPORT_DMESG);
	uint32_t used = 0;
	for (unsigned i = 0; i < REPORT_FILES + REPORT_MADE; i++) {
		const char *name = i < REPORT_FILES ? report_files[i].name : report_made[i - REPORT_FILES];
		int fd = report_open(name);
		if (fd < 0)
			continue;
		if (!fstat(fd, &st))
			used += (uint32_t)snprintf((char *)payload + 4 + used, REPORT_NAME_MAX + 32, "%s\t%llu\n",
						   name, (unsigned long long)st.st_size);
		close(fd);
	}
	fpvos_put_le32(payload, 0);
	return reply(h, payload, 4 + used);
}

/* REPORT_READ (208): payload u64 offset, u32 length (1 to REPORT_READ_MAX),
 * then a name REPORT_LIST lists, NUL-terminated. Reply: status 0, then the
 * file's bytes from offset: length of them, fewer at its end, none past it.
 * A request not shaped so or a bad length: -1, "invalid read"; a name that is
 * not one of the report's, or a file this unit does not have: -1, "no such
 * report file". */
static int report_read(const unsigned char *h, uint32_t n)
{
	if (n < 14 || payload[n - 1])
		return ack(h, -1, "invalid read");
	uint64_t offset = (uint64_t)fpvos_get_le32(payload) | (uint64_t)fpvos_get_le32(payload + 4) << 32;
	uint32_t length = fpvos_get_le32(payload + 8);
	size_t name_length = n - 13;
	char name[REPORT_NAME_MAX + 1];
	if (name_length > REPORT_NAME_MAX || memchr(payload + 12, 0, name_length))
		return ack(h, -1, "no such report file");
	memcpy(name, payload + 12, name_length + 1);
	if (!length || length > REPORT_READ_MAX)
		return ack(h, -1, "invalid read");
	int fd = report_open(name);
	struct stat st;
	if (fd < 0 || fstat(fd, &st)) {
		if (fd >= 0)
			close(fd);
		return ack(h, -1, "no such report file");
	}
	uint32_t got = 0;
	if (offset < (uint64_t)st.st_size) {
		uint64_t left = (uint64_t)st.st_size - offset;
		uint32_t want = left < length ? (uint32_t)left : length;
		while (got < want) {
			ssize_t k = pread(fd, payload + 4 + got, want - got, (off_t)(offset + got));
			if (k < 0 && errno == EINTR)
				continue;
			if (k < 0) {
				close(fd);
				return ack(h, -1, "report file not readable");
			}
			if (!k)
				break;   /* shorter now than when it was looked at (a log started over) */
			got += (uint32_t)k;
		}
	}
	close(fd);
	fpvos_put_le32(payload, 0);
	return reply(h, payload, 4 + got);
}

/* STOCK_ROOT (202): the SHA-256 of the stock system the unit keeps (the
 * Gnd485's stock bank), as 64 hex characters after the status, for the Flasher
 * to pick the Caddx image whose kernel and device tree go with it. A board
 * whose helper has no stock-root says it is not available. */
static int stock_root_reply(const unsigned char *h)
{
	unlink(STOCK_ROOT_FILE);
	int r = run_helper("stock-root");
	if (r == 2)
		return ack(h, -1, "not available on this unit");
	char hex[80] = {0};
	FILE *f = r ? NULL : fopen(STOCK_ROOT_FILE, "re");
	if (f) {
		if (!fgets(hex, sizeof(hex), f))
			hex[0] = 0;
		fclose(f);
	}
	if (strspn(hex, "0123456789abcdef") != 64 || (hex[64] && hex[64] != '\n'))
		return ack(h, -1, reason_or("stock system not readable"));
	unsigned char body[68] = {0};
	memcpy(body + 4, hex, 64);
	return reply(h, body, sizeof(body));
}

/* GET_CONFIG (203): the settings the configurator may change, as the receiver
 * app published them ("key: value" lines, text after the status). Read as it
 * is: the app checks what is set, this only carries it. */
static int get_config(const unsigned char *h)
{
	static unsigned char body[4 + CONFIG_MAX];
	FILE *f = fopen(CONFIG_DIR "/current", "re");
	if (!f)
		return ack(h, -1, "settings not available: the receiver app is not running");
	size_t n = fread(body + 4, 1, CONFIG_MAX, f);
	int too_long = fgetc(f) != EOF;
	fclose(f);
	if (too_long || !n)
		return ack(h, -1, "settings not readable");
	fpvos_put_le32(body, 0);
	return reply(h, body, 4 + (uint32_t)n);
}

/* SET_CONFIG (204): "key: value" lines for the receiver app, which applies them
 * whole or not at all and says why. Only printable ASCII and line breaks are
 * passed on; nothing in it is interpreted here. Waits for the app's answer. */
static int set_config(const unsigned char *h, uint32_t n)
{
	if (!n || n > CONFIG_MAX)
		return ack(h, -1, "invalid settings");
	for (uint32_t i = 0; i < n; i++)
		if (payload[i] != '\n' && payload[i] != '\t' && (payload[i] < 0x20 || payload[i] > 0x7e))
			return ack(h, -1, "invalid settings");
	if (access(CONFIG_DIR "/current", F_OK))
		return ack(h, -1, "settings not available: the receiver app is not running");
	unlink(CONFIG_DIR "/result");
	FILE *f = fopen(CONFIG_DIR "/set.new", "we");
	if (!f)
		return ack(h, -1, "settings not passed on");
	int bad = fwrite(payload, 1, n, f) != n || fflush(f);
	if (fclose(f) || bad || rename(CONFIG_DIR "/set.new", CONFIG_DIR "/set")) {
		unlink(CONFIG_DIR "/set.new");
		return ack(h, -1, "settings not passed on");
	}
	char answer[128] = {0};
	for (long long until = now() + CONFIG_WAIT_MS; now() < until;) {
		usleep(50000);
		f = fopen(CONFIG_DIR "/result", "re");
		if (!f)
			continue;
		if (!fgets(answer, sizeof(answer), f))
			answer[0] = 0;
		fclose(f);
		unlink(CONFIG_DIR "/result");
		answer[strcspn(answer, "\r\n")] = 0;
		if (!strcmp(answer, "ok"))
			return ack(h, 0, "OK");
		return ack(h, -1, !strncmp(answer, "error: ", 7) ? answer + 7 : "settings refused");
	}
	unlink(CONFIG_DIR "/set");
	return ack(h, -1, "the receiver app did not answer");
}

/* The next request's header, waited for half a second: 1 with it in H, 0 not
 * yet, -1 the port is gone. Bytes that cannot start a frame are dropped where
 * they are, so they neither end the receiver nor swallow the request behind
 * them: a Linux host's ModemManager probes a new ACM port with AT commands,
 * also while the flasher has it open. The start of a frame whose rest does
 * not come is dropped after 30 s. */
static int next_header(unsigned char h[HEADER])
{
	static const unsigned char start[6] = {'O', 'T', 'R', 'A', 0xdc, 0x0c};
	static unsigned char held[HEADER];
	static size_t have;
	static long long last_byte;
	struct pollfd pending = {.fd = port, .events = POLLIN};
	int ready = poll(&pending, 1, 500);
	if (ready < 0 && errno != EINTR)
		return -1;
	if (ready <= 0) {
		if (have && now() - last_byte >= 30000)
			have = 0;
		return 0;
	}
	if (!(pending.revents & POLLIN))
		return -1;
	ssize_t k = read(port, held + have, sizeof(held) - have);
	if (k < 0 && (errno == EINTR || errno == EAGAIN))
		return 0;
	if (k <= 0)
		return -1;
	have += (size_t)k;
	last_byte = now();
	size_t skip = 0;
	for (; skip < have; skip++) {
		size_t length = have - skip < sizeof(start) ? have - skip : sizeof(start);
		if (!memcmp(held + skip, start, length))
			break;
	}
	have -= skip;
	memmove(held, held + skip, have);
	if (have < HEADER)
		return 0;
	memcpy(h, held, HEADER);
	have = 0;
	return 1;
}
/* A short sysfs file's first line into OUT: 0, or -1 if unreadable or empty. */
static int read_sys_line(const char *path, char *out, size_t size)
{
	int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0)
		return -1;
	ssize_t k = read(fd, out, size - 1);
	close(fd);
	if (k <= 0)
		return -1;
	out[k] = 0;
	out[strcspn(out, "\r\n")] = 0;
	return out[0] ? 0 : -1;
}

/* A millidegree file as whole degrees C, rounded: 0 when it is unreadable or
 * outside kestrel-gnd's range (-40 to 150 C), so the Companion shows nothing
 * rather than a wrong number. */
static int32_t read_millidegrees(const char *path)
{
	char text[32], *end;
	if (read_sys_line(path, text, sizeof(text)))
		return 0;
	errno = 0;
	long m = strtol(text, &end, 10);
	if (errno || end == text || *end || m < -40000 || m > 150000)
		return 0;
	return (int32_t)((m < 0 ? m - 500 : m + 500) / 1000);
}

/* FIND_DEVICE's bytes 100-103 (stock's CPU temperature, which the Companion
 * shows beside the unit's name): the SoC's temperature in whole degrees C,
 * from the sensor kestrel-gnd shows (its platform/temperature.hpp and BSPs):
 * fpvOS's ar9311_temp hwmon on the AR9311 boards (their kernel has no
 * thermal framework), thermal_zone0 elsewhere (the VRX Pro's SoC zone). A
 * few short sysfs reads, each a register read in its driver: cheap enough
 * for the Companion's poll every 10 s. */
static int32_t soc_temperature(void)
{
	char path[160], name[32];
	for (int i = 0; i < 16; i++) {
		snprintf(path, sizeof(path), SYS_CLASS_DIR "/hwmon/hwmon%d/name", i);
		if (!read_sys_line(path, name, sizeof(name)) && !strcmp(name, "ar9311_temp")) {
			snprintf(path, sizeof(path), SYS_CLASS_DIR "/hwmon/hwmon%d/temp1_input", i);
			return read_millidegrees(path);
		}
	}
	return read_millidegrees(SYS_CLASS_DIR "/thermal/thermal_zone0/temp");
}

/* The unit's own device tree, first compatible ("betafpv,p1-nano-vrx"), into
 * out[32]: which of the units sharing one updater (the P1 ground units: one
 * hardware, one USB serial) this is. Left empty when there is none, or it is
 * not one plain name that fits. */
static void unit_tree(unsigned char out[32])
{
	char name[33] = {0};
	FILE *f = fopen(UNIT_TREE_FILE, "rb");
	size_t n = f ? fread(name, 1, sizeof(name) - 1, f) : 0;
	if (f)
		fclose(f);
	size_t len = strnlen(name, n);
	if (!len || len > 31 || len == n || strspn(name, "abcdefghijklmnopqrstuvwxyz0123456789,.-_") != len)
		return;
	memcpy(out, name, len);
}

static int dispatch(const unsigned char *h, uint32_t n, uint32_t crc)
{
	uint32_t cmd = fpvos_get_le32(h + 12), seq = fpvos_get_le32(h + 24);
	refresh_worker();
	if (cmd == 0x3c && !n) {
		unsigned char b[300] = {0};
		/* The USB mode changes behind our back (fpvos-usb's way back from
		 * bridge mode runs on its own): read it as it is now. */
		if (!clean && !worker && state == 0)
			snprintf(detail, sizeof(detail), "%s", bridge_mode() ? "bridge mode" : "normal mode");
		if (fpvos_board_find_device) {
			fpvos_board_find_device(b, detail);
			return reply(h, b, sizeof(b));
		}
		fpvos_put_le32(b, CHUNK);
		char version[32] = "development";
		FILE *version_file = fopen(VERSION_FILE, "r");
		if (version_file) {
			if (!fgets(version, sizeof(version), version_file))
				version[0] = 0;
			fclose(version_file);
			version[strcspn(version, "\r\n")] = 0;
			if (!version[0])
				snprintf(version, sizeof(version), "development");
		}
		snprintf((char *)b + 4, 32, "%s", version);
		snprintf((char *)b + 36, 64, "fpvOS updater");
		/* The name field's second half (after the name's NUL, so a reader
		 * of the name alone sees nothing new, and the reply stays 300
		 * bytes): the unit's device tree. */
		unit_tree(b + 68);
		fpvos_put_le32(b + 100, (uint32_t)soc_temperature());
		snprintf((char *)b + 104, 64, "fpvOS unsigned development updates");
		FILE *identity = fopen("/etc/fpvos-installed-sha256", "r");
		if (identity) {
			char hash[65] = {0};
			if (fread(hash, 1, 64, identity) == 64 &&
			    strspn(hash, "0123456789abcdef") == 64)
				memcpy(b + 104, hash, 64);
			fclose(identity);
		}
		snprintf((char *)b + 168, 32, "%s", fpvos_board.usb_serial);
		snprintf((char *)b + 200, 32, "%s", fpvos_board.hardware);
		snprintf((char *)b + 236, 64, "%s", detail);
		return reply(h, b, sizeof(b));
	}
	if (cmd == 0x76 && !n) {
		unsigned char b[72] = {0};
		fpvos_put_le32(b, (state == 3 || state == 4)
			     ? install_progress
			     : (state == 2 ? 90 : (total ? (uint64_t)received * 80 / total : 0)));
		fpvos_put_le32(b + 4, (uint32_t)state);
		snprintf((char *)b + 8, 64, "%s", detail);
		int result = reply(h, b, sizeof(b));
		/* The vendor's tools wait for the port to go away after 100 %. */
		if (!result && state == 4 && self_reboot && !rebooting) {
			rebooting = 1;
			reboot_after_ack();
		}
		return result;
	}
	/* A FILE_END resent after it succeeded gets the same answer. */
	if (cmd == 0x75 && !n && end_done)
		return ack(h, 0, "OK");
	if (worker)
		return ack(h, -1, "Update operation active; query status");
	if (cmd == 3 && (named(n, "reboot") || named(n, ""))) {
		if (file >= 0 || state == -2)
			return ack(h, -1, "reboot blocked by update state");
		int result = ack(h, 0, "rebooting");
		if (!result)
			reboot_after_ack();
		return result;
	}
	if (state == -2)
		return ack(h, -1, "restoration failed; retain backups and recover via console");
	if ((cmd == 0x3a || cmd == 0x3b) && fpvos_board_network) {
		if (file >= 0)
			return ack(h, -1, "transfer active");
		int result = ack(h, 0, cmd == 0x3b ? "successfully" : "OK");
		if (!result)
			fpvos_board_network(cmd == 0x3b, clean);
		return result;
	}
	if (cmd == 0xc8) {
		if (file >= 0)
			return ack(h, -1, "transfer active");
		return set_location(h, n);
	}
	if (cmd == 0xca && !n) {
		if (file >= 0)
			return ack(h, -1, "transfer active");
		return stock_root_reply(h);
	}
	if ((cmd == 0xcd && !n) || cmd == 0xce) {
		if (file >= 0)
			return ack(h, -1, "transfer active");
		return cmd == 0xcd ? dvr_list(h) : dvr_read(h, n);
	}
	if ((cmd == 0xcf && !n) || cmd == 0xd0) {
		if (file >= 0)
			return ack(h, -1, "transfer active");
		return cmd == 0xcf ? report_list(h) : report_read(h, n);
	}
	if (cmd == 0xc9) {
		if (file >= 0)
			return ack(h, -1, "transfer active");
		return set_time(h, n);
	}
	if (cmd == 0xd1 && !n && fpvos_board_settings_save) {
		static unsigned char body[4 + KEEP_MAX];
		char why[64] = "settings not readable";
		int k = fpvos_board_settings_save((char *)body + 4, KEEP_MAX, why);
		if (k <= 0)
			return ack(h, -1, why);
		fpvos_put_le32(body, 0);
		return reply(h, body, 4 + (uint32_t)k);
	}
	if (cmd == 0xd2 && fpvos_board_settings_restore) {
		char why[64] = "settings not taken";
		if (file >= 0)
			return ack(h, -1, "transfer active");
		if (!n || n > KEEP_MAX || fpvos_board_settings_restore(payload, n, why))
			return ack(h, -1, !n || n > KEEP_MAX ? "invalid settings" : why);
		/* they are put in place by the next boot */
		int result = ack(h, 0, "OK");
		if (!result)
			reboot_after_ack();
		return result;
	}
	if (cmd == 0xd3 && !n && fpvos_board_banks) {
		unsigned char body[4 + 128];
		if (file >= 0)
			return ack(h, -1, "transfer active");
		int k = fpvos_board_banks((char *)body + 4, sizeof(body) - 4);
		if (k <= 0)
			return ack(h, -1, "the booted bank is unknown");
		fpvos_put_le32(body, 0);
		return reply(h, body, 4 + (uint32_t)k);
	}
	if (cmd == 0xcb && !n)
		return get_config(h);
	if (cmd == 0xcc)
		return set_config(h, n);
	if (cmd == 3 && (named(n, "normal") || named(n, "bridge")))
		return usb_mode(h, (const char *)payload);
	if (cmd == 3 && named(n, "update")) {
		memset(payload, 0, 32);
		memcpy(payload, "clean", 5);
	}
	/* Restart into the board's own USB loader, where a host can take the
	 * unit back to stock when "stock" is refused. Only a board whose
	 * helper says it can ("loader-ready"); nothing is written. */
	if (cmd == 3 && n == 32 && !memcmp(payload, "loader", 7)) {
		for (unsigned i = 7; i < 32; i++)
			if (payload[i]) return ack(h, -1, "invalid loader request");
		if (file >= 0) return ack(h, -1, "transfer active");
		if (run_helper("loader-ready")) return ack(h, -1, "no USB loader restart on this firmware");
		int result = ack(h, 0, "rebooting into the USB loader");
		if (!result) helper_after_ack("loader");
		return result;
	}
	if (cmd == 3 && n == 32 && !memcmp(payload, "stock", 6)) {
		for (unsigned i = 6; i < 32; i++)
			if (payload[i]) return ack(h, -1, "invalid stock request");
		if (file >= 0) return ack(h, -1, "transfer active");
		/* A board's helper: 3 the other bank holds fpvOS, 4 no intact
		 * stock there (the Ascent Lite's); anything else, no stock return
		 * on this firmware or its preparation failed. */
		int stock_result = run_helper("stock");
		if (stock_result == 3) return ack(h, -1, "no stock firmware: the other bank holds fpvOS");
		if (stock_result == 4) return ack(h, -1, "no intact stock firmware on the other bank");
		if (stock_result) return ack(h, -1, reason_or("stock return unsupported or preparation failed"));
		int result = ack(h, 0, "rebooting into stock firmware");
		if (!result) reboot_after_ack();
		return result;
	}
	if (cmd == 3 && n == 32 && !memcmp(payload, "clean", 6)) {
		for (unsigned i = 6; i < 32; i++)
			if (payload[i])
				return ack(h, -1, "invalid clean request");
		/* Clean again in clean mode, no installer running (a worker is
		 * refused above): the host lost an upload between chunks and
		 * starts over (the client sends clean before READY), so the
		 * partial transfer goes. */
		if (file >= 0 && !clean)
			return ack(h, -1, "transfer active");
		if (file >= 0) {
			reset_transfer();
			prepared = 0;
			state = 0;
		}
		int clean_result = run_helper("clean");
		if (clean_result == 10) {
			clean = prepared = 0;
			snprintf(detail, sizeof(detail), "rebooting into clean mode");
			int result = ack(h, 0, detail);
			if (!result)
				reboot_after_ack();
			return result;
		}
		if (clean_result) {
			/* Refused from normal mode (a backend that checks first,
			 * the VRX Pro's, whose card it cannot update): an answer, not a
			 * latched failure, so FIND_DEVICE keeps showing the USB
			 * mode. A failed clean in clean mode, or after a failure,
			 * is kept. */
			if (!clean && state >= 0)
				return ack(h, -1, reason_or("clean-mode preparation failed"));
			clean = prepared = 0;
			state = -1;
			snprintf(detail, sizeof(detail), "%s", reason_or("clean-mode preparation failed"));
			return ack(h, -1, detail);
		}
		clean = 1;
		prepared = 0;
		state = 0;
		snprintf(detail, sizeof(detail), "clean RAM mode");
		return ack(h, 0, "OK");
	}
	/* The PC tool's radio frequency page (119-122) edits stock's radio config,
	 * which fpvOS does not use. */
	if (cmd >= 0x77 && cmd <= 0x7a)
		return ack(h, -1, "frequency settings: use the goggle menu on fpvOS");
	if (!clean)
		return ack(h, -1, "enter clean mode first");
	if (cmd == 0x72 && !n) {
		reset_transfer();
		unlink(status_file);
		prepared = 1;
		state = 0;
		snprintf(detail, sizeof(detail), "ready to receive");
		return ack(h, 0, "OK");
	}
	for (unsigned i = 0; cmd == 0x73 && n == 328 && i < 32; i++)
		if (payload[i] >= 'A' && payload[i] <= 'F')
			payload[i] += 'a' - 'A';
	if (cmd == 0x73 && n == 328) {
		uint32_t size = fpvos_get_le32(payload + 64);
		int want_install = 0, want_self_reboot = 0, verify_only;
		if (fpvos_board_destination) {
			/* A refusal need not touch the flags it is given. */
			int accepted = fpvos_board_destination(payload + 72, &want_install,
								&want_self_reboot);
			if (!accepted)
				want_install = want_self_reboot = 0;
			verify_only = accepted && !want_install;
		} else {
			want_install = destination_matches(payload + 72, "/tmp/pc/fpvos.fwu",
							   fpvos_board.legacy_install_destination);
			verify_only = destination_matches(payload + 72, "/tmp/pc/fpvos.verify",
							  fpvos_board.legacy_verify_destination);
		}
		/* FILE_START resent before any data: the same transfer (MD5, size
		 * and kind of destination), acknowledged again. */
		if (file >= 0 && !received && size == total && !memcmp(payload, expected_md5, 32) &&
		    (want_install || verify_only) && want_install == install_requested &&
		    want_self_reboot == self_reboot)
			return ack(h, 0, "OK");
		if (prepared && file < 0) {
			uint32_t limit = 0;
			for (unsigned kind = 0; kind < 2; kind++)
				if (fpvos_board.counts[kind] && fpvos_board.bundle_limits[kind] > limit)
					limit = fpvos_board.bundle_limits[kind];
			/* Nothing of a refused request (or an earlier install) is
			 * left for a later FILE_END. */
			install_requested = self_reboot = 0;
			if (!size || size > limit || fpvos_get_le32(payload + 68) != 1 ||
			    (!want_install && !verify_only))
				return ack(h, -1, "invalid size or destination");
			for (unsigned i = 0; i < 32; i++)
				if (!((payload[i] >= '0' && payload[i] <= '9') ||
				      (payload[i] >= 'a' && payload[i] <= 'f')))
					return ack(h, -1, "invalid MD5");
			for (unsigned i = 32; i < 64; i++)
				if (payload[i])
					return ack(h, -1, "invalid MD5 padding");
			reset_transfer();
			file = open(staging, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
			if (file < 0)
				return ack(h, -1, "cannot stage file");
			total = size;
			install_requested = want_install;
			self_reboot = want_self_reboot;
			memcpy(expected_md5, payload, 32);
			expected_md5[32] = 0;
			state = 1;
			last_data = now();
			snprintf(detail, sizeof(detail), "receiving");
			return ack(h, 0, "OK");
		}
	}
	if (cmd == 0x74 && n && file >= 0) {
		if (have_last && seq == last_seq) {
			if (crc != last_crc || n != last_len)
				return ack(h, -1, "changed retransmission");
			return ack(h, 0, "OK");
		}
		/* The vendor's PC tool resends an unanswered chunk under a new seq,
		 * its retry count raised: the chunk already written. */
		if (have_last && fpvos_get_le32(h + 28) && crc == last_crc && n == last_len) {
			last_seq = seq;
			return ack(h, 0, "OK");
		}
		if (have_last && (int32_t)(seq - last_seq) <= 0)
			return ack(h, -1, "out-of-order data");
		if (n > total - received)
			return ack(h, -1, "file overrun");
		if (io(file, payload, n, 1)) {
			reset_transfer();
			state = -1;
			return ack(h, -1, "write failed");
		}
		received += n;
		last_data = now();
		have_last = 1;
		last_seq = seq;
		last_crc = crc;
		last_len = n;
		return ack(h, 0, "OK");
	}
	if (cmd == 0x75 && !n && file >= 0) {
		if (received != total)
			return ack(h, -1, "incomplete file");
		int error = fsync(file);
		if (close(file))
			error = 1;
		file = -1;
		prepared = 0;
		int md5_result = error ? 0 : check_md5();
		if (error || md5_result) {
			reset_transfer();
			state = -1;
			snprintf(detail, sizeof(detail), "%s", error ? "staging sync/close failed"
				 : md5_result < 0 ? "MD5 helper failed" : "MD5 mismatch");
			return ack(h, -1, detail);
		}
		if (!install_requested && run_helper("verify")) {
			reset_transfer();
			state = -1;
			snprintf(detail, sizeof(detail), "%s", reason_or("package validation failed"));
			return ack(h, -1, detail);
		}
		if (install_requested) {
			worker = fork();
			if (worker < 0) {
				worker = 0;
				return ack(h, -1, "cannot start installer");
			}
			if (!worker) {
				signal(SIGHUP, SIG_IGN);
				signal(SIGINT, SIG_IGN);
				signal(SIGTERM, SIG_IGN);
				signal(SIGPIPE, SIG_IGN);
				/* The helper itself (it execs the installer), not a
				 * child of it, so that an installer killed by a
				 * signal is seen as one. It keeps the receiver's lock
				 * across the exec: no second receiver (a respawn after
				 * this one died) starts while it installs. */
				fcntl(lock, F_SETFD, 0);
				execl(helper, helper, "install", staging, (char *)NULL);
				_exit(127);
			}
			state = 3;
			install_progress = 0;
			snprintf(detail, sizeof(detail), "installer starting");
		} else {
			state = 2;
			snprintf(detail, sizeof(detail), "verified only; not installed");
		}
		end_done = 1;
		return ack(h, 0, "OK");
	}
	return ack(h, -1, "invalid command or state");
}
int main(int argc, char **argv)
{
	if (argc != 4) {
		fprintf(stderr, "usage: %s TTY PRIVATE_STAGING_DIRECTORY HELPER\n", argv[0]);
		return 2;
	}
	signal(SIGTERM, stop_requested);
	signal(SIGINT, stop_requested);
	signal(SIGHUP, SIG_IGN);
	umask(077);
	helper = argv[3];
	struct stat st;
	if (lstat(argv[2], &st) || !S_ISDIR(st.st_mode) || st.st_uid != geteuid() ||
	    (st.st_mode & 077)) {
		fprintf(stderr, "staging directory must be private and owned by updater\n");
		return 2;
	}
	if (snprintf(staging, sizeof(staging), "%s/package.fwu", argv[2]) >= (int)sizeof(staging))
		return 2;
	if (snprintf(status_file, sizeof(status_file), "%s/status", argv[2]) >=
	    (int)sizeof(status_file))
		return 2;
	char lockname[512];
	if (snprintf(lockname, sizeof(lockname), "%s/lock", argv[2]) >= (int)sizeof(lockname))
		return 2;
	lock = open(lockname, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB))
		return 2;
	port = open(argv[1], O_RDWR | O_NOCTTY | O_CLOEXEC);
	if (port < 0) {
		perror("serial");
		return 1;
	}
	struct termios t;
	if (tcgetattr(port, &t))
		return 1;
	cfmakeraw(&t);
	t.c_cflag |= CLOCAL | CREAD;
	t.c_cflag &= ~CRTSCTS;
	if (tcsetattr(port, TCSANOW, &t))
		return 1;
	/* Preserve failed transaction evidence across USB reconnects. */
	restore_status();
	if (state >= 0)
		reset_transfer();
	/* A completed install (4) is kept as it is until the reboot: no mode text
	 * over it, and no startup clean that could turn it into a failure. */
	if (state == 0 && bridge_mode())
		snprintf(detail, sizeof(detail), "bridge mode");
	if (state >= 0 && fpvos_receiver_clean_at_start) {
		clean = 1;
		if (state == 0)
			snprintf(detail, sizeof(detail), "clean RAM mode");
	} else if (state == 0 && access(CLEAN_BOOT_MARKER, F_OK) == 0) {
		int clean_result = run_helper("clean");
		if (clean_result) {
			/* Keep info/status and a later clean retry available. Uploads
			 * remain blocked until readiness actually succeeds. */
			clean = prepared = 0;
			state = -1;
			if (helper_reason[0])
				snprintf(detail, sizeof(detail), "%s", helper_reason);
			else
				snprintf(detail, sizeof(detail),
					 "clean-mode startup failed (helper status %d)", clean_result);
			fprintf(stderr, "%s\n", detail);
		} else {
			clean = 1;
			snprintf(detail, sizeof(detail), "clean RAM mode");
		}
	}
	for (;;) {
		refresh_worker();
		if (stopping && !worker)
			break;
		if (file >= 0 && now() - last_data >= TRANSFER_IDLE_SECONDS * 1000LL) {
			reset_transfer();
			prepared = 0;
			state = 0;
			snprintf(detail, sizeof(detail), "clean RAM mode");
			fprintf(stderr, "upload abandoned: no data for %d s\n", TRANSFER_IDLE_SECONDS);
		}
		unsigned char h[HEADER];
		int got = next_header(h);
		if (!got)
			continue;
		if (got < 0)
			break;
		uint32_t n = fpvos_get_le32(h + 20), crc = fpvos_get_le32(h + 32);
		if (memcmp(h, "OTRA", 4) || h[4] != 0xdc || h[5] != 0x0c || h[6] != 1 || h[7] ||
		    h[16] != 2 || h[17] || n > CHUNK)
			break;
		if (io(port, payload, n, 0))
			break;
		fpvos_put_le32(h + 32, 0);
		if (~fpvos_crc32_update(fpvos_crc32_update(~0U, h, HEADER), payload, n) != crc) {
			if (ack(h, -1, "CRC mismatch"))
				break;
			continue;
		}
		/* Retry count is excluded from data identity, so a retry can change it. */
		if (dispatch(h, n, ~fpvos_crc32_update(~0U, payload, n)))
			break;
	}
	/* Disconnecting the cable must not interrupt a flash transaction. */
	while (worker) {
		refresh_worker();
		if (worker)
			sleep(1);
	}
	if (state >= 0)
		reset_transfer();
	close(port);
	close(lock);
	return 0;
}
