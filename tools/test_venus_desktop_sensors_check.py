#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side verification for #128 dconf defaults and desktop sensor/backlight checks."""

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
ROOTFS_BUILD = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "build-venus-rootfs.sh")
CHECK_SCRIPT = os.path.join(
    REPO_ROOT, "Documentation", "xiaomi-venus", "venus-desktop-sensors-check"
)


def load_check_module():
    loader = importlib.machinery.SourceFileLoader("venus_desktop_sensors_check", CHECK_SCRIPT)
    spec = importlib.util.spec_from_loader("venus_desktop_sensors_check", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class VenusDesktopSensorsCheckTest(unittest.TestCase):
    def test_rootfs_sync_populates_ambient_and_orientation_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            # Stage stub systemctl/dconf-free tree and run venus-rootfs-sync --root --src.
            subprocess.run(
                [ROOTFS_SYNC, "--root", root, "--src", os.path.dirname(ROOTFS_SYNC)],
                check=True,
                capture_output=True,
                text=True,
            )
            dconf_file = os.path.join(root, "etc", "dconf", "db", "local.d", "00-venus-unlocked")
            self.assertTrue(os.path.isfile(dconf_file))
            installed_check = os.path.join(root, "usr", "local", "bin", "venus-desktop-sensors-check")
            self.assertTrue(os.path.isfile(installed_check) and os.access(installed_check, os.X_OK))
            with open(ROOTFS_BUILD, encoding="utf-8") as f:
                self.assertIn("usr/local/bin/venus-desktop-sensors-check", f.read())

            sysroot = os.path.join(root, "sys")
            bl_dir = os.path.join(sysroot, "class", "backlight", "ae94000.dsi.0")
            os.makedirs(bl_dir, exist_ok=True)
            for name, val in (
                ("type", "raw\n"),
                ("brightness", "276\n"),
                ("actual_brightness", "276\n"),
                ("max_brightness", "2047\n"),
            ):
                with open(os.path.join(bl_dir, name), "w", encoding="utf-8") as f:
                    f.write(val)

            proc = subprocess.run(
                [
                    sys.executable,
                    CHECK_SCRIPT,
                    "--sysroot",
                    sysroot,
                    "--root",
                    root,
                    "--dconf-file",
                    dconf_file,
                    "--skip-cmds",
                    "--json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["status"], "READY")
            self.assertEqual(rep["dconf"]["ambient_enabled"], "true")
            self.assertEqual(rep["dconf"]["orientation_lock"], "false")
            self.assertEqual(rep["backlight"]["ae94000.dsi.0"]["max_brightness"], "2047")

    def test_check_detects_missing_ambient_or_backlight(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_dconf = os.path.join(tmp, "00-bad")
            with open(bad_dconf, "w", encoding="utf-8") as f:
                f.write("[org/gnome/settings-daemon/plugins/power]\nambient-enabled=false\n")
            proc = subprocess.run(
                [
                    sys.executable,
                    CHECK_SCRIPT,
                    "--sysroot",
                    os.path.join(tmp, "empty_sys"),
                    "--root",
                    tmp,
                    "--dconf-file",
                    bad_dconf,
                    "--skip-cmds",
                    "--json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["status"], "GAPS_FOUND")
            self.assertEqual(len(rep["gaps"]), 3)

    def test_accel_mount_matrix_quirk_detection_and_wlr_randr_transform(self) -> None:
        mod = load_check_module()
        self.assertIsNotNone(mod.parse_accel_mount_matrix("0, 1, 0; -1, 0, 0; 0, 0, 1"))
        self.assertIsNone(mod.parse_accel_mount_matrix("0, 0, 0; 0, 0, 0; 0, 0, 0"))
        self.assertIsNone(mod.parse_accel_mount_matrix("1, 0, 0"))

        with tempfile.TemporaryDirectory() as root:
            udev_rules = os.path.join(root, "etc", "udev", "rules.d", "81-venus-accel.rules")
            static_rules = os.path.join(root, "etc", "udev", "rules.d", "82-venus-accel-static.rules")
            hwdb_file = os.path.join(root, "etc", "udev", "hwdb.d", "61-venus-sensor.hwdb")
            os.makedirs(os.path.dirname(udev_rules), exist_ok=True)
            os.makedirs(os.path.dirname(hwdb_file), exist_ok=True)
            with open(udev_rules, "w", encoding="utf-8") as f:
                f.write('KERNEL=="fastrpc-sdsp*", ENV{ACCEL_MOUNT_MATRIX}="0, 1, 0; -1, 0, 0; 0, 0, 1"\n')
            with open(static_rules, "w", encoding="utf-8") as f:
                f.write('KERNEL=="fastrpc-sdsp*", ENV{ACCEL_MOUNT_MATRIX}:="0, 1, 0; -1, 0, 0; 0, 0, 1"\n')
            with open(hwdb_file, "w", encoding="utf-8") as f:
                f.write("sensor:modalias:*\n ACCEL_MOUNT_MATRIX=0, -1, 0; 1, 0, 0; 0, 0, 1\n")
            scan = mod.inspect_udev_mount_matrix(root)
            self.assertEqual(scan["count"], 3)
            self.assertEqual([e["valid"] for e in scan["entries"]], ["yes", "yes", "yes"])

            bad_rules = os.path.join(root, "etc", "udev", "rules.d", "89-bad-accel.rules")
            with open(bad_rules, "w", encoding="utf-8") as f:
                f.write('KERNEL=="fastrpc-sdsp*", ENV{ACCEL_MOUNT_MATRIX}="broken-matrix"\n')
            dconf_file = os.path.join(root, "00-ok")
            with open(dconf_file, "w", encoding="utf-8") as f:
                f.write(
                    "[org/gnome/settings-daemon/plugins/power]\nambient-enabled=true\n"
                    "[org/gnome/settings-daemon/peripherals/touchscreen]\norientation-lock=false\n"
                )
            bl_dir = os.path.join(root, "sys", "class", "backlight", "ae94000.dsi.0")
            os.makedirs(bl_dir, exist_ok=True)
            with open(os.path.join(bl_dir, "max_brightness"), "w", encoding="utf-8") as f:
                f.write("2047\n")
            proc = subprocess.run(
                [
                    sys.executable,
                    CHECK_SCRIPT,
                    "--sysroot",
                    os.path.join(root, "sys"),
                    "--root",
                    root,
                    "--dconf-file",
                    dconf_file,
                    "--skip-cmds",
                    "--json",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["status"], "GAPS_FOUND")
            self.assertTrue(any("ACCEL_MOUNT_MATRIX" in g for g in rep["gaps"]))

        wlr_sample = (
            'HDMI-A-1 "Other"\n'
            "  Transform: 180\n"
            'DSI-1 "Xiaomi MI 11"\n'
            "  Enabled: yes\n"
            "  Transform: 90\n"
        )
        self.assertEqual(mod.parse_wlr_randr_transform(wlr_sample, "DSI-1"), "90")
        self.assertEqual(mod.ORIENTATION_TO_TRANSFORM["right-up"], "90")
        self.assertEqual(mod.ORIENTATION_TO_TRANSFORM["left-up"], "270")

        # Degenerate repeated-row unit matrix must fail orthogonality/det validation.
        self.assertIsNone(mod.parse_accel_mount_matrix("1, 0, 0; 1, 0, 0; 0, 0, 1"))
        # Valid reflected/swapped orthogonal mount matrix passes.
        self.assertEqual(
            mod.parse_accel_mount_matrix("0, -1, 0; 1, 0, 0; 0, 0, 1"),
            [0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0],
        )

        # Quoted gdbus introspect strings must strip cleanly and match wlr-randr transforms.
        dbus_sample = (
            "  interface net.hadess.SensorProxy {\n"
            "    properties:\n"
            "      readonly b HasAccelerometer = true;\n"
            "      readonly s AccelerometerOrientation = 'right-up';\n"
            "      readonly b HasAmbientLight = true;\n"
            "      readonly d LightLevel = 142.5;\n"
            "      readonly s LightLevelUnit = 'lux';\n"
            "  };\n"
        )
        props = mod.parse_sensor_proxy_output(dbus_sample)
        self.assertEqual(props["AccelerometerOrientation"], "right-up")
        self.assertEqual(props["LightLevelUnit"], "lux")
        self.assertTrue(mod.orientation_matches_transform(props["AccelerometerOrientation"], "90"))
        self.assertFalse(mod.orientation_matches_transform(props["AccelerometerOrientation"], "normal"))
        self.assertIsNone(mod.orientation_matches_transform("undefined", "normal"))

    def test_als_lux_to_brightness_mapping_logic(self) -> None:
        mod = load_check_module()
        dark_target = mod.expected_als_brightness_target(2.0, 2047)
        indoor_target = mod.expected_als_brightness_target(250.0, 2047)
        bright_target = mod.expected_als_brightness_target(1800.0, 2047)
        self.assertTrue(1 <= dark_target < indoor_target < bright_target <= 2047)
        self.assertTrue(mod.verify_als_brightness_response(5.0, dark_target, 500.0, bright_target, 2047))
        self.assertFalse(mod.verify_als_brightness_response(500.0, 1200, 100.0, 400, 2047))
        self.assertFalse(mod.verify_als_brightness_response(5.0, 400, 500.0, 2500, 2047))

    def test_mocked_live_probe_wayland_socket_and_strict_exit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "root")
            sysroot = os.path.join(td, "sys")
            runtime_dir = os.path.join(td, "runtime")
            bin_dir = os.path.join(td, "bin")
            os.makedirs(runtime_dir, exist_ok=True)
            os.makedirs(bin_dir, exist_ok=True)
            with open(os.path.join(runtime_dir, "wayland-1"), "w", encoding="utf-8") as f:
                f.write("")
            bl_dir = os.path.join(sysroot, "class", "backlight", "ae94000.dsi.0")
            os.makedirs(bl_dir, exist_ok=True)
            with open(os.path.join(bl_dir, "max_brightness"), "w", encoding="utf-8") as f:
                f.write("2047\n")
            dconf_file = os.path.join(td, "00-ok")
            with open(dconf_file, "w", encoding="utf-8") as f:
                f.write(
                    "[org/gnome/settings-daemon/plugins/power]\nambient-enabled=true\n"
                    "[org/gnome/settings-daemon/peripherals/touchscreen]\norientation-lock=false\n"
                )
            for tool, script in (
                ("systemctl", "#!/bin/sh\necho active\n"),
                ("loginctl", "#!/bin/sh\necho '1 1000 user seat0 wayland'\n"),
                ("wlr-randr", "#!/bin/sh\necho \"DISPLAY=$WAYLAND_DISPLAY\"\necho 'DSI-1 \"Xiaomi\"'\necho '  Transform: 90'\n"),
                (
                    "gdbus",
                    "#!/bin/sh\ncat <<'DBUS'\n"
                    "  interface net.hadess.SensorProxy {\n"
                    "    properties:\n"
                    "      readonly b HasAccelerometer = true;\n"
                    "      readonly s AccelerometerOrientation = 'right-up';\n"
                    "      readonly b HasAmbientLight = true;\n"
                    "      readonly d LightLevel = 120.0;\n"
                    "      readonly s LightLevelUnit = 'lux';\n"
                    "  };\n"
                    "DBUS\n",
                ),
            ):
                p = os.path.join(bin_dir, tool)
                with open(p, "w", encoding="utf-8") as f:
                    f.write(script)
                os.chmod(p, 0o755)

            env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
            env["PATH"] = f"{bin_dir}:{os.environ['PATH']}"
            ok = subprocess.run(
                [
                    sys.executable,
                    CHECK_SCRIPT,
                    "--sysroot",
                    sysroot,
                    "--root",
                    root,
                    "--dconf-file",
                    dconf_file,
                    "--runtime-dir",
                    runtime_dir,
                    "--strict",
                    "--json",
                ],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            rep = json.loads(ok.stdout)
            self.assertEqual(rep["status"], "READY")
            self.assertEqual(rep["wayland_transform"], "90")
            self.assertTrue(rep["orientation_matches_transform"])

            bad = subprocess.run(
                [sys.executable, CHECK_SCRIPT, "--sysroot", os.path.join(td, "no_sys"), "--root", root, "--dconf-file", dconf_file, "--skip-cmds", "--strict"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(bad.returncode, 1)

            # Live check catches missing /etc/dconf/db/local when /etc/dconf/profile/user is present.
            os.makedirs(os.path.join(root, "etc", "dconf", "profile"), exist_ok=True)
            os.makedirs(os.path.join(root, "etc", "dconf", "db"), exist_ok=True)
            with open(os.path.join(root, "etc", "dconf", "profile", "user"), "w", encoding="utf-8") as f:
                f.write("user-db:user\nsystem-db:local\n")
            missing_db = subprocess.run(
                [
                    sys.executable,
                    CHECK_SCRIPT,
                    "--sysroot",
                    sysroot,
                    "--root",
                    root,
                    "--dconf-file",
                    dconf_file,
                    "--runtime-dir",
                    runtime_dir,
                    "--strict",
                    "--json",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(missing_db.returncode, 1)
            self.assertTrue(any("dconf update" in g for g in json.loads(missing_db.stdout)["gaps"]))

            with open(os.path.join(root, "etc", "dconf", "db", "local"), "w", encoding="utf-8") as f:
                f.write("GVariant\n")
            fresh_db = subprocess.run(
                [
                    sys.executable,
                    CHECK_SCRIPT,
                    "--sysroot",
                    sysroot,
                    "--root",
                    root,
                    "--dconf-file",
                    dconf_file,
                    "--runtime-dir",
                    runtime_dir,
                    "--strict",
                    "--json",
                ],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            fresh_rep = json.loads(fresh_db.stdout)
            self.assertEqual(fresh_rep["status"], "READY")
            self.assertTrue(fresh_rep["dconf"]["profile_has_local"])
            self.assertTrue(fresh_rep["dconf"]["compiled_db_present"])


if __name__ == "__main__":
    unittest.main()
