#!/usr/bin/env python3
"""Minimal QSEE FS (0xa), GPFS (0x7000), and read-only RPMB (0x2000) listener daemon.

Registers QSEECOM listener IDs 0xa ('fs', 20 KiB shared buffer), 0x7000
('gpfs', 504 KiB shared buffer), and optionally 0x2000 ('rpmb', 28 KiB
4 KiB-aligned shared buffer) via /dev/teepriv0 using the mainline TEE
supplicant ioctl ABI (TEE_IOC_OPEN_SESSION / SUPPL_RECV / SUPPL_SEND) and
services TrustZone file/directory requests inside a confined host root
directory (default: /var/lib/goodixfp).

Command structures match Qualcomm libdrmfs.so and librpmb.so (SM8450 CN
vendor baseline). RPMB hardware writes (0x103) are unconditionally blocked
to avoid mutating physical UFS RPMB state.
"""

import argparse
import array
import ctypes
import errno
import fcntl
import mmap
import os
import posixpath
import shutil
import signal
import stat
import struct
import sys
import traceback

# UAPI TEE ioctl numbers (include/uapi/linux/tee.h)
TEE_IOC_SHM_ALLOC = 0xC010A401
TEE_IOC_OPEN_SESSION = 0x8010A402
TEE_IOC_CLOSE_SESSION = 0x8004A405
TEE_IOC_SUPPL_RECV = 0x8010A406
TEE_IOC_SUPPL_SEND = 0x8010A407

TEE_IOCTL_PARAM_ATTR_TYPE_NONE = 0
TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INPUT = 1
TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_OUTPUT = 2
TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INOUT = 7

# QSEE listener IDs & shared buffer sizes (from stock qseecomd / libdrmfs.so)
LISTENER_ID_FS = 0xA
SB_LEN_FS = 0x5000  # 20480 bytes

LISTENER_ID_GPFS = 0x7000
SB_LEN_GPFS = 0x7E000  # 516096 bytes
GPFS_MAX_RW = 0x7D000  # 512000 bytes
FS_MAX_RW = 20000  # 0x4e20 bytes

# RPMB listener (0x2000): stock librpmb.so uses 0x6400 (25600 B), which mainline
# qcom_scm_qseecom_listener_register rejects with -EINVAL (-22) unless 4 KiB-aligned.
LISTENER_ID_RPMB = 0x2000
SB_LEN_RPMB = 0x7000  # 28672 bytes (PAGE_ALIGN(0x6400))
RPMB_CMD_INIT = 0x101
RPMB_CMD_READ = 0x102
RPMB_CMD_WRITE = 0x103
RPMB_CMD_PARTI_CFG = 0x104
RPMB_FRAME_SIZE = 512
RPMB_REQ_READ_WC = 0x0002
RPMB_REQ_AUTH_WRITE = 0x0003
RPMB_REQ_AUTH_READ = 0x0004
RPMB_RESP_AUTH_WRITE = 0x0300
RPMB_DEV_TYPE_UFS = 9
RPMB_DEFAULT_BSG = "/dev/bsg/0:0:0:49476"
SG_IO = 0x2285

# GPFS default prefixes (from /vendor/etc/gpfspath_oem_config.xml)
GP_PERSIST_PREFIX = "/mnt/vendor/persist/data/"
GP_DATA_PREFIX = "/data/vendor/tzstorage/"

# FS command IDs (listener 0xa)
FS_CMD_OPEN = 0x202
FS_CMD_OPENAT = 0x203
FS_CMD_UNLINKAT = 0x204
FS_CMD_FCNTL = 0x205
FS_CMD_CREAT = 0x206
FS_CMD_READ = 0x207
FS_CMD_WRITE = 0x208
FS_CMD_CLOSE = 0x209
FS_CMD_LSEEK = 0x20A
FS_CMD_LINK = 0x20B
FS_CMD_UNLINK = 0x20C
FS_CMD_RMDIR = 0x20D
FS_CMD_FSTAT = 0x20E
FS_CMD_LSTAT = 0x20F
FS_CMD_MKDIR = 0x210
FS_CMD_CHOWN_MOD1 = 0x211
FS_CMD_REMOVE = 0x213
FS_CMD_CHOWN_MOD2 = 0x214
FS_CMD_FSYNC = 0x216
FS_CMD_RENAME = 0x217
FS_CMD_STATFS = 0x218
FS_CMD_OPENDIR = 0x219
FS_CMD_READDIR = 0x21A
FS_CMD_CLOSEDIR = 0x21B
FS_CMD_ERRNO = 0x21C
FS_CMD_EXIT = 0x21D


def c_str(buf: bytes, off: int, max_len: int = 256) -> str:
    end = buf.find(b"\x00", off, off + max_len)
    if end < 0:
        end = off + max_len
    return buf[off:end].decode("utf-8", errors="replace")


def safe_mkdir_p(path: str) -> None:
    if path and not os.path.isdir(path):
        os.makedirs(path, mode=0o750, exist_ok=True)


def pack_stat(cmd_id: int, st: os.stat_result) -> bytes:
    """Pack libdrmfs.so 104-byte fstat/lstat response."""
    buf = bytearray(104)
    atime_s = int(st.st_atime)
    atime_ns = int(getattr(st, "st_atime_ns", atime_s * 10**9) % 10**9)
    mtime_s = int(st.st_mtime)
    mtime_ns = int(getattr(st, "st_mtime_ns", mtime_s * 10**9) % 10**9)
    ctime_s = int(st.st_ctime)
    ctime_ns = int(getattr(st, "st_ctime_ns", ctime_s * 10**9) % 10**9)

    struct.pack_into("<IQ", buf, 0, cmd_id, st.st_dev)
    struct.pack_into(
        "<IIII", buf, 20, st.st_mode, st.st_nlink, st.st_uid, st.st_gid
    )
    struct.pack_into("<Q", buf, 36, st.st_rdev)
    struct.pack_into("<qI", buf, 48, st.st_size, getattr(st, "st_blksize", 4096))
    struct.pack_into("<q", buf, 60, getattr(st, "st_blocks", 0))
    struct.pack_into(
        "<IIIIII", buf, 68, atime_s, atime_ns, mtime_s, mtime_ns, ctime_s, ctime_ns
    )
    struct.pack_into("<Qi", buf, 92, st.st_ino, 0)
    return bytes(buf)


def stat_d_type(entry: os.DirEntry) -> int:
    if entry.is_dir(follow_symlinks=False):
        return 4  # DT_DIR
    if entry.is_file(follow_symlinks=False):
        return 8  # DT_REG
    if entry.is_symlink():
        return 10  # DT_LNK
    return 0  # DT_UNKNOWN


class ListenerSlot:
    """Registered QSEE listener session and mapped shared buffer."""

    def __init__(self, tee_fd: int, listener_id: int, sb_len: int):
        self.tee_fd = tee_fd
        self.listener_id = listener_id
        self.sb_len = sb_len
        self.shm_fd = -1
        self.shm_id = -1
        self.mm = None
        self.session_id = -1

        shm_arg = bytearray(16)
        struct.pack_into("<QII", shm_arg, 0, sb_len, 0, 0)
        self.shm_fd = fcntl.ioctl(tee_fd, TEE_IOC_SHM_ALLOC, shm_arg, True)
        _, _, self.shm_id = struct.unpack("<QIi", shm_arg)
        self.mm = mmap.mmap(
            self.shm_fd,
            sb_len,
            flags=mmap.MAP_SHARED,
            prot=mmap.PROT_READ | mmap.PROT_WRITE,
        )

        open_arg = bytearray(56 + 64)
        # num_params = 2 at offset 52
        struct.pack_into("<I", open_arg, 52, 2)
        struct.pack_into(
            "<QQQQ", open_arg, 56, TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INPUT, listener_id, 0, 0
        )
        struct.pack_into(
            "<QQQQ",
            open_arg,
            56 + 32,
            TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INOUT,
            0,
            sb_len,
            self.shm_id,
        )
        arr = array.array("B", open_arg)
        ptr, _ = arr.buffer_info()
        buf_data = bytearray(struct.pack("<QQ", ptr, len(arr)))
        fcntl.ioctl(tee_fd, TEE_IOC_OPEN_SESSION, buf_data, True)
        self.session_id, ret, ret_origin = struct.unpack_from("<III", arr, 40)
        if ret != 0:
            self.close()
            raise RuntimeError(
                f"TEE_IOC_OPEN_SESSION listener=0x{listener_id:x} failed "
                f"ret=0x{ret:x} origin={ret_origin}"
            )

    def close(self) -> None:
        if self.session_id >= 0:
            try:
                arg = struct.pack("<I", self.session_id)
                fcntl.ioctl(self.tee_fd, TEE_IOC_CLOSE_SESSION, arg)
            except OSError:
                pass
            self.session_id = -1
        if self.mm is not None:
            self.mm.close()
            self.mm = None
        if self.shm_fd >= 0:
            os.close(self.shm_fd)
            self.shm_fd = -1


class QseeFsHandler:
    """Confined filesystem backend implementing QSEE fs (0xa) and gpfs (0x7000)."""

    def __init__(self, root_dir: str, verbose: bool = False):
        safe_mkdir_p(root_dir)
        self.root = os.path.realpath(root_dir)
        self.verbose = verbose
        self.last_errno = 0
        self.next_vfd = 100
        self.fds: dict[int, int] = {}
        self.next_dh = 0x10000
        self.dirs: dict[int, tuple[list[os.DirEntry], int]] = {}

    def close_all(self) -> None:
        for fd in list(self.fds.values()):
            try:
                os.close(fd)
            except OSError:
                pass
        self.fds.clear()
        self.dirs.clear()

    def log(self, msg: str) -> None:
        if self.verbose:
            print(msg, flush=True)

    def resolve_path(self, raw_path: str, prefix: str = "") -> str:
        if not raw_path:
            raise OSError(errno.ENOENT, "empty path")
        combined = (prefix + raw_path) if prefix else raw_path
        norm = posixpath.normpath("/" + combined.lstrip("/"))
        # Canonicalize /persist -> /mnt/vendor/persist so both share one view
        if norm == "/persist":
            norm = "/mnt/vendor/persist"
        elif norm.startswith("/persist/"):
            norm = "/mnt/vendor" + norm
        # Avoid double-nesting if a caller passes a path already rooted under self.root
        if norm == self.root:
            rel = "."
        elif norm.startswith(self.root + "/"):
            rel = norm[len(self.root) + 1 :]
        else:
            rel = norm.lstrip("/") or "."
        target = os.path.normpath(os.path.join(self.root, rel))
        if target != self.root and not target.startswith(self.root + os.sep):
            raise OSError(errno.EACCES, "path escapes root")
        return target

    def _alloc_vfd(self, os_fd: int) -> int:
        vfd = self.next_vfd
        self.next_vfd += 1
        self.fds[vfd] = os_fd
        return vfd

    def _get_fd(self, vfd: int) -> int:
        if vfd not in self.fds:
            raise OSError(errno.EBADF, f"bad virtual fd {vfd}")
        return self.fds[vfd]

    def _write_err(self, mm: mmap.mmap, cmd: int, e: OSError) -> None:
        self.last_errno = e.errno if e.errno else errno.EIO
        mm[0:8] = struct.pack("<Ii", cmd, -1)

    def _open_flags(self, raw_flags: int) -> int:
        # Remove close-on-exec bit if encoded differently; enforce O_CLOEXEC.
        return (raw_flags & ~0o2000000) | getattr(os, "O_CLOEXEC", 0)

    def handle_fs(self, mm: mmap.mmap) -> None:
        cmd, = struct.unpack_from("<I", mm, 0)
        try:
            if cmd == FS_CMD_OPEN:
                path_raw = c_str(mm, 4, 256)
                raw_flags, = struct.unpack_from("<i", mm, 260)
                host_path = self.resolve_path(path_raw)
                if raw_flags & os.O_CREAT:
                    safe_mkdir_p(os.path.dirname(host_path))
                os_fd = os.open(host_path, self._open_flags(raw_flags), 0o600)
                vfd = self._alloc_vfd(os_fd)
                mm[0:8] = struct.pack("<Ii", cmd, vfd)
                self.log(f"[fs] open({path_raw!r}, 0x{raw_flags:x}) -> {vfd}")

            elif cmd == FS_CMD_OPENAT:
                dir_vfd, = struct.unpack_from("<i", mm, 4)
                path_raw = c_str(mm, 8, 256)
                raw_flags, = struct.unpack_from("<i", mm, 264)
                dir_fd = self._get_fd(dir_vfd)
                if path_raw.startswith("/") or ".." in path_raw.split("/"):
                    host_path = self.resolve_path(path_raw)
                    os_fd = os.open(host_path, self._open_flags(raw_flags), 0o600)
                else:
                    os_fd = os.open(
                        path_raw, self._open_flags(raw_flags), 0o600, dir_fd=dir_fd
                    )
                vfd = self._alloc_vfd(os_fd)
                mm[0:8] = struct.pack("<Ii", cmd, vfd)
                self.log(f"[fs] openat({dir_vfd}, {path_raw!r}, 0x{raw_flags:x}) -> {vfd}")

            elif cmd == FS_CMD_CREAT:
                path_raw = c_str(mm, 4, 256)
                mode, = struct.unpack_from("<I", mm, 260)
                host_path = self.resolve_path(path_raw)
                safe_mkdir_p(os.path.dirname(host_path))
                os_fd = os.open(
                    host_path,
                    os.O_CREAT | os.O_WRONLY | os.O_TRUNC | getattr(os, "O_CLOEXEC", 0),
                    mode & 0o777 or 0o600,
                )
                vfd = self._alloc_vfd(os_fd)
                mm[0:8] = struct.pack("<Ii", cmd, vfd)
                self.log(f"[fs] creat({path_raw!r}) -> {vfd}")

            elif cmd == FS_CMD_READ:
                vfd, count = struct.unpack_from("<iI", mm, 4)
                if count > FS_MAX_RW:
                    raise OSError(errno.EINVAL, "read count exceeds buffer")
                data = os.read(self._get_fd(vfd), count)
                n = len(data)
                mm[0:4] = struct.pack("<I", cmd)
                if n:
                    mm[4 : 4 + n] = data
                mm[20004:20008] = struct.pack("<i", n)
                self.log(f"[fs] read({vfd}, {count}) -> {n}")

            elif cmd == FS_CMD_WRITE:
                vfd, = struct.unpack_from("<i", mm, 4)
                count, = struct.unpack_from("<I", mm, 20008)
                if count > FS_MAX_RW:
                    raise OSError(errno.EINVAL, "write count exceeds buffer")
                payload = bytes(mm[8 : 8 + count])
                n = os.write(self._get_fd(vfd), payload)
                mm[0:8] = struct.pack("<Ii", cmd, n)
                self.log(f"[fs] write({vfd}, {count}) -> {n}")

            elif cmd == FS_CMD_CLOSE:
                vfd, = struct.unpack_from("<i", mm, 4)
                os_fd = self._get_fd(vfd)
                del self.fds[vfd]
                os.close(os_fd)
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] close({vfd}) -> 0")

            elif cmd == FS_CMD_LSEEK:
                vfd, offset, whence = struct.unpack_from("<iii", mm, 4)
                pos = os.lseek(self._get_fd(vfd), offset, whence)
                mm[0:8] = struct.pack("<Ii", cmd, pos)
                self.log(f"[fs] lseek({vfd}, {offset}, {whence}) -> {pos}")

            elif cmd == FS_CMD_FSYNC:
                vfd, = struct.unpack_from("<i", mm, 4)
                os.fsync(self._get_fd(vfd))
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] fsync({vfd}) -> 0")

            elif cmd == FS_CMD_FCNTL:
                vfd, fcmd = struct.unpack_from("<ii", mm, 4)
                ret = fcntl.fcntl(self._get_fd(vfd), fcmd)
                mm[0:8] = struct.pack("<Ii", cmd, ret)
                self.log(f"[fs] fcntl({vfd}, {fcmd}) -> {ret}")

            elif cmd == FS_CMD_FSTAT:
                vfd, = struct.unpack_from("<i", mm, 4)
                st = os.fstat(self._get_fd(vfd))
                mm[0:104] = pack_stat(cmd, st)
                self.log(f"[fs] fstat({vfd}) -> size={st.st_size}")

            elif cmd == FS_CMD_LSTAT:
                path_raw = c_str(mm, 4, 256)
                host_path = self.resolve_path(path_raw)
                st = os.lstat(host_path)
                mm[0:104] = pack_stat(cmd, st)
                self.log(f"[fs] lstat({path_raw!r}) -> size={st.st_size}")

            elif cmd == FS_CMD_UNLINK:
                path_raw = c_str(mm, 4, 256)
                host_path = self.resolve_path(path_raw)
                os.unlink(host_path)
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] unlink({path_raw!r}) -> 0")

            elif cmd == FS_CMD_UNLINKAT:
                dir_vfd, = struct.unpack_from("<i", mm, 4)
                path_raw = c_str(mm, 8, 256)
                flags, = struct.unpack_from("<i", mm, 264)
                dir_fd = self._get_fd(dir_vfd)
                if path_raw.startswith("/") or ".." in path_raw.split("/"):
                    host_path = self.resolve_path(path_raw)
                    os.unlink(host_path)
                else:
                    os.unlink(path_raw, dir_fd=dir_fd)
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] unlinkat({dir_vfd}, {path_raw!r}, {flags}) -> 0")

            elif cmd in (FS_CMD_RMDIR, FS_CMD_REMOVE):
                path_raw = c_str(mm, 4, 500)
                host_path = self.resolve_path(path_raw)
                if os.path.isdir(host_path) and not os.path.islink(host_path):
                    if cmd == FS_CMD_RMDIR:
                        shutil.rmtree(host_path)
                    else:
                        shutil.rmtree(host_path)
                else:
                    os.unlink(host_path)
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] remove({path_raw!r}) -> 0")

            elif cmd == FS_CMD_MKDIR:
                path_raw = c_str(mm, 4, 256)
                host_path = self.resolve_path(path_raw)
                os.makedirs(host_path, mode=0o750, exist_ok=True)
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] mkdir({path_raw!r}) -> 0")

            elif cmd in (FS_CMD_CHOWN_MOD1, FS_CMD_CHOWN_MOD2):
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] chown_mod(0x{cmd:x}) -> 0")

            elif cmd == FS_CMD_LINK:
                old_raw = c_str(mm, 4, 256)
                new_raw = c_str(mm, 260, 256)
                os.link(self.resolve_path(old_raw), self.resolve_path(new_raw))
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] link({old_raw!r}, {new_raw!r}) -> 0")

            elif cmd == FS_CMD_RENAME:
                old_raw = c_str(mm, 4, 256)
                new_raw = c_str(mm, 260, 256)
                new_host = self.resolve_path(new_raw)
                safe_mkdir_p(os.path.dirname(new_host))
                os.rename(self.resolve_path(old_raw), new_host)
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[fs] rename({old_raw!r}, {new_raw!r}) -> 0")

            elif cmd == FS_CMD_STATFS:
                path_raw = c_str(mm, 4, 256)
                host_path = self.resolve_path(path_raw)
                if not os.path.exists(host_path):
                    host_path = self.root
                stv = os.statvfs(host_path)
                free_bytes = stv.f_bfree * stv.f_bsize
                mm[0:16] = struct.pack("<IQi", cmd, free_bytes, 0)
                self.log(f"[fs] statfs({path_raw!r}) -> free={free_bytes}")

            elif cmd == FS_CMD_OPENDIR:
                path_raw = c_str(mm, 4, 256)
                host_path = self.resolve_path(path_raw)
                if not os.path.isdir(host_path):
                    self.last_errno = errno.ENOENT
                    mm[0:16] = struct.pack("<IQi", cmd, 0, -3)
                    self.log(f"[fs] opendir({path_raw!r}) -> ENOENT")
                else:
                    entries = list(os.scandir(host_path))
                    dh = self.next_dh
                    self.next_dh += 1
                    self.dirs[dh] = (entries, 0)
                    mm[0:16] = struct.pack("<IQi", cmd, dh, 0)
                    self.log(f"[fs] opendir({path_raw!r}) -> 0x{dh:x} ({len(entries)} entries)")

            elif cmd == FS_CMD_READDIR:
                dh, = struct.unpack_from("<Q", mm, 4)
                state = self.dirs.get(dh)
                if state is None:
                    self.last_errno = errno.EBADF
                    mm[0:283] = b"\x00" * 283
                    mm[0:4] = struct.pack("<I", cmd)
                    mm[279:283] = struct.pack("<i", -2)
                    self.log(f"[fs] readdir(0x{dh:x}) -> EBADF")
                else:
                    entries, idx = state
                    if idx >= len(entries):
                        mm[0:283] = b"\x00" * 283
                        mm[0:4] = struct.pack("<I", cmd)
                        mm[279:283] = struct.pack("<i", 0)
                        self.log(f"[fs] readdir(0x{dh:x}) -> EOF")
                    else:
                        ent = entries[idx]
                        self.dirs[dh] = (entries, idx + 1)
                        name_b = ent.name.encode("utf-8", errors="replace")[:255]
                        out = bytearray(283)
                        struct.pack_into(
                            "<IQQHB",
                            out,
                            0,
                            cmd,
                            ent.inode(),
                            idx + 1,
                            24 + len(name_b) + 1,
                            stat_d_type(ent),
                        )
                        out[23 : 23 + len(name_b)] = name_b
                        struct.pack_into("<i", out, 279, 0)
                        mm[0:283] = out
                        self.log(f"[fs] readdir(0x{dh:x}) -> {ent.name!r}")

            elif cmd == FS_CMD_CLOSEDIR:
                dh, = struct.unpack_from("<Q", mm, 4)
                if dh in self.dirs:
                    del self.dirs[dh]
                    mm[0:8] = struct.pack("<Ii", cmd, 0)
                else:
                    mm[0:8] = struct.pack("<Ii", cmd, -2)
                self.log(f"[fs] closedir(0x{dh:x})")

            elif cmd == FS_CMD_ERRNO:
                mm[0:8] = struct.pack("<Ii", cmd, self.last_errno)
                self.log(f"[fs] errno() -> {self.last_errno}")

            elif cmd == FS_CMD_EXIT:
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log("[fs] exit()")

            else:
                self.last_errno = errno.ENOSYS
                mm[0:8] = struct.pack("<Ii", cmd, -1)
                self.log(f"[fs] unknown cmd=0x{cmd:x}")

        except OSError as e:
            if cmd == FS_CMD_READ:
                self.last_errno = e.errno or errno.EIO
                mm[0:4] = struct.pack("<I", cmd)
                mm[20004:20008] = struct.pack("<i", -1)
            elif cmd in (FS_CMD_FSTAT, FS_CMD_LSTAT):
                self.last_errno = e.errno or errno.EIO
                mm[0:104] = b"\x00" * 104
                mm[0:4] = struct.pack("<I", cmd)
                mm[100:104] = struct.pack("<i", -1)
            elif cmd == FS_CMD_STATFS:
                self.last_errno = e.errno or errno.EIO
                mm[0:16] = struct.pack("<IQi", cmd, 0, -1)
            else:
                self._write_err(mm, cmd, e)
            self.log(f"[fs] cmd=0x{cmd:x} -> OSError errno={self.last_errno} ({e})")

    def _gpfs_prefix(self, cmd: int) -> str:
        if cmd in (4, 5, 6, 7):
            return GP_PERSIST_PREFIX
        if cmd in (8, 9, 10, 11):
            return GP_DATA_PREFIX
        return ""

    def handle_gpfs(self, mm: mmap.mmap) -> None:
        cmd, = struct.unpack_from("<I", mm, 0)
        prefix = self._gpfs_prefix(cmd)
        try:
            if cmd in (0, 4, 8):  # GPFS read
                path_raw = c_str(mm, 4, 256)
                offset, length = struct.unpack_from("<iI", mm, 260)
                req_len = min(length, GPFS_MAX_RW)
                host_path = self.resolve_path(path_raw, prefix)
                fd = os.open(host_path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
                try:
                    os.lseek(fd, offset, os.SEEK_SET)
                    chunks = []
                    rem = req_len
                    while rem > 0:
                        d = os.read(fd, rem)
                        if not d:
                            break
                        chunks.append(d)
                        rem -= len(d)
                    data = b"".join(chunks)
                finally:
                    os.close(fd)
                mm[0:12] = struct.pack("<IiI", cmd, 0, len(data))
                if data:
                    mm[12 : 12 + len(data)] = data
                self.log(
                    f"[gpfs] read({cmd}, {path_raw!r}, off={offset}, len={length}) -> {len(data)}B"
                )

            elif cmd in (1, 5, 9):  # GPFS write
                path_raw = c_str(mm, 4, 256)
                offset, length, backup = struct.unpack_from("<iII", mm, 260)
                req_len = min(length, GPFS_MAX_RW)
                payload = bytes(mm[272 : 272 + req_len])
                host_path = self.resolve_path(path_raw, prefix)
                safe_mkdir_p(os.path.dirname(host_path))
                if backup and os.path.isfile(host_path):
                    shutil.copy2(host_path, host_path + ".bak")
                fd = os.open(
                    host_path,
                    os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0),
                    0o600,
                )
                try:
                    os.lseek(fd, offset, os.SEEK_SET)
                    written = 0
                    while written < len(payload):
                        w = os.write(fd, payload[written:])
                        if w <= 0:
                            raise OSError(errno.EIO, "short write")
                        written += w
                    os.fsync(fd)
                finally:
                    os.close(fd)
                mm[0:12] = struct.pack("<IiI", cmd, 0, written)
                self.log(
                    f"[gpfs] write({cmd}, {path_raw!r}, off={offset}, len={length}, bak={backup}) -> {written}B"
                )

            elif cmd in (2, 6, 10):  # GPFS remove
                path_raw = c_str(mm, 4, 256)
                host_path = self.resolve_path(path_raw, prefix)
                if os.path.isdir(host_path) and not os.path.islink(host_path):
                    shutil.rmtree(host_path)
                else:
                    os.unlink(host_path)
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[gpfs] remove({cmd}, {path_raw!r}) -> 0")

            elif cmd in (3, 7, 11):  # GPFS rename
                old_raw = c_str(mm, 4, 256)
                new_raw = c_str(mm, 260, 256)
                old_host = self.resolve_path(old_raw, prefix)
                new_host = self.resolve_path(new_raw, prefix)
                safe_mkdir_p(os.path.dirname(new_host))
                os.rename(old_host, new_host)
                mm[0:8] = struct.pack("<Ii", cmd, 0)
                self.log(f"[gpfs] rename({cmd}, {old_raw!r}, {new_raw!r}) -> 0")

            else:
                mm[0:12] = struct.pack("<IiI", cmd, errno.EINVAL, 0)
                self.log(f"[gpfs] unknown cmd={cmd}")

        except OSError as e:
            err = e.errno if e.errno else errno.EIO
            if cmd in (0, 4, 8, 1, 5, 9):
                mm[0:12] = struct.pack("<IiI", cmd, err, 0)
            else:
                mm[0:8] = struct.pack("<Ii", cmd, err)
            self.log(f"[gpfs] cmd={cmd} -> errno={err} ({e})")


def _read_sysfs_hex(path: str, default: int) -> int:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return int(fh.read().strip(), 0)
    except (OSError, ValueError):
        return default


class QseeRpmbHandler:
    """Non-destructive QSEE RPMB (0x2000) handler over UFS BSG (read-only).

    ``mode="readonly"`` forwards only JEDEC read frames (``0x0002`` write
    counter read, ``0x0004`` authenticated data read) to the UFS RPMB WLUN
    (``/dev/bsg/0:0:0:49476``) via SCSI ``SECURITY PROTOCOL OUT/IN`` and
    unconditionally refuses ``0x103`` writes. ``mode="virtual"`` additionally
    returns a synthetic ``0x0300`` write response without touching hardware
    (QSEE rejects synthetic MACs because REE lacks the fused RPMB key).
    """

    def __init__(
        self,
        mode: str = "readonly",
        bsg_path: str = RPMB_DEFAULT_BSG,
        virtual_backing: str | None = None,
        verbose: bool = False,
    ) -> None:
        if mode not in ("readonly", "virtual"):
            raise ValueError(f"unsupported RPMB mode: {mode}")
        self.mode = mode
        self.bsg_path = bsg_path
        self.virtual_backing = virtual_backing
        self.verbose = verbose
        self.bsg_fd = -1
        self.max_blk_cnt = _read_sysfs_hex(
            "/sys/devices/platform/soc/1d84000.ufshc-ml/geometry_descriptor/rpmb_rw_size",
            0x40,
        )
        self.logical_blocks = _read_sysfs_hex(
            "/sys/bus/scsi/devices/0:0:0:49476/unit_descriptor/logical_block_count",
            0x10000,
        )
        if os.path.exists(self.bsg_path):
            self.bsg_fd = os.open(self.bsg_path, os.O_RDWR | os.O_CLOEXEC)
            self._clear_unit_attention()
        elif self.mode == "readonly":
            raise FileNotFoundError(f"RPMB BSG device not found: {self.bsg_path}")

    def close(self) -> None:
        if self.bsg_fd >= 0:
            try:
                os.close(self.bsg_fd)
            except OSError:
                pass
            self.bsg_fd = -1

    def log(self, msg: str) -> None:
        if self.verbose:
            print(msg, flush=True)

    def _sg_io(self, cdb: bytes, dout: bytes = b"", din_len: int = 0) -> bytes:
        if self.bsg_fd < 0:
            raise OSError(errno.ENODEV, "RPMB BSG device not open")
        cdb_buf = (ctypes.c_ubyte * len(cdb))(*cdb)
        sense_buf = (ctypes.c_ubyte * 96)()
        dout_buf = (ctypes.c_ubyte * len(dout))(*dout) if dout else None
        din_buf = (ctypes.c_ubyte * din_len)() if din_len else None

        v4 = bytearray(160)
        struct.pack_into(
            "<iIIIQQIIIIQ",
            v4,
            0,
            ord("Q"),
            0,
            0,
            len(cdb),
            ctypes.addressof(cdb_buf),
            0,
            0,
            0,
            0,
            96,
            ctypes.addressof(sense_buf),
        )
        struct.pack_into(
            "<IIIIQQII",
            v4,
            56,
            0,
            len(dout),
            0,
            din_len,
            ctypes.addressof(dout_buf) if dout_buf else 0,
            ctypes.addressof(din_buf) if din_buf else 0,
            10000,
            0,
        )
        arr = (ctypes.c_ubyte * 160).from_buffer(v4)
        fcntl.ioctl(self.bsg_fd, SG_IO, arr)
        drv_st, tr_st, dev_st = struct.unpack_from("<III", v4, 108)
        resp_len = struct.unpack_from("<I", v4, 132)[0]
        if drv_st or tr_st or dev_st:
            sense = bytes(sense_buf[:resp_len])
            raise RuntimeError(
                f"SG_IO failed drv={drv_st} tr={tr_st} dev={dev_st} sense={sense.hex()}"
            )
        return bytes(din_buf) if din_buf else b""

    def _clear_unit_attention(self) -> None:
        for _ in range(3):
            try:
                self._sg_io(bytes([0x03, 0, 0, 0, 18, 0]), din_len=18)
                return
            except RuntimeError:
                pass

    def _read_frames(self, req_frame: bytes, num_sec: int) -> bytes:
        _, addr, _, _, req_resp = struct.unpack_from(">IHHHH", req_frame, 500)
        if req_resp not in (RPMB_REQ_READ_WC, RPMB_REQ_AUTH_READ):
            raise PermissionError(
                f"refusing non-read RPMB frame req_resp=0x{req_resp:04x}"
            )
        chunks = max(1, (num_sec + self.max_blk_cnt - 1) // self.max_blk_cnt)
        out = bytearray()
        rem = num_sec
        for idx in range(chunks):
            chunk_sec = min(rem, self.max_blk_cnt)
            frame_off = idx * RPMB_FRAME_SIZE
            frame = req_frame[frame_off : frame_off + RPMB_FRAME_SIZE]
            if len(frame) < RPMB_FRAME_SIZE:
                frame = req_frame[:RPMB_FRAME_SIZE]
            cdb_out = struct.pack(">BBBBHIH", 0xB5, 0xEC, 0x00, 0x01, 0, RPMB_FRAME_SIZE, 0)
            try:
                self._sg_io(cdb_out, dout=frame)
            except RuntimeError:
                self._clear_unit_attention()
                self._sg_io(cdb_out, dout=frame)
            rsp_bytes = chunk_sec * RPMB_FRAME_SIZE
            cdb_in = struct.pack(">BBBBHIH", 0xA2, 0xEC, 0x00, 0x01, 0, rsp_bytes, 0)
            out.extend(self._sg_io(cdb_in, din_len=rsp_bytes))
            rem -= chunk_sec
        return bytes(out)

    def handle_rpmb(self, mm: mmap.mmap) -> None:
        cmd, a, b, off = struct.unpack_from("<IIII", mm, 0)
        if cmd == RPMB_CMD_INIT:
            size_512 = self.logical_blocks >> 1
            if a == 1:
                mm[0:20] = struct.pack("<IIQI", cmd, 1, size_512, self.max_blk_cnt)
            elif a == 0:
                mm[0:20] = struct.pack(
                    "<IiIII", cmd, 0, size_512, self.max_blk_cnt, RPMB_DEV_TYPE_UFS
                )
            else:
                mm[0:40] = struct.pack(
                    "<IiQQI", cmd, 0, size_512, self.max_blk_cnt, RPMB_DEV_TYPE_UFS
                ) + b"\x00" * 12
            self.log(
                f"[rpmb] init(sub={a}) -> size={size_512} rw={self.max_blk_cnt} dev={RPMB_DEV_TYPE_UFS}"
            )
            return

        if cmd == RPMB_CMD_READ:
            if off < 20 or off + RPMB_FRAME_SIZE > SB_LEN_RPMB:
                mm[0:16] = struct.pack("<IiII", cmd, -1, 0, 20)
                self.log(f"[rpmb] read invalid off=0x{off:x}")
                return
            num_sec = a
            if num_sec == 0 or 20 + num_sec * RPMB_FRAME_SIZE > SB_LEN_RPMB:
                mm[0:16] = struct.pack("<IiII", cmd, -1, 0, 20)
                self.log(f"[rpmb] read invalid num_sec={num_sec}")
                return
            req_bytes = bytes(mm[off : min(SB_LEN_RPMB, off + max(1, (num_sec + self.max_blk_cnt - 1) // self.max_blk_cnt) * RPMB_FRAME_SIZE)])
            _, addr, blk_cnt, _, req_resp = struct.unpack_from(">IHHHH", req_bytes, 500)
            try:
                rsp = self._read_frames(req_bytes, num_sec)
            except Exception as exc:
                mm[0:16] = struct.pack("<IiII", cmd, -1, 0, 20)
                self.log(
                    f"[rpmb] read(sec={num_sec}, type=0x{req_resp:04x}, addr=0x{addr:04x}) -> err ({exc})"
                )
                return
            r_wc, _, r_cnt, r_res, r_type = struct.unpack_from(">IHHHH", rsp, 500)
            mm[0:16] = struct.pack("<IiII", cmd, 0, len(rsp), 20)
            mm[20 : 20 + len(rsp)] = rsp
            self.log(
                f"[rpmb] read(sec={num_sec}, type=0x{req_resp:04x}, addr=0x{addr:04x}, cnt={blk_cnt}) "
                f"-> len={len(rsp)} r_type=0x{r_type:04x} r_res=0x{r_res:04x} r_cnt={r_cnt} r_wc={r_wc}"
            )
            return

        if cmd == RPMB_CMD_WRITE:
            if off < 20 or off + RPMB_FRAME_SIZE > SB_LEN_RPMB:
                mm[0:16] = struct.pack("<IiII", cmd, -1, 0, 20)
                return
            req_frame = bytes(mm[off : off + RPMB_FRAME_SIZE])
            wc, addr, blk_cnt, _, req_resp = struct.unpack_from(">IHHHH", req_frame, 500)
            if self.mode == "virtual":
                if self.virtual_backing:
                    safe_mkdir_p(os.path.dirname(self.virtual_backing))
                    with open(self.virtual_backing, "ab") as fh:
                        fh.write(struct.pack("<IHH", wc, addr, blk_cnt) + req_frame[228:484])
                rsp = bytearray(RPMB_FRAME_SIZE)
                struct.pack_into(
                    ">IHHHH", rsp, 500, wc + 1, addr, 0, 0x0000, RPMB_RESP_AUTH_WRITE
                )
                mm[0:16] = struct.pack("<IiII", cmd, 0, RPMB_FRAME_SIZE, 20)
                mm[20 : 20 + RPMB_FRAME_SIZE] = rsp
                self.log(
                    f"[rpmb] write-virtual(sec={a}, type=0x{req_resp:04x}, addr=0x{addr:04x}, "
                    f"cnt={blk_cnt}, wc={wc}) -> synthetic 0x0300 (no HW write)"
                )
                return
            mm[0:16] = struct.pack("<IiII", cmd, -1, 0, 20)
            self.log(
                f"[rpmb] write-refused(sec={a}, type=0x{req_resp:04x}, addr=0x{addr:04x}, "
                f"cnt={blk_cnt}, wc={wc}) -> -1 (readonly)"
            )
            return

        if cmd == RPMB_CMD_PARTI_CFG:
            name = c_str(mm, 16, 32)
            mm[0:16] = struct.pack("<IiII", cmd, -1, 0, 16)
            self.log(f"[rpmb] parti_cfg(sub={a}, dev={b}, name={name!r}) -> -1")
            return

        mm[0:16] = struct.pack("<IiII", cmd, -1, 0, 20)
        self.log(f"[rpmb] unknown cmd=0x{cmd:x}")


def suppl_recv(tee_fd: int) -> tuple[int, int, int]:
    """Call TEE_IOC_SUPPL_RECV -> (listener_id, req_gen, shm_id)."""
    arg = bytearray(8 + 64)
    struct.pack_into("<II", arg, 0, 0, 2)
    arr = array.array("B", arg)
    ptr, _ = arr.buffer_info()
    buf_data = bytearray(struct.pack("<QQ", ptr, len(arr)))
    fcntl.ioctl(tee_fd, TEE_IOC_SUPPL_RECV, buf_data, True)
    func, _ = struct.unpack_from("<II", arr, 0)
    _, req_gen, _, _ = struct.unpack_from("<QQQQ", arr, 8)
    _, _, _, shm_id = struct.unpack_from("<QQQQ", arr, 8 + 32)
    return func, req_gen, shm_id


def suppl_send(tee_fd: int, ret: int, req_gen: int) -> None:
    """Call TEE_IOC_SUPPL_SEND acknowledging req_gen."""
    arg = bytearray(8 + 32)
    struct.pack_into("<II", arg, 0, ret, 1)
    struct.pack_into("<QQQQ", arg, 8, TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_OUTPUT, req_gen, 0, 0)
    arr = array.array("B", arg)
    ptr, _ = arr.buffer_info()
    buf_data = bytearray(struct.pack("<QQ", ptr, len(arr)))
    fcntl.ioctl(tee_fd, TEE_IOC_SUPPL_SEND, buf_data, True)


def main() -> int:
    ap = argparse.ArgumentParser(description="QSEE FS/GPFS/RPMB storage listener daemon")
    ap.add_argument("--device", default="/dev/teepriv0", help="TEE supplicant device")
    ap.add_argument("--root", default="/var/lib/goodixfp", help="Confined storage root")
    ap.add_argument("--fs-id", type=lambda x: int(x, 0), default=LISTENER_ID_FS)
    ap.add_argument("--gpfs-id", type=lambda x: int(x, 0), default=LISTENER_ID_GPFS)
    ap.add_argument("--rpmb-id", type=lambda x: int(x, 0), default=LISTENER_ID_RPMB)
    ap.add_argument(
        "--rpmb-mode",
        choices=("off", "readonly", "virtual"),
        default="off",
        help="RPMB (0x2000) mode: off, readonly (BSG read-only, writes refused), or virtual",
    )
    ap.add_argument(
        "--rpmb-bsg",
        default=RPMB_DEFAULT_BSG,
        help=f"UFS RPMB BSG device path (default: {RPMB_DEFAULT_BSG})",
    )
    ap.add_argument("--pidfile", help="Optional PID file path")
    ap.add_argument("--ready-file", help="Optional path touched once listeners register")
    ap.add_argument("-v", "--verbose", action="store_true", help="Log operations")
    args = ap.parse_args()

    # Pre-seed ctypes import just to keep standard runtime fast in loop; not required
    _ = ctypes.sizeof(ctypes.c_uint64)

    stop = False
    in_recv = False

    class _StopRequested(BaseException):
        pass

    def handle_sig(_signum, _frame):
        nonlocal stop
        stop = True
        if in_recv:
            raise _StopRequested()

    signal.signal(signal.SIGTERM, handle_sig)
    signal.signal(signal.SIGINT, handle_sig)

    handler = QseeFsHandler(args.root, verbose=args.verbose)
    rpmb_handler: QseeRpmbHandler | None = None
    if args.rpmb_mode != "off":
        vback = os.path.join(handler.root, "rpmb_virtual_writes.bin") if args.rpmb_mode == "virtual" else None
        rpmb_handler = QseeRpmbHandler(
            mode=args.rpmb_mode,
            bsg_path=args.rpmb_bsg,
            virtual_backing=vback,
            verbose=args.verbose,
        )
    tee_fd = os.open(args.device, os.O_RDWR | os.O_CLOEXEC)
    slots: dict[int, ListenerSlot] = {}

    try:
        fs_slot = ListenerSlot(tee_fd, args.fs_id, SB_LEN_FS)
        slots[args.fs_id] = fs_slot
        gpfs_slot = ListenerSlot(tee_fd, args.gpfs_id, SB_LEN_GPFS)
        slots[args.gpfs_id] = gpfs_slot
        rpmb_info = ""
        if rpmb_handler is not None:
            rpmb_slot = ListenerSlot(tee_fd, args.rpmb_id, SB_LEN_RPMB)
            slots[args.rpmb_id] = rpmb_slot
            rpmb_info = f" rpmb=0x{args.rpmb_id:x}(shm={rpmb_slot.shm_id},mode={args.rpmb_mode})"

        if args.pidfile:
            safe_mkdir_p(os.path.dirname(args.pidfile))
            with open(args.pidfile, "w") as f:
                f.write(f"{os.getpid()}\n")
        if args.ready_file:
            safe_mkdir_p(os.path.dirname(args.ready_file))
            with open(args.ready_file, "w") as f:
                f.write("ready\n")

        print(
            f"Registered QSEE listeners: fs=0x{args.fs_id:x}(shm={fs_slot.shm_id}) "
            f"gpfs=0x{args.gpfs_id:x}(shm={gpfs_slot.shm_id}){rpmb_info} root={handler.root}",
            flush=True,
        )

        while not stop:
            try:
                in_recv = True
                try:
                    func, req_gen, shm_id = suppl_recv(tee_fd)
                finally:
                    in_recv = False
            except _StopRequested:
                break
            except OSError as e:
                if e.errno == errno.EINTR:
                    continue
                if stop:
                    break
                print(
                    f"suppl_recv failed errno={e.errno}: {e}",
                    file=sys.stderr,
                    flush=True,
                )
                traceback.print_exc(file=sys.stderr)
                sys.stderr.flush()
                break

            slot = slots.get(func)
            if slot is None or slot.shm_id != shm_id or slot.mm is None:
                print(
                    f"Unexpected listener request func=0x{func:x} shm_id={shm_id}",
                    file=sys.stderr,
                    flush=True,
                )
                suppl_send(tee_fd, 1, req_gen)
                continue

            ret_code = 0
            try:
                if func == args.fs_id:
                    handler.handle_fs(slot.mm)
                elif func == args.gpfs_id:
                    handler.handle_gpfs(slot.mm)
                elif rpmb_handler is not None and func == args.rpmb_id:
                    rpmb_handler.handle_rpmb(slot.mm)
            except Exception as e:
                ret_code = 1
                print(
                    f"Handler exception for listener=0x{func:x}: {e}",
                    file=sys.stderr,
                    flush=True,
                )
                traceback.print_exc(file=sys.stderr)
                sys.stderr.flush()

            try:
                suppl_send(tee_fd, ret_code, req_gen)
            except OSError as e:
                print(
                    f"suppl_send failed func=0x{func:x} gen={req_gen} errno={e.errno}: {e}",
                    file=sys.stderr,
                    flush=True,
                )
                break

    except Exception as e:
        print(f"Fatal listener error: {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)
        sys.stderr.flush()
    finally:
        for slot in slots.values():
            slot.close()
        os.close(tee_fd)
        handler.close_all()
        if rpmb_handler is not None:
            rpmb_handler.close()
        if args.ready_file and os.path.exists(args.ready_file):
            try:
                os.unlink(args.ready_file)
            except OSError:
                pass
        if args.pidfile and os.path.exists(args.pidfile):
            try:
                os.unlink(args.pidfile)
            except OSError:
                pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
