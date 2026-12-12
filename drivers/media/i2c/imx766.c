// SPDX-License-Identifier: GPL-2.0
/*
 * Sony IMX766 image sensor driver
 *
 * Register settings are derived from Oplus SM8xxx camera module data
 * (19.2 MHz external clock, 3-trio MIPI C-PHY, 4096x3072 2x2 binned
 * 30 fps mode).
 */

#include <linux/clk.h>
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/mod_devicetable.h>
#include <linux/module.h>
#include <linux/pm_runtime.h>
#include <linux/property.h>
#include <linux/regulator/consumer.h>
#include <linux/units.h>
#include <media/v4l2-cci.h>
#include <media/v4l2-ctrls.h>
#include <media/v4l2-device.h>
#include <media/v4l2-fwnode.h>
#include <media/v4l2-subdev.h>

#define IMX766_REG_MODE_SELECT		CCI_REG8(0x0100)
#define IMX766_MODE_STANDBY		0x00
#define IMX766_MODE_STREAMING		0x01

#define IMX766_REG_CHIP_ID		CCI_REG16(0x0016)
#define IMX766_CHIP_ID			0x0766

#define IMX766_REG_FLL			CCI_REG16(0x0340)
#define IMX766_FLL_MAX			0xffff

#define IMX766_REG_EXPOSURE		CCI_REG16(0x0202)
#define IMX766_EXPOSURE_MIN		8
#define IMX766_EXPOSURE_MARGIN		48
#define IMX766_EXPOSURE_DEFAULT		1000

/* Sony gain code: gain = 1024 / (1024 - code), 16x at 960 */
#define IMX766_REG_ANALOG_GAIN		CCI_REG16(0x0204)
#define IMX766_ANA_GAIN_MAX		960

#define IMX766_REG_DIG_GAIN_GLOBAL	CCI_REG16(0x020e)
#define IMX766_DGTL_GAIN_MIN		0x0100
#define IMX766_DGTL_GAIN_MAX		0x0fff
#define IMX766_DGTL_GAIN_DEFAULT	0x0100

#define IMX766_REG_TEST_PATTERN		CCI_REG16(0x0600)

#define IMX766_REG_ORIENTATION		CCI_REG8(0x0101)

#define IMX766_EXT_CLK			(19200 * HZ_PER_KHZ)
/* C-PHY: 19.2 MHz / 2 * 224 / 2 = 1075.2 Msps, reported as half symbol rate */
#define IMX766_LINK_FREQ		537600000LL
/* VT PLL: 19.2 MHz / 3 * 316 / 5, four pixels per clock */
#define IMX766_PIXEL_RATE		1617920000LL

#define IMX766_NATIVE_WIDTH		8192
#define IMX766_NATIVE_HEIGHT		6144
#define IMX766_DATA_LANES		3

static const char * const imx766_supply_names[] = {
	"vio",
	"vana",
	"vana1",
	"vdig",
};

struct imx766_mode {
	u32 width;
	u32 height;
	u32 fll;
	u32 llp;
	struct v4l2_rect crop;
	const struct cci_reg_sequence *regs;
	unsigned int num_regs;
};

struct imx766 {
	struct device *dev;
	struct regmap *regmap;
	struct v4l2_subdev sd;
	struct media_pad pad;

	struct clk *clk;
	struct gpio_desc *reset_gpio;
	struct regulator_bulk_data supplies[ARRAY_SIZE(imx766_supply_names)];

	struct v4l2_ctrl_handler ctrls;
	struct v4l2_ctrl *vblank;
	struct v4l2_ctrl *hblank;
	struct v4l2_ctrl *exposure;
	struct v4l2_ctrl *hflip;
	struct v4l2_ctrl *vflip;
};

#define to_imx766(_sd) container_of(_sd, struct imx766, sd)

static const struct cci_reg_sequence imx766_init_regs[] = {
	{ CCI_REG8(0x0136), 0x13 },
	{ CCI_REG8(0x0137), 0x33 },
	{ CCI_REG8(0x33f0), 0x02 },
	{ CCI_REG8(0x33f1), 0x02 },
	{ CCI_REG8(0x0111), 0x03 },
	{ CCI_REG8(0x30cb), 0x01 },
	{ CCI_REG8(0x33d3), 0x01 },
	{ CCI_REG8(0x544a), 0xff },
	{ CCI_REG8(0x544b), 0xff },
	{ CCI_REG8(0x544e), 0x00 },
	{ CCI_REG8(0x544f), 0xa5 },
	{ CCI_REG8(0x5452), 0xff },
	{ CCI_REG8(0x5453), 0xff },
	{ CCI_REG8(0x5456), 0x00 },
	{ CCI_REG8(0x5457), 0xa5 },
	{ CCI_REG8(0x545a), 0xff },
	{ CCI_REG8(0x545b), 0xff },
	{ CCI_REG8(0x545e), 0x00 },
	{ CCI_REG8(0x545f), 0xa5 },
	{ CCI_REG8(0x5496), 0x00 },
	{ CCI_REG8(0x5497), 0xa2 },
	{ CCI_REG8(0x5902), 0x0e },
	{ CCI_REG8(0x5a50), 0x04 },
	{ CCI_REG8(0x5a51), 0x04 },
	{ CCI_REG8(0x5b98), 0x00 },
	{ CCI_REG8(0x5c49), 0x0d },
	{ CCI_REG8(0x5c57), 0x0a },
	{ CCI_REG8(0x5d60), 0x08 },
	{ CCI_REG8(0x5d61), 0x08 },
	{ CCI_REG8(0x5d62), 0x08 },
	{ CCI_REG8(0x5d63), 0x08 },
	{ CCI_REG8(0x5d64), 0x08 },
	{ CCI_REG8(0x5d67), 0x08 },
	{ CCI_REG8(0x5d6c), 0x08 },
	{ CCI_REG8(0x5d6e), 0x08 },
	{ CCI_REG8(0x5d71), 0x08 },
	{ CCI_REG8(0x5d8e), 0x14 },
	{ CCI_REG8(0x5dc0), 0x06 },
	{ CCI_REG8(0x5dc1), 0x06 },
	{ CCI_REG8(0x5dc2), 0x06 },
	{ CCI_REG8(0x5dc3), 0x06 },
	{ CCI_REG8(0x5dc4), 0x06 },
	{ CCI_REG8(0x5dc7), 0x06 },
	{ CCI_REG8(0x5dcc), 0x06 },
	{ CCI_REG8(0x5dce), 0x06 },
	{ CCI_REG8(0x5dd1), 0x06 },
	{ CCI_REG8(0x60c2), 0x4a },
	{ CCI_REG8(0x60c4), 0x4a },
	{ CCI_REG8(0x60c6), 0x4a },
	{ CCI_REG8(0x60c8), 0x4a },
	{ CCI_REG8(0x60cb), 0x4a },
	{ CCI_REG8(0x60d2), 0x4a },
	{ CCI_REG8(0x60d4), 0x4a },
	{ CCI_REG8(0x60d6), 0x4a },
	{ CCI_REG8(0x60d8), 0x4a },
	{ CCI_REG8(0x60db), 0x4a },
	{ CCI_REG8(0x62f9), 0x14 },
	{ CCI_REG8(0x6305), 0x13 },
	{ CCI_REG8(0x6307), 0x13 },
	{ CCI_REG8(0x630a), 0x13 },
	{ CCI_REG8(0x632f), 0x2e },
	{ CCI_REG8(0x6333), 0x2e },
	{ CCI_REG8(0x6339), 0x2e },
	{ CCI_REG8(0x6343), 0x2e },
	{ CCI_REG8(0x6347), 0x2e },
	{ CCI_REG8(0x634d), 0x2e },
	{ CCI_REG8(0x638f), 0x95 },
	{ CCI_REG8(0x6393), 0x95 },
	{ CCI_REG8(0x6399), 0x95 },
	{ CCI_REG8(0x63a3), 0x95 },
	{ CCI_REG8(0x63a7), 0x95 },
	{ CCI_REG8(0x63ad), 0x95 },
	{ CCI_REG8(0xbd22), 0x00 },
	{ CCI_REG8(0xbd23), 0x00 },
	{ CCI_REG8(0xbd24), 0x00 },
	{ CCI_REG8(0xbd25), 0x00 },
	{ CCI_REG8(0xbd26), 0x00 },
	{ CCI_REG8(0xbd27), 0x00 },
	{ CCI_REG8(0xbd28), 0x00 },
	{ CCI_REG8(0xbd29), 0x00 },
	{ CCI_REG8(0xbd2a), 0x00 },
	{ CCI_REG8(0xbd2b), 0x00 },
	{ CCI_REG8(0xbd2c), 0x03 },
	{ CCI_REG8(0xbd2d), 0x27 },
	{ CCI_REG8(0xbd38), 0x00 },
	{ CCI_REG8(0xbd39), 0x00 },
	{ CCI_REG8(0xbd3a), 0x00 },
	{ CCI_REG8(0xbd3b), 0x00 },
	{ CCI_REG8(0xbd3c), 0x03 },
	{ CCI_REG8(0xbd3d), 0x27 },
	{ CCI_REG8(0xbe0f), 0x03 },
	{ CCI_REG8(0x7931), 0x00 },
	{ CCI_REG8(0xecc6), 0x00 },
	{ CCI_REG8(0xbe0f), 0x02 },
	{ CCI_REG8(0x7931), 0x00 },
	{ CCI_REG8(0xa307), 0x30 },
	{ CCI_REG8(0xa309), 0x30 },
	{ CCI_REG8(0xa30b), 0x30 },
	{ CCI_REG8(0xa406), 0x03 },
	{ CCI_REG8(0xa407), 0x48 },
	{ CCI_REG8(0xa408), 0x03 },
	{ CCI_REG8(0xa409), 0x48 },
	{ CCI_REG8(0xa40a), 0x03 },
	{ CCI_REG8(0xa40b), 0x48 },
	{ CCI_REG8(0x0106), 0x01 },
};

/* 4096x3072, 2x2 binned, 30 fps */
static const struct cci_reg_sequence imx766_mode_4096x3072_regs[] = {
	{ CCI_REG8(0x0112), 0x0a },
	{ CCI_REG8(0x0113), 0x0a },
	{ CCI_REG8(0x0114), 0x02 },
	{ CCI_REG8(0x0342), 0x3d },
	{ CCI_REG8(0x0343), 0x00 },
	{ CCI_REG8(0x0340), 0x0d },
	{ CCI_REG8(0x0341), 0x7c },
	{ CCI_REG8(0x0344), 0x00 },
	{ CCI_REG8(0x0345), 0x00 },
	{ CCI_REG8(0x0346), 0x00 },
	{ CCI_REG8(0x0347), 0x00 },
	{ CCI_REG8(0x0348), 0x1f },
	{ CCI_REG8(0x0349), 0xff },
	{ CCI_REG8(0x034a), 0x17 },
	{ CCI_REG8(0x034b), 0xff },
	{ CCI_REG8(0x0900), 0x01 },
	{ CCI_REG8(0x0901), 0x22 },
	{ CCI_REG8(0x0902), 0x08 },
	{ CCI_REG8(0x3005), 0x02 },
	{ CCI_REG8(0x3120), 0x04 },
	{ CCI_REG8(0x3121), 0x01 },
	{ CCI_REG8(0x3200), 0x41 },
	{ CCI_REG8(0x3201), 0x41 },
	{ CCI_REG8(0x32d6), 0x00 },
	{ CCI_REG8(0x0408), 0x00 },
	{ CCI_REG8(0x0409), 0x00 },
	{ CCI_REG8(0x040a), 0x00 },
	{ CCI_REG8(0x040b), 0x00 },
	{ CCI_REG8(0x040c), 0x10 },
	{ CCI_REG8(0x040d), 0x00 },
	{ CCI_REG8(0x040e), 0x0c },
	{ CCI_REG8(0x040f), 0x00 },
	{ CCI_REG8(0x034c), 0x10 },
	{ CCI_REG8(0x034d), 0x00 },
	{ CCI_REG8(0x034e), 0x0c },
	{ CCI_REG8(0x034f), 0x00 },
	{ CCI_REG8(0x0301), 0x05 },
	{ CCI_REG8(0x0303), 0x04 },
	{ CCI_REG8(0x0305), 0x03 },
	{ CCI_REG8(0x0306), 0x01 },
	{ CCI_REG8(0x0307), 0x3c },
	{ CCI_REG8(0x030b), 0x02 },
	{ CCI_REG8(0x030d), 0x02 },
	{ CCI_REG8(0x030e), 0x00 },
	{ CCI_REG8(0x030f), 0xe0 },
	{ CCI_REG8(0x30cc), 0x10 },
	{ CCI_REG8(0x30cd), 0x00 },
	{ CCI_REG8(0x30ce), 0x03 },
	{ CCI_REG8(0x30cf), 0x00 },
	{ CCI_REG8(0x319c), 0x01 },
	{ CCI_REG8(0xb542), 0x01 },
	{ CCI_REG8(0xb543), 0x02 },
	{ CCI_REG8(0xb59e), 0x01 },
	{ CCI_REG8(0x0202), 0x0d },
	{ CCI_REG8(0x0203), 0x4c },
	{ CCI_REG8(0x0224), 0x01 },
	{ CCI_REG8(0x0225), 0xf4 },
	{ CCI_REG8(0x313a), 0x01 },
	{ CCI_REG8(0x313b), 0xf4 },
	{ CCI_REG8(0x0204), 0x00 },
	{ CCI_REG8(0x0205), 0x00 },
	{ CCI_REG8(0x020e), 0x01 },
	{ CCI_REG8(0x020f), 0x00 },
	{ CCI_REG8(0x0216), 0x00 },
	{ CCI_REG8(0x0217), 0x00 },
	{ CCI_REG8(0x0218), 0x01 },
	{ CCI_REG8(0x0219), 0x00 },
	{ CCI_REG8(0x313c), 0x00 },
	{ CCI_REG8(0x313d), 0x00 },
	{ CCI_REG8(0x313e), 0x01 },
	{ CCI_REG8(0x313f), 0x00 },
	{ CCI_REG8(0x0860), 0x01 },
	{ CCI_REG8(0x0861), 0x2d },
	{ CCI_REG8(0x0862), 0x01 },
	{ CCI_REG8(0x0863), 0x2d },
	{ CCI_REG8(0x30b4), 0x01 },
	{ CCI_REG8(0x3066), 0x00 },
	{ CCI_REG8(0x3067), 0x30 },
	{ CCI_REG8(0x3068), 0x00 },
	{ CCI_REG8(0x3069), 0x30 },
	{ CCI_REG8(0x33d0), 0x00 },
	{ CCI_REG8(0x33d1), 0x00 },
	{ CCI_REG8(0x33d4), 0x01 },
	{ CCI_REG8(0x33dc), 0x0a },
	{ CCI_REG8(0x33dd), 0x0a },
	{ CCI_REG8(0x33de), 0x0a },
	{ CCI_REG8(0x33df), 0x0a },
	{ CCI_REG8(0x3070), 0x01 },
	{ CCI_REG8(0x3077), 0x01 },
	{ CCI_REG8(0x3078), 0x30 },
	{ CCI_REG8(0x3079), 0x01 },
	{ CCI_REG8(0x307a), 0x30 },
	{ CCI_REG8(0x307b), 0x01 },
	{ CCI_REG8(0x3080), 0x02 },
	{ CCI_REG8(0x3087), 0x02 },
	{ CCI_REG8(0x3088), 0x30 },
	{ CCI_REG8(0x3089), 0x02 },
	{ CCI_REG8(0x308a), 0x30 },
	{ CCI_REG8(0x308b), 0x02 },
	{ CCI_REG8(0x3901), 0x2b },
	{ CCI_REG8(0x3902), 0x00 },
	{ CCI_REG8(0x3903), 0x12 },
	{ CCI_REG8(0x3905), 0x2b },
	{ CCI_REG8(0x3906), 0x01 },
	{ CCI_REG8(0x3907), 0x12 },
	{ CCI_REG8(0x3909), 0x2b },
	{ CCI_REG8(0x390a), 0x02 },
	{ CCI_REG8(0x390b), 0x12 },
	{ CCI_REG8(0x3911), 0x00 },
	{ CCI_REG8(0x30cb), 0x00 },
};

static const struct imx766_mode imx766_modes[] = {
	{
		.width = 4096,
		.height = 3072,
		.fll = 3452,
		.llp = 15616,
		.crop = {
			.left = 0,
			.top = 0,
			.width = IMX766_NATIVE_WIDTH,
			.height = IMX766_NATIVE_HEIGHT,
		},
		.regs = imx766_mode_4096x3072_regs,
		.num_regs = ARRAY_SIZE(imx766_mode_4096x3072_regs),
	},
};

static const s64 imx766_link_freqs[] = {
	IMX766_LINK_FREQ,
};

/* Bayer order by flip: none, h, v, h + v */
static const u32 imx766_bayer_codes[] = {
	MEDIA_BUS_FMT_SRGGB10_1X10,
	MEDIA_BUS_FMT_SGRBG10_1X10,
	MEDIA_BUS_FMT_SGBRG10_1X10,
	MEDIA_BUS_FMT_SBGGR10_1X10,
};

static u32 imx766_code(struct imx766 *sensor)
{
	return imx766_bayer_codes[sensor->vflip->val << 1 | sensor->hflip->val];
}

static const char * const imx766_test_pattern_menu[] = {
	"Disabled",
	"Solid Colour",
	"Eight Vertical Colour Bars",
	"Colour Bars With Fade to Grey",
	"Pseudorandom Sequence (PN9)",
};

static int imx766_set_ctrl(struct v4l2_ctrl *ctrl)
{
	struct imx766 *sensor = container_of(ctrl->handler, struct imx766,
					     ctrls);
	struct v4l2_subdev_state *state =
		v4l2_subdev_get_locked_active_state(&sensor->sd);
	const struct v4l2_mbus_framefmt *fmt =
		v4l2_subdev_state_get_format(state, 0);
	int ret;

	if (ctrl->id == V4L2_CID_VBLANK) {
		s64 max = fmt->height + ctrl->val - IMX766_EXPOSURE_MARGIN;

		ret = __v4l2_ctrl_modify_range(sensor->exposure,
					       sensor->exposure->minimum, max,
					       sensor->exposure->step,
					       min(sensor->exposure->default_value,
						   max));
		if (ret)
			return ret;
	}

	if (pm_runtime_get_if_in_use(sensor->dev) <= 0)
		return 0;

	switch (ctrl->id) {
	case V4L2_CID_ANALOGUE_GAIN:
		ret = cci_write(sensor->regmap, IMX766_REG_ANALOG_GAIN,
				ctrl->val, NULL);
		break;
	case V4L2_CID_DIGITAL_GAIN:
		ret = cci_write(sensor->regmap, IMX766_REG_DIG_GAIN_GLOBAL,
				ctrl->val, NULL);
		break;
	case V4L2_CID_EXPOSURE:
		ret = cci_write(sensor->regmap, IMX766_REG_EXPOSURE,
				ctrl->val, NULL);
		break;
	case V4L2_CID_VBLANK:
		ret = cci_write(sensor->regmap, IMX766_REG_FLL,
				fmt->height + ctrl->val, NULL);
		break;
	case V4L2_CID_HFLIP:
	case V4L2_CID_VFLIP:
		ret = cci_write(sensor->regmap, IMX766_REG_ORIENTATION,
				sensor->hflip->val | sensor->vflip->val << 1,
				NULL);
		break;
	case V4L2_CID_TEST_PATTERN:
		ret = cci_write(sensor->regmap, IMX766_REG_TEST_PATTERN,
				ctrl->val, NULL);
		break;
	default:
		ret = -EINVAL;
		break;
	}

	pm_runtime_put(sensor->dev);

	return ret;
}

static const struct v4l2_ctrl_ops imx766_ctrl_ops = {
	.s_ctrl = imx766_set_ctrl,
};

static int imx766_enum_mbus_code(struct v4l2_subdev *sd,
				 struct v4l2_subdev_state *state,
				 struct v4l2_subdev_mbus_code_enum *code)
{
	if (code->index)
		return -EINVAL;

	code->code = imx766_code(to_imx766(sd));

	return 0;
}

static int imx766_enum_frame_size(struct v4l2_subdev *sd,
				  struct v4l2_subdev_state *state,
				  struct v4l2_subdev_frame_size_enum *fse)
{
	if (fse->index >= ARRAY_SIZE(imx766_modes) ||
	    fse->code != imx766_code(to_imx766(sd)))
		return -EINVAL;

	fse->min_width = imx766_modes[fse->index].width;
	fse->max_width = fse->min_width;
	fse->min_height = imx766_modes[fse->index].height;
	fse->max_height = fse->min_height;

	return 0;
}

static int imx766_set_pad_format(struct v4l2_subdev *sd,
				 struct v4l2_subdev_state *state,
				 struct v4l2_subdev_format *fmt)
{
	struct imx766 *sensor = to_imx766(sd);
	const struct imx766_mode *mode;
	int ret;

	mode = v4l2_find_nearest_size(imx766_modes, ARRAY_SIZE(imx766_modes),
				      width, height, fmt->format.width,
				      fmt->format.height);

	fmt->format.code = imx766_code(sensor);
	fmt->format.width = mode->width;
	fmt->format.height = mode->height;
	fmt->format.field = V4L2_FIELD_NONE;
	fmt->format.colorspace = V4L2_COLORSPACE_RAW;

	*v4l2_subdev_state_get_format(state, fmt->pad) = fmt->format;
	*v4l2_subdev_state_get_crop(state, fmt->pad) = mode->crop;

	if (fmt->which == V4L2_SUBDEV_FORMAT_TRY)
		return 0;

	ret = __v4l2_ctrl_modify_range(sensor->vblank,
				       mode->fll - mode->height,
				       IMX766_FLL_MAX - mode->height, 1,
				       mode->fll - mode->height);
	if (ret)
		return ret;

	return __v4l2_ctrl_modify_range(sensor->hblank,
					mode->llp - mode->width,
					mode->llp - mode->width, 1,
					mode->llp - mode->width);
}

static int imx766_get_selection(struct v4l2_subdev *sd,
				struct v4l2_subdev_state *state,
				struct v4l2_subdev_selection *sel)
{
	switch (sel->target) {
	case V4L2_SEL_TGT_CROP:
		sel->r = *v4l2_subdev_state_get_crop(state, sel->pad);
		return 0;
	case V4L2_SEL_TGT_NATIVE_SIZE:
	case V4L2_SEL_TGT_CROP_DEFAULT:
	case V4L2_SEL_TGT_CROP_BOUNDS:
		sel->r.left = 0;
		sel->r.top = 0;
		sel->r.width = IMX766_NATIVE_WIDTH;
		sel->r.height = IMX766_NATIVE_HEIGHT;
		return 0;
	}

	return -EINVAL;
}

static int imx766_init_state(struct v4l2_subdev *sd,
			     struct v4l2_subdev_state *state)
{
	struct v4l2_subdev_format fmt = {
		.which = V4L2_SUBDEV_FORMAT_TRY,
		.format = {
			.width = imx766_modes[0].width,
			.height = imx766_modes[0].height,
		},
	};

	return imx766_set_pad_format(sd, state, &fmt);
}

static int imx766_enable_streams(struct v4l2_subdev *sd,
				 struct v4l2_subdev_state *state, u32 pad,
				 u64 streams_mask)
{
	struct imx766 *sensor = to_imx766(sd);
	const struct v4l2_mbus_framefmt *fmt;
	const struct imx766_mode *mode;
	int ret;

	ret = pm_runtime_resume_and_get(sensor->dev);
	if (ret)
		return ret;

	fmt = v4l2_subdev_state_get_format(state, 0);
	mode = v4l2_find_nearest_size(imx766_modes, ARRAY_SIZE(imx766_modes),
				      width, height, fmt->width, fmt->height);

	ret = cci_multi_reg_write(sensor->regmap, imx766_init_regs,
				  ARRAY_SIZE(imx766_init_regs), NULL);
	if (ret)
		goto err_put;

	ret = cci_multi_reg_write(sensor->regmap, mode->regs, mode->num_regs,
				  NULL);
	if (ret)
		goto err_put;

	ret = __v4l2_ctrl_handler_setup(&sensor->ctrls);
	if (ret)
		goto err_put;

	ret = cci_write(sensor->regmap, IMX766_REG_MODE_SELECT,
			IMX766_MODE_STREAMING, NULL);
	if (ret)
		goto err_put;

	__v4l2_ctrl_grab(sensor->hflip, true);
	__v4l2_ctrl_grab(sensor->vflip, true);

	return 0;

err_put:
	dev_err(sensor->dev, "failed to start streaming: %d\n", ret);
	pm_runtime_put(sensor->dev);

	return ret;
}

static int imx766_disable_streams(struct v4l2_subdev *sd,
				  struct v4l2_subdev_state *state, u32 pad,
				  u64 streams_mask)
{
	struct imx766 *sensor = to_imx766(sd);
	int ret;

	ret = cci_write(sensor->regmap, IMX766_REG_MODE_SELECT,
			IMX766_MODE_STANDBY, NULL);
	if (ret)
		dev_err(sensor->dev, "failed to stop streaming: %d\n", ret);

	__v4l2_ctrl_grab(sensor->hflip, false);
	__v4l2_ctrl_grab(sensor->vflip, false);

	pm_runtime_put(sensor->dev);

	return 0;
}

static const struct v4l2_subdev_video_ops imx766_video_ops = {
	.s_stream = v4l2_subdev_s_stream_helper,
};

static const struct v4l2_subdev_pad_ops imx766_pad_ops = {
	.enum_mbus_code = imx766_enum_mbus_code,
	.enum_frame_size = imx766_enum_frame_size,
	.get_fmt = v4l2_subdev_get_fmt,
	.set_fmt = imx766_set_pad_format,
	.get_selection = imx766_get_selection,
	.enable_streams = imx766_enable_streams,
	.disable_streams = imx766_disable_streams,
};

static const struct v4l2_subdev_ops imx766_subdev_ops = {
	.video = &imx766_video_ops,
	.pad = &imx766_pad_ops,
};

static const struct v4l2_subdev_internal_ops imx766_internal_ops = {
	.init_state = imx766_init_state,
};

static int imx766_power_on(struct device *dev)
{
	struct v4l2_subdev *sd = dev_get_drvdata(dev);
	struct imx766 *sensor = to_imx766(sd);
	int ret;

	ret = regulator_bulk_enable(ARRAY_SIZE(sensor->supplies),
				    sensor->supplies);
	if (ret)
		return ret;

	usleep_range(1000, 2000);
	gpiod_set_value_cansleep(sensor->reset_gpio, 0);
	usleep_range(1000, 2000);

	ret = clk_prepare_enable(sensor->clk);
	if (ret) {
		gpiod_set_value_cansleep(sensor->reset_gpio, 1);
		regulator_bulk_disable(ARRAY_SIZE(sensor->supplies),
				       sensor->supplies);
		return ret;
	}

	usleep_range(10000, 12000);

	return 0;
}

static int imx766_power_off(struct device *dev)
{
	struct v4l2_subdev *sd = dev_get_drvdata(dev);
	struct imx766 *sensor = to_imx766(sd);

	gpiod_set_value_cansleep(sensor->reset_gpio, 1);
	usleep_range(1000, 2000);
	clk_disable_unprepare(sensor->clk);
	regulator_bulk_disable(ARRAY_SIZE(sensor->supplies), sensor->supplies);

	return 0;
}

static int imx766_init_controls(struct imx766 *sensor)
{
	const struct imx766_mode *mode = &imx766_modes[0];
	struct v4l2_fwnode_device_properties props;
	struct v4l2_ctrl_handler *hdl = &sensor->ctrls;
	struct v4l2_ctrl *ctrl;
	int ret;

	ret = v4l2_fwnode_device_parse(sensor->dev, &props);
	if (ret)
		return ret;

	v4l2_ctrl_handler_init(hdl, 12);

	ctrl = v4l2_ctrl_new_int_menu(hdl, &imx766_ctrl_ops, V4L2_CID_LINK_FREQ,
				      ARRAY_SIZE(imx766_link_freqs) - 1, 0,
				      imx766_link_freqs);
	if (ctrl)
		ctrl->flags |= V4L2_CTRL_FLAG_READ_ONLY;

	v4l2_ctrl_new_std(hdl, &imx766_ctrl_ops, V4L2_CID_PIXEL_RATE,
			  IMX766_PIXEL_RATE, IMX766_PIXEL_RATE, 1,
			  IMX766_PIXEL_RATE);

	sensor->vblank = v4l2_ctrl_new_std(hdl, &imx766_ctrl_ops,
					   V4L2_CID_VBLANK,
					   mode->fll - mode->height,
					   IMX766_FLL_MAX - mode->height, 1,
					   mode->fll - mode->height);

	sensor->hblank = v4l2_ctrl_new_std(hdl, &imx766_ctrl_ops,
					   V4L2_CID_HBLANK,
					   mode->llp - mode->width,
					   mode->llp - mode->width, 1,
					   mode->llp - mode->width);
	if (sensor->hblank)
		sensor->hblank->flags |= V4L2_CTRL_FLAG_READ_ONLY;

	sensor->exposure = v4l2_ctrl_new_std(hdl, &imx766_ctrl_ops,
					     V4L2_CID_EXPOSURE,
					     IMX766_EXPOSURE_MIN,
					     mode->fll - IMX766_EXPOSURE_MARGIN,
					     1, IMX766_EXPOSURE_DEFAULT);

	v4l2_ctrl_new_std(hdl, &imx766_ctrl_ops, V4L2_CID_ANALOGUE_GAIN,
			  0, IMX766_ANA_GAIN_MAX, 1, 0);

	v4l2_ctrl_new_std(hdl, &imx766_ctrl_ops, V4L2_CID_DIGITAL_GAIN,
			  IMX766_DGTL_GAIN_MIN, IMX766_DGTL_GAIN_MAX, 1,
			  IMX766_DGTL_GAIN_DEFAULT);

	v4l2_ctrl_new_std_menu_items(hdl, &imx766_ctrl_ops,
				     V4L2_CID_TEST_PATTERN,
				     ARRAY_SIZE(imx766_test_pattern_menu) - 1,
				     0, 0, imx766_test_pattern_menu);

	sensor->hflip = v4l2_ctrl_new_std(hdl, &imx766_ctrl_ops,
					  V4L2_CID_HFLIP, 0, 1, 1, 0);
	if (sensor->hflip)
		sensor->hflip->flags |= V4L2_CTRL_FLAG_MODIFY_LAYOUT;

	sensor->vflip = v4l2_ctrl_new_std(hdl, &imx766_ctrl_ops,
					  V4L2_CID_VFLIP, 0, 1, 1, 0);
	if (sensor->vflip)
		sensor->vflip->flags |= V4L2_CTRL_FLAG_MODIFY_LAYOUT;

	v4l2_ctrl_new_fwnode_properties(hdl, &imx766_ctrl_ops, &props);

	if (hdl->error) {
		ret = hdl->error;
		v4l2_ctrl_handler_free(hdl);
		return ret;
	}

	sensor->sd.ctrl_handler = hdl;

	return 0;
}

static int imx766_parse_endpoint(struct imx766 *sensor)
{
	struct v4l2_fwnode_endpoint ep = {
		.bus_type = V4L2_MBUS_CSI2_CPHY,
	};
	struct fwnode_handle *fwnode;
	unsigned long bitmap;
	int ret;

	fwnode = fwnode_graph_get_next_endpoint(dev_fwnode(sensor->dev), NULL);
	if (!fwnode)
		return -ENXIO;

	ret = v4l2_fwnode_endpoint_alloc_parse(fwnode, &ep);
	fwnode_handle_put(fwnode);
	if (ret)
		return ret;

	if (ep.bus.mipi_csi2.num_data_lanes != IMX766_DATA_LANES) {
		ret = dev_err_probe(sensor->dev, -EINVAL,
				    "need %u C-PHY trios, got %u\n",
				    IMX766_DATA_LANES,
				    ep.bus.mipi_csi2.num_data_lanes);
		goto out;
	}

	ret = v4l2_link_freq_to_bitmap(sensor->dev, ep.link_frequencies,
				       ep.nr_of_link_frequencies,
				       imx766_link_freqs,
				       ARRAY_SIZE(imx766_link_freqs), &bitmap);
out:
	v4l2_fwnode_endpoint_free(&ep);

	return ret;
}

static int imx766_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct imx766 *sensor;
	unsigned long rate;
	unsigned int i;
	u64 id;
	int ret;

	sensor = devm_kzalloc(dev, sizeof(*sensor), GFP_KERNEL);
	if (!sensor)
		return -ENOMEM;

	sensor->dev = dev;

	ret = imx766_parse_endpoint(sensor);
	if (ret)
		return dev_err_probe(dev, ret, "failed to parse endpoint\n");

	sensor->clk = devm_v4l2_sensor_clk_get(dev, NULL);
	if (IS_ERR(sensor->clk))
		return dev_err_probe(dev, PTR_ERR(sensor->clk),
				     "failed to get clock\n");

	rate = clk_get_rate(sensor->clk);
	if (rate != IMX766_EXT_CLK)
		return dev_err_probe(dev, -EINVAL, "unsupported clock rate %lu\n",
				     rate);

	for (i = 0; i < ARRAY_SIZE(imx766_supply_names); i++)
		sensor->supplies[i].supply = imx766_supply_names[i];
	ret = devm_regulator_bulk_get(dev, ARRAY_SIZE(sensor->supplies),
				      sensor->supplies);
	if (ret)
		return dev_err_probe(dev, ret, "failed to get supplies\n");

	sensor->reset_gpio = devm_gpiod_get_optional(dev, "reset",
						     GPIOD_OUT_HIGH);
	if (IS_ERR(sensor->reset_gpio))
		return dev_err_probe(dev, PTR_ERR(sensor->reset_gpio),
				     "failed to get reset gpio\n");

	sensor->regmap = devm_cci_regmap_init_i2c(client, 16);
	if (IS_ERR(sensor->regmap))
		return PTR_ERR(sensor->regmap);

	v4l2_i2c_subdev_init(&sensor->sd, client, &imx766_subdev_ops);

	ret = imx766_power_on(dev);
	if (ret)
		return dev_err_probe(dev, ret, "failed to power on\n");

	ret = cci_read(sensor->regmap, IMX766_REG_CHIP_ID, &id, NULL);
	if (ret) {
		dev_err_probe(dev, ret, "failed to read chip id\n");
		goto err_power_off;
	}
	if (id != IMX766_CHIP_ID) {
		ret = dev_err_probe(dev, -ENODEV,
				    "unexpected chip id 0x%04llx\n", id);
		goto err_power_off;
	}

	ret = imx766_init_controls(sensor);
	if (ret)
		goto err_power_off;

	sensor->sd.internal_ops = &imx766_internal_ops;
	sensor->sd.flags |= V4L2_SUBDEV_FL_HAS_DEVNODE;
	sensor->sd.entity.function = MEDIA_ENT_F_CAM_SENSOR;
	sensor->pad.flags = MEDIA_PAD_FL_SOURCE;

	ret = media_entity_pads_init(&sensor->sd.entity, 1, &sensor->pad);
	if (ret)
		goto err_ctrls;

	sensor->sd.state_lock = sensor->ctrls.lock;
	ret = v4l2_subdev_init_finalize(&sensor->sd);
	if (ret)
		goto err_entity;

	pm_runtime_set_active(dev);
	pm_runtime_enable(dev);

	ret = v4l2_async_register_subdev_sensor(&sensor->sd);
	if (ret)
		goto err_pm;

	pm_runtime_idle(dev);

	return 0;

err_pm:
	pm_runtime_disable(dev);
	pm_runtime_set_suspended(dev);
	v4l2_subdev_cleanup(&sensor->sd);
err_entity:
	media_entity_cleanup(&sensor->sd.entity);
err_ctrls:
	v4l2_ctrl_handler_free(&sensor->ctrls);
err_power_off:
	imx766_power_off(dev);

	return ret;
}

static void imx766_remove(struct i2c_client *client)
{
	struct v4l2_subdev *sd = i2c_get_clientdata(client);

	v4l2_async_unregister_subdev(sd);
	v4l2_subdev_cleanup(sd);
	media_entity_cleanup(&sd->entity);
	v4l2_ctrl_handler_free(sd->ctrl_handler);

	pm_runtime_disable(&client->dev);
	if (!pm_runtime_status_suspended(&client->dev)) {
		imx766_power_off(&client->dev);
		pm_runtime_set_suspended(&client->dev);
	}
}

static DEFINE_RUNTIME_DEV_PM_OPS(imx766_pm_ops, imx766_power_off,
				 imx766_power_on, NULL);

static const struct of_device_id imx766_of_match[] = {
	{ .compatible = "sony,imx766" },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, imx766_of_match);

static struct i2c_driver imx766_driver = {
	.driver = {
		.name = "imx766",
		.of_match_table = imx766_of_match,
		.pm = pm_sleep_ptr(&imx766_pm_ops),
	},
	.probe = imx766_probe,
	.remove = imx766_remove,
};
module_i2c_driver(imx766_driver);

MODULE_DESCRIPTION("Sony IMX766 image sensor driver");
MODULE_LICENSE("GPL");
