// SPDX-License-Identifier: GPL-2.0-only
/*
 * Populate Qualcomm SMEM item 130 (0x82) from the /soc/oplus_sensor DT node
 * provided by the bootloader DTBO overlay so the stock Oplus SM8350/SM8450 SLPI SSC
 * sensor drivers (alsps/tcs3701, cct_rear/tcs3408, mag/mmc56x3x) can probe hardware.
 */

#include <linux/build_bug.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/slab.h>
#include <linux/soc/qcom/smem.h>
#include <linux/string.h>

#define SMEM_OPLUS_SENSOR_INFO		130
#define OPLUS_MAX_PHYS_SENSORS		11
#define OPLUS_MAX_VIRT_SENSORS		8
#define OPLUS_HW_CONFIG_MAX		3

enum oplus_sensor_type {
	OPLUS_SENSOR_TYPE_ACCEL		= 0,
	OPLUS_SENSOR_TYPE_MAG		= 2,
	OPLUS_SENSOR_TYPE_ALS		= 3,
	OPLUS_SENSOR_TYPE_PS		= 4,
	OPLUS_SENSOR_TYPE_SAR		= 5,
	OPLUS_SENSOR_TYPE_CCT		= 6,
	OPLUS_SENSOR_TYPE_CCT_REAR	= 7,
};

struct oplus_sensor_hw {
	u8 sensor_name;
	u8 bus_number;
	u8 sensor_direction;
	u8 irq_number;
	union {
		struct {
			u32 raw[45];
		};
		struct {
			u32 parameter_number;
			u32 rsv[9];
			u32 soft_mag_parameter[18];
			u32 pad[17];
		} __packed mag;
		struct {
			u32 is_als_initialed_rsv[35];
			u32 is_als_initialed;
			u32 als_buffer_length;
			u32 normalization_value;
			u32 als_type;
			u32 is_unit_device;
			u32 is_als_dri;
			u32 als_factor;
			u32 use_lb_algo;
			u32 para_matrix;
			u32 pad;
		} __packed als;
		struct {
			u32 parameter_number;
			u32 reg_table[9];
			u32 algo_1[15];
			u32 algo_2[8];
			u32 rsv[2];
			u32 ps_type;
			u32 ps_saturation;
			u32 is_need_check_pd;
			u32 ps_factory_cali_max;
			u32 pad[6];
		} __packed ps;
		struct {
			u32 rsv1[10];
			u32 para_matrix;
			u32 rsv2[24];
			u32 decoupled_driver;
			u32 publish_sensors;
			u32 is_ch_dri;
			u32 timer_size;
			u32 fac_cali_sensor;
			u32 pad[5];
		} __packed cct;
	};
} __packed;

struct oplus_sensor_type_info {
	u32 sensor_type;
	struct oplus_sensor_hw hw[OPLUS_HW_CONFIG_MAX];
} __packed;

struct oplus_virt_sensor_info {
	u32 sensor_type;
	u32 data[20];
} __packed;

struct oplus_smem_sensor_info {
	u32 header;
	struct oplus_sensor_type_info phys[OPLUS_MAX_PHYS_SENSORS];
	struct oplus_virt_sensor_info virt[OPLUS_MAX_VIRT_SENSORS];
} __packed;

static const char *const ps_algo1_props[15] = {
	"low_step",
	"high_step",
	"low_limit",
	"high_limit",
	"dirty_low_step",
	"dirty_high_step",
	"ps_dirty_limit",
	"ps_ir_limit",
	"ps_adjust_min",
	"ps_adjust_max",
	"sampling_count",
	"step_max",
	"step_min",
	"step_div",
	"anti_shake_delta",
};

static const char *const ps_algo2_props[8] = {
	"dynamic_cali_max",
	"raw2offset_radio",
	"offset_max",
	"offset_range_min",
	"offset_range_max",
	"force_cali_limit",
	"cali_jitter_limit",
	"cal_offset_margin",
};

static u32 of_read_u32_or(const struct device_node *np, const char *prop, u32 def)
{
	u32 val = def;

	of_property_read_u32(np, prop, &val);
	return val;
}

static void parse_mag_hw(const struct device_node *np, struct oplus_sensor_hw *hw)
{
	int count;

	hw->mag.parameter_number = of_read_u32_or(np, "parameter-number", 0);
	count = of_property_count_u32_elems(np, "soft-mag-parameter");
	if (count > 0)
		of_property_read_u32_array(np, "soft-mag-parameter",
					   hw->mag.soft_mag_parameter,
					   min_t(int, count,
						 ARRAY_SIZE(hw->mag.soft_mag_parameter)));
}

static void parse_als_hw(const struct device_node *parent,
			 const struct device_node *np,
			 struct oplus_sensor_hw *hw)
{
	u32 row_coe = of_read_u32_or(parent, "als-row-coe", 0);

	hw->als.is_als_initialed = of_read_u32_or(np, "is_als_initialed", 0);
	hw->als.als_buffer_length = of_read_u32_or(np, "als_buffer_length", 0);
	hw->als.normalization_value = of_read_u32_or(np, "normalization_value", 0);
	hw->als.als_type = of_read_u32_or(np, "als-type", 0);
	hw->als.is_unit_device = of_read_u32_or(np, "is-unit-device", 0);
	hw->als.is_als_dri = of_read_u32_or(np, "is-als-dri", 0);
	hw->als.als_factor = of_read_u32_or(np, "als-factor", row_coe);
	hw->als.use_lb_algo = of_read_u32_or(np, "use_lb_algo", 0);
	hw->als.para_matrix = of_read_u32_or(np, "para-matrix", 0);
}

static void parse_ps_hw(const struct device_node *np, struct oplus_sensor_hw *hw)
{
	int i;

	hw->ps.parameter_number = of_read_u32_or(np, "parameter-number", 0);
	of_property_read_u32_array(np, "sensor-reg", hw->ps.reg_table,
				   min_t(int, of_property_count_u32_elems(np, "sensor-reg"),
					 ARRAY_SIZE(hw->ps.reg_table)));

	for (i = 0; i < ARRAY_SIZE(ps_algo1_props); i++)
		hw->ps.algo_1[i] = of_read_u32_or(np, ps_algo1_props[i], 0);

	for (i = 0; i < ARRAY_SIZE(ps_algo2_props); i++)
		hw->ps.algo_2[i] = of_read_u32_or(np, ps_algo2_props[i], 0);

	hw->ps.ps_type = of_read_u32_or(np, "ps-type", 0);
	hw->ps.ps_saturation = of_read_u32_or(np, "ps_saturation", 0);
	hw->ps.is_need_check_pd = of_read_u32_or(np, "is_need_check_pd", 0);
	hw->ps.ps_factory_cali_max = of_read_u32_or(np, "ps_factory_cali_max", 0);
}

static void parse_cct_hw(const struct device_node *np, struct oplus_sensor_hw *hw)
{
	hw->cct.para_matrix = of_read_u32_or(np, "para-matrix", 0);
	hw->cct.publish_sensors = of_read_u32_or(np, "publish-sensors", 0);
	hw->cct.is_ch_dri = of_read_u32_or(np, "is-ch-dri", 0);
	hw->cct.fac_cali_sensor = of_read_u32_or(np, "fac-cali-sensor", 0);
	hw->cct.timer_size = of_read_u32_or(np, "timer-size", 0);
	hw->cct.decoupled_driver = of_read_u32_or(np, "decoupled-driver", 0);
}

static void parse_phys_sensor(const struct device_node *parent,
			      const struct device_node *np,
			      struct oplus_smem_sensor_info *info)
{
	u32 type, idx;
	struct oplus_sensor_hw *hw;

	if (of_property_read_u32(np, "sensor-type", &type) ||
	    type >= OPLUS_MAX_PHYS_SENSORS)
		return;

	idx = of_read_u32_or(np, "sensor-index", 0);
	if (idx >= OPLUS_HW_CONFIG_MAX)
		return;

	hw = &info->phys[type].hw[idx];
	hw->sensor_name = (u8)of_read_u32_or(np, "sensor-name", 0);
	hw->bus_number = (u8)of_read_u32_or(np, "bus-number", 0);
	hw->sensor_direction = (u8)of_read_u32_or(np, "sensor-direction", 0);
	hw->irq_number = (u8)of_read_u32_or(np, "irq-number", 0);

	switch (type) {
	case OPLUS_SENSOR_TYPE_MAG:
		parse_mag_hw(np, hw);
		break;
	case OPLUS_SENSOR_TYPE_ALS:
		parse_als_hw(parent, np, hw);
		break;
	case OPLUS_SENSOR_TYPE_PS:
		parse_ps_hw(np, hw);
		break;
	case OPLUS_SENSOR_TYPE_CCT:
	case OPLUS_SENSOR_TYPE_CCT_REAR:
		parse_cct_hw(np, hw);
		break;
	default:
		break;
	}
}

static void parse_virt_sensor(const struct device_node *np,
			      struct oplus_smem_sensor_info *info)
{
	u32 type;

	if (of_property_read_u32(np, "sensor-type", &type) ||
	    type >= OPLUS_MAX_VIRT_SENSORS)
		return;

	info->virt[type].data[0] = of_read_u32_or(np, "is-need-prox", 0);
	info->virt[type].data[1] = of_read_u32_or(np, "prox-type", 0);
	info->virt[type].data[2] = of_read_u32_or(np, "als-type", 0);
	info->virt[type].data[3] = of_read_u32_or(np, "thrd-low", 0);
	info->virt[type].data[4] = of_read_u32_or(np, "thrd-high", 0);
}

static int oplus_sensor_devinfo_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct oplus_smem_sensor_info *info;
	void *smem_ptr;
	size_t smem_size = 0;
	int ret, i;

	static_assert(sizeof(struct oplus_sensor_hw) == 0xb8);
	static_assert(offsetof(struct oplus_sensor_hw, mag.soft_mag_parameter) == 0x2c);
	static_assert(offsetof(struct oplus_sensor_hw, cct.para_matrix) == 0x2c);
	static_assert(offsetof(struct oplus_sensor_hw, cct.decoupled_driver) == 0x90);
	static_assert(offsetof(struct oplus_sensor_hw, cct.publish_sensors) == 0x94);
	static_assert(offsetof(struct oplus_sensor_hw, cct.is_ch_dri) == 0x98);
	static_assert(offsetof(struct oplus_sensor_hw, cct.timer_size) == 0x9c);
	static_assert(offsetof(struct oplus_sensor_hw, cct.fac_cali_sensor) == 0xa0);
	static_assert(sizeof(struct oplus_sensor_type_info) == 0x22c);
	static_assert(offsetof(struct oplus_smem_sensor_info, virt) == 0x17e8);
	static_assert(sizeof(struct oplus_virt_sensor_info) == 0x54);
	static_assert(sizeof(struct oplus_smem_sensor_info) == 0x1a88);

	smem_ptr = qcom_smem_get(QCOM_SMEM_HOST_ANY, SMEM_OPLUS_SENSOR_INFO,
				 &smem_size);
	if (PTR_ERR(smem_ptr) == -ENOENT) {
		ret = qcom_smem_alloc(QCOM_SMEM_HOST_ANY, SMEM_OPLUS_SENSOR_INFO,
				      sizeof(*info));
		if (ret && ret != -EEXIST)
			return dev_err_probe(dev, ret,
					     "failed to allocate SMEM %d\n",
					     SMEM_OPLUS_SENSOR_INFO);

		smem_ptr = qcom_smem_get(QCOM_SMEM_HOST_ANY,
					 SMEM_OPLUS_SENSOR_INFO, &smem_size);
	}
	if (IS_ERR(smem_ptr))
		return dev_err_probe(dev, PTR_ERR(smem_ptr),
				     "failed to get SMEM %d\n",
				     SMEM_OPLUS_SENSOR_INFO);

	if (smem_size < sizeof(*info)) {
		dev_err(dev, "SMEM %d too small: %zu < %zu\n",
			SMEM_OPLUS_SENSOR_INFO, smem_size, sizeof(*info));
		return -ENOSPC;
	}

	info = kzalloc(sizeof(*info), GFP_KERNEL);
	if (!info)
		return -ENOMEM;

	for (i = 0; i < OPLUS_MAX_PHYS_SENSORS; i++)
		info->phys[i].sensor_type = i;
	for (i = 0; i < OPLUS_MAX_VIRT_SENSORS; i++)
		info->virt[i].sensor_type = i;

	for_each_available_child_of_node_scoped(dev->of_node, child) {
		if (of_property_read_bool(child, "is-virtual-sensor"))
			parse_virt_sensor(child, info);
		else
			parse_phys_sensor(dev->of_node, child, info);
	}

	memcpy_toio((void __iomem *)smem_ptr, info, sizeof(*info));
	wmb();

	dev_info(dev,
		 "populated SMEM %d (%zu bytes): mag(name=%u p0=%u) als(name=%u bus=%u irq=%u) ps(name=%u bus=%u irq=%u) cct_rear(name=%u bus=%u pub=%u)\n",
		 SMEM_OPLUS_SENSOR_INFO, sizeof(*info),
		 info->phys[OPLUS_SENSOR_TYPE_MAG].hw[1].sensor_name,
		 info->phys[OPLUS_SENSOR_TYPE_MAG].hw[1].mag.soft_mag_parameter[0],
		 info->phys[OPLUS_SENSOR_TYPE_ALS].hw[0].sensor_name,
		 info->phys[OPLUS_SENSOR_TYPE_ALS].hw[0].bus_number,
		 info->phys[OPLUS_SENSOR_TYPE_ALS].hw[0].irq_number,
		 info->phys[OPLUS_SENSOR_TYPE_PS].hw[0].sensor_name,
		 info->phys[OPLUS_SENSOR_TYPE_PS].hw[0].bus_number,
		 info->phys[OPLUS_SENSOR_TYPE_PS].hw[0].irq_number,
		 info->phys[OPLUS_SENSOR_TYPE_CCT_REAR].hw[0].sensor_name,
		 info->phys[OPLUS_SENSOR_TYPE_CCT_REAR].hw[0].bus_number,
		 info->phys[OPLUS_SENSOR_TYPE_CCT_REAR].hw[0].cct.publish_sensors);

	kfree(info);
	return 0;
}

static const struct of_device_id oplus_sensor_devinfo_of_match[] = {
	{ .compatible = "oplus,sensor-devinfo" },
	{ }
};
MODULE_DEVICE_TABLE(of, oplus_sensor_devinfo_of_match);

static struct platform_driver oplus_sensor_devinfo_driver = {
	.probe = oplus_sensor_devinfo_probe,
	.driver = {
		.name = "oplus-sensor-devinfo",
		.of_match_table = oplus_sensor_devinfo_of_match,
	},
};
module_platform_driver(oplus_sensor_devinfo_driver);

MODULE_DESCRIPTION("Oplus SLPI SSC sensor devinfo SMEM populator");
MODULE_LICENSE("GPL");
