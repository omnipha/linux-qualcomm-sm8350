#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for venus-wifi-init and NetworkManager Wi-Fi config (#68)."""

import configparser
import os
import re
import stat
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
WIFI_INIT = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-wifi-init")
ROOTFS_SYNC = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-rootfs-sync")


def _write_exe(path: str, body: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


class VenusWlanPrepTest(unittest.TestCase):
    def _run_wifi_init(self, initial_mac: str, serial: str = "0x1234abcd") -> list[str]:
        with tempfile.TemporaryDirectory() as tmpdir:
            bin_dir = os.path.join(tmpdir, "bin")
            os.makedirs(bin_dir)
            log_file = os.path.join(tmpdir, "cmds.log")

            for tool in ("modprobe", "rfkill", "iw"):
                _write_exe(
                    os.path.join(bin_dir, tool),
                    f'#!/bin/sh\nprintf "%s %s\\n" "{tool}" "$*" >> "{log_file}"\n',
                )
            _write_exe(
                os.path.join(bin_dir, "ip"),
                f'#!/bin/sh\nprintf "ip %s\\n" "$*" >> "{log_file}"\n',
            )

            sys_net = os.path.join(tmpdir, "sys_net")
            iface_dir = os.path.join(sys_net, "wlp1s0")
            os.makedirs(os.path.join(iface_dir, "wireless"))
            with open(os.path.join(iface_dir, "address"), "w", encoding="utf-8") as f:
                f.write(initial_mac + "\n")

            serial_file = os.path.join(tmpdir, "serial_number")
            with open(serial_file, "w", encoding="utf-8") as f:
                f.write(serial + "\n")

            env = dict(os.environ)
            env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
            env["VENUS_SYS_NET"] = sys_net
            env["VENUS_SOC_SERIAL"] = serial_file
            env["VENUS_MACHINE_ID"] = os.path.join(tmpdir, "missing-machine-id")

            subprocess.run(["/bin/sh", WIFI_INIT], env=env, check=True)
            with open(log_file, encoding="utf-8") as f:
                return [line.strip() for line in f]

    def test_shell_syntax(self) -> None:
        subprocess.run(["/bin/sh", "-n", WIFI_INIT], check=True)
        subprocess.run(["bash", "-n", ROOTFS_SYNC], check=True)

    def test_valid_unicast_mac_preserved(self) -> None:
        cmds = self._run_wifi_init("02:11:22:33:44:55")
        self.assertFalse(any(" address " in c for c in cmds), cmds)
        self.assertIn("ip link set dev wlp1s0 up", cmds)
        self.assertIn("iw dev wlp1s0 set power_save off", cmds)

    def test_zero_or_multicast_mac_replaced_deterministically(self) -> None:
        for bad_mac in ("00:00:00:00:00:00", "01:00:5e:00:00:01", ""):
            cmds_a = self._run_wifi_init(bad_mac)
            cmds_b = self._run_wifi_init(bad_mac)
            self.assertEqual(cmds_a, cmds_b)

            addr_cmds = [c for c in cmds_a if c.startswith("ip link set dev wlp1s0 address ")]
            self.assertEqual(len(addr_cmds), 1, cmds_a)
            assigned = addr_cmds[0].split()[-1]
            self.assertRegex(assigned, r"^02:00:[0-9a-f]{2}:[0-9a-f]{2}:[0-9a-f]{2}:[0-9a-f]{2}$")
            down_idx = cmds_a.index("ip link set dev wlp1s0 down")
            addr_idx = cmds_a.index(addr_cmds[0])
            up_idx = cmds_a.index("ip link set dev wlp1s0 up")
            self.assertLess(down_idx, addr_idx)
            self.assertLess(addr_idx, up_idx)

    def test_rootfs_sync_disables_nm_scan_mac_randomization(self) -> None:
        with open(ROOTFS_SYNC, encoding="utf-8") as f:
            script = f.read()

        m = re.search(
            r'cat > "\$\{ROOT\}/etc/NetworkManager/conf\.d/20-venus-wifi\.conf" <<\'EOF\'\n(.*?)\nEOF',
            script,
            re.S,
        )
        self.assertIsNotNone(m, "20-venus-wifi.conf heredoc missing in venus-rootfs-sync")
        cp = configparser.ConfigParser()
        cp.read_string(m.group(1))
        self.assertEqual(cp.get("device-venus-wifi", "match-device"), "interface-name:wlp*;interface-name:wlan*")
        self.assertEqual(cp.get("device-venus-wifi", "wifi.scan-rand-mac-address"), "no")


if __name__ == "__main__":
    unittest.main()
