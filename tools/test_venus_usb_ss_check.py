#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Unit tests for Documentation/xiaomi-venus/venus-usb-ss-check (#127)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PROBE_BIN = os.path.join(
    REPO_ROOT, "Documentation", "xiaomi-venus", "venus-usb-ss-check"
)


def write_file(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def build_vmware006_sysroot(sysroot: str, gadget_speed: str | None) -> None:
    # Reproduce VMWARE006 cross-controller Type-C pairing at location 0x80000002:
    # - 0000:00:0d.0 owns usb2 (10000M), usb2-port2 location=0x80000002
    # - 0000:00:14.0 owns usb3 (480M) + usb4 (10000M), usb3-port2 location=0x80000002,
    #   usb3-port4/usb4-port2 location=0x80000004 (paired with each other)
    usb2_real = os.path.join(sysroot, "devices", "pci0000:00", "0000:00:0d.0", "usb2")
    usb3_real = os.path.join(sysroot, "devices", "pci0000:00", "0000:00:14.0", "usb3")
    usb4_real = os.path.join(sysroot, "devices", "pci0000:00", "0000:00:14.0", "usb4")
    os.makedirs(usb2_real, exist_ok=True)
    os.makedirs(usb3_real, exist_ok=True)
    os.makedirs(usb4_real, exist_ok=True)

    bus_devs = os.path.join(sysroot, "bus", "usb", "devices")
    os.makedirs(bus_devs, exist_ok=True)
    os.symlink(usb2_real, os.path.join(bus_devs, "usb2"))
    os.symlink(usb3_real, os.path.join(bus_devs, "usb3"))
    os.symlink(usb4_real, os.path.join(bus_devs, "usb4"))

    write_file(os.path.join(usb2_real, "idVendor"), "1d6b\n")
    write_file(os.path.join(usb2_real, "idProduct"), "0003\n")
    write_file(os.path.join(usb2_real, "speed"), "10000\n")
    write_file(os.path.join(usb2_real, "2-0:1.0", "usb2-port2", "location"), "0x80000002\n")
    write_file(
        os.path.join(usb2_real, "2-0:1.0", "usb2-port2", "state"),
        "configured\n" if gadget_speed == "5000" else "not attached\n",
    )
    write_file(os.path.join(usb3_real, "3-0:1.0", "usb3-port2", "location"), "0x80000002\n")
    write_file(
        os.path.join(usb3_real, "3-0:1.0", "usb3-port2", "state"),
        "configured\n" if gadget_speed == "480" else "not attached\n",
    )
    write_file(os.path.join(usb4_real, "4-0:1.0", "usb4-port2", "location"), "0x80000004\n")
    write_file(os.path.join(usb4_real, "4-0:1.0", "usb4-port2", "state"), "not attached\n")

    write_file(os.path.join(sysroot, "class", "typec", "port1", "data_role"), "[host]\n")
    write_file(os.path.join(sysroot, "class", "typec", "port1", "power_role"), "[source] sink\n")
    write_file(
        os.path.join(sysroot, "class", "typec", "port1", "port1-partner", "supports_usb_power_delivery"),
        "yes\n" if gadget_speed == "5000" else "no\n",
    )

    if gadget_speed == "480":
        dev = os.path.join(bus_devs, "3-2")
        write_file(os.path.join(dev, "idVendor"), "1d6b\n")
        write_file(os.path.join(dev, "idProduct"), "0104\n")
        write_file(os.path.join(dev, "speed"), "480\n")
        write_file(os.path.join(dev, "version"), "2.10\n")
        write_file(os.path.join(dev, "product"), "Xiaomi Mi 11 (SM8350)\n")
    elif gadget_speed == "5000":
        dev = os.path.join(bus_devs, "2-2")
        write_file(os.path.join(dev, "idVendor"), "1d6b\n")
        write_file(os.path.join(dev, "idProduct"), "0104\n")
        write_file(os.path.join(dev, "speed"), "5000\n")
        write_file(os.path.join(dev, "version"), "3.10\n")
        write_file(os.path.join(dev, "product"), "Xiaomi Mi 11 (SM8350)\n")


class VenusUsbSsCheckTest(unittest.TestCase):
    def run_probe(self, *args: str) -> dict:
        proc = subprocess.run(
            [sys.executable, PROBE_BIN, *args, "--skip-cmds", "--json"],
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(proc.stdout)

    def test_host_cross_controller_companion_and_hs_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as sysroot:
            build_vmware006_sysroot(sysroot, "480")
            rep = self.run_probe("--mode", "host", "--sysroot", sysroot)
            self.assertEqual(rep["status"], "HIGHSPEED_ONLY")
            ports = {p["port"]: p for p in rep["companion_ports"]}
            self.assertIn("usb2-port2", ports)
            self.assertIn("usb3-port2", ports)
            self.assertNotIn("usb4-port2", ports)
            self.assertEqual(ports["usb2-port2"]["controller"], "0000:00:0d.0")
            self.assertEqual(ports["usb2-port2"]["state"], "not attached")

    def test_host_superspeed_ok_and_absent(self) -> None:
        with tempfile.TemporaryDirectory() as sysroot:
            build_vmware006_sysroot(sysroot, "5000")
            rep = self.run_probe("--mode", "host", "--sysroot", sysroot)
            self.assertEqual(rep["status"], "SUPERSPEED_OK")

        with tempfile.TemporaryDirectory() as sysroot:
            build_vmware006_sysroot(sysroot, None)
            rep = self.run_probe("--mode", "host", "--sysroot", sysroot)
            self.assertEqual(rep["status"], "DEVICE_ABSENT")

        # Bootloader fastboot (18d1:d00d) must be classified as FASTBOOT_ONLY, not mainline HIGHSPEED_ONLY.
        with tempfile.TemporaryDirectory() as sysroot:
            build_vmware006_sysroot(sysroot, None)
            fb_dev = os.path.join(sysroot, "bus", "usb", "devices", "3-2")
            write_file(os.path.join(fb_dev, "idVendor"), "18d1\n")
            write_file(os.path.join(fb_dev, "idProduct"), "d00d\n")
            write_file(os.path.join(fb_dev, "speed"), "480\n")
            write_file(os.path.join(fb_dev, "version"), "2.10\n")
            write_file(os.path.join(fb_dev, "product"), "Android\n")
            fb_rep = self.run_probe("--mode", "host", "--sysroot", sysroot)
            self.assertEqual(fb_rep["status"], "FASTBOOT_ONLY")
            self.assertEqual(fb_rep["negotiated_speed_mbps"], 480)

    def test_device_host_accessory_and_orientation(self) -> None:
        with tempfile.TemporaryDirectory() as sysroot:
            write_file(os.path.join(sysroot, "class", "udc", "a600000.usb", "state"), "not attached\n")
            write_file(os.path.join(sysroot, "class", "udc", "a600000.usb", "maximum_speed"), "super-speed\n")
            write_file(os.path.join(sysroot, "class", "usb_role", "a600000.usb-role-switch", "role"), "host\n")
            write_file(os.path.join(sysroot, "class", "typec", "port0", "orientation"), "normal\n")
            write_file(os.path.join(sysroot, "class", "typec", "port0", "data_role"), "[host] device\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "usb2", "idVendor"), "1d6b\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "usb2", "idProduct"), "0003\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "usb2", "speed"), "10000\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "2-1", "idVendor"), "0781\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "2-1", "idProduct"), "5581\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "2-1", "speed"), "5000\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "2-1", "product"), "Ultra USB 3.0\n")

            rep = self.run_probe("--mode", "device", "--sysroot", sysroot)
            self.assertEqual(rep["status"], "SUPERSPEED_OK")
            self.assertEqual(rep["typec"]["port0"]["orientation"], "normal")
            self.assertEqual(len(rep["external_accessories"]), 1)
            self.assertEqual(rep["external_accessories"][0]["speed"], "5000")

    def test_device_high_speed_and_non_numeric_speed_and_rootfs_staging(self) -> None:
        # Device super-speed-plus (10000M), HOST_NO_ACCESSORY, and reverse orientation + driver bind detection.
        with tempfile.TemporaryDirectory() as sysroot:
            write_file(os.path.join(sysroot, "class", "udc", "a600000.usb", "state"), "configured\n")
            write_file(os.path.join(sysroot, "class", "udc", "a600000.usb", "current_speed"), "super-speed-plus\n")
            write_file(os.path.join(sysroot, "class", "usb_role", "a600000.usb-role-switch", "role"), "device\n")
            write_file(os.path.join(sysroot, "class", "typec", "port0", "orientation"), "reverse\n")
            write_file(os.path.join(sysroot, "bus", "platform", "drivers", "dwc3", "a600000.usb", "uevent"), "DRIVER=dwc3\n")
            write_file(
                os.path.join(sysroot, "bus", "platform", "drivers", "qcom-qmp-combo-phy", "88e8000.phy-ml", "uevent"),
                "DRIVER=qcom-qmp-combo-phy\n",
            )
            write_file(
                os.path.join(sysroot, "bus", "i2c", "drivers", "fsa4480", "0-0042", "uevent"),
                "DRIVER=fsa4480\n",
            )
            ssp_rep = self.run_probe("--mode", "device", "--sysroot", sysroot)
            self.assertEqual(ssp_rep["status"], "SUPERSPEED_OK")
            self.assertEqual(ssp_rep["negotiated_speed_mbps"], 10000)
            self.assertEqual(ssp_rep["typec"]["port0"]["orientation"], "reverse")
            self.assertTrue(ssp_rep["binds"]["dwc3_bound"])
            self.assertTrue(ssp_rep["binds"]["qmp_phy_bound"])
            self.assertTrue(ssp_rep["binds"]["fsa4480_bound"])

            # Switching to host role without an external accessory must report HOST_NO_ACCESSORY (not DEVICE_HIGHSPEED_ONLY).
            write_file(os.path.join(sysroot, "class", "usb_role", "a600000.usb-role-switch", "role"), "host\n")
            host_empty = self.run_probe("--mode", "device", "--sysroot", sysroot)
            self.assertEqual(host_empty["status"], "HOST_NO_ACCESSORY")
            self.assertEqual(host_empty["negotiated_speed_mbps"], 0)

        # Device high-speed UDC + unknown external speed does not crash or claim SuperSpeed.
        with tempfile.TemporaryDirectory() as sysroot:
            write_file(os.path.join(sysroot, "class", "udc", "a600000.usb", "state"), "configured\n")
            write_file(os.path.join(sysroot, "class", "udc", "a600000.usb", "current_speed"), "high-speed\n")
            write_file(os.path.join(sysroot, "class", "usb_role", "a600000.usb-role-switch", "role"), "device\n")
            rep = self.run_probe("--mode", "device", "--sysroot", sysroot)
            self.assertEqual(rep["status"], "DEVICE_HIGHSPEED_ONLY")

            write_file(os.path.join(sysroot, "class", "usb_role", "a600000.usb-role-switch", "role"), "host\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "1-1", "idVendor"), "1234\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "1-1", "idProduct"), "5678\n")
            write_file(os.path.join(sysroot, "bus", "usb", "devices", "1-1", "speed"), "unknown\n")
            rep2 = self.run_probe("--mode", "device", "--sysroot", sysroot)
            self.assertEqual(rep2["status"], "HOST_HIGHSPEED_ONLY")

        # Disconnected UDC reporting Linux's "UNKNOWN" speed string must report NO_LINK.
        with tempfile.TemporaryDirectory() as sysroot:
            write_file(os.path.join(sysroot, "class", "udc", "a600000.usb", "state"), "not attached\n")
            write_file(os.path.join(sysroot, "class", "udc", "a600000.usb", "current_speed"), "UNKNOWN\n")
            write_file(os.path.join(sysroot, "class", "usb_role", "a600000.usb-role-switch", "role"), "device\n")
            no_link = self.run_probe("--mode", "device", "--sysroot", sysroot)
            self.assertEqual(no_link["status"], "NO_LINK")
            self.assertEqual(no_link["negotiated_speed_mbps"], 0)

        # Rootfs sync stages /usr/local/bin/venus-usb-ss-check executable, and print_human runs cleanly.
        with tempfile.TemporaryDirectory() as td:
            root_dir = os.path.join(td, "root")
            os.makedirs(root_dir)
            subprocess.run(
                [
                    "sh",
                    os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-rootfs-sync"),
                    "--root",
                    root_dir,
                    "--src",
                    os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus"),
                ],
                check=True,
                capture_output=True,
            )
            inst = os.path.join(root_dir, "usr", "local", "bin", "venus-usb-ss-check")
            self.assertTrue(os.path.isfile(inst) and os.access(inst, os.X_OK))
            with open(
                os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "build-venus-rootfs.sh"),
                encoding="utf-8",
            ) as f:
                build_sh = f.read()
            self.assertIn("usr/local/bin/venus-usb-ss-check", build_sh)

            sysroot = os.path.join(td, "sys")
            build_vmware006_sysroot(sysroot, "480")
            human = subprocess.run(
                [sys.executable, inst, "--mode", "host", "--sysroot", sysroot, "--skip-cmds"],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("status=HIGHSPEED_ONLY", human.stdout)
            self.assertIn("companion usb2-port2 ctrl=0000:00:0d.0", human.stdout)


if __name__ == "__main__":
    unittest.main()
