# Build Guide — Xiaomi Mi 11 (`M2011K2G`, `venus`, `SM8350` / `lahaina`)

This document describes how to build the baseline mainline Linux kernel, modules, device tree (`sm8350-xiaomi-venus.dtb`), initramfs, and Android `boot.img` + `vendor_boot.img` images from `omnipha_sm8350_defconfig`.

> [!NOTE]
> Use `./build-venus.sh --hybrid-dtb` (or pass `--stock-vendor-boot PATH --hybrid-dtb`) when building bootable `venus` images for hardware: Xiaomi SM8350 ABL selects `dtb#0` and merges `dtbo_b[31]` before handoff, so bootloader handoff requires a stock-derived hybrid DTB swapped in-place via [`tools/venus_hybrid_dtb.py`](../../tools/venus_hybrid_dtb.py). Hardware measurements are tracked in [`STATUS.md`](STATUS.md) and [`status-details.md`](status-details.md).

## 1. Prerequisites

Host build tools (Ubuntu/Debian):

- `clang`, `lld`, `llvm` (`LLVM=1` cross-build for `ARCH=arm64`; `/usr/lib/llvm-17/bin` is added automatically by [`tools/sm8350_build_common.sh`](../../tools/sm8350_build_common.sh) if `clang` is not symlinked into `/usr/bin`)
- `gcc-aarch64-linux-gnu` (`aarch64-linux-gnu-gcc` when cross-compiling static Dropbear from source)
- `flex`, `bison`, `bc`, `libssl-dev`, `libelf-dev`, `pahole`, `python3`, `device-tree-compiler` (`dtc`)
- `mkbootimg`, `unpack_bootimg`, `android-sdk-platform-tools` (`adb`, `fastboot`)
- `binutils` (`ar`), `dpkg-deb`, `tar`, `gzip`, `lz4`, `cpio`, `fakeroot`, `file`, `curl`
- Static `aarch64` BusyBox + Dropbear (automatically resolved from local cache/packages or `--busybox` / `--dropbear-bin`) and an SSH public key (`--authorized-keys PATH`, defaulting to `~/.ssh/id_ed25519.pub` or `~/.ssh/id_rsa.pub`)

## 2. Build the Kernel, Modules, and Device Tree

```sh
PATH="/usr/lib/llvm-17/bin:$PATH" make -j"$(nproc)" O=out ARCH=arm64 LLVM=1 omnipha_sm8350_defconfig
PATH="/usr/lib/llvm-17/bin:$PATH" make O=out ARCH=arm64 LLVM=1 olddefconfig
PATH="/usr/lib/llvm-17/bin:$PATH" make -j"$(nproc)" O=out ARCH=arm64 LLVM=1 Image Image.gz modules dtbs
```

Expected key outputs:

- Uncompressed kernel image: `out/arch/arm64/boot/Image`
- Compressed kernel image: `out/arch/arm64/boot/Image.gz`
- Xiaomi Mi 11 DTB: `out/arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dtb`

Inspect the compiled DTB with `dtc`:

```sh
dtc -I dtb -O dts out/arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dtb | head -n 60
```

## 3. Reproducible Packaging (`build-venus.sh`)

[`build-venus.sh`](../../build-venus.sh) reuses the shared SM8350 packaging helpers in [`tools/sm8350_build_common.sh`](../../tools/sm8350_build_common.sh), embeds a deterministic static BusyBox + Dropbear initramfs, packages header-v3 `boot.img` and `vendor_boot.img` matching stock `boot_b.img` / `vendor_boot_b.img`, verifies headers and `SHA256SUMS`, and writes artifacts to `out/dist-venus/`:

```sh
./build-venus.sh
```

Useful options:

- `--clean`: remove `OUT_DIR` and `DIST_DIR` before building
- `--skip-kernel`: repackage initramfs/`boot.img`/`vendor_boot.img` without recompiling the kernel
- `--initramfs-only`: build kernel, DTB, `initramfs.cpio.lz4`, `vendor_ramdisk.cpio.lz4`, and `SHA256SUMS` only
- `--header-version 2|3|4`: select Android boot/vendor_boot header version (default: `3`)
- `--busybox PATH` / `--busybox-deb PATH`: supply static `aarch64` BusyBox binary or `.deb`
- `--dropbear-bin PATH` / `--dropbear-dir PATH`: supply static `aarch64` Dropbear binary or root overlay
- `--authorized-keys PATH`: SSH public key installed into `/root/.ssh/authorized_keys`
- `--stock-boot PATH` / `--stock-vendor-boot PATH`: override stock dump paths for header parity checks (automatically checked on `VMWARE006` when present)
- `--inplace-vendor-boot`: replace DTB #0 in-place inside `--stock-vendor-boot` via `tools/mkvendorboot_dtb_inplace.py`
- `--hybrid-dtb`: build a stock-`dtb#0`-derived mainline hybrid DTB via [`tools/venus_hybrid_dtb.py`](../../tools/venus_hybrid_dtb.py) and pack it in-place into `--stock-vendor-boot` (required for Xiaomi SM8350 ABL + `dtbo_b[31]` handoff)

## 4. Measured Stock Boot Image Parameters (`V13.0.8.0.SKBEUXM`)

Measured on `VMWARE006` from the private stock `boot_b.img` and `vendor_boot_b.img` dumps (`MIUI 13`, Android 12, `5.4.147-qgki`):

| Parameter | Value | Source |
|---|---|---|
| `--header_version` | `3` | Stock `boot_b.img` & `vendor_boot_b.img` |
| `--pagesize` | `4096` (`0x1000`) | Stock `vendor_boot_b.img` |
| `--base` | `0x00000000` | Explicit (overrides `mkbootimg` default `0x10000000`) |
| `--kernel_offset` | `0x00008000` | Stock `vendor_boot_b.img` (`kernel load address: 0x00008000`) |
| `--ramdisk_offset` | `0x01000000` | Stock `vendor_boot_b.img` (`ramdisk load address: 0x01000000`) |
| `--tags_offset` | `0x00000100` | Stock `vendor_boot_b.img` (`kernel tags load address: 0x00000100`) |
| `--dtb_offset` | `0x01f00000` | Stock `vendor_boot_b.img` (`dtb address: 0x0000000001f00000`) |
| `--os_version` / `--os_patch_level` | `11.0.0` / `2022-10` | Stock `boot_b.img` |
| Kernel format | Uncompressed `Image` | Stock `boot_b.img` (`kernel_size=47118848`) |
| Ramdisk format | Legacy LZ4 cpio (`lz4 -l`) | Supported by `CONFIG_RD_LZ4=y` |

## 5. Host-Side Check Commands

```sh
# 1. Verify DTB compilation (including W=1)
PATH="/usr/lib/llvm-17/bin:$PATH" make -j"$(nproc)" O=out ARCH=arm64 LLVM=1 W=1 qcom/sm8350-xiaomi-venus.dtb

# 2. Verify boot.img / vendor_boot.img headers against stock dumps
unpack_bootimg --boot_img /path/to/boot_b.img --out /tmp/stock-boot
unpack_bootimg --boot_img out/dist-venus/boot.img --out /tmp/gen-boot
unpack_bootimg --boot_img /path/to/vendor_boot_b.img --out /tmp/stock-vboot
unpack_bootimg --boot_img out/dist-venus/vendor_boot.img --out /tmp/gen-vboot

# 3. Verify initramfs contents
lz4 -d -c out/dist-venus/initramfs.cpio.lz4 | cpio -tv

# 4. Verify reproducible manifest
(cd out/dist-venus && sha256sum -c SHA256SUMS)
```

## 6. Device Tree Baseline (`sm8350-xiaomi-venus.dts`)

- Built on `sm8350.dtsi`, `pm8350.dtsi`, `pm8350b.dtsi`, `pm8350c.dtsi`, `pmk8350.dtsi`, `pmr735a.dtsi`, and `pmr735b.dtsi`.
- `/memory` replaces `memory@80000000` with a zeroed node (`reg = <0x0 0x0 0x0 0x0>`) so Qualcomm ABL populates the 8 GiB DRAM map (`0x80000000..0xb9700000` and `0xc0000000..0x280000000`).
- `/reserved-memory` aligns `xbl_aop_mem`, `pil_adsp_mem`, `pil_slpi_mem`, `pil_cdsp_mem`, `pil_ipa_*`, `pil_gpu_mem`, `pil_spss_mem`, `pil_modem_mem`, `hyp_reserved_mem`, `removed_mem` (`0xd8800000`, `0x8200000`), `disp_rdump_region@e1000000`, `splash_region@e2a00000`, `dfps_data_region@e4d00000`, and `ramoops@e9700000` (`0x280000` inside free System RAM `0xe4e00000..0xeb400000`) with stock `/proc/iomem`.
- `/chosen/framebuffer@e2a00000` exposes the `1440x3200` (`a8r8g8b8`) bootloader splash framebuffer for `simpledrm` + `fbcon`.
- `ufs_mem_hc` (`1d84000`) and `ufs_mem_phy` (`1d87000`) are enabled with `vreg_l7b_2p96`, `vreg_l9b_1p2`, `vreg_l5b_0p88`, `vreg_l6b_1p2`, and `tlmm` GPIO 203 reset.
- `usb_1` / `usb_1_dwc3` (`a600000`) / `usb_1_hsphy` (`88e3000`) are wired in USB 2.0 peripheral mode (`qcom,select-utmi-as-pipe-clk`, `dr_mode = "peripheral"`, `maximum-speed = "high-speed"`) for bring-up gadget serial (`ttyGS0`) and networking (`usb0`).
- `pon_pwrkey` (`KEY_POWER`), `pon_resin` (`KEY_VOLUMEDOWN`), and `pm8350_gpios` GPIO 6 (`KEY_VOLUMEUP`) match stock key mappings.
- `pmk8350.dtsi` provides `nvmem-reboot-mode` wired to PMK8350 SDAM2 `sdam@7100` `restart@48` (`mode-bootloader = <0x02>`).

## 7. Initramfs & Return-to-Fastboot Path

- **USB gadget & console:** `/init` configures `/etc/default/gadget` (`GADGET_NAME=venus`, `GADGET_IP=172.16.42.1/24`, `GADGET_UDC=a600000.usb`) and runs `/sbin/gadget-setup.sh` (`acm.usb0/console=1` -> `/dev/ttyGS0` + RNDIS `usb0`), then starts an interactive shell on `/dev/ttyGS0`.
- **Key-only root SSH & `sudo`:** Dropbear runs on `0.0.0.0:22` (reachable at `172.16.42.1:22`) with password authentication disabled and `/root/.ssh/authorized_keys` (`0600`). `/usr/bin/sudo` (`/bin/sudo`) plus `/etc/sudoers` / `/etc/sudoers.d/90-nopasswd` provide passwordless `sudo` for the SSH user.
- **Userspace watchdog (`600 s`):** `/init` arms a `600 s` timer (`venus_watchdog=600` or `fastboot_watchdog=600` on `/proc/cmdline`, disarmed by `touch /run/boot-ok` or `switch_root`). On expiry, it invokes `/sbin/venus-reboot-fastboot` -> `/sbin/reboot-bootloader` (`LINUX_REBOOT_CMD_RESTART2("bootloader")`, with `panic=2` + SysRq `c` fallback).
- **Panic return:** Default cmdline sets `panic=5 oops=panic qcom_scm.download_mode=0` (`CONFIG_NVMEM_REBOOT_MODE=y`, `CONFIG_PANIC_ON_OOPS=y`, `CONFIG_PANIC_TIMEOUT=5`).
- **Hardware key fallback (device off):** hold **Volume Down + Power** to enter fastboot (`18d1:d00d`).
- **Restore stock boot images from fastboot (never touch `persist*`, `modemst*`, `fsg`, `fsc`, `devinfo`, or boot-chain firmware, and never relock the bootloader):**
  ```sh
  fastboot flash boot_b /path/to/stock/boot_b.img
  fastboot flash vendor_boot_b /path/to/stock/vendor_boot_b.img
  fastboot reboot bootloader
  ```
