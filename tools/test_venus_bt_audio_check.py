#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side verification for #129 PipeWire/WirePlumber BT audio staging and probe."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOTFS_SYNC = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-rootfs-sync")
BUILD_ROOTFS = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "build-venus-rootfs.sh")
DEFCONFIG = os.path.join(REPO_ROOT, "arch", "arm64", "configs", "omnipha_sm8350_defconfig")
CHECK_BIN = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-bt-audio-check")


class VenusBtAudioCheckTest(unittest.TestCase):
    def test_rootfs_recipe_and_defconfig_include_bt_audio_stack(self) -> None:
        with open(DEFCONFIG, encoding="utf-8") as f:
            defcfg = f.read()
        for sym in ("CONFIG_BT=y", "CONFIG_BT_HCIUART_QCA=y", "CONFIG_UHID=m", "CONFIG_INPUT_UINPUT=y"):
            self.assertIn(sym, defcfg)

        with open(BUILD_ROOTFS, encoding="utf-8") as f:
            script = f.read()
        for pkg in (
            "pipewire",
            "pipewire-pulse",
            "wireplumber",
            "libspa-0.2-bluetooth",
            "pipewire-alsa",
            "pulseaudio-utils",
        ):
            self.assertIn(pkg, script)

    def test_rootfs_sync_enables_user_pipewire_units_and_check_passes(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            # Stage minimal user, PipeWire/WirePlumber units, and SPA bluez5 plugin.
            os.makedirs(os.path.join(root, "etc"), exist_ok=True)
            with open(os.path.join(root, "etc", "passwd"), "w", encoding="utf-8") as f:
                f.write("user:x:1000:1000::/home/user:/bin/bash\n")

            unit_dir = os.path.join(root, "usr", "lib", "systemd", "user")
            os.makedirs(unit_dir, exist_ok=True)
            for u in (
                "pipewire.socket",
                "pipewire-pulse.socket",
                "pipewire.service",
                "pipewire-pulse.service",
                "wireplumber.service",
            ):
                with open(os.path.join(unit_dir, u), "w", encoding="utf-8") as f:
                    f.write("[Unit]\nDescription=stub\n")

            spa_dir = os.path.join(root, "usr", "lib", "aarch64-linux-gnu", "spa-0.2", "bluez5")
            os.makedirs(spa_dir, exist_ok=True)
            with open(os.path.join(spa_dir, "libspa-bluez5.so"), "wb") as f:
                f.write(b"\x7fELF")

            subprocess.run(
                [ROOTFS_SYNC, "--root", root],
                check=True,
                capture_output=True,
                text=True,
            )

            sysroot = os.path.join(root, "sys")
            devroot = os.path.join(root, "dev")
            os.makedirs(os.path.join(sysroot, "class", "bluetooth", "hci0"), exist_ok=True)
            os.makedirs(devroot, exist_ok=True)
            for devnode in ("uinput", "uhid"):
                with open(os.path.join(devroot, devnode), "wb") as f:
                    f.write(b"")

            proc = subprocess.run(
                [
                    sys.executable,
                    CHECK_BIN,
                    "--root",
                    root,
                    "--sysroot",
                    sysroot,
                    "--dev-root",
                    devroot,
                    "--skip-cmds",
                    "--json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["status"], "READY")
            self.assertEqual(rep["hci_nodes"], ["hci0"])
            self.assertTrue(rep["layout"]["linger_user"])
            self.assertTrue(all(rep["layout"]["user_units"].values()))


if __name__ == "__main__":
    unittest.main()
