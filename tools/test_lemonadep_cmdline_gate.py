#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Unit tests for tools/lemonadep_cmdline_gate.py and root= packaging defaults (#103)."""

import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS_DIR = os.path.dirname(os.path.realpath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import lemonadep_cmdline_gate as gate  # noqa: E402
import lemonadep_hybrid_dtb as hybrid  # noqa: E402

NO_ROOT_CMDLINE = (
    "earlycon=tty0,115200n8 console=ttyMSM0,115200n8 console=tty0 "
    "loglevel=7 printk.time=1 clk_ignore_unused pd_ignore_unused nokaslr "
    "qcom_scm.download_mode=0 ramoops.ecc=16 panic_on_no_udc=1 "
    "panic=5 oops=panic lemonadep_watchdog=600"
)
GOOD_CMDLINE = f"{NO_ROOT_CMDLINE} root=PARTLABEL=linux rootfstype=ext4 rw rootwait"


def _build_minimal_dtb(tmpdir: str, name: str, bootargs: str | None) -> bytes:
    dts_path = os.path.join(tmpdir, f"{name}.dts")
    dtb_path = os.path.join(tmpdir, f"{name}.dtb")
    prop = f'\t\tbootargs = "{bootargs}";\n' if bootargs is not None else ""
    with open(dts_path, "w", encoding="utf-8") as f:
        f.write(f"/dts-v1/;\n\n/ {{\n\tchosen {{\n{prop}\t}};\n}};\n")
    subprocess.check_call(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb_path, dts_path])
    with open(dtb_path, "rb") as f:
        return f.read()


def _pad_page(data: bytes, page_size: int = 4096) -> bytes:
    rem = len(data) % page_size
    return data if rem == 0 else data + b"\x00" * (page_size - rem)


def _write_boot_v3(path: str, cmdline: str) -> None:
    hdr = struct.pack(
        "<8s9I1536s",
        b"ANDROID!",
        4096,  # kernel_size
        4096,  # ramdisk_size
        0,     # os_version
        1580,  # header_size
        0, 0, 0, 0,
        3,     # header_version
        cmdline.encode("utf-8"),
    )
    payload = _pad_page(hdr) + b"\x00" * 4096 + b"\x00" * 4096
    with open(path, "wb") as f:
        f.write(payload)


def _write_vendor_boot_v3(path: str, dtb_region: bytes, vendor_cmdline: str = "") -> None:
    hdr = struct.pack(
        "<8s5I2048sI16sIIQ",
        b"VNDRBOOT",
        3,              # header_version
        4096,           # page_size
        0x00008000,     # kernel_addr
        0x01000000,     # ramdisk_addr
        0,              # vendor_ramdisk_size
        vendor_cmdline.encode("utf-8"),
        0x00000100,     # tags_addr
        b"",            # name
        2112,           # header_size
        len(dtb_region),
        0x01F00000,     # dtb_addr
    )
    payload = _pad_page(hdr) + _pad_page(dtb_region)
    with open(path, "wb") as f:
        f.write(payload)


def _write_boot_v2(path: str, cmdline: str, dtb_bytes: bytes) -> None:
    page_size = 4096
    kernel = b"\x00" * page_size
    ramdisk = b"\x00" * page_size
    hdr = struct.pack(
        "<8s9II16s512s32s1024sIQIIQ",
        b"ANDROID!",
        len(kernel),
        0x00008000,
        len(ramdisk),
        0x01000000,
        0,
        0,
        0x00000100,
        page_size,
        2,              # header_version
        0,              # os_version
        b"",            # name
        cmdline[:511].encode("utf-8"),
        b"",            # id
        b"",            # extra_cmdline
        0, 0, 1660,     # recovery_dtbo_size, offset, header_size
        len(dtb_bytes),
        0x01F00000,
    )
    payload = _pad_page(hdr, page_size) + kernel + ramdisk + _pad_page(dtb_bytes, page_size)
    with open(path, "wb") as f:
        f.write(payload)


class EffectiveCmdlineUnitTest(unittest.TestCase):
    def test_default_hybrid_bootargs_has_root(self) -> None:
        self.assertEqual(gate.check_effective_cmdline("", hybrid.DEFAULT_BOOTARGS), [])

    def test_check_effective_cmdline_variants(self) -> None:
        self.assertEqual(gate.check_effective_cmdline(GOOD_CMDLINE, GOOD_CMDLINE), [])
        self.assertEqual(gate.check_effective_cmdline(GOOD_CMDLINE, NO_ROOT_CMDLINE), [])
        self.assertEqual(gate.check_effective_cmdline(NO_ROOT_CMDLINE, GOOD_CMDLINE), [])

        errs_missing = gate.check_effective_cmdline(NO_ROOT_CMDLINE, NO_ROOT_CMDLINE)
        self.assertIn("missing root=PARTLABEL=linux", errs_missing)
        self.assertIn("missing rootfstype=ext4", errs_missing)
        self.assertIn("missing rootwait", errs_missing)

        errs_wrong_root = gate.check_effective_cmdline(
            f"{NO_ROOT_CMDLINE} root=PARTLABEL=linux2 rootfstype=ext4 rootwait",
            "",
        )
        self.assertTrue(any("effective root=" in e for e in errs_wrong_root))

        errs_override = gate.check_effective_cmdline(
            f"{NO_ROOT_CMDLINE} root=/dev/ram0",
            GOOD_CMDLINE,
        )
        self.assertTrue(any("effective root=" in e for e in errs_override))

        errs_no_wait = gate.check_effective_cmdline(
            f"{NO_ROOT_CMDLINE} root=PARTLABEL=linux rootfstype=ext4",
            "",
        )
        self.assertEqual(errs_no_wait, ["missing rootwait"])


@unittest.skipUnless(shutil.which("dtc"), "dtc required")
class EffectiveCmdlineImageTest(unittest.TestCase):
    def test_v3_images_gate_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dtb_good = _build_minimal_dtb(td, "good", GOOD_CMDLINE)
            dtb_bad = _build_minimal_dtb(td, "bad", NO_ROOT_CMDLINE)
            dtb_other = _build_minimal_dtb(td, "other", "console=tty0")

            # Simulate multi-FDT stock vendor_boot region (padded dtb#0 + dtb#1).
            padded0_good = bytearray(dtb_good)
            padded_size = len(dtb_good) + 64
            struct.pack_into(">I", padded0_good, 4, padded_size)
            padded0_good.extend(b"\x00" * 64)
            region_good = bytes(padded0_good) + dtb_other

            boot_good = os.path.join(td, "boot_good.img")
            boot_bad = os.path.join(td, "boot_bad.img")
            vboot_good = os.path.join(td, "vboot_good.img")
            vboot_bad = os.path.join(td, "vboot_bad.img")

            _write_boot_v3(boot_good, GOOD_CMDLINE)
            _write_boot_v3(boot_bad, NO_ROOT_CMDLINE)
            _write_vendor_boot_v3(vboot_good, region_good, vendor_cmdline="androidboot.hardware=qcom")
            _write_vendor_boot_v3(vboot_bad, dtb_bad, vendor_cmdline="androidboot.hardware=qcom")

            # Pass when both carry root=, or either carries root=.
            self.assertEqual(gate.main(["--boot", boot_good, "--vendor-boot", vboot_good]), 0)
            self.assertEqual(gate.main(["--boot", boot_good, "--vendor-boot", vboot_bad]), 0)
            self.assertEqual(gate.main(["--boot", boot_bad, "--vendor-boot", vboot_good]), 0)

            # Fail when effective cmdline lacks root= (#77 failure mode).
            self.assertEqual(gate.main(["--boot", boot_bad, "--vendor-boot", vboot_bad]), 1)

    def test_v2_boot_image_gate_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dtb_good = _build_minimal_dtb(td, "v2_good", GOOD_CMDLINE)
            dtb_bad = _build_minimal_dtb(td, "v2_bad", NO_ROOT_CMDLINE)
            boot_v2_good = os.path.join(td, "boot_v2_good.img")
            boot_v2_bad = os.path.join(td, "boot_v2_bad.img")

            _write_boot_v2(boot_v2_good, GOOD_CMDLINE, dtb_good)
            _write_boot_v2(boot_v2_bad, NO_ROOT_CMDLINE, dtb_bad)

            self.assertEqual(gate.main(["--boot", boot_v2_good]), 0)
            self.assertEqual(gate.main(["--boot", boot_v2_bad]), 1)

    def test_kernel_updater_effective_root_check(self) -> None:
        updater_path = os.path.join(TOOLS_DIR, "lemonadep-kernel-update")
        loader = importlib.machinery.SourceFileLoader("lemonadep_kernel_update", updater_path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            dtb_good = _build_minimal_dtb(td, "upd_good", GOOD_CMDLINE)
            dtb_bad = _build_minimal_dtb(td, "upd_bad", NO_ROOT_CMDLINE)
            boot_good = os.path.join(td, "boot_good.img")
            boot_bad = os.path.join(td, "boot_bad.img")
            vboot_good = os.path.join(td, "vboot_good.img")
            vboot_bad = os.path.join(td, "vboot_bad.img")

            _write_boot_v3(boot_good, GOOD_CMDLINE)
            _write_boot_v3(boot_bad, NO_ROOT_CMDLINE)
            _write_vendor_boot_v3(vboot_good, dtb_good)
            _write_vendor_boot_v3(vboot_bad, dtb_bad)

            mod.validate_effective_root(
                mod.validate_boot_v3(boot_good, True),
                mod.validate_vendor_boot_v3(vboot_good),
            )
            with self.assertRaises(ValueError):
                mod.validate_effective_root(
                    mod.validate_boot_v3(boot_bad, True),
                    mod.validate_vendor_boot_v3(vboot_bad),
                )

    def test_kernel_updater_slot_detection_and_partition_verify(self) -> None:
        updater_path = os.path.join(TOOLS_DIR, "lemonadep-kernel-update")
        doc_updater_path = os.path.join(
            os.path.dirname(TOOLS_DIR), "Documentation", "oneplus-lemonadep", "lemonadep-kernel-update"
        )
        with open(updater_path, "rb") as f1, open(doc_updater_path, "rb") as f2:
            self.assertEqual(f1.read(), f2.read())

        loader = importlib.machinery.SourceFileLoader("lemonadep_kernel_update_v2", updater_path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            chosen = os.path.join(td, "chosen_bootargs")
            cmdline = os.path.join(td, "proc_cmdline")
            bootcfg = os.path.join(td, "proc_bootconfig")
            sys_block = os.path.join(td, "sys_block")
            by_uuid = os.path.join(td, "by_partuuid")
            os.makedirs(os.path.join(sys_block, "sde19"), exist_ok=True)
            os.makedirs(os.path.join(sys_block, "sde46"), exist_ok=True)
            os.makedirs(by_uuid, exist_ok=True)

            uuid_a = "3149ff16-4973-032a-2267-8dbe51ced437"
            uuid_b = "8e516f49-0505-db7a-128b-e854726f7ffb"
            with open(os.path.join(sys_block, "sde19", "uevent"), "w", encoding="utf-8") as f:
                f.write(f"PARTNAME=vbmeta_a\nPARTUUID={uuid_a}\n")
            with open(os.path.join(sys_block, "sde46", "uevent"), "w", encoding="utf-8") as f:
                f.write(f"PARTNAME=vbmeta_b\nPARTUUID={uuid_b}\n")

            # 1) Explicit slot_suffix in DT /chosen/bootargs wins over truncated /proc/cmdline.
            with open(chosen, "wb") as f:
                f.write(b"console=tty0 androidboot.slot_suffix=_a\x00")
            with open(cmdline, "w", encoding="utf-8") as f:
                f.write("console=tty0")
            slot, src = mod.detect_boot_slot(chosen, cmdline, bootcfg, sys_block, by_uuid)
            self.assertEqual(slot, "a")
            self.assertIn("androidboot.slot_suffix", src)

            # 2) Bootconfig BOOT_SLOT_START_REASON fallback when cmdline/DT omit slot_suffix.
            with open(chosen, "wb") as f:
                f.write(b"console=tty0\x00")
            with open(bootcfg, "w", encoding="utf-8") as f:
                f.write('BOOT_SLOT_START_REASON = "_a"\n')
            slot, src = mod.detect_boot_slot(chosen, cmdline, bootcfg, sys_block, by_uuid)
            self.assertEqual(slot, "a")
            self.assertIn("BOOT_SLOT_START_REASON", src)

            # 3) Missing slot_suffix (lemonadep Oplus ABL): resolve androidboot.vbmeta.device PARTUUID.
            os.unlink(bootcfg)
            with open(chosen, "wb") as f:
                f.write(f"console=tty0 androidboot.vbmeta.device=PARTUUID={uuid_b}\x00".encode("utf-8"))
            slot, src = mod.detect_boot_slot(chosen, cmdline, bootcfg, sys_block, by_uuid)
            self.assertEqual(slot, "b")
            self.assertIn("vbmeta_b", src)

            # 4) No slot indicators anywhere: fail loudly rather than guessing 'b'.
            with open(chosen, "wb") as f:
                f.write(b"console=tty0\x00")
            with self.assertRaises(RuntimeError):
                mod.detect_boot_slot(chosen, cmdline, bootcfg, sys_block, by_uuid)

            # 5) verify_slot_state & write_boot_manifest: detect partition vs /boot mismatch (#143).
            boot_dir = os.path.join(td, "boot")
            os.makedirs(boot_dir, exist_ok=True)
            dtb_good = _build_minimal_dtb(td, "ver_good", GOOD_CMDLINE)
            src_boot = os.path.join(td, "src_boot.img")
            src_vboot = os.path.join(td, "src_vboot.img")
            alt_boot = os.path.join(td, "alt_boot.img")
            _write_boot_v3(src_boot, GOOD_CMDLINE)
            _write_vendor_boot_v3(src_vboot, dtb_good)
            _write_boot_v3(alt_boot, GOOD_CMDLINE + " rescue=1")

            with open(src_boot, "rb") as f:
                boot_sha = hashlib.sha256(f.read()).hexdigest()
            with open(src_vboot, "rb") as f:
                vboot_sha = hashlib.sha256(f.read()).hexdigest()
            mod.write_boot_manifest(boot_dir, src_boot, boot_sha, vboot_img=src_vboot, vboot_sha=vboot_sha)

            # Updating boot.img alone preserves vendor_boot.img in SHA256SUMS.
            mod.write_boot_manifest(boot_dir, src_boot, boot_sha)
            sums = mod.parse_sha256sums(os.path.join(boot_dir, "SHA256SUMS"))
            self.assertEqual(sums, {"boot.img": boot_sha, "vendor_boot.img": vboot_sha})

            part_boot_b = os.path.join(td, "part_boot_b")
            part_vboot_b = os.path.join(td, "part_vboot_b")
            shutil.copyfile(src_boot, part_boot_b)
            # Simulate trailing UFS partition bytes beyond image length on both partitions.
            with open(part_boot_b, "ab") as f:
                f.write(b"\xff" * 4096)
            shutil.copyfile(src_vboot, part_vboot_b)
            with open(part_vboot_b, "ab") as f:
                f.write(b"\xff" * 8192)

            parts = {"boot_b": part_boot_b, "vendor_boot_b": part_vboot_b}
            res = mod.verify_slot_state(
                boot_dir=boot_dir,
                part_dev_resolver=parts.__getitem__,
                slot_detector=lambda: ("b", "test:vbmeta_b"),
            )
            self.assertEqual(res["slot"], "b")
            self.assertEqual(res["boot_sha"], boot_sha)
            self.assertEqual(res["vboot_size"], os.path.getsize(src_vboot))
            self.assertEqual(res["vboot_sha"], vboot_sha)

            with self.assertRaises(RuntimeError):
                mod.verify_slot_state(
                    slot="a",
                    boot_dir=boot_dir,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )

            # Fastboot-style partition replacement without touching /boot must fail verification.
            shutil.copyfile(alt_boot, part_boot_b)
            with self.assertRaises(RuntimeError):
                mod.verify_slot_state(
                    boot_dir=boot_dir,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )

            # Boot-only manifest update with a new boot.img leaves vendor_boot.img intact and verifiable.
            with open(alt_boot, "rb") as f:
                alt_boot_sha = hashlib.sha256(f.read()).hexdigest()
            mod.write_boot_manifest(boot_dir, alt_boot, alt_boot_sha)
            with open(os.path.join(boot_dir, "vendor_boot.img"), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), vboot_sha)
            self.assertEqual(
                mod.parse_sha256sums(os.path.join(boot_dir, "SHA256SUMS")),
                {"boot.img": alt_boot_sha, "vendor_boot.img": vboot_sha},
            )
            res = mod.verify_slot_state(
                boot_dir=boot_dir,
                part_dev_resolver=parts.__getitem__,
                slot_detector=lambda: ("b", "test:vbmeta_b"),
            )
            self.assertEqual(res["boot_sha"], alt_boot_sha)
            self.assertEqual(res["vboot_sha"], vboot_sha)

    def test_kernel_updater_verify_requires_vendor_boot_and_handles_trailing_bytes(self) -> None:
        updater_path = os.path.join(TOOLS_DIR, "lemonadep-kernel-update")
        loader = importlib.machinery.SourceFileLoader("lemonadep_kernel_update_v3", updater_path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            dtb_good = _build_minimal_dtb(td, "vb_good", GOOD_CMDLINE)
            dtb_alt = _build_minimal_dtb(td, "vb_alt", GOOD_CMDLINE + " quiet")
            src_boot = os.path.join(td, "boot.img")
            src_vboot = os.path.join(td, "vendor_boot.img")
            alt_vboot = os.path.join(td, "alt_vendor_boot.img")
            _write_boot_v3(src_boot, GOOD_CMDLINE)
            _write_vendor_boot_v3(src_vboot, dtb_good)
            _write_vendor_boot_v3(alt_vboot, dtb_alt)

            with open(src_boot, "rb") as f:
                boot_sha = hashlib.sha256(f.read()).hexdigest()
            with open(src_vboot, "rb") as f:
                vboot_sha = hashlib.sha256(f.read()).hexdigest()

            part_boot_b = os.path.join(td, "part_boot_b")
            part_vboot_b = os.path.join(td, "part_vboot_b")
            shutil.copyfile(src_boot, part_boot_b)
            shutil.copyfile(src_vboot, part_vboot_b)
            # Trailing bytes beyond image size on vendor_boot_b must not break verification.
            with open(part_vboot_b, "ab") as f:
                f.write(b"\x5a" * 16384)
            parts = {"boot_b": part_boot_b, "vendor_boot_b": part_vboot_b}

            boot_dir = os.path.join(td, "boot")
            mod.write_boot_manifest(boot_dir, src_boot, boot_sha, vboot_img=src_vboot, vboot_sha=vboot_sha)

            def run_cli_verify() -> tuple[int, str, str]:
                out = io.StringIO()
                err = io.StringIO()
                with (
                    mock.patch.object(mod, "detect_boot_slot", return_value=("b", "test:vbmeta_b")),
                    mock.patch.object(mod, "find_part_dev", side_effect=parts.__getitem__),
                    contextlib.redirect_stdout(out),
                    contextlib.redirect_stderr(err),
                ):
                    rc = mod.main(["--verify", "--boot-dir", boot_dir])
                return rc, out.getvalue(), err.getvalue()

            rc, out, err = run_cli_verify()
            self.assertEqual(rc, 0)
            self.assertIn("VERIFY OK:", out)
            self.assertIn(boot_sha, out)
            self.assertIn(vboot_sha, out)
            self.assertEqual(err, "")

            # 1) Missing vendor_boot.img file while SHA256SUMS still lists it.
            vboot_path = os.path.join(boot_dir, "vendor_boot.img")
            os.unlink(vboot_path)
            with self.assertRaisesRegex(RuntimeError, "Missing image"):
                mod.verify_slot_state(
                    boot_dir=boot_dir,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )
            rc, _, err = run_cli_verify()
            self.assertEqual(rc, 1)
            self.assertIn("VERIFY FAILED:", err)

            # 2) Missing vendor_boot.img entry in SHA256SUMS while file exists.
            shutil.copyfile(src_vboot, vboot_path)
            sums_path = os.path.join(boot_dir, "SHA256SUMS")
            with open(sums_path, "w", encoding="utf-8") as f:
                f.write(f"{boot_sha}  boot.img\n")
            with self.assertRaisesRegex(RuntimeError, "missing vendor_boot.img entry"):
                mod.verify_slot_state(
                    boot_dir=boot_dir,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )
            rc, _, err = run_cli_verify()
            self.assertEqual(rc, 1)
            self.assertIn("VERIFY FAILED:", err)

            # 3) Both vendor_boot.img file and manifest entry absent (#144 reproducer).
            os.unlink(vboot_path)
            with self.assertRaisesRegex(RuntimeError, "missing vendor_boot.img entry"):
                mod.verify_slot_state(
                    boot_dir=boot_dir,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )
            rc, _, err = run_cli_verify()
            self.assertEqual(rc, 1)
            self.assertIn("VERIFY FAILED:", err)

            # 4) Restored manifest + image catches replaced vendor_boot_b partition.
            mod.write_boot_manifest(boot_dir, src_boot, boot_sha, vboot_img=src_vboot, vboot_sha=vboot_sha)
            shutil.copyfile(alt_vboot, part_vboot_b)
            with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
                mod.verify_slot_state(
                    boot_dir=boot_dir,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )

    def test_kernel_updater_verify_enforces_full_v3_length(self) -> None:
        updater_path = os.path.join(TOOLS_DIR, "lemonadep-kernel-update")
        loader = importlib.machinery.SourceFileLoader("lemonadep_kernel_update_v4", updater_path)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            dtb_good = _build_minimal_dtb(td, "len_good", GOOD_CMDLINE)
            src_boot = os.path.join(td, "boot.img")
            src_vboot = os.path.join(td, "vendor_boot.img")
            _write_boot_v3(src_boot, GOOD_CMDLINE)
            _write_vendor_boot_v3(src_vboot, dtb_good)

            part_boot_b = os.path.join(td, "part_boot_b")
            part_vboot_b = os.path.join(td, "part_vboot_b")
            shutil.copyfile(src_boot, part_boot_b)
            with open(part_boot_b, "ab") as f:
                f.write(b"\xff" * 8192)
            shutil.copyfile(src_vboot, part_vboot_b)
            with open(part_vboot_b, "ab") as f:
                f.write(b"\x5a" * 8192)
            parts = {"boot_b": part_boot_b, "vendor_boot_b": part_vboot_b}

            # 1) Truncated /boot/boot.img (4096 B header-only) must fail even if SHA256SUMS matches.
            trunc_boot = os.path.join(td, "trunc_boot.img")
            with open(src_boot, "rb") as s, open(trunc_boot, "wb") as d:
                d.write(s.read(4096))
            boot_dir = os.path.join(td, "boot_trunc")
            mod.write_boot_manifest(
                boot_dir,
                trunc_boot,
                mod.sha256_file(trunc_boot),
                vboot_img=src_vboot,
                vboot_sha=mod.sha256_file(src_vboot),
            )
            with self.assertRaisesRegex(RuntimeError, "v3 header-derived length"):
                mod.verify_slot_state(
                    boot_dir=boot_dir,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )

            # 2) Oversized /boot/boot.img (includes trailing partition bytes) must fail.
            bloat_boot = os.path.join(td, "bloat_boot.img")
            shutil.copyfile(part_boot_b, bloat_boot)
            boot_dir_bloat = os.path.join(td, "boot_bloat")
            mod.write_boot_manifest(
                boot_dir_bloat,
                bloat_boot,
                mod.sha256_file(bloat_boot),
                vboot_img=src_vboot,
                vboot_sha=mod.sha256_file(src_vboot),
            )
            with self.assertRaisesRegex(RuntimeError, "v3 header-derived length"):
                mod.verify_slot_state(
                    boot_dir=boot_dir_bloat,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )

            # 3) Truncated /boot/vendor_boot.img (4096 B header-only) must fail even if SHA256SUMS matches.
            trunc_vboot = os.path.join(td, "trunc_vboot.img")
            with open(src_vboot, "rb") as s, open(trunc_vboot, "wb") as d:
                d.write(s.read(4096))
            boot_dir_vb = os.path.join(td, "boot_vb_trunc")
            mod.write_boot_manifest(
                boot_dir_vb,
                src_boot,
                mod.sha256_file(src_boot),
                vboot_img=trunc_vboot,
                vboot_sha=mod.sha256_file(trunc_vboot),
            )
            with self.assertRaisesRegex(ValueError, "truncated DTB region"):
                mod.verify_slot_state(
                    boot_dir=boot_dir_vb,
                    part_dev_resolver=parts.__getitem__,
                    slot_detector=lambda: ("b", "test:vbmeta_b"),
                )

            # 4) Exact v3 boot.img + full vendor_boot.img with trailing partition bytes passes.
            boot_dir_ok = os.path.join(td, "boot_ok")
            mod.write_boot_manifest(
                boot_dir_ok,
                src_boot,
                mod.sha256_file(src_boot),
                vboot_img=src_vboot,
                vboot_sha=mod.sha256_file(src_vboot),
            )
            res = mod.verify_slot_state(
                boot_dir=boot_dir_ok,
                part_dev_resolver=parts.__getitem__,
                slot_detector=lambda: ("b", "test:vbmeta_b"),
            )
            self.assertEqual(res["boot_size"], mod.boot_v3_image_size(src_boot))


if __name__ == "__main__":
    unittest.main()
