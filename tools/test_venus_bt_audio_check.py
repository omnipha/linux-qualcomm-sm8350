#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side verification for #129 PipeWire/WirePlumber BT audio staging and probe."""

import importlib.machinery
import importlib.util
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


def load_check_module():
    loader = importlib.machinery.SourceFileLoader("venus_bt_audio_check", CHECK_BIN)
    spec = importlib.util.spec_from_loader("venus_bt_audio_check", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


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
            "usr/local/bin/venus-bt-audio-check",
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
                [ROOTFS_SYNC, "--root", root, "--src", os.path.dirname(ROOTFS_SYNC)],
                check=True,
                capture_output=True,
                text=True,
            )
            installed_check = os.path.join(root, "usr", "local", "bin", "venus-bt-audio-check")
            self.assertTrue(os.path.isfile(installed_check) and os.access(installed_check, os.X_OK))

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

    def test_mac_redaction_covers_colon_and_pipewire_underscore_names(self) -> None:
        mod = load_check_module()
        sample = (
            "Device AA:BB:CC:DD:EE:FF Speaker\n"
            "54\tbluez_output.AA_BB_CC_DD_EE_FF.1\tPipeWire\ts16le 2ch 48000Hz\tRUNNING\n"
            "12\tbluez_card.11_22_33_44_55_66\tmodule-bluez5-device.c\n"
        )
        redacted = mod.redact_macs(sample)
        self.assertNotIn("AA:BB:CC", redacted)
        self.assertNotIn("AA_BB_CC", redacted)
        self.assertNotIn("11_22_33", redacted)
        self.assertIn("Device <BT_MAC> Speaker", redacted)
        self.assertIn("bluez_output.<BT_MAC>.1", redacted)
        self.assertIn("bluez_card.<BT_MAC>", redacted)

    def test_pairing_and_a2dp_audio_routing_validation(self) -> None:
        mod = load_check_module()
        bt_info_ok = (
            "Device AA:BB:CC:DD:EE:FF (public)\n"
            "\tPaired: yes\n"
            "\tTrusted: yes\n"
            "\tConnected: yes\n"
            "\tUUID: Audio Sink                (0000110b-0000-1000-8000-00805f9b34fb)\n"
        )
        cards_ok = "12\tbluez_card.AA_BB_CC_DD_EE_FF\tapi.bluez5\n"
        sinks_ok = "54\tbluez_output.AA_BB_CC_DD_EE_FF.1\tPipeWire\tfloat32le 2ch 48000Hz\tRUNNING\n"
        ok_res = mod.validate_a2dp_routing(bt_info_ok, cards_ok, sinks_ok)
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["bluez_sinks"][0]["name"], "bluez_output.<BT_MAC>.1")

        # Missing Audio Sink UUID or suspended sink must fail routing validation cleanly.
        bt_no_a2dp = "Device AA:BB:CC:DD:EE:FF\n\tPaired: yes\n\tConnected: yes\n"
        sinks_susp = "54\tbluez_output.AA_BB_CC_DD_EE_FF.1\tPipeWire\tfloat32le 2ch 48000Hz\tSUSPENDED\n"
        bad_res = mod.validate_a2dp_routing(bt_no_a2dp, cards_ok, sinks_susp)
        self.assertFalse(bad_res["ok"])
        self.assertEqual(len(bad_res["reasons"]), 2)

    def test_missing_uinput_hci_or_spa_reports_gaps(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            proc = subprocess.run(
                [
                    sys.executable,
                    CHECK_BIN,
                    "--root",
                    empty,
                    "--sysroot",
                    empty,
                    "--dev-root",
                    empty,
                    "--skip-cmds",
                    "--json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["status"], "GAPS_FOUND")
            self.assertGreaterEqual(len(rep["gaps"]), 5)


if __name__ == "__main__":
    unittest.main()
