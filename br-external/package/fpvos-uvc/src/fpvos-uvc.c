// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * fpvos-uvc: the goggle's screen as a USB camera (DVR > USB Video).
 *
 *   fpvos-uvc FUNCTION_DIR SOCKET
 *
 * FUNCTION_DIR is the UVC function in configfs (.../functions/uvc.usb0), set up
 * by fpvos-usb-video with one format, Motion JPEG, and one picture size. SOCKET
 * is kestrel-gnd's (dvr/usb_video.hpp there), connected to only while the
 * computer has the camera open: that connection is what makes kestrel-gnd
 * composite and encode anything.
 *
 * Made for little delay. kestrel-gnd sends a picture only against a credit, and
 * takes the newest one then; at most HELD pictures are asked for or waiting for
 * USB together, so one that USB has no room for is never made, and none queues
 * up behind older ones.
 *
 * The kernel keeps the whole gadget - the USB network and the updater's serial
 * port too - off USB until this program has opened the camera's node, and takes
 * it off when this program ends. So it stays up through everything that can be
 * lived with, and waits for the node again when the gadget is bound anew (USB
 * Storage, the radio bridge).
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include <linux/usb/ch9.h>
#include <linux/usb/g_uvc.h>
#include <linux/usb/video.h>
#include <linux/videodev2.h>

#define BUFFERS 3
#define HELD 2			/* pictures asked for or in the gadget: one on USB, one being made */
#define REPEAT_US 100000	/* no new picture for this long: the last again (a still screen) */
#define RECONNECT_US 250000
#define REPORT_US 10000000
#define MAGIC 0x4a56554bu	/* kestrel-gnd's UsbVideo::kMagic */
#define CONTROL_LEN 34		/* the probe/commit block of UVC 1.1, the version announced */

struct header {			/* kestrel-gnd's UsbVideo::Header */
	uint32_t magic, len;
	uint64_t shown_us;	/* CLOCK_MONOTONIC, the refresh the picture was on screen */
};

struct buffer {
	void *at;
	size_t size;
	uint32_t len;		/* the JPEG in it, 0: none */
	uint64_t shown_us;	/* 0: a repeat, not timed */
	bool queued;
};

static const uint32_t intervals[] = {166666, 333333};	/* 100 ns: 60, 30 a second */

static const char *function_dir, *socket_path;
static int width, height, control_intf, streaming_intf;
static uint32_t max_payload, max_frame;

static int cam = -1;		/* the gadget's V4L2 node */
static int app = -1;		/* kestrel-gnd */
static bool streaming;
static struct buffer buf[BUFFERS];
static int last = -1;		/* the buffer of the newest picture sent to USB */
static int queued;
static int credits;		/* given to kestrel-gnd, no picture back yet */
static struct uvc_streaming_control probe, commit;
static int set_cur;		/* the control a SET_CUR's data is coming for */
static uint8_t error_code;	/* VC_REQUEST_ERROR_CODE's answer */

static struct header head;	/* the picture being read */
static size_t head_got, body_got;
static int into = -1;		/* its buffer; -1: read and dropped */

static uint64_t next_credit_us, last_queue_us, last_try_us;
static uint64_t report_us, bytes;
static unsigned sent, repeats, dropped, ages;
static uint32_t age_ms10[1200];	/* 0.1 ms each: picture on screen -> all of it over USB */

static volatile sig_atomic_t quit;
static void on_signal(int sig) { (void)sig; quit = 1; }

static uint64_t now_us(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return (uint64_t)t.tv_sec * 1000000 + (uint64_t)t.tv_nsec / 1000;
}

__attribute__((format(printf, 1, 2))) static void say(const char *f, ...)
{
	va_list a;
	va_start(a, f);
	fputs("fpvos-uvc: ", stdout);
	vprintf(f, a);
	putchar('\n');
	fflush(stdout);
	va_end(a);
}

static long read_number(const char *rel, long otherwise)
{
	char path[512], text[64] = "";
	snprintf(path, sizeof path, "%s/%s", function_dir, rel);
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return otherwise;
	ssize_t n = read(fd, text, sizeof text - 1);
	close(fd);
	if (n <= 0)
		return otherwise;
	char *end;
	long v = strtol(text, &end, 0);
	return end == text ? otherwise : v;
}

/* ---- kestrel-gnd's side ---- */

static void app_close(void)
{
	if (app < 0)
		return;
	close(app);
	app = -1;
	credits = 0;
	head_got = body_got = 0;
	into = -1;
}

static void app_open(uint64_t now)
{
	struct sockaddr_un a = {.sun_family = AF_UNIX};
	if (app >= 0 || now - last_try_us < RECONNECT_US)
		return;
	last_try_us = now;
	snprintf(a.sun_path, sizeof a.sun_path, "%s", socket_path);
	app = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	if (app >= 0 && connect(app, (struct sockaddr *)&a, sizeof a) != 0) {
		close(app);	/* not running (yet): tried again */
		app = -1;
	}
}

static uint32_t frame_us(void)
{
	return commit.dwFrameInterval / 10;
}

/* Ask for the next picture as soon as USB will have room for it. */
static void give_credits(uint64_t now)
{
	while (streaming && app >= 0 && credits + queued < HELD) {
		/* At 30 a second: not sooner than that, a little early so that a
		 * picture is not missed for jitter. At 60 the screen sets the pace. */
		if (frame_us() > 20000) {
			if (now + 4000 < next_credit_us)
				return;
			next_credit_us = (next_credit_us + 100000 < now ? now : next_credit_us) + frame_us();
		}
		char one = 1;
		if (send(app, &one, 1, MSG_NOSIGNAL) != 1) {
			app_close();
			return;
		}
		credits++;
	}
}

/* ---- the camera's side ---- */

static void cam_free(void)
{
	struct v4l2_requestbuffers none = {.type = V4L2_BUF_TYPE_VIDEO_OUTPUT, .memory = V4L2_MEMORY_MMAP};
	for (int i = 0; i < BUFFERS; i++)
		if (buf[i].at)
			munmap(buf[i].at, buf[i].size);
	memset(buf, 0, sizeof buf);
	last = -1;
	queued = 0;
	if (cam >= 0)
		ioctl(cam, VIDIOC_REQBUFS, &none);
}

static void report(void)
{
	unsigned half = 0, most = 0, seen = 0;
	const double s = (double)(now_us() - report_us) / 1e6;
	if (s > 0.5 && sent + repeats) {
		for (unsigned i = 0; i < 1200; i++) {
			if (!age_ms10[i])
				continue;
			most = i;
			if (seen * 2 < ages)
				half = i;
			seen += age_ms10[i];
		}
		say("%.1f pictures a second, %.0f KB each, %u repeats, %u dropped; from the screen to the end of its "
		    "USB transfer %.1f ms median, %.1f ms at most",
		    sent / s, sent ? (double)bytes / sent / 1000 : 0, repeats, dropped, half / 10.0, most / 10.0);
	}
	memset(age_ms10, 0, sizeof age_ms10);
	sent = repeats = dropped = ages = 0;
	bytes = 0;
	report_us = now_us();
}

static void stream_stop(void)
{
	int type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
	if (streaming) {
		report();
		say("the computer closed the camera");
	}
	streaming = false;
	app_close();
	/* Also after a STREAMON that failed here: this is what answers the
	 * computer's request to stop. */
	if (cam >= 0)
		ioctl(cam, VIDIOC_STREAMOFF, &type);
	cam_free();
}

static bool stream_start(void)
{
	int type = V4L2_BUF_TYPE_VIDEO_OUTPUT;
	struct v4l2_format f = {.type = V4L2_BUF_TYPE_VIDEO_OUTPUT};
	struct v4l2_requestbuffers r = {.count = BUFFERS, .type = V4L2_BUF_TYPE_VIDEO_OUTPUT,
					.memory = V4L2_MEMORY_MMAP};
	if (streaming)
		stream_stop();
	f.fmt.pix.width = (uint32_t)width;
	f.fmt.pix.height = (uint32_t)height;
	f.fmt.pix.pixelformat = V4L2_PIX_FMT_MJPEG;
	f.fmt.pix.field = V4L2_FIELD_NONE;
	f.fmt.pix.sizeimage = max_frame;
	/* Below 0, not other than 0: this kernel's REQBUFS returns the count. */
	if (ioctl(cam, VIDIOC_S_FMT, &f) < 0 || ioctl(cam, VIDIOC_REQBUFS, &r) < 0)
		goto failed;
	if (r.count < BUFFERS) {
		errno = ENOMEM;
		goto failed;
	}
	for (unsigned i = 0; i < BUFFERS; i++) {
		struct v4l2_buffer b = {.index = i, .type = V4L2_BUF_TYPE_VIDEO_OUTPUT, .memory = V4L2_MEMORY_MMAP};
		if (ioctl(cam, VIDIOC_QUERYBUF, &b) < 0)
			goto failed;
		void *p = mmap(NULL, b.length, PROT_READ | PROT_WRITE, MAP_SHARED, cam, b.m.offset);
		if (p == MAP_FAILED)
			goto failed;
		buf[i].at = p;
		buf[i].size = b.length;
	}
	/* The computer waits for this one to have its request answered. */
	if (ioctl(cam, VIDIOC_STREAMON, &type) < 0)
		goto failed;
	streaming = true;
	next_credit_us = last_try_us = 0;
	memset(age_ms10, 0, sizeof age_ms10);
	sent = repeats = dropped = ages = 0;
	bytes = 0;
	report_us = last_queue_us = now_us();
	say("the computer opened the camera, %dx%d at %u a second", width, height, 10000000 / commit.dwFrameInterval);
	return true;
failed:
	say("the camera cannot start: %s", strerror(errno));
	stream_stop();
	return false;
}

static void queue_buffer(int i, uint64_t shown_us)
{
	struct v4l2_buffer b = {.index = (uint32_t)i, .type = V4L2_BUF_TYPE_VIDEO_OUTPUT,
				.memory = V4L2_MEMORY_MMAP, .bytesused = buf[i].len, .field = V4L2_FIELD_NONE};
	last_queue_us = now_us();
	if (ioctl(cam, VIDIOC_QBUF, &b) < 0)
		return;		/* the computer is gone: its event comes */
	buf[i].queued = true;
	buf[i].shown_us = shown_us;
	queued++;
	last = i;
}

static void take_back(void)
{
	for (;;) {
		struct v4l2_buffer b = {.type = V4L2_BUF_TYPE_VIDEO_OUTPUT, .memory = V4L2_MEMORY_MMAP};
		if (ioctl(cam, VIDIOC_DQBUF, &b) < 0 || b.index >= BUFFERS)
			return;
		struct buffer *d = &buf[b.index];
		if (!d->queued)
			continue;
		d->queued = false;
		queued--;
		if (!d->shown_us) {
			repeats++;
			continue;
		}
		const uint64_t age = (now_us() - d->shown_us) / 100;
		age_ms10[age < 1200 ? age : 1199]++;
		ages++;
		sent++;
		bytes += d->len;
	}
}

/* kestrel-gnd's picture straight into a buffer USB sends from. */
static void app_read(void)
{
	static uint8_t waste[65536];
	while (app >= 0 && streaming) {
		ssize_t n;
		if (head_got < sizeof head) {
			n = recv(app, (uint8_t *)&head + head_got, sizeof head - head_got, 0);
			if (n > 0 && (head_got += (size_t)n) == sizeof head) {
				if (head.magic != MAGIC || !head.len) {
					say("kestrel-gnd's pictures are not understood");
					app_close();
					return;
				}
				body_got = 0;
				into = -1;
				for (int i = 0; i < BUFFERS; i++)
					if (!buf[i].queued && i != last && head.len <= buf[i].size)
						into = i;
				if (into >= 0)
					buf[into].len = 0;
			}
		} else {
			size_t want = head.len - body_got;
			void *to = into >= 0 ? (uint8_t *)buf[into].at + body_got : waste;
			if (into < 0 && want > sizeof waste)
				want = sizeof waste;
			n = recv(app, to, want, 0);
			if (n > 0 && (body_got += (size_t)n) == head.len) {
				head_got = 0;
				if (credits > 0)
					credits--;
				if (into >= 0) {
					buf[into].len = head.len;
					queue_buffer(into, head.shown_us ? head.shown_us : 1);
				} else {
					dropped++;	/* bigger than the size announced */
				}
				into = -1;
			}
		}
		if (n < 0 && errno == EINTR)
			continue;
		if (n < 0 && errno == EAGAIN)
			return;
		if (n <= 0)
			app_close();	/* kestrel-gnd ended or restarts: connected to again */
	}
}

/* ---- what the computer asks ---- */

static void fill(struct uvc_streaming_control *c, uint32_t interval)
{
	memset(c, 0, sizeof *c);
	c->bmHint = 1;		/* the interval is kept, the rest follows from it */
	c->bFormatIndex = 1;
	c->bFrameIndex = 1;
	c->dwFrameInterval = intervals[0];
	for (unsigned i = 0; i < sizeof intervals / sizeof *intervals; i++) {
		c->dwFrameInterval = intervals[i];
		if (interval <= intervals[i])
			break;
	}
	c->dwMaxVideoFrameSize = max_frame;
	c->dwMaxPayloadTransferSize = max_payload;
	c->dwClockFrequency = 48000000;
	c->bmFramingInfo = 3;	/* frame IDs and ends of frame are marked */
	c->bPreferedVersion = 1;
	c->bMaxVersion = 1;
}

static void on_setup(const struct usb_ctrlrequest *q)
{
	/* A length below 0 refuses the request (a stall). */
	struct uvc_request_data a = {.length = -1};
	const int cs = q->wValue >> 8, entity = q->wIndex >> 8, intf = q->wIndex & 0xff;
	/* Rockchip's kernel passes the interface's own number; mainline 0 for
	 * the control interface and 1 for the streaming one. */
	const bool is_stream = !entity && (intf == streaming_intf || (intf == 1 && control_intf != 1));

	set_cur = 0;
	if ((q->bRequestType & USB_TYPE_MASK) == USB_TYPE_CLASS &&
	    (q->bRequestType & USB_RECIP_MASK) == USB_RECIP_INTERFACE) {
		if (is_stream && (cs == UVC_VS_PROBE_CONTROL || cs == UVC_VS_COMMIT_CONTROL)) {
			struct uvc_streaming_control c;
			switch (q->bRequest) {
			case UVC_SET_CUR:
				set_cur = cs;
				a.length = q->wLength < CONTROL_LEN ? q->wLength : CONTROL_LEN;
				break;
			case UVC_GET_CUR:
			case UVC_GET_MIN:
			case UVC_GET_MAX:
			case UVC_GET_DEF:
				if (q->bRequest == UVC_GET_CUR)
					c = cs == UVC_VS_PROBE_CONTROL ? probe : commit;
				else	/* the longest interval is the least of a camera */
					fill(&c, q->bRequest == UVC_GET_MIN ? intervals[1] : intervals[0]);
				memcpy(a.data, &c, CONTROL_LEN);
				a.length = CONTROL_LEN;
				break;
			case UVC_GET_RES:
				memset(a.data, 0, CONTROL_LEN);
				a.length = CONTROL_LEN;
				break;
			case UVC_GET_LEN:
				a.data[0] = CONTROL_LEN;
				a.data[1] = 0;
				a.length = 2;
				break;
			case UVC_GET_INFO:
				a.data[0] = UVC_CONTROL_CAP_GET | UVC_CONTROL_CAP_SET;
				a.length = 1;
				break;
			}
		} else if (!is_stream && !entity && cs == UVC_VC_REQUEST_ERROR_CODE_CONTROL &&
			   (q->bRequest == UVC_GET_CUR || q->bRequest == UVC_GET_INFO)) {
			a.data[0] = q->bRequest == UVC_GET_CUR ? error_code : UVC_CONTROL_CAP_GET;
			a.length = 1;
			ioctl(cam, UVCIOC_SEND_RESPONSE, &a);
			return;		/* asking does not change what it says */
		}
	}
	error_code = a.length < 0 ? 0x06 /* invalid control */ : 0;
	if (ioctl(cam, UVCIOC_SEND_RESPONSE, &a) < 0 && a.length >= 0)
		say("the computer's request was not answered: %s", strerror(errno));
}

static void on_data(const struct uvc_request_data *d)
{
	struct uvc_streaming_control c;
	const int what = set_cur;
	set_cur = 0;
	if (!what || d->length < 26)	/* the block of UVC 1.0, the shortest */
		return;
	memset(&c, 0, sizeof c);
	memcpy(&c, d->data, d->length < CONTROL_LEN ? (size_t)d->length : CONTROL_LEN);
	fill(what == UVC_VS_PROBE_CONTROL ? &probe : &commit, c.dwFrameInterval);
	if (what == UVC_VS_COMMIT_CONTROL)
		probe = commit;
}

static void on_events(void)
{
	struct v4l2_event e;
	while (memset(&e, 0, sizeof e), ioctl(cam, VIDIOC_DQEVENT, &e) >= 0) {
		const struct uvc_event *u = (const void *)&e.u.data;
		switch (e.type) {
		case UVC_EVENT_SETUP:
			on_setup(&u->req);
			break;
		case UVC_EVENT_DATA:
			on_data(&u->data);
			break;
		case UVC_EVENT_STREAMON:
			stream_start();
			break;
		case UVC_EVENT_STREAMOFF:
		case UVC_EVENT_DISCONNECT:
			stream_stop();
			break;
		}
	}
}

/* ---- the node ---- */

/* The V4L2 node of our function: the kernel puts its name beside it. */
static bool find_node(char *path, size_t size)
{
	const char *name = strrchr(function_dir, '/');
	bool found = false;
	DIR *d = opendir("/sys/class/video4linux");
	name = name ? name + 1 : function_dir;
	for (struct dirent *e; d && !found && (e = readdir(d));) {
		char file[320], text[64] = "";
		if (e->d_name[0] == '.')
			continue;
		snprintf(file, sizeof file, "/sys/class/video4linux/%s/function_name", e->d_name);
		int fd = open(file, O_RDONLY | O_CLOEXEC);
		if (fd < 0)
			continue;
		if (read(fd, text, sizeof text - 1) > 0) {
			text[strcspn(text, "\n")] = 0;
			found = !strcmp(text, name);
			snprintf(path, size, "/dev/%s", e->d_name);
		}
		close(fd);
	}
	if (d)
		closedir(d);
	return found;
}

static bool cam_open(void)
{
	static const uint32_t events[] = {UVC_EVENT_DATA, UVC_EVENT_STREAMON, UVC_EVENT_STREAMOFF,
					  UVC_EVENT_DISCONNECT, UVC_EVENT_SETUP};
	char path[300];
	if (!find_node(path, sizeof path))
		return false;
	cam = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC);
	if (cam < 0)
		return false;
	control_intf = (int)read_number("control/bInterfaceNumber", 0);
	streaming_intf = (int)read_number("streaming/bInterfaceNumber", 1);
	fill(&probe, intervals[0]);
	fill(&commit, intervals[0]);
	/* SETUP last: it is what puts the gadget on USB. */
	for (unsigned i = 0; i < sizeof events / sizeof *events; i++) {
		struct v4l2_event_subscription s = {.type = events[i]};
		if (ioctl(cam, VIDIOC_SUBSCRIBE_EVENT, &s) < 0) {
			say("%s: %s", path, strerror(errno));
			close(cam);
			cam = -1;
			return false;
		}
	}
	say("%s ready, %dx%d, interfaces %d and %d", path, width, height, control_intf, streaming_intf);
	return true;
}

static void cam_close(void)
{
	stream_stop();
	close(cam);
	cam = -1;
}

static int wait_ms(uint64_t now)
{
	if (cam < 0)
		return 100;	/* the gadget is being bound, or is something else for now */
	if (!streaming)
		return -1;
	if (app >= 0 && credits + queued < HELD) {
		uint64_t at = next_credit_us > 4000 ? next_credit_us - 4000 : 0;
		return at <= now ? 1 : (int)((at - now) / 1000) + 1;
	}
	return 50;
}

int main(int argc, char **argv)
{
	if (argc != 3) {
		fprintf(stderr, "Usage: %s FUNCTION_DIR SOCKET\n", argv[0]);
		return 2;
	}
	function_dir = argv[1];
	socket_path = argv[2];
	width = (int)read_number("streaming/mjpeg/m/f/wWidth", 0);
	height = (int)read_number("streaming/mjpeg/m/f/wHeight", 0);
	max_frame = (uint32_t)read_number("streaming/mjpeg/m/f/dwMaxVideoFrameBufferSize", 0);
	max_payload = (uint32_t)read_number("streaming_maxpacket", 0);
	if (width <= 0 || height <= 0 || !max_frame || !max_payload) {
		fprintf(stderr, "fpvos-uvc: %s is not a USB camera set up by fpvos-usb-video\n", function_dir);
		return 1;
	}
	struct sigaction sa = {.sa_handler = on_signal};	/* no SA_RESTART: poll() ends */
	sigaction(SIGTERM, &sa, NULL);
	sigaction(SIGINT, &sa, NULL);

	while (!quit) {
		uint64_t now = now_us();
		if (cam < 0 && !cam_open()) {
			poll(NULL, 0, wait_ms(now));
			continue;
		}
		if (streaming) {
			app_open(now);
			give_credits(now);
			if (!queued && last >= 0 && buf[last].len && now - last_queue_us > REPEAT_US)
				queue_buffer(last, 0);
			if (now - report_us >= REPORT_US)
				report();
		}
		struct pollfd p[2] = {
			{cam, (short)(POLLPRI | (streaming && queued ? POLLOUT : 0)), 0},
			{app, POLLIN, 0},
		};
		if (poll(p, 2, wait_ms(now)) <= 0)
			continue;
		if (p[0].revents & POLLOUT)
			take_back();
		if (p[0].revents & POLLPRI)
			on_events();
		if (p[1].revents)
			app_read();
		if (p[0].revents & (POLLHUP | POLLNVAL | POLLERR)) {
			/* An error alone may be a stream the computer has just
			 * ended; a node that is gone stays an error. */
			struct v4l2_capability c;
			if (ioctl(cam, VIDIOC_QUERYCAP, &c) < 0) {
				say("the gadget was taken down; waiting for it");
				cam_close();
			} else {
				take_back();
				poll(NULL, 0, 5);
			}
		}
	}
	if (cam >= 0)
		cam_close();
	return 0;
}
