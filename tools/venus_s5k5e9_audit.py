#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side audit and planned capture-pipeline helper for S5K5E9 macro camera (#119)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import glob
import os
import re
import shutil
import subprocess
import sys

EXPECTED_REGULATORS = ("pm8008i_l5", "pm8008i_l2", "camera_macro_vana_ldo")
DEFAULT_MEDIA_DEV = "/dev/media0"
DEFAULT_SUBDEV_PREFIX = "s5k5e9"
DEFAULT_FMT = "SGRBG10_1X10/2592x1944"
SUPPORTED_MODES = {
    "2592x1944": "SGRBG10_1X10/2592x1944",
    "1296x972": "SGRBG10_1X10/1296x972",
    "640x480": "SGRBG10_1X10/640x480",
}


def expected_raw10_frame_bytes(width: int, height: int) -> int:
    """Return packed MIPI RAW10 (pgAA) byte count for width x height (5 bytes per 4 px)."""
    if width <= 0 or height <= 0 or (width * height) % 4 != 0:
        raise ValueError(f"invalid RAW10 dimensions: {width}x{height}")
    return (width * height * 10) // 8


@dataclass(frozen=True)
class AuditResult:
    regulators_found: dict[str, str]
    missing_regulators: list[str]
    i2c_adapters: list[str]
    sensor_entity: str | None
    csiphy4_entity: str | None
    csid_entity: str | None
    vfe_entity: str | None
    vfe_video_node: str | None
    vendor_modules: list[str]


def scan_regulators(sys_root: str = "/sys") -> tuple[dict[str, str], list[str]]:
    found: dict[str, str] = {}
    reg_dir = os.path.join(sys_root, "class", "regulator")
    if os.path.isdir(reg_dir):
        for entry in sorted(os.listdir(reg_dir)):
            name_path = os.path.join(reg_dir, entry, "name")
            if not os.path.isfile(name_path):
                continue
            try:
                with open(name_path, encoding="utf-8", errors="ignore") as f:
                    name = f.read().strip()
            except OSError:
                continue
            if name in EXPECTED_REGULATORS:
                found[name] = entry
    missing = [r for r in EXPECTED_REGULATORS if r not in found]
    return found, missing


def scan_i2c_adapters(sys_root: str = "/sys") -> list[str]:
    adapters: list[str] = []
    i2c_dir = os.path.join(sys_root, "class", "i2c-adapter")
    if os.path.isdir(i2c_dir):
        for entry in sorted(os.listdir(i2c_dir)):
            name_path = os.path.join(i2c_dir, entry, "name")
            if not os.path.isfile(name_path):
                continue
            try:
                with open(name_path, encoding="utf-8", errors="ignore") as f:
                    name = f.read().strip()
            except OSError:
                continue
            if "CCI" in name or "cci" in name:
                adapters.append(f"{entry}:{name}")
    return adapters


def find_vendor_sensormodules(search_roots: tuple[str, ...] = ("/vendor/lib64/camera", "/vendor/lib/camera")) -> list[str]:
    hits: list[str] = []
    for root in search_roots:
        if not os.path.isdir(root):
            continue
        for p in sorted(glob.glob(os.path.join(root, "*s5k5e9*"))):
            hits.append(p)
    return hits


def parse_media_topology(text: str, sensor_prefix: str = DEFAULT_SUBDEV_PREFIX) -> tuple[str | None, str | None, str | None, str | None, str | None]:
    sensor = csiphy4 = csid = vfe = video_node = None
    entities = re.split(r"(?=^- entity \d+:)", text, flags=re.M)
    busy_entities: set[str] = set()
    for blk in entities:
        m = re.match(r"^- entity \d+:\s+([^\n(]+?)\s+\(", blk)
        if not m:
            continue
        name = m.group(1).strip()
        if "[ENABLED]" in blk:
            busy_entities.add(name)
        for tgt in re.findall(r'->\s*"([^"]+)":\d+\s*\[[^\]]*ENABLED', blk):
            busy_entities.add(tgt)

    csid_candidates: list[str] = []
    vfe_candidates: list[tuple[str, str | None]] = []
    for blk in entities:
        m = re.match(r"^- entity \d+:\s+([^\n(]+?)\s+\(", blk)
        if not m:
            continue
        name = m.group(1).strip()
        if sensor_prefix in name and sensor is None:
            sensor = name
        elif name == "msm_csiphy4":
            csiphy4 = name
        elif name.startswith("msm_csid") and name != "msm_csid0":
            csid_candidates.append(name)
        elif re.match(r"^msm_vfe\d+_rdi0$", name) and name != "msm_vfe0_rdi0":
            dn = re.search(r"device node name\s+(/dev/video\d+)", blk)
            vfe_candidates.append((name, dn.group(1) if dn else None))

    if csid_candidates:
        idle_csids = [c for c in csid_candidates if c not in busy_entities]
        csid = idle_csids[0] if idle_csids else csid_candidates[0]
    if vfe_candidates:
        idle_vfes = [v for v in vfe_candidates if v[0] not in busy_entities]
        vfe, video_node = idle_vfes[0] if idle_vfes else vfe_candidates[0]
    return sensor, csiphy4, csid, vfe, video_node


def build_pipeline_commands(
    media_dev: str,
    sensor_entity: str,
    csiphy: str = "msm_csiphy4",
    csid: str = "msm_csid1",
    vfe: str = "msm_vfe1_rdi0",
    video_dev: str = "/dev/video1",
    fmt: str = DEFAULT_FMT,
    out_raw: str = "/tmp/s5k5e9.raw",
    frame_count: int = 5,
) -> list[list[str]]:
    res = fmt.split("/", 1)[1] if "/" in fmt else "2592x1944"
    w_s, h_s = res.split("x", 1)
    links = ",".join(
        [
            f"'{sensor_entity}':0->'{csiphy}':0[1]",
            f"'{csiphy}':1->'{csid}':0[1]",
            f"'{csid}':1->'{vfe}':0[1]",
        ]
    )
    return [
        ["media-ctl", "-d", media_dev, "-l", links],
        ["media-ctl", "-d", media_dev, "-V", f"'{sensor_entity}':0 [fmt:{fmt}]"],
        ["media-ctl", "-d", media_dev, "-V", f"'{csiphy}':0 [fmt:{fmt}]"],
        ["media-ctl", "-d", media_dev, "-V", f"'{csid}':0 [fmt:{fmt}]"],
        ["media-ctl", "-d", media_dev, "-V", f"'{vfe}':0 [fmt:{fmt}]"],
        [
            "v4l2-ctl",
            "-d",
            video_dev,
            "--set-fmt-video",
            f"width={w_s},height={h_s},pixelformat=pgAA",
            "--stream-mmap=4",
            f"--stream-count={frame_count}",
            f"--stream-to={out_raw}",
        ],
    ]


def build_preview_command(
    video_dev: str = "/dev/video1",
    fmt: str = SUPPORTED_MODES["1296x972"],
    frame_count: int = 30,
) -> list[str]:
    res = fmt.split("/", 1)[1] if "/" in fmt else "1296x972"
    w_s, h_s = res.split("x", 1)
    return [
        "gst-launch-1.0",
        "-e",
        "v4l2src",
        f"device={video_dev}",
        f"num-buffers={frame_count}",
        "!",
        f"video/x-bayer,format=grbg10le,width={w_s},height={h_s}",
        "!",
        "bayer2rgb",
        "!",
        "videoconvert",
        "!",
        "waylandsink",
    ]


def run_audit(sys_root: str = "/sys", media_text: str | None = None, media_dev: str = DEFAULT_MEDIA_DEV) -> AuditResult:
    regs, missing = scan_regulators(sys_root)
    adapters = scan_i2c_adapters(sys_root)
    vendor_mods = find_vendor_sensormodules()
    if media_text is None and os.path.exists(media_dev) and shutil.which("media-ctl"):
        proc = subprocess.run(["media-ctl", "-d", media_dev, "-p"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            media_text = proc.stdout
    if media_text:
        sensor, csiphy4, csid, vfe, video = parse_media_topology(media_text)
    else:
        sensor = csiphy4 = csid = vfe = video = None
    return AuditResult(regs, missing, adapters, sensor, csiphy4, csid, vfe, video, vendor_mods)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S5K5E9 macro camera audit & planned pipeline helper (#119)")
    ap.add_argument("--sys-root", default="/sys", help="Sysfs root (for testing/audit)")
    ap.add_argument("--media-dev", default=DEFAULT_MEDIA_DEV, help="CAMSS media device path")
    ap.add_argument("--sensor-entity", default="s5k5e9 6-002d", help="Expected S5K5E9 subdev entity name")
    ap.add_argument("--csid", default=None, help="Override CAMSS CSID entity (default: first idle non-0 CSID)")
    ap.add_argument("--vfe", default=None, help="Override CAMSS VFE RDI0 entity (default: first idle non-0 VFE)")
    ap.add_argument("--video-dev", default=None, help="Override V4L2 video device node")
    ap.add_argument("--mode", choices=sorted(SUPPORTED_MODES), default="2592x1944", help="Capture mode resolution")
    ap.add_argument("--out-raw", default="/tmp/s5k5e9.raw", help="Output raw capture file path")
    ap.add_argument("--frame-count", type=int, default=5, help="Frames to capture with v4l2-ctl")
    ap.add_argument("--dry-run", action="store_true", help="Print planned media-ctl/v4l2-ctl capture commands")
    ap.add_argument("--execute", action="store_true", help="Run media-ctl/v4l2-ctl capture commands on device")
    args = ap.parse_args(argv)

    res = run_audit(sys_root=args.sys_root, media_dev=args.media_dev)
    print(f"regulators_found={sorted(res.regulators_found.items())} missing={res.missing_regulators}")
    print(f"cci_adapters={res.i2c_adapters}")
    print(f"vendor_sensormodules={res.vendor_modules}")
    print(
        f"topology sensor={res.sensor_entity} csiphy4={res.csiphy4_entity} "
        f"csid={res.csid_entity} vfe={res.vfe_entity} video={res.vfe_video_node}"
    )

    fmt = SUPPORTED_MODES[args.mode]
    w_s, h_s = args.mode.split("x", 1)
    min_frame_bytes = expected_raw10_frame_bytes(int(w_s), int(h_s))
    cmds = build_pipeline_commands(
        media_dev=args.media_dev,
        sensor_entity=res.sensor_entity or args.sensor_entity,
        csiphy=res.csiphy4_entity or "msm_csiphy4",
        csid=args.csid or res.csid_entity or "msm_csid1",
        vfe=args.vfe or res.vfe_entity or "msm_vfe1_rdi0",
        video_dev=args.video_dev or res.vfe_video_node or "/dev/video1",
        fmt=fmt,
        out_raw=args.out_raw,
        frame_count=args.frame_count,
    )
    if args.dry_run:
        for cmd in cmds:
            print("CMD:", " ".join(cmd))
        preview_cmd = build_preview_command(
            video_dev=args.video_dev or res.vfe_video_node or "/dev/video1",
            fmt=SUPPORTED_MODES["1296x972"],
        )
        print(f"RAW10_MIN_FRAME_BYTES: {min_frame_bytes}")
        print("PREVIEW_CMD:", " ".join(preview_cmd))
    elif args.execute:
        for cmd in cmds:
            subprocess.run(cmd, check=True)
        got = os.path.getsize(args.out_raw) if os.path.isfile(args.out_raw) else 0
        if got < min_frame_bytes:
            raise RuntimeError(f"captured {args.out_raw} too small: {got} < {min_frame_bytes} B")
        print(f"CAPTURED: {args.out_raw} ({got} B, >= {min_frame_bytes} B/frame)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
