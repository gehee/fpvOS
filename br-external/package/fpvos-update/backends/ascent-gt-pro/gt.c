/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Caddx Ascent GT Pro: gtpro-serial, what is on fpvOS's USB serial port.
 *
 *   gtpro-serial [TTY [SHELL]]      /dev/ttyGS0 /usr/sbin/root-shell
 *
 * The port is shared. Requests of the flasher's protocol go to the updater (the
 * Lite's, ../ascent-lite/lite.c, which here only says what the unit is, switches
 * back to stock, turns the USB network on and carries the settings over a
 * flash), and anything else goes to a root shell. Each has a pseudo-terminal of
 * its own; only the one last spoken to is heard. The updater keeps the port
 * until nothing has come for QUIET_MS, then a key typed goes to the shell again.
 *
 * It installs as the Lite's does, from the update system: a restart into RAM
 * (usr/sbin/ram-root), where the bank fpvOS runs from can be written. Stock's
 * bank never is; in normal mode there is not even a device node for it
 * (flash-guard).
 */
static int gt_temperature(void);
static void gt_network(void);
#define FPVOS_ASCENT_GT_PRO 1
#define fpvos_board_main lite_board_main
#include "../ascent-lite/lite.c"
#undef fpvos_board_main

#include <poll.h>
#include <sys/prctl.h>
#include <termios.h>
#include <time.h>

/* stock's temp_measure.sh: the sensor's reading, in degrees */
static int gt_temperature(void)
{
	int fd = open("/dev/mem", O_RDONLY | O_SYNC | O_CLOEXEC);
	if (fd < 0)
		return 0;
	long page = sysconf(_SC_PAGESIZE);
	off_t base = 0x1102a008 & ~(off_t)(page - 1);
	volatile uint32_t *m = mmap(NULL, page, PROT_READ, MAP_SHARED, fd, base);
	close(fd);
	if (m == MAP_FAILED)
		return 0;
	int raw = m[(0x1102a008 - base) / 4] & 0x3ff;
	munmap((void *)m, page);
	return (raw - 127) * 165 / 784 - 40;
}

/* The serial port goes with this: usb-up answers for the rest. */
static void gt_network(void)
{
	pid_t child = fork();
	if (child)
		return;
	setsid();
	if (!simulated())
		execl("/usr/sbin/usb-up", "usb-up", "net", (char *)NULL);
	_exit(0);
}

/* The settings, over a flash that erases them (gtpro-settings does the work).
 * Its first line is the reason when it fails. */
static int run_settings(const char *args, char *out, size_t size, char why[64])
{
	char tool[PATH_MAX], line[PATH_MAX * 2 + 64];
	at(tool, sizeof(tool), "/usr/sbin/gtpro-settings");
	snprintf(line, sizeof(line), "%s %s 2>/dev/null", tool, args);
	FILE *f = popen(line, "r");
	if (!f)
		return -1;
	size_t n = fread(out, 1, size - 1, f);
	int more = fgetc(f) != EOF, status = pclose(f);
	out[n] = 0;
	if (!status && !more)
		return (int)n;
	if (n && !more)
		snprintf(why, 64, "%.*s", (int)strcspn(out, "\n"), out);
	return -1;
}

int fpvos_board_settings_save(char *out, size_t size, char why[64])
{
	return run_settings("save", out, size, why);
}

int fpvos_board_settings_restore(const unsigned char *in, size_t n, char why[64])
{
	char file[PATH_MAX], args[PATH_MAX + 16], out[256];
	at(file, sizeof(file), "/run/gtpro-settings.in");
	FILE *f = fopen(file, "we");
	if (!f)
		return -1;
	int bad = fwrite(in, 1, n, f) != n;
	if (fclose(f) || bad) {
		unlink(file);
		return -1;
	}
	snprintf(args, sizeof(args), "restore %s", file);
	int r = run_settings(args, out, sizeof(out), why);
	unlink(file);
	return r < 0 ? -1 : 0;
}

#define QUIET_MS 3000
static const unsigned char frame_start[6] = {'O', 'T', 'R', 'A', 0xdc, 0x0c};

static long long clock_ms(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

struct side {
	int master, slave;
	pid_t pid;
	long long started;
};

static int make_raw(int fd)
{
	struct termios t;
	if (tcgetattr(fd, &t))
		return -1;
	cfmakeraw(&t);
	t.c_cflag |= CLOCAL | CREAD;
	t.c_cflag &= ~CRTSCTS;
	return tcsetattr(fd, TCSANOW, &t);
}

static int make_pty(struct side *s, char *name, size_t size)
{
	s->master = posix_openpt(O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
	if (s->master < 0 || grantpt(s->master) || unlockpt(s->master) || ptsname_r(s->master, name, size))
		return -1;
	/* held open, so the master lives on while nobody else has it */
	s->slave = open(name, O_RDWR | O_NOCTTY | O_CLOEXEC);
	return s->slave < 0 ? -1 : 0;
}

/* SHELL null: the updater, on terminal NAME. */
static void start_side(struct side *s, const char *shell, const char *name)
{
	pid_t parent = getpid();
	s->started = clock_ms();
	s->pid = fork();
	if (s->pid)
		return;
	prctl(PR_SET_PDEATHSIG, shell ? SIGHUP : SIGKILL);
	if (getppid() != parent)
		_exit(1);
	signal(SIGPIPE, SIG_DFL);
	setsid();
	if (shell) {
		if (ioctl(s->slave, TIOCSCTTY, 0))
			_exit(127);
		for (int i = 0; i < 3; i++)
			dup2(s->slave, i);
		execl(shell, shell, (char *)NULL);
		_exit(127);
	}
	/* Not executed anew, so what it holds is let go by hand: the port and the
	 * masters, or nothing would notice when they go. */
	for (int fd = 3; fd < 64; fd++)
		close(fd);
	char *args[] = {"ar_fpvhs_upgrade", "-t", "486", "-b", "16", "-e", "16", "-r", "16",
		"-c", exists("/run/update-mode") ? "0" : "1", NULL};
	setenv("FPVOS_LITE_TTY", name, 1);
	optind = 1;
	_exit(lite_board_main(11, args));
}

/* Sends what BUF holds, as far as it goes now; -1 when FD is gone. */
static int drain(int fd, unsigned char *buf, size_t *have)
{
	ssize_t k = write(fd, buf, *have);
	if (k < 0)
		return errno == EAGAIN || errno == EINTR ? 0 : -1;
	*have -= (size_t)k;
	memmove(buf, buf + k, *have);
	return 0;
}

static int serial_main(const char *tty, const char *shell)
{
	static unsigned char in[4096], out[4096];
	size_t in_n = 0, out_n = 0;
	struct side side[2];            /* 0 the shell, 1 the updater */
	char name[2][64];
	int port, active = 0, target = 0;
	long long last = 0;

	signal(SIGPIPE, SIG_IGN);
	signal(SIGHUP, SIG_IGN);
	port = open(tty, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
	if (port < 0 || make_raw(port)) {
		fprintf(stderr, "gtpro-serial: %s: %s\n", tty, strerror(errno));
		return 1;
	}
	for (int i = 0; i < 2; i++)
		if (make_pty(&side[i], name[i], sizeof(name[i]))) {
			fprintf(stderr, "gtpro-serial: no pseudo-terminal: %s\n", strerror(errno));
			return 1;
		}
	make_raw(side[1].slave);
	start_side(&side[0], shell, name[0]);
	start_side(&side[1], NULL, name[1]);
	for (;;) {
		struct pollfd p[3] = {
			{.fd = port, .events = (short)((in_n ? 0 : POLLIN) | (out_n ? POLLOUT : 0))},
			{.fd = side[active].master, .events = (short)(out_n ? 0 : POLLIN)},
			{.fd = in_n ? side[target].master : -1, .events = POLLOUT},
		};
		if (poll(p, 3, 1000) < 0 && errno != EINTR)
			return 1;
		pid_t gone;
		while ((gone = waitpid(-1, NULL, WNOHANG)) > 0)
			for (int i = 0; i < 2; i++)
				if (side[i].pid == gone)
					side[i].pid = 0;
		for (int i = 0; i < 2; i++)     /* an exit starts a new one, once a second at most */
			if (!side[i].pid && clock_ms() - side[i].started >= 1000)
				start_side(&side[i], i ? NULL : shell, name[i]);
		if (p[0].revents & (POLLHUP | POLLERR | POLLNVAL))
			return 0;               /* the port went: usb-shell waits for it */
		if (p[0].revents & POLLIN) {
			ssize_t k = read(port, in, sizeof(in));
			if (!k || (k < 0 && errno != EAGAIN && errno != EINTR))
				return 0;
			if (k > 0) {
				in_n = (size_t)k;
				if (memmem(in, in_n, frame_start, sizeof(frame_start)))
					active = 1;
				else if (active && clock_ms() - last >= QUIET_MS)
					active = 0;
				target = active;
				last = clock_ms();
			}
		}
		if (in_n && drain(side[target].master, in, &in_n))
			in_n = 0;
		if (!out_n) {
			ssize_t k = read(side[active].master, out, sizeof(out));
			if (k > 0)
				out_n = (size_t)k;
		}
		if (out_n && drain(port, out, &out_n))
			return 0;
	}
}

int fpvos_board_main(int argc, char **argv)
{
	if (getenv("FPVOS_LITE_HELPER"))
		return lite_board_main(argc, argv);
	return serial_main(argc > 1 ? argv[1] : "/dev/ttyGS0", argc > 2 ? argv[2] : "/usr/sbin/root-shell");
}
