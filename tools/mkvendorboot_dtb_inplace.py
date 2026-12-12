#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Replace DTB #0 inside a stock v3 vendor_boot.img in place, keeping the
total DTB region size and the offsets of DTBs #1..#N byte-identical.

Measured on OnePlus 9 Pro (LE2123_14.0.0.1902) stock vendor_boot_b.img:
  - Header version: 3 (header_size = 2112, page_size = 4096)
  - 4 concatenated FDTs in the DTB region (dtb_size = 1,419,623 B):
      dtb#0 @ 0 + 476,689 B  ("Qualcomm Technologies, Inc. Lahaina v2.1")
      dtb#1 @ 476,689 + 476,697 B
      dtb#2 @ 953,386 + 466,064 B
      dtb#3 @ 1,419,450 + 173 B
"""

import argparse
import hashlib
import struct
import sys

VENDOR_BOOT_MAGIC = b"VNDRBOOT"
VENDOR_BOOT_HEADER_V3_SIZE = 2112
FDT_MAGIC_BYTES = b"\xd0\x0d\xfe\xed"

# v3 vendor_boot header:
#   8s magic | I header_version | I page_size | I kernel_addr | I ramdisk_addr |
#   I vendor_ramdisk_size | 2048s cmdline | I tags_addr | 16s name |
#   I header_size | I dtb_size | Q dtb_addr
HEADER_V3_STRUCT = struct.Struct("<8s5I2048sI16sIIQ")
DTB_SIZE_FIELD_OFFSET = 8 + 5 * 4 + 2048 + 4 + 16 + 4


def align_up(size: int, page_size: int) -> int:
    return ((size + page_size - 1) // page_size) * page_size


def pad_bytes(data: bytes, page_size: int) -> bytes:
    rem = len(data) % page_size
    return data if rem == 0 else data + b"\x00" * (page_size - rem)


def fdt_totalsize(blob: bytes) -> int:
    if len(blob) < 8 or blob[:4] != FDT_MAGIC_BYTES:
        raise ValueError("not an FDT blob")
    return struct.unpack(">I", blob[4:8])[0]


def pad_fdt_to_size(blob: bytes, target: int) -> bytes:
    if len(blob) > target:
        raise ValueError(f"new DTB ({len(blob)} B) > target slot ({target} B)")
    out = bytearray(blob)
    struct.pack_into(">I", out, 4, target)
    out.extend(b"\x00" * (target - len(out)))
    return bytes(out)


def split_fdts(region: bytes) -> list[tuple[int, int]]:
    out = []
    off = 0
    while off + 8 <= len(region):
        if region[off:off + 4] == FDT_MAGIC_BYTES:
            size = fdt_totalsize(region[off:])
            if size < 8 or off + size > len(region):
                raise ValueError(f"corrupt FDT at region offset {off}")
            out.append((off, size))
            off += size
        elif region[off] == 0:
            off += 1
        else:
            raise ValueError(f"unexpected byte {region[off]:#04x} at offset {off}")
    return out


def parse_vendor_boot_v3(img: bytes) -> dict:
    if len(img) < VENDOR_BOOT_HEADER_V3_SIZE:
        raise ValueError("image too small")
    (
        magic,
        header_version,
        page_size,
        kernel_addr,
        ramdisk_addr,
        vendor_ramdisk_size,
        cmdline_raw,
        tags_addr,
        name_raw,
        header_size,
        dtb_size,
        dtb_addr,
    ) = HEADER_V3_STRUCT.unpack_from(img, 0)

    if magic != VENDOR_BOOT_MAGIC:
        raise ValueError(f"bad magic {magic!r}")
    if header_version != 3 or header_size != VENDOR_BOOT_HEADER_V3_SIZE:
        raise ValueError(f"not a v3 vendor_boot image (ver={header_version}, hdr={header_size})")

    hdr_span = align_up(header_size, page_size)
    ramdisk_off = hdr_span
    dtb_off = ramdisk_off + align_up(vendor_ramdisk_size, page_size)
    end = dtb_off + align_up(dtb_size, page_size)
    if len(img) < end:
        raise ValueError("truncated vendor_boot image")

    return {
        "page_size": page_size,
        "header_size": header_size,
        "ramdisk_bytes": img[ramdisk_off:ramdisk_off + vendor_ramdisk_size],
        "dtb_region": img[dtb_off:dtb_off + dtb_size],
        "dtb_size": dtb_size,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stock", required=True, help="stock v3 vendor_boot.img")
    ap.add_argument("--dtb", required=True, help="replacement DTB for dtb#0")
    ap.add_argument("--out", required=True, help="output vendor_boot.img")
    ap.add_argument("--report", help="optional report file")
    args = ap.parse_args()

    stock = open(args.stock, "rb").read()
    new_dtb = open(args.dtb, "rb").read()
    if new_dtb[:4] != FDT_MAGIC_BYTES:
        print(f"ERROR: {args.dtb} is not an FDT", file=sys.stderr)
        return 1

    info = parse_vendor_boot_v3(stock)
    page = info["page_size"]
    region = info["dtb_region"]
    blobs = split_fdts(region)
    if not blobs:
        raise ValueError("no FDT found in stock DTB region")

    off0, size0 = blobs[0]
    slot0 = blobs[1][0] - off0 if len(blobs) > 1 else size0
    if len(new_dtb) <= slot0:
        new_region = pad_fdt_to_size(new_dtb, slot0) + region[off0 + slot0:]
        mode_msg = f"dtb#0 replaced in place, padded {len(new_dtb)} -> {slot0} B"
    else:
        new_region = new_dtb + region[off0 + slot0:]
        mode_msg = f"dtb#0 grown {slot0} -> {len(new_dtb)} B (dtb#1.. shifted)"

    header = bytearray(stock[:info["header_size"]])
    struct.pack_into("<I", header, DTB_SIZE_FIELD_OFFSET, len(new_region))

    out = b"".join([
        pad_bytes(bytes(header), page),
        pad_bytes(info["ramdisk_bytes"], page),
        pad_bytes(new_region, page),
    ])

    # Preserve stock AVB0 hash descriptor + AVBf footer at partition end so
    # OnePlus SM8350 ABL accepts vendor_boot (unlocked orange checks AVB structure
    # and hash descriptor integrity even when ignoring the OEM signature).
    payload_len = len(out)
    if len(stock) > payload_len and stock[payload_len:payload_len + 4] == b"AVB0" and stock[-64:-60] == b"AVBf":
        tail = bytearray(stock[payload_len:])
        m = tail[:4096].find(b"vendor_boot")
        if m != -1:
            for sl in (16, 20, 32):
                salt = bytes(tail[m + 11 : m + 11 + sl])
                old_digest = bytes(tail[m + 11 + sl : m + 11 + sl + 32])
                if hashlib.sha256(salt + stock[:payload_len]).digest() == old_digest:
                    new_digest = hashlib.sha256(salt + out).digest()
                    tail[m + 11 + sl : m + 11 + sl + 32] = new_digest
                    break
        out = out + bytes(tail)

    with open(args.out, "wb") as f:
        f.write(out)

    lines = [
        "=== v3 vendor_boot in-place DTB#0 replacement ===",
        f"stock DTB region: {len(region)} B, {len(blobs)} FDT(s): "
        + ", ".join(f"@{o}+{s}" for o, s in blobs),
        mode_msg,
        f"output: {args.out} ({len(out)} B) sha256={hashlib.sha256(out).hexdigest()}",
    ]
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.report:
        with open(args.report, "w") as f:
            f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
