# Subsystem PR Merge Plan & Integration Dry Run — Xiaomi Mi 11 (`M2011K2G`, `venus`)

Tracking issue: [#95](https://github.com/omnipha/linux-qualcomm-sm8350/issues/95) · Base verified: `main` [`ace244028`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/ace244028) (`2026-12-14`) · Runbook: [`MEASURE.md`](MEASURE.md) · Status: [`STATUS.md`](STATUS.md) · Measurements: [`status-details.md`](status-details.md)

> [!IMPORTANT]
> **Integration State & Section 5–8 Execution Progress (`2026-12-17`, vs `main` [`8603b523e`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/8603b523e)):**
> PR [#92](https://github.com/omnipha/linux-qualcomm-sm8350/pull/92) (`venus-integration`, issue [#91](https://github.com/omnipha/linux-qualcomm-sm8350/issues/91)) squash-merged the combined code of the original ten subsystem branches into `main` as [`1ee540728`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/1ee540728), and PR [#94](https://github.com/omnipha/linux-qualcomm-sm8350/pull/94) added [`MEASURE.md`](MEASURE.md) as `ace244028`.
> Subsequent landed milestones on `main`: **7** of the original 10 subsystem PRs merged (`#87`, `#78`, `#80`, `#81`, `#82`, `#85`, `#90`), `#104` (`2ba9111c3`, WLAN/MAC + `qcom_battmgr`), `#116` (`d78e474a8`), `#130` (`8ac16a979`, `STATUS.md` checklist rewrite), and `#79` closed per Case B. Currently **`21`** `device:venus` PRs remain open (`#83`, `#84`, `#109`–`#114`, `#117`, `#131`–`#142`, with `#114` refreshed directly on `main` as a Case B close candidate). See [Section 8](#8-post-130-8ac16a979-full-tree-pr-audit-conflict-repair--21-pr-dry-run-2026-12-16--2026-12-17-issue-95).
> **Do not merge or upgrade `STATUS.md` rows from `⚪`/`🟡` to `✅` until on-device measurement succeeds per [`MEASURE.md`](MEASURE.md).**

---

## 1. Per-Branch Conflict Probe (`git merge-tree` vs `main` `ace244028`)

Every branch was probed on the host using `git merge-tree --write-tree --name-only <target> <pr-head>` against both current `main` (`ace244028`) and pre-[#92] `main` (`9bb9ed515`) to distinguish conflicts caused by `1ee540728` already landing the combined changes from conflicts caused by older branch bases:

| PR | Issue | Subsystem | Branch | Head SHA | Base vs `ace244028` | Clean vs `ace244028`? | Conflict files vs `main` (`ace244028`) | Clean vs pre-`#92` (`9bb9ed515`)? |
|---|---|---|---|---|---|---|---|---|
| [#78](https://github.com/omnipha/linux-qualcomm-sm8350/pull/78) | [#65](https://github.com/omnipha/linux-qualcomm-sm8350/issues/65) | Touch (`stmfts_spi`) | `issue-65-xiaomi-venus-fts-touch` | `7f070d5b8` | `b079c1d49` | No (5 conflicts) | `Documentation/xiaomi-venus/STATUS.md`, `Documentation/xiaomi-venus/status-details.md`, `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`, `tools/test_venus_hybrid_dtb.py`, `tools/venus_hybrid_dtb.py` | No (5 conflicts: same 5 files due to `b079c1d49` pre-`#66`/`#67` base) |
| [#79](https://github.com/omnipha/linux-qualcomm-sm8350/pull/79) | [#68](https://github.com/omnipha/linux-qualcomm-sm8350/issues/68) | WLAN / BT (`wcn6855`) | `issue-68-xiaomi-venus-wlan-bt` | `fb7cd7d97` | `9da71355b` | No (5 conflicts) | `Documentation/xiaomi-venus/status-details.md`, `Documentation/xiaomi-venus/venus-rootfs-sync`, `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`, `tools/test_venus_hybrid_dtb.py`, `tools/venus_hybrid_dtb.py` | Yes (0 conflicts) |
| [#80](https://github.com/omnipha/linux-qualcomm-sm8350/pull/80) | [#69](https://github.com/omnipha/linux-qualcomm-sm8350/issues/69) | Audio (`adsp`/`cs35l41`/`wcd9385`) | `issue-69-xiaomi-venus-audio` | `2a4957219` | `9da71355b` | No (4 conflicts) | `Documentation/xiaomi-venus/status-details.md`, `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`, `tools/test_venus_hybrid_dtb.py`, `tools/venus_hybrid_dtb.py` | Yes (0 conflicts) |
| [#81](https://github.com/omnipha/linux-qualcomm-sm8350/pull/81) | [#70](https://github.com/omnipha/linux-qualcomm-sm8350/issues/70) | Sensors / FP / Haptics / IR | `issue-70-xiaomi-venus-sensors` | `c27a2eacb` | `9da71355b` | No (5 conflicts) | `Documentation/xiaomi-venus/venus-remoteproc-init`, `Documentation/xiaomi-venus/venus-rootfs-sync`, `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`, `tools/test_venus_hybrid_dtb.py`, `tools/venus_hybrid_dtb.py` | Yes (0 conflicts) |
| [#82](https://github.com/omnipha/linux-qualcomm-sm8350/pull/82) | [#71](https://github.com/omnipha/linux-qualcomm-sm8350/issues/71) | Cameras (`camcc`/`pm8008`/`ov13b10`) | `issue-71-xiaomi-venus-cameras` | `c5a24f861` | `9da71355b` | No (3 conflicts) | `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`, `tools/test_venus_hybrid_dtb.py`, `tools/venus_hybrid_dtb.py` | Yes (0 conflicts) |
| [#83](https://github.com/omnipha/linux-qualcomm-sm8350/pull/83) | [#72](https://github.com/omnipha/linux-qualcomm-sm8350/issues/72) | Modem (`mpss`/`ipa`/`rmtfs`) | `issue-72-xiaomi-venus-modem` | `a12cefa05` | `9da71355b` | No (6 conflicts) | `Documentation/xiaomi-venus/build-venus-rootfs.sh`, `Documentation/xiaomi-venus/venus-remoteproc-init`, `Documentation/xiaomi-venus/venus-rootfs-sync`, `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`, `tools/test_venus_hybrid_dtb.py`, `tools/venus_hybrid_dtb.py` | Yes (0 conflicts) |
| [#84](https://github.com/omnipha/linux-qualcomm-sm8350/pull/84) | [#73](https://github.com/omnipha/linux-qualcomm-sm8350/issues/73) | GNSS (`qmi_loc`/`qrtr`) | `issue-73-xiaomi-venus-gnss` | `8f58ecb5a` | `9da71355b` | No (6 conflicts) | `Documentation/xiaomi-venus/build-venus-rootfs.sh`, `Documentation/xiaomi-venus/venus-remoteproc-init`, `Documentation/xiaomi-venus/venus-rootfs-sync`, `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`, `tools/test_venus_hybrid_dtb.py`, `tools/venus_hybrid_dtb.py` | Yes (0 conflicts) |
| [#85](https://github.com/omnipha/linux-qualcomm-sm8350/pull/85) | [#74](https://github.com/omnipha/linux-qualcomm-sm8350/issues/74) | NFC (`sn100` on `i2c15`) | `issue-74-xiaomi-venus-nfc` | `c0aca0aaf` | `9da71355b` | No (3 conflicts) | `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts`, `tools/test_venus_hybrid_dtb.py`, `tools/venus_hybrid_dtb.py` | Yes (0 conflicts) |
| [#87](https://github.com/omnipha/linux-qualcomm-sm8350/pull/87) | [#86](https://github.com/omnipha/linux-qualcomm-sm8350/issues/86) | ADSP PAS relocation audit | `issue-86-xiaomi-venus-adsp-reloc` | `b17d60cdd` | `9da71355b` | No (1 conflict) | `tools/test_venus_hybrid_dtb.py` | Yes (0 conflicts) |
| [#90](https://github.com/omnipha/linux-qualcomm-sm8350/pull/90) | [#63](https://github.com/omnipha/linux-qualcomm-sm8350/issues/63) | Battery / Charger / VADC | `issue-63-xiaomi-venus-battery-charging` | `bd03c4b9c` | `9bb9ed515` | No (3 conflicts) | `Documentation/xiaomi-venus/venus-remoteproc-init`, `Documentation/xiaomi-venus/venus-rootfs-sync`, `tools/test_venus_hybrid_dtb.py` | Yes (0 conflicts) |

Notes on GitHub state and auto-merges:
- GitHub reports `"mergeable": false`, `"mergeable_state": "dirty"` for all ten PRs against `main` (`ace244028`).
- `arch/arm64/configs/omnipha_sm8350_defconfig` auto-merges cleanly against `ace244028` for all five PRs that modify it (`#78`–`#82`).
- `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts` and `tools/venus_hybrid_dtb.py` also auto-merge cleanly for `#90` against `ace244028` because its PMK8350 VADC and `pmic-glink` hunks are disjoint from `#78`–`#85`.

---

## 2. Dependency-Ordered Merge Sequence

To avoid cascading inter-branch conflicts and preserve chronological measurement/documentation order, merge or close the ten branches in the following sequence (matching the order proven in [`1ee540728`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/1ee540728)):

| Order | PR | Issue | Branch | Dependency & Conflict-Avoidance Rationale |
|---|---|---|---|---|
| 1 | [#87](https://github.com/omnipha/linux-qualcomm-sm8350/pull/87) | [#86](https://github.com/omnipha/linux-qualcomm-sm8350/issues/86) | `issue-86-xiaomi-venus-adsp-reloc` | Touches only `tools/test_venus_hybrid_dtb.py` (`+24/-1`), locking in the ADSP PAS relocation invariants (`pil_adsp_region@86100000`, absent `qcom,pil-reloc-info`) before ADSP-adjacent PRs (`#80`, `#81`, `#83`, `#84`, `#90`) extend the test file. |
| 2 | [#78](https://github.com/omnipha/linux-qualcomm-sm8350/pull/78) | [#65](https://github.com/omnipha/linux-qualcomm-sm8350/issues/65) | `issue-65-xiaomi-venus-fts-touch` | Oldest base (`b079c1d49`, pre-`#66` GPU / pre-`#67` USB3). Adds `stmfts_spi.c` and initializes `qupv3_id_1` / `gpi_dma1` / `tlmm` / `STATUS.md` (`#65`) first so subsequent `qupv3_id_1` and `STATUS.md` PRs (`#79`, `#80`, `#82`) do not compound stale-base drift. |
| 3 | [#79](https://github.com/omnipha/linux-qualcomm-sm8350/pull/79) | [#68](https://github.com/omnipha/linux-qualcomm-sm8350/issues/68) | `issue-68-xiaomi-venus-wlan-bt` | Second of three PRs updating `STATUS.md` and `status-details.md` (`#68` measurements after `#65`/`#67`), plus `venus-rootfs-sync` (`adsp.mdt` / `ath11k` / `qca` firmware staging) and `omnipha_sm8350_defconfig` (`CFG80211_DEBUGFS`, `MAC80211_DEBUGFS`, `ATH11K_DEBUGFS`). |
| 4 | [#80](https://github.com/omnipha/linux-qualcomm-sm8350/pull/80) | [#69](https://github.com/omnipha/linux-qualcomm-sm8350/issues/69) | `issue-69-xiaomi-venus-audio` | Third PR updating `STATUS.md` and `status-details.md` (`#69` cold-boot measurements appended after `#68`), adds `ucm2/` + codec/machine driver patches, and adds `i2c8` (`cs35l41`) + ADSP APR/Bolero nodes after `#87` and `#79`. `venus-rootfs-sync` hunk (`SRC` copy) is disjoint from `#79`. |
| 5 | [#81](https://github.com/omnipha/linux-qualcomm-sm8350/pull/81) | [#70](https://github.com/omnipha/linux-qualcomm-sm8350/issues/70) | `issue-70-xiaomi-venus-sensors` | Introduces SLPI remoteproc (`5c00000`) and updates `venus-remoteproc-init` from single-`adsp` loops to multi-remoteproc handling plus `qupv3_id_0` (`spi1`, `i2c6`) and `CONFIG_IR_SPI=m`. Landing before `#83`/`#84`/`#90` establishes the multi-remoteproc shell structure once. |
| 6 | [#82](https://github.com/omnipha/linux-qualcomm-sm8350/pull/82) | [#71](https://github.com/omnipha/linux-qualcomm-sm8350/issues/71) | `issue-71-xiaomi-venus-cameras` | Touches zero rootfs/remoteproc scripts (`venus-remoteproc-init`, `venus-rootfs-sync`, `build-venus-rootfs.sh`). Shares `vreg_disp_vddd`, `i2c13` (`pm8008`), `fsa4480_sbu_mux`, and `panel_reset_state` DTS anchors with `#79`/`#85`, and re-enables camera `gpio-regulator@0..3` in `venus_hybrid_dtb.py`. |
| 7 | [#83](https://github.com/omnipha/linux-qualcomm-sm8350/pull/83) | [#72](https://github.com/omnipha/linux-qualcomm-sm8350/issues/72) | `issue-72-xiaomi-venus-modem` | Establishes MPSS (`4080000`), IPA (`1e40000`), IMEM `modem-tables`, `rmtfs_mem` (`0x9f000000`), and `modemmanager` in `build-venus-rootfs.sh`, `venus-remoteproc-init`, and `venus-rootfs-sync`. Must precede `#84` so MPSS baseline lands before GNSS overlays on it. |
| 8 | [#84](https://github.com/omnipha/linux-qualcomm-sm8350/pull/84) | [#73](https://github.com/omnipha/linux-qualcomm-sm8350/issues/73) | `issue-73-xiaomi-venus-gnss` | Parallel MPSS/IPA/RMTFS branch that adds `gnss-share` in `build-venus-rootfs.sh` (replacing `modemmanager` on the branch; keep both `modemmanager gnss-share` together) and GNSS `QMI_LOC` documentation/test assertions on top of `#83`. |
| 9 | [#85](https://github.com/omnipha/linux-qualcomm-sm8350/pull/85) | [#74](https://github.com/omnipha/linux-qualcomm-sm8350/issues/74) | `issue-74-xiaomi-venus-nfc` | Touches only 3 files (`sm8350-xiaomi-venus.dts`, `venus_hybrid_dtb.py`, `test_venus_hybrid_dtb.py`) for `sn100` on `i2c15` (`0x884000`) and `gpi_dma2`/`qupv3_id_2`. Placed after `#78`–`#84` so `qupv3_id_2` (`#79` UART18) and `tlmm` anchors are already settled. |
| 10 | [#90](https://github.com/omnipha/linux-qualcomm-sm8350/pull/90) | [#63](https://github.com/omnipha/linux-qualcomm-sm8350/issues/63) | `issue-63-xiaomi-venus-battery-charging` | Newest base (`9bb9ed515`). Its DTS/hybrid-DTB hunks (`pmic-glink` VADC fallback + PMK8350 thermistor channels) are completely disjoint from `#78`–`#85`; placing it last lets `venus-remoteproc-init` (`modprobe qcom_battmgr`) and `venus-rootfs-sync` (`Before=upower.service`) layer cleanly after `#81`/`#83`/`#84`. |

---

## 3. Files Touched by More Than One Branch

Across all ten PRs, **24 files** are modified in total: **9 shared files** touched by 2–10 branches and **15 single-branch files**.

### 3.1 Shared Files (9 Files Touched by >1 Branch)

| File | Branches | PRs | Overlap / Dependency Reason |
|---|---|---|---|
| `tools/test_venus_hybrid_dtb.py` | 10 | `#78`, `#79`, `#80`, `#81`, `#82`, `#83`, `#84`, `#85`, `#87`, `#90` | Every PR appends pre- and post-`dtbo_b[31]` assertions inside `test_real_stock_hybrid_dtb_and_dtbo_merge` around lines `122`–`225`. |
| `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts` | 9 | `#78`, `#79`, `#80`, `#81`, `#82`, `#83`, `#84`, `#85`, `#90` | Shared board DTS anchors (`vreg_disp_vddd`, `&adsp`, `&qupv3_id_1`, `&gpi_dma1`, `fsa4480_sbu_mux`, `panel_reset_state`); `#83`/`#84` both wire `&ipa` and `&mpss`; `#90` is disjoint (`pmic-glink` / `pmk8350_vadc`). |
| `tools/venus_hybrid_dtb.py` | 9 | `#78`, `#79`, `#80`, `#81`, `#82`, `#83`, `#84`, `#85`, `#90` | Shared injection/neutralization anchors inside `build_hybrid_dts()` (`qupv3_id_1`/`2`, `gpi_dma1`/`2`, `adsp`, `dtbo_b[31]` pre-disable blocks); `#83`/`#84` add identical `sram-ml`/`ipa-ml`/`remoteproc-ml`/`memory@9f000000` blocks; `#90` is disjoint (VADC/`pmic-glink`). |
| `Documentation/xiaomi-venus/venus-rootfs-sync` | 6 | `#79`, `#80`, `#81`, `#83`, `#84`, `#90` | Firmware staging (`adsp.mdt`, `slpi.mdt`, `modem.mdt`, `ath11k`, `qca`), `venus-remoteproc.service` unit ordering (`#83`/`#84`/`#90`), and UCM2 sync (`#80`, disjoint). |
| `arch/arm64/configs/omnipha_sm8350_defconfig` | 5 | `#78`, `#79`, `#80`, `#81`, `#82` | Disjoint Kconfig sections: `#78` (`CONFIG_TOUCHSCREEN_STMFTS_SPI=y`), `#79` (`CFG80211`/`MAC80211`/`ATH11K_DEBUGFS`), `#80` (`CONFIG_SND_SOC_CS35L41_I2C=m`), `#81` (`RC_CORE`/`LIRC`/`RC_DEVICES`/`IR_SPI`), `#82` (`VIDEO_OV13B10`/`V4L2_FLASH_LED_CLASS`). Zero merge conflicts. |
| `Documentation/xiaomi-venus/venus-remoteproc-init` | 4 | `#81`, `#83`, `#84`, `#90` | Remoteproc startup loop (`slpi` in `#81`, `modem` + `rmnet_ipa0` in `#83`/`#84`, `modprobe qcom_battmgr` / `qcom_pmic_glink` in `#90`). |
| `Documentation/xiaomi-venus/STATUS.md` | 3 | `#78`, `#79`, `#80` | Header kernel commit line (`#78`, `#79`) and individual subsystem rows (`#78` Touch, `#79` Wi-Fi/BT, `#80` Audio). |
| `Documentation/xiaomi-venus/status-details.md` | 3 | `#78`, `#79`, `#80` | Appended hardware measurement sections (`#78` Touch `#65`, `#79` WLAN/BT `#68`, `#80` Audio `#69`). |
| `Documentation/xiaomi-venus/build-venus-rootfs.sh` | 2 | `#83`, `#84` | Package list line `294`: `#83` adds `modemmanager`, `#84` adds `gnss-share`; combined integration retains both (`modemmanager gnss-share`). |

### 3.2 Single-Branch Files (15 Files Touched by 1 Branch Only)

- `#78` (`touch`): `drivers/input/touchscreen/Kconfig`, `drivers/input/touchscreen/Makefile`, `drivers/input/touchscreen/stmfts_spi.c`
- `#79` (`wlan/bt`): `Documentation/xiaomi-venus/venus-bt-init`, `Documentation/xiaomi-venus/venus-wifi-init`
- `#80` (`audio`): `Documentation/xiaomi-venus/ucm2/Qualcomm/sm8250/Xiaomi-Mi-11/HiFi.conf`, `Documentation/xiaomi-venus/ucm2/Qualcomm/sm8250/Xiaomi-Mi-11/Xiaomi-Mi-11.conf`, `sound/soc/codecs/cs35l41.c`, `sound/soc/codecs/lpass-tx-macro.c`, `sound/soc/qcom/sm8250.c`
- `#81` (`sensors`): `drivers/input/misc/aw8695-haptics.c`
- `#82` (`cameras`): `Documentation/devicetree/bindings/media/i2c/ovti,ov13b10.yaml`, `drivers/media/i2c/ov13b10.c`
- `#90` (`battery`): `Documentation/devicetree/bindings/soc/qcom/qcom,pmic-glink.yaml`, `drivers/power/supply/qcom_battmgr.c`

---

## 4. Scratch Integration Dry-Run & Hybrid DTB Verification (`2026-12-14`)

A scratch integration branch (`scratch/issue-95-integration`) was created from `main` (`ace244028`) in an isolated worktree, merging all ten PR heads in the Section 2 order (`#87 -> #78 -> #79 -> #80 -> #81 -> #82 -> #83 -> #84 -> #85 -> #90`). Resolving conflicts in favor of the combined integration state (`1ee540728` + `ace244028`) produced an empty diff (`git diff --stat ace244028..scratch/issue-95-integration` = `0` changes), confirming `ace244028` contains the full integrated tree of all ten PRs plus `MEASURE.md`.

Observed host validation results on `scratch/issue-95-integration`:

1. **Hybrid DTB & `dtbo_b[31]` overlay contract (`tools/venus_hybrid_dtb.py`, `tools/test_venus_hybrid_dtb.py`):**
   - `python3 -m unittest -v tools.test_venus_hybrid_dtb` (with stock `vendor_boot_b.img` and `dtbo_b.img` present, zero skipped checks): **`Ran 1 test in 16.967s` -> `OK`**.
   - Confirmed no duplicate phandles, all mainline `-ml` phandles `>= 0x700`, `dtbo_b[31]` pre-disabled nodes preserved post-`fdtoverlay` (`pmr735b@5`, `vadc@3100`, `temp-alarm@a00`, `gpio-regulator@0..3`, `qcom,dsi-display-primary`, `qcom,lpass@17300000`, `qcom,ssc@5c00000`, `qcom,mss@8a800000`, `qcom,ipa@1e00000`, `qcom,pmic_glink_legacy_stubs`), and ADSP PAS relocation invariants (`pil_adsp_region@86100000`, absent `qcom,pil-reloc-info`) intact.
2. **DTB & DT binding checks (`W=1 CHECK_DTBS=y`, `dt_binding_check`):**
   - `make -j8 ARCH=arm64 LLVM=1 qcom/sm8350-xiaomi-venus.dtb W=1 CHECK_DTBS=y`: exited `0`; `0` unexpected `dtc` warnings on `sm8350-xiaomi-venus.dts` (only the CI-allowlisted `/memory` `unit_address_vs_reg` baseline warning).
   - `make -j8 ARCH=arm64 LLVM=1 dt_binding_check DT_SCHEMA_FILES="media/i2c/ovti,ov13b10.yaml"` and `DT_SCHEMA_FILES="soc/qcom/qcom,pmic-glink.yaml"`: exited `0` (`CHKDT`, `LINT`, `STYLE`, `DTEX`, `DTC` clean).
3. **Full build & Android boot image v3 packaging (`./build-venus.sh --sync-defconfig --hybrid-dtb`):**
   - Exited `0` (full kernel `Image`, `Image.gz`, modules, `sm8350-xiaomi-venus.dtb`, `initramfs.cpio.lz4`, `vendor_ramdisk.cpio.lz4`, `boot.img`, `vendor_boot.img`):
     - `Image`: `21,254,152` B (`e932004f96212300b03d8fc3403807c9e97d34b5c36e6d200991a642d72763df`)
     - `Image.gz`: `9,133,328` B (`3d2cba183df6e728d025b65270088af71b8ad19a9bf6fd7f3ffd836d44e99b02`)
     - `sm8350-xiaomi-venus.dtb` (hybrid): `457,158` B (`e9d534d39465489e15a86b161e73f07cfa980fd0af68c96f06deac9565d362bb`), padded in-place `457,158 -> 476,052` B inside `vendor_boot.img`
     - `initramfs.cpio.lz4`: `1,937,303` B (`f82deaff63844cb42b47ec731dc5a2abffeda58e4b26eb1fb20a0307c35b9775`)
     - `boot.img`: `23,199,744` B (`4338a63acd4eb7ce5e6fcf8c2a5b5799c1abe6dce674a3cc0117e3c4fb19c120`)
     - `vendor_boot.img`: `100,663,296` B (`1164fe7bb3c272818c0cc5892b0159572b96389d4fdf8e167b48a688e03ffe56`)
   - `sha256sum -c SHA256SUMS`: `7/7` `OK`; stock `boot_b.img` / `vendor_boot_b.img` header parity check succeeded.
   - Standalone `fdtoverlay` check merging packaged `dist-venus/sm8350-xiaomi-venus.dtb` with stock `dtbo_b[31]`: exited `0` (`809,941` B).

---

## 5. Exact `git` / `gh` Command Sequence After On-Device Verification

Once `M2011K2G` is recovered and the subsystem under test is measured per [`MEASURE.md`](MEASURE.md), process each PR in the Section 2 order (`#87`, `#78`, `#79`, `#80`, `#81`, `#82`, `#83`, `#84`, `#85`, `#90`).

Because `main` already includes [`1ee540728`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/1ee540728), there are two cases per PR after on-device measurement succeeds:

### Case A — Subsystem Verified With New Fixups or `STATUS.md` / `status-details.md` Measurement Updates

Rebase the PR branch onto current `origin/main` (keeping `origin/main` for already-integrated pre-#92 hunks), commit the new on-device fixups/measurement updates (`git commit -s`), force-push with lease, verify CI, and merge:

```sh
# Example variables for each PR in order:
#   (87, issue-86-xiaomi-venus-adsp-reloc)
#   (78, issue-65-xiaomi-venus-fts-touch)
#   (79, issue-68-xiaomi-venus-wlan-bt)
#   (80, issue-69-xiaomi-venus-audio)
#   (81, issue-70-xiaomi-venus-sensors)
#   (82, issue-71-xiaomi-venus-cameras)
#   (83, issue-72-xiaomi-venus-modem)
#   (84, issue-73-xiaomi-venus-gnss)
#   (85, issue-74-xiaomi-venus-nfc)
#   (90, issue-63-xiaomi-venus-battery-charging)

PR=<number>
BRANCH=<branch>

git fetch origin --prune
git checkout "${BRANCH}"
git rebase origin/main
# If git pauses on a pre-#92 hunk already landed in 1ee540728:
#   git checkout --ours -- <conflicted-files> && git add -A && git rebase --continue
#   (or `git rebase --skip` if the commit becomes empty)

# Apply on-device fixups + measured STATUS.md / status-details.md updates, then:
git add -A
git commit -s -m "docs: xiaomi-venus: record #${ISSUE} hardware measurements"
git push --force-with-lease origin "${BRANCH}"

# Wait for GitHub Actions CI ("Build, DTB Check, and Packaging") to pass:
gh pr checks "${PR}" --repo omnipha/linux-qualcomm-sm8350 --watch

# Merge PR and delete remote branch:
gh pr merge "${PR}" --repo omnipha/linux-qualcomm-sm8350 --squash --delete-branch
```

### Case B — Subsystem Verified As-Is From `main` (`1ee540728`) With No Remaining Branch Delta

If on-device measurements pass directly on `main` and the measurement documentation update lands separately (or in a previous PR), close the superseded PR with a link to the verification comment and delete the stale branch:

```sh
PR=<number>
BRANCH=<branch>
ISSUE=<issue>
COMMENT_URL=<url-to-measurement-comment>

gh pr close "${PR}" --repo omnipha/linux-qualcomm-sm8350 \
  --comment "Verified on M2011K2G (#${ISSUE}: ${COMMENT_URL}); code already integrated on main via #92 (1ee540728)."
git push origin --delete "${BRANCH}"
```

### Full Ordered Queue (`#87 -> #78 -> #79 -> #80 -> #81 -> #82 -> #83 -> #84 -> #85 -> #90`)

```sh
# Exact PR / branch order to process sequentially after M2011K2G measurement:
for entry in \
  "87:86:issue-86-xiaomi-venus-adsp-reloc" \
  "78:65:issue-65-xiaomi-venus-fts-touch" \
  "79:68:issue-68-xiaomi-venus-wlan-bt" \
  "80:69:issue-69-xiaomi-venus-audio" \
  "81:70:issue-70-xiaomi-venus-sensors" \
  "82:71:issue-71-xiaomi-venus-cameras" \
  "83:72:issue-72-xiaomi-venus-modem" \
  "84:73:issue-73-xiaomi-venus-gnss" \
  "85:74:issue-74-xiaomi-venus-nfc" \
  "90:63:issue-63-xiaomi-venus-battery-charging"
do
  IFS=: read -r pr issue branch <<< "${entry}"
  echo "Next: PR #${pr} (issue #${issue}, branch ${branch})"
done
```

---

## 6. Section 5 Execution Progress (`2026-12-14`, Issue `#100`)

| Order | PR | Issue | State | Result / Gate |
|---|---|---|---|---|
| 1 | [#87](https://github.com/omnipha/linux-qualcomm-sm8350/pull/87) | [#86](https://github.com/omnipha/linux-qualcomm-sm8350/issues/86) | Merged (`282eb44f6`) | Issue `#86` closed (`adsp` PAS verified on `7.3.8-g1b13d737dcde`). |
| 2 | [#78](https://github.com/omnipha/linux-qualcomm-sm8350/pull/78) | [#65](https://github.com/omnipha/linux-qualcomm-sm8350/issues/65) | Merged (`820eca8c0`) | Issue `#65` closed (`stmfts_spi` + IRQ `174` + owner desktop confirmation; optional `evtest`). |
| 3 | [#79](https://github.com/omnipha/linux-qualcomm-sm8350/pull/79) | [#68](https://github.com/omnipha/linux-qualcomm-sm8350/issues/68) | Closed (Case B superseded by `#92` `1ee540728` + [#104](https://github.com/omnipha/linux-qualcomm-sm8350/pull/104) [`2ba9111c3`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/2ba9111c3)) | Issue `#68` closed (`7.3.8-ga4092b5a759b`, `ETHTOOL_GPERMADDR` `00:00:00:00:00:00`, `20-venus-wifi.conf`, `nmcli connection up` + DHCPv4/v6 + WLAN SSH `0` `failure 99`, `iperf3` TCP `98.2` Mbps DL / `47.9` Mbps UL `0` retr, BT scan OK; `issue-68-xiaomi-venus-wlan-bt` deleted). |
| 4 | [#80](https://github.com/omnipha/linux-qualcomm-sm8350/pull/80) | [#69](https://github.com/omnipha/linux-qualcomm-sm8350/issues/69) / [#96](https://github.com/omnipha/linux-qualcomm-sm8350/issues/96) | Merged (`b8a666641`) | Issues `#69`/`#96` closed (`Top 0x42`/`Bottom 0x40` CS35L41 isolation, `Mic1` `ADC1`/`ADC2` `1 kHz` loopback, `TX_MACRO` `088=0x01`/`0d0=0x0c`/`0d4=0x0c`, `Headphones` `hw:0,1` drain OK). |
| 5 | [#81](https://github.com/omnipha/linux-qualcomm-sm8350/pull/81) | [#70](https://github.com/omnipha/linux-qualcomm-sm8350/issues/70) | Merged (`337156cd2`) | Issue `#70` closed (SLPI, `aw8695-haptics`, `goodix_fp`, `ir-spi` verified). |
| 6 | [#82](https://github.com/omnipha/linux-qualcomm-sm8350/pull/82) | [#71](https://github.com/omnipha/linux-qualcomm-sm8350/issues/71) | Merged (`cdd33f6bc`) | Issue `#71` closed (`camcc`/`pm8008i`/`cci`/`camss`/`ov13b10` `pgAA` verified). |
| 7 | [#83](https://github.com/omnipha/linux-qualcomm-sm8350/pull/83) | [#72](https://github.com/omnipha/linux-qualcomm-sm8350/issues/72) | Open (`68ba21364`, `MERGEABLE`/`CLEAN`) | `STATUS.md` `🟡`; `BLOCKED-BY physical-SIM` on `#72` (`no-atr-received (3)` on both slots, `/dev/sim*` absent at `2026-12-15T15:34:02Z`). |
| 8 | [#84](https://github.com/omnipha/linux-qualcomm-sm8350/pull/84) | [#73](https://github.com/omnipha/linux-qualcomm-sm8350/issues/73) | Open (`27bd816c6`, `MERGEABLE`/`CLEAN`) | Reconciled onto `d78e474a8` (code already in `#92` `1ee540728`, `2026-12-14` `QMI_LOC` baseline in `status-details.md`); remaining `#73` 3D RF fix `BLOCKED-BY outdoor-sky-view` (`pos=90 sv=0 nmea=0` at `2026-12-15T15:42:08Z`). |
| 9 | [#85](https://github.com/omnipha/linux-qualcomm-sm8350/pull/85) | [#74](https://github.com/omnipha/linux-qualcomm-sm8350/issues/74) | Merged (`3381c6ea3`) | Issue `#74` closed (`nxp-nci_i2c 3-0028` `NETLINK_GENERIC` + IRQ `87` verified). |
| 10 | [#90](https://github.com/omnipha/linux-qualcomm-sm8350/pull/90) | [#63](https://github.com/omnipha/linux-qualcomm-sm8350/issues/63) | Merged (`d9ffa3ec1`) | Issue `#63` closed (`qcom-battmgr-*` + `18` `pmk8350` VADC channels verified). |

### 6.1 Final Pre-Merge Go/No-Go Table (`2026-12-15`, vs `origin/main` `d78e474a8`)

| PR | Branch / Head | State / CI | Verdict | Gate & Evidence |
|---|---|---|---|---|
| `#117` | `fix/venus-sensors-blobs-ssc` (`9821980ba`) | `OPEN` / `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW`** | `#101` gate satisfied (`libssc2` `0.4.4-0venus1`, `iio-sensor-proxy` `3.9-0venus1`, `hexagonrpcd`, `venus-ssc-probe`, `monitor-sensor` accel/ALS/compass, Turnip Vulkan ICD, `0` SLPI crashes on `7.3.8-ga4092b5a759b`; `#101` closed `15:21:58Z`, `comment 7739925614`). |
| `#114` | `docs/venus-merge-plan-update` (Section 6 refresh) | `OPEN` / `MERGEABLE` (`CLEAN`, CI green) | **`MERGEABLE-NOW`** | `#95` integration dry-run & conflict repair satisfied (`9/9` open PRs `MERGEABLE` vs `d78e474a8`, `21/21` unit tests + `./build-venus.sh --sync-defconfig --hybrid-dtb --no-modules` `7/7` `SHA256SUMS` `OK`). |
| `#113` | `fix/venus-gnss` (`23d8a8e30`) | `OPEN` / `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY outdoor-sky-view`** (blocking issue `#73`) | `QMI_LOC` (`0:95` `standalone`), `venus-gnss-probe`, `mmcli`, and `gnss-share` verified indoors, but `MEASURE.md` satellite RF / 3D NMEA fix remains unverified (`pos=90 sv=0 nmea=0` indoors at `15:42:08Z`; `#73` comment `7740617098` `15:43:47Z`). |
| `#112` | `docs/venus-usb-recovery-verified` (`6d719ee91`) | `OPEN` / `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW`** | `#97` `usb 3-2` (`1d6b:0104`, `a600000.usb configured`) + dual SSH (`WLAN` + `USB`) recovery verified (`7.3.8-ga4092b5a759b`; `#97` closed, comment `7727630159` `07:47:16Z`). |
| `#111` | `fix/venus-idle-blank` (`2a382185a`) | `OPEN` / `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW`** | `#108` post-reboot `300 s` idle blank (`idle-delay=300`, `idle-activation-enabled=true`, lock/sleep off, panel `dpms=On` on `7.3.8-ga4092b5a759b`; `#108` closed, comment `7726202143` `06:41:14Z`). |
| `#110` | `fix/venus-boot-success` (`283ecb2ab`) | `OPEN` / `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW`** | `#107` A/B `qbootctl` boot-success verified (`boot_b` `0x0027->0x005f`, `boot_a` untouched `0x00fa` across reboot on `7.3.8-ga4092b5a759b`; `#107` closed, comment `7726458201` `06:53:20Z`). |
| `#109` | `docs/venus-status-2026-12-14` (`a7d2d969f`) | `OPEN` / `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW`** | Reconciled onto `d78e474a8` (conflict resolved; `main` `STATUS.md` kept, historical `2026-12-14` PR `#104` `boot_id 4521011f` notes preserved in `status-details.md` — or optional Case B close). |
| `#84` | `issue-73-xiaomi-venus-gnss` (`27bd816c6`) | `OPEN` / `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY outdoor-sky-view`** (blocking issue `#73`) | Conflict resolved onto `d78e474a8` (`main` code/DTS/rootfs kept, `2026-12-14` `QMI_LOC` baseline `boot_id 70f6da84` preserved in `status-details.md`); 3D RF fix blocked indoors (`pos=90 sv=0 nmea=0` at `15:42:08Z`; `#73` `15:43:47Z`). |
| `#83` | `issue-72-xiaomi-venus-modem` (`68ba21364`) | `OPEN` / `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY physical-SIM`** (blocking issue `#72`) | `MPSS`/`IPA`/`rmnet_ipa0`/`QMI` stack verified, but physical SIM absent (`no-atr-received (3)` on `Slot [1]`/`[2]`, `mmcli` `sim-missing`, `/dev/sim*` absent at `15:34:02Z`; `#72` comment `7740323365` `15:34:16Z`). |
| `#79` | `issue-68-xiaomi-venus-wlan-bt` (`7aafca37f`) | `CLOSED` (`UNKNOWN`, `1/1 SUCCESS`) | Closed (superseded) | Closed `2026-12-15T09:56:13Z` per Case B as superseded by `#92` (`1ee540728`) + `#104` (`2ba9111c3`); WLAN/BT verified on `#68` (`comment 7730935511` `10:01:05Z`). |

---

## 7. Refreshed Pre-Merge Probe, Reconciled PRs & Merge Order vs `main` (`d78e474a8`, `2026-12-15`, Issue `#95`)

Following `#104` (`2ba9111c3`), `#116` (`d78e474a8`), the Case B closure of `#79` (`#68` closed), and `#117` (`#101` SLPI sensors verified), **`9`** open PRs remain against `origin/main` (`d78e474a8`, `7` of the original `10` subsystem PRs now closed/merged and `#83`/`#84` remaining from `#78`–`#87`/`#90`):

### 7.1 `git merge-tree --write-tree --name-only origin/main <head>` (`d78e474a8`) & Reconciliation

Mechanical conflicts against `d78e474a8` (`#110`, `#111`, `#112`, `#113` — `STATUS.md` and/or `status-details.md` only), `#83` (onto `d78e474a8` where `#92` already landed MPSS/IPA code), and both `#84` and `#109` (reconciled onto `d78e474a8` keeping `main` for landed code/`STATUS.md` and preserving the historical `2026-12-14` `status-details.md` baseline sections) are reconciled so **`9/9`** open PRs are `MERGEABLE`:

| PR | Branch | Pre/Post Head | Merge Base | Probe vs `d78e474a8` | Conflicting Files Found | Disposition / Decision & Reason |
|---|---|---|---|---|---|---|
| [#83](https://github.com/omnipha/linux-qualcomm-sm8350/pull/83) | `issue-72-xiaomi-venus-modem` | `30bd2e53e` -> **`68ba21364`** | `d78e474a8` | `Yes (8)` -> **`MERGEABLE`** | Was `8` pre-`#92` files | **Rebased onto `d78e474a8` (`CLEAN`); kept unmerged (`blocked-on-owner` physical SIM).** Kernel/DTS/rootfs MPSS/IPA/RMTFS code already landed on `main` via `#92` (`1ee540728`); `2026-12-15 15:34:02 UTC` re-check confirmed `#72` stays blocked (`no-atr-received (3)` on `Slot [1]`/`[2]`, `/dev/sim*` absent). Keep unmerged until owner inserts a SIM and SIM registration + data call are measured. |
| [#84](https://github.com/omnipha/linux-qualcomm-sm8350/pull/84) | `issue-73-xiaomi-venus-gnss` | `7ad12f41f` -> **`27bd816c6`** | `d78e474a8` | `Yes (8)` -> **`MERGEABLE`** | Was `8` pre-`#92` files | **Reconciled onto `d78e474a8` (`CLEAN`, `2/2` CI `SUCCESS`).** Landed MPSS/IPA/GNSS DTS & rootfs code kept from `main` (`#92` `1ee540728`); `status-details.md` preserves the `2026-12-14` `QMI_LOC` baseline (`boot_id 70f6da84...`). Remaining `#73` 3D RF fix is `blocked-on-owner` (`outdoor-sky-view-required`, re-verified `15:42:08 UTC`); merge cleanly or close via Case B after `#113`. |
| [#109](https://github.com/omnipha/linux-qualcomm-sm8350/pull/109) | `docs/venus-status-2026-12-14` | `4b4d1a980` -> **`a7d2d969f`** | `d78e474a8` | `Yes (2)` -> **`MERGEABLE`** | Was `STATUS.md`, `status-details.md` | **Reconciled onto `d78e474a8` (`CLEAN`).** `main` `STATUS.md` kept (`#104`/`#116`), while `status-details.md` preserves the `2026-12-14` PR `#104` first-boot notes (`boot_id 4521011f...`). Ready to merge cleanly (or close via Case B). |
| [#110](https://github.com/omnipha/linux-qualcomm-sm8350/pull/110) | `fix/venus-boot-success` | `95a2bfe4d` -> **`283ecb2ab`** | `d78e474a8` | `Yes (2)` -> **`MERGEABLE`** | Was `STATUS.md`, `status-details.md` | **Mechanical rebase completed (`CLEAN`).** Keeps `main` (`#104`/`#116`) + `#107` `qbootctl` A/B boot-success code and on-device proof. |
| [#111](https://github.com/omnipha/linux-qualcomm-sm8350/pull/111) | `fix/venus-idle-blank` | `79e28fcca` -> **`2a382185a`** | `d78e474a8` | `Yes (2)` -> **`MERGEABLE`** | Was `STATUS.md`, `status-details.md` | **Mechanical rebase completed (`CLEAN`).** Keeps `main` (`#104`/`#116`) + `#108` `300 s` display idle blank recipe and post-reboot proof. |
| [#112](https://github.com/omnipha/linux-qualcomm-sm8350/pull/112) | `docs/venus-usb-recovery-verified` | `b8deda876` -> **`6d719ee91`** | `d78e474a8` | `Yes (2)` -> **`MERGEABLE`** | Was `STATUS.md`, `status-details.md` | **Mechanical rebase completed (`CLEAN`).** Keeps `main` (`#104`/`#116`) + `#97` USB `3-2` recovery verification. |
| [#113](https://github.com/omnipha/linux-qualcomm-sm8350/pull/113) | `fix/venus-gnss` | `5ba5121aa` -> **`23d8a8e30`** | `d78e474a8` | `Yes (1)` -> **`MERGEABLE`** | Was `status-details.md` | **Mechanical rebase completed (`CLEAN`).** Keeps `#104`/`#116` + `#73` `venus-gnss-probe` / `gnss-share` / `ModemManager` ordering fixes. |
| [#114](https://github.com/omnipha/linux-qualcomm-sm8350/pull/114) | `docs/venus-merge-plan-update` | Rebased (`d78e474a8`+) | `d78e474a8` | `MERGEABLE` (`CLEAN`) | None | **Active (`#95`).** Updates `MERGE-PLAN.md`, `STATUS.md`, and `status-details.md` with reconciled pre-merge order. |
| [#117](https://github.com/omnipha/linux-qualcomm-sm8350/pull/117) | `fix/venus-sensors-blobs-ssc` | `12a9997cd` -> **`9821980ba`** | `d78e474a8` | `MERGEABLE` (`CLEAN`) | None | **Active (`#101` complete).** Adds `build-venus-ssc-debs.sh` (`libssc2` `0.4.4-0venus1` + `iio-sensor-proxy` `3.9-0venus1`), `81-venus-iio-sensor-proxy.rules`, `10-venus-ssc.conf`, `venus-ssc-probe`, and live `monitor-sensor` + `ssccli` verification (requires sequential rebase after `#110`–`#113` on `build-venus-rootfs.sh`, `venus-rootfs-sync`, `STATUS.md`, `status-details.md`). |

### 7.2 Dependency-Ordered Merge Sequence After `d78e474a8`

1. **`#114`** (`docs/venus-merge-plan-update`) — lands this refreshed pre-merge plan (doc-only; minimal `STATUS.md`/`status-details.md` merge notes).
2. **`#110`** (`fix/venus-boot-success`, `283ecb2ab`) — `#107` A/B `qbootctl` boot-success (`MERGEABLE` directly against `d78e474a8`; note `STATUS.md`/`status-details.md` after `#114`).
3. **`#111`** (`fix/venus-idle-blank`, `2a382185a`) — `#108` `300 s` display idle blank (preserve `#110` hunks in `STATUS.md` / `status-details.md`; `build-venus-rootfs.sh` and `venus-rootfs-sync` auto-merge cleanly).
4. **`#112`** (`docs/venus-usb-recovery-verified`, `6d719ee91`) — `#97` USB `3-2` recovery verification (`USB-RECOVERY.md` auto-merges cleanly; append in `STATUS.md` / `status-details.md`).
5. **`#113`** (`fix/venus-gnss`, `23d8a8e30`) — `#73` `QMI_LOC` + `gnss-share` + `venus-gnss-probe` (sequential rebase after `#110`/`#111` touches `build-venus-rootfs.sh`, `venus-rootfs-sync`, `STATUS.md`, `status-details.md` — keep `#110` `qbootctl`, `#111` `idle-delay=300`, and `#113` GNSS wiring together).
6. **`#84`** (`issue-73-xiaomi-venus-gnss`, `27bd816c6`) — auto-merges cleanly after `#113` (`2026-12-14` `QMI_LOC` baseline in `status-details.md`; wait for `#73` outdoor 3D fix alongside `#113`, or close via Case B).
7. **`#117`** (`fix/venus-sensors-blobs-ssc`, `9821980ba`) — `#101` SLPI `hexagonrpcd` + `libssc2` + `iio-sensor-proxy` `3.9-0venus1` + `venus-ssc-probe` (preserve `#110`/`#111`/`#113` entries in `build-venus-rootfs.sh`, `venus-rootfs-sync`, `STATUS.md`, `status-details.md`).
8. **`#109`** (`docs/venus-status-2026-12-14`, `a7d2d969f`) — auto-merges cleanly after `#117` (`2026-12-14` PR `#104` `boot_id 4521011f` notes in `status-details.md`, or optional Case B close).
9. **`#83`** (`issue-72-xiaomi-venus-modem`, `68ba21364`, `MERGEABLE` / `CLEAN`) — keep open until owner supplies a physical SIM to unblock `#72` registration/data call, then merge updated measurements (or Case A/B).

*(Note: when merging `#110` and `#112` sequentially in `status-details.md`, drop the single stray `<<<<<<< HEAD` line right above `## WCN6855 WLAN Association...` carried in those two branches.)*

### 7.3 Scratch Integration Build & Hybrid DTB Verification (`d78e474a8` + all `9` PRs `#114 -> #110 -> #111 -> #112 -> #113 -> #84 -> #117 -> #109 -> #83`)

Verified on a detached scratch merge off `d78e474a8` integrating all nine reconciled open PRs (`#114` -> `#110` -> `#111` -> `#112` -> `#113` -> `#84` -> `#117` -> `#109` -> `#83`; `#114`, `#84`, `#109` all auto-merged cleanly in sequence):

- **Combined unit tests (`python3 -m unittest -v tools.test_venus_hybrid_dtb tools.test_venus_boot_ok tools.test_venus_idle_blank tools.test_venus_gnss tools.test_venus_sensors tools.test_qcom_battmgr_callback tools.test_venus_wlan_prep`):** **`Ran 21 tests in 30.698s` -> `OK`** (stock `vendor_boot_b.img` + `dtbo_b.img` present, zero skips), plus `bash -n` clean on all `Documentation/xiaomi-venus/*.sh` / `venus-rootfs-sync` / `venus-remoteproc-init` / `venus-ufs-verify` scripts.
- **Full kernel + hybrid DTB build (`./build-venus.sh --sync-defconfig --hybrid-dtb --no-modules`):** exited `0`, `(cd out/dist-venus && sha256sum -c SHA256SUMS)` **`7/7 OK`**:
  - `Image`: `ac23a912c3ba857e6c097c4ae038034290d5275a573bec836062c9e89e99e676`
  - `Image.gz`: `6ccc7e1811e9bcd8a543852bf6754858d0061b62e2687fc708f2d113e1be1bf7`
  - `sm8350-xiaomi-venus.dtb` (hybrid): `457,158` B (`e9d534d39465489e15a86b161e73f07cfa980fd0af68c96f06deac9565d362bb`), padded `457,158 -> 476,052` B inside `vendor_boot.img`
  - `initramfs.cpio.lz4`: `f82deaff63844cb42b47ec731dc5a2abffeda58e4b26eb1fb20a0307c35b9775`
  - `boot.img`: `180bf6c9a5a49d4f16786f91a8fbc2da55276332396f01bf0b940fd85519970f`
  - `vendor_ramdisk.cpio.lz4`: `478fbd77dd1043d24382b5ccdcf8818224af4755f6eb98d8b7d4cca82b991496`
  - `vendor_boot.img`: `100,663,296` B (`1164fe7bb3c272818c0cc5892b0159572b96389d4fdf8e167b48a688e03ffe56`), stock header parity check succeeded.

---

## 8. Post-`#130` (`8ac16a979`) Full-Tree PR Audit, Conflict Repair & 21-PR Dry Run (`2026-12-16` / `2026-12-17`, Issue `#95`)

After PR `#130` landed on `origin/main` as [`8ac16a979c4e4c526d4d378419f35634c97bfc2d`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/8ac16a979c4e4c526d4d378419f35634c97bfc2d) (rewriting [`STATUS.md`](STATUS.md) into a granular checklist) and `12` follow-up feature/fix PRs (`#131`–`#142`, issues `#118`–`#129`) opened off `8ac16a979`, all **`21`** open `xiaomi-venus` PRs were audited against `origin/main` (`8ac16a979`) on `2026-12-16` and re-reconciled on `2026-12-17` against `origin/main` ([`8603b523e93c49f170f51ffbbc445d2ffa0a8d67`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/8603b523e93c49f170f51ffbbc445d2ffa0a8d67); scratch composition built at [`700eac349`](https://github.com/omnipha/linux-qualcomm-sm8350/commit/700eac349), with `700eac349..8603b523e` touching only `lemonadep` docs and `drm/msm/msm_atomic.c` + `drivers/pinctrl/*`, zero file overlap with any open `venus` PR).

### 8.1 Mechanical Conflict Repairs Against `origin/main` (`8ac16a979`, Verified `MERGEABLE` vs `8603b523e`)

Pre-`#130` PRs (`#110`, `#111`, `#112`, `#113`, `#114`, `#117`) conflicted exclusively on `Documentation/xiaomi-venus/STATUS.md` because `8ac16a979` replaced the prose `STATUS.md` layout (and already incorporated their verified status updates). Every conflicting branch was rebased onto `origin/main` (`8ac16a979`) keeping `origin/main`'s accepted `STATUS.md` untouched (plus dropping `#110`'s stray `<<<<<<< HEAD` line at `status-details.md:425` and `#112`'s unresolved conflict markers in old `STATUS.md`), verified with zero non-`STATUS.md` regressions (`git diff` parity check + per-branch unit tests + `bash -n`):

| PR | Branch | Pre -> Rebased / Current Head | `git merge-tree` vs `8603b523e` | Host Check / Notes | GitHub State (`2026-12-17`) |
|---|---|---|---|---|---|
| [#110](https://github.com/omnipha/linux-qualcomm-sm8350/pull/110) | `fix/venus-boot-success` | `283ecb2ab` -> **`cfdfd6829`** | `rc=0` (clean) | `tools.test_venus_boot_ok` `6/6 OK`, `bash -n` OK, `git diff --check` OK | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) |
| [#111](https://github.com/omnipha/linux-qualcomm-sm8350/pull/111) | `fix/venus-idle-blank` | `2a382185a` -> **`538e7bbf2`** | `rc=0` (clean) | `tools.test_venus_idle_blank` `3/3 OK`, `bash -n` OK, `git diff --check` OK | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) |
| [#112](https://github.com/omnipha/linux-qualcomm-sm8350/pull/112) | `docs/venus-usb-recovery-verified` | `6d719ee91` -> **`cbdbb1227`** | `rc=0` (clean) | `git diff --check` OK, `0` non-`STATUS` delta | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) |
| [#113](https://github.com/omnipha/linux-qualcomm-sm8350/pull/113) | `fix/venus-gnss` | `23d8a8e30` -> **`5b01c71c3`** | `rc=0` (clean) | `tools.test_venus_gnss` `3/3 OK`, `bash -n` OK, `git diff --check` OK | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) |
| [#114](https://github.com/omnipha/linux-qualcomm-sm8350/pull/114) | `docs/venus-merge-plan-update` | `d27215cad` -> **`6011d1a3d`** | `rc=0` (clean) | Refreshed directly on `main` (`2026-12-17`); Case B close candidate for owner | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) |
| [#117](https://github.com/omnipha/linux-qualcomm-sm8350/pull/117) | `fix/venus-sensors-blobs-ssc` | `9821980ba` -> **`23a8f1ca6`** | `rc=0` (clean) | `tools.test_venus_sensors` `3/3 OK`, `bash -n` OK (Note: `build-venus-ssc-debs.sh` intentionally embeds inline `.patch` context lines) | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) |

### 8.2 Complete `21`-PR Audit & Readiness Table vs `origin/main` (`8603b523e93c49f170f51ffbbc445d2ffa0a8d67`, `2026-12-17`)

State key: **Merged** = already landed on `main` (not in this table: `#87`, `#78`, `#80`, `#81`, `#82`, `#85`, `#90`, `#92`, `#94`, `#98`, `#104`, `#116`, `#130`; **Closed**: `#79` Case B). **Open** = all `21` PRs below (`#114` refreshed on `main`, awaiting owner Case B close or merge). **Host-built** = compiled/checked in CI (`2/2 SUCCESS`) and/or scratch tree. **Physically verified** = measured on `M2011K2G` (`mb015`).

| Wave / Order | PR | Issue | Branch | Head SHA | GitHub / CI | Disposition, Verification State & Gate |
|---|---|---|---|---|---|---|
| W1-1 | [#114](https://github.com/omnipha/linux-qualcomm-sm8350/pull/114) | [#95](https://github.com/omnipha/linux-qualcomm-sm8350/issues/95) | `docs/venus-merge-plan-update` | `6011d1a3d` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **Host-only (`#95`):** refreshed directly on `main` (`2026-12-17`); owner may close `#114` via Case B once `#95` closes. |
| W1-2 | [#110](https://github.com/omnipha/linux-qualcomm-sm8350/pull/110) | [#107](https://github.com/omnipha/linux-qualcomm-sm8350/issues/107) | `fix/venus-boot-success` | `cfdfd6829` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW` (Physically verified):** `#107` closed (`qbootctl` A/B boot-success verified on `7.3.8-ga4092b5a759b`). |
| W1-3 | [#111](https://github.com/omnipha/linux-qualcomm-sm8350/pull/111) | [#108](https://github.com/omnipha/linux-qualcomm-sm8350/issues/108) | `fix/venus-idle-blank` | `538e7bbf2` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW` (Physically verified):** `#108` closed (`300 s` idle blank verified on `7.3.8-ga4092b5a759b`). |
| W1-4 | [#112](https://github.com/omnipha/linux-qualcomm-sm8350/pull/112) | [#97](https://github.com/omnipha/linux-qualcomm-sm8350/issues/97) | `docs/venus-usb-recovery-verified` | `cbdbb1227` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW` (Physically verified):** `#97` closed (`usb 3-2` recovery + dual SSH verified). |
| W1-5 | [#117](https://github.com/omnipha/linux-qualcomm-sm8350/pull/117) | [#101](https://github.com/omnipha/linux-qualcomm-sm8350/issues/101) | `fix/venus-sensors-blobs-ssc` | `23a8f1ca6` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW` (Physically verified):** `#101` closed (SLPI `libssc2` + Vulkan + `monitor-sensor` verified). Sequential rebase needed after `#110` on `build-venus-rootfs.sh`. |
| W1-6 | [#109](https://github.com/omnipha/linux-qualcomm-sm8350/pull/109) | `#68`/`#104` | `docs/venus-status-2026-12-14` | `a7d2d969f` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`MERGEABLE-NOW` (Physically verified):** preserves `2026-12-14` PR `#104` `boot_id` notes (or Case B close). |
| W2-7 | [#113](https://github.com/omnipha/linux-qualcomm-sm8350/pull/113) | [#73](https://github.com/omnipha/linux-qualcomm-sm8350/issues/73) | `fix/venus-gnss` | `5b01c71c3` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY outdoor-sky-view`** (Host-built + indoor `QMI_LOC` verified; `#73` `sv=0 nmea=0` indoors). Rebase onto Wave 1 after W1 lands (`build-venus-rootfs.sh`, `venus-rootfs-sync`, `MEASURE.md`, `status-details.md`). |
| W2-8 | [#84](https://github.com/omnipha/linux-qualcomm-sm8350/pull/84) | [#73](https://github.com/omnipha/linux-qualcomm-sm8350/issues/73) | `issue-73-xiaomi-venus-gnss` | `00229bd51` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY outdoor-sky-view`** (`#73`). Baseline notes only; Case B close after `#113`. |
| W2-9 | [#83](https://github.com/omnipha/linux-qualcomm-sm8350/pull/83) | [#72](https://github.com/omnipha/linux-qualcomm-sm8350/issues/72) | `issue-72-xiaomi-venus-modem` | `5ef3ba694` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY physical-SIM`** (Host-built + base MPSS/IPA verified; `#72` `no-atr-received`; QMAP/diag verification staged). |
| W3-10 | [#131](https://github.com/omnipha/linux-qualcomm-sm8350/pull/131) | [#118](https://github.com/omnipha/linux-qualcomm-sm8350/issues/118) | `feat/venus-s5khmx-main-camera` | `d9ca5c3b6` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; physical `S5KHMX` capture test pending). |
| W3-11 | [#132](https://github.com/omnipha/linux-qualcomm-sm8350/pull/132) | [#119](https://github.com/omnipha/linux-qualcomm-sm8350/issues/119) | `feat/venus-s5k5e9-macro-camera` | `2b266b068` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; merge after `#131`). |
| W3-12 | [#133](https://github.com/omnipha/linux-qualcomm-sm8350/pull/133) | [#120](https://github.com/omnipha/linux-qualcomm-sm8350/issues/120) | `feat/venus-s5k3t2-front-camera` | `798aad658` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; shares `sm8350-xiaomi-venus.dts`, `venus_hybrid_dtb.py`, `omnipha_sm8350_defconfig`, `i2c/{Kconfig,Makefile}`, `test_venus_hybrid_dtb.py` with `#131`/`#132`). |
| W3-13 | [#134](https://github.com/omnipha/linux-qualcomm-sm8350/pull/134) | [#121](https://github.com/omnipha/linux-qualcomm-sm8350/issues/121) | `feat/venus-ov13b10-camera-pipeline` | `9c8320a7d` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; `venus-raw10-decode` + pipeline staged; sequential rootfs rebase after Wave 1/2). |
| W3-14 | [#135](https://github.com/omnipha/linux-qualcomm-sm8350/pull/135) | [#122](https://github.com/omnipha/linux-qualcomm-sm8350/issues/122) | `feat/venus-camera-flash-torch` | `8998c6a0f` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; `NEW_LEDS` + `venus_camera_flash.py`; merge after `#131`–`#134`). |
| W3-15 | [#136](https://github.com/omnipha/linux-qualcomm-sm8350/pull/136) | [#123](https://github.com/omnipha/linux-qualcomm-sm8350/issues/123) | `feat/venus-proximity-sensor` | `67e453ef8` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; **must follow `#117`** on `tools/venus_ssc_probe.c` `SNS_ATTR_ID_*` + `82-venus-iio-sensor-proxy-proximity.rules`). |
| W3-16 | [#137](https://github.com/omnipha/linux-qualcomm-sm8350/pull/137) | [#124](https://github.com/omnipha/linux-qualcomm-sm8350/issues/124) | `feat/venus-fingerprint-auth` | `e79bfec2e` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; `venus-fp-probe` + `fprintd` + TA staging). |
| W3-17 | [#138](https://github.com/omnipha/linux-qualcomm-sm8350/pull/138) | [#125](https://github.com/omnipha/linux-qualcomm-sm8350/issues/125) | `fix/venus-battmgr-temp-and-time` | `58b43c4a4` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; `qcom_battmgr.c` battery temp/time scaling + PMIC thermal/ADC tests). |
| W3-18 | [#139](https://github.com/omnipha/linux-qualcomm-sm8350/pull/139) | [#126](https://github.com/omnipha/linux-qualcomm-sm8350/issues/126) | `fix/venus-usb-gadget-disconnects` | `e3cc4baf8` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; `dwc3-qcom.c` role-switch fix; **must follow `#112`** on `USB-RECOVERY.md`). |
| W3-19 | [#140](https://github.com/omnipha/linux-qualcomm-sm8350/pull/140) | [#127](https://github.com/omnipha/linux-qualcomm-sm8350/issues/127) | `feat/venus-usb-superspeed-host` | `91436db4c` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; **must follow `#117`** on `MEASURE.md`; requires USB 3.x accessory). |
| W3-20 | [#141](https://github.com/omnipha/linux-qualcomm-sm8350/pull/141) | [#128](https://github.com/omnipha/linux-qualcomm-sm8350/issues/128) | `feat/venus-auto-rotate-brightness` | `a84977a1e` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; **must follow `#111` + `#117` + `#140`** on `00-venus-unlocked`, `MEASURE.md`, and sensor probe). |
| W3-21 | [#142](https://github.com/omnipha/linux-qualcomm-sm8350/pull/142) | [#129](https://github.com/omnipha/linux-qualcomm-sm8350/issues/129) | `feat/venus-bt-audio-playback` | `6cb0cb60e` | `MERGEABLE` (`CLEAN`, `2/2 SUCCESS`) | **`BLOCKED-BY on-device-verification`** (Host-built only; PipeWire/WirePlumber A2DP + `uinput` + live controller/`MediaEndpoint1` probe; overlaps rootfs scripts, `omnipha_sm8350_defconfig`, and `STATUS.md` line `73` Bluetooth `Open` cell). |

### 8.3 Shared-File Matrix & Exact `git` / `gh` Merge Execution Commands

Across all `21` open PRs (`8603b523e`), every branch probes `git merge-tree --write-tree origin/main <head>` cleanly (`rc=0`), and multi-PR file overlaps are confined to `15` shared paths (`Documentation/xiaomi-venus/STATUS.md` only overlaps non-conflictingly between `#114`'s line-`10` header link to `MERGE-PLAN.md` — now landed directly on `main` — and `#142`'s line-`73` Bluetooth `Open` cell, leaving `#142` as the only open PR changing a status row):

- `Documentation/xiaomi-venus/status-details.md`: all `21` PRs (`#83`, `#84`, `#109`–`#114`, `#117`, `#131`–`#142`)
- `Documentation/xiaomi-venus/STATUS.md`: `#114` (line `10` header link) + `#142` (line `73` Bluetooth `Open` cell; disjoint hunks auto-merge cleanly)
- `Documentation/xiaomi-venus/build-venus-rootfs.sh` & `Documentation/xiaomi-venus/venus-rootfs-sync`: `#110`, `#111`, `#113`, `#117`, `#134`, `#135`, `#136`, `#137`, `#140`, `#141`, `#142`
- `Documentation/xiaomi-venus/MEASURE.md`: `#113`, `#117`, `#140`, `#141`, `#142`
- `Documentation/xiaomi-venus/ROOTFS.md`: `#110`, `#111`, `#142`
- `Documentation/xiaomi-venus/USB-RECOVERY.md`: `#112`, `#139`
- `Documentation/xiaomi-venus/venus-remoteproc-init`: `#83`, `#113`, `#135`
- `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts` & `tools/venus_hybrid_dtb.py`: `#131`, `#132`, `#133`
- `tools/test_venus_hybrid_dtb.py`: `#131`, `#132`, `#133`, `#135`
- `arch/arm64/configs/omnipha_sm8350_defconfig`: `#83`, `#131`, `#132`, `#133`, `#135`, `#142`
- `drivers/media/i2c/{Kconfig,Makefile}`: `#131`, `#132`, `#133`
- `tools/venus_ssc_probe.c`: `#117`, `#136` (`#136` is a strict superset)

Because of those sequential overlaps, merge each wave strictly in order, rebasing onto `origin/main` whenever the preceding squash-merge shifts a shared file:

```sh
# Helper: rebase-if-conflicting + wait for CI + squash-merge
merge_venus_pr() {
  local pr="$1" branch="$2"
  git fetch origin --prune
  if [ "$(gh pr view "${pr}" --repo omnipha/linux-qualcomm-sm8350 --json mergeable -q .mergeable)" != "MERGEABLE" ]; then
    git checkout "${branch}"
    git rebase origin/main
    # Resolve additive overlaps carefully (see Section 8.4 loop/fi invariants).
    git push --force-with-lease origin "${branch}"
  fi
  gh pr checks "${pr}" --repo omnipha/linux-qualcomm-sm8350 --watch
  gh pr merge "${pr}" --repo omnipha/linux-qualcomm-sm8350 --squash --delete-branch
}

# Wave 1 (ready now — all 6 PRs are MERGEABLE/CLEAN, 2/2 SUCCESS):
for entry in \
  "114:docs/venus-merge-plan-update" \
  "110:fix/venus-boot-success" \
  "111:fix/venus-idle-blank" \
  "112:docs/venus-usb-recovery-verified" \
  "117:fix/venus-sensors-blobs-ssc" \
  "109:docs/venus-status-2026-12-14"
do
  IFS=: read -r pr branch <<< "${entry}"
  merge_venus_pr "${pr}" "${branch}"
done

# Wave 2 (after outdoor GNSS fix / SIM card measurement succeeds):
#   merge_venus_pr 113 fix/venus-gnss
#   gh pr close 84 --repo omnipha/linux-qualcomm-sm8350 --comment "Superseded by #113 on main (Case B)." --delete-branch
#   merge_venus_pr 83 issue-72-xiaomi-venus-modem

# Wave 3 (after physical USB-RECOVERY.md recovery and per-issue on-device verification):
for entry in \
  "131:feat/venus-s5khmx-main-camera" \
  "132:feat/venus-s5k5e9-macro-camera" \
  "133:feat/venus-s5k3t2-front-camera" \
  "134:feat/venus-ov13b10-camera-pipeline" \
  "135:feat/venus-camera-flash-torch" \
  "136:feat/venus-proximity-sensor" \
  "137:feat/venus-fingerprint-auth" \
  "138:fix/venus-battmgr-temp-and-time" \
  "139:fix/venus-usb-gadget-disconnects" \
  "140:feat/venus-usb-superspeed-host" \
  "141:feat/venus-auto-rotate-brightness" \
  "142:feat/venus-bt-audio-playback"
do
  IFS=: read -r pr branch <<< "${entry}"
  merge_venus_pr "${pr}" "${branch}"
done
```

### 8.4 Observed Scratch Integration Validation (`8ac16a979` + Wave 1 & Refreshed Full `21`-PR Composition)

Verified on detached scratch merges off `origin/main` (`8ac16a979`, isolated output tree `/tmp/pr95-out`, leaving `out/dist-venus/` untouched):

1. **Wave 1 integration (`8ac16a979` + `#110 -> #111 -> #112 -> #117 -> #109`):**
   - Combined `status-details.md` appended sections and the `3` `build-venus-rootfs.sh` package/contract overlaps (`#110` `qbootctl` + `#117` `libssc2`/`iio-sensor-proxy`).
   - `bash -n` on all `Documentation/xiaomi-venus/*.sh`, `venus-rootfs-sync`, `venus-remoteproc-init`, `venus-ufs-verify`: exited `0`.
   - `python3 -m unittest -v tools.test_venus_hybrid_dtb tools.test_venus_boot_ok tools.test_venus_idle_blank tools.test_venus_sensors tools.test_qcom_battmgr_callback tools.test_venus_wlan_prep`: **`Ran 18 tests in 25.729s` -> `OK`** (`0` skips).
2. **Refreshed full `21`-PR composition (`2026-12-16` heads off `origin/main` `8ac16a979`: Wave 1 `#114 -> #110 -> #111 -> #112 -> #117 -> #109` + Wave 2 `#113` `410323f8d` -> `#84 -> #83` `4d6001b4c` + Wave 3 `#131` `d9ca5c3b6` .. `#142` `eedde3100`):**
   - `#114`, `#109`, and `#84` auto-merged cleanly, and `#114`'s `STATUS.md` line-`10` header link (`[Merge plan](MERGE-PLAN.md)`) composed cleanly with `#142`'s line-`73` Bluetooth `Open` cell; resolved sequential additive overlaps (`status-details.md`, `build-venus-rootfs.sh`, `venus-rootfs-sync`, `MEASURE.md`, `USB-RECOVERY.md`, `#131`–`#133` on `sm8350-xiaomi-venus.dts` / `venus_hybrid_dtb.py` / `omnipha_sm8350_defconfig` / `drivers/media/i2c/{Kconfig,Makefile}` / `test_venus_hybrid_dtb.py`, and `#117`/`#136` taking `#136`'s superset in `tools/venus_ssc_probe.c`), yielding `60` changed files (`+12485/-155` lines) across the `20` merged subsystem PRs (`#83`, `#84`, `#109`–`#113`, `#117`, `#131`–`#142`).
   - Sequential rebase invariants verified on shared scripts and CSIPHY ports:
     - `Documentation/xiaomi-venus/build-venus-rootfs.sh`: preserve trailing `\` continuations and a single trailing `; do` on `for required in \` and `for bin in \` loops, and deduplicate `pkgs=()` / binary checks across `#110`, `#117`, `#113`, `#134`, `#135`, `#136`, `#137`, `#140`, `#141`, and `#142`.
     - `Documentation/xiaomi-venus/venus-rootfs-sync`: preserve closing `fi` boundaries after `#113`'s `venus-gnss-probe` install block before `#134`'s `venus-raw10-decode` block, around `#137`'s `venus-fp-probe` block, and keep `#141`'s `if [ -z "${ROOT}" ]; then dconf update ...` closed (`fi`) or merged cleanly with trailing `systemctl daemon-reload` (`#142`).
     - `arch/arm64/boot/dts/qcom/sm8350-xiaomi-venus.dts` and `tools/venus_hybrid_dtb.py` (`#132` -> `#133`): keep `port@4` (`csiphy4_ep` / `S5K5E9`) closed (`};` twice) before opening `port@5` (`csiphy5_ep` / `S5K3T2`) instead of interleaving both endpoints into a single `port` node, and drop the stale "port@2 and port@4 remain deferred" comment in `#133` once `#131`+`#132` land.
   - `git grep -nE '^(<<<<<<<|>>>>>>>|=======$)'` across all `60` changed files: `0` leftover conflict markers; `bash -n Documentation/xiaomi-venus/*.sh`, `sh -n Documentation/xiaomi-venus/{venus-rootfs-sync,venus-remoteproc-init,venus-ufs-verify,venus-wifi-init,venus-bt-init}`, and `python3 -m py_compile` (`venus-desktop-sensors-check`, `venus-usb-ss-check`, `venus-bt-audio-check`, `tools/venus-ov13b10-camera`, `tools/venus_camera_flash.py`, `tools/venus_proximity_audit.py`, `tools/venus_hybrid_dtb.py`, `tools/test_venus_*.py`): exited `0`.
   - `python3 -m unittest discover -s tools -p 'test_*.py' -v` on the `2026-12-16` scratch composition (`20` merged PRs): **`Ran 76 tests in 51.121s` -> `OK (skipped=1)`** (`75` passed including `tools.test_venus_hybrid_dtb` `test_real_stock_hybrid_dtb_and_dtbo_merge`; only `test_lemonadep_hybrid_dtb.test_real_stock_vendor_boot_size_and_phandles` skipped because `lemonadep` `vendor_boot_slot_b.img` is absent), plus `2` `tools.test_venus_merge_plan` tests on `#114` (`78` total tests across all `21` PRs).
   - `make -C /tmp/wt-pr95 O=/tmp/pr95-out ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- W=1` (`qcom/sm8350-xiaomi-venus.dtb`, `drivers/media/i2c/{s5khmx,s5k5e9,s5k3t2,ov13b10}.o`, `drivers/media/platform/qcom/camss/camss-csid-680.o`, `drivers/leds/flash/leds-qcom-flash.o`, `drivers/media/v4l2-core/v4l2-flash-led-class.o`, `drivers/input/misc/goodix_fp_spi.o`, `drivers/tee/qseecom/`, `drivers/power/supply/qcom_battmgr.o`, `drivers/usb/dwc3/dwc3-qcom.o`, `drivers/input/misc/uinput.o`, `drivers/hid/uhid.o`): exited `0`, zero warnings on any driver object (and prior full `./build-venus.sh --sync-defconfig --hybrid-dtb --no-modules` image check hashed `7/7 SHA256SUMS OK`, `out/dist-venus/` left untouched).
3. **Refreshed `2026-12-17` reconciliation & host-only composition (build host `mb005`, `origin/main` `700eac349` -> `8603b523e`):**
   - `21/21` open PRs (`#83` `5ef3ba694`, `#84` `00229bd51`, `#109` `a7d2d969f`, `#110` `cfdfd6829`, `#111` `538e7bbf2`, `#112` `cbdbb1227`, `#113` `5b01c71c3`, `#114` `6011d1a3d`, `#117` `23a8f1ca6`, `#131` `d9ca5c3b6`, `#132` `2b266b068`, `#133` `798aad658`, `#134` `9c8320a7d`, `#135` `8998c6a0f`, `#136` `67e453ef8`, `#137` `e79bfec2e`, `#138` `58b43c4a4`, `#139` `e3cc4baf8`, `#140` `91436db4c`, `#141` `a84977a1e`, `#142` `6cb0cb60e`) probe `MERGEABLE / CLEAN`, `git merge-tree --write-tree origin/main <head>` `rc=0` against `8603b523e`, and `2/2` CI `SUCCESS`.
   - Sequential detached composition (`/tmp/pr95-wt` off `700eac349`, `64` changed files, `+15564/-248`, `0` conflict markers; `700eac349..8603b523e` touched zero overlapping files; `#131`–`#133` camera phandles `0x7ae/0x7af`, `0x7f2..0x7f6`, `0x7fa/0x7fb` verified disjoint; `#139` `USB-RECOVERY.md` Section 5 renumbered to Section 6 after `#112`; `#141`/`#142` `MEASURE.md` headings renumbered `3.12`/`3.13`/`3.14` cleanly):
     - `bash -n`, `sh -n`, `python3 -m py_compile`: exited `0`.
     - `make -j2 ARCH=arm64 LLVM=1 W=1 CHECK_DTBS=y qcom/sm8350-xiaomi-venus.dtb`: exited `0` (only allowlisted `/memory` `unit_address_vs_reg` `dtc` warning).
     - `make -j2 ARCH=arm64 LLVM=1 dt_binding_check` (`samsung,s5khmx.yaml`, `samsung,s5k5e9.yaml`, `samsung,s5k3t2.yaml`): `CHKDT`, `STYLE`, `DTEX`, `DTC [C]` exited `0` (`yamllint` missing -> skipped).
     - `make -j2 ARCH=arm64 LLVM=1 W=1` built `Image`, `Image.gz`, and all `13` touched driver targets (`s5khmx.o`, `s5k5e9.o`, `s5k3t2.o`, `ov13b10.o`, `camss-csid-680.o`, `leds-qcom-flash.o`, `v4l2-flash-led-class.o`, `goodix_fp_spi.o`, `drivers/tee/qseecom/`, `qcom_battmgr.o`, `dwc3-qcom.o`, `uinput.o`, `uhid.o`) cleanly (`rc=0`).
   - **Host gates blocked on build host `mb005` (`PACKAGE_BLOCKED 95`):**
     - Missing stock `mb015` backups (`~/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts/{boot_b.img,vendor_boot_b.img,dtbo_b.img}`; `mb005` holds `mb003` only) skips `tools.test_venus_hybrid_dtb.test_real_stock_hybrid_dtb_and_dtbo_merge` and blocks `./build-venus.sh --sync-defconfig --hybrid-dtb` + `fdtoverlay` `dtbo_b[31]` verification against refreshed `#132`/`#133` heads.
     - Alpine/musl host lacks `dpkg-deb`, `apt-get`, `aarch64-linux-gnu-gcc`, and `yamllint` (`./build-venus.sh --skip-kernel --no-modules --hybrid-dtb` exits `1`: `ERROR: could not fetch or locate static aarch64 busybox`), and `python3 -m unittest discover -s tools -p 'test_*.py' -v` (`82/99` passed, `2` skipped) hits `12` BusyBox `realpath -m` errors in `venus-rootfs-sync`, `2` musl `<endian.h>`/`-Wsign-compare` errors compiling `tools/venus_ssc_probe.c`, and `1` uid `10000` vs `1000` `DBUS_SESSION_BUS_ADDRESS` mismatch in `test_venus_bt_audio_check.py`.
