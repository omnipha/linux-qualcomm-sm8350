# Xiaomi Mi 11 (`venus`) Stock Sensor Staging Checklist (Owner-Only, Outside Git)

`hexagonrpcd` (`0.3.2-2`, `-f /dev/fastrpc-sdsp -d sdsp -s -R /var/lib/venus/sensors/`) maps SLPI sensor FastRPC paths to `/var/lib/venus/sensors/` as follows:

| Stock Android Path on `M2011K2G` | Target in Local Staging Tree (`sensors-local/`) | Target on Rootfs |
|---|---|---|
| `/vendor/etc/sensors/sns_reg_config` (`vendor_a` inside `super`) | `sensors/sns_reg.conf` | `/var/lib/venus/sensors/sensors/sns_reg.conf` |
| `/vendor/etc/sensors/config/*` (`.json` sensor/bus/calibration configs) | `sensors/config/` | `/var/lib/venus/sensors/sensors/config/` |
| `/mnt/vendor/persist/sensors/registry/registry/*` (`persist` flattened one level) | `sensors/registry/` | `/var/lib/venus/sensors/sensors/registry/` |
| `/mnt/vendor/persist/sensors/registry/sns_reg_version` (`persist`) | `sensors/sns_reg_version` | `/var/lib/venus/sensors/sensors/sns_reg_version` |
| `/sys/devices/soc0/{soc_id,revision,hw_platform,platform_subtype*}` | `socinfo/` (optional; defaults staged by `build-venus-sensors.sh`) | `/var/lib/venus/sensors/socinfo/` |

## Owner Procedure (Before Next On-Device Sensor Run)

1. From stock Android (`adb` / TWRP read-only mount of `vendor_b` inside `super` and read-only `persist`) or the host's private stock backup (`~/phone-second-life-data/mb015/`), copy the files listed above into:
   - `Documentation/xiaomi-venus/sensors-local/sensors/sns_reg.conf` (renamed from `sns_reg_config`)
   - `Documentation/xiaomi-venus/sensors-local/sensors/config/`
   - `Documentation/xiaomi-venus/sensors-local/sensors/registry/`
   *(Everything under `sensors/` is gitignored; never commit stock files or `persist` calibration data.)*
2. Validate the staged layout on the host:
   ```sh
   ./Documentation/xiaomi-venus/build-venus-sensors.sh --check --strict
   ```
3. Stage into `out/venus-sensors/` (for SSH transfer to `/var/lib/venus/sensors/` on `mb015`) or rebuild the Debian rootfs (which invokes `build-venus-sensors.sh` automatically):
   ```sh
   ./Documentation/xiaomi-venus/build-venus-sensors.sh
   ```
4. On `mb015`, verify `hexagonrpcd` + QRTR `svc=400` sensor enumeration and streaming:
   ```sh
   sudo systemctl restart hexagonrpcd
   sudo systemctl status hexagonrpcd --no-pager
   /usr/local/bin/venus-ssc-probe --list
   /usr/local/bin/venus-ssc-probe --stream accel --rate 10 --count 5
   ```
