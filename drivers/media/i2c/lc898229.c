// SPDX-License-Identifier: GPL-2.0
/*
 * onsemi LC898229 closed-loop voice coil motor (VCM) lens driver
 *
 * Identifies the IC via HW version register 0xf0 (0xa5), exits standby via
 * 0xe0 = 0x01, polls internal initialization status register 0xb3 until 0,
 * and writes 10-bit big-endian target positions (0..1023) to 0x84.
 */

#include <linux/delay.h>
#include <linux/i2c.h>
#include <linux/iopoll.h>
#include <linux/module.h>
#include <linux/pm_runtime.h>
#include <linux/regulator/consumer.h>
#include <media/v4l2-async.h>
#include <media/v4l2-cci.h>
#include <media/v4l2-ctrls.h>
#include <media/v4l2-device.h>
#include <media/v4l2-subdev.h>

#define LC898229_REG_HALL_POS		CCI_REG16(0x00)
#define LC898229_REG_POSITION		CCI_REG16(0x84)
#define LC898229_REG_STATUS		CCI_REG8(0xb3)
#define LC898229_REG_STANDBY		CCI_REG8(0xe0)
#define LC898229_REG_HW_VER		CCI_REG8(0xf0)
#define LC898229_REG_FW_VER		CCI_REG8(0xf1)

#define LC898229_HW_VER_EXPECTED	0xa5
#define LC898229_MODE_STANDBY		0x00
#define LC898229_MODE_ACTIVE		0x01

#define LC898229_POSITION_MIN		0
#define LC898229_POSITION_MAX		1023
#define LC898229_POSITION_STEP		1

#define LC898229_POWER_DELAY_US		5000
#define LC898229_INIT_POLL_US		2000
#define LC898229_INIT_TIMEOUT_US	500000

static const char * const lc898229_supply_names[] = {
	"vdd",
	"vio",
};

struct lc898229 {
	struct v4l2_subdev sd;
	struct v4l2_ctrl_handler ctrls;
	struct v4l2_ctrl *focus;
	struct regmap *regmap;
	struct regulator_bulk_data supplies[ARRAY_SIZE(lc898229_supply_names)];
};

static inline struct lc898229 *to_lc898229(struct v4l2_subdev *sd)
{
	return container_of(sd, struct lc898229, sd);
}

static int lc898229_set_ctrl(struct v4l2_ctrl *ctrl)
{
	struct lc898229 *vcm = container_of(ctrl->handler, struct lc898229,
					    ctrls);
	int ret;

	if (ctrl->id != V4L2_CID_FOCUS_ABSOLUTE)
		return -EINVAL;

	if (!pm_runtime_get_if_in_use(vcm->sd.dev))
		return 0;

	ret = cci_write(vcm->regmap, LC898229_REG_POSITION, ctrl->val, NULL);

	pm_runtime_put(vcm->sd.dev);

	return ret;
}

static const struct v4l2_ctrl_ops lc898229_ctrl_ops = {
	.s_ctrl = lc898229_set_ctrl,
};

static int lc898229_open(struct v4l2_subdev *sd, struct v4l2_subdev_fh *fh)
{
	return pm_runtime_resume_and_get(sd->dev);
}

static int lc898229_close(struct v4l2_subdev *sd, struct v4l2_subdev_fh *fh)
{
	pm_runtime_put(sd->dev);

	return 0;
}

static const struct v4l2_subdev_internal_ops lc898229_internal_ops = {
	.open = lc898229_open,
	.close = lc898229_close,
};

static const struct v4l2_subdev_core_ops lc898229_core_ops = {
	.log_status = v4l2_ctrl_subdev_log_status,
};

static const struct v4l2_subdev_ops lc898229_ops = {
	.core = &lc898229_core_ops,
};

static int lc898229_identify(struct lc898229 *vcm, struct device *dev)
{
	u64 hw_ver = 0;
	u64 fw_ver = 0;
	int ret;

	ret = regulator_bulk_enable(ARRAY_SIZE(vcm->supplies), vcm->supplies);
	if (ret)
		return ret;

	usleep_range(LC898229_POWER_DELAY_US, LC898229_POWER_DELAY_US + 1000);

	ret = cci_read(vcm->regmap, LC898229_REG_HW_VER, &hw_ver, NULL);
	if (ret) {
		dev_err(dev, "failed to read HW version: %d\n", ret);
		goto out_disable;
	}

	if (hw_ver != LC898229_HW_VER_EXPECTED) {
		dev_err(dev, "unexpected HW version 0x%02llx (expected 0x%02x)\n",
			hw_ver, LC898229_HW_VER_EXPECTED);
		ret = -ENODEV;
		goto out_disable;
	}

	cci_read(vcm->regmap, LC898229_REG_FW_VER, &fw_ver, NULL);
	dev_info(dev, "detected onsemi LC898229 (hw=0x%02llx fw=0x%02llx)\n",
		 hw_ver, fw_ver);

out_disable:
	regulator_bulk_disable(ARRAY_SIZE(vcm->supplies), vcm->supplies);
	return ret;
}

static int lc898229_power_on(struct device *dev)
{
	struct lc898229 *vcm = to_lc898229(dev_get_drvdata(dev));
	u64 status = 0;
	int ret, err;

	ret = regulator_bulk_enable(ARRAY_SIZE(vcm->supplies), vcm->supplies);
	if (ret)
		return ret;

	usleep_range(LC898229_POWER_DELAY_US, LC898229_POWER_DELAY_US + 1000);

	ret = cci_write(vcm->regmap, LC898229_REG_STANDBY,
			LC898229_MODE_ACTIVE, NULL);
	if (ret)
		goto err_off;

	/* Wait for internal servo/EEPROM initialization to complete (0xb3 == 0). */
	ret = read_poll_timeout(cci_read, err, err || !status,
				LC898229_INIT_POLL_US,
				LC898229_INIT_TIMEOUT_US, true,
				vcm->regmap, LC898229_REG_STATUS, &status,
				NULL);
	if (!ret)
		ret = err;
	if (ret)
		goto err_off;

	ret = cci_write(vcm->regmap, LC898229_REG_POSITION, vcm->focus->val,
			NULL);
	if (ret)
		goto err_off;

	return 0;

err_off:
	dev_err(dev, "failed to power on: %d (status=0x%02llx)\n", ret, status);
	regulator_bulk_disable(ARRAY_SIZE(vcm->supplies), vcm->supplies);

	return ret;
}

static int lc898229_power_off(struct device *dev)
{
	struct lc898229 *vcm = to_lc898229(dev_get_drvdata(dev));

	cci_write(vcm->regmap, LC898229_REG_STANDBY, LC898229_MODE_STANDBY,
		  NULL);
	regulator_bulk_disable(ARRAY_SIZE(vcm->supplies), vcm->supplies);

	return 0;
}

static int lc898229_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct lc898229 *vcm;
	unsigned int i;
	int ret;

	vcm = devm_kzalloc(dev, sizeof(*vcm), GFP_KERNEL);
	if (!vcm)
		return -ENOMEM;

	for (i = 0; i < ARRAY_SIZE(lc898229_supply_names); i++)
		vcm->supplies[i].supply = lc898229_supply_names[i];

	ret = devm_regulator_bulk_get(dev, ARRAY_SIZE(vcm->supplies),
				      vcm->supplies);
	if (ret)
		return dev_err_probe(dev, ret, "failed to get supplies\n");

	vcm->regmap = devm_cci_regmap_init_i2c(client, 8);
	if (IS_ERR(vcm->regmap))
		return dev_err_probe(dev, PTR_ERR(vcm->regmap),
				     "failed to initialize CCI regmap\n");

	ret = lc898229_identify(vcm, dev);
	if (ret)
		return ret;

	v4l2_i2c_subdev_init(&vcm->sd, client, &lc898229_ops);
	vcm->sd.flags |= V4L2_SUBDEV_FL_HAS_DEVNODE;
	vcm->sd.internal_ops = &lc898229_internal_ops;
	vcm->sd.entity.function = MEDIA_ENT_F_LENS;

	v4l2_ctrl_handler_init(&vcm->ctrls, 1);
	vcm->focus = v4l2_ctrl_new_std(&vcm->ctrls, &lc898229_ctrl_ops,
				       V4L2_CID_FOCUS_ABSOLUTE,
				       LC898229_POSITION_MIN,
				       LC898229_POSITION_MAX,
				       LC898229_POSITION_STEP, 0);
	if (vcm->ctrls.error) {
		ret = vcm->ctrls.error;
		goto err_ctrls;
	}
	vcm->sd.ctrl_handler = &vcm->ctrls;

	ret = media_entity_pads_init(&vcm->sd.entity, 0, NULL);
	if (ret)
		goto err_ctrls;

	pm_runtime_set_suspended(dev);
	pm_runtime_enable(dev);

	ret = v4l2_async_register_subdev(&vcm->sd);
	if (ret)
		goto err_pm;

	return 0;

err_pm:
	pm_runtime_disable(dev);
	media_entity_cleanup(&vcm->sd.entity);
err_ctrls:
	v4l2_ctrl_handler_free(&vcm->ctrls);

	return ret;
}

static void lc898229_remove(struct i2c_client *client)
{
	struct v4l2_subdev *sd = i2c_get_clientdata(client);
	struct lc898229 *vcm = to_lc898229(sd);
	struct device *dev = &client->dev;

	v4l2_async_unregister_subdev(sd);
	v4l2_ctrl_handler_free(&vcm->ctrls);
	media_entity_cleanup(&sd->entity);

	pm_runtime_disable(dev);
	if (!pm_runtime_status_suspended(dev)) {
		lc898229_power_off(dev);
		pm_runtime_set_suspended(dev);
	}
}

static DEFINE_RUNTIME_DEV_PM_OPS(lc898229_pm_ops, lc898229_power_off,
				 lc898229_power_on, NULL);

static const struct of_device_id lc898229_of_match[] = {
	{ .compatible = "onnn,lc898229" },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, lc898229_of_match);

static struct i2c_driver lc898229_driver = {
	.driver = {
		.name = "lc898229",
		.of_match_table = lc898229_of_match,
		.pm = pm_ptr(&lc898229_pm_ops),
	},
	.probe = lc898229_probe,
	.remove = lc898229_remove,
};
module_i2c_driver(lc898229_driver);

MODULE_DESCRIPTION("onsemi LC898229 VCM driver");
MODULE_LICENSE("GPL");
