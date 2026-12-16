#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for qcom_battmgr SM8350 callback and Xiaomi property map (#68, #125)."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BATTMGR_SRC = os.path.join(REPO_ROOT, "drivers", "power", "supply", "qcom_battmgr.c")

HARNESS_HEADER = r"""
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int32_t s32;
typedef int64_t s64;
typedef uint16_t __le16;
typedef uint32_t __le32;
typedef uint64_t __le64;

#define le32_to_cpu(x) ((u32)(x))
#define le16_to_cpu(x) ((u16)(x))
#define dev_warn(dev, fmt, ...) ((void)(dev))
#define DIV_ROUND_CLOSEST(x, divisor)				\
({								\
	typeof(x) __x = (x);					\
	typeof(divisor) __d = (divisor);			\
	(((__x) < 0) ? (((__x) - ((__d) / 2)) / (__d))		\
		     : (((__x) + ((__d) / 2)) / (__d)));	\
})
#define strscpy(dst, src, count) snprintf((dst), (count), "%s", (src))

#define BATTMGR_STRING_LEN          128
#define BATTMGR_BAT_PROPERTY_GET    0x30
#define BATTMGR_USB_PROPERTY_GET    0x32
#define BATTMGR_WLS_PROPERTY_GET    0x34
#define BATTMGR_REQUEST_NOTIFICATION 0x7
#define BATTMGR_CHG_CTRL_LIMIT_EN   0x48

#define BATT_STATUS                 0x0
#define BATT_HEALTH                 0x1
#define BATT_PRESENT                0x2
#define BATT_CHG_TYPE               0x3
#define BATT_CAPACITY               0x4
#define BATT_SOH                    0x5
#define BATT_VOLT_OCV               0x6
#define BATT_VOLT_NOW               0x7
#define BATT_VOLT_MAX               0x8
#define BATT_CURR_NOW               0x9
#define BATT_TEMP                   0xc
#define BATT_TECHNOLOGY             0xd
#define BATT_CHG_COUNTER            0xe
#define BATT_CYCLE_COUNT            0xf
#define BATT_CHG_FULL_DESIGN        0x10
#define BATT_CHG_FULL               0x11
#define BATT_MODEL_NAME             0x12
#define BATT_TTF_AVG                0x13
#define BATT_TTE_AVG                0x14
#define BATT_RESISTANCE             0x15
#define BATT_POWER_NOW              0x16
#define BATT_POWER_AVG              0x17
#define BATT_CHG_CTRL_START_THR     0x1d
#define BATT_CHG_CTRL_END_THR       0x1e
#define BATT_XIAOMI_CONSTANT_CURRENT 0x1b

#define USB_ONLINE                  0x0
#define USB_VOLT_NOW                0x1
#define USB_VOLT_MAX                0x2
#define USB_CURR_NOW                0x3
#define USB_CURR_MAX                0x4
#define USB_INPUT_CURR_LIMIT        0x5
#define USB_ADAP_TYPE               0x6

#define WLS_ONLINE                  0x0
#define WLS_VOLT_NOW                0x1
#define WLS_VOLT_MAX                0x2
#define WLS_CURR_NOW                0x3
#define WLS_CURR_MAX                0x4

struct completion {
	unsigned int done;
};

static inline void complete(struct completion *c)
{
	c->done++;
}

struct pmic_glink_hdr {
	u32 owner;
	u32 type;
	u32 opcode;
};

struct qcom_battmgr_info {
	bool present;
	int charge_type;
	int voltage_max;
	int technology;
	int charge_count;
	int cycle_count;
	int design_capacity;
	int last_full_capacity;
	char model_number[BATTMGR_STRING_LEN];
	int charge_ctrl_start;
	int charge_ctrl_end;
};

struct qcom_battmgr_status {
	int status;
	int health;
	int percent;
	int soh_percent;
	int voltage_ocv;
	int voltage_now;
	int current_now;
	int temperature;
	unsigned int discharge_time;
	unsigned int charge_time;
	int resistance;
	int power_now;
};

struct qcom_battmgr_usb {
	bool online;
	int voltage_now;
	int voltage_max;
	int current_now;
	int current_max;
	int current_limit;
	int usb_type;
};

struct qcom_battmgr_wireless {
	bool online;
	int voltage_now;
	int voltage_max;
	int current_now;
	int current_max;
};

struct qcom_battmgr {
	void *dev;
	struct completion ack;
	int error;
	bool sm8350_xiaomi_prop_map;
	bool sm8350_prop_map_probed;
	struct qcom_battmgr_info info;
	struct qcom_battmgr_status status;
	struct qcom_battmgr_usb usb;
	struct qcom_battmgr_wireless wireless;
};

struct qcom_battmgr_intval_resp {
	struct pmic_glink_hdr hdr;
	__le32 property;
	__le32 value;
	__le32 result;
};

struct qcom_battmgr_strval_resp {
	struct pmic_glink_hdr hdr;
	__le32 property;
	char model[BATTMGR_STRING_LEN];
};

struct qcom_battmgr_message {
	struct pmic_glink_hdr hdr;
	union {
		struct {
			__le32 property;
			__le32 value;
			__le32 result;
		} intval;
		struct {
			__le32 property;
			char model[BATTMGR_STRING_LEN];
		} strval;
	};
};

static inline int qcom_battmgr_parse_usb_type(struct qcom_battmgr *battmgr,
					      unsigned int val)
{
	(void)battmgr;
	return (int)val;
}
"""

HARNESS_MAIN = r"""
static int assert_bad_len_completes(u32 opcode, u32 property, size_t payload_len,
				    bool xiaomi_map, bool probed)
{
	struct qcom_battmgr battmgr;
	u8 buf[256];
	struct qcom_battmgr_message *resp = (struct qcom_battmgr_message *)buf;

	memset(&battmgr, 0, sizeof(battmgr));
	battmgr.sm8350_xiaomi_prop_map = xiaomi_map;
	battmgr.sm8350_prop_map_probed = probed;
	memset(buf, 0, sizeof(buf));
	resp->hdr.opcode = opcode;
	resp->intval.property = property;

	qcom_battmgr_sm8350_callback(&battmgr, resp, sizeof(struct pmic_glink_hdr) + payload_len);

	if (battmgr.ack.done != 1 || battmgr.error != -ENODATA) {
		fprintf(stderr, "FAIL opcode=0x%x prop=0x%x len=%zu -> done=%u error=%d\n",
			opcode, property, payload_len, battmgr.ack.done, battmgr.error);
		return 1;
	}
	return 0;
}

int main(void)
{
	struct qcom_battmgr battmgr;
	struct qcom_battmgr_message resp;

	/* Upstream SM8350 (probed, non-Xiaomi): 0x13 (BATT_TTF_AVG) with 132 bytes fails safely. */
	if (assert_bad_len_completes(BATTMGR_BAT_PROPERTY_GET, BATT_TTF_AVG, 132, false, true))
		return 1;
	/* Other invalid-payload branches inside qcom_battmgr_sm8350_callback(). */
	if (assert_bad_len_completes(BATTMGR_BAT_PROPERTY_GET, BATT_MODEL_NAME, 12, false, true))
		return 1;
	if (assert_bad_len_completes(BATTMGR_USB_PROPERTY_GET, USB_ONLINE, 132, false, true))
		return 1;
	if (assert_bad_len_completes(BATTMGR_WLS_PROPERTY_GET, WLS_ONLINE, 132, false, true))
		return 1;
	/* Xiaomi shifted map: wire 0x12 is BATT_CHG_FULL (intval) and wire 0x13 is BATT_MODEL_NAME (strval). */
	if (assert_bad_len_completes(BATTMGR_BAT_PROPERTY_GET, 0x12, 132, true, true))
		return 1;
	if (assert_bad_len_completes(BATTMGR_BAT_PROPERTY_GET, 0x13, 12, true, true))
		return 1;

	/* Valid response path keeps updating value and completing ack with error=0. */
	memset(&battmgr, 0, sizeof(battmgr));
	battmgr.sm8350_prop_map_probed = true;
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = BATT_CAPACITY;
	resp.intval.value = 7700;
	resp.intval.result = 0;

	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.ack.done != 1 || battmgr.error != 0 || battmgr.status.percent != 77) {
		fprintf(stderr, "FAIL valid BATT_CAPACITY -> done=%u error=%d percent=%d\n",
			battmgr.ack.done, battmgr.error, battmgr.status.percent);
		return 1;
	}

	/* Standard SM8350 signed temperature (positive and negative 0.01 degC). */
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = BATT_TEMP;
	resp.intval.value = (u32)(s32)-505;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.status.temperature != -51) {
		fprintf(stderr, "FAIL signed SM8350 BATT_TEMP -> %d\n", battmgr.status.temperature);
		return 1;
	}

	/* Auto-detection on hybrid DTB: unprobed 0x13 returning 132-byte model switches to Xiaomi map. */
	memset(&battmgr, 0, sizeof(battmgr));
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.strval.property = BATT_TTF_AVG;
	snprintf(resp.strval.model, sizeof(resp.strval.model), "M2011K2G-BM4Y");
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.strval));
	if (!battmgr.sm8350_prop_map_probed || !battmgr.sm8350_xiaomi_prop_map ||
	    battmgr.ack.done != 1 || battmgr.error != 0 ||
	    strcmp(battmgr.info.model_number, "M2011K2G-BM4Y") != 0) {
		fprintf(stderr, "FAIL Xiaomi auto-detect -> probed=%d map=%d err=%d model=%s\n",
			battmgr.sm8350_prop_map_probed, battmgr.sm8350_xiaomi_prop_map,
			battmgr.error, battmgr.info.model_number);
		return 1;
	}

	/* Verify outbound wire mapping helper on Xiaomi map. */
	if (qcom_battmgr_sm8350_to_wire_prop(&battmgr, BATT_CURR_NOW) != BATT_CURR_NOW ||
	    qcom_battmgr_sm8350_to_wire_prop(&battmgr, BATT_TEMP) != 0x0d ||
	    qcom_battmgr_sm8350_to_wire_prop(&battmgr, BATT_TTF_AVG) != 0x14 ||
	    qcom_battmgr_sm8350_to_wire_prop(&battmgr, BATT_TTE_AVG) != 0x15 ||
	    qcom_battmgr_sm8350_to_wire_prop(&battmgr, BATT_POWER_AVG) != 0x18 ||
	    qcom_battmgr_sm8350_to_wire_prop(&battmgr, 24) != -EOPNOTSUPP) {
		fprintf(stderr, "FAIL to_wire_prop Xiaomi mapping\n");
		return 1;
	}

	/* Wire 0x0c (BATT_CONSTANT_CURRENT=3000000 uA) must NOT overwrite temperature. */
	battmgr.status.temperature = 250;
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x0c;
	resp.intval.value = 3000000;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.status.temperature != 250) {
		fprintf(stderr, "FAIL Xiaomi 0x0c touched temperature=%d\n", battmgr.status.temperature);
		return 1;
	}

	/* Wire 0x0d (Xiaomi BATT_TEMP = 3005 -> 301 tenths degC = 30.1 C; -156 -> -16). */
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x0d;
	resp.intval.value = 3005;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.status.temperature != 301) {
		fprintf(stderr, "FAIL Xiaomi 0x0d temperature=%d\n", battmgr.status.temperature);
		return 1;
	}

	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x0d;
	resp.intval.value = (u32)(s32)-156;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.status.temperature != -16) {
		fprintf(stderr, "FAIL Xiaomi 0x0d signed negative temperature=%d\n", battmgr.status.temperature);
		return 1;
	}

	/* Remaining shifted Xiaomi properties 0x0e..0x17 (cycle count, resistance, power_now). */
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x10;
	resp.intval.value = 42;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.info.cycle_count != 42) {
		fprintf(stderr, "FAIL Xiaomi 0x10 cycle_count=%d\n", battmgr.info.cycle_count);
		return 1;
	}

	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x11;
	resp.intval.value = 4600000;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.info.design_capacity != 4600000) {
		fprintf(stderr, "FAIL Xiaomi 0x11 design_capacity=%d\n", battmgr.info.design_capacity);
		return 1;
	}

	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x12;
	resp.intval.value = 4450000;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.info.last_full_capacity != 4450000) {
		fprintf(stderr, "FAIL Xiaomi 0x12 last_full_capacity=%d\n", battmgr.info.last_full_capacity);
		return 1;
	}

	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x16;
	resp.intval.value = 123456;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.status.resistance != 123456) {
		fprintf(stderr, "FAIL Xiaomi 0x16 resistance=%d\n", battmgr.status.resistance);
		return 1;
	}

	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x17;
	resp.intval.value = 12500000;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.status.power_now != 12500000) {
		fprintf(stderr, "FAIL Xiaomi 0x17 power_now=%d\n", battmgr.status.power_now);
		return 1;
	}

	/* Sentinel (u32)-1 for TTF/TTE preserves sentinel value for sysfs -ENODATA check. */
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x14;
	resp.intval.value = (u32)-1;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.status.charge_time != (unsigned int)-1) {
		fprintf(stderr, "FAIL Xiaomi 0x14 sentinel charge_time=%u\n", battmgr.status.charge_time);
		return 1;
	}

	/* Wire 0x14 (Xiaomi BATT_TTF_AVG = 1800s) and 0x15 (BATT_TTE_AVG = 7200s). */
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x14;
	resp.intval.value = 1800;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.status.charge_time != 1800) {
		fprintf(stderr, "FAIL Xiaomi 0x14 charge_time=%d\n", battmgr.status.charge_time);
		return 1;
	}

	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x15;
	resp.intval.value = 7200;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != 0 || battmgr.status.discharge_time != 7200) {
		fprintf(stderr, "FAIL Xiaomi 0x15 discharge_time=%d\n", battmgr.status.discharge_time);
		return 1;
	}

	/* Positive firmware result code maps cleanly to -ENODATA across BAT/USB/WLS. */
	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	resp.intval.property = 0x14;
	resp.intval.result = 1;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != -ENODATA) {
		fprintf(stderr, "FAIL positive BAT result normalization -> %d\n", battmgr.error);
		return 1;
	}

	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_USB_PROPERTY_GET;
	resp.intval.property = USB_ONLINE;
	resp.intval.result = 1;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != -ENODATA) {
		fprintf(stderr, "FAIL positive USB result normalization -> %d\n", battmgr.error);
		return 1;
	}

	memset(&resp, 0, sizeof(resp));
	resp.hdr.opcode = BATTMGR_WLS_PROPERTY_GET;
	resp.intval.property = WLS_ONLINE;
	resp.intval.result = 1;
	qcom_battmgr_sm8350_callback(&battmgr, &resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(resp.intval));
	if (battmgr.error != -ENODATA) {
		fprintf(stderr, "FAIL positive WLS result normalization -> %d\n", battmgr.error);
		return 1;
	}
	return 0;
}
"""


def extract_c_function(src: str, func_sig_regex: str) -> str:
    m = re.search(func_sig_regex, src, re.M)
    if not m:
        raise ValueError(f"function not found: {func_sig_regex}")
    brace = src.find("{", m.end() - 1)
    if brace < 0:
        raise ValueError("opening brace not found")
    depth = 0
    for idx in range(brace, len(src)):
        ch = src[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():idx + 1]
    raise ValueError("unterminated function body")


class QcomBattmgrCallbackTest(unittest.TestCase):
    def test_sm8350_callback_completes_ack_on_invalid_payload_length(self) -> None:
        cc = shutil.which("clang") or shutil.which("gcc") or shutil.which("cc")
        if not cc:
            self.skipTest("no host C compiler available")

        with open(BATTMGR_SRC, encoding="utf-8") as f:
            src = f.read()

        to_wire_src = extract_c_function(
            src, r"^static int qcom_battmgr_sm8350_to_wire_prop\([^\)]*\)\s*\{"
        )
        from_wire_src = extract_c_function(
            src, r"^static unsigned int\s+qcom_battmgr_sm8350_from_wire_prop\([^\)]*\)\s*\{"
        )
        parse_res_src = extract_c_function(
            src, r"^static int qcom_battmgr_parse_result\([^\)]*\)\s*\{"
        )
        cb_src = extract_c_function(
            src, r"^static void qcom_battmgr_sm8350_callback\([^\)]*\)\s*\{"
        )

        # None of the switch(opcode) branches may return before out_complete.
        switch_body = cb_src[cb_src.index("switch (opcode)"):]
        self.assertIn("goto out_complete;", switch_body)
        self.assertNotIn("return;", switch_body)
        self.assertIn('of_machine_is_compatible("xiaomi,venus")', src)
        self.assertIn("battmgr->status.charge_time > INT_MAX", src)
        self.assertIn("battmgr->status.discharge_time > INT_MAX", src)
        self.assertIn("battmgr->status.charge_time = (unsigned int)-1;", src)
        self.assertIn("battmgr->status.discharge_time = (unsigned int)-1;", src)

        c_program = "\n".join([HARNESS_HEADER, to_wire_src, from_wire_src, parse_res_src, cb_src, HARNESS_MAIN])
        with tempfile.TemporaryDirectory() as tmpdir:
            c_path = os.path.join(tmpdir, "test_cb.c")
            bin_path = os.path.join(tmpdir, "test_cb")
            with open(c_path, "w", encoding="utf-8") as f:
                f.write(c_program)
            subprocess.run(
                [cc, "-Wall", "-Wextra", "-Werror", c_path, "-o", bin_path],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run([bin_path], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
