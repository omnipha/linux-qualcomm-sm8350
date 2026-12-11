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
| `sm8350-oneplus-lemonadep.dts` | `OnePlus 9 Pro 5G (LE2123, lemonadep)` | Yes | Build verified (`#2`); no mainline boot attempted yet |

SoC facts (measured on the OnePlus 9 Pro via adb, 2026-12-11):

- `ro.soc.model = SM8350`, `ro.board.platform = lahaina`
- Stock OS: OxygenOS 14 `LE2123_14.0.0.1902(EX01)`, stock kernel `5.4.254-qgki`
- Bootloader: unlocked (`ro.boot.flash.locked = 0`, `verifiedbootstate = orange`, `vbmeta.device_state = unlocked`)
- Slot layout: A/B; active slot at measurement: `_b`

## Status

No device status document yet; first boot attempt pending. This section and `Documentation/<device>/STATUS.md` will be filled with measured results only (model, kernel version, commit, date) — never untested claims.

Known from bring-up preparation (2026-12-11):

- A `fastboot boot` test using a Lineage `boot.img` and the installed stock `vendor_boot` ended in XBL RamDump (USB `05c6:900e`). Nothing was flashed; the cause remains unverified. A compatible and tested recovery path is not yet available.
- Stock device tree sources for lemonadep are archived in the `phone-second-life` repository, `devices/mb016/devicetree/`.

## Related

- Device file (Geräteakte): `phone-second-life` repository, `devices/mb016/`
- Sister trees: [linux-qualcomm-sm8450](https://github.com/omnipha/linux-qualcomm-sm8450) (SM8450/taro), [linux-qualcomm-sm8250](https://github.com/omnipha/linux-qualcomm-sm8250) (SM8250)

## Contributing

- Follow the organization-wide [CONTRIBUTING](https://github.com/omnipha/.github/blob/main/CONTRIBUTING.md).
- Sign commits (`git commit -s`), English commit messages.
- Never commit or log secrets.
