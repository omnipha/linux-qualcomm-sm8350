#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side verification for #129 PipeWire/WirePlumber BT audio staging and probe."""

import configparser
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

        # Missing sink state column must report state unavailable rather than vacuous SUSPENDED.
        sinks_no_state = "54\tbluez_output.AA_BB_CC_DD_EE_FF.1\tPipeWire\tfloat32le 2ch 48000Hz\n"
        no_state_res = mod.validate_a2dp_routing(bt_info_ok, cards_ok, sinks_no_state)
        self.assertFalse(no_state_res["ok"])
        self.assertIn("pipewire: bluez audio sink state unavailable", no_state_res["reasons"])

        # Verbose sink parsing must extract codec/profile and scrub MAC addresses.
        sinks_verbose = (
            "Sink #54\n"
            "\tState: IDLE\n"
            "\tName: bluez_output.AA_BB_CC_DD_EE_FF.1\n"
            '\t\tapi.bluez5.codec = "aac"\n'
            '\t\tapi.bluez5.profile = "a2dp-sink"\n'
        )
        parsed = mod.parse_pactl_a2dp_sinks(sinks_verbose)
        self.assertEqual(
            parsed,
            [
                {
                    "name": "bluez_output.<BT_MAC>.1",
                    "state": "IDLE",
                    "codec": "aac",
                    "profile": "a2dp-sink",
                }
            ],
        )

    def test_live_collect_report_flags_inactive_units_unpairable_and_missing_endpoints(self) -> None:
        mod = load_check_module()
        with tempfile.TemporaryDirectory() as root:
            sysroot = os.path.join(root, "sys")
            devroot = os.path.join(root, "dev")
            os.makedirs(os.path.join(sysroot, "class", "bluetooth", "hci0"), exist_ok=True)
            os.makedirs(devroot, exist_ok=True)
            open(os.path.join(devroot, "uinput"), "wb").close()
            open(os.path.join(devroot, "uhid"), "wb").close()
            os.makedirs(os.path.join(root, "var", "lib", "systemd", "linger"), exist_ok=True)
            open(os.path.join(root, "var", "lib", "systemd", "linger", "user"), "wb").close()
            for d in ("sockets.target.wants", "default.target.wants"):
                os.makedirs(os.path.join(root, "etc", "systemd", "user", d), exist_ok=True)
            for u in ("pipewire.socket", "pipewire-pulse.socket"):
                open(os.path.join(root, "etc", "systemd", "user", "sockets.target.wants", u), "wb").close()
            for u in ("pipewire.service", "pipewire-pulse.service", "wireplumber.service"):
                open(os.path.join(root, "etc", "systemd", "user", "default.target.wants", u), "wb").close()
            spa_dir = os.path.join(root, "usr", "lib", "aarch64-linux-gnu", "spa-0.2", "bluez5")
            os.makedirs(spa_dir, exist_ok=True)
            open(os.path.join(spa_dir, "libspa-bluez5.so"), "wb").close()

            orig_run = mod.run_cmd
            orig_geteuid = mod.os.geteuid
            try:
                mod.os.geteuid = lambda: 1000

                def fake_bad(cmd, env=None):
                    if cmd[:2] == ["systemctl", "is-active"]:
                        return "active" if cmd[2] != "bluetooth" else "inactive"
                    if "is-active" in cmd:
                        return "inactive" if cmd[-1] == "wireplumber" else "active"
                    if cmd == ["bluetoothctl", "show"]:
                        return "Controller 02:01:00:00:00:01\n\tPowered: yes\n\tPairable: no\n"
                    if cmd == ["busctl", "--system", "tree", "org.bluez"]:
                        return "/org/bluez/hci0\n"
                    return ""

                mod.run_cmd = fake_bad
                args = type("Args", (), {
                    "root": root,
                    "sysroot": sysroot,
                    "dev_root": devroot,
                    "runtime_dir": "/run/user/1000",
                    "skip_cmds": False,
                })()
                rep = mod.collect_report(args)
                self.assertEqual(rep["status"], "GAPS_FOUND")
                self.assertIn("systemd: bluetooth.service state=inactive", rep["gaps"])
                self.assertIn("systemd-user: wireplumber state=inactive", rep["gaps"])
                self.assertIn("bluetooth: controller Pairable!=yes", rep["gaps"])
                self.assertIn("bluez: no org.bluez.MediaEndpoint1 endpoints registered", rep["gaps"])

                def fake_ok(cmd, env=None):
                    if cmd[:2] == ["pactl", "list"]:
                        self.assertEqual(env["XDG_RUNTIME_DIR"], "/run/user/1000")
                        self.assertEqual(env["DBUS_SESSION_BUS_ADDRESS"], "unix:path=/run/user/1000/bus")
                    if "is-active" in cmd:
                        return "active"
                    if cmd == ["bluetoothctl", "show"]:
                        return "Controller 02:01:00:00:00:01\n\tName: venus\n\tPowered: yes\n\tPairable: yes\n"
                    if cmd == ["pactl", "list", "sinks", "short"]:
                        return "54\tbluez_output.AA_BB_CC_DD_EE_FF.1\tPipeWire\ts16le 2ch 48000Hz\tIDLE\n"
                    if cmd == ["pactl", "list", "sinks"]:
                        return 'Sink #54\n\tState: IDLE\n\tName: bluez_output.AA_BB_CC_DD_EE_FF.1\n\t\tapi.bluez5.codec = "sbc"\n\t\tapi.bluez5.profile = "a2dp-sink"\n'
                    if cmd == ["busctl", "--system", "tree", "org.bluez"]:
                        return "/org/bluez/hci0/sep1\n"
                    return ""

                mod.run_cmd = fake_ok
                rep_ok = mod.collect_report(args)
                self.assertEqual(rep_ok["status"], "READY")
                self.assertTrue(rep_ok["bt_controller"]["pairable"])
                self.assertEqual(rep_ok["a2dp_sink_details"][0]["codec"], "sbc")

                # When running as root (SSH), user commands must run via runuser -u user -- env ...,
                # and Media1 SupportedUUIDs satisfies A2DP stack readiness before a peer connects.
                mod.os.geteuid = lambda: 0
                seen_cmds: list[list[str]] = []

                def fake_root(cmd, env=None):
                    seen_cmds.append(cmd)
                    if cmd[:4] == ["runuser", "-u", "user", "--"]:
                        inner = cmd[7:]
                        if inner[:3] == ["systemctl", "--user", "is-active"]:
                            return "active"
                        return ""
                    if cmd[:2] == ["systemctl", "is-active"]:
                        return "active"
                    if cmd == ["bluetoothctl", "show"]:
                        return "Controller 02:01:00:00:00:01\n\tName: venus\n\tPowered: yes\n\tPairable: yes\n"
                    if cmd == ["busctl", "--system", "tree", "org.bluez"]:
                        return "/org/bluez/hci0\n"
                    if cmd[:3] == ["busctl", "--system", "get-property"]:
                        return 'as 2 "0000110a-0000-1000-8000-00805f9b34fb" "0000110b-0000-1000-8000-00805f9b34fb"'
                    return ""

                mod.run_cmd = fake_root
                rep_root = mod.collect_report(args)
                self.assertTrue(rep_root["media1_a2dp_ready"])
                self.assertEqual(rep_root["media_endpoints_found"], 0)
                self.assertNotIn("bluez: no org.bluez.MediaEndpoint1 endpoints registered", rep_root["gaps"])
                self.assertEqual(rep_root["gaps"], ["audio: no bluez_output A2DP sink enumerated in pactl"])
                self.assertTrue(any(c[:4] == ["runuser", "-u", "user", "--"] and "pactl" in c for c in seen_cmds))
                self.assertTrue(any(c[:4] == ["runuser", "-u", "user", "--"] and "systemctl" in c for c in seen_cmds))
            finally:
                mod.run_cmd = orig_run
                mod.os.geteuid = orig_geteuid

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
            self.assertGreaterEqual(len(rep["gaps"]), 6)

            strict_bad = subprocess.run(
                [sys.executable, CHECK_BIN, "--root", empty, "--sysroot", empty, "--dev-root", empty, "--skip-cmds", "--strict"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(strict_bad.returncode, 1)

    def test_rootfs_sync_installs_ssh_rescue_and_journal_timeout_safeguards(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "etc", "systemd", "system"), exist_ok=True)
            ssh_unit_dir = os.path.join(root, "usr", "lib", "systemd", "system")
            os.makedirs(ssh_unit_dir, exist_ok=True)
            with open(os.path.join(ssh_unit_dir, "ssh.service"), "w", encoding="utf-8") as f:
                f.write("[Unit]\nDescription=stub\n")

            env = os.environ.copy()
            env["VENUS_RESCUE_ALLOW_USERS"] = "user@mgmt.internal root@mgmt.internal"
            subprocess.run(
                [ROOTFS_SYNC, "--root", root, "--src", os.path.dirname(ROOTFS_SYNC)],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )

            with open(os.path.join(root, "etc", "ssh", "sshd_rescue_config"), encoding="utf-8") as f:
                rescue_cfg = f.read()
            for required in (
                "Port 2222",
                "UsePAM no",
                "PasswordAuthentication no",
                "KbdInteractiveAuthentication no",
                "PermitEmptyPasswords no",
                "PubkeyAuthentication yes",
                "AuthenticationMethods publickey",
                "PermitRootLogin prohibit-password",
                "AllowUsers user@mgmt.internal root@mgmt.internal",
            ):
                self.assertIn(required, rescue_cfg)

            jconf = configparser.ConfigParser()
            jconf.read(os.path.join(root, "etc", "systemd", "journald.conf.d", "99-venus-persistent.conf"))
            self.assertEqual(jconf.get("Journal", "Storage"), "persistent")
            self.assertEqual(jconf.get("Journal", "SystemMaxFileSize"), "4M")
            self.assertEqual(jconf.get("Journal", "RateLimitIntervalSec"), "30s")
            self.assertEqual(jconf.get("Journal", "RateLimitBurst"), "1000")

            nokmsg = configparser.ConfigParser()
            nokmsg.read(os.path.join(root, "etc", "systemd", "journald.conf.d", "90-venus-no-kmsg.conf"))
            self.assertEqual(nokmsg.get("Journal", "ReadKMsg"), "no")

            jd_dropin = configparser.ConfigParser()
            jd_dropin.read(
                os.path.join(root, "etc", "systemd", "system", "systemd-journald.service.d", "10-venus-timeout.conf")
            )
            self.assertEqual(jd_dropin.get("Service", "TimeoutStartSec"), "30s")
            self.assertEqual(jd_dropin.get("Service", "TimeoutStopSec"), "15s")

            u0_dropin = configparser.ConfigParser()
            u0_dropin.read(
                os.path.join(root, "etc", "systemd", "system", "user@0.service.d", "10-venus-timeout.conf")
            )
            self.assertEqual(u0_dropin.get("Service", "TimeoutStartSec"), "15s")
            self.assertEqual(u0_dropin.get("Service", "TimeoutStopSec"), "15s")

            rescue_path = os.path.join(root, "etc", "systemd", "system", "venus-ssh-rescue.service")
            rescue = configparser.ConfigParser(strict=False)
            rescue.read(rescue_path)
            exec_start = rescue.get("Service", "ExecStart")
            self.assertIn("-e", exec_start)
            self.assertIn("-f /etc/ssh/sshd_rescue_config", exec_start)
            self.assertEqual(rescue.get("Service", "StandardInput"), "null")
            self.assertEqual(rescue.get("Service", "StandardError"), "null")
            self.assertEqual(rescue.get("Service", "StandardOutput"), "null")

            want_link = os.path.join(
                root, "etc", "systemd", "system", "multi-user.target.wants", "venus-ssh-rescue.service"
            )
            self.assertTrue(os.path.islink(want_link))
            self.assertEqual(os.readlink(want_link), "/etc/systemd/system/venus-ssh-rescue.service")


if __name__ == "__main__":
    unittest.main()
