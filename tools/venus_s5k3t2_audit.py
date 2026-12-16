#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Host-side audit and planned capture-pipeline helper for S5K3T2 front camera (#120)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
import re
import shutil
import subprocess
import sys

EXPECTED_REGULATORS = ("pm8008i_l5", "camera_front_vdig_ldo", "camera_front_vana_ldo")
DEFAULT_MEDIA_DEV = "/dev/media0"
DEFAULT_SUBDEV_PREFIX = "s5k3t2"
SUPPORTED_MODES = {
    "2592x1940": "SGRBG10_1X10/2592x1940",
    "5184x3880": "SGRBG10_1X10/5184x3880",
    "1280x720": "SGRBG10_1X10/1280x720",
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
    csiphy5_entity: str | None
    csid_entity: str | None
    vfe_entity: str | None
    vfe_video_node: str | None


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


def parse_media_topology(text: str, sensor_prefix: str = DEFAULT_SUBDEV_PREFIX) -> tuple[str | None, str | None, str | None, str | None, str | None]:
    sensor = csiphy5 = csid = vfe = video_node = None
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
        elif name == "msm_csiphy5":
            csiphy5 = name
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
    return sensor, csiphy5, csid, vfe, video_node


def build_pipeline_commands(
    media_dev: str,
    sensor_entity: str,
    csiphy: str = "msm_csiphy5",
    csid: str = "msm_csid1",
    vfe: str = "msm_vfe1_rdi0",
    video_dev: str = "/dev/video1",
    mode: str = "2592x1940",
    out_raw: str = "/tmp/s5k3t2.raw",
    frame_count: int = 5,
) -> list[list[str]]:
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"Unsupported mode {mode!r}; expected one of {sorted(SUPPORTED_MODES)}")
    fmt = SUPPORTED_MODES[mode]
    w_s, h_s = mode.split("x", 1)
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
    mode: str = "2592x1940",
    num_buffers: int = 30,
) -> list[str]:
    """Return a non-blocking GStreamer preview command for raw SGRBG10 capture."""
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"Unsupported mode {mode!r}; expected one of {sorted(SUPPORTED_MODES)}")
    w_s, h_s = mode.split("x", 1)
    return [
        "gst-launch-1.0",
        "-e",
        "v4l2src",
        f"device={video_dev}",
        f"num-buffers={num_buffers}",
        "!",
        f"video/x-bayer,format=grbg,width={w_s},height={h_s}",
        "!",
        "bayer2rgb",
        "!",
        "videoconvert",
        "!",
        "waylandsink",
    ]


def execute_pipeline(cmds: list[list[str]], out_raw: str, min_frame_bytes: int = 1) -> int:
    """Execute media-ctl/v4l2-ctl commands and return captured byte count."""
    for tool_name in ("media-ctl", "v4l2-ctl"):
        if not shutil.which(tool_name):
            raise RuntimeError(f"Required tool {tool_name!r} not found in PATH")
    if os.path.exists(out_raw):
        os.remove(out_raw)
    for cmd in cmds:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            raise RuntimeError(f"Command {' '.join(cmd)} failed ({proc.returncode}): {detail}")
    if not os.path.isfile(out_raw):
        raise RuntimeError(f"Capture completed without creating {out_raw}")
    size = os.path.getsize(out_raw)
    if size < min_frame_bytes:
        raise RuntimeError(f"Captured raw output {out_raw} too small ({size} < {min_frame_bytes} B)")
    return size


def run_audit(sys_root: str = "/sys", media_text: str | None = None, media_dev: str = DEFAULT_MEDIA_DEV) -> AuditResult:
    regs, missing = scan_regulators(sys_root)
    adapters = scan_i2c_adapters(sys_root)
    if media_text is None and os.path.exists(media_dev) and shutil.which("media-ctl"):
        proc = subprocess.run(["media-ctl", "-d", media_dev, "-p"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            media_text = proc.stdout
    if media_text:
        sensor, csiphy5, csid, vfe, video = parse_media_topology(media_text)
    else:
        sensor = csiphy5 = csid = vfe = video = None
    return AuditResult(regs, missing, adapters, sensor, csiphy5, csid, vfe, video)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S5K3T2 front camera audit & planned pipeline helper (#120)")
    ap.add_argument("--sys-root", default="/sys", help="Sysfs root (for testing/audit)")
    ap.add_argument("--media-dev", default=DEFAULT_MEDIA_DEV, help="CAMSS media device path")
    ap.add_argument("--sensor-entity", default="s5k3t2 4-0010", help="Expected S5K3T2 subdev entity name")
    ap.add_argument("--csid", default=None, help="Override CSID entity name")
    ap.add_argument("--vfe", default=None, help="Override VFE entity name")
    ap.add_argument("--video-dev", default=None, help="Override V4L2 capture node")
    ap.add_argument("--mode", default="2592x1940", choices=sorted(SUPPORTED_MODES), help="Capture mode resolution")
    ap.add_argument("--frames", type=int, default=5, help="Number of raw frames to capture")
    ap.add_argument("--raw-out", default="/tmp/s5k3t2.raw", help="Raw capture output file path")
    ap.add_argument("--dry-run", action="store_true", help="Print planned media-ctl/v4l2-ctl/GStreamer commands")
    ap.add_argument("--execute", action="store_true", help="Run media-ctl/v4l2-ctl pipeline on device")
    args = ap.parse_args(argv)

    res = run_audit(sys_root=args.sys_root, media_dev=args.media_dev)
    print(f"regulators_found={sorted(res.regulators_found.items())} missing={res.missing_regulators}")
    print(f"cci_adapters={res.i2c_adapters}")
    print(
        f"topology sensor={res.sensor_entity} csiphy5={res.csiphy5_entity} "
        f"csid={res.csid_entity} vfe={res.vfe_entity} video={res.vfe_video_node}"
    )

    video_dev = args.video_dev or res.vfe_video_node or "/dev/video1"
    cmds = build_pipeline_commands(
        media_dev=args.media_dev,
        sensor_entity=res.sensor_entity or args.sensor_entity,
        csiphy=res.csiphy5_entity or "msm_csiphy5",
        csid=args.csid or res.csid_entity or "msm_csid1",
        vfe=args.vfe or res.vfe_entity or "msm_vfe1_rdi0",
        video_dev=video_dev,
        mode=args.mode,
        out_raw=args.raw_out,
        frame_count=args.frames,
    )
    preview_cmd = build_preview_command(video_dev=video_dev, mode=args.mode)
    w_s, h_s = args.mode.split("x", 1)
    min_frame_bytes = expected_raw10_frame_bytes(int(w_s), int(h_s))

    if args.dry_run:
        for cmd in cmds:
            print("CMD:", " ".join(cmd))
        print(f"RAW10_MIN_FRAME_BYTES: {min_frame_bytes}")
        print("PREVIEW_CMD:", " ".join(preview_cmd))

    if args.execute:
        if res.missing_regulators:
            print(f"ERROR: missing expected regulators: {res.missing_regulators}", file=sys.stderr)
            return 1
        if not res.sensor_entity or not res.csiphy5_entity:
            print("ERROR: S5K3T2/CSIPHY5 media topology not detected; cannot execute", file=sys.stderr)
            return 1
        try:
            captured = execute_pipeline(cmds, args.raw_out, min_frame_bytes=min_frame_bytes)
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"CAPTURE_OK bytes={captured} min_frame_bytes={min_frame_bytes} path={args.raw_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
