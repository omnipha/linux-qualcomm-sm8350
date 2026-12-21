#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for qcom_battmgr_sm8350_callback() ack completion (#68)."""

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
#define DIV_ROUND_CLOSEST(x, divisor) (((x) + ((divisor) / 2)) / (divisor))
#define strscpy(dst, src, count) snprintf((dst), (count), "%s", (src))

#define BATTMGR_STRING_LEN          128
#define BATTMGR_BAT_PROPERTY_GET    0x30
#define BATTMGR_USB_PROPERTY_GET    0x32
#define BATTMGR_USB_PROPERTY_SET    0x33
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
#define BATT_CHG_CTRL_START_THR     0x1d
#define BATT_CHG_CTRL_END_THR       0x1e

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

#define ARRAY_SIZE(arr) (sizeof(arr) / sizeof((arr)[0]))

enum power_supply_property {
	POWER_SUPPLY_PROP_STATUS = 0,
	POWER_SUPPLY_PROP_ONLINE = 4,
	POWER_SUPPLY_PROP_VOLTAGE_MAX = 11,
	POWER_SUPPLY_PROP_VOLTAGE_NOW = 13,
	POWER_SUPPLY_PROP_CURRENT_MAX = 19,
	POWER_SUPPLY_PROP_CURRENT_NOW = 21,
};

struct mutex {
	int locked;
};

static inline __attribute__((unused)) void mutex_lock(struct mutex *m)
{
	m->locked++;
}

static inline __attribute__((unused)) void mutex_unlock(struct mutex *m)
{
	m->locked--;
}

struct completion {
	unsigned int done;
};

static inline __attribute__((unused)) void complete(struct completion *c)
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
	int charge_time;
	int discharge_time;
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
	struct mutex lock;
	int error;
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

static inline __attribute__((unused)) int
qcom_battmgr_parse_usb_type(struct qcom_battmgr *battmgr, unsigned int val)
{
	(void)battmgr;
	return (int)val;
}
"""

HARNESS_MAIN = r"""
static int assert_bad_len_completes(u32 opcode, u32 property, size_t payload_len)
{
	struct qcom_battmgr battmgr;
	u8 buf[256];
	struct qcom_battmgr_message *resp = (struct qcom_battmgr_message *)buf;

	memset(&battmgr, 0, sizeof(battmgr));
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
	struct qcom_battmgr_message ok_resp;

	/* Regression from mb015: 0x13 (BATT_TTF_AVG) returned 132 bytes. */
	if (assert_bad_len_completes(BATTMGR_BAT_PROPERTY_GET, BATT_TTF_AVG, 132))
		return 1;
	/* Other invalid-payload branches inside qcom_battmgr_sm8350_callback(). */
	if (assert_bad_len_completes(BATTMGR_BAT_PROPERTY_GET, BATT_MODEL_NAME, 12))
		return 1;
	if (assert_bad_len_completes(BATTMGR_USB_PROPERTY_GET, USB_ONLINE, 132))
		return 1;
	if (assert_bad_len_completes(BATTMGR_WLS_PROPERTY_GET, WLS_ONLINE, 132))
		return 1;

	/* Valid response path keeps updating value and completing ack with error=0. */
	memset(&battmgr, 0, sizeof(battmgr));
	memset(&ok_resp, 0, sizeof(ok_resp));
	ok_resp.hdr.opcode = BATTMGR_BAT_PROPERTY_GET;
	ok_resp.intval.property = BATT_CAPACITY;
	ok_resp.intval.value = 7700;
	ok_resp.intval.result = 0;

	qcom_battmgr_sm8350_callback(&battmgr, &ok_resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(ok_resp.intval));
	if (battmgr.ack.done != 1 || battmgr.error != 0 || battmgr.status.percent != 77) {
		fprintf(stderr, "FAIL valid BATT_CAPACITY -> done=%u error=%d percent=%d\n",
			battmgr.ack.done, battmgr.error, battmgr.status.percent);
		return 1;
	}

	/* BATTMGR_USB_PROPERTY_SET acks cleanly with either 4-byte or 12-byte payload. */
	memset(&battmgr, 0, sizeof(battmgr));
	memset(&ok_resp, 0, sizeof(ok_resp));
	ok_resp.hdr.opcode = BATTMGR_USB_PROPERTY_SET;
	qcom_battmgr_sm8350_callback(&battmgr, &ok_resp,
				     sizeof(struct pmic_glink_hdr) + sizeof(__le32));
	if (battmgr.ack.done != 1 || battmgr.error != 0) {
		fprintf(stderr, "FAIL USB_PROPERTY_SET 4B ack -> done=%u error=%d\n",
			battmgr.ack.done, battmgr.error);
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

        cb_src = extract_c_function(
            src, r"^static void qcom_battmgr_sm8350_callback\([^\)]*\)\s*\{"
        )

        # None of the switch(opcode) branches may return before out_complete.
        switch_body = cb_src[cb_src.index("switch (opcode)"):]
        self.assertIn("goto out_complete;", switch_body)
        self.assertNotIn("return;", switch_body)

        c_program = "\n".join([HARNESS_HEADER, cb_src, HARNESS_MAIN])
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

    def test_wls_sm8350_update_clears_offline_properties(self) -> None:
        cc = shutil.which("clang") or shutil.which("gcc") or shutil.which("cc")
        if not cc:
            self.skipTest("no host C compiler available")

        with open(BATTMGR_SRC, encoding="utf-8") as f:
            src = f.read()

        self.assertIn('"bq28z610-0"', src)
        self.assertIn("ARRAY_SIZE(qcom_battmgr_battery)", src)

        wls_map_match = re.search(
            r"static const u8 sm8350_wls_prop_map\[\]\s*=\s*\{.*?\};",
            src,
            re.S,
        )
        self.assertIsNotNone(wls_map_match)
        wls_update_src = extract_c_function(
            src, r"^static int qcom_battmgr_wls_sm8350_update\([^\)]*\)\s*\{"
        )

        wls_test_harness = r"""
static int mock_online = 0;
static int mock_curr_now = 997000;
static int mock_curr_queries = 0;

static int qcom_battmgr_request_property(struct qcom_battmgr *battmgr, int opcode,
					 int property, u32 value)
{
	(void)opcode;
	(void)value;
	if (property == WLS_ONLINE) {
		battmgr->wireless.online = mock_online;
		return 0;
	}
	if (property == WLS_CURR_NOW) {
		mock_curr_queries++;
		battmgr->wireless.current_now = mock_curr_now;
		return 0;
	}
	return 0;
}
"""
        wls_test_main = r"""
int main(void)
{
	struct qcom_battmgr battmgr;

	memset(&battmgr, 0, sizeof(battmgr));
	battmgr.wireless.online = true;
	battmgr.wireless.voltage_now = 2000;
	battmgr.wireless.voltage_max = 9000000;
	battmgr.wireless.current_now = 997000;
	battmgr.wireless.current_max = 1000000;

	/* Offline wireless supply must zero stale/USB-bleed properties without querying WLS_CURR_NOW. */
	mock_online = 0;
	mock_curr_queries = 0;
	if (qcom_battmgr_wls_sm8350_update(&battmgr, POWER_SUPPLY_PROP_CURRENT_NOW) != 0)
		return 1;
	if (battmgr.lock.locked != 0 || mock_curr_queries != 0 ||
	    battmgr.wireless.online || battmgr.wireless.voltage_now ||
	    battmgr.wireless.voltage_max || battmgr.wireless.current_now ||
	    battmgr.wireless.current_max) {
		fprintf(stderr, "FAIL offline clear: locked=%d queries=%d online=%d V=%d I=%d\n",
			battmgr.lock.locked, mock_curr_queries, battmgr.wireless.online,
			battmgr.wireless.voltage_now, battmgr.wireless.current_now);
		return 2;
	}

	/* Online wireless supply queries requested property and reports live current. */
	mock_online = 1;
	mock_curr_now = 1234000;
	mock_curr_queries = 0;
	if (qcom_battmgr_wls_sm8350_update(&battmgr, POWER_SUPPLY_PROP_CURRENT_NOW) != 0)
		return 3;
	if (battmgr.lock.locked != 0 || mock_curr_queries != 1 ||
	    !battmgr.wireless.online || battmgr.wireless.current_now != 1234000) {
		fprintf(stderr, "FAIL online query: locked=%d queries=%d online=%d I=%d\n",
			battmgr.lock.locked, mock_curr_queries, battmgr.wireless.online,
			battmgr.wireless.current_now);
		return 4;
	}

	/* POWER_SUPPLY_PROP_ONLINE only queries WLS_ONLINE once. */
	mock_curr_queries = 0;
	if (qcom_battmgr_wls_sm8350_update(&battmgr, POWER_SUPPLY_PROP_ONLINE) != 0)
		return 5;
	if (battmgr.lock.locked != 0 || mock_curr_queries != 0)
		return 6;

	return 0;
}
"""
        c_program = "\n".join(
            [
                HARNESS_HEADER,
                wls_map_match.group(0),
                wls_test_harness,
                wls_update_src,
                wls_test_main,
            ]
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            c_path = os.path.join(tmpdir, "test_wls.c")
            bin_path = os.path.join(tmpdir, "test_wls")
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
