#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for venus-boot-ok and qbootctl integration (#107)."""

import configparser
import os
import stat
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
VENUS_DOC_DIR = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus")
ROOTFS_SYNC = os.path.join(VENUS_DOC_DIR, "venus-rootfs-sync")
UFS_VERIFY = os.path.join(VENUS_DOC_DIR, "venus-ufs-verify")
BUILD_ROOTFS = os.path.join(VENUS_DOC_DIR, "build-venus-rootfs.sh")


def _write_exe(path: str, body: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


class VenusBootOkTest(unittest.TestCase):
    def _sync_temp_root(self, tmpdir: str, with_qbootctl_unit: bool = True) -> str:
        root = os.path.join(tmpdir, "root")
        os.makedirs(os.path.join(root, "etc", "systemd", "system"))
        if with_qbootctl_unit:
            unit_dir = os.path.join(root, "usr", "lib", "systemd", "system")
            os.makedirs(unit_dir)
            with open(os.path.join(unit_dir, "qbootctl.service"), "w", encoding="utf-8") as f:
                f.write("[Unit]\nDescription=qbootctl\n")
        subprocess.run(
            ["/bin/sh", ROOTFS_SYNC, "--root", root, "--src", VENUS_DOC_DIR],
            check=True,
            capture_output=True,
            text=True,
        )
        return root

    def _run_boot_ok(
        self,
        *,
        usb_ready: bool = True,
        ssh_ready: bool = True,
        qbootctl_mode: str = "ok",
    ) -> tuple[subprocess.CompletedProcess[str], bool, list[str], str]:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._sync_temp_root(tmpdir)
            boot_ok_script = os.path.join(root, "usr", "local", "sbin", "venus-boot-ok")

            bin_dir = os.path.join(tmpdir, "bin")
            os.makedirs(bin_dir)
            run_dir = os.path.join(tmpdir, "run")
            kmsg = os.path.join(tmpdir, "kmsg")
            qboot_log = os.path.join(tmpdir, "qbootctl.log")

            ip_out = "2: usb0: <UP>\n    inet 172.16.42.1/24 scope global usb0\n" if usb_ready else ""
            _write_exe(
                os.path.join(bin_dir, "ip"),
                f"#!/bin/sh\ncat <<'EOF'\n{ip_out}EOF\n",
            )
            _write_exe(
                os.path.join(bin_dir, "systemctl"),
                f"#!/bin/sh\nexit {0 if ssh_ready else 3}\n",
            )

            if qbootctl_mode != "missing":
                rc = 0 if qbootctl_mode in ("ok", "already") else 1
                msg = (
                    "SLOT _b: Marked boot successful"
                    if qbootctl_mode == "ok"
                    else ("SLOT _b: already marked successful" if qbootctl_mode == "already" else "Failed to mark")
                )
                _write_exe(
                    os.path.join(bin_dir, "qbootctl"),
                    "\n".join(
                        [
                            "#!/bin/sh",
                            f'boot_ok_exists=0; [ -e "{run_dir}/boot-ok" ] && boot_ok_exists=1',
                            f'printf "%s boot_ok=%s\\n" "$*" "$boot_ok_exists" >> "{qboot_log}"',
                            f'printf "%s\\n" "{msg}"',
                            f"exit {rc}",
                            "",
                        ]
                    ),
                )

            env = dict(os.environ)
            env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
            env["VENUS_RUN_DIR"] = run_dir
            env["VENUS_BOOT_OK_TIMEOUT"] = "1"
            env["VENUS_KMSG"] = kmsg

            res = subprocess.run(
                ["/bin/sh", boot_ok_script],
                env=env,
                capture_output=True,
                text=True,
            )
            boot_ok_present = os.path.exists(os.path.join(run_dir, "boot-ok"))
            calls: list[str] = []
            if os.path.exists(qboot_log):
                with open(qboot_log, encoding="utf-8") as f:
                    calls = [line.strip() for line in f]
            kmsg_txt = ""
            if os.path.exists(kmsg):
                with open(kmsg, encoding="utf-8") as f:
                    kmsg_txt = f.read()
            return res, boot_ok_present, calls, kmsg_txt

    def test_shell_syntax(self) -> None:
        subprocess.run(["/bin/sh", "-n", ROOTFS_SYNC], check=True)
        subprocess.run(["/bin/sh", "-n", UFS_VERIFY], check=True)
        subprocess.run(["bash", "-n", BUILD_ROOTFS], check=True)

    def test_marks_current_slot_successful_after_boot_ok(self) -> None:
        res, boot_ok, calls, kmsg = self._run_boot_ok(qbootctl_mode="ok")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(boot_ok)
        self.assertEqual(calls, ["-m boot_ok=1"])
        self.assertIn("disarmed watchdog", kmsg)
        self.assertIn("SLOT _b: Marked boot successful", kmsg)

    def test_idempotent_when_slot_already_marked_successful(self) -> None:
        res, boot_ok, calls, kmsg = self._run_boot_ok(qbootctl_mode="already")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(boot_ok)
        self.assertEqual(calls, ["-m boot_ok=1"])
        self.assertIn("already marked successful", kmsg)

    def test_keeps_watchdog_disarmed_when_qbootctl_missing_or_fails(self) -> None:
        res, boot_ok, calls, _ = self._run_boot_ok(qbootctl_mode="missing")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(boot_ok)
        self.assertEqual(calls, [])

        res_fail, boot_ok_fail, calls_fail, kmsg_fail = self._run_boot_ok(qbootctl_mode="fail")
        self.assertNotEqual(res_fail.returncode, 0)
        self.assertTrue(boot_ok_fail)
        self.assertEqual(calls_fail, ["-m boot_ok=1"])
        self.assertIn("qbootctl -m failed", kmsg_fail)

    def test_does_not_mark_slot_when_usb0_or_ssh_not_ready(self) -> None:
        for usb, ssh in ((False, True), (True, False)):
            res, boot_ok, calls, _ = self._run_boot_ok(usb_ready=usb, ssh_ready=ssh)
            self.assertNotEqual(res.returncode, 0)
            self.assertFalse(boot_ok)
            self.assertEqual(calls, [])

    def test_rootfs_sync_orders_qbootctl_service_and_build_script_requires_qbootctl(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = self._sync_temp_root(tmpdir, with_qbootctl_unit=True)
            dropin = os.path.join(root, "etc", "systemd", "system", "qbootctl.service.d", "10-venus-boot-ok.conf")
            self.assertTrue(os.path.isfile(dropin))
            cp = configparser.ConfigParser()
            cp.read(dropin, encoding="utf-8")
            self.assertEqual(cp.get("Unit", "After"), "venus-boot-ok.service")
            self.assertEqual(cp.get("Unit", "Requires"), "venus-boot-ok.service")
            self.assertEqual(cp.get("Unit", "ConditionPathExists"), "/run/boot-ok")

            wants = os.path.join(root, "etc", "systemd", "system", "multi-user.target.wants", "qbootctl.service")
            self.assertEqual(os.readlink(wants), "/usr/lib/systemd/system/qbootctl.service")

        with open(BUILD_ROOTFS, encoding="utf-8") as f:
            build_txt = f.read()
        self.assertIn("qbootctl", build_txt)
        self.assertIn("usr/bin/qbootctl", build_txt)
        self.assertIn("qbootctl.service.d/10-venus-boot-ok.conf", build_txt)

        with open(UFS_VERIFY, encoding="utf-8") as f:
            verify_txt = f.read()
        self.assertIn("command -v qbootctl", verify_txt)


if __name__ == "__main__":
    unittest.main()
