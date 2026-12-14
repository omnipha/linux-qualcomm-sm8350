// SPDX-License-Identifier: GPL-2.0-only
/*
 * STMicroelectronics FingerTipS FTM5 (FTS v5.21) SPI touchscreen driver
 *
 * Copyright (c) 2026 Omnipha
 *
 * Based on the STMicroelectronics FTS v5.21 SPI protocol reference.
 * Note: Upstream stmfts.c supports older FTM3/FTM4 controllers over I2C only
 * and uses incompatible opcodes/event IDs, so FTM5 SPI devices require this
 * dedicated SPI driver.
 */

#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/input.h>
#include <linux/input/mt.h>
#include <linux/input/touchscreen.h>
#include <linux/interrupt.h>
#include <linux/irq.h>
#include <linux/mod_devicetable.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/pm.h>
#include <linux/property.h>
#include <linux/regulator/consumer.h>
#include <linux/spi/spi.h>
#include <linux/sysfs.h>
#include <linux/unaligned.h>

#define STMFTS_DEV_NAME			"stmfts_spi"
#define STMFTS_SPI_MAX_FREQ_HZ		12000000
#define STMFTS_SPI_DEFAULT_FREQ_HZ	7000000
#define STMFTS_SPI_DELAY_US		10
#define STMFTS_SPI_BUF_SIZE		512

#define STMFTS_MAX_FINGERS		10
#define STMFTS_EVENT_SIZE		8
#define STMFTS_FIFO_DEPTH		32

/* SPI opcodes */
#define STMFTS_CMD_FIFO_READALL		0x87
#define STMFTS_CMD_SCAN_MODE		0xA0
#define STMFTS_CMD_SYSTEM		0xA4
#define STMFTS_CMD_FRAMEBUFFER_R	0xA7
#define STMFTS_CMD_HW_REG_W		0xFA
#define STMFTS_CMD_HW_REG_R		0xFB

/* Scan mode arguments */
#define STMFTS_SCAN_MODE_ACTIVE		0x00
#define STMFTS_SCAN_MODE_LOW_POWER	0x01
#define STMFTS_ACTIVE_OFF		0x00
#define STMFTS_ACTIVE_MULTI_TOUCH	0x01

/* System command arguments */
#define STMFTS_SYS_CMD_SPECIAL		0x00
#define STMFTS_SPECIAL_FIFO_FLUSH	0x01
#define STMFTS_SYS_CMD_LOAD_DATA	0x06
#define STMFTS_LOAD_SYS_INFO		0x01

/* Hardware register addresses (32-bit BE) */
#define STMFTS_ADDR_DCHIP_ID		0x20000000
#define STMFTS_ADDR_DCHIP_FW_VER	0x20000004
#define STMFTS_ADDR_SYSTEM_RESET	0x20000024
#define STMFTS_ADDR_ICR			0x2000002D
#define STMFTS_ADDR_GPIO_DIR		0x20000032
#define STMFTS_ADDR_GPIO_PULLUP		0x20000034
#define STMFTS_ADDR_GPIO_CFG0		0x2000003D
#define STMFTS_ADDR_GPIO_CFG2		0x2000003F

#define STMFTS_DCHIP_ID_0		0x36
#define STMFTS_DCHIP_ID_1		0x39
#define STMFTS_SPI4_MASK		0x02

/* System Info framebuffer layout */
#define STMFTS_SYS_INFO_SIZE		208
#define STMFTS_HEADER_SIGNATURE		0xA5
#define STMFTS_OFF_CHIP0_VER		8
#define STMFTS_OFF_CHIP0_ID		10
#define STMFTS_OFF_FW_VER		16
#define STMFTS_OFF_SVN_REV		18
#define STMFTS_OFF_CFG_VER		20
#define STMFTS_OFF_CFG_PROJECT_ID	22
#define STMFTS_OFF_CX_VER		24
#define STMFTS_OFF_SCR_RES_X		80
#define STMFTS_OFF_SCR_RES_Y		82
#define STMFTS_OFF_SCR_TX_LEN		84
#define STMFTS_OFF_SCR_RX_LEN		85

/* FTM5 FIFO event IDs */
#define STMFTS_EVT_NOEVENT		0x00
#define STMFTS_EVT_CONTROLLER_READY	0x03
#define STMFTS_EVT_ENTER_POINT		0x13
#define STMFTS_EVT_MOTION_POINT		0x23
#define STMFTS_EVT_LEAVE_POINT		0x33
#define STMFTS_EVT_STATUS_UPDATE	0x43
#define STMFTS_EVT_USER_REPORT		0x53
#define STMFTS_EVT_DEBUG		0xE3
#define STMFTS_EVT_ERROR		0xF3

#define STMFTS_EVT_STATUS_ECHO		0x01
#define STMFTS_EVT_ERROR_WATCHDOG	0x06
#define STMFTS_EVT_ERROR_ESD		0xF0

#define STMFTS_TOUCH_TYPE_FINGER	0x01
#define STMFTS_TOUCH_TYPE_GLOVE		0x02
#define STMFTS_TOUCH_TYPE_PALM		0x04

struct stmfts_spi {
	struct spi_device *spi;
	struct input_dev *input;
	struct touchscreen_properties prop;
	struct gpio_desc *reset_gpio;
	struct regulator_bulk_data supplies[2];
	struct regulator *avddold;
	char phys[32];

	/* Serializes SPI transactions on shared DMA bounce buffers */
	struct mutex bus_lock;
	u8 *tx_buf;
	u8 *rx_buf;

	u8 chip_id[2];
	u16 hw_fw_ver;
	u16 fw_ver;
	u16 svn_rev;
	u16 cfg_ver;
	u16 cfg_project_id;
	u16 cx_ver;
	u16 scr_res_x;
	u16 scr_res_y;
	u8 scr_tx_len;
	u8 scr_rx_len;
	bool suspended;
};

static int stmfts_spi_write(struct stmfts_spi *ts, const u8 *cmd, size_t len)
{
	struct spi_transfer xfer = {
		.tx_buf = ts->tx_buf,
		.len = len,
		.delay = {
			.value = STMFTS_SPI_DELAY_US,
			.unit = SPI_DELAY_UNIT_USECS,
		},
	};
	int ret;

	if (len > STMFTS_SPI_BUF_SIZE)
		return -EINVAL;

	mutex_lock(&ts->bus_lock);
	memcpy(ts->tx_buf, cmd, len);
	ret = spi_sync_transfer(ts->spi, &xfer, 1);
	mutex_unlock(&ts->bus_lock);

	return ret;
}

static int stmfts_spi_write_read(struct stmfts_spi *ts, const u8 *cmd,
				 size_t cmd_len, u8 *out, size_t out_len,
				 size_t dummy_len)
{
	size_t total = cmd_len + dummy_len + out_len;
	struct spi_transfer xfer = {
		.tx_buf = ts->tx_buf,
		.rx_buf = ts->rx_buf,
		.len = total,
		.delay = {
			.value = STMFTS_SPI_DELAY_US,
			.unit = SPI_DELAY_UNIT_USECS,
		},
	};
	int ret;

	if (total > STMFTS_SPI_BUF_SIZE)
		return -EINVAL;

	mutex_lock(&ts->bus_lock);
	memset(ts->tx_buf, 0, total);
	memcpy(ts->tx_buf, cmd, cmd_len);
	ret = spi_sync_transfer(ts->spi, &xfer, 1);
	if (!ret)
		memcpy(out, ts->rx_buf + cmd_len + dummy_len, out_len);
	mutex_unlock(&ts->bus_lock);

	return ret;
}

static int stmfts_read_hw_reg(struct stmfts_spi *ts, u32 addr, u8 *out,
			      size_t len)
{
	u8 cmd[5] = {
		STMFTS_CMD_HW_REG_R,
		(addr >> 24) & 0xFF,
		(addr >> 16) & 0xFF,
		(addr >> 8) & 0xFF,
		addr & 0xFF,
	};

	return stmfts_spi_write_read(ts, cmd, sizeof(cmd), out, len, 1);
}

static int stmfts_write_hw_reg_u8(struct stmfts_spi *ts, u32 addr, u8 val)
{
	u8 cmd[6] = {
		STMFTS_CMD_HW_REG_W,
		(addr >> 24) & 0xFF,
		(addr >> 16) & 0xFF,
		(addr >> 8) & 0xFF,
		addr & 0xFF,
		val,
	};

	return stmfts_spi_write(ts, cmd, sizeof(cmd));
}

static int stmfts_read_fifo(struct stmfts_spi *ts, u8 *buf, size_t n_events)
{
	u8 cmd = STMFTS_CMD_FIFO_READALL;

	return stmfts_spi_write_read(ts, &cmd, 1, buf,
				     n_events * STMFTS_EVENT_SIZE, 1);
}

static int stmfts_read_framebuffer(struct stmfts_spi *ts, u16 offset, u8 *out,
				   size_t len)
{
	u8 cmd[3] = {
		STMFTS_CMD_FRAMEBUFFER_R,
		(offset >> 8) & 0xFF,
		offset & 0xFF,
	};

	return stmfts_spi_write_read(ts, cmd, sizeof(cmd), out, len, 1);
}

static int stmfts_set_scan_mode(struct stmfts_spi *ts, u8 mode, u8 settings)
{
	u8 cmd[3] = { STMFTS_CMD_SCAN_MODE, mode, settings };
	size_t len = (mode == STMFTS_SCAN_MODE_LOW_POWER) ? 2 : 3;

	return stmfts_spi_write(ts, cmd, len);
}

static int stmfts_poll_event(struct stmfts_spi *ts, u8 event_id, u8 *evt_out,
			     unsigned int timeout_ms)
{
	unsigned long deadline = jiffies + msecs_to_jiffies(timeout_ms);
	u8 evt[STMFTS_EVENT_SIZE];
	int ret;

	do {
		ret = stmfts_read_fifo(ts, evt, 1);
		if (ret)
			return ret;

		if (evt[0] == event_id) {
			if (evt_out)
				memcpy(evt_out, evt, sizeof(evt));
			return 0;
		}

		usleep_range(10000, 12000);
	} while (time_before(jiffies, deadline));

	return -ETIMEDOUT;
}

static int stmfts_set_spi4_mode(struct stmfts_spi *ts)
{
	static const struct {
		u32 addr;
		u8 val;
	} seq[] = {
		{ STMFTS_ADDR_GPIO_DIR, 0x10 },
		{ STMFTS_ADDR_GPIO_PULLUP, 0x02 },
		{ STMFTS_ADDR_GPIO_CFG2, 0x07 },
		{ STMFTS_ADDR_GPIO_CFG0, 0x30 },
		{ STMFTS_ADDR_ICR, STMFTS_SPI4_MASK },
	};
	int i, ret;

	for (i = 0; i < ARRAY_SIZE(seq); i++) {
		ret = stmfts_write_hw_reg_u8(ts, seq[i].addr, seq[i].val);
		if (ret)
			return ret;
	}

	return 0;
}

static int stmfts_hw_reset(struct stmfts_spi *ts)
{
	int ret;

	if (ts->reset_gpio) {
		gpiod_set_value_cansleep(ts->reset_gpio, 1);
		usleep_range(10000, 12000);
		gpiod_set_value_cansleep(ts->reset_gpio, 0);
	} else {
		ret = stmfts_write_hw_reg_u8(ts, STMFTS_ADDR_SYSTEM_RESET, 0x80);
		if (ret)
			return ret;
	}

	ret = stmfts_poll_event(ts, STMFTS_EVT_CONTROLLER_READY, NULL, 500);
	if (ret == -ETIMEDOUT) {
		/*
		 * Fall back to explicit 4-wire SPI GPIO/ICR configuration if the
		 * controller powered up in default 3-wire SPI mode.
		 */
		ret = stmfts_set_spi4_mode(ts);
		if (ret)
			return ret;
		usleep_range(10000, 12000);
	}

	return ret;
}

static int stmfts_read_sysinfo(struct stmfts_spi *ts)
{
	u8 buf[STMFTS_SYS_INFO_SIZE];
	int attempt, ret;

	for (attempt = 0; attempt < 2; attempt++) {
		ret = stmfts_read_framebuffer(ts, 0x0000, buf, sizeof(buf));
		if (ret)
			return ret;

		if (buf[0] == STMFTS_HEADER_SIGNATURE &&
		    buf[1] == STMFTS_LOAD_SYS_INFO) {
			ts->fw_ver = get_unaligned_le16(&buf[STMFTS_OFF_FW_VER]);
			ts->svn_rev = get_unaligned_le16(&buf[STMFTS_OFF_SVN_REV]);
			ts->cfg_ver = get_unaligned_le16(&buf[STMFTS_OFF_CFG_VER]);
			ts->cfg_project_id =
				get_unaligned_le16(&buf[STMFTS_OFF_CFG_PROJECT_ID]);
			ts->cx_ver = get_unaligned_le16(&buf[STMFTS_OFF_CX_VER]);
			ts->scr_res_x =
				get_unaligned_le16(&buf[STMFTS_OFF_SCR_RES_X]);
			ts->scr_res_y =
				get_unaligned_le16(&buf[STMFTS_OFF_SCR_RES_Y]);
			ts->scr_tx_len = buf[STMFTS_OFF_SCR_TX_LEN];
			ts->scr_rx_len = buf[STMFTS_OFF_SCR_RX_LEN];
			return 0;
		}

		if (attempt == 0) {
			u8 cmd[3] = {
				STMFTS_CMD_SYSTEM,
				STMFTS_SYS_CMD_LOAD_DATA,
				STMFTS_LOAD_SYS_INFO,
			};

			ret = stmfts_spi_write(ts, cmd, sizeof(cmd));
			if (ret)
				return ret;
			msleep(30);
		}
	}

	dev_warn(&ts->spi->dev,
		 "unexpected SysInfo header %02x %02x, using HW FW version\n",
		 buf[0], buf[1]);
	return 0;
}

static void stmfts_flush_fifo(struct stmfts_spi *ts)
{
	u8 cmd[3] = {
		STMFTS_CMD_SYSTEM,
		STMFTS_SYS_CMD_SPECIAL,
		STMFTS_SPECIAL_FIFO_FLUSH,
	};
	u8 evt[STMFTS_EVENT_SIZE];
	int i;

	stmfts_spi_write(ts, cmd, sizeof(cmd));
	usleep_range(5000, 7000);

	for (i = 0; i < STMFTS_FIFO_DEPTH; i++) {
		if (stmfts_read_fifo(ts, evt, 1))
			break;
		if (evt[0] == STMFTS_EVT_NOEVENT)
			break;
	}
}

static int stmfts_start_scanning(struct stmfts_spi *ts)
{
	int ret;

	ret = stmfts_set_scan_mode(ts, STMFTS_SCAN_MODE_ACTIVE,
				   STMFTS_ACTIVE_OFF);
	if (ret)
		return ret;
	msleep(20);

	ret = stmfts_set_scan_mode(ts, STMFTS_SCAN_MODE_ACTIVE,
				   STMFTS_ACTIVE_MULTI_TOUCH);
	if (ret)
		return ret;

	stmfts_flush_fifo(ts);
	return 0;
}

static void stmfts_release_all_touches(struct stmfts_spi *ts)
{
	int slot;

	for (slot = 0; slot < STMFTS_MAX_FINGERS; slot++) {
		input_mt_slot(ts->input, slot);
		input_mt_report_slot_state(ts->input, MT_TOOL_FINGER, false);
	}
	input_mt_sync_frame(ts->input);
	input_sync(ts->input);
}

static void stmfts_handle_pointer_event(struct stmfts_spi *ts, const u8 *evt,
					bool down)
{
	u8 touch_type = evt[1] & 0x0F;
	u8 touch_id = (evt[1] & 0xF0) >> 4;
	unsigned int max_x = ts->prop.max_x ? ts->prop.max_x + 1 : 1440;
	unsigned int max_y = ts->prop.max_y ? ts->prop.max_y + 1 : 3200;
	int x, y, major, minor, angle;

	if (touch_id >= STMFTS_MAX_FINGERS)
		return;

	switch (touch_type) {
	case STMFTS_TOUCH_TYPE_FINGER:
	case STMFTS_TOUCH_TYPE_GLOVE:
	case STMFTS_TOUCH_TYPE_PALM:
		break;
	default:
		return;
	}

	input_mt_slot(ts->input, touch_id);
	if (!down) {
		input_mt_report_slot_state(ts->input, MT_TOOL_FINGER, false);
		return;
	}

	x = ((evt[3] & 0x0F) << 8) | evt[2];
	y = (evt[4] << 4) | ((evt[3] & 0xF0) >> 4);
	x = clamp_val(x, 0, max_x - 1);
	y = clamp_val(y, 0, max_y - 1);

	angle = (s8)evt[5];
	major = (((evt[0] & 0x0C) << 2) | ((evt[6] & 0xF0) >> 4)) * 16;
	minor = (((evt[7] & 0xC0) >> 2) | (evt[6] & 0x0F)) * 16;

	input_mt_report_slot_state(ts->input, MT_TOOL_FINGER, true);
	touchscreen_report_pos(ts->input, &ts->prop, x, y, true);
	input_report_abs(ts->input, ABS_MT_TOUCH_MAJOR, major);
	input_report_abs(ts->input, ABS_MT_TOUCH_MINOR, minor);
	input_report_abs(ts->input, ABS_MT_ORIENTATION, angle);
}

static irqreturn_t stmfts_spi_irq_handler(int irq, void *data)
{
	struct stmfts_spi *ts = data;
	u8 fifo[STMFTS_EVENT_SIZE * STMFTS_FIFO_DEPTH];
	u8 remaining;
	int i, ret;
	bool touch_dirty = false;

	ret = stmfts_read_fifo(ts, fifo, 1);
	if (ret) {
		dev_err_ratelimited(&ts->spi->dev,
				    "FIFO header read failed: %d\n", ret);
		return IRQ_HANDLED;
	}

	if (fifo[0] == STMFTS_EVT_NOEVENT)
		return IRQ_HANDLED;

	remaining = min_t(u8, fifo[7] & 0x1F, STMFTS_FIFO_DEPTH - 1);
	if (remaining) {
		ret = stmfts_read_fifo(ts, &fifo[STMFTS_EVENT_SIZE], remaining);
		if (ret) {
			dev_err_ratelimited(&ts->spi->dev,
					    "FIFO drain (%u) failed: %d\n",
					    remaining, ret);
			return IRQ_HANDLED;
		}
	}

	for (i = 0; i <= remaining; i++) {
		const u8 *evt = &fifo[i * STMFTS_EVENT_SIZE];

		if (evt[0] == STMFTS_EVT_NOEVENT)
			break;

		switch (evt[0]) {
		case STMFTS_EVT_ENTER_POINT:
		case STMFTS_EVT_MOTION_POINT:
			stmfts_handle_pointer_event(ts, evt, true);
			touch_dirty = true;
			break;
		case STMFTS_EVT_LEAVE_POINT:
			stmfts_handle_pointer_event(ts, evt, false);
			touch_dirty = true;
			break;
		case STMFTS_EVT_CONTROLLER_READY:
			dev_info(&ts->spi->dev,
				 "controller reset event received\n");
			stmfts_release_all_touches(ts);
			stmfts_set_scan_mode(ts, STMFTS_SCAN_MODE_ACTIVE,
					     STMFTS_ACTIVE_MULTI_TOUCH);
			break;
		case STMFTS_EVT_ERROR:
			dev_warn_ratelimited(&ts->spi->dev,
					     "controller error event: %8ph\n",
					     evt);
			if (evt[1] == STMFTS_EVT_ERROR_ESD ||
			    evt[1] == STMFTS_EVT_ERROR_WATCHDOG) {
				stmfts_release_all_touches(ts);
				stmfts_hw_reset(ts);
				stmfts_start_scanning(ts);
			}
			break;
		case STMFTS_EVT_STATUS_UPDATE:
		case STMFTS_EVT_USER_REPORT:
		case STMFTS_EVT_DEBUG:
			dev_dbg(&ts->spi->dev, "event %8ph\n", evt);
			break;
		default:
			dev_dbg(&ts->spi->dev, "unhandled event %8ph\n", evt);
			break;
		}
	}

	if (touch_dirty) {
		input_mt_sync_frame(ts->input);
		input_sync(ts->input);
	}

	return IRQ_HANDLED;
}

static int stmfts_power_on(struct stmfts_spi *ts)
{
	int ret;

	ret = regulator_bulk_enable(ARRAY_SIZE(ts->supplies), ts->supplies);
	if (ret)
		return ret;

	if (ts->avddold) {
		ret = regulator_enable(ts->avddold);
		if (ret) {
			regulator_bulk_disable(ARRAY_SIZE(ts->supplies),
					       ts->supplies);
			return ret;
		}
	}

	usleep_range(5000, 6000);
	return 0;
}

static void stmfts_power_off(void *data)
{
	struct stmfts_spi *ts = data;

	if (ts->reset_gpio)
		gpiod_set_value_cansleep(ts->reset_gpio, 1);

	if (ts->avddold)
		regulator_disable(ts->avddold);

	regulator_bulk_disable(ARRAY_SIZE(ts->supplies), ts->supplies);
}

static ssize_t chip_id_show(struct device *dev, struct device_attribute *attr,
			    char *buf)
{
	struct stmfts_spi *ts = dev_get_drvdata(dev);

	return sysfs_emit(buf, "0x%02x%02x\n", ts->chip_id[0], ts->chip_id[1]);
}
static DEVICE_ATTR_RO(chip_id);

static ssize_t fw_version_show(struct device *dev,
			       struct device_attribute *attr, char *buf)
{
	struct stmfts_spi *ts = dev_get_drvdata(dev);

	return sysfs_emit(buf, "0x%04x (hw 0x%04x, svn 0x%04x)\n",
			  ts->fw_ver, ts->hw_fw_ver, ts->svn_rev);
}
static DEVICE_ATTR_RO(fw_version);

static ssize_t cfg_version_show(struct device *dev,
				struct device_attribute *attr, char *buf)
{
	struct stmfts_spi *ts = dev_get_drvdata(dev);

	return sysfs_emit(buf, "0x%04x (project 0x%04x, cx 0x%04x)\n",
			  ts->cfg_ver, ts->cfg_project_id, ts->cx_ver);
}
static DEVICE_ATTR_RO(cfg_version);

static ssize_t resolution_show(struct device *dev,
			       struct device_attribute *attr, char *buf)
{
	struct stmfts_spi *ts = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%ux%u (tx=%u rx=%u)\n",
			  ts->scr_res_x, ts->scr_res_y,
			  ts->scr_tx_len, ts->scr_rx_len);
}
static DEVICE_ATTR_RO(resolution);

static struct attribute *stmfts_spi_attrs[] = {
	&dev_attr_chip_id.attr,
	&dev_attr_fw_version.attr,
	&dev_attr_cfg_version.attr,
	&dev_attr_resolution.attr,
	NULL,
};
ATTRIBUTE_GROUPS(stmfts_spi);

static int stmfts_spi_probe(struct spi_device *spi)
{
	struct device *dev = &spi->dev;
	struct stmfts_spi *ts;
	u8 fw_buf[2];
	int ret;

	if (!spi->irq)
		return dev_err_probe(dev, -EINVAL, "missing SPI touch IRQ\n");

	spi->mode = SPI_MODE_0;
	spi->bits_per_word = 8;
	if (!spi->max_speed_hz || spi->max_speed_hz > STMFTS_SPI_MAX_FREQ_HZ)
		spi->max_speed_hz = STMFTS_SPI_DEFAULT_FREQ_HZ;

	ret = spi_setup(spi);
	if (ret)
		return dev_err_probe(dev, ret, "spi_setup failed\n");

	ts = devm_kzalloc(dev, sizeof(*ts), GFP_KERNEL);
	if (!ts)
		return -ENOMEM;

	ts->tx_buf = devm_kzalloc(dev, STMFTS_SPI_BUF_SIZE, GFP_KERNEL);
	ts->rx_buf = devm_kzalloc(dev, STMFTS_SPI_BUF_SIZE, GFP_KERNEL);
	if (!ts->tx_buf || !ts->rx_buf)
		return -ENOMEM;

	ts->spi = spi;
	mutex_init(&ts->bus_lock);
	dev_set_drvdata(dev, ts);

	ts->supplies[0].supply = "vdd";
	ts->supplies[1].supply = "avdd";
	ret = devm_regulator_bulk_get(dev, ARRAY_SIZE(ts->supplies),
				      ts->supplies);
	if (ret)
		return dev_err_probe(dev, ret, "failed to get regulators\n");

	ts->avddold = devm_regulator_get_optional(dev, "avddold");
	if (IS_ERR(ts->avddold)) {
		if (PTR_ERR(ts->avddold) != -ENODEV)
			return dev_err_probe(dev, PTR_ERR(ts->avddold),
					     "failed to get optional avddold\n");
		ts->avddold = NULL;
	}

	ts->reset_gpio = devm_gpiod_get_optional(dev, "reset", GPIOD_OUT_HIGH);
	if (IS_ERR(ts->reset_gpio))
		return dev_err_probe(dev, PTR_ERR(ts->reset_gpio),
				     "failed to get reset GPIO\n");

	ret = stmfts_power_on(ts);
	if (ret)
		return dev_err_probe(dev, ret, "failed to power on touch IC\n");

	ret = devm_add_action_or_reset(dev, stmfts_power_off, ts);
	if (ret)
		return ret;

	ret = stmfts_hw_reset(ts);
	if (ret)
		return dev_err_probe(dev, ret, "controller reset failed\n");

	ret = stmfts_read_hw_reg(ts, STMFTS_ADDR_DCHIP_ID, ts->chip_id,
				 sizeof(ts->chip_id));
	if (ret)
		return dev_err_probe(dev, ret, "chip ID read failed\n");

	if (ts->chip_id[0] != STMFTS_DCHIP_ID_0 ||
	    ts->chip_id[1] != STMFTS_DCHIP_ID_1)
		return dev_err_probe(dev, -ENODEV,
				     "unexpected FTS chip ID %02x %02x\n",
				     ts->chip_id[0], ts->chip_id[1]);

	ret = stmfts_read_hw_reg(ts, STMFTS_ADDR_DCHIP_FW_VER, fw_buf,
				 sizeof(fw_buf));
	if (ret)
		return dev_err_probe(dev, ret, "HW FW version read failed\n");
	ts->hw_fw_ver = get_unaligned_le16(fw_buf);

	ret = stmfts_read_sysinfo(ts);
	if (ret)
		return dev_err_probe(dev, ret, "SysInfo read failed\n");

	ts->input = devm_input_allocate_device(dev);
	if (!ts->input)
		return -ENOMEM;

	snprintf(ts->phys, sizeof(ts->phys), "%s/input0", dev_name(dev));
	ts->input->name = STMFTS_DEV_NAME;
	ts->input->phys = ts->phys;
	ts->input->id.bustype = BUS_SPI;
	ts->input->id.vendor = 0x0483;
	ts->input->id.product = (ts->chip_id[0] << 8) | ts->chip_id[1];
	ts->input->id.version = ts->fw_ver ?: ts->hw_fw_ver;

	input_set_abs_params(ts->input, ABS_MT_POSITION_X, 0, 1440 - 1, 0, 0);
	input_set_abs_params(ts->input, ABS_MT_POSITION_Y, 0, 3200 - 1, 0, 0);
	touchscreen_parse_properties(ts->input, true, &ts->prop);

	input_set_abs_params(ts->input, ABS_MT_TOUCH_MAJOR, 0,
			     ts->prop.max_x ?: (1440 - 1), 0, 0);
	input_set_abs_params(ts->input, ABS_MT_TOUCH_MINOR, 0,
			     ts->prop.max_y ?: (3200 - 1), 0, 0);
	input_set_abs_params(ts->input, ABS_MT_ORIENTATION, -90, 90, 0, 0);

	ret = input_mt_init_slots(ts->input, STMFTS_MAX_FINGERS,
				  INPUT_MT_DIRECT);
	if (ret)
		return ret;

	input_set_drvdata(ts->input, ts);
	ret = input_register_device(ts->input);
	if (ret)
		return ret;

	ret = stmfts_start_scanning(ts);
	if (ret)
		return dev_err_probe(dev, ret, "failed to enable touch scan\n");

	ret = devm_request_threaded_irq(dev, spi->irq, NULL,
					stmfts_spi_irq_handler, IRQF_ONESHOT,
					dev_name(dev), ts);
	if (ret)
		return dev_err_probe(dev, ret, "failed to request IRQ %d\n",
				     spi->irq);

	dev_info(dev,
		 "ST FTS5 SPI chip_id=0x%02x%02x fw=0x%04x(hw 0x%04x) cfg=0x%04x proj=0x%04x res=%ux%u irq=%d freq=%u\n",
		 ts->chip_id[0], ts->chip_id[1], ts->fw_ver, ts->hw_fw_ver,
		 ts->cfg_ver, ts->cfg_project_id,
		 ts->scr_res_x, ts->scr_res_y, spi->irq, spi->max_speed_hz);

	return 0;
}

static int stmfts_spi_suspend(struct device *dev)
{
	struct stmfts_spi *ts = dev_get_drvdata(dev);

	if (ts->suspended)
		return 0;

	disable_irq(ts->spi->irq);
	stmfts_set_scan_mode(ts, STMFTS_SCAN_MODE_ACTIVE, STMFTS_ACTIVE_OFF);
	stmfts_release_all_touches(ts);
	ts->suspended = true;

	return 0;
}

static int stmfts_spi_resume(struct device *dev)
{
	struct stmfts_spi *ts = dev_get_drvdata(dev);
	int ret;

	if (!ts->suspended)
		return 0;

	ret = stmfts_start_scanning(ts);
	if (ret)
		dev_warn(dev, "failed to re-enable touch scan on resume: %d\n",
			 ret);

	ts->suspended = false;
	enable_irq(ts->spi->irq);

	return 0;
}

static DEFINE_SIMPLE_DEV_PM_OPS(stmfts_spi_pm_ops,
				stmfts_spi_suspend, stmfts_spi_resume);

static const struct of_device_id stmfts_spi_of_match[] = {
	{ .compatible = "st,ftm5-spi" },
	{}
};
MODULE_DEVICE_TABLE(of, stmfts_spi_of_match);

static const struct spi_device_id stmfts_spi_id[] = {
	{ "ftm5-spi", 0 },
	{}
};
MODULE_DEVICE_TABLE(spi, stmfts_spi_id);

static struct spi_driver stmfts_spi_driver = {
	.driver = {
		.name = STMFTS_DEV_NAME,
		.of_match_table = stmfts_spi_of_match,
		.dev_groups = stmfts_spi_groups,
		.pm = pm_ptr(&stmfts_spi_pm_ops),
	},
	.probe = stmfts_spi_probe,
	.id_table = stmfts_spi_id,
};
module_spi_driver(stmfts_spi_driver);

MODULE_AUTHOR("Omnipha <hello@omnipha.org>");
MODULE_DESCRIPTION("STMicroelectronics FTM5 (FTS v5.21) SPI touchscreen driver");
MODULE_LICENSE("GPL");
