#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side regression tests for persistent 300 s display idle blank without lock or suspend (#108)."""

import configparser
import os
import shutil
import struct
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
VENUS_DOC_DIR = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus")
ROOTFS_SYNC = os.path.join(VENUS_DOC_DIR, "venus-rootfs-sync")
BUILD_ROOTFS = os.path.join(VENUS_DOC_DIR, "build-venus-rootfs.sh")


class VenusIdleBlankTest(unittest.TestCase):
    def _assert_expected_rootfs(self, root: str) -> None:
        profile_path = os.path.join(root, "etc", "dconf", "profile", "user")
        with open(profile_path, encoding="utf-8") as f:
            profile_lines = [line.strip() for line in f if line.strip()]
        self.assertEqual(profile_lines, ["user-db:user", "system-db:local"])

        keyfile_path = os.path.join(root, "etc", "dconf", "db", "local.d", "00-venus-unlocked")
        cp = configparser.ConfigParser()
        cp.read(keyfile_path, encoding="utf-8")

        self.assertEqual(cp.get("org/gnome/desktop/session", "idle-delay"), "uint32 300")
        self.assertEqual(cp.get("org/gnome/desktop/screensaver", "idle-activation-enabled"), "true")
        self.assertEqual(cp.get("org/gnome/desktop/screensaver", "lock-enabled"), "false")
        self.assertEqual(cp.get("org/gnome/desktop/screensaver", "lock-delay"), "uint32 0")
        self.assertEqual(cp.get("org/gnome/desktop/lockdown", "disable-lock-screen"), "true")
        self.assertEqual(cp.get("sm/puri/phosh/lockscreen", "require-unlock"), "false")
        self.assertEqual(cp.get("mobi/phosh/shell/lockscreen", "require-unlock"), "false")
        self.assertEqual(cp.get("org/gnome/settings-daemon/plugins/power", "sleep-inactive-ac-type"), "'nothing'")
        self.assertEqual(cp.get("org/gnome/settings-daemon/plugins/power", "sleep-inactive-battery-type"), "'nothing'")

        sleep_dropin = os.path.join(root, "etc", "systemd", "sleep.conf.d", "10-venus-no-suspend.conf")
        sleep_cp = configparser.ConfigParser()
        sleep_cp.read(sleep_dropin, encoding="utf-8")
        self.assertEqual(sleep_cp.get("Sleep", "AllowSuspend"), "no")
        for target in ("sleep.target", "suspend.target", "hibernate.target", "hybrid-sleep.target"):
            self.assertEqual(os.readlink(os.path.join(root, "etc", "systemd", "system", target)), "/dev/null")

        compiled_db = os.path.join(root, "etc", "dconf", "db", "local")
        if shutil.which("dconf"):
            self.assertTrue(os.path.isfile(compiled_db), "compiled dconf db /etc/dconf/db/local missing")
            with open(compiled_db, "rb") as f:
                raw_db = f.read()
            self.assertTrue(raw_db.startswith(b"GVariant"))
            self.assertIn(struct.pack("<I", 300) + b"\x00u", raw_db)
            ref_db = os.path.join(root, "ref-local")
            subprocess.run(
                ["dconf", "compile", ref_db, os.path.join(root, "etc", "dconf", "db", "local.d")],
                check=True,
            )
            with open(ref_db, "rb") as f:
                self.assertEqual(raw_db, f.read())

    def test_shell_syntax(self) -> None:
        subprocess.run(["/bin/sh", "-n", ROOTFS_SYNC], check=True)
        subprocess.run(["bash", "-n", BUILD_ROOTFS], check=True)

    def test_fresh_rootfs_and_resync_overwrite_keep_300s_idle_blank(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = os.path.join(tmpdir, "root")
            os.makedirs(os.path.join(root, "etc", "systemd", "system"))

            # First sync onto a clean rootfs tree.
            subprocess.run(
                ["/bin/sh", ROOTFS_SYNC, "--root", root, "--src", VENUS_DOC_DIR],
                check=True,
                capture_output=True,
                text=True,
            )
            self._assert_expected_rootfs(root)

            # Simulate an older rootfs carrying stale idle-delay=0 before a resync.
            keyfile_path = os.path.join(root, "etc", "dconf", "db", "local.d", "00-venus-unlocked")
            with open(keyfile_path, "w", encoding="utf-8") as f:
                f.write("[org/gnome/desktop/screensaver]\nidle-activation-enabled=false\n"
                        "[org/gnome/desktop/session]\nidle-delay=uint32 0\n")
            if shutil.which("dconf"):
                subprocess.run(["dconf", "update", os.path.join(root, "etc", "dconf", "db")], check=True)

            # Re-syncing restores 300 s idle blank without lock or suspend and recompiles local DB.
            subprocess.run(
                ["/bin/sh", ROOTFS_SYNC, "--root", root, "--src", VENUS_DOC_DIR],
                check=True,
                capture_output=True,
                text=True,
            )
            self._assert_expected_rootfs(root)

    def test_build_rootfs_contract_enforces_idle_blank(self) -> None:
        with open(BUILD_ROOTFS, encoding="utf-8") as f:
            txt = f.read()
        self.assertIn("idle-delay=uint32 300", txt)
        self.assertIn("idle-activation-enabled=true", txt)
        self.assertIn("/etc/dconf/db/local", txt)


if __name__ == "__main__":
    unittest.main()
