#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for dwc3_qcom role-switch VBUS override (#126)."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DWC3_QCOM_SRC = os.path.join(REPO_ROOT, "drivers", "usb", "dwc3", "dwc3-qcom.c")
HOST_ADDR_SH = os.path.join(
    REPO_ROOT, "Documentation", "xiaomi-venus", "venus-usb-host-addr"
)
UDEV_RULES = os.path.join(
    REPO_ROOT, "Documentation", "xiaomi-venus", "95-venus-usb-gadget.rules"
)

HARNESS_HEADER = r"""
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

enum usb_role {
	USB_ROLE_NONE,
	USB_ROLE_HOST,
	USB_ROLE_DEVICE,
};

enum usb_dr_mode {
	USB_DR_MODE_UNKNOWN,
	USB_DR_MODE_HOST,
	USB_DR_MODE_PERIPHERAL,
	USB_DR_MODE_OTG,
};

struct dwc3 {
	enum usb_dr_mode role_switch_default_mode;
};

struct dwc3_qcom {
	void *dev;
	struct dwc3 dwc;
	enum usb_role current_role;
	bool last_vbus_override;
	int vbus_calls;
};

#define to_dwc3_qcom(d) ((struct dwc3_qcom *)((char *)(d) - __builtin_offsetof(struct dwc3_qcom, dwc)))
#define dev_dbg(dev, fmt, ...) ((void)(dev))
#define dev_info(dev, fmt, ...) ((void)(dev))

static int g_resume_err = 0;

static inline int pm_runtime_resume_and_get(void *dev)
{
	(void)dev;
	return g_resume_err;
}

static inline void pm_runtime_mark_last_busy(void *dev)
{
	(void)dev;
}

static inline void pm_runtime_put_sync(void *dev)
{
	(void)dev;
}

static void dwc3_qcom_vbus_override_enable(struct dwc3_qcom *qcom, bool enable)
{
	qcom->last_vbus_override = enable;
	qcom->vbus_calls++;
}
"""

HARNESS_MAIN = r"""
static int check_case(enum usb_dr_mode def_mode, enum usb_role init_role,
		      enum usb_role next_role, bool init_vbus,
		      bool exp_vbus, int exp_calls)
{
	struct dwc3_qcom qcom;

	memset(&qcom, 0, sizeof(qcom));
	qcom.dwc.role_switch_default_mode = def_mode;
	qcom.current_role = init_role;
	qcom.last_vbus_override = init_vbus;

	dwc3_qcom_set_role_notifier(&qcom.dwc, next_role);

	if (qcom.current_role != next_role ||
	    qcom.last_vbus_override != exp_vbus ||
	    qcom.vbus_calls != exp_calls) {
		fprintf(stderr,
			"FAIL def=%d init=%d next=%d -> role=%d vbus=%d calls=%d (exp vbus=%d calls=%d)\n",
			def_mode, init_role, next_role,
			qcom.current_role, qcom.last_vbus_override, qcom.vbus_calls,
			exp_vbus, exp_calls);
		return 1;
	}
	return 0;
}

int main(void)
{
	/* Peripheral default: transient USB_ROLE_NONE must keep VBUS override on. */
	if (check_case(USB_DR_MODE_PERIPHERAL, USB_ROLE_DEVICE, USB_ROLE_NONE, true, true, 1))
		return 1;
	/* Switching NONE -> HOST must disable VBUS override rather than asserting it. */
	if (check_case(USB_DR_MODE_PERIPHERAL, USB_ROLE_NONE, USB_ROLE_HOST, true, false, 1))
		return 1;
	/* Normal transitions HOST <-> DEVICE. */
	if (check_case(USB_DR_MODE_PERIPHERAL, USB_ROLE_DEVICE, USB_ROLE_HOST, true, false, 1))
		return 1;
	if (check_case(USB_DR_MODE_PERIPHERAL, USB_ROLE_HOST, USB_ROLE_DEVICE, false, true, 1))
		return 1;
	/* Host default: HOST -> NONE disables VBUS override. */
	if (check_case(USB_DR_MODE_HOST, USB_ROLE_HOST, USB_ROLE_NONE, true, false, 1))
		return 1;
	/* Same role is a no-op. */
	if (check_case(USB_DR_MODE_PERIPHERAL, USB_ROLE_DEVICE, USB_ROLE_DEVICE, true, true, 0))
		return 1;
	/* OTG default (non-host) keeps peripheral VBUS override enabled across USB_ROLE_NONE. */
	if (check_case(USB_DR_MODE_OTG, USB_ROLE_DEVICE, USB_ROLE_NONE, true, true, 1))
		return 1;
	/* pm_runtime_resume_and_get failure aborts cleanly without mutating role or VBUS. */
	{
		struct dwc3_qcom qcom;

		memset(&qcom, 0, sizeof(qcom));
		qcom.dwc.role_switch_default_mode = USB_DR_MODE_PERIPHERAL;
		qcom.current_role = USB_ROLE_DEVICE;
		qcom.last_vbus_override = true;
		g_resume_err = -16;
		dwc3_qcom_set_role_notifier(&qcom.dwc, USB_ROLE_HOST);
		g_resume_err = 0;
		if (qcom.current_role != USB_ROLE_DEVICE || qcom.vbus_calls != 0 || !qcom.last_vbus_override) {
			fprintf(stderr, "FAIL pm_runtime_resume_and_get error path mutated state\n");
			return 1;
		}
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


class Dwc3QcomRoleVbusTest(unittest.TestCase):
    def test_role_notifier_preserves_peripheral_vbus_on_none(self) -> None:
        cc = shutil.which("clang") or shutil.which("gcc") or shutil.which("cc")
        if not cc:
            self.skipTest("no host C compiler available")

        with open(DWC3_QCOM_SRC, encoding="utf-8") as f:
            src = f.read()

        helper_src = extract_c_function(
            src, r"^static bool dwc3_qcom_target_needs_vbus_override\([^\)]*\)\s*\{"
        )
        notifier_src = extract_c_function(
            src, r"^static void dwc3_qcom_set_role_notifier\([^\)]*\)\s*\{"
        )

        c_program = "\n".join([HARNESS_HEADER, helper_src, notifier_src, HARNESS_MAIN])
        with tempfile.TemporaryDirectory() as tmpdir:
            c_path = os.path.join(tmpdir, "test_dwc3_role.c")
            bin_path = os.path.join(tmpdir, "test_dwc3_role")
            with open(c_path, "w", encoding="utf-8") as f:
                f.write(c_program)
            subprocess.run(
                [cc, "-Wall", "-Wextra", "-Werror", c_path, "-o", bin_path],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run([bin_path], check=True, capture_output=True, text=True)

    def test_venus_usb_host_addr_dry_run_and_udev_rule(self) -> None:
        with open(UDEV_RULES, encoding="utf-8") as f:
            rules = f.read()
        self.assertIn('ATTR{idVendor}=="1d6b"', rules)
        self.assertIn('ATTR{idProduct}=="0104"', rules)
        self.assertIn('ATTR{serial}=="venus-*"', rules)
        self.assertIn('ATTR{power/control}="on"', rules)
        self.assertIn('ENV{NM_UNMANAGED}="1"', rules)
        self.assertIn("172.16.42.2/24", rules)

        with tempfile.TemporaryDirectory() as sysroot:
            dev_net = os.path.join(
                sysroot, "devices", "pci0000:00", "usb3", "3-2", "3-2:1.0", "net", "enx020000835002"
            )
            cls_net = os.path.join(sysroot, "class", "net", "enx020000835002")
            os.makedirs(dev_net, exist_ok=True)
            os.makedirs(cls_net, exist_ok=True)

            proc = subprocess.run(
                [
                    "sh",
                    HOST_ADDR_SH,
                    "--dry-run",
                    "--sysroot",
                    sysroot,
                    "/devices/pci0000:00/usb3/3-2/3-2:1.0/net/usb0",
                    "172.16.42.2/24",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("ip addr del 192.168.62.2/24 dev enx020000835002", proc.stdout)
            self.assertIn("ip addr replace 172.16.42.2/24 dev enx020000835002", proc.stdout)
            self.assertIn("ip link set enx020000835002 up", proc.stdout)

        # Also verify fallback to unrenamed usb0 and mocked live execution with ip wrapper.
        with tempfile.TemporaryDirectory() as td:
            sysroot = os.path.join(td, "sys")
            bin_dir = os.path.join(td, "bin")
            ip_log = os.path.join(td, "ip.log")
            host_log = os.path.join(td, "host-addr.log")
            dev_net = os.path.join(sysroot, "devices", "pci0000:00", "usb3", "3-2", "3-2:1.0", "net", "usb0")
            cls_net = os.path.join(sysroot, "class", "net", "usb0")
            os.makedirs(dev_net, exist_ok=True)
            os.makedirs(cls_net, exist_ok=True)
            os.makedirs(bin_dir, exist_ok=True)

            ip_shim = os.path.join(bin_dir, "ip")
            with open(ip_shim, "w", encoding="utf-8") as f:
                f.write(
                    f"#!/bin/sh\necho \"$*\" >> {ip_log!r}\nexit 0\n"
                )
            os.chmod(ip_shim, 0o755)

            dry_usb0 = subprocess.run(
                [
                    "sh",
                    HOST_ADDR_SH,
                    "--dry-run",
                    "--sysroot",
                    sysroot,
                    "/devices/pci0000:00/usb3/3-2/3-2:1.0/net/usb0",
                    "172.16.42.2/24",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("ip addr replace 172.16.42.2/24 dev usb0", dry_usb0.stdout)

            # Exercise non-dry-run with direct interface name (no wait loop) and check ip calls.
            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "VENUS_USB_SYSROOT": sysroot,
                "VENUS_USB_HOST_LOG": host_log,
            }
            subprocess.run(["sh", HOST_ADDR_SH, "usb0", "172.16.42.2/24"], env=env, check=True)
            import time
            for _ in range(25):
                if os.path.exists(host_log):
                    break
                time.sleep(0.05)
            with open(ip_log, encoding="utf-8") as f:
                ip_cmds = f.read()
            self.assertIn("addr del 192.168.62.2/24 dev usb0", ip_cmds)
            self.assertIn("addr replace 172.16.42.2/24 dev usb0", ip_cmds)
            self.assertIn("link set usb0 up", ip_cmds)

    def test_recover_script_and_docs_present(self) -> None:
        rec_sh = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-adsp-usb-recover.sh")
        with open(rec_sh, encoding="utf-8") as f:
            rec_text = f.read()
        self.assertIn("/dev/kmsg", rec_text)
        self.assertIn("venus-adsp-usb-recover: start", rec_text)
        self.assertIn("venus-adsp-usb-recover: done", rec_text)
        subprocess.run(["sh", "-n", rec_sh], check=True)


if __name__ == "__main__":
    unittest.main()
