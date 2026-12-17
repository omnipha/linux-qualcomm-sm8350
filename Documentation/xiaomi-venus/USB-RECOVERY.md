# Host-Side USB Recovery Runbook — Xiaomi Mi 11 (`M2011K2G`, `venus`)

Host-side diagnosis and ordered physical/host recovery procedure for `mb015` (`M2011K2G`, `venus`) on `VMWARE006` when the device disappears from the USB bus and fails to re-enumerate (`lsusb`, `fastboot devices`, `adb devices`, `ssh`, and `ping` all empty).

Tracking issue: [#97](https://github.com/omnipha/linux-qualcomm-sm8350/issues/97) · Flash & measure runbook: [`MEASURE.md`](MEASURE.md) · Merge plan: [`MERGE-PLAN.md`](MERGE-PLAN.md) · Status: [`STATUS.md`](STATUS.md) · Measurements: [`status-details.md`](status-details.md)

> [!CAUTION]
> **Binding Hardware & Safety Boundaries**
> - **Never relock the bootloader.** Leave `verifiedbootstate=orange` unlocked (`fastboot getvar unlocked` = `yes`).
> - **Never write firmware or calibration partitions:** `xbl*`, `abl*`, `tz*`, `hyp*`, `aop*`, `devcfg*`, `keymaster*`, `cpucp*`, `imagefv*`, `qupfw*`, `shrm*`, `uefisecapp*`, `multiimgoem*`, `featenabler*`, `dsp*`, `modem*`, `bluetooth*`, `persist`, `persistbak`, `modemst1`, `modemst2`, `fsg`, `fsc`, `devinfo`, `secdata`, or equivalents. Leave slot `_a` completely untouched.
> - **Allowed to flash only:** `boot` (`boot_b`), `vendor_boot` (`vendor_boot_b`), `dtbo` (`dtbo_b`), `vbmeta` (`vbmeta_b`), and `userdata`.
> - **Before every flash:** return cleanly to fastboot (`18d1:d00d`). Perform **one device access at a time**.
> - **Privacy:** strip serial numbers, IMEIs, IMSIs, ICCIDs, MAC/IP addresses, Wi-Fi SSIDs/passwords, and exact GNSS coordinates before posting outputs to GitHub issues or [`status-details.md`](status-details.md).

---

## 1. Host-Side Investigation (`VMWARE006`, `2026-12-14`)

### 1.1 Correlated `journalctl -k` Timeline (`02:17–08:38 CET`)

Prior to the drop, `mb015` had been rebooted during [`#69`](https://github.com/omnipha/linux-qualcomm-sm8350/issues/69) audio testing after installing an updated `snd-soc-lpass-tx-macro.ko` via `venus-kernel-update` (`systemctl reboot`, see [`status-details.md`](status-details.md)). Across earlier reboots on the same night (`01:46:57 -> 01:47:05`, `01:51:20 -> 01:51:28`, `02:06:31 -> 02:06:39`, `02:07:05 -> 02:07:10`), `mb015` always re-enumerated on `usb 3-2` within `4–8 s`.

| Time (`2026-12-14` CET) | Host Event / Journal Evidence (`vmware006`) | Interpretation |
|---|---|---|
| `02:07:10` | `usb 3-2: new high-speed USB device number 22 using xhci_hcd` -> `1d6b:0104` (`Xiaomi Mi 11 (SM8350)`, `rndis_host` `enx020000835002`, `cdc_acm` `/dev/ttyACM0`) | Normal mainline gadget link before final reboot |
| `02:17:57` | `usb 3-2: USB disconnect, device number 22`; `rndis_host 3-2:1.0 enx020000835002: unregister 'rndis_host' usb-0000:00:14.0-2`; `avahi-daemon` withdraws IPv4 addresses on `enx020000835002` | Device dropped off `usb 3-2` on reboot; **no** subsequent `new high-speed USB device`, `1d6b:0104`, or `18d1:d00d` connect event occurred |
| `02:18:44`, `02:19:15` | `sudo ip addr replace 172.16.42.2/24 dev enx020000835002` | Host interface absent because `usb 3-2` never returned |
| `02:33:23` | `echo 0000:00:14.0 > /sys/bus/pci/drivers/xhci_hcd/unbind; sleep 3; echo 0000:00:14.0 > /sys/bus/pci/drivers/xhci_hcd/bind` -> `usb4` & `usb3` removed (`3-6`, `3-10` disconnected) | Full host xHCI PCI unbind/bind triggered |
| `02:33:26–02:33:27` | `xhci_hcd 0000:00:14.0` registered `Bus 003` (`12` ports, `480M`) and `Bus 004` (`4` ports, `10000M`); `3-6` (`1bcf:28cc` webcam) and `3-10` (`8087:0026` Intel AX201 BT) re-enumerated | Host xHCI controller healthy; `usb3-port2` (`usb 3-2`) remained `not attached` |
| `03:46`, `08:05`, `08:25–08:38` | `lsusb`, `lsusb -t`, `fastboot devices`, `adb`, `dmesg -T`, sysfs port inspection | `usb3-port2` (`state: not attached`, `over_current_count: 0`) and `usb4-port2` (`5Gbps power Rx.Detect`) remain empty |

### 1.2 Physical Bus & Port Mapping on `VMWARE006`

Inspected on `vmware006` (`Dell Inc. Latitude 5420`, Linux `7.0.0-44-generic` x86_64):

- **USB host controller:** PCI `0000:00:14.0` (`Intel Corporation Tiger Lake-LP USB 3.2 Gen 2x1 xHCI Host Controller [8086:a0ed] (rev 20)`, driver `xhci_hcd`) provides:
  - `usb3` (`Bus 003`, `1d6b:0002`, High-Speed `480M`, `12` ports)
  - `usb4` (`Bus 004`, `1d6b:0003`, SuperSpeed `10000M`, `4` ports)
  - *(A separate Thunderbolt 4 USB controller `0000:00:0d.0` `[8086:9a13]` provides `usb1` `480M` / `usb2` `10000M`.)*
- **`usb 3-2` sysfs & ACPI mapping:**
  - Sysfs port path: `/sys/bus/usb/devices/usb3/3-0:1.0/usb3-port2`
  - Controller path: `usb-0000:00:14.0-2`
  - ACPI `firmware_node`: `\_SB_.PC00.XHCI.RHUB.HS02`
  - `connect_type`: `hotplug`
  - `location`: `0x80000002` (`physical_location`: `horizontal_position=left`, `vertical_position=center`, `dock=no`, `lid=no`)
  - `disable`: `0` · `state`: `not attached` · `over_current_count`: `0`
- **Sibling & Type-C observations:**
  - On `0000:00:14.0`, `usb3-port2` has no `peer` symlink on `usb4` (`usb4-port1`/`usb4-port2` pair with `usb3-port3`/`usb3-port4` at `0x80000003`/`0x80000004`, while `0000:00:0d.0`'s `usb2-port2` shares `location: 0x80000002`).
  - `/sys/class/typec/port1` (`\_SB_.UBTC.CR02`, left-side Type-C port) still reports `port1-partner` attached (`power_role: [source] sink`, `data_role: [host]`, `supports_usb_power_delivery: no`, `usb_communication_capable: 1`, `sink-capabilities/1:fixed_supply`: `5000mV`, `3000mA`), indicating the laptop's UCSI/EC Type-C controller sees a 5 V sink partner even while the USB 2.0 data lines (`usb 3-2`) are silent.

### 1.3 Per-Port Reset Feasibility on `VMWARE006`

| Mechanism | Target | Feasible When Device Absent? | Cycles Physical VBUS? | Finding on `vmware006` |
|---|---|---|---|---|
| `usbreset` (`/usr/bin/usbreset`, `usbutils 1:019-1`) | `/dev/bus/usb/BBB/DDD` | **No** | No | Issues `USBDEVFS_RESET` `ioctl` on an already-enumerated device node. With `mb015` absent, `/dev/bus/usb/003/` only contains `001` (root hub), `002` (`1bcf:28cc`), and `003` (`8087:0026`). |
| USB device driver `unbind`/`bind` | `/sys/bus/usb/drivers/usb/{unbind,bind}` | **No** | No | Requires an active `3-2` sysfs device node; cannot target an empty port. |
| Sysfs port `disable` | `/sys/bus/usb/devices/usb3/3-0:1.0/usb3-port2/disable` | **Yes** (root-writable) | **No** | In `drivers/usb/core/port.c` (`disable_store`), writing `1` then `0` clears/re-enables xHCI port state (`PORT_POWER` / `C_CONNECTION` / `C_ENABLE`), but cannot cut physical 5 V VBUS because the root hub lacks power-switching hardware. Useful only as a zero-disruption software port re-enable test. |
| `uhubctl` | Root hubs `3:1`, `4:1`, `2:1` | **No** | **No** | Not installed on `vmware006`, and **hardware-unsupported** on Intel Tiger Lake-LP xHCI root hubs: `lsusb -v -s 3:1` (and `4:1`, `2:1`) reports `wHubCharacteristic 0x000a` -> `No power switching (usb 1.0)` (`PortPwrCtrlMask 0xff`). True VBUS cycling from software requires an external USB hub with per-port power switching (PPPS). |
| xHCI PCI `unbind`/`bind` | `/sys/bus/pci/drivers/xhci_hcd/{unbind,bind}` (`0000:00:14.0`) | **Yes** (controller-wide) | **No** (controller reset only) | Resets all of `0000:00:14.0` (`usb3` + `usb4`, briefly disconnecting internal `3-6` webcam and `3-10` BT for ~4 s). Already executed at `02:33:23` without restoring `mb015`. Note: `0000:00:14.0` has no PCI `reset` (FLR) sysfs attribute (`remove`/`rescan` exist), and `xhci_hcd` rebind does not reset `USBC000:00` / laptop EC Type-C PD state. |

**Conclusion:** Because `xhci_hcd` on `0000:00:14.0` re-bound cleanly at `02:33:26` and re-enumerated internal peripherals while `usb 3-2` stayed silent, the recovery session must start at the device/cable/port level (softest physical steps first) and only escalate to a host xHCI reset or cold host boot if a live device still fails to enumerate.

---

## 2. Pre-Session Host Baseline Check

Before touching `mb015` or the cable, open two terminals on `VMWARE006` so every plug and button-hold transition is logged:

1. **Terminal 1 — live kernel USB watch:**

   ```sh
   journalctl -k -f
   ```

2. **Terminal 2 — baseline bus, fastboot/adb, and port state check:**

   ```sh
   lsusb
   lsusb -t
   fastboot devices
   adb devices
   cat /sys/bus/usb/devices/usb3/3-0:1.0/usb3-port2/state
   cat /sys/bus/usb/devices/usb3/3-0:1.0/usb3-port2/over_current_count
   cat /sys/class/typec/port1/port1-partner/uevent 2>/dev/null || echo "no port1-partner"
   ```

*(Optional remote check before physical touch: toggle `usb3-port2/disable` `1 -> 0` as shown in Step 3.2 to verify the xHCI port state cleanly re-arms without disrupting `3-6`/`3-10`.)*

---

## 3. Ordered Recovery Procedure (Softest First)

Execute steps in order and **stop as soon as `mb015` enumerates**. Record the step number, `lsusb`, `fastboot devices` / `adb devices`, and `journalctl -k` lines on [issue #97](https://github.com/omnipha/linux-qualcomm-sm8350/issues/97).

### Step 1 — Cable Re-Plug + Clean Power Hold (~10 s)

Start without forcing fastboot to determine whether the phone is hung, off, or booted without USB gadget init.

1. Unplug the USB-C cable from `mb015` and re-seat the host plug on `VMWARE006`. Wait ~5 s (check whether `typec/port1-partner` disappears while unplugged).
2. Re-plug the cable firmly into `mb015`.
3. Press and hold the **Power** button for **~10 s** (release once the screen lights up or vibrates; if the phone was hung in a stuck boot/kernel state, holding Power ~10–15 s forces a PMIC reset/restart). Wait `15–20 s` for USB enumeration.

**Expected evidence:**

- **Mainline Linux (`1d6b:0104`):** `journalctl -k` shows `usb 3-2: new high-speed USB device...`, `idVendor=1d6b, idProduct=0104`, `Product: Xiaomi Mi 11 (SM8350)`, `rndis_host` (`enx020000835002`) + `cdc_acm` (`/dev/ttyACM0`); `lsusb -d 1d6b:0104` is non-empty; `ping -c 2 172.16.42.1` and `ssh` succeed (or `venus_watchdog=600` returns to fastboot after `600 s`).
- **Fastboot (`18d1:d00d`):** `lsusb -d 18d1:d00d` and `fastboot devices` are non-empty.
- **Stock Android (`adb`):** `adb devices` shows the device (if stock OS booted).

**Stop conditions:**

- **Stop & hand off to [`MEASURE.md`](MEASURE.md):** `fastboot devices` lists `mb015`, or `1d6b:0104` SSH works (in which case return cleanly to fastboot with `/usr/local/sbin/venus-reboot-fastboot` before any flash).
- **Advance to Step 2:** No USB device appears within `20 s`, screen stays dark/charging-only, or `lsusb -d 05c6:` shows Qualcomm EDL (`05c6:9008`) or XBL RamDump (`05c6:900e`).

---

### Step 2 — Force Power-Off + Hardware Fastboot (**Volume Down + Power**)

1. Unplug the USB cable, press and hold **Power** for **12–15 s** until the device vibrates/powers fully off, then wait `3 s`.
2. Press and hold **Volume Down + Power** together until the Xiaomi **`FASTBOOT`** graphic appears on the display, then release the buttons.
3. Re-plug the USB cable into `VMWARE006`.
4. Check for fastboot, ADB, or Qualcomm EDL/RamDump:

   ```sh
   lsusb | grep -iE '18d1|1d6b:0104|2717|05c6'
   fastboot devices
   adb devices
   journalctl -k -n 25 --no-pager | grep -iE 'usb|18d1|1d6b|05c6'
   ```

   *(If `lsusb` shows `05c6:9008` EDL or `05c6:900e` XBL RamDump, unplug the cable and repeat the 15 s **Power** hold followed by **Volume Down + Power**.)*

5. Once `fastboot devices` lists `mb015`, verify slot and unlock state before doing anything else:

   ```sh
   fastboot getvar current-slot
   fastboot getvar unlocked
   ```

**Expected evidence:**

- `journalctl -k`: `usb 3-*: new high-speed USB device...`, `idVendor=18d1, idProduct=d00d`, `Product: Android`, `Manufacturer: Google`.
- `lsusb -d 18d1:d00d` prints one device; `fastboot devices` prints `<device-id> fastboot`; `current-slot: b`; `unlocked: yes`.

**Stop conditions:**

- **Stop & hand off to [`MEASURE.md`](MEASURE.md):** `fastboot devices` lists `mb015` with `current-slot: b` and `unlocked: yes`.
- **Advance to Step 3 (cable / host xHCI isolation):** The `FASTBOOT` logo **is** visible on `mb015`'s screen, yet `journalctl -k` and `lsusb` remain completely silent when plugging in the cable.
- **Stop for charging (device power fault check):** If `mb015` shows zero display, vibration, or backlight response on **Power** and **Volume Down + Power**, connect it to a known-good USB-C PD/QC wall charger for `15–30 minutes` to rule out a deeply discharged battery before retrying Step 2.

---

### Step 3 — Cable / Physical Port Swap & `VMWARE006` xHCI Reset (`0000:00:14.0`)

Run this step when `mb015` visibly powers on (e.g., `FASTBOOT` logo on screen) but `VMWARE006` sees no USB connect event.

1. **Swap USB-C cable and host port:**
   - Replace the cable with a known-good USB-C data cable (not charge-only).
   - Test a second physical port on `VMWARE006` (left-side USB-A `usb3-port3`/`usb3-port4` vs USB-C `typec/port0`/`port1`, watching `journalctl -k -f` after each plug).
2. **Soft per-port sysfs toggle on `usb3-port2` (zero disruption to `3-6`/`3-10`):**

   ```sh
   echo 1 | sudo tee /sys/bus/usb/devices/usb3/3-0:1.0/usb3-port2/disable
   sleep 2
   echo 0 | sudo tee /sys/bus/usb/devices/usb3/3-0:1.0/usb3-port2/disable
   ```

   Wait `5 s` and check `journalctl -k -n 15` and `lsusb`.
3. **Full `VMWARE006` xHCI controller rebind (`0000:00:14.0`):**

   > [!NOTE]
   > Unbinding `0000:00:14.0` disconnects the internal webcam (`3-6`, `1bcf:28cc`) and Intel AX201 Bluetooth (`3-10`, `8087:0026`) for ~4 s while `usb3` and `usb4` re-register.

   ```sh
   sudo sh -c 'echo 0000:00:14.0 > /sys/bus/pci/drivers/xhci_hcd/unbind && sleep 3 && echo 0000:00:14.0 > /sys/bus/pci/drivers/xhci_hcd/bind'
   ```

   If `unbind`/`bind` fails or leaves `usb3`/`usb4` absent, remove and rescan the PCI function (`0000:00:14.0` does not expose a PCI `reset` sysfs file):

   ```sh
   sudo sh -c 'echo 1 > /sys/devices/pci0000:00/0000:00:14.0/remove && sleep 2 && echo 1 > /sys/bus/pci/rescan'
   ```

4. Re-check `lsusb`, `fastboot devices`, `adb devices`, and `journalctl -k -n 30`.

**Expected evidence:**

- `journalctl -k` shows `xhci_hcd 0000:00:14.0: remove`, `new USB bus registered, assigned bus number 3` and `4`, `3-6` and `3-10` re-enumerating, and `usb 3-*` (or `usb 1-*`/`2-*` if moved to a Thunderbolt port) enumerating `18d1:d00d` / `1d6b:0104`.

**Stop conditions:**

- **Stop & hand off to [`MEASURE.md`](MEASURE.md):** `lsusb` and `fastboot devices` (or `adb devices` / `1d6b:0104`) detect `mb015`.
- **Advance to Step 4:** `mb015` displays `FASTBOOT`, two known-good cables and multiple ports fail, and `xhci_hcd` reset produces no USB connect line in `journalctl -k`.

---

### Step 4 — Cold Boot of `VMWARE006` (Full Host, EC & Type-C PD Reset)

On Dell Latitude 5420, the UCSI / Type-C port controllers (`USBC000:00`, `port0`/`port1`) and embedded controller (EC) retain power-delivery and CC state across Linux `xhci_hcd` driver rebinds and warm reboots. A full power-off with power removed clears EC and Type-C PD state.

1. Unplug `mb015` from `VMWARE006`.
2. Power off `VMWARE006` completely:

   ```sh
   sudo systemctl poweroff
   ```

3. Disconnect AC / USB-C power from `VMWARE006` and leave the host unpowered for `~30 s` so the EC and Type-C controllers drain completely.
4. Reconnect AC power (if needed), power `VMWARE006` on, and open `journalctl -k -f`.
5. Put `mb015` into `FASTBOOT` (**Volume Down + Power**) and plug it into `VMWARE006`.
6. Verify single-device detection:

   ```sh
   lsusb | grep -iE '18d1|1d6b:0104|2717|05c6'
   fastboot devices
   adb devices
   fastboot getvar current-slot
   fastboot getvar unlocked
   journalctl -k -b 0 -n 30 --no-pager | grep -iE 'usb|18d1|1d6b|typec'
   ```

**Expected evidence:**

- Fresh `journalctl -k -b 0` logs `usb 3-2: new high-speed USB device...` (or the tested port), `idVendor=18d1, idProduct=d00d` (`Product: Android`), and `fastboot devices` prints `<device-id> fastboot` with `current-slot: b` and `unlocked: yes`.

**Stop conditions:**

- **Success:** Post the recovery step and privacy-scrubbed `lsusb` / `fastboot devices` / `journalctl -k` evidence on [issue #97](https://github.com/omnipha/linux-qualcomm-sm8350/issues/97), close `#97` once `mb015` is confirmed back on the bus, and continue with [`MEASURE.md`](MEASURE.md).
- **Hardware-fault stop condition:** If `mb015` visibly enters `FASTBOOT` yet logs zero USB connect events after a cold host boot across two known-good data cables and multiple ports, do **not** attempt blind flashes — record the diagnosis on [issue #97](https://github.com/omnipha/linux-qualcomm-sm8350/issues/97) as a probable phone USB-C receptacle, cable-ID/CC, or PMIC USB data-line hardware fault.

---

## 4. Handoff After Recovery

Once `mb015` enumerates cleanly and [issue #97](https://github.com/omnipha/linux-qualcomm-sm8350/issues/97) is updated/closed:

1. Return to fastboot (`18d1:d00d`) if the device came up in mainline Linux (`/usr/local/sbin/venus-reboot-fastboot`) or stock Android (`adb reboot bootloader`).
2. Follow [`MEASURE.md`](MEASURE.md) for the single-pass flash and measurement of all ten open subsystem PRs (`#78`–`#87`, `#90`), then land PR updates per [`MERGE-PLAN.md`](MERGE-PLAN.md).

---

## 5. Persistent Host-Side RNDIS Subnet & Disconnect Classification (`#126`)

Host `journalctl -k` correlation across `2026-12-14` and `2026-12-15` separated three distinct behaviours on `VMWARE006`:

1. **Expected boot-time ADSP bounce (`6–7 s` disconnect -> `6 s` reconnect):**
   On every Debian boot (`2026-12-14 20:50`, `2026-12-15 07:39`, `07:51`, `09:25`), `initramfs` enumerates `1d6b:0104` (`devnum N`), `venus-remoteproc.service` starts ADSP (`charger_pd` runs PM8350B BC1.2/APSD), and [`venus-adsp-usb-recover.sh`](venus-adsp-usb-recover.sh) rebinds `a600000.usb` (`devnum N+1`) `6 s` later. Once re-bound, the USB 2.0 gadget link remained continuously enumerated without mid-session drops (`6 h 08 m`, `1 h 21 m`, `1 h 33 m`, `7 h 58 m` stretches).
2. **Host-side `172.16.42.2/24` loss after re-enumeration (`enx020000835002`):**
   On `vmware006`, `/etc/NetworkManager/conf.d/90-omnipha-usb-gadget.conf` sets `managed=0` on `enx*` while `/etc/udev/rules.d/80-c2s-rescue-net.rules` matches `1d6b:0104` + `rndis_host` and runs `ip addr replace 192.168.62.2/24` (visible in `[UFW BLOCK] ... SRC=192.168.62.2`). Every re-enumeration therefore wiped `172.16.42.2/24` on the host, causing `ssh root@172.16.42.1` timeouts (e.g. `2026-12-15 09:25:27–17:23:15`) even while `usb 3-2` was `configured`.
   To keep `172.16.42.2/24` persistent across re-enumerations and disable USB autosuspend (`usbcore.autosuspend=2` on host) for `1d6b:0104` (`serial=venus-*`), install the repo udev rule and helper on the host:

   ```sh
   sudo install -m 0755 Documentation/xiaomi-venus/venus-usb-host-addr /usr/local/sbin/venus-usb-host-addr
   sudo install -m 0644 Documentation/xiaomi-venus/95-venus-usb-gadget.rules /etc/udev/rules.d/95-venus-usb-gadget.rules
   sudo udevadm control --reload-rules
   sudo udevadm trigger -s usb -s net
   ```

3. **Non-recovering disconnects requiring physical recovery (`02:17:57`, `09:49:09`, `19:33:40`, `22:12:11`, `17:23:15`):**
   `02:17:57`, `09:49:09`, and `17:23:15` occurred across reboots/kernel updates; `19:33:40` coincided with pre-PR `#104` `qcom_battmgr` hangs and A/B slot retry exhaustion (`#68`); `22:12:11` dropped after `1 h 21 m` without a host reboot log (`#126` host fix in `drivers/usb/dwc3/dwc3-qcom.c` also prevents `UCSI` `USB_ROLE_NONE` transitions from clearing `QSCRATCH` `VBUS_VALID` while in `peripheral` default mode). After physical recovery, verify `dmesg | grep -E "dwc3|usb-role-switch|venus-adsp-usb-recover"` and repeated `systemctl reboot` re-enumeration stability.
