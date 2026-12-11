# Build Guide — OnePlus 9 Pro 5G (`LE2123`, `lemonadep`, `SM8350` / `lahaina`)

This document describes how to build the baseline mainline Linux kernel, modules, device tree (`sm8350-oneplus-lemonadep.dtb`), and Android `boot.img` + `vendor_boot.img` images from `omnipha_sm8350_defconfig`.

> [!NOTE]
> This guide covers host compilation and image packaging only. Hardware support is tracked separately in `Documentation/oneplus-lemonadep/STATUS.md` once measured on the device.

## 1. Prerequisites

Host build tools (Ubuntu/Debian):

- `clang`, `lld`, `llvm` (`LLVM=1` cross-build for `ARCH=arm64`)
- `flex`, `bison`, `bc`, `libssl-dev`, `libelf-dev`, `pahole`, `python3`, `device-tree-compiler` (`dtc`)
- `mkbootimg`, `unpack_bootimg`, `android-sdk-platform-tools` (`adb`, `fastboot`)
- `binutils` (`ar`), `tar`, `gzip`, `lz4`, `cpio`, `file` (and `busybox-static:arm64` via `apt` multi-arch `arm64`, or `--busybox PATH`)

## 2. Build the Kernel, Modules, and Device Trees

```sh
make -j"$(nproc)" O=out ARCH=arm64 LLVM=1 omnipha_sm8350_defconfig
make O=out ARCH=arm64 LLVM=1 olddefconfig
make -j"$(nproc)" O=out ARCH=arm64 LLVM=1 Image.gz modules dtbs
```

Expected key outputs:

- Uncompressed kernel image: `out/arch/arm64/boot/Image`
- Compressed kernel image: `out/arch/arm64/boot/Image.gz`
- OnePlus 9 Pro DTB: `out/arch/arm64/boot/dts/qcom/sm8350-oneplus-lemonadep.dtb`
- Upstream SM8350 reference DTBs: `out/arch/arm64/boot/dts/qcom/sm8350-{hdk,mtp,microsoft-surface-duo2,sony-xperia-sagami-pdx214,sony-xperia-sagami-pdx215}.dtb`

To decompile and inspect the generated DTB:

```sh
dtc -I dtb -O dts out/arch/arm64/boot/dts/qcom/sm8350-oneplus-lemonadep.dtb | head -n 60
```

## 3. Reproducible Packaging (`build-lemonadep.sh`)

[`build-lemonadep.sh`](../../build-lemonadep.sh) builds the kernel, modules, DTB, a minimal static BusyBox initramfs (with [`gadget-setup.sh`](gadget-setup.sh) exposing USB-C composite gadget `ttyGS0` + `usb0` at `172.16.42.1/24`), and packages `boot.img` + `vendor_boot.img` into `out/dist/` with a verified `SHA256SUMS` manifest:

```sh
./build-lemonadep.sh
```

Useful options:

- `--clean`: clean `out/` before building
- `--skip-kernel`: repackage initramfs/`boot.img`/`vendor_boot.img` without recompiling the kernel
- `--header-version 3|4`: select Android boot/vendor_boot header version (defaults to `3`, matching the measured stock OxygenOS 14 `boot_b.img`/`vendor_boot_b.img` on `LE2123_14.0.0.1902`; header `4` is also supported)
- `--busybox PATH`: supply an explicit static `aarch64` BusyBox binary
- `--dropbear-dir PATH --authorized-keys PATH`: embed an `aarch64` Dropbear SSH root overlay and SSH public key into the initramfs
- `--dtb PATH --stock-vendor-boot PATH`: pack a stock-`dtb#0` hybrid DTB (`tools/lemonadep_hybrid_dtb.py`) in-place inside the dumped stock v3 `vendor_boot_b.img` via `tools/mkvendorboot_dtb_inplace.py` (preserving `dtb#1..#3` offsets and the stock `AVB0`/`AVBf` descriptor expected by Oplus SM8350 ABL)

### Stock-`dtb#0` Hybrid DTB Workflow (Required by Oplus SM8350 ABL)

```sh
python3 tools/lemonadep_hybrid_dtb.py \
  --stock-vendor-boot ~/phone-second-life-data/mb016/partitions-2026-12-11/vendor_boot_b.img \
  --out-dtb out/lemonadep-hybrid.dtb

./build-lemonadep.sh --skip-kernel \
  --dtb out/lemonadep-hybrid.dtb \
  --stock-vendor-boot ~/phone-second-life-data/mb016/partitions-2026-12-11/vendor_boot_b.img \
  --dropbear-dir out/tools/dropbear-overlay \
  --authorized-keys ~/.ssh/id_ed25519.pub
```

> [!NOTE]
> After `fastboot flash` (or a failed `fastboot boot`), run `fastboot reboot bootloader` before calling `fastboot boot` to avoid SM8350 ABL `Load Error`.

## 4. Measured Boot Image Parameters (`LE2123_14.0.0.1902`)

Measured from the stock `boot_b.img` and `vendor_boot_b.img` dumps (`issue #1`, 2026-12-11):

| Parameter | Value | Source |
|---|---|---|
| `--header_version` | `3` (v4 optional via `--header-version 4`) | Stock `boot_b.img` & `vendor_boot_b.img` (`LE2123_14.0.0.1902`) |
| `--pagesize` | `4096` (`0x1000`) | Stock `vendor_boot_b.img` |
| `--base` | `0x00000000` | Explicit (overrides `mkbootimg` default `0x10000000`) |
| `--kernel_offset` | `0x00008000` | Stock `vendor_boot_b.img` |
| `--ramdisk_offset` | `0x01000000` | Stock `vendor_boot_b.img` |
| `--tags_offset` | `0x00000100` | Stock `vendor_boot_b.img` |
| `--dtb_offset` | `0x01f00000` | Stock `vendor_boot_b.img` |
| Kernel format | Uncompressed `Image` | Stock `boot_b.img` (`kernel_size=47620608`) |
| Ramdisk format | Legacy LZ4 cpio (`lz4 -l`) | Stock `vendor_boot_b` / Linux initramfs concatenation |

## 5. Device Tree Baseline (`sm8350-oneplus-lemonadep.dts`)

- Built on upstream `sm8350.dtsi`, `pm8350.dtsi`, `pm8350b.dtsi`, `pm8350c.dtsi`, `pmk8350.dtsi`, `pmr735a.dtsi`, and `pmr735b.dtsi`.
- `/memory` replaces `memory@80000000` with a zeroed node (`reg = <0 0 0 0>`) so Qualcomm ABL populates the full 12 GiB DRAM map.
- `/reserved-memory` reserves the stock `removed_mem` (`0xd8800000`, `0x8e00000`), `cont_splash_region` (`0xe4d00000`, `0x2300000`), `dfps_data_region` (`0xe7000000`, `0x100000`), `ramoops@e9700000` (`0x280000` inside the stock `0xe9700000..0xe9cb8000` window), `kboot_uboot_logmem@9fe00000`, and `param_mem@ea700000`.
- `/chosen/framebuffer@e4d00000` exposes the `1080x2412` (`a8r8g8b8`) bootloader splash framebuffer for `simpledrm` + `fbcon`.
- `usb_1` (`0xa600000`) is wired in USB 2.0 peripheral mode (`qcom,select-utmi-as-pipe-clk`, `dr_mode = "peripheral"`, `maximum-speed = "high-speed"`) for initial bring-up console and networking.
- `pmk8350.dtsi` provides `nvmem-reboot-mode` wired to PMK8350 SDAM2 `sdam@7100` `restart@48` (`mode-bootloader = <0x02>`).
