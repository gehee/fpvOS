// SPDX-License-Identifier: GPL-2.0-only
/* OmniVision OS04J10 RAW10: 2560x1440 at 60 fps, its linear mode. One of the
 * Draco A2 Pro Air's camera modules, at 0x3c behind the same device tree node
 * as the SC231AI (0x30) and NT99235 (0x1a), reached through a second i2c
 * client as nt99235.c does. The register table is the vendor
 * library's linear-mode bring-up (os04j10-mode.h). The exposure control is
 * the vendor AE's own registers: page 1's high and low byte, then the
 * 0xfe = 2 that commits them on a frame boundary; its range is the
 * library's, a floor of two and eight short of the longest frame the camera
 * lock can ask for. Gain's registers are recovered the same way (0x24, and
 * the 0x1f/0x20 and 0x14/0x15 pairs); the gain controls now write them in
 * the formats the bring-up table's own values anchor, the set selectable at
 * runtime through the gain_mode mask.
 * Controller-independent sensor driver; board wiring belongs in firmware.
 */
#include <linux/clk.h>
#include <linux/debugfs.h>
#include <linux/delay.h>
#include <linux/fs.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/module.h>
#include <linux/pm_runtime.h>
#include <linux/uaccess.h>
#include <media/v4l2-async.h>
#include <media/v4l2-ctrls.h>
#include <media/v4l2-fwnode.h>
#include <media/v4l2-subdev.h>
#include "os04j10-gain.h"
#include "os04j10-mode.h"

#define OS04J10_ADDR		0x3c
#define OS04J10_CODE		MEDIA_BUS_FMT_SBGGR10_1X10
#define OS04J10_WIDTH		2560
#define OS04J10_HEIGHT		1440
#define OS04J10_FPS		60
#define OS04J10_MCLK		24000000
/* 2560x1440x60 pixels at 10 bits each on two lanes: 1.1 Gbit/s per lane, the
 * D-PHY's clock half of that. The receiver takes its range from this.
 */
#define OS04J10_PIXEL_RATE	221184000
#define OS04J10_LINK_FREQ	552960000
/* Lines of frame length the camera lock may add to stretch a frame. */
#define OS04J10_MAX_VBLANK	64
/* Stream-on and the frame length, both page 0. */
#define OS04J10_REG_STREAM	0x34
#define OS04J10_REG_VTS_HI	0x32
#define OS04J10_REG_VTS_LO	0x33
/* The page select, the exposure pair and the commit, all of them addressed
 * on page 1: the vendor library's AE writes the exposure's high and low
 * byte there and then 0xfe = 2, which is what lands them on a frame
 * boundary. The register space is paged, so every write names its page.
 */
#define OS04J10_REG_PAGE	0xfd
#define OS04J10_REG_EXPO_HI	0x0e
#define OS04J10_REG_EXPO_LO	0x0f
#define OS04J10_REG_COMMIT	0xfe
/* The gain set the vendor's AE commits with the exposure, all of it on page
 * 1: the 0x14/0x15 pair, the 0x1f/0x20 pair (Q6 — the bring-up table's own
 * 0x0040 is 1x) and the single 0x24 (Q4 — the table's own 0x10 is 1x). The
 * bench settled which of them the controls write: the 0x14/0x15 pair as Q8
 * broke the frame timing (the view's interrupts fell to about 3 Hz — 0x15 is
 * not a plain Q8 low byte, its init value being 0x08), while the 0x1f/0x20
 * pair and 0x24 run clean at 60 fps with the AE converging and the AWB
 * finding its zones, and are the default. gain_mode stays writable so the
 * next actuation or stream start picks any other combination up.
 */
#define OS04J10_REG_GAIN_MAIN_HI	0x14
#define OS04J10_REG_GAIN_MAIN_LO	0x15
#define OS04J10_REG_GAIN_SEC_HI		0x1f
#define OS04J10_REG_GAIN_SEC_LO		0x20
#define OS04J10_REG_GAIN_DIG		0x24
#define OS04J10_GAIN_MAIN		1
#define OS04J10_GAIN_SEC		2
#define OS04J10_GAIN_DIG		4
static unsigned int gain_mode = OS04J10_GAIN_SEC | OS04J10_GAIN_DIG;
module_param(gain_mode, uint, 0644);
/* The exposure, in lines: the library's own floor (its clamp is two) and
 * the bring-up table's initial value; the ceiling keeps the eight lines the
 * library holds below the longest frame the camera lock can ask for.
 */
#define OS04J10_EXPOSURE_MIN	2
#define OS04J10_EXPOSURE_INIT	1466
#define OS04J10_EXPOSURE_MARGIN	8

static const s64 os04j10_link_frequencies[] = { OS04J10_LINK_FREQ };

struct os04j10 {
	struct v4l2_subdev sd;
	struct media_pad pad;
	struct v4l2_ctrl_handler controls;
	struct v4l2_ctrl *link_freq, *pixel_rate;
	struct v4l2_ctrl *hblank, *vblank;
	struct v4l2_ctrl *exposure;
	/* fpvOS: the sensor's own address when the device tree node is shared
	 * with another sensor at another address.
	 */
	struct i2c_client *io;
	struct mutex lock;
	struct clk *mclk;
	struct gpio_desc *reset;
	struct gpio_desc *powerdown;
	struct dentry *debugfs;
	bool streaming;
};

static struct os04j10 *to_os04j10(struct v4l2_subdev *sd)
{
	return container_of(sd, struct os04j10, sd);
}

static struct i2c_client *os04j10_client(struct os04j10 *sensor)
{
	return sensor->io ? sensor->io : v4l2_get_subdevdata(&sensor->sd);
}

/* The sensor's register space is 8-bit: a write is the register then the
 * value, a read the register then one byte back.
 */
static int os04j10_write(struct os04j10 *sensor, u8 address, u8 value)
{
	struct i2c_client *client = os04j10_client(sensor);
	u8 bytes[] = { address, value };
	int ret = i2c_master_send(client, bytes, sizeof(bytes));

	return ret == sizeof(bytes) ? 0 : ret < 0 ? ret : -EIO;
}

static int os04j10_read(struct os04j10 *sensor, u8 address)
{
	struct i2c_client *client = os04j10_client(sensor);
	u8 reg = address, value;
	struct i2c_msg messages[] = {
		{ .addr = client->addr, .len = 1, .buf = &reg },
		{ .addr = client->addr, .flags = I2C_M_RD, .len = 1, .buf = &value },
	};
	int ret = i2c_transfer(client->adapter, messages, ARRAY_SIZE(messages));

	return ret == ARRAY_SIZE(messages) ? value : ret < 0 ? ret : -EIO;
}

static int os04j10_resume(struct device *dev)
{
	struct os04j10 *sensor = to_os04j10(dev_get_drvdata(dev));
	int ret;

	gpiod_set_value_cansleep(sensor->reset, 1);
	gpiod_set_value_cansleep(sensor->powerdown, 0);
	ret = clk_prepare_enable(sensor->mclk);
	if (ret) {
		gpiod_set_value_cansleep(sensor->powerdown, 1);
		return ret;
	}
	gpiod_set_value_cansleep(sensor->reset, 0);
	usleep_range(10000, 11000);
	return 0;
}

static int os04j10_suspend(struct device *dev)
{
	struct os04j10 *sensor = to_os04j10(dev_get_drvdata(dev));

	gpiod_set_value_cansleep(sensor->reset, 1);
	clk_disable_unprepare(sensor->mclk);
	gpiod_set_value_cansleep(sensor->powerdown, 1);
	return 0;
}

/*
 * Bring-up poke: raw sensor register access, for hunting the gain map.
 * Write hex "reg val" pairs separated by whitespace, in order — "fd 01"
 * selects page 1, "fe 02" commits. A lone "reg" sets the readback target;
 * reading the file returns that register's current value, so writes can be
 * confirmed and the AE's exposure and gain registers inspected live.
 * Runtime PM is held across every access: the sensor's MCLK only runs
 * while it is resumed.
 */
static u8 os04j10_poke_reg;

static ssize_t os04j10_poke_write(struct file *file, const char __user *ubuf,
				  size_t len, loff_t *ppos)
{
	struct os04j10 *sensor = file->private_data;
	char buf[128], *save = buf, *tok;
	bool have_reg = false;
	unsigned int reg = 0;
	ssize_t done = 0;
	int ret;

	if (len >= sizeof(buf))
		len = sizeof(buf) - 1;
	if (copy_from_user(buf, ubuf, len))
		return -EFAULT;
	buf[len] = 0;

	ret = pm_runtime_resume_and_get(sensor->sd.dev);
	if (ret < 0)
		return ret;

	for (tok = strsep(&save, " \t\n\r"); tok;
	     tok = strsep(&save, " \t\n\r")) {
		unsigned int val;

		if (!*tok)
			continue;
		if (!have_reg) {
			ret = kstrtouint(tok, 16, &reg);
			if (ret)
				goto out;
			have_reg = true;
			continue;
		}
		ret = kstrtouint(tok, 16, &val);
		if (ret)
			goto out;
		os04j10_poke_reg = (u8)reg;
		ret = os04j10_write(sensor, reg, val);
		have_reg = false;
		done = len;
		if (ret)
			goto out;
	}
	if (have_reg) {
		/* A lone register name is the readback target. */
		os04j10_poke_reg = (u8)reg;
		ret = 0;
	}
out:
	pm_runtime_put(sensor->sd.dev);
	if (ret < 0 && !done)
		return ret;
	if (*ppos < done)
		*ppos = done;
	return done;
}

static ssize_t os04j10_poke_read(struct file *file, char __user *ubuf,
				 size_t len, loff_t *ppos)
{
	struct os04j10 *sensor = file->private_data;
	char out[8];
	int n, ret, value;

	if (*ppos)
		return 0;
	if (len < sizeof(out))
		return -EINVAL;

	ret = pm_runtime_resume_and_get(sensor->sd.dev);
	if (ret < 0)
		return ret;
	value = os04j10_read(sensor, os04j10_poke_reg);
	pm_runtime_put(sensor->sd.dev);
	if (value >= 0)
		n = scnprintf(out, sizeof(out), "%02x\n", value);
	else
		n = scnprintf(out, sizeof(out), "%d\n", value);
	if (copy_to_user(ubuf, out, n))
		return -EFAULT;
	*ppos = n;
	return n;
}

static const struct file_operations os04j10_poke_fops = {
	.owner = THIS_MODULE,
	.open = simple_open,
	.read = os04j10_poke_read,
	.write = os04j10_poke_write,
};

static int os04j10_set_control(struct v4l2_ctrl *ctrl)
{
	struct os04j10 *sensor = container_of(ctrl->handler, struct os04j10, controls);
	struct device *dev = sensor->sd.dev;
	unsigned int vts, expo, q;
	int ret;

	/*
	 * The gain, as the vendor's AE writes it: the analogue control's index
	 * into the Q10 ladder becomes the page-1 gain registers in their own
	 * formats — the 0x14/0x15 pair as Q8 and the 0x1f/0x20 pair as Q6 —
	 * and the digital control's index the single 0x24 as Q4. Nothing used
	 * to write them, so the sensor sat at its power-on gain and the bench
	 * image stayed dark. The commit after them is the exposure's, landing
	 * the new gain on a frame boundary the way the vendor's AE does.
	 */
	if (ctrl->id == V4L2_CID_ANALOGUE_GAIN ||
	    ctrl->id == V4L2_CID_DIGITAL_GAIN) {
		if (!gain_mode)
			return 0;
		ret = pm_runtime_get_if_in_use(dev);
		if (ret <= 0)
			return ret;
		ret = os04j10_write(sensor, OS04J10_REG_PAGE, 1);
		if (ctrl->id == V4L2_CID_ANALOGUE_GAIN) {
			if (!ret && (gain_mode & OS04J10_GAIN_MAIN)) {
				q = os04j10_gain_q10(ctrl->val, true) >> 2;
				if (!ret)
					ret = os04j10_write(sensor, OS04J10_REG_GAIN_MAIN_HI, q >> 8);
				if (!ret)
					ret = os04j10_write(sensor, OS04J10_REG_GAIN_MAIN_LO, q & 0xff);
			}
			if (!ret && (gain_mode & OS04J10_GAIN_SEC)) {
				q = os04j10_gain_q10(ctrl->val, true) >> 4;
				if (!ret)
					ret = os04j10_write(sensor, OS04J10_REG_GAIN_SEC_HI, q >> 8);
				if (!ret)
					ret = os04j10_write(sensor, OS04J10_REG_GAIN_SEC_LO, q & 0xff);
			}
		} else if (gain_mode & OS04J10_GAIN_DIG) {
			q = os04j10_gain_q10(ctrl->val, false) >> 6;
			ret = os04j10_write(sensor, OS04J10_REG_GAIN_DIG, min(q, 0xffu));
		}
		if (!ret)
			ret = os04j10_write(sensor, OS04J10_REG_COMMIT, 2);
		pm_runtime_put(dev);
		return ret;
	}
	if (ctrl->id != V4L2_CID_VBLANK && ctrl->id != V4L2_CID_EXPOSURE)
		return -EINVAL;
	ret = pm_runtime_get_if_in_use(dev);
	if (ret <= 0)
		return ret;
	/* The frame length, moved while streaming so the camera lock can hold
	 * the sensor near the ground's screen rate. Page 0: the bring-up ends
	 * on another page, so the write names it. The commit after it is the
	 * exposure's, and lands the new length on a frame boundary.
	 */
	if (ctrl->id == V4L2_CID_VBLANK) {
		vts = OS04J10_HEIGHT + ctrl->val;
		ret = os04j10_write(sensor, OS04J10_REG_PAGE, 0);
		if (!ret)
			ret = os04j10_write(sensor, OS04J10_REG_VTS_HI, vts >> 8);
		if (!ret)
			ret = os04j10_write(sensor, OS04J10_REG_VTS_LO, vts & 0xff);
		if (!ret)
			ret = os04j10_write(sensor, OS04J10_REG_COMMIT, 2);
		pm_runtime_put(dev);
		return ret;
	}
	/* The exposure, in lines like the sc231ai's: page 1's high and low
	 * byte, then the commit that lands them on a frame boundary, the way
	 * the vendor library's AE does after every update. Clamped to its own
	 * floor and to the margin below the longest frame.
	 */
	expo = min((unsigned int)ctrl->val,
		   (unsigned int)OS04J10_HEIGHT + OS04J10_MAX_VBLANK -
		   OS04J10_EXPOSURE_MARGIN);
	expo = max(expo, (unsigned int)OS04J10_EXPOSURE_MIN);
	ret = os04j10_write(sensor, OS04J10_REG_PAGE, 1);
	if (!ret)
		ret = os04j10_write(sensor, OS04J10_REG_EXPO_HI, expo >> 8);
	if (!ret)
		ret = os04j10_write(sensor, OS04J10_REG_EXPO_LO, expo & 0xff);
	if (!ret)
		ret = os04j10_write(sensor, OS04J10_REG_COMMIT, 2);
	pm_runtime_put(dev);
	return ret;
}

static const struct v4l2_ctrl_ops os04j10_control_ops = {
	.s_ctrl = os04j10_set_control,
};

static int os04j10_stream(struct v4l2_subdev *sd, int enable)
{
	struct os04j10 *sensor = to_os04j10(sd);
	unsigned int i;
	int ret = 0;

	mutex_lock(&sensor->lock);
	if (sensor->streaming == !!enable)
		goto unlock;
	if (!enable) {
		ret = os04j10_write(sensor, OS04J10_REG_STREAM, 0);
		sensor->streaming = false;
		/* Synchronous suspend also asserts reset if standby failed. */
		pm_runtime_put_sync(sd->dev);
		goto unlock;
	}
	ret = pm_runtime_resume_and_get(sd->dev);
	if (ret < 0)
		goto unlock;
	/* The whole bring-up, page switches and stream-on tail included: the
	 * vendor library writes it the same way at every start.
	 */
	for (i = 0; i < ARRAY_SIZE(os04j10_1440p60); i++) {
		ret = os04j10_write(sensor, os04j10_1440p60[i].address,
				    os04j10_1440p60[i].value);
		if (ret)
			goto power_off;
	}
	ret = __v4l2_ctrl_handler_setup(&sensor->controls);
	if (ret)
		goto power_off;
	sensor->streaming = true;
	goto unlock;
power_off:
	os04j10_write(sensor, OS04J10_REG_STREAM, 0);
	pm_runtime_put_sync(sd->dev);
unlock:
	mutex_unlock(&sensor->lock);
	return ret;
}static void os04j10_format(struct v4l2_mbus_framefmt *fmt)
{
	*fmt = (struct v4l2_mbus_framefmt) {
		.width = OS04J10_WIDTH, .height = OS04J10_HEIGHT,
		.code = OS04J10_CODE, .field = V4L2_FIELD_NONE,
		.colorspace = V4L2_COLORSPACE_RAW,
		.quantization = V4L2_QUANTIZATION_FULL_RANGE,
		.xfer_func = V4L2_XFER_FUNC_NONE,
	};
}

static int os04j10_init_state(struct v4l2_subdev *sd,
			      struct v4l2_subdev_state *state)
{
	os04j10_format(v4l2_subdev_state_get_format(state, 0));
	return 0;
}

static int os04j10_set_format(struct v4l2_subdev *sd,
			      struct v4l2_subdev_state *state,
			      struct v4l2_subdev_format *fmt)
{
	struct os04j10 *sensor = to_os04j10(sd);

	if (fmt->pad)
		return -EINVAL;
	if (fmt->which == V4L2_SUBDEV_FORMAT_ACTIVE && sensor->streaming)
		return -EBUSY;
	os04j10_format(&fmt->format);
	*v4l2_subdev_state_get_format(state, 0) = fmt->format;
	return 0;
}

static int os04j10_enum_code(struct v4l2_subdev *sd,
			    struct v4l2_subdev_state *state,
			    struct v4l2_subdev_mbus_code_enum *code)
{
	if (code->pad || code->index)
		return -EINVAL;
	code->code = OS04J10_CODE;
	return 0;
}

static int os04j10_enum_size(struct v4l2_subdev *sd,
			    struct v4l2_subdev_state *state,
			    struct v4l2_subdev_frame_size_enum *size)
{
	if (size->pad || size->index || size->code != OS04J10_CODE)
		return -EINVAL;
	size->min_width = size->max_width = OS04J10_WIDTH;
	size->min_height = size->max_height = OS04J10_HEIGHT;
	return 0;
}

static int os04j10_get_interval(struct v4l2_subdev *sd,
			       struct v4l2_subdev_state *state,
			       struct v4l2_subdev_frame_interval *interval)
{
	if (interval->pad || interval->stream)
		return -EINVAL;
	interval->interval = (struct v4l2_fract) { 1, OS04J10_FPS };
	return 0;
}

static int os04j10_set_interval(struct v4l2_subdev *sd,
			       struct v4l2_subdev_state *state,
			       struct v4l2_subdev_frame_interval *interval)
{
	if (interval->pad || interval->stream)
		return -EINVAL;
	/* One rate; the camera lock stretches the frame instead. */
	interval->interval = (struct v4l2_fract) { 1, OS04J10_FPS };
	return 0;
}

static int os04j10_enum_interval(struct v4l2_subdev *sd,
				 struct v4l2_subdev_state *state,
				 struct v4l2_subdev_frame_interval_enum *interval)
{
	if (interval->pad || interval->stream || interval->code != OS04J10_CODE)
		return -EINVAL;
	if (interval->index)
		return -EINVAL;
	interval->interval = (struct v4l2_fract) { 1, OS04J10_FPS };
	return 0;
}

static const struct v4l2_subdev_pad_ops os04j10_pad_ops = {
	.enum_mbus_code = os04j10_enum_code,
	.enum_frame_size = os04j10_enum_size,
	.enum_frame_interval = os04j10_enum_interval,
	.get_frame_interval = os04j10_get_interval,
	.set_frame_interval = os04j10_set_interval,
	.get_fmt = v4l2_subdev_get_fmt,
	.set_fmt = os04j10_set_format,
};
static const struct v4l2_subdev_video_ops os04j10_video_ops = {
	.s_stream = os04j10_stream,
};
static const struct v4l2_subdev_ops os04j10_ops = {
	.pad = &os04j10_pad_ops,
	.video = &os04j10_video_ops,
};
static const struct v4l2_subdev_internal_ops os04j10_internal_ops = {
	.init_state = os04j10_init_state,
};

/* Two lanes, the data on lanes 1 and 2 as the board wires them. The device
 * tree's link-frequency list should carry this sensor's rate; a tree that does
 * not is a warning, not a failure, because the receiver takes its D-PHY range
 * from the control below either way.
 */
static int os04j10_endpoint(struct device *dev)
{
	struct v4l2_fwnode_endpoint ep = { .bus_type = V4L2_MBUS_CSI2_DPHY };
	struct fwnode_handle *node;
	bool listed = false;
	unsigned int i;
	int ret;

	node = fwnode_graph_get_next_endpoint(dev_fwnode(dev), NULL);
	if (!node)
		return -EINVAL;
	ret = v4l2_fwnode_endpoint_alloc_parse(node, &ep);
	fwnode_handle_put(node);
	if (ret)
		return ret;
	ret = -EINVAL;
	if (ep.bus.mipi_csi2.clock_lane != 0 ||
	    ep.bus.mipi_csi2.num_data_lanes != 2 ||
	    ep.bus.mipi_csi2.data_lanes[0] != 1 ||
	    ep.bus.mipi_csi2.data_lanes[1] != 2)
		goto free;
	ret = 0;
	for (i = 0; i < ep.nr_of_link_frequencies; i++)
		if (ep.link_frequencies[i] == OS04J10_LINK_FREQ)
			listed = true;
	if (!listed)
		dev_warn(dev, "device tree does not list the %d MHz link\n",
			 (int)(OS04J10_LINK_FREQ / 1000000));
free:
	v4l2_fwnode_endpoint_free(&ep);
	return ret;
}static int os04j10_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct os04j10 *sensor;
	int ret;

	if (!i2c_check_functionality(client->adapter, I2C_FUNC_I2C))
		return -EOPNOTSUPP;
	ret = os04j10_endpoint(dev);
	if (ret)
		return dev_err_probe(dev, ret, "requires 2 lanes\n");
	sensor = devm_kzalloc(dev, sizeof(*sensor), GFP_KERNEL);
	if (!sensor)
		return -ENOMEM;
	mutex_init(&sensor->lock);
	v4l2_i2c_subdev_init(&sensor->sd, client, &os04j10_ops);
	sensor->sd.internal_ops = &os04j10_internal_ops;
	sensor->sd.state_lock = &sensor->lock;
	sensor->sd.flags |= V4L2_SUBDEV_FL_HAS_DEVNODE;
	sensor->sd.entity.function = MEDIA_ENT_F_CAM_SENSOR;
	sensor->pad.flags = MEDIA_PAD_FL_SOURCE;
	/* fpvOS: a node shared with a sensor at another address. */
	if (client->addr != OS04J10_ADDR) {
		sensor->io = devm_i2c_new_dummy_device(dev, client->adapter,
							OS04J10_ADDR);
		if (IS_ERR(sensor->io))
			return dev_err_probe(dev, PTR_ERR(sensor->io),
					     "no i2c client at 0x%02x\n",
					     OS04J10_ADDR);
		dev_info(dev, "sensor addressed at 0x%02x\n", OS04J10_ADDR);
	}
	sensor->mclk = devm_clk_get(dev, "xclk");
	if (IS_ERR(sensor->mclk))
		return dev_err_probe(dev, PTR_ERR(sensor->mclk), "missing xclk\n");
	if (clk_get_rate(sensor->mclk) != OS04J10_MCLK)
		return dev_err_probe(dev, -EINVAL, "requires 24 MHz xclk\n");
	sensor->reset = devm_gpiod_get(dev, "reset", GPIOD_OUT_HIGH);
	if (IS_ERR(sensor->reset))
		return dev_err_probe(dev, PTR_ERR(sensor->reset), "missing reset\n");
	sensor->powerdown = devm_gpiod_get_optional(dev, "powerdown", GPIOD_OUT_HIGH);
	if (IS_ERR(sensor->powerdown))
		return dev_err_probe(dev, PTR_ERR(sensor->powerdown), "powerdown GPIO\n");
	ret = os04j10_resume(dev);
	if (ret)
		return ret;
	/* The vendor's presence check is a transfer that succeeds; its chip-id
	 * register is not identified yet, so log what comes back and accept any
	 * value for now.
	 */
	ret = os04j10_read(sensor, 0x00);
	dev_info(dev, "sensor answered at 0x%02x, reg 0x00 = %d\n",
		 OS04J10_ADDR, ret);
	if (ret < 0) {
		os04j10_suspend(dev);
		return ret;
	}
	os04j10_suspend(dev);

	v4l2_ctrl_handler_init(&sensor->controls, 5);
	sensor->controls.lock = &sensor->lock;
	sensor->link_freq = v4l2_ctrl_new_int_menu(&sensor->controls, NULL,
		V4L2_CID_LINK_FREQ, 0, 0, os04j10_link_frequencies);
	if (sensor->link_freq)
		sensor->link_freq->flags |= V4L2_CTRL_FLAG_READ_ONLY;
	sensor->pixel_rate = v4l2_ctrl_new_std(&sensor->controls, NULL,
		V4L2_CID_PIXEL_RATE, OS04J10_PIXEL_RATE, OS04J10_PIXEL_RATE,
		1, OS04J10_PIXEL_RATE);
	if (sensor->pixel_rate)
		sensor->pixel_rate->flags |= V4L2_CTRL_FLAG_READ_ONLY;
	sensor->hblank = v4l2_ctrl_new_std(&sensor->controls, NULL,
					   V4L2_CID_HBLANK, 0, 0, 1, 0);
	if (sensor->hblank)
		sensor->hblank->flags |= V4L2_CTRL_FLAG_READ_ONLY;
	/* Writable while streaming (the camera lock), a range about the mode's
	 * own frame length.
	 */
	sensor->vblank = v4l2_ctrl_new_std(&sensor->controls, &os04j10_control_ops,
					   V4L2_CID_VBLANK, 0, OS04J10_MAX_VBLANK,
					   1, 0);
	/* Writable while streaming: the AE writes it. The initial value is the
	 * bring-up table's own, so restoring the controls after the table lands
	 * the sensor where the table left it, and kestrel's frame timing reads
	 * it as lines.
	 */
	sensor->exposure = v4l2_ctrl_new_std(&sensor->controls, &os04j10_control_ops,
					     V4L2_CID_EXPOSURE, OS04J10_EXPOSURE_MIN,
					     OS04J10_HEIGHT + OS04J10_MAX_VBLANK -
					     OS04J10_EXPOSURE_MARGIN, 1,
					     OS04J10_EXPOSURE_INIT);
	/*
	 * The AE's gain indices, in the Q10 ladder space ml-aed uses; the
	 * ranges match sc231ai's so its indices always fit. s_ctrl converts
	 * each to the sensor's own gain registers, per gain_mode.
	 */
	v4l2_ctrl_new_std(&sensor->controls, &os04j10_control_ops,
			  V4L2_CID_ANALOGUE_GAIN, 0, 219, 1, 0);
	v4l2_ctrl_new_std(&sensor->controls, &os04j10_control_ops,
			  V4L2_CID_DIGITAL_GAIN, 0, 127, 1, 0);
	ret = sensor->controls.error;
	if (ret)
		goto controls;
	sensor->sd.ctrl_handler = &sensor->controls;
	ret = media_entity_pads_init(&sensor->sd.entity, 1, &sensor->pad);
	if (ret)
		goto controls;
	ret = v4l2_subdev_init_finalize(&sensor->sd);
	if (ret)
		goto entity;
	pm_runtime_set_suspended(dev);
	pm_runtime_enable(dev);
	ret = v4l2_async_register_subdev_sensor(&sensor->sd);
	if (!ret) {
		/* Removed with the driver: a node left behind outlives the
		 * module's text and its next access runs into freed memory.
		 */
		sensor->debugfs = debugfs_create_file("os04j10-poke", 0644,
						      NULL, sensor,
						      &os04j10_poke_fops);
		return 0;
	}
	pm_runtime_disable(dev);
	v4l2_subdev_cleanup(&sensor->sd);
entity:
	media_entity_cleanup(&sensor->sd.entity);
controls:
	v4l2_ctrl_handler_free(&sensor->controls);
	return ret;
}

static void os04j10_remove(struct i2c_client *client)
{
	struct v4l2_subdev *sd = i2c_get_clientdata(client);
	struct os04j10 *sensor = to_os04j10(sd);

	debugfs_remove(sensor->debugfs);
	v4l2_async_unregister_subdev(sd);
	pm_runtime_disable(&client->dev);
	if (!pm_runtime_status_suspended(&client->dev))
		os04j10_suspend(&client->dev);
	pm_runtime_set_suspended(&client->dev);
	v4l2_subdev_cleanup(sd);
	media_entity_cleanup(&sd->entity);
	v4l2_ctrl_handler_free(&sensor->controls);
	mutex_destroy(&sensor->lock);
}

static const struct dev_pm_ops os04j10_pm_ops = {
	SET_RUNTIME_PM_OPS(os04j10_suspend, os04j10_resume, NULL)
};
static const struct of_device_id os04j10_of_match[] = {
	{ .compatible = "omnivision,os04j10" },
	{ }
};
MODULE_DEVICE_TABLE(of, os04j10_of_match);
static struct i2c_driver os04j10_driver = {
	.driver = {
		.name = "os04j10",
		.of_match_table = os04j10_of_match,
		.pm = &os04j10_pm_ops,
	},
	.probe = os04j10_probe,
	.remove = os04j10_remove,
};
module_i2c_driver(os04j10_driver);
MODULE_DESCRIPTION("OmniVision OS04J10 RAW10 sensor, 1440p60 linear");
MODULE_LICENSE("GPL");