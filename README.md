# Linux on Qualcomm SM8350

Mainline-based Linux kernel tree for devices using the Qualcomm Snapdragon 888 platform (`SM8350`, Qualcomm codename `lahaina`). First measured target: OnePlus 9 Pro 5G (`LE2123`, device `lemonadep`).

This is a kernel source tree, not a bootable image and not an installer.

## Source

- Upstream: [kernel.org stable Linux](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git)
- Base tag: `v7.3.8`
- Linux version: 7.3.8
- Branch `main`: base plus measured device changes
- History note: imported shallow (no upstream commit history), developed forward from here

Upstream already carries `arch/arm64/boot/dts/qcom/sm8350.dtsi` and the SM8350 boards (HDK, MTP, Sony Xperia). No OnePlus 9 Pro board exists upstream; `sm8350-oneplus-lemonadep.dts` is the planned first device tree.

## Devices

The table lists every device tree in this tree. A device tree does not by itself prove working hardware support.

| Device tree | Model | DT present | Measured |
|---|---|---|---|
| `sm8350-oneplus-lemonadep.dts` | `OnePlus 9 Pro 5G (LE2123, lemonadep)` | Yes | Mainline `7.3.8-g699c33af851f` (`699c33af851f`, `2026-12-11`): USB gadget shell + SSH + fastboot return verified; see [`STATUS.md`](Documentation/oneplus-lemonadep/STATUS.md) |

SoC facts (measured on the OnePlus 9 Pro via adb, 2026-12-11):

- `ro.soc.model = SM8350`, `ro.board.platform = lahaina`
- Stock OS: OxygenOS 14 `LE2123_14.0.0.1902(EX01)`, stock kernel `5.4.254-qgki`
- Bootloader: unlocked (`ro.boot.flash.locked = 0`, `verifiedbootstate = orange`, `vbmeta.device_state = unlocked`)
- Slot layout: A/B; active slot at measurement: `_b`

## Status

Measured hardware and bring-up status for the OnePlus 9 Pro 5G (`LE2123`, `lemonadep`) is tracked in [`Documentation/oneplus-lemonadep/STATUS.md`](Documentation/oneplus-lemonadep/STATUS.md). Only results measured on the unit are reported (with model, kernel version, commit, and date).

Summary (`OnePlus 9 Pro 5G LE2123`, `7.3.8-g699c33af851f`, commit `699c33af851f`, `2026-12-11`):

- First mainline boot verified via both `fastboot boot` and flashed `boot_b` + `vendor_boot_b` using the reproducible stock-`dtb#0` hybrid DTB (`tools/lemonadep_hybrid_dtb.py`) and AVB-preserving v3 `vendor_boot` (`tools/mkvendorboot_dtb_inplace.py`).
- USB-C peripheral gadget (`1d6b:0104`) provides `/dev/ttyGS0` shell, `usb0` (`172.16.42.1/24`), and Dropbear ED25519 SSH login from host.
- Automatic return to fastboot (`18d1:d00d`) verified for forced kernel panic (`8.1 s`), userspace watchdog expiry (`42.2 s` with 30 s timer; default `600 s`), deliberate broken boot (`15.1 s`), and `/sbin/lemonadep-reboot-fastboot` (`8.1 s`), with `pstore/ramoops` preserved.
- Clean return to stock OxygenOS 14 `LE2123_14.0.0.1902(EX01)` verified (`5.4.254-qgki-gd2a1055adeb0`).
- Stock device tree sources for lemonadep are archived in the `phone-second-life` repository, `devices/mb016/devicetree/`.

## Related

- Device file (Geräteakte): `phone-second-life` repository, `devices/mb016/`
- Sister trees: [linux-qualcomm-sm8450](https://github.com/omnipha/linux-qualcomm-sm8450) (SM8450/taro), [linux-qualcomm-sm8250](https://github.com/omnipha/linux-qualcomm-sm8250) (SM8250)

## Contributing

- Follow the organization-wide [CONTRIBUTING](https://github.com/omnipha/.github/blob/main/CONTRIBUTING.md).
- Sign commits (`git commit -s`), English commit messages.
- Never commit or log secrets.
