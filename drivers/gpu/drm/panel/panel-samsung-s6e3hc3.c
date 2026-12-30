// SPDX-License-Identifier: GPL-2.0-only
/*
 * Copyright (c) 2026 Omnipha
 *
 * Samsung S6E3HC3 (AMB670YF01 / AMB670YF07) 1080x2412 DSC command-mode DSI
 * panel driver for OnePlus 9 Pro 5G (LE2123, lemonadep, SM8350) and
 * realme GT 2 Pro (RMX3300/RE547F, SM8450).
 */

#include <linux/backlight.h>
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/mod_devicetable.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/regulator/consumer.h>
#include <linux/sysfs.h>

#include <drm/display/drm_dsc.h>
#include <drm/display/drm_dsc_helper.h>
#include <drm/drm_connector.h>
#include <drm/drm_crtc.h>
#include <drm/drm_mipi_dsi.h>
#include <drm/drm_modes.h>
#include <drm/drm_panel.h>

#include <video/mipi_display.h>

#define S6E3HC3_DEFAULT_BRIGHTNESS	1024
#define S6E3HC3_MAX_BRIGHTNESS		4095
#define S6E3HC3_HBM_BRIGHTNESS		0x0eff /* 3839 per reference DTBO HBM sequence */

struct s6e3hc3_desc {
	u8 dsc_version_minor;
	bool amb670yf01_ltpo_init;
	const struct drm_display_mode *modes;
	unsigned int num_modes;
};

struct s6e3hc3 {
	struct drm_panel panel;
	struct drm_connector *connector;
	struct mipi_dsi_device *dsi;
	const struct s6e3hc3_desc *desc;
	struct drm_dsc_config dsc;
	struct regulator_bulk_data *supplies;
	struct gpio_desc *reset_gpio;
	/* Serializes panel power, backlight, and HBM state */
	struct mutex lock;
	bool prepared;
	bool enabled;
	bool hbm_enabled;
	u16 saved_brightness;
};

static const struct regulator_bulk_data s6e3hc3_supplies[] = {
	{ .supply = "vddio" },
	{ .supply = "vci" },
	{ .supply = "extvdd" },
	{ .supply = "avdd" },
};

static inline struct s6e3hc3 *to_s6e3hc3(struct drm_panel *panel)
{
	return container_of(panel, struct s6e3hc3, panel);
}

static void s6e3hc3_reset(struct s6e3hc3 *ctx)
{
	gpiod_set_value_cansleep(ctx->reset_gpio, 0);
	usleep_range(10000, 11000);
	gpiod_set_value_cansleep(ctx->reset_gpio, 1);
	usleep_range(5000, 6000);
	gpiod_set_value_cansleep(ctx->reset_gpio, 0);
	usleep_range(10000, 11000);
}

static const struct drm_display_mode *
s6e3hc3_get_current_mode(struct s6e3hc3 *ctx)
{
	const struct drm_connector *connector = ctx->connector;
	const struct drm_crtc_state *crtc_state;
	unsigned int i;

	/* Fall back to the preferred (first) mode before a CRTC is attached */
	if (!connector || !connector->state || !connector->state->crtc ||
	    !connector->state->crtc->state)
		return &ctx->desc->modes[0];

	crtc_state = connector->state->crtc->state;

	for (i = 0; i < ctx->desc->num_modes; i++) {
		if (drm_mode_match(&crtc_state->mode, &ctx->desc->modes[i],
				   DRM_MODE_MATCH_TIMINGS | DRM_MODE_MATCH_CLOCK))
			return &ctx->desc->modes[i];
	}

	return &ctx->desc->modes[0];
}

static int s6e3hc3_on(struct s6e3hc3 *ctx)
{
	struct mipi_dsi_device *dsi = ctx->dsi;
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = dsi };
	const struct drm_display_mode *mode = s6e3hc3_get_current_mode(ctx);
	unsigned int refresh = drm_mode_vrefresh(mode);
	bool is_60hz = ctx->desc->amb670yf01_ltpo_init && refresh == 60;
	/* OnePlusOSS AMB670YF01 fhd_sdc_60 vs fhd_sdc_120 DCS parameters */
	u8 te_sel = is_60hz ? 0x05 : 0x02;
	u8 freq_sel = is_60hz ? 0x01 : 0x00;
	u8 hop_sel = is_60hz ? 0x00 : 0x10;
	u8 dsc_ver = (1 << 4) | (ctx->desc->dsc_version_minor & 0xf);

	dsi->mode_flags |= MIPI_DSI_MODE_LPM;

	/* Samsung S6E3HC3 PPS payload (1080x2412, 10bpc, 8bpp, DSC 1.1/1.2) */
	mipi_dsi_dcs_write_var_seq_multi(&dsi_ctx, 0x9e,
					 dsc_ver, 0x00, 0x00, 0xab, 0x30, 0x80, 0x09, 0x6c,
					 0x04, 0x38, 0x00, 0x24, 0x02, 0x1c, 0x02, 0x1c,
					 0x02, 0x00, 0x02, 0x3b, 0x00, 0x20, 0x03, 0x35,
					 0x00, 0x07, 0x00, 0x0e, 0x03, 0x34, 0x02, 0xd4,
					 0x18, 0x00, 0x10, 0xf0, 0x07, 0x10, 0x20, 0x00,
					 0x06, 0x0f, 0x0f, 0x33, 0x0e, 0x1c, 0x2a, 0x38,
					 0x46, 0x54, 0x62, 0x69, 0x70, 0x77, 0x79, 0x7b,
					 0x7d, 0x7e, 0x02, 0x02, 0x22, 0x00, 0x2a, 0x40,
					 0x2a, 0xbe, 0x3a, 0xfc, 0x3a, 0xfa, 0x3a, 0xf8,
					 0x3b, 0x38, 0x3b, 0x78, 0x3b, 0xb6, 0x4b, 0xb6,
					 0x4b, 0xf4, 0x4b, 0xf4, 0x6c, 0x34, 0x84, 0x74,
					 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x9d, 0x01);
	mipi_dsi_dcs_exit_sleep_mode_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 6);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x22, 0xb9);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb9, 0xa1, 0xb1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x3a, 0xb9);
	mipi_dsi_dcs_write_var_seq_multi(&dsi_ctx, 0xb9, te_sel);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x26, 0xb9);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb9, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x24, 0xb9);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb9, 0x21);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x38, 0xb9);
	mipi_dsi_dcs_write_var_seq_multi(&dsi_ctx, 0xb9, te_sel);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x2a, 0xb9);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb9, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_msleep(&dsi_ctx, 121);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x16, 0xf2);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf2, 0x1b, 0x50);
	if (ctx->desc->amb670yf01_ltpo_init) {
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbd, 0x21, 0x02);
		mipi_dsi_dcs_write_var_seq_multi(&dsi_ctx, 0x60, freq_sel);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x10, 0xbd);
		mipi_dsi_dcs_write_var_seq_multi(&dsi_ctx, 0xbd, hop_sel);
	} else {
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x08, 0xcb);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xcb, 0x24);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x60, 0x00);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbd, 0x23, 0x02);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x10, 0xbd);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbd, 0x00);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x16, 0xbd);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbd, 0x77);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x14, 0xbd);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbd, 0x00);
	}
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf2, 0x00, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_set_tear_on_multi(&dsi_ctx, MIPI_DSI_DCS_TEAR_MODE_VBLANK);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb9, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_set_column_address_multi(&dsi_ctx, 0, 1080 - 1);
	mipi_dsi_dcs_set_page_address_multi(&dsi_ctx, 0, 2412 - 1);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc3, 0x89);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x24, 0xc3);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc3,
				     0xfd, 0x00, 0xfd, 0x00, 0xfd, 0x00, 0xfd, 0x00,
				     0xfd, 0x00, 0xfd, 0x00, 0xfd, 0x00, 0xfd, 0x00,
				     0xfd);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x3a, 0xc3);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc3,
				     0xb0, 0x00, 0xb0, 0x00, 0xb0, 0x00, 0xb0, 0x00,
				     0xb0, 0x00, 0xb0, 0x00, 0xb0, 0x00, 0xb0, 0x00,
				     0xb0);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x50, 0xc3);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc3,
				     0x43, 0x00, 0x43, 0x00, 0x43, 0x00, 0x43, 0x00,
				     0x43, 0x00, 0x43, 0x00, 0x43, 0x00, 0x43, 0x00,
				     0x43);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x61, 0xc3);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc3,
				     0xcc, 0xcc, 0xcc, 0xcc, 0xc0, 0xfe, 0x00, 0xfe,
				     0x00, 0xfe, 0x00, 0xfe, 0x00, 0xfe, 0x00, 0xfe,
				     0x00, 0xfe, 0x00, 0xfe, 0x00, 0xfe);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x2b, 0xf6);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf6, 0x60, 0x63, 0x69);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x46, 0xf4);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf4, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x18, 0xb1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb1, 0x05);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x0d, 0x63);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x63, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x0c, 0x63);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x63, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x53, 0x28);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x55, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x52, 0x1f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x1f, 0x02);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x54, 0x1f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x1f, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	if (!dsi_ctx.accum_err && ctx->desc->amb670yf01_ltpo_init)
		dev_info(&dsi->dev, "panel mode %ux%u@%u Hz (%s)\n",
			 mode->hdisplay, mode->vdisplay, refresh,
			 is_60hz ? "fhd_sdc_60" : "fhd_sdc_120");

	return dsi_ctx.accum_err;
}

static int s6e3hc3_set_hbm_locked(struct s6e3hc3 *ctx, bool enable)
{
	struct mipi_dsi_device *dsi = ctx->dsi;
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = dsi };
	unsigned long old_flags;

	if (!ctx->enabled)
		return -ENODEV;

	if (ctx->hbm_enabled == enable)
		return 0;

	old_flags = dsi->mode_flags;
	dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;

	if (enable) {
		if (ctx->panel.backlight)
			ctx->saved_brightness = ctx->panel.backlight->props.brightness;

		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, MIPI_DCS_WRITE_CONTROL_DISPLAY, 0xe0);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, MIPI_DCS_SET_DISPLAY_BRIGHTNESS,
					     S6E3HC3_HBM_BRIGHTNESS >> 8,
					     S6E3HC3_HBM_BRIGHTNESS & 0xff);
		mipi_dsi_msleep(&dsi_ctx, 8);

		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x01, 0xbd);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbd, 0x02);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x02, 0xb9, 0x65);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x65, 0x00, 0xac, 0x00, 0xac, 0x00, 0xac);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x0c, 0x63);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x63, 0x20);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	} else {
		u16 dbv = ctx->saved_brightness;

		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, MIPI_DCS_WRITE_CONTROL_DISPLAY, 0x28);
		mipi_dsi_dcs_write_var_seq_multi(&dsi_ctx, MIPI_DCS_SET_DISPLAY_BRIGHTNESS,
						 dbv >> 8, dbv & 0xff);

		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x0c, 0x63);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x63, 0x00);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x01, 0xbd);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbd, 0x02);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x02, 0xb9, 0x65);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x65, 0x01, 0x5e, 0x01, 0x5e, 0x01, 0x5e);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	}

	dsi->mode_flags = old_flags;

	if (!dsi_ctx.accum_err) {
		ctx->hbm_enabled = enable;
		dev_info(&dsi->dev, "HBM %s (dbv=0x%04x)\n",
			 enable ? "enabled" : "disabled",
			 enable ? S6E3HC3_HBM_BRIGHTNESS : ctx->saved_brightness);
	}

	return dsi_ctx.accum_err;
}

static int s6e3hc3_prepare(struct drm_panel *panel)
{
	struct s6e3hc3 *ctx = to_s6e3hc3(panel);
	int ret;

	mutex_lock(&ctx->lock);

	ret = regulator_bulk_enable(ARRAY_SIZE(s6e3hc3_supplies), ctx->supplies);
	if (ret < 0)
		goto out_unlock;

	s6e3hc3_reset(ctx);

	ret = s6e3hc3_on(ctx);
	if (ret < 0) {
		gpiod_set_value_cansleep(ctx->reset_gpio, 1);
		regulator_bulk_disable(ARRAY_SIZE(s6e3hc3_supplies),
				       ctx->supplies);
		goto out_unlock;
	}

	ctx->prepared = true;

out_unlock:
	mutex_unlock(&ctx->lock);
	return ret;
}

static int s6e3hc3_unprepare(struct drm_panel *panel)
{
	struct s6e3hc3 *ctx = to_s6e3hc3(panel);

	mutex_lock(&ctx->lock);
	ctx->enabled = false;
	ctx->prepared = false;
	ctx->hbm_enabled = false;
	gpiod_set_value_cansleep(ctx->reset_gpio, 1);
	regulator_bulk_disable(ARRAY_SIZE(s6e3hc3_supplies), ctx->supplies);
	mutex_unlock(&ctx->lock);

	return 0;
}

static int s6e3hc3_enable(struct drm_panel *panel)
{
	struct s6e3hc3 *ctx = to_s6e3hc3(panel);
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	mutex_lock(&ctx->lock);
	ctx->dsi->mode_flags |= MIPI_DSI_MODE_LPM;
	mipi_dsi_dcs_set_display_on_multi(&dsi_ctx);
	if (!dsi_ctx.accum_err) {
		ctx->enabled = true;
		ctx->hbm_enabled = false;
	}
	mutex_unlock(&ctx->lock);

	return dsi_ctx.accum_err;
}

static int s6e3hc3_disable(struct drm_panel *panel)
{
	struct s6e3hc3 *ctx = to_s6e3hc3(panel);
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	mutex_lock(&ctx->lock);
	ctx->enabled = false;
	ctx->hbm_enabled = false;
	ctx->dsi->mode_flags |= MIPI_DSI_MODE_LPM;
	mipi_dsi_dcs_set_display_off_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 21);
	mipi_dsi_dcs_enter_sleep_mode_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 101);
	mutex_unlock(&ctx->lock);

	return dsi_ctx.accum_err;
}

static const struct drm_display_mode s6e3hc3_amb670yf01_modes[] = {
	{
		.clock = 349638,
		.hdisplay = 1080,
		.hsync_start = 1080 + 64,
		.hsync_end = 1080 + 64 + 8,
		.htotal = 1080 + 64 + 8 + 50,
		.vdisplay = 2412,
		.vsync_start = 2412 + 2,
		.vsync_end = 2412 + 2 + 2,
		.vtotal = 2412 + 2 + 2 + 8,
		.width_mm = 70,
		.height_mm = 156,
		.type = DRM_MODE_TYPE_DRIVER | DRM_MODE_TYPE_PREFERRED,
	},
	{
		.clock = 174528,
		.hdisplay = 1080,
		.hsync_start = 1080 + 64,
		.hsync_end = 1080 + 64 + 8,
		.htotal = 1080 + 64 + 8 + 48,
		.vdisplay = 2412,
		.vsync_start = 2412 + 2,
		.vsync_end = 2412 + 2 + 2,
		.vtotal = 2412 + 2 + 2 + 8,
		.width_mm = 70,
		.height_mm = 156,
		.type = DRM_MODE_TYPE_DRIVER,
	},
};

static const struct drm_display_mode s6e3hc3_amb670yf07_modes[] = {
	{
		.clock = 349638,
		.hdisplay = 1080,
		.hsync_start = 1080 + 64,
		.hsync_end = 1080 + 64 + 8,
		.htotal = 1080 + 64 + 8 + 50,
		.vdisplay = 2412,
		.vsync_start = 2412 + 2,
		.vsync_end = 2412 + 2 + 2,
		.vtotal = 2412 + 2 + 2 + 8,
		.width_mm = 70,
		.height_mm = 155,
		.type = DRM_MODE_TYPE_DRIVER | DRM_MODE_TYPE_PREFERRED,
	},
};

static const struct s6e3hc3_desc s6e3hc3_amb670yf01_desc = {
	.dsc_version_minor = 1,
	.amb670yf01_ltpo_init = true,
	.modes = s6e3hc3_amb670yf01_modes,
	.num_modes = ARRAY_SIZE(s6e3hc3_amb670yf01_modes),
};

static const struct s6e3hc3_desc s6e3hc3_amb670yf07_desc = {
	.dsc_version_minor = 2,
	.amb670yf01_ltpo_init = false,
	.modes = s6e3hc3_amb670yf07_modes,
	.num_modes = ARRAY_SIZE(s6e3hc3_amb670yf07_modes),
};

static int s6e3hc3_get_modes(struct drm_panel *panel,
			     struct drm_connector *connector)
{
	struct s6e3hc3 *ctx = to_s6e3hc3(panel);
	unsigned int i;
	int count = 0;

	for (i = 0; i < ctx->desc->num_modes; i++) {
		struct drm_display_mode *mode;

		mode = drm_mode_duplicate(connector->dev,
					  &ctx->desc->modes[i]);
		if (!mode)
			return count ? count : -ENOMEM;

		if (mode->name[0] == '\0')
			drm_mode_set_name(mode);

		drm_mode_probed_add(connector, mode);
		count++;
	}

	if (ctx->desc->modes[0].width_mm)
		connector->display_info.width_mm = ctx->desc->modes[0].width_mm;
	if (ctx->desc->modes[0].height_mm)
		connector->display_info.height_mm = ctx->desc->modes[0].height_mm;
	ctx->connector = connector;

	return count;
}

static const struct drm_panel_funcs s6e3hc3_panel_funcs = {
	.prepare = s6e3hc3_prepare,
	.unprepare = s6e3hc3_unprepare,
	.enable = s6e3hc3_enable,
	.disable = s6e3hc3_disable,
	.get_modes = s6e3hc3_get_modes,
};

static int s6e3hc3_bl_update_status(struct backlight_device *bl)
{
	struct mipi_dsi_device *dsi = bl_get_data(bl);
	struct s6e3hc3 *ctx = mipi_dsi_get_drvdata(dsi);
	u16 brightness = backlight_get_brightness(bl);
	bool is_blank = backlight_is_blank(bl);
	int ret = 0;

	mutex_lock(&ctx->lock);

	if (!is_blank)
		ctx->saved_brightness = brightness;

	if (!ctx->enabled)
		goto out_unlock;

	if (is_blank) {
		if (ctx->hbm_enabled)
			s6e3hc3_set_hbm_locked(ctx, false);
		dsi->mode_flags |= MIPI_DSI_MODE_LPM;
		ret = mipi_dsi_dcs_set_display_brightness_large(dsi, 0);
		goto out_unlock;
	}

	if (ctx->hbm_enabled)
		goto out_unlock;

	dsi->mode_flags |= MIPI_DSI_MODE_LPM;
	ret = mipi_dsi_dcs_set_display_brightness_large(dsi, brightness);

out_unlock:
	mutex_unlock(&ctx->lock);
	return ret;
}

static int s6e3hc3_bl_get_brightness(struct backlight_device *bl)
{
	struct mipi_dsi_device *dsi = bl_get_data(bl);
	struct s6e3hc3 *ctx = mipi_dsi_get_drvdata(dsi);
	int brightness;

	mutex_lock(&ctx->lock);
	if (!ctx->enabled)
		brightness = 0;
	else if (ctx->hbm_enabled)
		brightness = S6E3HC3_HBM_BRIGHTNESS;
	else
		brightness = bl->props.brightness;
	mutex_unlock(&ctx->lock);

	return brightness;
}

static const struct backlight_ops s6e3hc3_bl_ops = {
	.update_status = s6e3hc3_bl_update_status,
	.get_brightness = s6e3hc3_bl_get_brightness,
};

static ssize_t hbm_show(struct device *dev, struct device_attribute *attr,
			char *buf)
{
	struct s6e3hc3 *ctx = dev_get_drvdata(dev);
	bool enabled;

	mutex_lock(&ctx->lock);
	enabled = ctx->hbm_enabled;
	mutex_unlock(&ctx->lock);

	return sysfs_emit(buf, "%u\n", enabled ? 1 : 0);
}

static ssize_t hbm_store(struct device *dev, struct device_attribute *attr,
			 const char *buf, size_t count)
{
	struct s6e3hc3 *ctx = dev_get_drvdata(dev);
	bool enable;
	int ret;

	ret = kstrtobool(buf, &enable);
	if (ret < 0)
		return ret;

	mutex_lock(&ctx->lock);
	ret = s6e3hc3_set_hbm_locked(ctx, enable);
	mutex_unlock(&ctx->lock);

	return ret < 0 ? ret : count;
}
static DEVICE_ATTR_RW(hbm);

static ssize_t panel_state_show(struct device *dev,
				struct device_attribute *attr, char *buf)
{
	struct s6e3hc3 *ctx = dev_get_drvdata(dev);
	struct mipi_dsi_device *dsi = ctx->dsi;
	unsigned long old_flags;
	u8 rddpm = 0, rdctrld = 0, rddisbv[2] = { 0, 0 };
	int r_pm = -ENODEV, r_ctrl = -ENODEV, r_dbv = -ENODEV;
	bool prepared, enabled, hbm;
	u16 saved_bl;

	mutex_lock(&ctx->lock);
	prepared = ctx->prepared;
	enabled = ctx->enabled;
	hbm = ctx->hbm_enabled;
	saved_bl = ctx->saved_brightness;

	if (enabled) {
		old_flags = dsi->mode_flags;
		dsi->mode_flags |= MIPI_DSI_MODE_LPM;
		r_pm = mipi_dsi_dcs_read(dsi, MIPI_DCS_GET_POWER_MODE, &rddpm, 1);
		r_ctrl = mipi_dsi_dcs_read(dsi, MIPI_DCS_GET_CONTROL_DISPLAY,
					   &rdctrld, 1);
		r_dbv = mipi_dsi_dcs_read(dsi, MIPI_DCS_GET_DISPLAY_BRIGHTNESS,
					  rddisbv, 2);
		dsi->mode_flags = old_flags;
	}
	mutex_unlock(&ctx->lock);

	if (!enabled)
		return sysfs_emit(buf, "prepared=%u enabled=0 hbm=%u saved_bl=%u\n",
				  prepared ? 1 : 0, hbm ? 1 : 0, saved_bl);

	return sysfs_emit(buf,
			  "prepared=%u enabled=1 hbm=%u saved_bl=%u rddpm=0x%02x(%d) rdctrld=0x%02x(%d) rddisbv=0x%04x(%u,%d)\n",
			  prepared ? 1 : 0, hbm ? 1 : 0, saved_bl,
			  rddpm, r_pm, rdctrld, r_ctrl,
			  ((u16)rddisbv[0] << 8) | rddisbv[1],
			  ((u16)rddisbv[0] << 8) | rddisbv[1], r_dbv);
}
static DEVICE_ATTR_RO(panel_state);

static struct attribute *s6e3hc3_attrs[] = {
	&dev_attr_hbm.attr,
	&dev_attr_panel_state.attr,
	NULL,
};
ATTRIBUTE_GROUPS(s6e3hc3);

static struct backlight_device *
s6e3hc3_create_backlight(struct mipi_dsi_device *dsi)
{
	struct device *dev = &dsi->dev;
	const struct backlight_properties props = {
		.type = BACKLIGHT_RAW,
		.brightness = S6E3HC3_DEFAULT_BRIGHTNESS,
		.max_brightness = S6E3HC3_MAX_BRIGHTNESS,
	};

	return devm_backlight_device_register(dev, dev_name(dev), dev, dsi,
					      &s6e3hc3_bl_ops, &props);
}

static int s6e3hc3_probe(struct mipi_dsi_device *dsi)
{
	struct device *dev = &dsi->dev;
	struct s6e3hc3 *ctx;
	int ret;

	ctx = devm_drm_panel_alloc(dev, struct s6e3hc3, panel,
				   &s6e3hc3_panel_funcs,
				   DRM_MODE_CONNECTOR_DSI);
	if (IS_ERR(ctx))
		return PTR_ERR(ctx);

	ctx->desc = of_device_get_match_data(dev);
	if (!ctx->desc)
		ctx->desc = &s6e3hc3_amb670yf01_desc;

	ret = devm_regulator_bulk_get_const(dev, ARRAY_SIZE(s6e3hc3_supplies),
					    s6e3hc3_supplies, &ctx->supplies);
	if (ret < 0)
		return dev_err_probe(dev, ret, "Failed to get regulators\n");

	ctx->reset_gpio = devm_gpiod_get(dev, "reset", GPIOD_OUT_LOW);
	if (IS_ERR(ctx->reset_gpio))
		return dev_err_probe(dev, PTR_ERR(ctx->reset_gpio),
				     "Failed to get reset-gpios\n");

	ctx->dsi = dsi;
	mutex_init(&ctx->lock);
	ctx->saved_brightness = S6E3HC3_DEFAULT_BRIGHTNESS;
	mipi_dsi_set_drvdata(dsi, ctx);

	dsi->lanes = 4;
	dsi->format = MIPI_DSI_FMT_RGB888;
	dsi->mode_flags = MIPI_DSI_MODE_LPM | MIPI_DSI_CLOCK_NON_CONTINUOUS |
			  MIPI_DSI_MODE_DSC_ALL_SLICES_IN_PKT;

	ctx->panel.prepare_prev_first = true;
	ctx->panel.backlight = s6e3hc3_create_backlight(dsi);
	if (IS_ERR(ctx->panel.backlight))
		return dev_err_probe(dev, PTR_ERR(ctx->panel.backlight),
				     "Failed to create backlight\n");

	drm_panel_add(&ctx->panel);

	dsi->dsc = &ctx->dsc;
	ctx->dsc.dsc_version_major = 1;
	ctx->dsc.dsc_version_minor = ctx->desc->dsc_version_minor;
	ctx->dsc.slice_height = 36;
	ctx->dsc.slice_width = 540;
	ctx->dsc.slice_count = 1080 / ctx->dsc.slice_width;
	ctx->dsc.bits_per_component = 10;
	ctx->dsc.bits_per_pixel = 8 << 4;
	ctx->dsc.block_pred_enable = true;
	/*
	 * Both AMB670YF01 (DSC 1.1 SCR1, qcom,mdss-dsc-scr-version = <1>) and
	 * AMB670YF07 (DSC 1.2) use the DSC 1.2 4:4:4 RC range table and
	 * first_line_bpg_offset = 14 (0x0e) in their 0x9e PPS payload.
	 */
	ret = drm_dsc_setup_rc_params(&ctx->dsc, DRM_DSC_1_2_444);
	if (ret < 0) {
		drm_panel_remove(&ctx->panel);
		return dev_err_probe(dev, ret, "Failed to setup DSC RC params\n");
	}
	ctx->dsc.first_line_bpg_offset = 14;

	ret = devm_mipi_dsi_attach(dev, dsi);
	if (ret < 0) {
		drm_panel_remove(&ctx->panel);
		return dev_err_probe(dev, ret,
				     "Failed to attach to DSI host\n");
	}

	return 0;
}

static void s6e3hc3_remove(struct mipi_dsi_device *dsi)
{
	struct s6e3hc3 *ctx = mipi_dsi_get_drvdata(dsi);

	drm_panel_remove(&ctx->panel);
}

static const struct of_device_id s6e3hc3_of_match[] = {
	{ .compatible = "samsung,s6e3hc3-amb670yf01", .data = &s6e3hc3_amb670yf01_desc },
	{ .compatible = "samsung,s6e3hc3-amb670yf07", .data = &s6e3hc3_amb670yf07_desc },
	{ .compatible = "samsung,s6e3hc3", .data = &s6e3hc3_amb670yf01_desc },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, s6e3hc3_of_match);

static struct mipi_dsi_driver s6e3hc3_driver = {
	.probe = s6e3hc3_probe,
	.remove = s6e3hc3_remove,
	.driver = {
		.name = "panel-samsung-s6e3hc3",
		.of_match_table = s6e3hc3_of_match,
		.dev_groups = s6e3hc3_groups,
	},
};
module_mipi_dsi_driver(s6e3hc3_driver);

MODULE_DESCRIPTION("DRM driver for Samsung S6E3HC3 DSI command mode panel");
MODULE_LICENSE("GPL");
