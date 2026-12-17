#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side unit tests for hardened Documentation/xiaomi-venus/venus-kernel-update (#72)."""

import gzip
import hashlib
import os
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
UPDATER = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus", "venus-kernel-update")

BOOT_V3 = struct.Struct("<8s9I1536s")
VENDOR_BOOT_V3 = struct.Struct("<8s5I2048sI16sIIQ")
FDT_HEADER = struct.Struct(">10I")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _pad4(data: bytes) -> bytes:
    rem = len(data) % 4
    return data + (b"\x00" * ((4 - rem) % 4))


def _pad_page(data: bytes, page_size: int = 4096) -> bytes:
    rem = len(data) % page_size
    return data + (b"\x00" * ((page_size - rem) % page_size))


def _make_dtb(bootargs: str, chosen_krel: str = "") -> bytes:
    """Build a minimal valid flattened DTB with /chosen properties."""
    strings = bytearray()

    def add_str(s: str) -> int:
        off = len(strings)
        strings.extend(s.encode("utf-8") + b"\x00")
        return off

    dt = bytearray()
    dt.extend(struct.pack(">I", 1) + _pad4(b"\x00"))  # FDT_BEGIN_NODE root
    dt.extend(struct.pack(">I", 1) + _pad4(b"chosen\x00"))  # FDT_BEGIN_NODE chosen

    ba_val = bootargs.encode("utf-8") + b"\x00"
    ba_off = add_str("bootargs")
    dt.extend(struct.pack(">3I", 3, len(ba_val), ba_off) + _pad4(ba_val))

    if chosen_krel:
        kr_val = chosen_krel.encode("utf-8") + b"\x00"
        kr_off = add_str("kernel-release")
        dt.extend(struct.pack(">3I", 3, len(kr_val), kr_off) + _pad4(kr_val))

    dt.extend(struct.pack(">I", 2))  # FDT_END_NODE chosen
    dt.extend(struct.pack(">I", 2))  # FDT_END_NODE root
    dt.extend(struct.pack(">I", 9))  # FDT_END

    hdr_sz = FDT_HEADER.size
    off_struct = hdr_sz
    off_strings = off_struct + len(dt)
    totalsize = off_strings + len(strings)
    hdr = FDT_HEADER.pack(
        0xD00DFEED, totalsize, off_struct, off_strings, hdr_sz, 17, 16, 0, len(strings), len(dt)
    )
    return hdr + bytes(dt) + bytes(strings)


def make_boot_v3(path: str, krel: str, cmdline: str, gzip_kernel: bool = False) -> str:
    banner = f"Linux version {krel} (omnipha@sm8350) (clang)\n".encode("utf-8")
    kernel = gzip.compress(b"HEAD" + banner) if gzip_kernel else (b"ARM64\x00\x00\x00" + banner)
    ramdisk = b"LZ4RAMDISK"
    hdr = BOOT_V3.pack(
        b"ANDROID!",
        len(kernel),
        len(ramdisk),
        0,
        BOOT_V3.size,
        0,
        0,
        0,
        0,
        3,
        cmdline.encode("utf-8"),
    )
    blob = _pad_page(hdr) + _pad_page(kernel) + _pad_page(ramdisk)
    with open(path, "wb") as f:
        f.write(blob)
    return _sha256(path)


def make_vendor_boot_v3(path: str, bootargs: str, chosen_krel: str = "", vcmdline: str = "") -> str:
    page_size = 4096
    dtb = _make_dtb(bootargs, chosen_krel=chosen_krel)
    vramdisk = b"VRAM"
    hdr = VENDOR_BOOT_V3.pack(
        b"VNDRBOOT",
        3,
        page_size,
        0x8000,
        0x1000000,
        len(vramdisk),
        vcmdline.encode("utf-8"),
        0x100,
        b"venus",
        VENDOR_BOOT_V3.size,
        len(dtb),
        0x1F00000,
    )
    blob = _pad_page(hdr, page_size) + _pad_page(vramdisk, page_size) + _pad_page(dtb, page_size)
    with open(path, "wb") as f:
        f.write(blob)
    return _sha256(path)


def make_modules_tar(path: str, krels: list[str]) -> str:
    with tarfile.open(path, "w:gz") as tf:
        for krel in krels:
            mod_data = f"# mock rmnet for {krel}\n".encode("utf-8")
            ti = tarfile.TarInfo(f"./lib/modules/{krel}/kernel/drivers/net/rmnet.ko")
            ti.size = len(mod_data)
            import io

            tf.addfile(ti, io.BytesIO(mod_data))
    return _sha256(path)


class VenusKernelUpdateTest(unittest.TestCase):
    BASE_CMDLINE = (
        "console=tty0 panic=5 venus_watchdog=600 "
        "root=PARTLABEL=userdata rootfstype=ext4 rw rootwait"
    )

    def _run_updater(self, tmpdir: str, *cli_args: str) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "VENUS_OTA_ROOT": os.path.join(tmpdir, "rootfs"),
            "VENUS_OTA_DEV_BOOT_B": os.path.join(tmpdir, "part_boot_b"),
            "VENUS_OTA_DEV_VENDOR_BOOT_B": os.path.join(tmpdir, "part_vendor_boot_b"),
        }
        return subprocess.run(
            [sys.executable, UPDATER, "--slot", "b", *cli_args],
            env=env,
            capture_output=True,
            text=True,
        )

    def _seed_partitions(self, tmpdir: str, krel: str = "7.3.8-g0000000") -> tuple[str, str]:
        os.makedirs(os.path.join(tmpdir, "rootfs"), exist_ok=True)
        boot_dev = os.path.join(tmpdir, "part_boot_b")
        vboot_dev = os.path.join(tmpdir, "part_vendor_boot_b")
        make_boot_v3(boot_dev, krel, self.BASE_CMDLINE)
        make_vendor_boot_v3(vboot_dev, "clk_ignore_unused")
        return boot_dev, vboot_dev

    def test_requires_modules_or_explicit_no_modules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            self._seed_partitions(td)
            b = os.path.join(td, "boot.img")
            vb = os.path.join(td, "vendor_boot.img")
            m = os.path.join(td, "modules.tar.gz")
            make_boot_v3(b, "7.3.8-g1111111", self.BASE_CMDLINE, gzip_kernel=True)
            make_vendor_boot_v3(vb, "")
            make_modules_tar(m, ["7.3.8-g1111111"])

            missing = self._run_updater(td, "--boot", b, "--vendor-boot", vb, "--backup-dir", os.path.join(td, "bak"))
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("--no-modules", missing.stderr)

            both = self._run_updater(
                td, "--boot", b, "--vendor-boot", vb, "--modules", m, "--no-modules",
                "--backup-dir", os.path.join(td, "bak"),
            )
            self.assertNotEqual(both.returncode, 0)
            self.assertIn("Cannot pass both", both.stderr)

            explicit_ok = self._run_updater(
                td, "--boot", b, "--vendor-boot", vb, "--no-modules", "--dry-run",
                "--backup-dir", os.path.join(td, "bak"),
            )
            self.assertEqual(explicit_ok.returncode, 0, explicit_ok.stderr)
            self.assertIn("DRY-RUN OK", explicit_ok.stdout)
            self.assertIn("krel=7.3.8-g1111111", explicit_ok.stdout)

    def test_refuses_mismatched_modules_and_vendor_boot_release(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            boot_dev, _ = self._seed_partitions(td)
            before_sha = _sha256(boot_dev)
            bak = os.path.join(td, "bak")

            b = os.path.join(td, "boot.img")
            vb = os.path.join(td, "vendor_boot.img")
            bad_mod = os.path.join(td, "bad_modules.tar.gz")
            multi_mod = os.path.join(td, "multi_modules.tar.gz")
            ok_mod = os.path.join(td, "ok_modules.tar.gz")
            bad_vb = os.path.join(td, "bad_vendor_boot.img")

            make_boot_v3(b, "7.3.8-g1111111", self.BASE_CMDLINE)
            make_vendor_boot_v3(vb, "")
            make_modules_tar(bad_mod, ["7.3.8-g2222222"])
            make_modules_tar(multi_mod, ["7.3.8-g1111111", "7.3.8-g2222222"])
            make_modules_tar(ok_mod, ["7.3.8-g1111111"])
            make_vendor_boot_v3(bad_vb, "", chosen_krel="7.3.8-g9999999")

            for extra in (
                ["--vendor-boot", vb, "--modules", bad_mod, "--dry-run"],
                ["--vendor-boot", vb, "--modules", bad_mod],
                ["--vendor-boot", vb, "--modules", multi_mod],
                ["--vendor-boot", bad_vb, "--modules", ok_mod],
            ):
                proc = self._run_updater(td, "--boot", b, "--backup-dir", bak, *extra)
                self.assertNotEqual(proc.returncode, 0, f"expected refusal for {extra}")
                self.assertFalse(os.path.exists(bak), "must not create backup when refusing")
                self.assertEqual(_sha256(boot_dev), before_sha)

    def test_preserves_panic_and_root_gates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            self._seed_partitions(td)
            bak = os.path.join(td, "bak")
            vb = os.path.join(td, "vendor_boot.img")
            m = os.path.join(td, "modules.tar.gz")
            make_vendor_boot_v3(vb, "")
            make_modules_tar(m, ["7.3.8-g1111111"])

            no_panic = os.path.join(td, "boot_no_panic.img")
            make_boot_v3(no_panic, "7.3.8-g1111111", "root=PARTLABEL=userdata rootfstype=ext4 rw rootwait")
            p1 = self._run_updater(td, "--boot", no_panic, "--vendor-boot", vb, "--modules", m, "--backup-dir", bak)
            self.assertNotEqual(p1.returncode, 0)
            self.assertIn("panic=", p1.stderr)

            no_root = os.path.join(td, "boot_no_root.img")
            make_boot_v3(no_root, "7.3.8-g1111111", "console=tty0 panic=5")
            p2 = self._run_updater(td, "--boot", no_root, "--vendor-boot", vb, "--modules", m, "--backup-dir", bak)
            self.assertNotEqual(p2.returncode, 0)
            self.assertIn("root=PARTLABEL=userdata", p2.stderr)

    def test_backup_guard_refuses_second_write_unless_forced(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            boot_dev, vboot_dev = self._seed_partitions(td, "7.3.8-gv0")
            orig_boot_sha = _sha256(boot_dev)
            orig_vboot_sha = _sha256(vboot_dev)
            bak = os.path.join(td, "bak")

            b1 = os.path.join(td, "boot1.img")
            vb1 = os.path.join(td, "vendor_boot1.img")
            m1 = os.path.join(td, "mod1.tar.gz")
            sums1 = os.path.join(td, "SHA256SUMS.1")
            b1_sha = make_boot_v3(b1, "7.3.8-gv1", self.BASE_CMDLINE)
            vb1_sha = make_vendor_boot_v3(vb1, "k1")
            m1_sha = make_modules_tar(m1, ["7.3.8-gv1"])
            with open(sums1, "w", encoding="utf-8") as f:
                f.write(f"{b1_sha}  boot1.img\n{vb1_sha}  vendor_boot1.img\n{m1_sha}  mod1.tar.gz\n")
            # Also match canonical manifest names.
            sums1_canon = os.path.join(td, "SHA256SUMS")
            with open(sums1_canon, "w", encoding="utf-8") as f:
                f.write(f"{b1_sha}  boot.img\n{vb1_sha}  vendor_boot.img\n{m1_sha}  mod1.tar.gz\n")

            first = self._run_updater(
                td, "--boot", b1, "--vendor-boot", vb1, "--modules", m1, "--sha256sums", sums1_canon,
                "--backup-dir", bak,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(_sha256(boot_dev), b1_sha)
            self.assertEqual(_sha256(vboot_dev), vb1_sha)
            self.assertEqual(_sha256(os.path.join(bak, "boot_b.prev.img")), orig_boot_sha)
            self.assertEqual(_sha256(os.path.join(bak, "vendor_boot_b.prev.img")), orig_vboot_sha)
            self.assertTrue(
                os.path.isfile(os.path.join(td, "rootfs", "lib", "modules", "7.3.8-gv1", "kernel", "drivers", "net", "rmnet.ko"))
            )

            # Second write to slot b with a different running pair must refuse without --force.
            b2 = os.path.join(td, "boot2.img")
            vb2 = os.path.join(td, "vendor_boot2.img")
            m2 = os.path.join(td, "mod2.tar.gz")
            b2_sha = make_boot_v3(b2, "7.3.8-gv2", self.BASE_CMDLINE)
            vb2_sha = make_vendor_boot_v3(vb2, "k2")
            make_modules_tar(m2, ["7.3.8-gv2"])

            blocked = self._run_updater(
                td, "--boot", b2, "--vendor-boot", vb2, "--modules", m2, "--backup-dir", bak,
            )
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn("slot _b", blocked.stderr)
            self.assertIn("--force", blocked.stderr)
            # Preserved backup and live v1 partitions stay untouched.
            self.assertEqual(_sha256(os.path.join(bak, "boot_b.prev.img")), orig_boot_sha)
            self.assertEqual(_sha256(boot_dev), b1_sha)
            self.assertFalse(
                os.path.exists(os.path.join(td, "rootfs", "lib", "modules", "7.3.8-gv2"))
            )

            # With --force, second write succeeds and refreshes backup to v1.
            forced = self._run_updater(
                td, "--boot", b2, "--vendor-boot", vb2, "--modules", m2, "--backup-dir", bak, "--force",
            )
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertEqual(_sha256(boot_dev), b2_sha)
            self.assertEqual(_sha256(vboot_dev), vb2_sha)
            self.assertEqual(_sha256(os.path.join(bak, "boot_b.prev.img")), b1_sha)
            self.assertTrue(
                os.path.isfile(os.path.join(td, "rootfs", "lib", "modules", "7.3.8-gv2", "kernel", "drivers", "net", "rmnet.ko"))
            )


if __name__ == "__main__":
    unittest.main()
