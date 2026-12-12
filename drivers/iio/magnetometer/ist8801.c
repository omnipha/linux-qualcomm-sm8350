// SPDX-License-Identifier: GPL-2.0-only
/*
 * iSentek IST8801 / MagnaChip MXM1120 I2C 1-axis Hall-effect sensor driver
 */

#include <linux/delay.h>
#include <linux/i2c.h>
#include <linux/interrupt.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/regulator/consumer.h>

#include <linux/iio/events.h>
#include <linux/iio/iio.h>

#define HALL_REG_PERSINT	0x00
#define HALL_VAL_PERSINT_CLR	BIT(0)
#define HALL_VAL_PERSINT_CNT(n)	(((n) & 0xf) << 4)

#define HALL_REG_INTSRS		0x01
#define HALL_VAL_INTSRS_INT_ON	BIT(7)
#define HALL_VAL_INTSRS_WITHIN	BIT(4)

#define HALL_REG_LTHL		0x02
#define HALL_REG_LTHH		0x03
#define HALL_REG_HTHL		0x04
#define HALL_REG_HTHH		0x05
#define HALL_REG_SRST		0x07
#define HALL_VAL_SRST_RESET	BIT(0)

#define HALL_REG_OPF		0x08
#define HALL_REG_DID		0x09
#define HALL_REG_ST1		0x10
#define HALL_VAL_ST1_DRDY	BIT(0)
#define HALL_VAL_ST1_DOR	BIT(2)
#define HALL_REG_HSL		0x11
#define HALL_REG_HSH		0x12

#define IST8801_DID		0x81
#define IST8801_OPF_20HZ	0x70
#define IST8801_OPF_STANDBY	0x00

#define MXM1120_DID		0x9c
#define MXM1120_OPF_20HZ	0x71
#define MXM1120_OPF_STANDBY	0x00

struct ist8801_chip_info {
	const char *name;
	u8 did;
	u8 opf_active;
	u8 opf_standby;
	bool is_10bit;
	int scale_micro;
};

static const struct ist8801_chip_info ist8801_info = {
	.name = "ist8801",
	.did = IST8801_DID,
	.opf_active = IST8801_OPF_20HZ,
	.opf_standby = IST8801_OPF_STANDBY,
	.is_10bit = false,
	.scale_micro = 1000,
};

static const struct ist8801_chip_info mxm1120_info = {
	.name = "mxm1120",
	.did = MXM1120_DID,
	.opf_active = MXM1120_OPF_20HZ,
	.opf_standby = MXM1120_OPF_STANDBY,
	.is_10bit = true,
	.scale_micro = 680,
};

struct ist8801_data {
	struct i2c_client *client;
	const struct ist8801_chip_info *chip;
	struct mutex lock;
	s16 low_thresh;
	s16 high_thresh;
	bool irq_enabled;
	s16 last_val;
};

static const struct iio_event_spec ist8801_events[] = {
	{
		.type = IIO_EV_TYPE_THRESH,
		.dir = IIO_EV_DIR_RISING,
		.mask_separate = BIT(IIO_EV_INFO_VALUE) |
				 BIT(IIO_EV_INFO_ENABLE),
	},
	{
		.type = IIO_EV_TYPE_THRESH,
		.dir = IIO_EV_DIR_FALLING,
		.mask_separate = BIT(IIO_EV_INFO_VALUE) |
				 BIT(IIO_EV_INFO_ENABLE),
	},
};

static const struct iio_chan_spec ist8801_channels[] = {
	{
		.type = IIO_MAGN,
		.modified = 1,
		.channel2 = IIO_MOD_Z,
		.info_mask_separate = BIT(IIO_CHAN_INFO_RAW),
		.info_mask_shared_by_type = BIT(IIO_CHAN_INFO_SCALE),
		.event_spec = ist8801_events,
		.num_event_specs = ARRAY_SIZE(ist8801_events),
	},
};

static s16 ist8801_decode(const struct ist8801_chip_info *chip, u8 lo, u8 hi)
{
	if (chip->is_10bit) {
		s16 x = (((hi & 0x40) >> 6) << 8) | lo;

		if (hi & 0x80)
			x -= 0x200;
		return x;
	}

	return (s16)((hi << 8) | lo);
}

static void ist8801_encode(const struct ist8801_chip_info *chip, s16 val,
			   u8 *lo, u8 *hi)
{
	if (chip->is_10bit) {
		u16 u = val < 0 ? (u16)(val + 0x200) : (u16)val;

		*lo = u & 0xff;
		*hi = ((u >> 8) & 0x01) << 6;
		if (val < 0)
			*hi |= 0x80;
	} else {
		u16 u = (u16)val;

		*lo = u & 0xff;
		*hi = (u >> 8) & 0xff;
	}
}

static int ist8801_write_thresholds(struct ist8801_data *data)
{
	u8 lo, hi;
	int ret;

	ist8801_encode(data->chip, data->low_thresh, &lo, &hi);
	ret = i2c_smbus_write_byte_data(data->client, HALL_REG_LTHL, lo);
	if (ret)
		return ret;
	ret = i2c_smbus_write_byte_data(data->client, HALL_REG_LTHH, hi);
	if (ret)
		return ret;

	ist8801_encode(data->chip, data->high_thresh, &lo, &hi);
	ret = i2c_smbus_write_byte_data(data->client, HALL_REG_HTHL, lo);
	if (ret)
		return ret;
	return i2c_smbus_write_byte_data(data->client, HALL_REG_HTHH, hi);
}

static int ist8801_read_sample(struct ist8801_data *data, s16 *out)
{
	u8 buf[3];
	int ret;

	ret = i2c_smbus_read_i2c_block_data(data->client, HALL_REG_ST1,
					    sizeof(buf), buf);
	if (ret < 0)
		return ret;
	if (ret != sizeof(buf))
		return -EIO;

	if (buf[0] & (HALL_VAL_ST1_DRDY | HALL_VAL_ST1_DOR))
		data->last_val = ist8801_decode(data->chip, buf[1], buf[2]);

	*out = data->last_val;
	return 0;
}

static int ist8801_read_raw(struct iio_dev *indio_dev,
			    struct iio_chan_spec const *chan,
			    int *val, int *val2, long mask)
{
	struct ist8801_data *data = iio_priv(indio_dev);
	s16 sample;
	int ret;

	switch (mask) {
	case IIO_CHAN_INFO_RAW:
		mutex_lock(&data->lock);
		ret = ist8801_read_sample(data, &sample);
		mutex_unlock(&data->lock);
		if (ret)
			return ret;
		*val = sample;
		return IIO_VAL_INT;

	case IIO_CHAN_INFO_SCALE:
		*val = 0;
		*val2 = data->chip->scale_micro;
		return IIO_VAL_INT_PLUS_MICRO;

	default:
		return -EINVAL;
	}
}

static int ist8801_read_event_config(struct iio_dev *indio_dev,
				     const struct iio_chan_spec *chan,
				     enum iio_event_type type,
				     enum iio_event_direction dir)
{
	struct ist8801_data *data = iio_priv(indio_dev);

	return data->irq_enabled;
}

static int ist8801_write_event_config(struct iio_dev *indio_dev,
				      const struct iio_chan_spec *chan,
				      enum iio_event_type type,
				      enum iio_event_direction dir,
				      bool state)
{
	struct ist8801_data *data = iio_priv(indio_dev);
	u8 val = state ? HALL_VAL_INTSRS_INT_ON : 0;
	int ret;

	mutex_lock(&data->lock);
	ret = i2c_smbus_write_byte_data(data->client, HALL_REG_INTSRS, val);
	if (!ret) {
		data->irq_enabled = state;
		i2c_smbus_write_byte_data(data->client, HALL_REG_PERSINT,
					  HALL_VAL_PERSINT_CNT(2) |
					  HALL_VAL_PERSINT_CLR);
	}
	mutex_unlock(&data->lock);

	return ret;
}

static int ist8801_read_event_value(struct iio_dev *indio_dev,
				    const struct iio_chan_spec *chan,
				    enum iio_event_type type,
				    enum iio_event_direction dir,
				    enum iio_event_info info,
				    int *val, int *val2)
{
	struct ist8801_data *data = iio_priv(indio_dev);

	if (info != IIO_EV_INFO_VALUE)
		return -EINVAL;

	mutex_lock(&data->lock);
	*val = (dir == IIO_EV_DIR_RISING) ? data->high_thresh : data->low_thresh;
	mutex_unlock(&data->lock);

	return IIO_VAL_INT;
}

static int ist8801_write_event_value(struct iio_dev *indio_dev,
				     const struct iio_chan_spec *chan,
				     enum iio_event_type type,
				     enum iio_event_direction dir,
				     enum iio_event_info info,
				     int val, int val2)
{
	struct ist8801_data *data = iio_priv(indio_dev);
	int ret;

	if (info != IIO_EV_INFO_VALUE)
		return -EINVAL;

	mutex_lock(&data->lock);
	if (dir == IIO_EV_DIR_RISING)
		data->high_thresh = clamp_t(int, val, S16_MIN, S16_MAX);
	else
		data->low_thresh = clamp_t(int, val, S16_MIN, S16_MAX);
	ret = ist8801_write_thresholds(data);
	mutex_unlock(&data->lock);

	return ret;
}

static const struct iio_info ist8801_iio_info = {
	.read_raw = ist8801_read_raw,
	.read_event_config = ist8801_read_event_config,
	.write_event_config = ist8801_write_event_config,
	.read_event_value = ist8801_read_event_value,
	.write_event_value = ist8801_write_event_value,
};

static irqreturn_t ist8801_irq_thread(int irq, void *private)
{
	struct iio_dev *indio_dev = private;
	struct ist8801_data *data = iio_priv(indio_dev);
	s16 sample;

	mutex_lock(&data->lock);
	ist8801_read_sample(data, &sample);
	i2c_smbus_write_byte_data(data->client, HALL_REG_PERSINT,
				  HALL_VAL_PERSINT_CNT(2) |
				  HALL_VAL_PERSINT_CLR);
	mutex_unlock(&data->lock);

	iio_push_event(indio_dev,
		       IIO_UNMOD_EVENT_CODE(IIO_MAGN, 0, IIO_EV_TYPE_THRESH,
					    IIO_EV_DIR_EITHER),
		       iio_get_time_ns(indio_dev));

	return IRQ_HANDLED;
}

static void ist8801_standby_action(void *priv)
{
	struct ist8801_data *data = priv;

	i2c_smbus_write_byte_data(data->client, HALL_REG_INTSRS, 0);
	i2c_smbus_write_byte_data(data->client, HALL_REG_OPF,
				  data->chip->opf_standby);
}

static const char * const ist8801_supplies[] = { "vdd", "vio" };

static int ist8801_probe(struct i2c_client *client)
{
	const struct ist8801_chip_info *chip;
	struct iio_dev *indio_dev;
	struct ist8801_data *data;
	int ret, did;

	chip = i2c_get_match_data(client);
	if (!chip)
		return -EINVAL;

	ret = devm_regulator_bulk_get_enable(&client->dev,
					     ARRAY_SIZE(ist8801_supplies),
					     ist8801_supplies);
	if (ret)
		return dev_err_probe(&client->dev, ret,
				     "failed to enable supplies\n");

	usleep_range(5000, 10000);

	/* Probe device ID; unpopulated alternate Hall IC returns -ENODEV */
	did = i2c_smbus_read_byte_data(client, HALL_REG_DID);
	if (did < 0)
		return -ENODEV;
	if (did != chip->did) {
		dev_dbg(&client->dev, "unexpected DID 0x%02x (expected 0x%02x)\n",
			did, chip->did);
		return -ENODEV;
	}

	ret = i2c_smbus_write_byte_data(client, HALL_REG_SRST,
					HALL_VAL_SRST_RESET);
	if (ret)
		return ret;
	msleep(20);

	indio_dev = devm_iio_device_alloc(&client->dev, sizeof(*data));
	if (!indio_dev)
		return -ENOMEM;

	data = iio_priv(indio_dev);
	data->client = client;
	data->chip = chip;
	mutex_init(&data->lock);
	data->low_thresh = chip->is_10bit ? -500 : -2000;
	data->high_thresh = chip->is_10bit ? 500 : 2000;

	ret = i2c_smbus_write_byte_data(client, HALL_REG_PERSINT,
					HALL_VAL_PERSINT_CNT(2) |
					HALL_VAL_PERSINT_CLR);
	if (ret)
		return ret;

	ret = ist8801_write_thresholds(data);
	if (ret)
		return ret;

	ret = i2c_smbus_write_byte_data(client, HALL_REG_INTSRS, 0);
	if (ret)
		return ret;

	ret = i2c_smbus_write_byte_data(client, HALL_REG_OPF, chip->opf_active);
	if (ret)
		return ret;

	ret = devm_add_action_or_reset(&client->dev, ist8801_standby_action,
				       data);
	if (ret)
		return ret;

	msleep(60);
	ist8801_read_sample(data, &data->last_val);

	indio_dev->name = chip->name;
	indio_dev->modes = INDIO_DIRECT_MODE;
	indio_dev->info = &ist8801_iio_info;
	indio_dev->channels = ist8801_channels;
	indio_dev->num_channels = ARRAY_SIZE(ist8801_channels);

	if (client->irq > 0) {
		ret = devm_request_threaded_irq(&client->dev, client->irq,
						NULL, ist8801_irq_thread,
						IRQF_TRIGGER_FALLING |
						IRQF_ONESHOT | IRQF_SHARED,
						dev_name(&client->dev),
						indio_dev);
		if (ret)
			return dev_err_probe(&client->dev, ret,
					     "failed to request irq\n");
	}

	ret = devm_iio_device_register(&client->dev, indio_dev);
	if (ret)
		return ret;

	dev_info(&client->dev, "%s probed (DID=0x%02x, raw=%d, irq=%d)\n",
		 chip->name, did, data->last_val, client->irq);
	return 0;
}

static const struct of_device_id ist8801_of_match[] = {
	{ .compatible = "isentek,ist8801", .data = &ist8801_info },
	{ .compatible = "magnachip,mxm1120", .data = &mxm1120_info },
	{}
};
MODULE_DEVICE_TABLE(of, ist8801_of_match);

static struct i2c_driver ist8801_driver = {
	.driver = {
		.name = "ist8801",
		.of_match_table = ist8801_of_match,
	},
	.probe = ist8801_probe,
};
module_i2c_driver(ist8801_driver);

MODULE_DESCRIPTION("iSentek IST8801 / MagnaChip MXM1120 Hall sensor IIO driver");
MODULE_LICENSE("GPL");
