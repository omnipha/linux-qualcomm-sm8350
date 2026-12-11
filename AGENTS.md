# AGENTS.md — linux-qualcomm-sm8350

Kernel source tree for the Qualcomm Snapdragon 888 platform (`SM8350`, Qualcomm codename `lahaina`). Measured target: OnePlus 9 Pro 5G (`LE2123`, device `lemonadep`). This is source, not a bootable image.

## Source policy

- Changes that apply to all SM8350 devices belong in shared files: `arch/arm64/boot/dts/qcom/sm8350.dtsi`, a shared defconfig `arch/arm64/configs/omnipha_sm8350_defconfig`, and shared drivers.
- Device-specific device-tree wiring belongs only in the device or device-family device tree (OnePlus 9 Pro: `sm8350-oneplus-*`), never in SoC-wide files.
- Check upstream precedent first: if upstream Linux keeps something device-specific in the device DT or family DT, keep it there here too.
- Base is vanilla `v7.3.8` from kernel.org, imported without upstream history. Do not re-import or rebase onto other bases without an explicit owner decision.
- Reuse what the sister trees already solved: check [linux-qualcomm-sm8450](https://github.com/omnipha/linux-qualcomm-sm8450) and [linux-qualcomm-sm8250](https://github.com/omnipha/linux-qualcomm-sm8250) (defconfig, USB gadget, packaging, fastboot return path) before building something new.

## Device facts (do not re-measure, use these)

- SoC: SM8350 (lahaina), Snapdragon 888
- Device: OnePlus 9 Pro 5G, LE2123 (EEA), device `lemonadep`
- Bootloader: unlocked (2026-12-11; `ro.boot.flash.locked=0`, `verifiedbootstate=orange`)
- Stock OS: OxygenOS 14 `LE2123_14.0.0.1902(EX01)`, stock kernel `5.4.254-qgki`
- Fastboot: real bootloader fastboot over USB, USB `18d1:d00d`; Android ADB `22d9:2769`. The device may only enumerate after re-plugging USB.
- Never relock the bootloader. The worker may flash, boot and run recovery experiments itself (owner decision 2026-12-11). Calibration/modem partitions (`persist`, `modemst1/2`, `fsg`, `fsc`) and the boot-chain partitions are backed up on the build host with SHA-256 sums (issue #1); keep a way back to fastboot before every flash.
- Slot layout: A/B; active slot at measurement: `_b`
- 2026-12-11: `fastboot boot` of a Lineage `boot.img` with the installed stock `vendor_boot` ended in XBL RamDump (USB `05c6:900e`); cause unverified, nothing flashed. Treat `fastboot boot` as able to land in RamDump; recover with a long power+volume hold.

## Reporting results

- Claim measurements only for the exact device and unit they were measured on, and state model, kernel version, commit and date. Never present untested hardware as working.
- Keep a `Documentation/<device>/STATUS.md` per device once first boot data exists.

## Device access

- The OnePlus 9 Pro test unit runs OxygenOS 14 with USB debugging; adb is authorized to the VMWARE007 host.
- Stock DT sources: `phone-second-life` repository, `devices/mb016/devicetree/` (private).

## Contributing

- Follow the organization-wide [CONTRIBUTING](https://github.com/omnipha/.github/blob/main/CONTRIBUTING.md).
- Sign commits (`git commit -s`), English commit messages.
- Never commit or log secrets.

## Branches

- Develop directly on `main`. No long-lived branches.
- A short-lived feature branch only for a larger, separate issue; merge it into `main` and delete it.

## UI stack naming

- The UI is Omnipha `deck` (shell), `keel` (compositor), `rudder` (on-screen keyboard); repos `omnipha/deck`, `omnipha/keel`, `omnipha/rudder`. Never call it Phosh/Phoc/Stevia/squeekboard in docs, issues or commits; never install Debian `phosh`/`phoc`/`squeekboard`.
- Upstream names only for origin/credits and kept ABI IDs (`mobi.phosh.*`, `sm.puri.OSK0`).
