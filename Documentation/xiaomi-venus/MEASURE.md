# Flash & Measure Runbook — Xiaomi Mi 11 (`M2011K2G`, `venus`)

Single-pass physical recovery, flash, and hardware measurement runbook for `mb015` (`M2011K2G`, `venus`, `SM8350` / `lahaina`) against `main` commit `1ee540728` (combining all ten open subsystem PRs [#78](https://github.com/omnipha/linux-qualcomm-sm8350/pull/78)–[#87](https://github.com/omnipha/linux-qualcomm-sm8350/pull/87) and [#90](https://github.com/omnipha/linux-qualcomm-sm8350/pull/90) via [#92](https://github.com/omnipha/linux-qualcomm-sm8350/pull/92); tracking issue [#93](https://github.com/omnipha/linux-qualcomm-sm8350/issues/93)). If `mb015` is missing from the host USB bus (`lsusb` / `fastboot devices` empty), run the ordered host-side recovery procedure in [`USB-RECOVERY.md`](USB-RECOVERY.md) first.

> [!CAUTION]
> **Binding Hardware & Safety Boundaries**
> - **Never relock the bootloader.** Leave `verifiedbootstate=orange` unlocked (`fastboot getvar unlocked` = `yes`).
> - **Never write firmware or calibration partitions:** `xbl*`, `abl*`, `tz*`, `hyp*`, `aop*`, `devcfg*`, `keymaster*`, `cpucp*`, `imagefv*`, `qupfw*`, `shrm*`, `uefisecapp*`, `multiimgoem*`, `featenabler*`, `dsp*`, `modem*`, `bluetooth*`, `persist`, `persistbak`, `modemst1`, `modemst2`, `fsg`, `fsc`, `devinfo`, `secdata`, or equivalents. Leave slot `_a` completely untouched.
> - **Allowed to flash only:** `boot` (`boot_b`), `vendor_boot` (`vendor_boot_b`), `dtbo` (`dtbo_b`), `vbmeta` (`vbmeta_b`), and `userdata`.
> - **Before every flash:** return cleanly to fastboot (`18d1:d00d`). Perform **one device access at a time**.
> - **Privacy:** strip serial numbers, IMEIs, IMSIs, ICCIDs, MAC/IP addresses, Wi-Fi SSIDs/passwords, and exact home/lab GNSS coordinates before posting outputs to GitHub issues or [`status-details.md`](status-details.md).

---

## 1. Host Build (`main` `1ee540728`) & Pre-Flash Fastboot Check

Ensure `main` is checked out at `1ee540728` (or later):

```sh
git rev-parse --short HEAD
```

### 1.1 Build Boot Images (`./build-venus.sh --sync-defconfig --hybrid-dtb`)

1. **Default hybrid build (initramfs-only BusyBox + Dropbear shell):**

   ```sh
   ./build-venus.sh --sync-defconfig --hybrid-dtb
   ```

2. **Persistent Debian `userdata` rootfs boot build (recommended for this full 10-subsystem pass):**

   `DEFAULT_CMDLINE` in [`build-venus.sh`](../../build-venus.sh) omits `root=PARTLABEL=userdata`, which keeps the device in initramfs without `/lib/modules/$(uname -r)`, staged firmware (`/lib/firmware/qcom/sm8350/*`, `ath11k/*`, `qca/*`), or userspace tools (`alsaucm`, `qmicli`, `evtest`, `v4l2-ctl`, `media-ctl`). To boot directly into the persistent Debian 13 (`trixie`) rootfs on `userdata`, pass `--cmdline` per [`ROOTFS.md`](ROOTFS.md):

   ```sh
   CMDLINE="earlycon=tty0,115200n8 console=ttyMSM0,115200n8 console=tty0 loglevel=7 printk.time=1 clk_ignore_unused pd_ignore_unused nokaslr qcom_scm.download_mode=0 ramoops.ecc=16 panic_on_no_udc=1 panic=5 oops=panic venus_watchdog=600 root=PARTLABEL=userdata rootfstype=ext4 rw rootwait"
   ./build-venus.sh --sync-defconfig --hybrid-dtb --cmdline "${CMDLINE}"
   ```

3. **Optional full Debian rootfs rebuild (needed if flashing `userdata`):**

   Builds `out/rootfs-venus/venus-rootfs.simg` with matching `/lib/modules/<krel>`, updated [`venus-remoteproc-init`](venus-remoteproc-init), [`venus-rootfs-sync`](venus-rootfs-sync), UCM2 profiles, `modemmanager`, `gnss-share`, `mesa-vulkan-drivers`, `vulkan-tools`, `hexagonrpcd`, and `iio-sensor-proxy`:

   ```sh
   ./Documentation/xiaomi-venus/build-venus-rootfs.sh \
     --debs-dir ~/phone-second-life-data/mb011/build/omnipha-debs-v16 \
     --authorized-keys ~/.ssh/id_ed25519.pub
   ```

4. **Verify host artifact checksums before flashing:**

   ```sh
   (cd out/dist-venus && sha256sum -c SHA256SUMS)
   ```

### 1.2 Physical Recovery into Fastboot (`18d1:d00d`)

> [!NOTE]
> If `mb015` does not enumerate at all on `VMWARE006` (`lsusb`, `fastboot devices`, `adb devices`, and `journalctl -k` silent), follow the ordered host-side recovery steps in [`USB-RECOVERY.md`](USB-RECOVERY.md) (cable re-plug + Power hold, Volume Down + Power, cable/port swap + `xhci_hcd` reset, and cold host boot) before resuming here.

1. Power the phone off (or hold **Power** until shutdown), then hold **Volume Down + Power** until the Fastboot screen appears (`18d1:d00d` on `VMWARE006`).
2. Verify one single device in fastboot and confirm slot `_b` and unlocked state:

   ```sh
   lsusb -d 18d1:d00d
   fastboot devices
   fastboot getvar current-slot
   fastboot getvar unlocked
   ```

   Expected: `current-slot: b` and `unlocked: yes`.

---

## 2. Fastboot Flash Commands (Slot `_b` + Optional `userdata`)

Flash the images built from `main` `1ee540728` to slot `_b`:

```sh
fastboot flash boot_b out/dist-venus/boot.img
fastboot flash vendor_boot_b out/dist-venus/vendor_boot.img
```

Notes on `dtbo_b`, `vbmeta_b`, and optional `userdata`:

- **`vendor_boot_b` carries the hybrid DTB:** `--hybrid-dtb` already swaps `out/dist-venus/sm8350-xiaomi-venus.dtb` in-place as `dtb#0` inside `out/dist-venus/vendor_boot.img` so Xiaomi SM8350 ABL can apply `dtbo_b[31]` on top of it.
- **`dtbo_b` (`dtbo.img`):** [`build-venus.sh`](../../build-venus.sh) does **not** build a `dtbo.img`. **Never** flash raw `out/dist-venus/sm8350-xiaomi-venus.dtb` to `dtbo_b` — `dtbo_b` holds a 32-entry Android DTBO table (`0xD7B7AB1E`) expected by ABL. Keep stock `dtbo_b` untouched during normal boots; only flash `dtbo_b` when restoring the read-only stock backup or flashing a future packaged Android DTBO image:

  ```sh
  # Only if restoring stock dtbo_b (or flashing a packaged Android dtbo.img, NOT raw .dtb):
  fastboot flash dtbo_b ~/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts/dtbo_b.img
  ```

- **`vbmeta_b` (`vbmeta.img`):** [`build-venus.sh`](../../build-venus.sh) does **not** emit a `vbmeta.img`. With `verifiedbootstate=orange`, unlocked `M2011K2G` boots `boot_b` and `vendor_boot_b` with stock `vbmeta_b` untouched. Only flash `vbmeta_b` if AVB blocks boot or when explicitly disabling verity/verification against the stock image:

  ```sh
  # Only if AVB rejects boot (otherwise leave stock vbmeta_b untouched):
  fastboot flash --disable-verity --disable-verification vbmeta_b \
    ~/phone-second-life-data/mb015/backups/2026-12-13-twrp-readonly/parts/vbmeta_b.img
  ```

- **Optional `userdata` flash (full Debian rootfs refresh):** If refreshing the entire Debian `trixie` rootfs on `/dev/sda34` (wipes existing `userdata` ext4 contents):

  ```sh
  # Optional: full Debian rootfs refresh
  fastboot flash userdata out/rootfs-venus/venus-rootfs.simg
  ```

- **Boot into mainline Linux:**

  ```sh
  fastboot reboot
  ```

  Wait ~10–15 s for `1d6b:0104` (`rndis_host` + `cdc_acm`) to enumerate on the host (if ADSP starts on boot, [`venus-adsp-usb-recover.sh`](venus-adsp-usb-recover.sh) automatically rebinds `a600000.usb` after ~4 s, causing a brief ~5 s USB reconnect).

  > [!NOTE]
  > If you skipped flashing `userdata` and booted `1ee540728` onto an older Debian rootfs, install any newly staged userspace tools (`apt-get update && apt-get install -y --no-install-recommends mesa-vulkan-drivers vulkan-tools hexagonrpcd iio-sensor-proxy`) and sync `/lib/modules/$(uname -r)` and [`venus-rootfs-sync`](venus-rootfs-sync) over SSH before running the `=m` module, Vulkan, and sensor checks below:
  >
  > ```sh
  > # On host:
  > KREL="$(make -s O=out ARCH=arm64 LLVM=1 kernelrelease)"
  > rm -rf /tmp/vmod && mkdir -p /tmp/vmod
  > make O=out ARCH=arm64 LLVM=1 INSTALL_MOD_PATH=/tmp/vmod modules_install
  > rm -f "/tmp/vmod/lib/modules/${KREL}/build" "/tmp/vmod/lib/modules/${KREL}/source"
  > tar -C /tmp/vmod -czf /tmp/venus-modules.tar.gz "lib/modules/${KREL}"
  > scp -i ~/.ssh/id_ed25519 /tmp/venus-modules.tar.gz root@172.16.42.1:/tmp/
  > scp -i ~/.ssh/id_ed25519 -r Documentation/xiaomi-venus tools/sm8350-reboot-fastboot root@172.16.42.1:/tmp/venus-sync/
  > ```
  >
  > Then on device over SSH (`sudo`): extract `/tmp/venus-modules.tar.gz` into `/`, run `depmod -a`, run `/tmp/venus-sync/xiaomi-venus/venus-rootfs-sync --root / --src /tmp/venus-sync/xiaomi-venus`, and reboot (`systemctl reboot`).

---

## 3. Single-Pass Measurements over SSH (`172.16.42.1`)

### 3.0 Host USB Gadget & Baseline Boot Gate

On the host (`VMWARE006`):

```sh
lsusb -d 1d6b:0104
ping -c 2 172.16.42.1
ssh -i ~/.ssh/id_ed25519 root@172.16.42.1
```

Once connected over SSH (`172.16.42.1`), verify kernel release, boot health, and zero unexpected deferrals:

```sh
uname -a
cat /proc/cmdline
cat /proc/sys/kernel/tainted
ls -la /run/boot-ok /run/adsp-usb-recover.log
systemctl is-system-running
systemctl --failed
cat /sys/kernel/debug/devices_deferred
```

Expected: `uname -r` matches `7.3.8-g1ee540728*`, `tainted` = `0`, `/run/boot-ok` present, `systemctl is-system-running` = `running` (`0` failed units), and `devices_deferred` contains only `6046000.replicator` and `6b06000.replicator`.

---

### 3.1 `#86` (PR `#87`) — ADSP PAS Relocation Fix

Verify ADSP (`3000000.remoteproc-ml`) starts cleanly with zero `pil_reloc` / `arm-smmu` errors and USB gadget stays recovered:

```sh
uname -r
dmesg | grep -iE 'adsp|3000000|pil|reloc|qcom_q6v5_pas|arm-smmu|Unhandled context fault|Unable to handle'
for r in /sys/class/remoteproc/remoteproc*; do
  printf '%s: %s -> %s\n' "$r" "$(cat "$r/name")" "$(cat "$r/state")"
done
cat /run/adsp-usb-recover.log
cat /sys/class/udc/a600000.usb/state
```

Expected: `adsp` -> `running`, `a600000.usb/state` = `configured`, `0` panic/NULL-deref/`Unhandled context fault` lines.

---

### 3.2 `#63` (PR `#90`) — Battery, Fuel Gauge, Charger & PMK8350 VADC

Verify `qcom_battmgr` (`qcom-battmgr-bat`, `qcom-battmgr-usb`, `qcom-battmgr-wls`), VADC channels (`0x146`, `0x147`, `0x347`, `0x34a`, `0x34b`, `0x44b`, `vbat_sns`, `usb_in_v_div_16`), and `upower`:

```sh
uname -r
dmesg | grep -iE 'battmgr|pmic_glink|vadc|charger_pd'
ls -la /sys/class/power_supply/
for ps in /sys/class/power_supply/*; do
  echo "=== ${ps} ==="
  cat "${ps}/uevent"
done
for f in /sys/bus/iio/devices/iio:device0/in_*_input; do
  printf '%s = %s\n' "${f##*/}" "$(cat "$f" 2>&1)"
done
upower -d
journalctl -b 0 -u upower --no-pager
```

Optional wireless check: place `M2011K2G` on a Qi pad and re-read `/sys/class/power_supply/qcom-battmgr-wls/uevent` (`POWER_SUPPLY_ONLINE=1` / voltage/current; note proprietary `idt9412.bin` FW push gap).

---

### 3.3 `#65` (PR `#78`) — Touch (`stmfts_spi` FTS5 SPI)

Verify `stmfts_spi` on `a8c000.spi-ml` (`spi0.0`), sysfs metadata, and **physical finger touch** (`evtest` + IRQ increment):

```sh
uname -r
dmesg | grep -iE 'stmfts|a8c000\.spi|ftm5'
for a in chip_id fw_version cfg_version resolution; do
  printf '%s = %s\n' "$a" "$(cat "/sys/bus/spi/devices/spi0.0/${a}")"
done
grep -A9 'stmfts_spi' /proc/bus/input/devices
grep -E 'spi0\.0|a8c000' /proc/interrupts
```

Physical screen tap test (replace `event2` if `/proc/bus/input/devices` shows another `event*` number):

```sh
timeout 15 evtest /dev/input/event2
# Tap and drag on the touchscreen while evtest runs; verify ABS_MT_POSITION_X (0..1439),
# ABS_MT_POSITION_Y (0..3199), and BTN_TOUCH events, then re-check IRQ count:
grep -E 'spi0\.0|a8c000' /proc/interrupts
```

---

### 3.4 `#68` (PR `#79`) — WLAN & Bluetooth (`WCN6855` / `QCA6490`)

Verify `pcie0`, `ath11k_pci` (`wlp1s0`), `hci0`, and run the pending **WPA2/3 association + DHCP + SSH/throughput over WLAN** test (scrub SSID/PSK/MAC/IP before recording):

```sh
uname -r
dmesg | grep -iE 'pcie|ath11k|wcn6855|bluetooth|hci|ttyHS1|890000\.serial'
ip -br link show wlp1s0
cat /sys/kernel/debug/ath11k/pci-0000:01:00.0/soc_dp_stats
iw dev wlp1s0 scan | grep -c '^BSS '
hciconfig -a
printf '' | timeout 10 btmgmt --index 0 info
printf '' | timeout 12 btmgmt --timeout 8 --index 0 find | head -n 30
```

Interactive AP association & throughput check (keep USB gadget SSH connected simultaneously):

```sh
nmcli device wifi connect "<SSID>" password "<PSK>" ifname wlp1s0
iw dev wlp1s0 link
ip -4 addr show wlp1s0
ping -c 4 <GATEWAY_IP>
# From host: test SSH over WLAN (`ssh -i ~/.ssh/id_ed25519 user@<WLAN_IP> uname -r`)
# Throughput (install iperf3 if absent, or run TCP stream):
# iperf3 -c <HOST_WLAN_OR_LAN_IP> -t 10
```

---

### 3.5 `#69` (PR `#80`) — Audio (ADSP, Bolero/SoundWire, WCD9385, Dual CS35L41, `lpass-tx-macro`)

Verify cold-boot probe, `lpass-tx-macro` `SWR_MIC` register fix, UCM2, **low-volume speaker playback** (~10%), and **live microphone capture**:

```sh
uname -r
dmesg | grep -iE 'cs35l41|wcd938|lpass|bolero|swr|sm8250|q6afe|q6asm|apr'
ls -la /sys/bus/soundwire/devices/
cat /proc/asound/cards
aplay -l
arecord -l
ls -la /usr/share/alsa/ucm2/Qualcomm/sm8250/Xiaomi-Mi-11/
```

Install `alsa-ucm-conf` if missing (`apt-get update && apt-get install -y alsa-ucm-conf`) and verify UCM2 + safe low-volume playback + capture:

```sh
alsaucm -c hw:0 reset
alsaucm -c hw:0 set _verb HiFi set _enadev Speaker

# Confirm safe low speaker gain (~-20 dB) before playback:
amixer -c 0 sget 'Top Speaker Digital PCM'
amixer -c 0 sget 'Bottom Speaker Digital PCM'

# Short low-volume 1 kHz speaker test (listen physically to both top 0x42 and bottom 0x40 speakers):
speaker-test -D hw:0,0 -c 2 -t sine -f 1000 -l 1

# Internal microphone capture (Mic1: WCD9385 ADC1/AMIC1 + ADC2/AMIC3):
alsaucm -c hw:0 set _verb HiFi set _enadev Mic1
arecord -D hw:0,2 -f S16_LE -r 48000 -c 2 -d 2 /tmp/mic1.wav
python3 - <<'PY'
import array, math, wave
with wave.open("/tmp/mic1.wav", "rb") as w:
    buf = array.array("h", w.readframes(w.getnframes()))
ch0, ch1 = buf[0::2], buf[1::2]
for idx, ch in enumerate((ch0, ch1)):
    mean = sum(ch) / len(ch)
    rms = math.sqrt(sum((x - mean) ** 2 for x in ch) / len(ch))
    print(f"Mic1 ch{idx}: min={min(ch)} max={max(ch)} rms_ac={rms:.1f}")
PY

# WCD9385 SWR_MIC capture check (#69 lpass-tx-macro.c fix):
alsaucm -c hw:0 set _verb HiFi set _enadev Headset
arecord -D hw:0,2 -f S16_LE -r 48000 -c 2 -d 2 /tmp/swrmic.wav
# Inspect Bolero TX_MACRO registers 0x088 (SWR_CTRL) and 0x0d0/0x0d4 (SWR_AMIC0/1_CTL) while recording if debugfs regmap is present:
ls /sys/kernel/debug/regmap/*3220000* 2>/dev/null && cat /sys/kernel/debug/regmap/*3220000*/registers | grep -E '^(088|0c0|0c4|0c8|0cc|0d0|0d4):'
```

---

### 3.6 `#70` (PR `#81`) — Sensors, Fingerprint, Haptics & IR Blaster

Verify SLPI (`5c00000.remoteproc-ml`), FastRPC (`/dev/fastrpc-sdsp`), AW8697 haptics (`i2c6` `0x998000`, `0x5a`), Goodix GF3626 (`/dev/goodix_fp`), and `ir-spi` (`spi1` `0x984000`, `/dev/lirc*`):

```sh
uname -r
dmesg | grep -iE 'slpi|5c00000|fastrpc|aw8695|aw8697|998000|goodix|gf3626|ir-spi|ir_spi|984000'

# 1. SLPI & FastRPC:
for r in /sys/class/remoteproc/remoteproc*; do
  printf '%s: %s -> %s\n' "$r" "$(cat "$r/name")" "$(cat "$r/state")"
done
ls -la /dev/fastrpc-*
qrtr-lookup | grep -iE '400|sensor|ssc' || qrtr-lookup

# 2. AW8697 haptics (i2c6 @ 0x5a):
grep -A6 'aw8695-haptics' /proc/bus/input/devices
grep -E 'aw8695|998000|119' /proc/interrupts
# Trigger a short 200 ms FF_RUMBLE pulse (replace eventN with aw8695-haptics event device) and feel vibration:
python3 - <<'PY'
import fcntl, os, struct, time
dev = None
for line in open("/proc/bus/input/devices"):
    if "aw8695-haptics" in line:
        found = True
    elif locals().get("found") and line.startswith("H: Handlers="):
        for tok in line.split():
            if tok.startswith("event"):
                dev = f"/dev/input/{tok}"
                break
        break
assert dev, "aw8695-haptics input device not found"
fd = os.open(dev, os.O_RDWR)
# struct ff_effect (48 B on arm64: type=FF_RUMBLE 0x50, id=-1, replay={length=200, delay=0}, u.rumble={strong=0x8000, weak=0})
buf = bytearray(struct.pack("HhHHHHH2xHH", 0x50, -1, 0, 0, 0, 200, 0, 0x8000, 0).ljust(48, b"\x00"))
fcntl.ioctl(fd, 0x40304580, buf)  # EVIOCSFF
eff_id = struct.unpack_from("h", buf, 2)[0]
os.write(fd, struct.pack("qqHHi", 0, 0, 0x15, eff_id, 1))
time.sleep(0.25)
os.write(fd, struct.pack("qqHHi", 0, 0, 0x15, eff_id, 0))
fcntl.ioctl(fd, 0x40044581, eff_id)  # EVIOCRMFF
os.close(fd)
print("AW8697 FF_RUMBLE OK on", dev)
PY

# 3. Goodix fingerprint (goodix,gf3626):
ls -la /dev/goodix_fp /dev/tee* /dev/teepriv* 2>/dev/null
grep -A6 'uinput-goodix' /proc/bus/input/devices || true
grep -E 'goodix|38' /proc/interrupts

# 4. IR blaster (ir-spi on spi1 984000):
ls -la /sys/class/rc/ /dev/lirc* 2>/dev/null
cat /sys/class/rc/rc*/name 2>/dev/null
ir-ctl -d /dev/lirc0 --features
ir-ctl -d /dev/lirc0 -S nec:0x10ef00ff
```

# 5. SLPI HexagonRPC + sensor streaming over QRTR svc=400 (#101):
ls -la /dev/fastrpc-sdsp /var/lib/venus/sensors/sensors/
systemctl status hexagonrpcd --no-pager
journalctl -b 0 -u hexagonrpcd --no-pager -n 40
qrtr-lookup | grep -iE '400|sensor|ssc' || qrtr-lookup
/usr/local/bin/venus-ssc-probe --list
/usr/local/bin/venus-ssc-probe --stream accel --rate 10 --count 5
/usr/local/bin/venus-ssc-probe --stream ambient_light --rate 5 --count 5
systemctl status iio-sensor-proxy --no-pager || true
timeout 10 monitor-sensor || true
```

Note on sensor userspace (`#101`):
- `hexagonrpcd.service` is configured via `/etc/systemd/system/hexagonrpcd.service.d/override.conf` to run `/usr/bin/hexagonrpcd` with `hexagonrpcd_device=/dev/fastrpc-sdsp`, `hexagonrpcd_dsp=sdsp`, and `hexagonrpcd_fw_dir=/var/lib/venus/sensors/` after `venus-remoteproc.service`, guarded by `ExecCondition` until non-placeholder stock files exist at `/var/lib/venus/sensors/sensors/sns_reg.conf`. Use [`build-venus-sensors.sh`](build-venus-sensors.sh) and [`sensors-local/README.md`](sensors-local/README.md) on the host to stage stock `/vendor/etc/sensors/sns_reg_config`, `/vendor/etc/sensors/config/*`, and `/mnt/vendor/persist/sensors/registry/*` outside git before building or syncing the rootfs.
- Debian `trixie` `iio-sensor-proxy` (`3.7-3`) is compiled without `libssc` (`iio-sensor-proxy` in `trixie` only binds kernel IIO/hwmon/input drivers and restricts address families to `AF_UNIX AF_LOCAL AF_NETLINK`). [`tools/venus_ssc_probe.c`](../../tools/venus_ssc_probe.c) provides a self-contained static `arm64` binary staged at `/usr/local/bin/venus-ssc-probe` that speaks QMI+Protobuf (`SNS_CLIENT_API_V01`) directly to QRTR `svc=400` (`--list`, `--stream`, `--self-test`).

---

### 3.7 `#71` (PR `#82`) — Cameras (`CAMCC`, `PM8008`, Flash LED, `CCI0/1`, `CAMSS`, `OV13B10`)

Verify `camcc`, `pm8008i`/`pm8008j`, `leds-qcom-flash`, `cci0`/`cci1`, `camss`, `ov13b10@36` raw capture, and run `i2cdetect` for unverified sensors/VCMs/OIS/EEPROMs:

```sh
uname -r
dmesg | grep -iE 'camcc|pm8008|leds-qcom-flash|cci|camss|csiphy|ov13b10|ad00000|ac4f000|ac50000|ac6a000'
grep -E 'pm8008|camera_' /sys/class/regulator/regulator.*/name
ls -la /sys/class/leds/
ls -la /dev/media* /dev/video* /dev/v4l-subdev*
v4l2-ctl --list-devices
media-ctl -d /dev/media0 -p
```

Capture 5 raw frames from rear ultrawide `ov13b10` (`cci1_i2c1` `0x36` -> `msm_csiphy3` -> `msm_csid0` -> `msm_vfe0_rdi0` -> `/dev/video0`):

```sh
# Adjust exact entity names/bus index if media-ctl -p shows a different I2C/CSID/VFE index:
media-ctl -d /dev/media0 -r
media-ctl -d /dev/media0 -l '"ov13b10 7-0036":0->"msm_csiphy3":0[1],"msm_csiphy3":1->"msm_csid0":0[1],"msm_csid0":1->"msm_vfe0_rdi0":0[1]'
media-ctl -d /dev/media0 -V '"ov13b10 7-0036":0[fmt:SGRBG10_1X10/4208x3120 field:none]'
media-ctl -d /dev/media0 -V '"msm_csiphy3":0[fmt:SGRBG10_1X10/4208x3120 field:none]'
media-ctl -d /dev/media0 -V '"msm_csid0":0[fmt:SGRBG10_1X10/4208x3120 field:none]'
media-ctl -d /dev/media0 -V '"msm_vfe0_rdi0":0[fmt:SGRBG10_1X10/4208x3120 field:none]'
v4l2-ctl -d /dev/video0 --set-fmt-video=width=4208,height=3120,pixelformat=pgAA
v4l2-ctl -d /dev/video0 --stream-mmap=4 --stream-count=5 --stream-to=/tmp/ov13b10.raw
ls -lh /tmp/ov13b10.raw
dmesg | tail -n 30 | grep -iE 'camss|csiphy|csid|vfe|ov13b10|arm-smmu'

# Record CCI bus indices for follow-up sensor/EEPROM/VCM/OIS bring-up:
i2cdetect -l | grep -i cci
```

---

### 3.8 `#72` (PR `#83`) — Modem / WWAN (`MPSS`, `IPA`, `RMTFS`, `QRTR`/`QMI`)

Verify `modem` remoteproc, `ipa` (`rmnet_ipa0`), `rmtfs` (RAM-only `/run/rmtfs`), `tqftpserv`, and QMI DMS/NAS/UIM queries (strip IMEI/IMSI/ICCID before posting):

```sh
uname -r
dmesg | grep -iE 'mpss|4080000|ipa|1e40000|rmtfs|9f000000|qrtr'
for r in /sys/class/remoteproc/remoteproc*; do
  printf '%s: %s -> %s\n' "$r" "$(cat "$r/name")" "$(cat "$r/state")"
done
systemctl status rmtfs tqftpserv ModemManager --no-pager
ls -la /dev/qcom_rmtfs_mem* /run/rmtfs/
ip -br link show rmnet_ipa0
qrtr-lookup
qmicli -p -d qrtr://0 --dms-get-manufacturer --dms-get-model --dms-get-revision --dms-get-operating-mode
qmicli -p -d qrtr://0 --nas-get-serving-system
qmicli -p -d qrtr://0 --uim-get-card-status
mmcli -L
```

---

### 3.9 `#73` (PR `#84`) — GPS / GNSS (`QMI LOC` over `QRTR`)

Verify `QMI_LOC` (`svc=0x10`) over `QRTR`, `gnss-share`, and live NMEA / satellite telemetry (move near window/outdoors for 3D fix; scrub exact coordinates if sensitive):

```sh
uname -r
dmesg | grep -iE 'gnss|qrtr|mpss'
qrtr-lookup | grep -iE 'loc|0x00000010| 16 '
systemctl status gnss-share --no-pager || true
ls -la /dev/gnss* 2>/dev/null || true
qmicli -p -d qrtr://0 --loc-get-operation-mode
qmicli -p -d qrtr://0 --loc-get-engine-lock
timeout 15 qmicli -p -d qrtr://0 --loc-follow-nmea --loc-follow-gnss-sv-info --loc-follow-position-report
```

---

### 3.10 `#74` (PR `#85`) — NFC (NXP SN100-class `nxp-nci_i2c` on `i2c15`)

Verify `nxp-nci_i2c` on `884000.i2c-ml` (`0x28`), `/sys/class/nfc/nfc0`, NCI genetlink `DEV_UP` / `GET_DEVICE` / `DEV_DOWN`, and optional physical NFC tag detection:

```sh
uname -r
dmesg | grep -iE 'nxp-nci|nfc|884000'
ls -la /sys/class/nfc/ /sys/bus/i2c/devices/*-0028/
grep -E 'nxp-nci|884000|87' /proc/interrupts
```

Exercise `nfc0` via `NETLINK_GENERIC` (works even without `nfctool` installed) and re-check IRQ `87`:

```sh
python3 - <<'PY'
import os, socket, struct

NETLINK_GENERIC = 16
GENL_ID_CTRL = 16
CTRL_CMD_GETFAMILY = 3
CTRL_ATTR_FAMILY_ID = 1
CTRL_ATTR_FAMILY_NAME = 2
NFC_CMD_GET_DEVICE = 1
NFC_CMD_DEV_UP = 2
NFC_CMD_DEV_DOWN = 3
NFC_ATTR_DEVICE_INDEX = 1

def nla(t, val):
    pad = (4 - len(val) % 4) % 4
    return struct.pack("HH", 4 + len(val), t) + val + b"\x00" * pad

def nlmsg(mtype, flags, seq, payload):
    return struct.pack("IHHII", 16 + len(payload), mtype, flags, seq, os.getpid()) + payload

def parse_attrs(data):
    out, i = {}, 0
    while i + 4 <= len(data):
        alen, atype = struct.unpack_from("HH", data, i)
        if alen < 4:
            break
        out[atype] = data[i + 4:i + alen]
        i += (alen + 3) & ~3
    return out

def xact(s, mtype, cmd, attrs=b"", flags=5, seq=1):
    s.send(nlmsg(mtype, flags, seq, struct.pack("BBH", cmd, 1, 0) + attrs))
    resp = s.recv(4096)
    _, rtype, _, _, _ = struct.unpack_from("IHHII", resp, 0)
    if rtype == 2:
        err = struct.unpack_from("i", resp, 16)[0]
        if err != 0:
            raise OSError(-err, os.strerror(-err))
        return {}
    return parse_attrs(resp[20:])

s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_GENERIC)
s.bind((os.getpid(), 0))
fam = struct.unpack("H", xact(s, GENL_ID_CTRL, CTRL_CMD_GETFAMILY, nla(CTRL_ATTR_FAMILY_NAME, b"nfc\x00"))[CTRL_ATTR_FAMILY_ID])[0]
print("nfc genetlink family_id =", fam)
idx = nla(NFC_ATTR_DEVICE_INDEX, struct.pack("I", 0))
xact(s, fam, NFC_CMD_DEV_UP, idx, seq=2)
info = xact(s, fam, NFC_CMD_GET_DEVICE, idx, flags=5, seq=3)
print("NFC_CMD_GET_DEVICE attrs:", {k: v.hex() for k, v in info.items()})
xact(s, fam, NFC_CMD_DEV_DOWN, idx, seq=4)
print("NFC DEV_UP / GET_DEVICE / DEV_DOWN OK")
PY
grep -E 'nxp-nci|884000|87' /proc/interrupts
```

If `nfctool` is installed and a physical NFC tag is available, test tag polling with `nfctool -d nfc0 -p`.

---

### 3.11 `#66` / `#101` — Adreno 660 Vulkan (`freedreno` `FD660` / Turnip)

Verify the staged Freedreno Vulkan ICD (`mesa-vulkan-drivers`) and `vulkan-tools` (`vulkaninfo`, `vkcube`) on `3d00000.gpu` / `renderD128`:

```sh
ls -la /usr/share/vulkan/icd.d/freedreno_icd.json /usr/lib/aarch64-linux-gnu/libvulkan_freedreno.so
vulkaninfo --summary

# Scripted Vulkan device / extension / queue check (must report Adreno 660 / FD660, not llvmpipe):
vulkaninfo | grep -E 'apiVersion|driverVersion|driverID|driverName|driverInfo|deviceName|deviceType|VK_KHR_wayland_surface'

# Wayland Vulkan smoke test inside the live keel session (30 frames):
su - user -c 'XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 timeout 15 vkcube --wsi wayland --c 30'

# Confirm zero GPU hangs / SMMU context faults and check devfreq activity:
dmesg | tail -n 30 | grep -iE 'kgsl|adreno|gmu|3d00000|arm-smmu|Unhandled context fault'
cat /sys/class/devfreq/3d00000.gpu/trans_stat
```

---

### 3.12 `#128` — Automatic Screen Rotation & Auto-Brightness End-to-End (`deck` + `keel` + `iio-sensor-proxy`)

Verify that `iio-sensor-proxy` orientation and lux changes drive live `keel` `DSI-1` output transforms and `ae94000.dsi.0` backlight writes via `deck` and `systemd-logind`:

```sh
# 1. Confirm dconf defaults, SensorProxy D-Bus properties, ae94000.dsi.0 backlight sysfs, and Wayland transform:
python3 /usr/local/bin/venus-desktop-sensors-check
su - user -c 'gsettings get org.gnome.settings-daemon.plugins.power ambient-enabled'
su - user -c 'gsettings get org.gnome.settings-daemon.peripherals.touchscreen orientation-lock'
loginctl list-sessions --no-legend

# 2. Automatic rotation test: rotate phone 90 deg while sampling SensorProxy + wlr-randr DSI-1 Transform (note any ACCEL_MOUNT_MATRIX quirk if mirrored/rotated):
timeout 20 monitor-sensor &
for i in 1 2 3 4; do
  sleep 2
  XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 wlr-randr | grep -E '^(DSI-|  Transform)'
done

# 3. Automatic brightness test: vary light over top ALS sensor while sampling lux + /sys/class/backlight/ae94000.dsi.0/actual_brightness:
for i in 1 2 3 4 5; do
  lux="$(gdbus call --system --dest net.hadess.SensorProxy --object-path /net/hadess/SensorProxy \
    --method org.freedesktop.DBus.Properties.Get net.hadess.SensorProxy LightLevel 2>/dev/null || echo -)"
  bl="$(cat /sys/class/backlight/ae94000.dsi.0/actual_brightness 2>/dev/null || echo -)"
  printf 't=%ds lux=%s actual_brightness=%s\n' "$((i * 2))" "$lux" "$bl"
  sleep 2
done
```

Expected: `ambient-enabled=true`, `orientation-lock=false`, `wlr-randr` `DSI-1` `Transform:` transitions cleanly (`normal` <-> `90`/`270`) when rotating the device 90°, `/sys/class/backlight/ae94000.dsi.0/actual_brightness` follows ambient `LightLevel` (`lux`) changes smoothly, and `journalctl -u deck -b 0` shows zero `SetBrightness` or `login1` errors. If physical rotation maps to an inverted/swapped axis, add an `ACCEL_MOUNT_MATRIX` udev quirk rule for `fastrpc-sdsp` / `iio:device*`.

---

## 4. Return to Fastboot from SSH

1. **Standard clean fastboot return over SSH (`nvmem-reboot-mode`):**

   ```sh
   /usr/local/sbin/venus-reboot-fastboot
   ```

   (Runs `LINUX_REBOOT_CMD_RESTART2("bootloader")` via `/sbin/reboot-bootloader`, with `panic=2` + SysRq `c` fallback if needed.)

2. **Direct bootloader reboot binary (alternative):**

   ```sh
   /sbin/reboot-bootloader
   ```

3. **If ADSP startup dropped the USB-C gadget (`172.16.42.1` unreachable):**

   Recover the composite USB gadget from `/dev/ttyACM0` (host) or a local root shell using [`venus-adsp-usb-recover.sh`](venus-adsp-usb-recover.sh):

   ```sh
   /usr/local/sbin/venus-adsp-usb-recover.sh --now
   ```

   Then re-run `ssh` and `/usr/local/sbin/venus-reboot-fastboot`.

4. **Already in fastboot (reboot bootloader) or automatic/hardware fallbacks:**

   ```sh
   fastboot reboot bootloader
   ```

   - **Watchdog:** if `/run/boot-ok` is absent, `venus_watchdog=600` automatically returns to fastboot (`18d1:d00d`) after `600 s`.
   - **Hardware keys:** device off -> hold **Volume Down + Power**.
   - **Host USB drop (device absent from `lsusb`):** follow [`USB-RECOVERY.md`](USB-RECOVERY.md).

---

## 5. Recording Results

After the single pass completes, update [`STATUS.md`](STATUS.md), [`status-details.md`](status-details.md), and the respective GitHub issues (`#63`, `#65`, `#68`, `#69`, `#70`, `#71`, `#72`, `#73`, `#74`, `#86`) with the exact measured kernel version (`uname -r`), commit (`1ee540728`), date, and privacy-scrubbed logs.
