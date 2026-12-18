// SPDX-License-Identifier: GPL-2.0-only
// ar9311-scaler-test: the ar9311-scaler V4L2 mem2mem driver, end to end, with timing.
//   ar9311-scaler-test FOURCC SW SH DW DH [FILTER [FRAMES [CROP_X CROP_Y CROP_W CROP_H]]]
// FOURCC e.g. NV12, YU12 (I420), YM12 (YUV420M), GREY, RGB3, AB24. FILTER 0
// multi-tap, 1 bilinear. The source: a horizontal ramp in luma (or byte 0),
// neutral chroma (0x80); packed formats: byte 1 0x80, byte 2 a vertical ramp,
// byte 3 0xf0. Prints each frame's time and checks the last output.
// Built with the board's toolchain, e.g.
//   output/p1-gnd/host/bin/aarch64-buildroot-linux-musl-gcc -O2 -static -o ar9311-scaler-test ar9311-scaler-test.c
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <linux/videodev2.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define CID_FILTER (V4L2_CID_USER_BASE + 0x10f0)

static int xioctl(int fd, unsigned long req, void *arg) {
    int r;
    do r = ioctl(fd, req, arg); while (r < 0 && errno == EINTR);
    return r;
}
#define CHECK(x) do { if ((x) < 0) { perror(#x); exit(1); } } while (0)

static int open_scaler(void) {
    glob_t g;
    if (glob("/dev/video*", 0, NULL, &g)) return -1;
    for (size_t i = 0; i < g.gl_pathc; i++) {
        int fd = open(g.gl_pathv[i], O_RDWR);
        struct v4l2_capability cap;
        if (fd >= 0 && !xioctl(fd, VIDIOC_QUERYCAP, &cap) && !strcmp((char *)cap.driver, "ar9311-scaler")) {
            printf("device %s\n", g.gl_pathv[i]);
            globfree(&g);
            return fd;
        }
        if (fd >= 0) close(fd);
    }
    globfree(&g);
    return -1;
}

static uint32_t fourcc(const char *s) {
    char c[4] = { ' ', ' ', ' ', ' ' };
    memcpy(c, s, strlen(s) < 4 ? strlen(s) : 4);
    return v4l2_fourcc(c[0], c[1], c[2], c[3]);
}

// Bytes per pixel when the format is one packed plane, else 0 (YUV with luma first).
static int packed(uint32_t f) {
    switch (f) {
    case V4L2_PIX_FMT_RGB24: case V4L2_PIX_FMT_BGR24: return 3;
    case V4L2_PIX_FMT_ABGR32: case V4L2_PIX_FMT_ARGB32: case V4L2_PIX_FMT_XBGR32: case V4L2_PIX_FMT_XRGB32:
    case V4L2_PIX_FMT_RGBA32: case V4L2_PIX_FMT_BGRA32: case V4L2_PIX_FMT_RGBX32: case V4L2_PIX_FMT_BGRX32: return 4;
    default: return 0;
    }
}

struct buf { void *p[VIDEO_MAX_PLANES]; size_t len[VIDEO_MAX_PLANES]; int fd[VIDEO_MAX_PLANES]; unsigned n; };

// SCALER_DMABUF=1: the buffers come from a second instance of the scaler
// (MMAP, then VIDIOC_EXPBUF) and are imported as DMA-bufs, as a decoder's would be.
static int use_dmabuf;

// SCALER_COMPOSE=x,y,w,h: the picture goes into that rectangle of the
// destination; the rest must keep its fill.
static struct v4l2_rect compose;
static int use_compose;

// The ramp the output should span: the whole 0..255, or a crop's share of it.
static unsigned want_lo = 0, want_hi = 255;

// MMAP buffers on fd (mapped here); with exporter >= 0, made on the exporter
// instead, exported, and fd's queue set up to import them.
static void setup(int fd, int exporter, uint32_t type, struct v4l2_format *f, struct buf *b) {
    const int src = exporter >= 0 ? exporter : fd;
    if (exporter >= 0) {
        struct v4l2_format e = *f;
        CHECK(xioctl(exporter, VIDIOC_S_FMT, &e));
    }
    struct v4l2_requestbuffers rb = { .count = 1, .type = type, .memory = V4L2_MEMORY_MMAP };
    CHECK(xioctl(src, VIDIOC_REQBUFS, &rb));
    struct v4l2_plane pl[VIDEO_MAX_PLANES];
    struct v4l2_buffer qb = { .type = type, .memory = V4L2_MEMORY_MMAP, .index = 0, .m.planes = pl, .length = VIDEO_MAX_PLANES };
    CHECK(xioctl(src, VIDIOC_QUERYBUF, &qb));
    b->n = f->fmt.pix_mp.num_planes;
    for (unsigned i = 0; i < b->n; i++) {
        b->len[i] = pl[i].length;
        b->p[i] = mmap(NULL, pl[i].length, PROT_READ | PROT_WRITE, MAP_SHARED, src, pl[i].m.mem_offset);
        if (b->p[i] == MAP_FAILED) { perror("mmap"); exit(1); }
        b->fd[i] = -1;
        if (exporter >= 0) {
            struct v4l2_exportbuffer eb = { .type = type, .index = 0, .plane = i, .flags = O_RDWR };
            CHECK(xioctl(exporter, VIDIOC_EXPBUF, &eb));
            b->fd[i] = eb.fd;
        }
    }
    if (exporter >= 0) {
        struct v4l2_requestbuffers ib = { .count = 1, .type = type, .memory = V4L2_MEMORY_DMABUF };
        CHECK(xioctl(fd, VIDIOC_REQBUFS, &ib));
    }
}

static void qbuf(int fd, uint32_t type, struct v4l2_format *f, struct buf *b) {
    struct v4l2_plane pl[VIDEO_MAX_PLANES] = { 0 };
    for (unsigned i = 0; i < f->fmt.pix_mp.num_planes; i++) {
        pl[i].bytesused = f->fmt.pix_mp.plane_fmt[i].sizeimage;
        if (use_dmabuf) { pl[i].m.fd = b->fd[i]; pl[i].length = b->len[i]; }
    }
    struct v4l2_buffer qb = { .type = type, .memory = use_dmabuf ? V4L2_MEMORY_DMABUF : V4L2_MEMORY_MMAP, .index = 0,
                              .m.planes = pl, .length = f->fmt.pix_mp.num_planes };
    CHECK(xioctl(fd, VIDIOC_QBUF, &qb));
}

static int dqbuf(int fd, uint32_t type) {
    struct v4l2_plane pl[VIDEO_MAX_PLANES];
    struct v4l2_buffer qb = { .type = type, .memory = use_dmabuf ? V4L2_MEMORY_DMABUF : V4L2_MEMORY_MMAP,
                              .m.planes = pl, .length = VIDEO_MAX_PLANES };
    CHECK(xioctl(fd, VIDIOC_DQBUF, &qb));
    return qb.flags & V4L2_BUF_FLAG_ERROR;
}

// The luma (or packed) plane, and where chroma starts, of a frame in its buffer.
static uint8_t *luma(struct buf *b) { return b->p[0]; }

static void fill(struct buf *b, struct v4l2_format *f) {
    const struct v4l2_pix_format_mplane *p = &f->fmt.pix_mp;
    const uint32_t w = p->width, h = p->height, bpl = p->plane_fmt[0].bytesperline;
    const int ch = packed(p->pixelformat);
    for (unsigned i = 0; i < b->n; i++) memset(b->p[i], 0x80, b->len[i]);
    for (uint32_t y = 0; y < h; y++)
        for (uint32_t x = 0; x < w; x++) {
            uint8_t *px = luma(b) + y * bpl + x * (ch ? ch : 1);
            px[0] = (uint8_t)(x * 255 / (w - 1));
            if (ch >= 3) px[2] = (uint8_t)(y * 255 / (h - 1));
            if (ch == 4) px[3] = 0xf0;
        }
}

// The destination with a compose rectangle: its luma (or packed) plane only,
// the ramp inside it, and the 0xaa fill everywhere else in that plane.
static int check_compose(struct buf *b, struct v4l2_format *f) {
    const struct v4l2_pix_format_mplane *p = &f->fmt.pix_mp;
    const uint32_t bpl = p->plane_fmt[0].bytesperline, h = p->height;
    const int step = packed(p->pixelformat) ? packed(p->pixelformat) : 1;
    const struct v4l2_rect *r = &compose;
    unsigned outside = 0, drops = 0, lo = 255, hi = 0;
    for (uint32_t y = 0; y < h; y++)
        for (uint32_t x = 0; x < bpl; x++) {
            const uint8_t v = luma(b)[y * bpl + x];
            const int in = y >= (uint32_t)r->top && y < r->top + r->height &&
                           x >= r->left * (uint32_t)step && x < (r->left + r->width) * (uint32_t)step;
            if (!in) { outside += v != 0xaa; continue; }
            if ((x - r->left * step) % step) continue;
            lo = v < lo ? v : lo; hi = v > hi ? v : hi;
            if (x >= (uint32_t)(r->left + 1) * step && v + 2 < luma(b)[y * bpl + x - step]) drops++;
        }
    printf("compose %d,%d %ux%u: ramp inside %02x..%02x, %u places where it falls back, "
           "%u bytes outside changed\n", r->left, r->top, r->width, r->height, lo, hi, drops, outside);
    return outside || drops || hi < 0xf0 || lo > 0x10;
}

static int check(struct buf *b, struct v4l2_format *f) {
    if (use_compose) return check_compose(b, f);
    const struct v4l2_pix_format_mplane *p = &f->fmt.pix_mp;
    const uint32_t w = p->width, h = p->height, bpl = p->plane_fmt[0].bytesperline;
    const int ch = packed(p->pixelformat), step = ch ? ch : 1;
    int bad = 0;
    unsigned drops = 0, lo = 255, hi = 0;
    for (uint32_t y = 0; y < h; y++)
        for (uint32_t x = 1; x < w; x++) {
            const uint8_t *r = luma(b) + y * bpl;
            if (r[x * step] + 2 < r[(x - 1) * step]) drops++;
            lo = r[x * step] < lo ? r[x * step] : lo; hi = r[x * step] > hi ? r[x * step] : hi;
        }
    printf("ramp: %02x..%02x (expected about %02x..%02x), %u places where it falls back\n",
           lo, hi, want_lo, want_hi, drops);
    if (drops || hi + 12 < want_hi || lo > want_lo + 12 || hi > want_hi + 12 || lo + 12 < want_lo) bad = 1;
    if (ch) {
        unsigned c1 = 0, c3 = 0;
        for (uint32_t y = 0; y < h; y++)
            for (uint32_t x = 0; x < w; x++) {
                const uint8_t *px = luma(b) + y * bpl + x * ch;
                c1 += px[1] != 0x80;
                if (ch == 4) c3 += px[3] != 0xf0;
            }
        printf("byte 1 not 0x80: %u pixels%s", c1, ch == 4 ? "" : "\n");
        if (ch == 4) printf(", byte 3 not 0xf0: %u pixels\n", c3);
        bad |= c1 || c3;
    } else {
        // Chroma: everything past the luma, in its memory planes.
        unsigned off = 0, total = 0;
        for (unsigned i = 0; i < b->n; i++) {
            const uint8_t *q = b->p[i];
            const size_t start = i == 0 ? (size_t)bpl * h : 0, end = p->plane_fmt[i].sizeimage;
            for (size_t k = start; k < end; k++, total++) off += q[k] < 0x7f || q[k] > 0x81;
        }
        if (total) printf("chroma: %u of %u bytes away from 0x80\n", off, total);
        bad |= off != 0;
    }
    return bad;
}

int main(int argc, char **argv) {
    if (argc < 6) {
        fprintf(stderr, "usage: %s FOURCC SW SH DW DH [FILTER [FRAMES [CX CY CW CH]]]\n", argv[0]);
        return 2;
    }
    const uint32_t fmt = fourcc(argv[1]);
    const int filter = argc > 6 ? atoi(argv[6]) : 0, frames = argc > 7 ? atoi(argv[7]) : 10;
    int fd = open_scaler();
    if (fd < 0) { fprintf(stderr, "no ar9311-scaler device (modprobe ar9311_scaler?)\n"); return 1; }

    struct v4l2_format src = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE }, dst = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE };
    src.fmt.pix_mp.pixelformat = fmt; src.fmt.pix_mp.width = atoi(argv[2]); src.fmt.pix_mp.height = atoi(argv[3]);
    CHECK(xioctl(fd, VIDIOC_S_FMT, &src));
    dst.fmt.pix_mp.pixelformat = fmt; dst.fmt.pix_mp.width = atoi(argv[4]); dst.fmt.pix_mp.height = atoi(argv[5]);
    CHECK(xioctl(fd, VIDIOC_S_FMT, &dst));
    if (src.fmt.pix_mp.pixelformat != fmt) { fprintf(stderr, "format %s not supported\n", argv[1]); return 1; }
    if (argc > 11) {
        struct v4l2_selection s = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT, .target = V4L2_SEL_TGT_CROP,
                                    .r = { atoi(argv[8]), atoi(argv[9]), atoi(argv[10]), atoi(argv[11]) } };
        CHECK(xioctl(fd, VIDIOC_S_SELECTION, &s));
        printf("crop %d,%d %ux%u\n", s.r.left, s.r.top, s.r.width, s.r.height);
        const unsigned sw = src.fmt.pix_mp.width;
        want_lo = (unsigned)s.r.left * 255 / (sw - 1);
        want_hi = (unsigned)(s.r.left + s.r.width - 1) * 255 / (sw - 1);
    }
    const char *cs = getenv("SCALER_COMPOSE");
    if (cs && *cs) {
        int x, y, w, h;
        if (sscanf(cs, "%d,%d,%d,%d", &x, &y, &w, &h) != 4) { fprintf(stderr, "SCALER_COMPOSE=x,y,w,h\n"); return 2; }
        struct v4l2_selection s = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE, .target = V4L2_SEL_TGT_COMPOSE,
                                    .r = { x, y, w, h } };
        CHECK(xioctl(fd, VIDIOC_S_SELECTION, &s));
        compose = s.r;
        use_compose = 1;
    }
    struct v4l2_control c = { .id = CID_FILTER, .value = filter };
    CHECK(xioctl(fd, VIDIOC_S_CTRL, &c));
    for (int q = 0; q < 2; q++) {
        struct v4l2_format *f = q ? &dst : &src;
        printf("%s %.4s %ux%u, %u plane(s):", q ? "destination" : "source", (char *)&f->fmt.pix_mp.pixelformat,
               f->fmt.pix_mp.width, f->fmt.pix_mp.height, f->fmt.pix_mp.num_planes);
        for (unsigned i = 0; i < f->fmt.pix_mp.num_planes; i++)
            printf(" [bpl %u size %u]", f->fmt.pix_mp.plane_fmt[i].bytesperline, f->fmt.pix_mp.plane_fmt[i].sizeimage);
        putchar('\n');
    }

    struct buf sb, db;
    const char *dm = getenv("SCALER_DMABUF");
    use_dmabuf = dm && *dm == '1';
    int exporter = -1;
    if (use_dmabuf) {
        exporter = open_scaler();
        if (exporter < 0) { fprintf(stderr, "no second scaler instance to export from\n"); return 1; }
        printf("buffers: exported by a second instance, imported as DMA-bufs\n");
    }
    setup(fd, exporter, src.type, &src, &sb);
    setup(fd, exporter, dst.type, &dst, &db);
    fill(&sb, &src);
    for (unsigned i = 0; i < db.n; i++) memset(db.p[i], 0xaa, db.len[i]);
    uint32_t t = src.type;
    CHECK(xioctl(fd, VIDIOC_STREAMON, &t));
    t = dst.type;
    CHECK(xioctl(fd, VIDIOC_STREAMON, &t));

    double sum = 0, lo = 1e9, hi = 0;
    int errors = 0;
    for (int n = 0; n < frames; n++) {
        struct timespec a, b;
        clock_gettime(CLOCK_MONOTONIC, &a);
        qbuf(fd, src.type, &src, &sb);
        qbuf(fd, dst.type, &dst, &db);
        errors += dqbuf(fd, dst.type) != 0;
        dqbuf(fd, src.type);
        clock_gettime(CLOCK_MONOTONIC, &b);
        const double us = (b.tv_sec - a.tv_sec) * 1e6 + (b.tv_nsec - a.tv_nsec) / 1e3;
        sum += us; lo = us < lo ? us : lo; hi = us > hi ? us : hi;
    }
    const double avg = sum / frames, mpix = (double)src.fmt.pix_mp.width * src.fmt.pix_mp.height / avg;
    printf("%d frames: %.0f us average (%.0f..%.0f), %.1f source Mpixel/s, %d errored\n",
           frames, avg, lo, hi, mpix, errors);
    const int bad = check(&db, &dst);
    printf("%s\n", bad || errors ? "CHECK FAILED" : "CHECK OK");
    return bad || errors;
}
