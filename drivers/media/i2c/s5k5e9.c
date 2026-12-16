// SPDX-License-Identifier: GPL-2.0
/*
 * Driver for Samsung S5K5E9 5MP CMOS image sensor.
 *
 * Copyright (C) 2026 omnipha
 */

#include <linux/clk.h>
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/module.h>
#include <linux/pm_runtime.h>
#include <linux/regulator/consumer.h>
#include <linux/units.h>
#include <media/v4l2-cci.h>
#include <media/v4l2-ctrls.h>
#include <media/v4l2-device.h>
#include <media/v4l2-fwnode.h>

#define S5K5E9_MCLK_FREQ_19_2MHZ	19200000UL
#define S5K5E9_DATA_LANES		2
#define S5K5E9_LINK_FREQ_436_8MHZ	436800000ULL
#define S5K5E9_PIXEL_RATE		174720000ULL

#define S5K5E9_REG_CHIP_ID		CCI_REG16(0x0000)
#define S5K5E9_CHIP_ID			0x559b

#define S5K5E9_REG_MODE_SELECT		CCI_REG8(0x0100)
#define S5K5E9_MODE_STANDBY		0x00
#define S5K5E9_MODE_STREAMING		BIT(0)

#define S5K5E9_REG_ORIENTATION		CCI_REG8(0x0101)
#define S5K5E9_HFLIP			BIT(0)
#define S5K5E9_VFLIP			BIT(1)

#define S5K5E9_REG_EXPOSURE		CCI_REG16(0x0202)
#define S5K5E9_EXPOSURE_MIN		2
#define S5K5E9_EXPOSURE_STEP		1
#define S5K5E9_EXPOSURE_MARGIN		5

#define S5K5E9_REG_AGAIN		CCI_REG16(0x0204)
#define S5K5E9_AGAIN_MIN		1
#define S5K5E9_AGAIN_MAX		16
#define S5K5E9_AGAIN_STEP		1
#define S5K5E9_AGAIN_DEFAULT		1
#define S5K5E9_AGAIN_SHIFT		5

#define S5K5E9_REG_VTS			CCI_REG16(0x0340)
#define S5K5E9_VTS_MAX			0xffff

#define S5K5E9_REG_HTS			CCI_REG16(0x0342)
#define S5K5E9_REG_TEST_PATTERN		CCI_REG16(0x0600)

#define S5K5E9_NATIVE_WIDTH		2608
#define S5K5E9_NATIVE_HEIGHT		1960

#define S5K5E9_ACTIVE_LEFT		8
#define S5K5E9_ACTIVE_TOP		8
#define S5K5E9_ACTIVE_WIDTH		2592
#define S5K5E9_ACTIVE_HEIGHT		1944

#define S5K5E9_DEFAULT_WIDTH		2592
#define S5K5E9_DEFAULT_HEIGHT		1944

#define to_s5k5e9(_sd)			container_of_const(_sd, struct s5k5e9, sd)

static const s64 s5k5e9_link_freq_menu[] = {
	S5K5E9_LINK_FREQ_436_8MHZ,
};

static const u32 s5k5e9_mbus_formats[] = {
	MEDIA_BUS_FMT_SGRBG10_1X10,
	MEDIA_BUS_FMT_SRGGB10_1X10,
	MEDIA_BUS_FMT_SBGGR10_1X10,
	MEDIA_BUS_FMT_SGBRG10_1X10,
};

struct s5k5e9_reg_list {
	const struct cci_reg_sequence *regs;
	unsigned int num_regs;
};

struct s5k5e9_mode {
	u32 width;
	u32 height;
	u32 hts;
	u32 vts;
	u32 exposure;
	unsigned int link_freq_index;
	struct v4l2_rect crop;
	const struct s5k5e9_reg_list reg_list;
};

static const char * const s5k5e9_test_pattern_menu[] = {
	"Disabled",
	"Solid colour",
	"Colour bars",
	"Fade to grey colour bars",
	"PN9",
};

/* Order matches Samsung S5K5E9 power-up sequence: AVDD -> DOVDD -> DVDD. */
static const char * const s5k5e9_supply_names[] = {
	"avdd",
	"dovdd",
	"dvdd",
};

struct s5k5e9 {
	struct device *dev;
	struct regmap *regmap;
	struct clk *mclk;
	struct gpio_desc *reset_gpio;
	struct regulator_bulk_data supplies[ARRAY_SIZE(s5k5e9_supply_names)];

	struct v4l2_subdev sd;
	struct media_pad pad;

	struct v4l2_ctrl_handler ctrl_handler;
	struct v4l2_ctrl *link_freq;
	struct v4l2_ctrl *pixel_rate;
	struct v4l2_ctrl *hblank;
	struct v4l2_ctrl *vblank;
	struct v4l2_ctrl *exposure;
	struct v4l2_ctrl *hflip;
	struct v4l2_ctrl *vflip;

	unsigned long link_freq_bitmap;
};

static const struct cci_reg_sequence s5k5e9_init_regs[] = {
	{ CCI_REG8(0x0100), 0x00 },
	{ CCI_REG8(0x0a02), 0x3f },
	{ CCI_REG8(0x3b45), 0x01 },
	{ CCI_REG8(0x3290), 0x10 },
	{ CCI_REG8(0x0b05), 0x01 },
	{ CCI_REG8(0x3069), 0x87 },
	{ CCI_REG8(0x3074), 0x06 },
	{ CCI_REG8(0x3075), 0x2f },
	{ CCI_REG8(0x301f), 0x20 },
	{ CCI_REG8(0x306b), 0x9a },
	{ CCI_REG8(0x3091), 0x1b },
	{ CCI_REG8(0x306e), 0x71 },
	{ CCI_REG8(0x306f), 0x28 },
	{ CCI_REG8(0x306d), 0x08 },
	{ CCI_REG8(0x3084), 0x16 },
	{ CCI_REG8(0x3070), 0x0f },
	{ CCI_REG8(0x306a), 0x79 },
	{ CCI_REG8(0x30b0), 0xff },
	{ CCI_REG8(0x30c2), 0x05 },
	{ CCI_REG8(0x30c4), 0x06 },
	{ CCI_REG8(0x3012), 0x4e },
	{ CCI_REG8(0x3080), 0x08 },
	{ CCI_REG8(0x3083), 0x14 },
	{ CCI_REG8(0x3200), 0x01 },
	{ CCI_REG8(0x3081), 0x07 },
	{ CCI_REG8(0x307b), 0x85 },
	{ CCI_REG8(0x307a), 0x0a },
	{ CCI_REG8(0x3079), 0x0a },
	{ CCI_REG8(0x308a), 0x20 },
	{ CCI_REG8(0x308b), 0x08 },
	{ CCI_REG8(0x308c), 0x0b },
	{ CCI_REG8(0x392f), 0x01 },
	{ CCI_REG8(0x3930), 0x00 },
	{ CCI_REG8(0x3924), 0x7f },
	{ CCI_REG8(0x3925), 0xfd },
	{ CCI_REG8(0x3c08), 0xff },
	{ CCI_REG8(0x3c09), 0xff },
	{ CCI_REG8(0x3c31), 0xff },
	{ CCI_REG8(0x3c32), 0xff },
};

/*
 * 19.2 MHz EXTCLK PLL configuration targeting 873.6 Mbps/lane (436.8 MHz DDR):
 *   VT PLL: 19.2 MHz / 4 * 118 = 566.4 MHz (vt_pix_clk_div = 6)
 *   OP PLL: 19.2 MHz / 4 * 182 = 873.6 MHz
 */
static const struct cci_reg_sequence s5k5e9_pll_19_2mhz_regs[] = {
	{ CCI_REG16(0x0136), 0x1333 },
	{ CCI_REG8(0x0301), 0x06 },
	{ CCI_REG8(0x0305), 0x04 },
	{ CCI_REG16(0x0306), 0x0076 },
	{ CCI_REG8(0x3c1f), 0x00 },
	{ CCI_REG8(0x030d), 0x04 },
	{ CCI_REG16(0x030e), 0x00b6 },
	{ CCI_REG8(0x3c17), 0x00 },
	{ CCI_REG32(0x0820), 0x036a0000 },
	{ CCI_REG8(0x0112), 0x0a },
	{ CCI_REG8(0x0113), 0x0a },
	{ CCI_REG8(0x0114), 0x01 },
	{ CCI_REG8(0x3929), 0x0f },
};

static const struct cci_reg_sequence s5k5e9_2592x1944_30fps_regs[] = {
	{ CCI_REG16(0x0340), 0x07ee },
	{ CCI_REG16(0x0342), 0x0c28 },
	{ CCI_REG16(0x0344), 0x0008 },
	{ CCI_REG16(0x0346), 0x0008 },
	{ CCI_REG16(0x0348), 0x0a27 },
	{ CCI_REG16(0x034a), 0x079f },
	{ CCI_REG16(0x034c), 0x0a20 },
	{ CCI_REG16(0x034e), 0x0798 },
	{ CCI_REG8(0x0381), 0x01 },
	{ CCI_REG8(0x0383), 0x01 },
	{ CCI_REG8(0x0385), 0x01 },
	{ CCI_REG8(0x0387), 0x01 },
	{ CCI_REG8(0x0900), 0x00 },
	{ CCI_REG8(0x0901), 0x00 },
	{ CCI_REG16(0x0200), 0x0b9c },
	{ CCI_REG8(0x30b8), 0x2a },
	{ CCI_REG8(0x30ba), 0x2e },
};

static const struct cci_reg_sequence s5k5e9_1296x972_58fps_regs[] = {
	{ CCI_REG16(0x0340), 0x040e },
	{ CCI_REG16(0x0342), 0x0c28 },
	{ CCI_REG16(0x0344), 0x0008 },
	{ CCI_REG16(0x0346), 0x0008 },
	{ CCI_REG16(0x0348), 0x0a27 },
	{ CCI_REG16(0x034a), 0x079f },
	{ CCI_REG16(0x034c), 0x0510 },
	{ CCI_REG16(0x034e), 0x03cc },
	{ CCI_REG8(0x0381), 0x01 },
	{ CCI_REG8(0x0383), 0x01 },
	{ CCI_REG8(0x0385), 0x01 },
	{ CCI_REG8(0x0387), 0x03 },
	{ CCI_REG8(0x0900), 0x01 },
	{ CCI_REG8(0x0901), 0x22 },
	{ CCI_REG16(0x0200), 0x0b9c },
	{ CCI_REG8(0x30b8), 0x2a },
	{ CCI_REG8(0x30ba), 0x2e },
};

static const struct cci_reg_sequence s5k5e9_640x480_120fps_regs[] = {
	{ CCI_REG16(0x0340), 0x0234 },
	{ CCI_REG16(0x0342), 0x0af0 },
	{ CCI_REG16(0x0344), 0x0018 },
	{ CCI_REG16(0x0346), 0x0014 },
	{ CCI_REG16(0x0348), 0x0a17 },
	{ CCI_REG16(0x034a), 0x0793 },
	{ CCI_REG16(0x034c), 0x0280 },
	{ CCI_REG16(0x034e), 0x01e0 },
	{ CCI_REG8(0x0381), 0x01 },
	{ CCI_REG8(0x0383), 0x01 },
	{ CCI_REG8(0x0385), 0x01 },
	{ CCI_REG8(0x0387), 0x07 },
	{ CCI_REG8(0x0900), 0x01 },
	{ CCI_REG8(0x0901), 0x44 },
	{ CCI_REG16(0x0200), 0x0a64 },
	{ CCI_REG8(0x30b8), 0x2e },
	{ CCI_REG8(0x30ba), 0x36 },
};

static const struct s5k5e9_mode s5k5e9_supported_modes[] = {
	{
		.width = 2592,
		.height = 1944,
		.hts = 3112,
		.vts = 2030,
		.exposure = 1000,
		.link_freq_index = 0,
		.crop = {
			.left = S5K5E9_ACTIVE_LEFT,
			.top = S5K5E9_ACTIVE_TOP,
			.width = S5K5E9_ACTIVE_WIDTH,
			.height = S5K5E9_ACTIVE_HEIGHT,
		},
		.reg_list = {
			.regs = s5k5e9_2592x1944_30fps_regs,
			.num_regs = ARRAY_SIZE(s5k5e9_2592x1944_30fps_regs),
		},
	},
	{
		.width = 1296,
		.height = 972,
		.hts = 3112,
		.vts = 1038,
		.exposure = 500,
		.link_freq_index = 0,
		.crop = {
			.left = S5K5E9_ACTIVE_LEFT,
			.top = S5K5E9_ACTIVE_TOP,
			.width = S5K5E9_ACTIVE_WIDTH,
			.height = S5K5E9_ACTIVE_HEIGHT,
		},
		.reg_list = {
			.regs = s5k5e9_1296x972_58fps_regs,
			.num_regs = ARRAY_SIZE(s5k5e9_1296x972_58fps_regs),
		},
	},
	{
		.width = 640,
		.height = 480,
		.hts = 2800,
		.vts = 564,
		.exposure = 300,
		.link_freq_index = 0,
		.crop = {
			.left = 24,
			.top = 20,
			.width = 2560,
			.height = 1920,
		},
		.reg_list = {
			.regs = s5k5e9_640x480_120fps_regs,
			.num_regs = ARRAY_SIZE(s5k5e9_640x480_120fps_regs),
		},
	},
};

static bool s5k5e9_filter_by_link_freq(const void *array, size_t index,
				       const void *context)
{
	const struct s5k5e9_mode *mode = array;
	const struct s5k5e9 *s5k5e9 = context;

	return s5k5e9->link_freq_bitmap & BIT(mode->link_freq_index);
}

static const struct s5k5e9_mode *s5k5e9_find_mode(struct s5k5e9 *s5k5e9,
						  u32 width, u32 height)
{
	return v4l2_find_nearest_size_conditional(s5k5e9_supported_modes,
						  ARRAY_SIZE(s5k5e9_supported_modes),
						  width, height, width, height,
						  s5k5e9_filter_by_link_freq,
						  s5k5e9);
}

static u32 s5k5e9_get_format_code(struct s5k5e9 *s5k5e9)
{
	unsigned int i;

	i = (s5k5e9->vflip->val ? 2 : 0) | (s5k5e9->hflip->val ? 1 : 0);

	return s5k5e9_mbus_formats[i];
}

static int s5k5e9_set_ctrl(struct v4l2_ctrl *ctrl)
{
	struct s5k5e9 *s5k5e9 = container_of_const(ctrl->handler, struct s5k5e9,
						   ctrl_handler);
	struct v4l2_mbus_framefmt *fmt;
	struct v4l2_subdev_state *state;
	s64 exposure_max, exposure_def;
	int ret;

	state = v4l2_subdev_get_locked_active_state(&s5k5e9->sd);
	fmt = v4l2_subdev_state_get_format(state, 0);

	if (ctrl->id == V4L2_CID_VBLANK) {
		exposure_max = fmt->height + ctrl->val - S5K5E9_EXPOSURE_MARGIN;
		exposure_def = min(s5k5e9->exposure->default_value,
				   exposure_max);
		ret = __v4l2_ctrl_modify_range(s5k5e9->exposure,
					       s5k5e9->exposure->minimum,
					       exposure_max,
					       s5k5e9->exposure->step,
					       exposure_def);
		if (ret)
			return ret;
	} else if (ctrl->id == V4L2_CID_HFLIP || ctrl->id == V4L2_CID_VFLIP) {
		fmt->code = s5k5e9_get_format_code(s5k5e9);
	}

	if (!pm_runtime_get_if_active(s5k5e9->dev))
		return 0;

	switch (ctrl->id) {
	case V4L2_CID_ANALOGUE_GAIN:
		ret = cci_write(s5k5e9->regmap, S5K5E9_REG_AGAIN,
				ctrl->val << S5K5E9_AGAIN_SHIFT, NULL);
		break;
	case V4L2_CID_EXPOSURE:
		ret = cci_write(s5k5e9->regmap, S5K5E9_REG_EXPOSURE,
				ctrl->val, NULL);
		break;
	case V4L2_CID_HBLANK:
		ret = cci_write(s5k5e9->regmap, S5K5E9_REG_HTS,
				fmt->width + ctrl->val, NULL);
		break;
	case V4L2_CID_VBLANK:
		ret = cci_write(s5k5e9->regmap, S5K5E9_REG_VTS,
				fmt->height + ctrl->val, NULL);
		break;
	case V4L2_CID_TEST_PATTERN:
		ret = cci_write(s5k5e9->regmap, S5K5E9_REG_TEST_PATTERN,
				ctrl->val, NULL);
		break;
	case V4L2_CID_HFLIP:
	case V4L2_CID_VFLIP:
		ret = cci_write(s5k5e9->regmap, S5K5E9_REG_ORIENTATION,
				(s5k5e9->hflip->val ? S5K5E9_HFLIP : 0) |
				(s5k5e9->vflip->val ? S5K5E9_VFLIP : 0), NULL);
		break;
	default:
		ret = -EINVAL;
		break;
	}

	pm_runtime_put(s5k5e9->dev);

	return ret;
}

static const struct v4l2_ctrl_ops s5k5e9_ctrl_ops = {
	.s_ctrl = s5k5e9_set_ctrl,
};

static int s5k5e9_init_controls(struct s5k5e9 *s5k5e9)
{
	struct v4l2_ctrl_handler *ctrl_hdlr = &s5k5e9->ctrl_handler;
	struct v4l2_fwnode_device_properties props;
	s64 hblank, vblank, exposure_max;
	const struct s5k5e9_mode *mode;
	int ret;

	ret = v4l2_fwnode_device_parse(s5k5e9->dev, &props);
	if (ret)
		return ret;

	mode = s5k5e9_find_mode(s5k5e9, S5K5E9_DEFAULT_WIDTH,
				S5K5E9_DEFAULT_HEIGHT);
	if (!mode)
		return -EINVAL;

	v4l2_ctrl_handler_init(ctrl_hdlr, 11);

	s5k5e9->link_freq =
		v4l2_ctrl_new_int_menu(ctrl_hdlr, NULL, V4L2_CID_LINK_FREQ,
				       ARRAY_SIZE(s5k5e9_link_freq_menu) - 1,
				       mode->link_freq_index,
				       s5k5e9_link_freq_menu);

	s5k5e9->pixel_rate =
		v4l2_ctrl_new_std(ctrl_hdlr, NULL, V4L2_CID_PIXEL_RATE,
				  S5K5E9_PIXEL_RATE, S5K5E9_PIXEL_RATE, 1,
				  S5K5E9_PIXEL_RATE);

	hblank = mode->hts - mode->width;
	s5k5e9->hblank = v4l2_ctrl_new_std(ctrl_hdlr, &s5k5e9_ctrl_ops,
					   V4L2_CID_HBLANK, hblank,
					   hblank, 1, hblank);

	vblank = mode->vts - mode->height;
	s5k5e9->vblank = v4l2_ctrl_new_std(ctrl_hdlr, &s5k5e9_ctrl_ops,
					   V4L2_CID_VBLANK, vblank,
					   S5K5E9_VTS_MAX - mode->height, 1,
					   vblank);

	v4l2_ctrl_new_std(ctrl_hdlr, &s5k5e9_ctrl_ops, V4L2_CID_ANALOGUE_GAIN,
			  S5K5E9_AGAIN_MIN, S5K5E9_AGAIN_MAX,
			  S5K5E9_AGAIN_STEP, S5K5E9_AGAIN_DEFAULT);

	exposure_max = mode->vts - S5K5E9_EXPOSURE_MARGIN;
	s5k5e9->exposure = v4l2_ctrl_new_std(ctrl_hdlr, &s5k5e9_ctrl_ops,
					     V4L2_CID_EXPOSURE,
					     S5K5E9_EXPOSURE_MIN,
					     exposure_max,
					     S5K5E9_EXPOSURE_STEP,
					     mode->exposure);

	v4l2_ctrl_new_std_menu_items(ctrl_hdlr, &s5k5e9_ctrl_ops,
				     V4L2_CID_TEST_PATTERN,
				     ARRAY_SIZE(s5k5e9_test_pattern_menu) - 1,
				     0, 0, s5k5e9_test_pattern_menu);

	s5k5e9->hflip = v4l2_ctrl_new_std(ctrl_hdlr, &s5k5e9_ctrl_ops,
					  V4L2_CID_HFLIP, 0, 1, 1, 0);
	s5k5e9->vflip = v4l2_ctrl_new_std(ctrl_hdlr, &s5k5e9_ctrl_ops,
					  V4L2_CID_VFLIP, 0, 1, 1, 0);

	v4l2_ctrl_new_fwnode_properties(ctrl_hdlr, &s5k5e9_ctrl_ops, &props);

	if (ctrl_hdlr->error) {
		ret = ctrl_hdlr->error;
		v4l2_ctrl_handler_free(ctrl_hdlr);
		return ret;
	}

	s5k5e9->link_freq->flags |= V4L2_CTRL_FLAG_READ_ONLY;
	s5k5e9->hflip->flags |= V4L2_CTRL_FLAG_MODIFY_LAYOUT;
	s5k5e9->vflip->flags |= V4L2_CTRL_FLAG_MODIFY_LAYOUT;
	v4l2_ctrl_cluster(2, &s5k5e9->hflip);

	s5k5e9->sd.ctrl_handler = ctrl_hdlr;

	return 0;
}

static int s5k5e9_enable_streams(struct v4l2_subdev *sd,
				 struct v4l2_subdev_state *state, u32 pad,
				 u64 streams_mask)
{
	struct s5k5e9 *s5k5e9 = to_s5k5e9(sd);
	const struct v4l2_mbus_framefmt *fmt;
	const struct s5k5e9_mode *mode;
	int ret = 0;

	fmt = v4l2_subdev_state_get_format(state, 0);
	mode = s5k5e9_find_mode(s5k5e9, fmt->width, fmt->height);
	if (!mode)
		return -EINVAL;

	ret = pm_runtime_resume_and_get(s5k5e9->dev);
	if (ret)
		return ret;

	cci_multi_reg_write(s5k5e9->regmap, s5k5e9_init_regs,
			    ARRAY_SIZE(s5k5e9_init_regs), &ret);
	cci_multi_reg_write(s5k5e9->regmap, s5k5e9_pll_19_2mhz_regs,
			    ARRAY_SIZE(s5k5e9_pll_19_2mhz_regs), &ret);
	cci_multi_reg_write(s5k5e9->regmap, mode->reg_list.regs,
			    mode->reg_list.num_regs, &ret);
	if (ret)
		goto err_rpm_put;

	ret = __v4l2_ctrl_handler_setup(s5k5e9->sd.ctrl_handler);
	if (ret)
		goto err_rpm_put;

	ret = cci_write(s5k5e9->regmap, S5K5E9_REG_MODE_SELECT,
			S5K5E9_MODE_STREAMING, NULL);
	if (ret)
		goto err_rpm_put;

	__v4l2_ctrl_grab(s5k5e9->vflip, true);
	__v4l2_ctrl_grab(s5k5e9->hflip, true);

	return 0;

err_rpm_put:
	dev_err(s5k5e9->dev, "failed to start streaming: %d\n", ret);
	pm_runtime_put_autosuspend(s5k5e9->dev);

	return ret;
}

static int s5k5e9_disable_streams(struct v4l2_subdev *sd,
				  struct v4l2_subdev_state *state, u32 pad,
				  u64 streams_mask)
{
	struct s5k5e9 *s5k5e9 = to_s5k5e9(sd);
	int ret;

	ret = cci_write(s5k5e9->regmap, S5K5E9_REG_MODE_SELECT,
			S5K5E9_MODE_STANDBY, NULL);
	if (ret)
		dev_err(s5k5e9->dev, "failed to stop streaming: %d\n", ret);

	__v4l2_ctrl_grab(s5k5e9->vflip, false);
	__v4l2_ctrl_grab(s5k5e9->hflip, false);

	pm_runtime_put_autosuspend(s5k5e9->dev);

	return ret;
}

static void s5k5e9_format_from_mode(struct s5k5e9 *s5k5e9,
				    const struct s5k5e9_mode *mode,
				    struct v4l2_mbus_framefmt *fmt)
{
	fmt->code = s5k5e9_get_format_code(s5k5e9);
	fmt->width = mode->width;
	fmt->height = mode->height;
	fmt->field = V4L2_FIELD_NONE;
	fmt->colorspace = V4L2_COLORSPACE_RAW;
	fmt->ycbcr_enc = V4L2_YCBCR_ENC_DEFAULT;
	fmt->quantization = V4L2_QUANTIZATION_FULL_RANGE;
	fmt->xfer_func = V4L2_XFER_FUNC_NONE;
}

static int s5k5e9_set_pad_format(struct v4l2_subdev *sd,
				 struct v4l2_subdev_state *state,
				 struct v4l2_subdev_format *fmt)
{
	struct s5k5e9 *s5k5e9 = to_s5k5e9(sd);
	s64 hblank, vblank, exposure_max;
	const struct s5k5e9_mode *mode;
	int ret;

	mode = s5k5e9_find_mode(s5k5e9, fmt->format.width, fmt->format.height);
	if (!mode)
		return -EINVAL;

	s5k5e9_format_from_mode(s5k5e9, mode, &fmt->format);
	*v4l2_subdev_state_get_format(state, 0) = fmt->format;
	*v4l2_subdev_state_get_crop(state, 0) = mode->crop;

	if (fmt->which == V4L2_SUBDEV_FORMAT_TRY)
		return 0;

	ret = __v4l2_ctrl_s_ctrl(s5k5e9->link_freq, mode->link_freq_index);
	if (ret)
		return ret;

	hblank = mode->hts - mode->width;
	ret = __v4l2_ctrl_modify_range(s5k5e9->hblank, hblank, hblank, 1,
				       hblank);
	if (ret)
		return ret;

	vblank = mode->vts - mode->height;
	ret = __v4l2_ctrl_modify_range(s5k5e9->vblank, vblank,
				       S5K5E9_VTS_MAX - mode->height, 1,
				       vblank);
	if (ret)
		return ret;

	ret = __v4l2_ctrl_s_ctrl(s5k5e9->vblank, vblank);
	if (ret)
		return ret;

	exposure_max = mode->vts - S5K5E9_EXPOSURE_MARGIN;
	ret = __v4l2_ctrl_modify_range(s5k5e9->exposure, S5K5E9_EXPOSURE_MIN,
				       exposure_max, S5K5E9_EXPOSURE_STEP,
				       mode->exposure);
	if (ret)
		return ret;

	return __v4l2_ctrl_s_ctrl(s5k5e9->exposure, mode->exposure);
}

static int s5k5e9_enum_mbus_code(struct v4l2_subdev *sd,
				 struct v4l2_subdev_state *sd_state,
				 struct v4l2_subdev_mbus_code_enum *code)
{
	struct s5k5e9 *s5k5e9 = to_s5k5e9(sd);

	if (code->index > 0)
		return -EINVAL;

	code->code = s5k5e9_get_format_code(s5k5e9);

	return 0;
}

static int s5k5e9_enum_frame_size(struct v4l2_subdev *sd,
				  struct v4l2_subdev_state *sd_state,
				  struct v4l2_subdev_frame_size_enum *fse)
{
	struct s5k5e9 *s5k5e9 = to_s5k5e9(sd);
	unsigned int i, index = fse->index;

	if (fse->code != s5k5e9_get_format_code(s5k5e9))
		return -EINVAL;

	for (i = 0; i < ARRAY_SIZE(s5k5e9_supported_modes); i++) {
		const struct s5k5e9_mode *mode = &s5k5e9_supported_modes[i];

		if (!(s5k5e9->link_freq_bitmap & BIT(mode->link_freq_index)))
			continue;

		if (index--)
			continue;

		fse->min_width = mode->width;
		fse->max_width = fse->min_width;
		fse->min_height = mode->height;
		fse->max_height = fse->min_height;

		return 0;
	}

	return -EINVAL;
}

static int s5k5e9_get_selection(struct v4l2_subdev *sd,
				struct v4l2_subdev_state *sd_state,
				struct v4l2_subdev_selection *sel)
{
	switch (sel->target) {
	case V4L2_SEL_TGT_CROP:
		sel->r = *v4l2_subdev_state_get_crop(sd_state, 0);
		return 0;
	case V4L2_SEL_TGT_NATIVE_SIZE:
		sel->r.left = 0;
		sel->r.top = 0;
		sel->r.width = S5K5E9_NATIVE_WIDTH;
		sel->r.height = S5K5E9_NATIVE_HEIGHT;
		return 0;
	case V4L2_SEL_TGT_CROP_DEFAULT:
	case V4L2_SEL_TGT_CROP_BOUNDS:
		sel->r.left = S5K5E9_ACTIVE_LEFT;
		sel->r.top = S5K5E9_ACTIVE_TOP;
		sel->r.width = S5K5E9_ACTIVE_WIDTH;
		sel->r.height = S5K5E9_ACTIVE_HEIGHT;
		return 0;
	default:
		return -EINVAL;
	}
}

static int s5k5e9_init_state(struct v4l2_subdev *sd,
			     struct v4l2_subdev_state *state)
{
	struct v4l2_subdev_format fmt = {
		.which = V4L2_SUBDEV_FORMAT_TRY,
		.pad = 0,
		.format = {
			.width = S5K5E9_DEFAULT_WIDTH,
			.height = S5K5E9_DEFAULT_HEIGHT,
		},
	};

	return s5k5e9_set_pad_format(sd, state, &fmt);
}

static const struct v4l2_subdev_video_ops s5k5e9_video_ops = {
	.s_stream = v4l2_subdev_s_stream_helper,
};

static const struct v4l2_subdev_pad_ops s5k5e9_pad_ops = {
	.set_fmt = s5k5e9_set_pad_format,
	.get_fmt = v4l2_subdev_get_fmt,
	.get_selection = s5k5e9_get_selection,
	.enum_mbus_code = s5k5e9_enum_mbus_code,
	.enum_frame_size = s5k5e9_enum_frame_size,
	.enable_streams = s5k5e9_enable_streams,
	.disable_streams = s5k5e9_disable_streams,
};

static const struct v4l2_subdev_ops s5k5e9_subdev_ops = {
	.video = &s5k5e9_video_ops,
	.pad = &s5k5e9_pad_ops,
};

static const struct v4l2_subdev_internal_ops s5k5e9_internal_ops = {
	.init_state = s5k5e9_init_state,
};

static int s5k5e9_identify_sensor(struct s5k5e9 *s5k5e9)
{
	u64 val;
	int ret;

	ret = cci_read(s5k5e9->regmap, S5K5E9_REG_CHIP_ID, &val, NULL);
	if (ret) {
		dev_err(s5k5e9->dev, "failed to read chip id: %d\n", ret);
		return ret;
	}

	if (val != S5K5E9_CHIP_ID) {
		dev_err(s5k5e9->dev, "chip id mismatch: expected %#x, got %#llx\n",
			S5K5E9_CHIP_ID, val);
		return -ENODEV;
	}

	return 0;
}

static int s5k5e9_check_hwcfg(struct s5k5e9 *s5k5e9)
{
	struct fwnode_handle *fwnode = dev_fwnode(s5k5e9->dev), *ep;
	struct v4l2_fwnode_endpoint bus_cfg = {
		.bus = {
			.mipi_csi2 = {
				.num_data_lanes = S5K5E9_DATA_LANES,
			},
		},
		.bus_type = V4L2_MBUS_CSI2_DPHY,
	};
	int ret;

	ep = fwnode_graph_get_next_endpoint(fwnode, NULL);
	if (!ep)
		return -EINVAL;

	ret = v4l2_fwnode_endpoint_alloc_parse(ep, &bus_cfg);
	fwnode_handle_put(ep);
	if (ret)
		return ret;

	if (bus_cfg.bus.mipi_csi2.num_data_lanes != S5K5E9_DATA_LANES) {
		dev_err(s5k5e9->dev, "invalid number of data lanes: %u\n",
			bus_cfg.bus.mipi_csi2.num_data_lanes);
		ret = -EINVAL;
		goto endpoint_free;
	}

	ret = v4l2_link_freq_to_bitmap(s5k5e9->dev, bus_cfg.link_frequencies,
				       bus_cfg.nr_of_link_frequencies,
				       s5k5e9_link_freq_menu,
				       ARRAY_SIZE(s5k5e9_link_freq_menu),
				       &s5k5e9->link_freq_bitmap);

endpoint_free:
	v4l2_fwnode_endpoint_free(&bus_cfg);

	return ret;
}

static int s5k5e9_power_on(struct device *dev)
{
	struct v4l2_subdev *sd = dev_get_drvdata(dev);
	struct s5k5e9 *s5k5e9 = to_s5k5e9(sd);
	int ret;

	ret = regulator_bulk_enable(ARRAY_SIZE(s5k5e9_supply_names),
				    s5k5e9->supplies);
	if (ret)
		return ret;

	ret = clk_prepare_enable(s5k5e9->mclk);
	if (ret) {
		regulator_bulk_disable(ARRAY_SIZE(s5k5e9_supply_names),
				       s5k5e9->supplies);
		return ret;
	}

	usleep_range(USEC_PER_MSEC, 2 * USEC_PER_MSEC);
	gpiod_set_value_cansleep(s5k5e9->reset_gpio, 0);
	usleep_range(USEC_PER_MSEC, 2 * USEC_PER_MSEC);

	return 0;
}

static int s5k5e9_power_off(struct device *dev)
{
	struct v4l2_subdev *sd = dev_get_drvdata(dev);
	struct s5k5e9 *s5k5e9 = to_s5k5e9(sd);

	gpiod_set_value_cansleep(s5k5e9->reset_gpio, 1);
	clk_disable_unprepare(s5k5e9->mclk);
	regulator_bulk_disable(ARRAY_SIZE(s5k5e9_supply_names),
			       s5k5e9->supplies);

	return 0;
}

static int s5k5e9_probe(struct i2c_client *client)
{
	struct s5k5e9 *s5k5e9;
	unsigned long freq;
	int ret;

	s5k5e9 = devm_kzalloc(&client->dev, sizeof(*s5k5e9), GFP_KERNEL);
	if (!s5k5e9)
		return -ENOMEM;

	s5k5e9->dev = &client->dev;

	v4l2_i2c_subdev_init(&s5k5e9->sd, client, &s5k5e9_subdev_ops);

	s5k5e9->regmap = devm_cci_regmap_init_i2c(client, 16);
	if (IS_ERR(s5k5e9->regmap))
		return dev_err_probe(s5k5e9->dev, PTR_ERR(s5k5e9->regmap),
				     "failed to init CCI\n");

	s5k5e9->mclk = devm_v4l2_sensor_clk_get(s5k5e9->dev, NULL);
	if (IS_ERR(s5k5e9->mclk))
		return dev_err_probe(s5k5e9->dev, PTR_ERR(s5k5e9->mclk),
				     "failed to get MCLK clock\n");

	freq = clk_get_rate(s5k5e9->mclk);
	if (freq != S5K5E9_MCLK_FREQ_19_2MHZ)
		return dev_err_probe(s5k5e9->dev, -EINVAL,
				     "MCLK clock frequency %lu is not supported\n",
				     freq);

	ret = s5k5e9_check_hwcfg(s5k5e9);
	if (ret)
		return dev_err_probe(s5k5e9->dev, ret,
				     "failed to check HW configuration\n");

	s5k5e9->reset_gpio = devm_gpiod_get_optional(s5k5e9->dev, "reset",
						     GPIOD_OUT_HIGH);
	if (IS_ERR(s5k5e9->reset_gpio))
		return dev_err_probe(s5k5e9->dev, PTR_ERR(s5k5e9->reset_gpio),
				     "cannot get reset GPIO\n");

	for (unsigned int i = 0; i < ARRAY_SIZE(s5k5e9_supply_names); i++)
		s5k5e9->supplies[i].supply = s5k5e9_supply_names[i];

	ret = devm_regulator_bulk_get(s5k5e9->dev,
				      ARRAY_SIZE(s5k5e9_supply_names),
				      s5k5e9->supplies);
	if (ret)
		return dev_err_probe(s5k5e9->dev, ret,
				     "failed to get supply regulators\n");

	ret = s5k5e9_power_on(s5k5e9->dev);
	if (ret)
		return ret;

	ret = s5k5e9_identify_sensor(s5k5e9);
	if (ret) {
		dev_err_probe(s5k5e9->dev, ret, "failed to find sensor\n");
		goto err_power_off;
	}

	ret = s5k5e9_init_controls(s5k5e9);
	if (ret) {
		dev_err_probe(s5k5e9->dev, ret, "failed to init controls\n");
		goto err_power_off;
	}

	s5k5e9->sd.state_lock = s5k5e9->ctrl_handler.lock;
	s5k5e9->sd.internal_ops = &s5k5e9_internal_ops;
	s5k5e9->sd.flags |= V4L2_SUBDEV_FL_HAS_DEVNODE;
	s5k5e9->sd.entity.function = MEDIA_ENT_F_CAM_SENSOR;
	s5k5e9->pad.flags = MEDIA_PAD_FL_SOURCE;

	ret = media_entity_pads_init(&s5k5e9->sd.entity, 1, &s5k5e9->pad);
	if (ret) {
		dev_err_probe(s5k5e9->dev, ret,
			      "failed to init media entity pads\n");
		goto err_ctrl_handler_free;
	}

	ret = v4l2_subdev_init_finalize(&s5k5e9->sd);
	if (ret < 0) {
		dev_err_probe(s5k5e9->dev, ret,
			      "failed to finalize subdev init\n");
		goto err_media_entity_cleanup;
	}

	pm_runtime_set_active(s5k5e9->dev);
	pm_runtime_enable(s5k5e9->dev);

	ret = v4l2_async_register_subdev_sensor(&s5k5e9->sd);
	if (ret < 0) {
		dev_err_probe(s5k5e9->dev, ret,
			      "failed to register V4L2 subdev\n");
		goto err_subdev_cleanup;
	}

	pm_runtime_set_autosuspend_delay(s5k5e9->dev, 1000);
	pm_runtime_use_autosuspend(s5k5e9->dev);
	pm_runtime_idle(s5k5e9->dev);

	return 0;

err_subdev_cleanup:
	v4l2_subdev_cleanup(&s5k5e9->sd);
	pm_runtime_disable(s5k5e9->dev);
	pm_runtime_set_suspended(s5k5e9->dev);

err_media_entity_cleanup:
	media_entity_cleanup(&s5k5e9->sd.entity);

err_ctrl_handler_free:
	v4l2_ctrl_handler_free(s5k5e9->sd.ctrl_handler);

err_power_off:
	s5k5e9_power_off(s5k5e9->dev);

	return ret;
}

static void s5k5e9_remove(struct i2c_client *client)
{
	struct v4l2_subdev *sd = i2c_get_clientdata(client);
	struct s5k5e9 *s5k5e9 = to_s5k5e9(sd);

	v4l2_async_unregister_subdev(sd);
	v4l2_subdev_cleanup(sd);
	media_entity_cleanup(&sd->entity);
	v4l2_ctrl_handler_free(sd->ctrl_handler);
	pm_runtime_dont_use_autosuspend(s5k5e9->dev);
	pm_runtime_disable(s5k5e9->dev);

	if (!pm_runtime_status_suspended(s5k5e9->dev)) {
		s5k5e9_power_off(s5k5e9->dev);
		pm_runtime_set_suspended(s5k5e9->dev);
	}
}

static const struct dev_pm_ops s5k5e9_pm_ops = {
	RUNTIME_PM_OPS(s5k5e9_power_off, s5k5e9_power_on, NULL)
};

static const struct of_device_id s5k5e9_of_match[] = {
	{ .compatible = "samsung,s5k5e9" },
	{ }
};
MODULE_DEVICE_TABLE(of, s5k5e9_of_match);

static struct i2c_driver s5k5e9_i2c_driver = {
	.driver = {
		.name = "s5k5e9",
		.pm = pm_ptr(&s5k5e9_pm_ops),
		.of_match_table = s5k5e9_of_match,
	},
	.probe = s5k5e9_probe,
	.remove = s5k5e9_remove,
};

module_i2c_driver(s5k5e9_i2c_driver);

MODULE_DESCRIPTION("Samsung S5K5E9 5MP image sensor driver");
MODULE_LICENSE("GPL");
