// SPDX-License-Identifier: GPL-2.0-only
/* AR9311 scaler: a V4L2 memory-to-memory device.
 *
 * The register layout, bring-up and filter table are the vendor's: its
 * ar_scaler.ko (GPL v2, "artosyn scaler driver", Linux 4.9.38), confirmed on a
 * BETAFPV VR04 HD. The block scales one plane per job: up to 4096 x 4096,
 * 1-4 interleaved bytes per pixel ("channels"), each byte on its own, with a
 * multi-tap filter from a 1 KiB coefficient table or plain bilinear. A format
 * is one job per plane, chained from the interrupt.
 *
 * Its power domain (3), reset and clock gate sit in blocks other drivers own
 * as well (the media CRG, which the codec claims, and a clock leaf the clock
 * driver registers read-only), so they are mapped without requesting them and
 * only this block's bits are changed. A clock and power-domain provider can own
 * them later.
 */
#include <linux/delay.h>
#include <linux/dma-mapping.h>
#include <linux/gcd.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/iopoll.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/slab.h>
#include <linux/workqueue.h>
#include <media/v4l2-ctrls.h>
#include <media/v4l2-device.h>
#include <media/v4l2-event.h>
#include <media/v4l2-ioctl.h>
#include <media/v4l2-mem2mem.h>
#include <media/videobuf2-dma-contig.h>

#define SC_NAME			"ar9311-scaler"

/* The block's registers: TOP, then the job's from +0x1c. */
#define SC_CTRL			0x00	/* bit 0 cleared before a start */
#define SC_IRQ_EN		0x10	/* bit 31 */
#define SC_STATUS		0x14	/* bit 31: done; cleared by writing it back */
#define SC_START		0x18	/* 1: start the job */
#define SC_REG			0x1c
#define R_SRC			(SC_REG + 0x00)
#define R_SRC_STRIDE		(SC_REG + 0x04)
#define R_SRC_SIZE		(SC_REG + 0x08)	/* width | height << 16, 13 bits each */
#define R_CFG			(SC_REG + 0x0c)	/* bits 5-6 filter, 16-20 channels */
#define R_CROP_XY		(SC_REG + 0x10)
#define R_CROP_WH		(SC_REG + 0x14)
#define R_BURST			(SC_REG + 0x24)
#define R_DST_SIZE		(SC_REG + 0x28)
#define R_HSTEP			(SC_REG + 0x2c)	/* step, then (step - 1.0) as 37 bits */
#define R_VSTEP			(SC_REG + 0x3c)
#define R_DST			(SC_REG + 0x4c)
#define R_DST_STRIDE		(SC_REG + 0x50)
#define R_LUT			(SC_REG + 0x54)
#define SC_DONE			BIT(31)

/* The media CRG (0x0a106000): this block's resets and power domain 3. */
#define CRG_RESET		0x010
#define CRG_RESET_SCALER	0x1900		/* bits 8, 11, 12: set = released */
#define CRG_PD_UNLOCK		0x200
#define CRG_PD_KEY		0x00acce55
#define CRG_PD_CTRL		0x204
#define CRG_PD_STATUS		0x208
#define PD_SCALER_ON		0x0808		/* enable and acknowledge, domain 3 */
#define PD_SCALER_REQ		BIT(19)		/* its power-up request pulse */
#define SC_CLOCK_GATE		BIT(12)		/* clock leaf +0x5c, low half */

#define SC_MIN			16
#define SC_MAX			4096
#define SC_TIMEOUT_MS		500
#define SC_LUT_WORDS		256

#define V4L2_CID_AR9311_SCALER_FILTER	(V4L2_CID_USER_BASE + 0x10f0)

/* The vendor's filter coefficients (scaler_lut_table in ar_scaler.ko). */
static const u32 sc_lut[SC_LUT_WORDS] = {
#include "ar9311_scaler_lut.h"
};

/* One job: bytes per pixel and the plane's subsampling. */
struct sc_plane {
	u8 channels, hdiv, vdiv;
};

struct sc_fmt {
	u32 fourcc;
	u8 mem_planes;		/* V4L2 memory planes: 1, or one per job */
	u8 jobs;
	struct sc_plane plane[3];
};

#define PL(c, h, v)	{ .channels = (c), .hdiv = (h), .vdiv = (v) }
static const struct sc_fmt sc_formats[] = {
	{ V4L2_PIX_FMT_GREY,    1, 1, { PL(1, 1, 1) } },
	{ V4L2_PIX_FMT_NV12,    1, 2, { PL(1, 1, 1), PL(2, 2, 2) } },
	{ V4L2_PIX_FMT_NV21,    1, 2, { PL(1, 1, 1), PL(2, 2, 2) } },
	{ V4L2_PIX_FMT_NV16,    1, 2, { PL(1, 1, 1), PL(2, 2, 1) } },
	{ V4L2_PIX_FMT_NV61,    1, 2, { PL(1, 1, 1), PL(2, 2, 1) } },
	{ V4L2_PIX_FMT_YUV420,  1, 3, { PL(1, 1, 1), PL(1, 2, 2), PL(1, 2, 2) } },
	{ V4L2_PIX_FMT_YVU420,  1, 3, { PL(1, 1, 1), PL(1, 2, 2), PL(1, 2, 2) } },
	{ V4L2_PIX_FMT_YUV422P, 1, 3, { PL(1, 1, 1), PL(1, 2, 1), PL(1, 2, 1) } },
	{ V4L2_PIX_FMT_NV12M,   2, 2, { PL(1, 1, 1), PL(2, 2, 2) } },
	{ V4L2_PIX_FMT_NV21M,   2, 2, { PL(1, 1, 1), PL(2, 2, 2) } },
	{ V4L2_PIX_FMT_YUV420M, 3, 3, { PL(1, 1, 1), PL(1, 2, 2), PL(1, 2, 2) } },
	{ V4L2_PIX_FMT_YVU420M, 3, 3, { PL(1, 1, 1), PL(1, 2, 2), PL(1, 2, 2) } },
	{ V4L2_PIX_FMT_RGB24,   1, 1, { PL(3, 1, 1) } },
	{ V4L2_PIX_FMT_BGR24,   1, 1, { PL(3, 1, 1) } },
	{ V4L2_PIX_FMT_ABGR32,  1, 1, { PL(4, 1, 1) } },
	{ V4L2_PIX_FMT_ARGB32,  1, 1, { PL(4, 1, 1) } },
	{ V4L2_PIX_FMT_XBGR32,  1, 1, { PL(4, 1, 1) } },
	{ V4L2_PIX_FMT_XRGB32,  1, 1, { PL(4, 1, 1) } },
	{ V4L2_PIX_FMT_RGBA32,  1, 1, { PL(4, 1, 1) } },
	{ V4L2_PIX_FMT_BGRA32,  1, 1, { PL(4, 1, 1) } },
	{ V4L2_PIX_FMT_RGBX32,  1, 1, { PL(4, 1, 1) } },
	{ V4L2_PIX_FMT_BGRX32,  1, 1, { PL(4, 1, 1) } },
};

struct sc_frame {
	const struct sc_fmt *fmt;
	u32 width, height;
	u32 bpl[3];		/* per job plane, bytes */
	u32 offset[3];		/* per job plane, in its memory plane */
	u32 sizeimage[3];	/* per memory plane */
	enum v4l2_colorspace colorspace;
	enum v4l2_ycbcr_encoding ycbcr_enc;
	enum v4l2_quantization quantization;
	enum v4l2_xfer_func xfer_func;
};

struct sc_dev;

struct sc_ctx {
	struct v4l2_fh fh;
	struct sc_dev *sc;
	struct v4l2_ctrl_handler ctrls;
	struct sc_frame src, dst;
	struct v4l2_rect crop;	/* of the source */
	struct v4l2_rect compose;	/* where in the destination the picture goes */
	u32 filter;		/* 0 multi-tap, 1 bilinear */
};

struct sc_dev {
	struct device *dev;
	void __iomem *regs, *crg, *clock;
	int irq;
	struct v4l2_device v4l2_dev;
	struct video_device *vfd;
	struct v4l2_m2m_dev *m2m;
	struct mutex mutex;
	spinlock_t lock;		/* the running job */
	struct sc_ctx *curr;
	unsigned int job;
	/* The running frame's rectangles, taken under lock when it starts, so a
	 * selection set meanwhile cannot change them between its planes. */
	struct v4l2_rect crop, compose;
	struct delayed_work timeout;
	u32 *lut;
	dma_addr_t lut_dma;
};

static inline struct sc_ctx *file_to_ctx(struct file *file)
{
	return container_of(file_to_v4l2_fh(file), struct sc_ctx, fh);
}

static const struct sc_fmt *sc_find_fmt(u32 fourcc)
{
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(sc_formats); i++)
		if (sc_formats[i].fourcc == fourcc)
			return &sc_formats[i];
	return NULL;
}

/* ---- the hardware ---- */

static void sc_write(struct sc_dev *sc, u32 reg, u32 val) { writel(val, sc->regs + reg); }
static u32 sc_read(struct sc_dev *sc, u32 reg) { return readl(sc->regs + reg); }
static void sc_modify(struct sc_dev *sc, u32 reg, u32 clear, u32 set)
{
	sc_write(sc, reg, (sc_read(sc, reg) & ~clear) | set);
}

/* Power domain 3 up when it is not (fpvOS's codec sequence, for domain 3),
 * the clock gate open, then the block reset as ar_scaler_hw_init does it. */
static int sc_power_up(struct sc_dev *sc)
{
	u32 status;
	int ret = 0;

	if ((readl(sc->crg + CRG_PD_STATUS) & PD_SCALER_ON) != PD_SCALER_ON) {
		writel(CRG_PD_KEY, sc->crg + CRG_PD_UNLOCK);
		writel(readl(sc->crg + CRG_PD_CTRL) | PD_SCALER_ON | PD_SCALER_REQ, sc->crg + CRG_PD_CTRL);
		ret = readl_poll_timeout(sc->crg + CRG_PD_STATUS, status,
					 (status & PD_SCALER_ON) == PD_SCALER_ON, 10, 10000);
		writel(CRG_PD_KEY, sc->crg + CRG_PD_UNLOCK);
		writel(readl(sc->crg + CRG_PD_CTRL) & ~PD_SCALER_REQ, sc->crg + CRG_PD_CTRL);
		if (ret) {
			dev_err(sc->dev, "power domain 3 did not come up: %#x\n", status);
			return ret;
		}
	}
	writel(readl(sc->clock) | SC_CLOCK_GATE, sc->clock);
	return 0;
}

static void sc_hw_init(struct sc_dev *sc)
{
	writel(readl(sc->crg + CRG_RESET) & ~CRG_RESET_SCALER, sc->crg + CRG_RESET);
	udelay(200);
	writel(readl(sc->crg + CRG_RESET) | CRG_RESET_SCALER, sc->crg + CRG_RESET);
	usleep_range(5000, 6000);

	sc_modify(sc, SC_CTRL, BIT(0), 0);
	sc_write(sc, R_CFG, 0x1040d);
	sc_modify(sc, R_CFG, 0x2 | 0x60, 0x4 | 0x8);
	sc_modify(sc, R_BURST, 0xff, 4);
	sc_modify(sc, R_BURST, 0x7f00, 0x7800);
	sc_write(sc, R_LUT, sc->lut_dma);
	sc_write(sc, SC_IRQ_EN, 0);
	sc_write(sc, SC_IRQ_EN, BIT(31));
	sc_modify(sc, R_CFG, 0, 0x8);
	sc_write(sc, SC_STATUS, sc_read(sc, SC_STATUS));
}

/* The 16.16 step, then (step - 1.0) as the 37-bit value the vendor writes. */
static void sc_write_step(struct sc_dev *sc, u32 reg, u32 from, u32 to)
{
	s64 step = div_s64((s64)from << 16, to), phase = step - 0x10000;

	if (phase < 0)
		phase += 1LL << 37;
	sc_write(sc, reg, (u32)step);
	sc_write(sc, reg + 4, (u32)(phase >> 32) & 0x1f);
	sc_write(sc, reg + 8, (u32)phase);
}

static dma_addr_t sc_plane_addr(struct vb2_v4l2_buffer *vb, const struct sc_frame *f, unsigned int j)
{
	if (f->fmt->mem_planes > 1)
		return vb2_dma_contig_plane_dma_addr(&vb->vb2_buf, j);
	return vb2_dma_contig_plane_dma_addr(&vb->vb2_buf, 0) + f->offset[j];
}

/* One plane: scaler_set_batch_registers, then scaler_hw_start_single_frame. */
static void sc_start_job(struct sc_dev *sc, struct sc_ctx *ctx, unsigned int j)
{
	struct vb2_v4l2_buffer *src = v4l2_m2m_next_src_buf(ctx->fh.m2m_ctx);
	struct vb2_v4l2_buffer *dst = v4l2_m2m_next_dst_buf(ctx->fh.m2m_ctx);
	const struct sc_plane *p = &ctx->src.fmt->plane[j];
	u32 sw = ctx->src.width / p->hdiv, sh = ctx->src.height / p->vdiv;
	u32 cx = sc->crop.left / p->hdiv, cy = sc->crop.top / p->vdiv;
	u32 cw = sc->crop.width / p->hdiv, chh = sc->crop.height / p->vdiv;
	u32 dw = sc->compose.width / p->hdiv, dh = sc->compose.height / p->vdiv;
	u32 dst_off = (sc->compose.top / p->vdiv) * ctx->dst.bpl[j] +
		      (sc->compose.left / p->hdiv) * p->channels;
	u32 burst = 8 / p->channels;

	if (cw >= dw && (chh * 100 / dh) * p->channels <= 0xc7f)
		burst = 16 / p->channels;

	sc_modify(sc, SC_CTRL, BIT(0), 0);
	sc_write(sc, R_SRC, sc_plane_addr(src, &ctx->src, j));
	sc_write(sc, R_SRC_STRIDE, ctx->src.bpl[j]);
	sc_write(sc, R_SRC_SIZE, sw | sh << 16);
	sc_modify(sc, R_CFG, 0x2 | 0x60 | 0x1f0000, 0x4 | 0x8 | (ctx->filter & 3) << 5 | p->channels << 16);
	sc_write(sc, R_CROP_XY, cx | cy << 16);
	sc_write(sc, R_CROP_WH, cw | chh << 16);
	sc_modify(sc, R_BURST, 0xff | 0x7f00, 0x7800 | burst | BIT(16));
	sc_write(sc, R_DST_SIZE, dw | dh << 16);
	sc_write(sc, R_DST, sc_plane_addr(dst, &ctx->dst, j) + dst_off);
	sc_write(sc, R_DST_STRIDE, ctx->dst.bpl[j]);
	sc_write_step(sc, R_HSTEP, cw, dw);
	sc_write_step(sc, R_VSTEP, chh, dh);
	sc_write(sc, R_LUT, sc->lut_dma);
	sc_write(sc, SC_STATUS, sc_read(sc, SC_STATUS));
	sc_modify(sc, SC_CTRL, BIT(0), 0);
	sc_write(sc, SC_START, 1);
}

/* Without sc->lock: v4l2_m2m_job_finish may start the next frame at once. */
static void sc_finish(struct sc_dev *sc, struct sc_ctx *ctx, enum vb2_buffer_state state)
{
	struct vb2_v4l2_buffer *src, *dst;

	src = v4l2_m2m_src_buf_remove(ctx->fh.m2m_ctx);
	dst = v4l2_m2m_dst_buf_remove(ctx->fh.m2m_ctx);
	if (src && dst)
		v4l2_m2m_buf_copy_metadata(src, dst, true);
	if (src)
		v4l2_m2m_buf_done(src, state);
	if (dst)
		v4l2_m2m_buf_done(dst, state);
	v4l2_m2m_job_finish(sc->m2m, ctx->fh.m2m_ctx);
}

static void sc_device_run(void *priv)
{
	struct sc_ctx *ctx = priv;
	struct sc_dev *sc = ctx->sc;
	unsigned long flags;

	spin_lock_irqsave(&sc->lock, flags);
	sc->curr = ctx;
	sc->job = 0;
	sc->crop = ctx->crop;
	sc->compose = ctx->compose;
	/* Re-armed per frame, so an earlier frame's timer cannot cut this one short. */
	mod_delayed_work(system_wq, &sc->timeout, msecs_to_jiffies(SC_TIMEOUT_MS));
	sc_start_job(sc, ctx, 0);
	spin_unlock_irqrestore(&sc->lock, flags);
}

static irqreturn_t sc_irq(int irq, void *data)
{
	struct sc_dev *sc = data;
	struct sc_ctx *done = NULL;
	u32 status = sc_read(sc, SC_STATUS);

	sc_write(sc, SC_STATUS, status);
	if (!(status & SC_DONE))
		return IRQ_NONE;

	spin_lock(&sc->lock);
	if (sc->curr) {
		if (++sc->job < sc->curr->src.fmt->jobs) {
			sc_start_job(sc, sc->curr, sc->job);
		} else {
			done = sc->curr;
			sc->curr = NULL;
		}
	}
	spin_unlock(&sc->lock);
	if (done) {
		cancel_delayed_work(&sc->timeout);
		sc_finish(sc, done, VB2_BUF_STATE_DONE);
	}
	return IRQ_HANDLED;
}

/* A frame that never finished: the block reset before its buffers go back. */
static void sc_timeout(struct work_struct *work)
{
	struct sc_dev *sc = container_of(work, struct sc_dev, timeout.work);
	struct sc_ctx *ctx;
	unsigned long flags;

	spin_lock_irqsave(&sc->lock, flags);
	ctx = sc->curr;
	sc->curr = NULL;
	spin_unlock_irqrestore(&sc->lock, flags);
	if (!ctx)
		return;
	dev_err(sc->dev, "job %u of a frame timed out (status %#x): resetting\n",
		sc->job, sc_read(sc, SC_STATUS));
	sc_hw_init(sc);
	sc_finish(sc, ctx, VB2_BUF_STATE_ERROR);
}

static const struct v4l2_m2m_ops sc_m2m_ops = {
	.device_run = sc_device_run,
};

/* ---- formats ---- */

/* Bytes per line of each job plane: the first aligned so that every plane's
 * is a multiple of 16 (the vendor's rule), the others in step with it, as
 * V4L2 lays out NV12 (chroma = luma) and I420 (chroma = luma / 2). A larger
 * first one asked for is kept (rounded up to that alignment), so imported
 * buffers with padded lines, a decoder's, are read as they are laid out. */
#define SC_MAX_BPL		0xfff0		/* the stride register's low 16 bits */
static void sc_fill_frame(struct sc_frame *f, u32 want_bpl0)
{
	const struct sc_fmt *fmt = f->fmt;
	u32 align = 16, bpl0, offset = 0;
	unsigned int j;

	for (j = 1; j < fmt->jobs; j++)
		align = max_t(u32, align, 16 * fmt->plane[0].channels * fmt->plane[j].hdiv / fmt->plane[j].channels);
	bpl0 = ALIGN(f->width * fmt->plane[0].channels, align);
	if (want_bpl0 > bpl0)
		bpl0 = min_t(u32, ALIGN(want_bpl0, align), round_down(SC_MAX_BPL, align));
	memset(f->sizeimage, 0, sizeof(f->sizeimage));
	for (j = 0; j < fmt->jobs; j++) {
		const struct sc_plane *p = &fmt->plane[j];
		u32 size;

		f->bpl[j] = bpl0 * p->channels / (fmt->plane[0].channels * p->hdiv);
		size = f->bpl[j] * (f->height / p->vdiv);
		if (fmt->mem_planes > 1) {
			f->offset[j] = 0;
			f->sizeimage[j] = size;
		} else {
			f->offset[j] = offset;
			offset += size;
			f->sizeimage[0] = offset;
		}
	}
}

static void sc_bound(const struct sc_fmt *fmt, u32 *w, u32 *h)
{
	u32 hdiv = 1, vdiv = 1;
	unsigned int j;

	for (j = 0; j < fmt->jobs; j++) {
		hdiv = max_t(u32, hdiv, fmt->plane[j].hdiv);
		vdiv = max_t(u32, vdiv, fmt->plane[j].vdiv);
	}
	*w = clamp_t(u32, round_down(*w, hdiv), SC_MIN, SC_MAX);
	*h = clamp_t(u32, round_down(*h, vdiv), SC_MIN, SC_MAX);
}

static void sc_to_pix(const struct sc_frame *f, struct v4l2_pix_format_mplane *pix)
{
	unsigned int i;

	pix->pixelformat = f->fmt->fourcc;
	pix->width = f->width;
	pix->height = f->height;
	pix->field = V4L2_FIELD_NONE;
	pix->num_planes = f->fmt->mem_planes;
	pix->colorspace = f->colorspace;
	pix->ycbcr_enc = f->ycbcr_enc;
	pix->quantization = f->quantization;
	pix->xfer_func = f->xfer_func;
	memset(pix->reserved, 0, sizeof(pix->reserved));
	for (i = 0; i < f->fmt->mem_planes; i++) {
		pix->plane_fmt[i].bytesperline = f->bpl[i];
		pix->plane_fmt[i].sizeimage = f->sizeimage[i];
		memset(pix->plane_fmt[i].reserved, 0, sizeof(pix->plane_fmt[i].reserved));
	}
}

static struct sc_frame *sc_frame(struct sc_ctx *ctx, u32 type)
{
	return V4L2_TYPE_IS_OUTPUT(type) ? &ctx->src : &ctx->dst;
}

/* The scaler does not convert: the destination has the source's format. */
static void sc_try(struct sc_ctx *ctx, u32 type, struct v4l2_pix_format_mplane *pix, struct sc_frame *out)
{
	const struct sc_fmt *fmt = V4L2_TYPE_IS_OUTPUT(type) ? sc_find_fmt(pix->pixelformat) : ctx->src.fmt;

	if (!fmt)
		fmt = &sc_formats[1];
	out->fmt = fmt;
	out->width = pix->width;
	out->height = pix->height;
	sc_bound(fmt, &out->width, &out->height);
	if (V4L2_TYPE_IS_OUTPUT(type)) {
		out->colorspace = pix->colorspace ?: V4L2_COLORSPACE_REC709;
		out->ycbcr_enc = pix->ycbcr_enc;
		out->quantization = pix->quantization;
		out->xfer_func = pix->xfer_func;
	} else {
		out->colorspace = ctx->src.colorspace;
		out->ycbcr_enc = ctx->src.ycbcr_enc;
		out->quantization = ctx->src.quantization;
		out->xfer_func = ctx->src.xfer_func;
	}
	sc_fill_frame(out, pix->plane_fmt[0].bytesperline);
	sc_to_pix(out, pix);
}

static int sc_querycap(struct file *file, void *priv, struct v4l2_capability *cap)
{
	strscpy(cap->driver, SC_NAME, sizeof(cap->driver));
	strscpy(cap->card, SC_NAME, sizeof(cap->card));
	strscpy(cap->bus_info, "platform:" SC_NAME, sizeof(cap->bus_info));
	return 0;
}

static int sc_enum_fmt(struct file *file, void *priv, struct v4l2_fmtdesc *f)
{
	if (f->index >= ARRAY_SIZE(sc_formats))
		return -EINVAL;
	f->pixelformat = sc_formats[f->index].fourcc;
	return 0;
}

static int sc_g_fmt(struct file *file, void *priv, struct v4l2_format *f)
{
	sc_to_pix(sc_frame(file_to_ctx(file), f->type), &f->fmt.pix_mp);
	return 0;
}

static int sc_try_fmt(struct file *file, void *priv, struct v4l2_format *f)
{
	struct sc_frame tmp;

	sc_try(file_to_ctx(file), f->type, &f->fmt.pix_mp, &tmp);
	return 0;
}

static int sc_s_fmt(struct file *file, void *priv, struct v4l2_format *f)
{
	struct sc_ctx *ctx = file_to_ctx(file);
	struct vb2_queue *vq = v4l2_m2m_get_vq(ctx->fh.m2m_ctx, f->type);
	struct sc_frame *frame = sc_frame(ctx, f->type);

	if (vb2_is_busy(vq))
		return -EBUSY;
	if (V4L2_TYPE_IS_OUTPUT(f->type)) {
		struct vb2_queue *cq = v4l2_m2m_get_vq(ctx->fh.m2m_ctx, V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE);
		struct sc_frame tmp;

		/* Each job takes its pixel size and plane count from the source and
		 * its strides and planes from the destination: once the destination
		 * has buffers, its format is fixed, and so is the source's. */
		if (vb2_is_busy(cq)) {
			sc_try(ctx, f->type, &f->fmt.pix_mp, &tmp);
			if (tmp.fmt != ctx->dst.fmt)
				return -EBUSY;
		}
		sc_try(ctx, f->type, &f->fmt.pix_mp, frame);
		ctx->crop = (struct v4l2_rect){ 0, 0, frame->width, frame->height };
		/* The destination follows the source's format, at its own size. */
		if (!vb2_is_busy(cq)) {
			ctx->dst.fmt = frame->fmt;
			ctx->dst.colorspace = frame->colorspace;
			ctx->dst.ycbcr_enc = frame->ycbcr_enc;
			ctx->dst.quantization = frame->quantization;
			ctx->dst.xfer_func = frame->xfer_func;
			sc_bound(ctx->dst.fmt, &ctx->dst.width, &ctx->dst.height);
			sc_fill_frame(&ctx->dst, 0);
			ctx->compose = (struct v4l2_rect){ 0, 0, ctx->dst.width, ctx->dst.height };
		}
	} else {
		sc_try(ctx, f->type, &f->fmt.pix_mp, frame);
		ctx->compose = (struct v4l2_rect){ 0, 0, frame->width, frame->height };
	}
	return 0;
}

static int sc_g_selection(struct file *file, void *priv, struct v4l2_selection *s)
{
	struct sc_ctx *ctx = file_to_ctx(file);
	const bool out = V4L2_TYPE_IS_OUTPUT(s->type);
	const struct sc_frame *f = out ? &ctx->src : &ctx->dst;

	switch (s->target) {
	case V4L2_SEL_TGT_CROP:
		if (!out)
			return -EINVAL;
		s->r = ctx->crop;
		return 0;
	case V4L2_SEL_TGT_COMPOSE:
		if (out)
			return -EINVAL;
		s->r = ctx->compose;
		return 0;
	case V4L2_SEL_TGT_CROP_DEFAULT:
	case V4L2_SEL_TGT_CROP_BOUNDS:
	case V4L2_SEL_TGT_COMPOSE_DEFAULT:
	case V4L2_SEL_TGT_COMPOSE_BOUNDS:
		if (out != (s->target == V4L2_SEL_TGT_CROP_DEFAULT || s->target == V4L2_SEL_TGT_CROP_BOUNDS))
			return -EINVAL;
		s->r = (struct v4l2_rect){ 0, 0, f->width, f->height };
		return 0;
	}
	return -EINVAL;
}

/* A rectangle of frame f, on its chroma grid, at least SC_MIN on each side;
 * its left edge on xalign pixels. */
static void sc_fit_rect(const struct sc_frame *f, struct v4l2_rect *r, u32 xalign)
{
	const struct sc_fmt *fmt = f->fmt;
	u32 hdiv = 1, vdiv = 1, w, h;
	int left, top;
	unsigned int j;

	for (j = 0; j < fmt->jobs; j++) {
		hdiv = max_t(u32, hdiv, fmt->plane[j].hdiv);
		vdiv = max_t(u32, vdiv, fmt->plane[j].vdiv);
	}
	xalign = max(xalign, hdiv);
	w = clamp_t(u32, round_down(r->width, hdiv), SC_MIN, f->width);
	h = clamp_t(u32, round_down(r->height, vdiv), SC_MIN, f->height);
	left = clamp_t(int, round_down(r->left, xalign), 0, round_down(f->width - w, xalign));
	top = clamp_t(int, round_down(r->top, vdiv), 0, f->height - h);
	*r = (struct v4l2_rect){ left, top, w, h };
}

/* The source's crop; or where the picture goes in the destination - its
 * left edge such that each plane starts on 16 bytes, as the strides do. */
static int sc_s_selection(struct file *file, void *priv, struct v4l2_selection *s)
{
	struct sc_ctx *ctx = file_to_ctx(file);
	unsigned long flags;

	/* Set under the job lock: a frame starting copies both at once. */
	if (V4L2_TYPE_IS_OUTPUT(s->type) && s->target == V4L2_SEL_TGT_CROP) {
		sc_fit_rect(&ctx->src, &s->r, 1);
		spin_lock_irqsave(&ctx->sc->lock, flags);
		ctx->crop = s->r;
		spin_unlock_irqrestore(&ctx->sc->lock, flags);
		return 0;
	}
	if (!V4L2_TYPE_IS_OUTPUT(s->type) && s->target == V4L2_SEL_TGT_COMPOSE) {
		const struct sc_fmt *fmt = ctx->dst.fmt;
		u32 xalign = 1;
		unsigned int j;

		for (j = 0; j < fmt->jobs; j++)
			xalign = max_t(u32, xalign, 16 * fmt->plane[j].hdiv / gcd(16, fmt->plane[j].channels));
		sc_fit_rect(&ctx->dst, &s->r, xalign);
		spin_lock_irqsave(&ctx->sc->lock, flags);
		ctx->compose = s->r;
		spin_unlock_irqrestore(&ctx->sc->lock, flags);
		return 0;
	}
	return -EINVAL;
}

static const struct v4l2_ioctl_ops sc_ioctl_ops = {
	.vidioc_querycap = sc_querycap,
	.vidioc_enum_fmt_vid_cap = sc_enum_fmt,
	.vidioc_enum_fmt_vid_out = sc_enum_fmt,
	.vidioc_g_fmt_vid_cap_mplane = sc_g_fmt,
	.vidioc_g_fmt_vid_out_mplane = sc_g_fmt,
	.vidioc_try_fmt_vid_cap_mplane = sc_try_fmt,
	.vidioc_try_fmt_vid_out_mplane = sc_try_fmt,
	.vidioc_s_fmt_vid_cap_mplane = sc_s_fmt,
	.vidioc_s_fmt_vid_out_mplane = sc_s_fmt,
	.vidioc_g_selection = sc_g_selection,
	.vidioc_s_selection = sc_s_selection,
	.vidioc_reqbufs = v4l2_m2m_ioctl_reqbufs,
	.vidioc_querybuf = v4l2_m2m_ioctl_querybuf,
	.vidioc_qbuf = v4l2_m2m_ioctl_qbuf,
	.vidioc_dqbuf = v4l2_m2m_ioctl_dqbuf,
	.vidioc_prepare_buf = v4l2_m2m_ioctl_prepare_buf,
	.vidioc_create_bufs = v4l2_m2m_ioctl_create_bufs,
	.vidioc_expbuf = v4l2_m2m_ioctl_expbuf,
	.vidioc_streamon = v4l2_m2m_ioctl_streamon,
	.vidioc_streamoff = v4l2_m2m_ioctl_streamoff,
	.vidioc_subscribe_event = v4l2_ctrl_subscribe_event,
	.vidioc_unsubscribe_event = v4l2_event_unsubscribe,
};

/* ---- queues ---- */

static int sc_queue_setup(struct vb2_queue *vq, unsigned int *nbuffers, unsigned int *nplanes,
			  unsigned int sizes[], struct device *alloc_devs[])
{
	struct sc_frame *f = sc_frame(vb2_get_drv_priv(vq), vq->type);
	unsigned int i;

	if (*nplanes) {
		if (*nplanes != f->fmt->mem_planes)
			return -EINVAL;
		for (i = 0; i < *nplanes; i++)
			if (sizes[i] < f->sizeimage[i])
				return -EINVAL;
		return 0;
	}
	*nplanes = f->fmt->mem_planes;
	for (i = 0; i < *nplanes; i++)
		sizes[i] = f->sizeimage[i];
	return 0;
}

static int sc_buf_prepare(struct vb2_buffer *vb)
{
	struct sc_frame *f = sc_frame(vb2_get_drv_priv(vb->vb2_queue), vb->vb2_queue->type);
	unsigned int i;

	for (i = 0; i < f->fmt->mem_planes; i++) {
		if (vb2_plane_size(vb, i) < f->sizeimage[i])
			return -EINVAL;
		/* The source's payload is the client's; the destination's is the frame. */
		if (!V4L2_TYPE_IS_OUTPUT(vb->vb2_queue->type))
			vb2_set_plane_payload(vb, i, f->sizeimage[i]);
	}
	return 0;
}

static void sc_buf_queue(struct vb2_buffer *vb)
{
	struct sc_ctx *ctx = vb2_get_drv_priv(vb->vb2_queue);

	v4l2_m2m_buf_queue(ctx->fh.m2m_ctx, to_vb2_v4l2_buffer(vb));
}

static void sc_stop_streaming(struct vb2_queue *vq)
{
	struct sc_ctx *ctx = vb2_get_drv_priv(vq);
	struct vb2_v4l2_buffer *vb;

	while ((vb = V4L2_TYPE_IS_OUTPUT(vq->type) ? v4l2_m2m_src_buf_remove(ctx->fh.m2m_ctx)
						   : v4l2_m2m_dst_buf_remove(ctx->fh.m2m_ctx)))
		v4l2_m2m_buf_done(vb, VB2_BUF_STATE_ERROR);
}

static const struct vb2_ops sc_qops = {
	.queue_setup = sc_queue_setup,
	.buf_prepare = sc_buf_prepare,
	.buf_queue = sc_buf_queue,
	.stop_streaming = sc_stop_streaming,
};

static int sc_queue_init(void *priv, struct vb2_queue *src_vq, struct vb2_queue *dst_vq)
{
	struct sc_ctx *ctx = priv;
	int ret;

	src_vq->type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	src_vq->io_modes = VB2_MMAP | VB2_DMABUF;
	src_vq->drv_priv = ctx;
	src_vq->ops = &sc_qops;
	src_vq->mem_ops = &vb2_dma_contig_memops;
	src_vq->buf_struct_size = sizeof(struct v4l2_m2m_buffer);
	src_vq->timestamp_flags = V4L2_BUF_FLAG_TIMESTAMP_COPY;
	src_vq->lock = &ctx->sc->mutex;
	src_vq->dev = ctx->sc->dev;
	ret = vb2_queue_init(src_vq);
	if (ret)
		return ret;

	dst_vq->type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	dst_vq->io_modes = VB2_MMAP | VB2_DMABUF;
	dst_vq->drv_priv = ctx;
	dst_vq->ops = &sc_qops;
	dst_vq->mem_ops = &vb2_dma_contig_memops;
	dst_vq->buf_struct_size = sizeof(struct v4l2_m2m_buffer);
	dst_vq->timestamp_flags = V4L2_BUF_FLAG_TIMESTAMP_COPY;
	dst_vq->lock = &ctx->sc->mutex;
	dst_vq->dev = ctx->sc->dev;
	return vb2_queue_init(dst_vq);
}

/* ---- controls and files ---- */

static int sc_s_ctrl(struct v4l2_ctrl *ctrl)
{
	struct sc_ctx *ctx = container_of(ctrl->handler, struct sc_ctx, ctrls);

	if (ctrl->id == V4L2_CID_AR9311_SCALER_FILTER)
		ctx->filter = ctrl->val;
	return 0;
}

static const struct v4l2_ctrl_ops sc_ctrl_ops = { .s_ctrl = sc_s_ctrl };

static const char * const sc_filter_menu[] = { "Multi-tap", "Bilinear", NULL };

static const struct v4l2_ctrl_config sc_filter_ctrl = {
	.ops = &sc_ctrl_ops,
	.id = V4L2_CID_AR9311_SCALER_FILTER,
	.name = "Scaling Filter",
	.type = V4L2_CTRL_TYPE_MENU,
	.max = 1,
	.def = 0,
	.qmenu = sc_filter_menu,
};

static int sc_open(struct file *file)
{
	struct sc_dev *sc = video_drvdata(file);
	struct sc_ctx *ctx;
	int ret;

	ctx = kzalloc(sizeof(*ctx), GFP_KERNEL);
	if (!ctx)
		return -ENOMEM;
	ctx->sc = sc;
	ctx->src.fmt = &sc_formats[1];	/* NV12, 1920x1080 to 1280x720 */
	ctx->src.width = 1920;
	ctx->src.height = 1080;
	ctx->src.colorspace = V4L2_COLORSPACE_REC709;
	sc_fill_frame(&ctx->src, 0);
	ctx->dst = ctx->src;
	ctx->dst.width = 1280;
	ctx->dst.height = 720;
	sc_fill_frame(&ctx->dst, 0);
	ctx->crop = (struct v4l2_rect){ 0, 0, ctx->src.width, ctx->src.height };
	ctx->compose = (struct v4l2_rect){ 0, 0, ctx->dst.width, ctx->dst.height };

	v4l2_ctrl_handler_init(&ctx->ctrls, 1);
	v4l2_ctrl_new_custom(&ctx->ctrls, &sc_filter_ctrl, NULL);
	if (ctx->ctrls.error) {
		ret = ctx->ctrls.error;
		goto free_ctrls;
	}

	if (mutex_lock_interruptible(&sc->mutex)) {
		ret = -ERESTARTSYS;
		goto free_ctrls;
	}
	ctx->fh.m2m_ctx = v4l2_m2m_ctx_init(sc->m2m, ctx, sc_queue_init);
	if (IS_ERR(ctx->fh.m2m_ctx)) {
		ret = PTR_ERR(ctx->fh.m2m_ctx);
		mutex_unlock(&sc->mutex);
		goto free_ctrls;
	}
	v4l2_fh_init(&ctx->fh, video_devdata(file));
	v4l2_fh_add(&ctx->fh, file);
	ctx->fh.ctrl_handler = &ctx->ctrls;
	v4l2_ctrl_handler_setup(&ctx->ctrls);
	mutex_unlock(&sc->mutex);
	return 0;

free_ctrls:
	v4l2_ctrl_handler_free(&ctx->ctrls);
	kfree(ctx);
	return ret;
}

static int sc_release(struct file *file)
{
	struct sc_ctx *ctx = file_to_ctx(file);
	struct sc_dev *sc = ctx->sc;

	mutex_lock(&sc->mutex);
	v4l2_m2m_ctx_release(ctx->fh.m2m_ctx);
	v4l2_ctrl_handler_free(&ctx->ctrls);
	v4l2_fh_del(&ctx->fh, file);
	v4l2_fh_exit(&ctx->fh);
	kfree(ctx);
	mutex_unlock(&sc->mutex);
	return 0;
}

static const struct v4l2_file_operations sc_fops = {
	.owner = THIS_MODULE,
	.open = sc_open,
	.release = sc_release,
	.poll = v4l2_m2m_fop_poll,
	.unlocked_ioctl = video_ioctl2,
	.mmap = v4l2_m2m_fop_mmap,
};

static const struct video_device sc_videodev = {
	.name = SC_NAME,
	.vfl_dir = VFL_DIR_M2M,
	.fops = &sc_fops,
	.ioctl_ops = &sc_ioctl_ops,
	.minor = -1,
	.release = video_device_release,
	.device_caps = V4L2_CAP_VIDEO_M2M_MPLANE | V4L2_CAP_STREAMING,
};

/* ---- the device ---- */

static void __iomem *sc_map_shared(struct platform_device *pdev, const char *name)
{
	struct resource *res = platform_get_resource_byname(pdev, IORESOURCE_MEM, name);

	if (!res)
		return IOMEM_ERR_PTR(-EINVAL);
	return devm_ioremap(&pdev->dev, res->start, resource_size(res));
}

static int sc_probe(struct platform_device *pdev)
{
	struct sc_dev *sc;
	struct video_device *vfd;
	int ret;

	sc = devm_kzalloc(&pdev->dev, sizeof(*sc), GFP_KERNEL);
	if (!sc)
		return -ENOMEM;
	sc->dev = &pdev->dev;
	mutex_init(&sc->mutex);
	spin_lock_init(&sc->lock);
	INIT_DELAYED_WORK(&sc->timeout, sc_timeout);

	sc->regs = devm_platform_ioremap_resource_byname(pdev, "scaler");
	if (IS_ERR(sc->regs))
		return PTR_ERR(sc->regs);
	sc->crg = sc_map_shared(pdev, "media-crg");
	if (IS_ERR(sc->crg))
		return PTR_ERR(sc->crg);
	sc->clock = sc_map_shared(pdev, "clock");
	if (IS_ERR(sc->clock))
		return PTR_ERR(sc->clock);
	sc->irq = platform_get_irq(pdev, 0);
	if (sc->irq < 0)
		return sc->irq;

	ret = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(32));
	if (ret)
		return ret;
	sc->lut = dmam_alloc_coherent(&pdev->dev, sizeof(sc_lut), &sc->lut_dma, GFP_KERNEL);
	if (!sc->lut)
		return -ENOMEM;
	memcpy(sc->lut, sc_lut, sizeof(sc_lut));

	ret = sc_power_up(sc);
	if (ret)
		return ret;
	sc_hw_init(sc);

	ret = devm_request_irq(&pdev->dev, sc->irq, sc_irq, 0, SC_NAME, sc);
	if (ret)
		return ret;

	ret = v4l2_device_register(&pdev->dev, &sc->v4l2_dev);
	if (ret)
		return ret;
	vfd = video_device_alloc();
	if (!vfd) {
		ret = -ENOMEM;
		goto unreg_v4l2;
	}
	*vfd = sc_videodev;
	vfd->lock = &sc->mutex;
	vfd->v4l2_dev = &sc->v4l2_dev;
	video_set_drvdata(vfd, sc);
	sc->vfd = vfd;
	platform_set_drvdata(pdev, sc);

	sc->m2m = v4l2_m2m_init(&sc_m2m_ops);
	if (IS_ERR(sc->m2m)) {
		ret = PTR_ERR(sc->m2m);
		goto rel_vdev;
	}
	ret = video_register_device(vfd, VFL_TYPE_VIDEO, -1);
	if (ret)
		goto rel_m2m;
	dev_info(&pdev->dev, "registered as /dev/%s\n", video_device_node_name(vfd));
	return 0;

rel_m2m:
	v4l2_m2m_release(sc->m2m);
rel_vdev:
	video_device_release(vfd);
unreg_v4l2:
	v4l2_device_unregister(&sc->v4l2_dev);
	return ret;
}

static void sc_remove(struct platform_device *pdev)
{
	struct sc_dev *sc = platform_get_drvdata(pdev);

	/* Nothing runs once the node is gone: the interrupt and the timer
	 * stopped before the queues they finish into are released. */
	video_unregister_device(sc->vfd);
	sc_write(sc, SC_IRQ_EN, 0);
	cancel_delayed_work_sync(&sc->timeout);
	v4l2_m2m_release(sc->m2m);
	v4l2_device_unregister(&sc->v4l2_dev);
}

static const struct of_device_id sc_match[] = {
	{ .compatible = "artosyn,ar9311-scaler" },
	{ }
};
MODULE_DEVICE_TABLE(of, sc_match);

static struct platform_driver sc_driver = {
	.probe = sc_probe,
	.remove = sc_remove,
	.driver = {
		.name = SC_NAME,
		.of_match_table = sc_match,
	},
};
module_platform_driver(sc_driver);

MODULE_DESCRIPTION("AR9311 scaler (V4L2 memory-to-memory)");
MODULE_LICENSE("GPL");
