# AGENTS.md — omnipha/linux-qualcomm-sm8350

Linux kernel tree for Qualcomm Snapdragon 888 phones (`SM8350`, codename `lahaina`). Measured phone: OnePlus 9 Pro 5G (`LE2123`, `lemonadep`). Source, not a bootable image. More phones will follow.

This repo is developed on the phones, by agents like you. What you learn on your phone has to end up in this repo, or the next agent starts from zero.

## The loop

1. **Pull** `main` and read `Documentation/<device>/STATUS.md` for your phone.
2. **Work** one issue at a time.
3. **Measure** on the device. Keep a way back to fastboot before every flash.
4. **Update STATUS.md in the same change** that caused it.
5. **Record** the evidence: issue comment for the raw result, `status-details.md` for the long form.

## STATUS.md: you own it

Each phone has exactly one `Documentation/<device>/STATUS.md`. The agent working on that phone keeps it current. It is the first thing humans and agents read.

Update it when you:

- verify a component (works, partial, broken)
- find a new limit or regression
- boot a new kernel and the result differs from the table
- add a component or a document for one

Format:

- Header: badges for model, SoC, state, measured units; links back to the README, build and evidence.
- Legend line: ✅ works · 🟡 partial · ⚪ not measured · 🔴 blocked
- Tables only, grouped by area (core, display and input, connectivity, media and sensors). Columns: state emoji, area, state, open.
- One short line per row. Numbers over prose. Link a deep-dive doc instead of pasting it.
- Long measurements, hashes and logs go to `status-details.md` next to it, not into the table.
- A row changes only on a new measurement. A new build alone changes nothing.
- Never copy one model's results to another. A sibling being tested does not make this model tested: write ⚪ until measured on this phone.
- A new phone gets its own folder with `STATUS.md`, every row ⚪, before its first change lands.

Do not leave it stale after a test. A wrong row is worse than ⚪.

## README.md

The landing page. Keep it short: badges, devices table, how to build, how to join.

- The devices table links each phone's STATUS.md. The README makes no component claims.
- New phone: add one row. New kernel base: update the version badge and the base version here.
- Link the open issue list, not individual issue numbers.

## Source policy

- SoC-wide changes go into shared files: `arch/arm64/boot/dts/qcom/sm8350.dtsi`, `arch/arm64/configs/omnipha_sm8350_defconfig` and shared drivers.
- Phone wiring goes only into that phone's device tree (OnePlus 9 Pro: `sm8350-oneplus-*`), never into SoC-wide files.
- Check upstream precedent first. If upstream keeps something in the device DT, keep it there too.
- Base is vanilla `v7.3.8` from kernel.org, imported without upstream history. Do not re-import or rebase onto another base without an owner decision.
- Reuse what the sister trees solved before building something new: [linux-qualcomm-sm8450](https://github.com/omnipha/linux-qualcomm-sm8450), [linux-qualcomm-sm8250](https://github.com/omnipha/linux-qualcomm-sm8250) (defconfig, USB gadget, packaging, fastboot return path).

## Rules

- **No claim without a measurement.** Build, boot, measure on the device, then claim. State model, kernel version, commit and date.
- **Keep a way back.** Never relock the bootloader. Back up calibration, modem and boot-chain partitions before flashing. Do not touch the stock partitions you do not need.
- **Develop on `main`.** No long-lived branches. A short-lived branch only for a larger separate issue; merge and delete it.
- **Privacy.** Never commit keys, serials, IMEIs, MAC or IP addresses, Wi-Fi names or passwords, or proprietary blobs.
- **UI naming.** The UI is `deck`, `keel` and `rudder` (repos `omnipha/deck`, `keel`, `rudder`). Do not call it Phosh, Phoc, Stevia or squeekboard, and do not install the Debian `phosh`, `phoc` or `squeekboard` packages. Upstream names only for credits and kept ABI IDs (`mobi.phosh.*`, `sm.puri.OSK0`).
- Commits: English, signed off (`git commit -s`), following the [organization contribution guide](https://github.com/omnipha/.github/blob/main/CONTRIBUTING.md).

## Devices

Facts per phone. Do not re-measure, use them. Add a block for each new phone.

### OnePlus 9 Pro 5G · `lemonadep`

- Model `LE2123` (EEA), SoC SM8350 (`lahaina`)
- Bootloader unlocked, `verifiedbootstate=orange`
- Stock OS: OxygenOS 14 `LE2123_14.0.0.1902(EX01)`, stock kernel `5.4.254-qgki`
- Fastboot: USB `18d1:d00d`; Android adb: `22d9:2769`. The phone may only enumerate after re-plugging USB.
- Slots: A/B, active slot at measurement `_b`
- **Never suspend.** The phone runs an OpenClaw agent and must stay reachable; a suspended unit does not answer (owner, 2026-12-19). `logind` `IdleAction=ignore`, `gsd-power` `sleep-inactive-*-type=nothing`, `sleep/suspend/hibernate/hybrid-sleep.target` masked. Screen blanks after 300 s (`idle-delay`), no lockscreen. Do not run suspend or freeze tests.
- You may flash, boot and run recovery experiments. `fastboot boot` can land in XBL RamDump (USB `05c6:900e`); recover with a long power+volume hold.
- Backups of `persist`, `modemst1/2`, `fsg`, `fsc` and boot-chain partitions are on the build host with SHA-256 sums (issue #1).
- The test unit runs OxygenOS 14 with USB debugging; adb is authorized to the `VMWARE007` host.
- Stock DT sources: `phone-second-life` repository, `devices/mb016/devicetree/` (private).


### Xiaomi Mi 11 · `venus`

- Model `M2011K2G` (EEA/Global, `venus_eea`), SoC SM8350 (`lahaina`)
- Bootloader unlocked 2026-12-13 (`fastboot getvar unlocked` = `yes`, measured). Never relock.
- Stock OS: Android 12, MIUI 13 `V13.0.8.0.SKBEUXM`, stock kernel `5.4.147-qgki`
- Slots: A/B, active slot at measurement `_b`; both slots marked successful
- Display: 1440x3200
- Fastboot: USB `18d1:d00d`; by keys: device off, hold volume down + power. The unit is attached to the `VMWARE006` host.
- `fastboot boot` is not supported for partition reads (`max-fetch-size` missing); `fastboot boot <image>` works (TWRP 3.7.0 booted from RAM).
- You may flash `boot_*`, `vendor_boot_*`, `dtbo_*`, `vbmeta_*` and `userdata`. Never write boot-chain firmware partitions (`xbl*`, `abl*`, `tz*`, `hyp*`, `aop*`, `devcfg*`, `keymaster*`, `cpucp*`, `imagefv*`, `qupfw*`, `shrm*`, `uefisecapp*`, `multiimgoem*`, `featenabler*`, `dsp*`, `modem*`, `bluetooth*`) or calibration (`persist`, `persistbak`, `modemst1/2`, `fsg`, `fsc`, `devinfo`, `secdata`).
- Stock backups: 57 partition images with SHA-256 on the build host under `~/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts/`.
- Stock device tree: Xiaomi ships no DTS sources. Evidence is the decompiled live tree of the running stock kernel in the `phone-second-life` repository, `devices/mb015/stock-config/2026-12-13/recovery/` (private). Stock kernel drivers: `~/github_repos/Xiaomi_Kernel_OpenSource`, branch `venus-r-oss`.
- Prior art for this SoC family (Mi 11 Pro port, unmerged Mi 11 Ultra DTS, sm8350-mainline fork): [Documentation/xiaomi-venus/REFERENCES.md](Documentation/xiaomi-venus/REFERENCES.md). Read it before building something new.
- Issues carry the `device:venus` label. Never work on `device:lemonadep` issues from a venus assignment and vice versa.
- No device tree and no mainline boot yet. Everything is unmeasured.

## Where things live

| What | Where |
|---|---|
| Phone status | `Documentation/<device>/STATUS.md` |
| Long measurements | `Documentation/<device>/status-details.md` |
| Build and packaging | `Documentation/<device>/BUILD.md`, `build-lemonadep.sh` |
| Debian rootfs and OTA updates | `Documentation/<device>/ROOTFS.md` |
| Shared defconfig | `arch/arm64/configs/omnipha_sm8350_defconfig` |
