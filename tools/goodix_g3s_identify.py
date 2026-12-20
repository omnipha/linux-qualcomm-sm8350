#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read-only identification, HBM, and capture-command probe for Goodix G3S via QSEECOM.

Drives the OnePlus 9 Pro 5G (LE2123, SM8350) Goodix G_OPTICAL_G3S TrustZone TA
(``goodixfp``) through the ``qcom_qseecom_tee`` userspace ABI (``/dev/teepriv0``,
``/dev/tee0``) and ``goodix_fp_spi`` transport (``/dev/goodix_fp``):

  1. Power/init/IRQ/reset sensor via ``/dev/goodix_fp``.
  2. Load ``goodixfp`` TA via ``/dev/teepriv0`` and open client session on ``/dev/tee0``.
  3. Invoke ``sensor_wakeup`` (target=1002, cmd=9) FIRST to open TrustZone-owned
     SPI on G3S (calling ``pre_detect``/``detect`` before ``wakeup`` returns
     ``errno=1140`` / ``GF_ERROR_SPI_CLOSED``).
  4. Invoke ``sensor_pre_detect`` (0), ``sensor_detect`` (1 -> chip_type=0x9
     ``GF_CHIP_SZ_G3S``, 224x192), ``sensor_init`` (2), ``sensor_get_irq_type`` (5).
  5. Optionally pulse Samsung S6E3HC3 HBM via ``tools/s6e3hc3_hbm.py`` and
     invoke ``sensor_capture_img`` (3) + ``sensor_get_irq_type`` (5).
  6. Sleep sensor (8), unload TA cleanly, and disable IRQ/power.

Protocol header inside the MEMREF_INOUT payload buffer (28-byte G3S header):
  +0x00 u32 reset_flag
  +0x04 u32 target     (1000=fpcore, 1002=sensor, 1003=pt)
  +0x08 u32 cmd_id
  +0x0c u32 errno      (0=GF_SUCCESS)
  +0x1c ..  command-specific payload (e.g. detect: sensor_type, chip_type, width, height)
"""

from __future__ import annotations

import argparse
import ctypes
import fcntl
import glob
import math
import mmap
import os
import select
import socket
import struct
import sys
import time

# /dev/goodix_fp ioctl and netlink ABI (drivers/input/misc/goodix_fp_spi.c)
GF_IOC_INIT = 0x80016700
GF_IOC_RESET = 0x6702
GF_IOC_ENABLE_IRQ = 0x6703
GF_IOC_DISABLE_IRQ = 0x6704
GF_IOC_ENABLE_POWER = 0x6707
GF_IOC_DISABLE_POWER = 0x6708
GF_IOC_INPUT_KEY_EVENT = 0x40086709
GF_NETLINK_PROTO = 25
GF_KEY_CAMERA = 5

# /dev/tee* ioctl ABI (include/uapi/linux/tee.h)
TEE_IOC_SHM_ALLOC = 0xC010A401
TEE_IOC_OPEN_SESSION = 0x8010A402
TEE_IOC_INVOKE = 0x8010A403
TEE_IOC_CLOSE_SESSION = 0x8004A405

TEE_ATTR_VALUE_INPUT = 1
TEE_ATTR_MEMREF_INPUT = 5
TEE_ATTR_MEMREF_OUTPUT = 6
TEE_ATTR_MEMREF_INOUT = 7

# Oplus G_OPTICAL_G3S TA targets and command IDs
TARGET_FPCORE = 1000
TARGET_ALGO = 1001
TARGET_SENSOR = 1002
TARGET_PT = 1003

CMD_FPCORE_SET_ACTIVE_GROUP = 0
CMD_FPCORE_AUTHENTICATE = 1
CMD_FPCORE_PRE_ENROLL = 2
CMD_FPCORE_ENROLL = 3
CMD_FPCORE_POST_ENROLL = 4
CMD_FPCORE_ENUMERATE = 7
CMD_FPCORE_CANCEL = 8
CMD_FPCORE_GEN_CHALLENGE = 14

CMD_ALGO_INIT = 0
CMD_ALGO_ENROLL_IMG = 1
CMD_ALGO_AUTH_IMG = 2

CMD_SENSOR_PRE_DETECT = 0
CMD_SENSOR_DETECT = 1
CMD_SENSOR_INIT = 2
CMD_SENSOR_CAPTURE_IMG = 3
CMD_SENSOR_GET_IRQ_TYPE = 5
CMD_SENSOR_SLEEP = 8
CMD_SENSOR_WAKEUP = 9

CMD_PT_UNTRUSTED_MODE = 3
CMD_PT_CAPTURE_IMAGE = 12
CMD_PT_FACTORY_CAPTURE_IMAGE = 17

G3S_HDR_LEN = 28
G3S_IMG_WIDTH = 224
G3S_IMG_HEIGHT = 192
G3S_IMG_PIXELS = G3S_IMG_WIDTH * G3S_IMG_HEIGHT
PT_CAPTURE_PAY_LEN = 0x15070


def read_firmware_name() -> str:
    """Return firmware-name from sysfs or fall back to 'goodixfp'."""
    path = "/sys/devices/platform/fingerprint/firmware_name"
    try:
        with open(path, "r", encoding="utf-8") as fh:
            name = fh.read().strip()
            if name:
                return name
    except OSError:
        pass
    return "goodixfp"


def find_uinput_event_dev() -> str | None:
    """Find the /dev/input/eventN node backing 'uinput-goodix'."""
    for name_path in sorted(glob.glob("/sys/class/input/event*/device/name")):
        try:
            with open(name_path, "r", encoding="utf-8") as fh:
                if fh.read().strip() == "uinput-goodix":
                    ev = name_path.split("/")[4]
                    return f"/dev/input/{ev}"
        except OSError:
            continue
    return None


def tee_shm_alloc(fd: int, size: int):
    """Allocate and mmap a TEE shared-memory buffer."""
    buf = bytearray(struct.pack("<Qii", size, 0, 0))
    shm_fd = fcntl.ioctl(fd, TEE_IOC_SHM_ALLOC, buf)
    sz, _flags, shm_id = struct.unpack("<Qii", buf)
    mm = mmap.mmap(shm_fd, sz, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
    return shm_fd, shm_id, mm


def tee_open_session(fd: int, shm_id: int, app_name: bytes):
    """Open a QSEECOM loader (/dev/teepriv0) or client (/dev/tee0) session."""
    arg = bytearray(56 + 32)
    struct.pack_into("<16s16sIIIIII", arg, 0, b"\x00" * 16, b"\x00" * 16, 0, 0, 0, 0, 0, 1)
    struct.pack_into("<QQQQ", arg, 56, TEE_ATTR_MEMREF_INPUT, 0, len(app_name), shm_id)
    arg_buf = (ctypes.c_char * len(arg)).from_buffer(arg)
    buf_data = bytearray(struct.pack("<QQ", ctypes.addressof(arg_buf), len(arg)))
    fcntl.ioctl(fd, TEE_IOC_OPEN_SESSION, buf_data)
    _u1, _u2, _l, _cid, sess, ret, orig, _np = struct.unpack_from("<16s16sIIIIII", arg, 0)
    return sess, ret, orig


def tee_invoke_g3s(
    fd: int,
    sess: int,
    req_id: int,
    req_mm: mmap.mmap,
    rsp_id: int,
    rsp_mm: mmap.mmap,
    pay_id: int,
    pay_mm: mmap.mmap,
    target: int,
    cmd_id: int,
    pay_len: int,
    token: int = 1,
    prep=None,
):
    """Invoke a Goodix G_OPTICAL_G3S TA module command via QSEECOM."""
    req_len = 40
    rsp_len = 64
    req_mm[:req_len] = b"\x00" * req_len
    rsp_mm[:rsp_len] = b"\x00" * rsp_len
    pay_mm[:pay_len] = b"\x00" * pay_len

    struct.pack_into("<IIIQIIII", req_mm, 0, 0, pay_len, token, 0, 0, 0, 0, 0)
    struct.pack_into("<IIII", pay_mm, 0, 0, target, cmd_id, 0xDEADBEEF)
    if prep is not None:
        prep(pay_mm)

    arg = bytearray(24 + 4 * 32)
    struct.pack_into("<IIIIII", arg, 0, 0, sess, 0, 0, 0, 4)
    struct.pack_into("<QQQQ", arg, 24 + 0 * 32, TEE_ATTR_MEMREF_INPUT, 0, req_len, req_id)
    struct.pack_into("<QQQQ", arg, 24 + 1 * 32, TEE_ATTR_MEMREF_OUTPUT, 0, rsp_len, rsp_id)
    struct.pack_into("<QQQQ", arg, 24 + 2 * 32, TEE_ATTR_VALUE_INPUT, 0, 4, 0)
    struct.pack_into("<QQQQ", arg, 24 + 3 * 32, TEE_ATTR_MEMREF_INOUT, 0, pay_len, pay_id)

    arg_buf = (ctypes.c_char * len(arg)).from_buffer(arg)
    buf_data = bytearray(struct.pack("<QQ", ctypes.addressof(arg_buf), len(arg)))
    fcntl.ioctl(fd, TEE_IOC_INVOKE, buf_data)
    _fn, _s, _cid, ret, orig, _np = struct.unpack_from("<IIIIII", arg, 0)
    reset_flag, out_target, out_cmd, out_errno = struct.unpack_from("<IIII", pay_mm, 0)
    return ret, orig, reset_flag, out_target, out_cmd, out_errno


def _pt_capture_once(
    tee_fd: int,
    c_sess: int,
    req_id: int,
    req_mm: mmap.mmap,
    rsp_id: int,
    rsp_mm: mmap.mmap,
    pay_id: int,
    pay_mm: mmap.mmap,
    label: str,
    expotime: int = 50,
    gain: int = 1,
) -> int:
    """Capture a normal-world 16-bit empty-sensor raw frame via TARGET_PT cmd=17."""
    t0 = time.monotonic()
    ret, orig, rst, _ot, _oc, err = tee_invoke_g3s(
        tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm,
        TARGET_PT, CMD_PT_FACTORY_CAPTURE_IMAGE, PT_CAPTURE_PAY_LEN,
        prep=lambda m: struct.pack_into("<II", m, G3S_HDR_LEN, expotime, gain),
    )
    dt_ms = int(round((time.monotonic() - t0) * 1000))
    px = struct.unpack_from(f"<{G3S_IMG_PIXELS}H", pay_mm, G3S_HDR_LEN + 8)
    mean = sum(px) / len(px)
    stddev = math.sqrt(sum((x - mean) ** 2 for x in px) / len(px))
    print(
        f"pt_capture[{label}]: ret={ret:#x} orig={orig:#x} reset={rst} "
        f"errno={err} size={len(px) * 2} ({len(px)} px) min={min(px)} "
        f"max={max(px)} mean={mean:.2f} stddev={stddev:.2f} time_ms={dt_ms}"
    )
    return 0 if (ret == 0 and err == 0) else 1


def _run_pt_capture(
    tee_fd: int,
    c_sess: int,
    req_id: int,
    req_mm: mmap.mmap,
    rsp_id: int,
    rsp_mm: mmap.mmap,
    pay_id: int,
    pay_mm: mmap.mmap,
    hbm,
) -> int:
    """Measure empty-sensor PT cmd=17 image statistics at HBM=0 and HBM=1."""
    rc = _pt_capture_once(
        tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm, "hbm0"
    )

    def _cap_hbm1() -> int:
        time.sleep(0.05)
        print(hbm.snapshot().format("pt_hbm_active"))
        return _pt_capture_once(
            tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm, "hbm1"
        )

    rc |= hbm.pulse(callback=_cap_hbm1)
    print(hbm.snapshot().format("pt_hbm_restored"))
    return rc


def _run_reject_probe(
    tee_fd: int,
    c_sess: int,
    req_id: int,
    req_mm: mmap.mmap,
    rsp_id: int,
    rsp_mm: mmap.mmap,
    pay_id: int,
    pay_mm: mmap.mmap,
    hbm,
) -> int:
    """Verify non-interactive enroll/auth paths and empty-sensor rejection."""
    def invoke(target: int, cmd_id: int, pay_len: int, prep=None):
        return tee_invoke_g3s(
            tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm,
            target, cmd_id, pay_len, prep=prep,
        )

    rc = 0
    r_algo = invoke(
        TARGET_ALGO, CMD_ALGO_INIT, 0x1E4,
        prep=lambda m: struct.pack_into("<I", m, 36, 1),
    )
    print(f"szalgo_init: ret={r_algo[0]:#x} errno={r_algo[5]}")

    def _prep_grp(m: mmap.mmap) -> None:
        grp_path = b"/data/vendor/tzstorage/\x00"
        struct.pack_into("<I", m, G3S_HDR_LEN, 0)
        m[32 : 32 + len(grp_path)] = grp_path

    r_grp = invoke(TARGET_FPCORE, CMD_FPCORE_SET_ACTIVE_GROUP, 0x140, prep=_prep_grp)
    r_enum = invoke(TARGET_FPCORE, CMD_FPCORE_ENUMERATE, 0x90)
    r_pre = invoke(TARGET_FPCORE, CMD_FPCORE_PRE_ENROLL, 0x48)
    chal = struct.unpack_from("<Q", pay_mm, 32)[0]
    print(
        f"fpcore_group_enum_pre: grp={r_grp[5]} enum={r_enum[5]} "
        f"preEnroll={r_pre[5]} chal_nonzero={chal != 0}"
    )

    r_nohat = invoke(TARGET_FPCORE, CMD_FPCORE_ENROLL, 0x8C)
    print(f"fpcore_enroll_no_hat: ret={r_nohat[0]:#x} errno={r_nohat[5]}")

    untrusted_on = False
    try:
        r_untr = invoke(
            TARGET_PT, CMD_PT_UNTRUSTED_MODE, 0x20,
            prep=lambda m: struct.pack_into("<I", m, G3S_HDR_LEN, 1),
        )
        untrusted_on = r_untr[5] == 0
        r_enr = invoke(TARGET_FPCORE, CMD_FPCORE_ENROLL, 0x8C)
        print(f"fpcore_enroll_untrusted: mode_err={r_untr[5]} enroll_err={r_enr[5]}")

        def _enroll_empty() -> int:
            time.sleep(0.05)
            r_cap = invoke(
                TARGET_SENSOR, CMD_SENSOR_CAPTURE_IMG, 0x48,
                prep=lambda m: struct.pack_into("<II", m, G3S_HDR_LEN, 1, 1),
            )
            r_ei = invoke(TARGET_ALGO, CMD_ALGO_ENROLL_IMG, 0x4C)
            gid, fid, prog, tot = struct.unpack_from("<4I", pay_mm, G3S_HDR_LEN)
            print(
                f"enroll_empty[hbm1]: cap={r_cap[5]} algo_enroll_err={r_ei[5]} "
                f"gid={gid} fid_nonzero={fid != 0} progress={prog}/{tot}"
            )
            return 0 if (r_ei[5] != 0 and prog == 0) else 1

        rc |= hbm.pulse(callback=_enroll_empty)
        r_can = invoke(TARGET_FPCORE, CMD_FPCORE_CANCEL, 0x1C)
        r_post = invoke(TARGET_FPCORE, CMD_FPCORE_POST_ENROLL, 0x1C)
        print(f"fpcore_enroll_cleanup: cancel={r_can[5]} postEnroll={r_post[5]}")
    finally:
        if untrusted_on:
            invoke(
                TARGET_PT, CMD_PT_UNTRUSTED_MODE, 0x20,
                prep=lambda m: struct.pack_into("<I", m, G3S_HDR_LEN, 0),
            )

    def _auth_empty(label: str) -> int:
        r_a = invoke(TARGET_FPCORE, CMD_FPCORE_AUTHENTICATE, 0x48)
        r_c = invoke(
            TARGET_SENSOR, CMD_SENSOR_CAPTURE_IMG, 0x48,
            prep=lambda m: struct.pack_into("<II", m, G3S_HDR_LEN, 1, 1),
        )
        r_ai = invoke(TARGET_ALGO, CMD_ALGO_AUTH_IMG, 0xD8)
        fid = struct.unpack_from("<I", pay_mm, 28)[0]
        gid = struct.unpack_from("<I", pay_mm, 36)[0]
        score = struct.unpack_from("<I", pay_mm, 64)[0]
        q1, q2, q3 = struct.unpack_from("<III", pay_mm, 140)
        r_can = invoke(TARGET_FPCORE, CMD_FPCORE_CANCEL, 0x1C)
        matched = fid != 0 or score != 0
        print(
            f"reject_check[{label}]: auth={r_a[5]} cap={r_c[5]} "
            f"algo_auth={r_ai[5]} fid={fid} gid={gid} score={score} "
            f"qual=({q1},{q2},{q3}) cancel={r_can[5]} matched={matched}"
        )
        return 1 if matched else 0

    rc |= _auth_empty("hbm0")
    rc |= hbm.pulse(callback=lambda: (time.sleep(0.05), _auth_empty("hbm1"))[1])
    return rc


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Goodix G_OPTICAL_G3S QSEECOM TA probe for OnePlus 9 Pro (LE2123)"
    )
    parser.add_argument(
        "--hbm-capture",
        action="store_true",
        help="Also pulse S6E3HC3 HBM and invoke sensor_capture_img + sensor_get_irq_type",
    )
    parser.add_argument(
        "--pt-capture",
        action="store_true",
        help="Capture empty-sensor raw images via TARGET_PT cmd=17 at HBM=0 and HBM=1",
    )
    parser.add_argument(
        "--reject-probe",
        action="store_true",
        help="Probe non-interactive enroll/auth paths and verify empty-sensor rejection",
    )
    args = parser.parse_args()

    fw_name = read_firmware_name()
    app_bytes = fw_name.encode("ascii") + b"\x00"

    nl = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, GF_NETLINK_PROTO)
    nl.bind((os.getpid(), 0))
    nl.sendto(struct.pack("<IHHII", 16, 0, 0, 0, os.getpid()), (0, 0))

    fp_fd = os.open("/dev/goodix_fp", os.O_RDWR)
    priv_fd = tee_fd = -1
    p_sess = c_sess = 0
    fds_to_close: list[int] = []

    try:
        fcntl.ioctl(fp_fd, GF_IOC_ENABLE_POWER)
        proto_buf = bytearray(1)
        fcntl.ioctl(fp_fd, GF_IOC_INIT, proto_buf)
        fcntl.ioctl(fp_fd, GF_IOC_ENABLE_IRQ)
        fcntl.ioctl(fp_fd, GF_IOC_RESET)
        time.sleep(0.05)

        r, _, _ = select.select([nl], [], [], 0.5)
        nl_rx = nl.recv(256)[16:20].hex() if r else None
        print(f"GF_IOC_INIT proto={proto_buf[0]} NETLINK_RX={nl_rx}")

        priv_fd = os.open("/dev/teepriv0", os.O_RDWR)
        p_fd, p_id, p_mm = tee_shm_alloc(priv_fd, 4096)
        fds_to_close.append(p_fd)
        p_mm[: len(app_bytes)] = app_bytes
        p_sess, p_ret, p_orig = tee_open_session(priv_fd, p_id, app_bytes)
        print(f"TA LOAD '{fw_name}': sess={p_sess} ret={p_ret:#x} orig={p_orig:#x}")

        tee_fd = os.open("/dev/tee0", os.O_RDWR)
        c_fd, c_id, c_mm = tee_shm_alloc(tee_fd, 4096)
        fds_to_close.append(c_fd)
        c_mm[: len(app_bytes)] = app_bytes
        c_sess, c_ret, c_orig = tee_open_session(tee_fd, c_id, app_bytes)
        print(f"TA CLIENT_OPEN: sess={c_sess} ret={c_ret:#x} orig={c_orig:#x}")

        req_fd, req_id, req_mm = tee_shm_alloc(tee_fd, 4096)
        rsp_fd, rsp_id, rsp_mm = tee_shm_alloc(tee_fd, 4096)
        pay_fd, pay_id, pay_mm = tee_shm_alloc(tee_fd, 131072)
        fds_to_close.extend([req_fd, rsp_fd, pay_fd])

        cmds = [
            ("sensor_wakeup", TARGET_SENSOR, CMD_SENSOR_WAKEUP, 256),
            ("sensor_pre_detect", TARGET_SENSOR, CMD_SENSOR_PRE_DETECT, 256),
            ("sensor_detect", TARGET_SENSOR, CMD_SENSOR_DETECT, 1024),
            ("sensor_init", TARGET_SENSOR, CMD_SENSOR_INIT, 4096),
            ("sensor_get_irq_type", TARGET_SENSOR, CMD_SENSOR_GET_IRQ_TYPE, 256),
            ("fpcore_gen_challenge", TARGET_FPCORE, CMD_FPCORE_GEN_CHALLENGE, 256),
        ]
        for label, target, cmd_id, pay_len in cmds:
            ret, orig, rst, out_t, out_c, out_err = tee_invoke_g3s(
                tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm,
                target, cmd_id, pay_len,
            )
            print(f"{label}: ret={ret:#x} orig={orig:#x} reset={rst} target={out_t} cmd={out_c} errno={out_err}")
            if target == TARGET_SENSOR and cmd_id == CMD_SENSOR_DETECT and out_err == 0:
                s_type, c_type, width, height = struct.unpack_from("<4I", pay_mm, G3S_HDR_LEN)
                print(f"  detect: sensor_type={s_type} chip_type={c_type:#x} geom={width}x{height}")
            elif target == TARGET_SENSOR and cmd_id == CMD_SENSOR_INIT and out_err == 0:
                rev = struct.unpack_from("<H", pay_mm, 0x24)[0]
                otp_len = len(bytes(pay_mm[0x30:0x42]).rstrip(b"\x00"))
                print(f"  init: rev={rev:#06x} otp_id_bytes={otp_len} (redacted)")
            elif target == TARGET_SENSOR and cmd_id == CMD_SENSOR_GET_IRQ_TYPE and out_err == 0:
                irq_mask = struct.unpack_from("<I", pay_mm, G3S_HDR_LEN)[0]
                print(f"  irq_mask={irq_mask:#x}")

        probe_rc = 0
        if args.hbm_capture or args.pt_capture or args.reject_probe:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from s6e3hc3_hbm import HbmController

            hbm = HbmController()
            hbm.wake_display()

            if args.hbm_capture:
                print(hbm.snapshot().format("hbm_before"))

                def _do_cap() -> int:
                    time.sleep(0.05)
                    print(hbm.snapshot().format("hbm_active"))
                    r1, _, rst1, _, _, e1 = tee_invoke_g3s(
                        tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm,
                        TARGET_SENSOR, CMD_SENSOR_CAPTURE_IMG, 4096,
                        prep=lambda m: struct.pack_into("<II", m, G3S_HDR_LEN, 1, 1),
                    )
                    r, _, _ = select.select([nl], [], [], 0.35)
                    nl_cap = nl.recv(256)[16:20].hex() if r else None
                    r2, _, rst2, _, _, e2 = tee_invoke_g3s(
                        tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm,
                        TARGET_SENSOR, CMD_SENSOR_GET_IRQ_TYPE, 256,
                    )
                    irq_post = struct.unpack_from("<I", pay_mm, G3S_HDR_LEN)[0]
                    print(f"sensor_capture_img: ret={r1:#x} reset={rst1} errno={e1} nl={nl_cap}")
                    print(f"sensor_get_irq_post: ret={r2:#x} reset={rst2} errno={e2} irq_mask={irq_post:#x}")
                    return 0

                hbm.pulse(callback=_do_cap)
                print(hbm.snapshot().format("hbm_restored"))

            if args.pt_capture:
                probe_rc |= _run_pt_capture(
                    tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm, hbm
                )

            if args.reject_probe:
                probe_rc |= _run_reject_probe(
                    tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm, hbm
                )

        ret, orig, rst, out_t, out_c, out_err = tee_invoke_g3s(
            tee_fd, c_sess, req_id, req_mm, rsp_id, rsp_mm, pay_id, pay_mm,
            TARGET_SENSOR, CMD_SENSOR_SLEEP, 64,
        )
        print(f"sensor_sleep: ret={ret:#x} orig={orig:#x} reset={rst} target={out_t} cmd={out_c} errno={out_err}")

        ev_path = find_uinput_event_dev()
        if ev_path:
            ev_fd = os.open(ev_path, os.O_RDONLY | os.O_NONBLOCK)
            fcntl.ioctl(fp_fd, GF_IOC_INPUT_KEY_EVENT, struct.pack("<II", GF_KEY_CAMERA, 1))
            events = []
            r, _, _ = select.select([ev_fd], [], [], 0.2)
            while r:
                raw = os.read(ev_fd, 24)
                _sec, _usec, etype, ecode, eval_ = struct.unpack("<qqHHi", raw)
                events.append((etype, ecode, eval_))
                r, _, _ = select.select([ev_fd], [], [], 0.02)
            os.close(ev_fd)
            print(f"INPUT_EVENTS ({ev_path}): {events}")
        return probe_rc
    finally:
        if tee_fd >= 0 and c_sess:
            fcntl.ioctl(tee_fd, TEE_IOC_CLOSE_SESSION, struct.pack("<I", c_sess))
        if priv_fd >= 0 and p_sess:
            fcntl.ioctl(priv_fd, TEE_IOC_CLOSE_SESSION, struct.pack("<I", p_sess))
        try:
            fcntl.ioctl(fp_fd, GF_IOC_DISABLE_IRQ)
        except OSError:
            pass
        try:
            fcntl.ioctl(fp_fd, GF_IOC_DISABLE_POWER)
        except OSError:
            pass
        for fd in fds_to_close + [tee_fd, priv_fd, fp_fd]:
            if fd >= 0:
                os.close(fd)
        nl.close()


if __name__ == "__main__":
    raise SystemExit(main())
