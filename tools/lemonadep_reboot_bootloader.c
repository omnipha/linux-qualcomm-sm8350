// SPDX-License-Identifier: BSD-3-Clause
/*
 * Minimal freestanding arm64 helper that invokes sync() followed by
 * reboot(LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2, LINUX_REBOOT_CMD_RESTART2,
 * "bootloader") so BusyBox initramfs and minimal rootfs environments can enter
 * bootloader fastboot (18d1:d00d) via nvmem-reboot-mode without Python or libc.
 */

static inline long raw_syscall4(long num, long a0, long a1, long a2, long a3)
{
	register long x8 __asm__("x8") = num;
	register long x0 __asm__("x0") = a0;
	register long x1 __asm__("x1") = a1;
	register long x2 __asm__("x2") = a2;
	register long x3 __asm__("x3") = a3;

	__asm__ volatile("svc #0"
			 : "+r"(x0)
			 : "r"(x8), "r"(x1), "r"(x2), "r"(x3)
			 : "memory");
	return x0;
}

void _start(void)
{
	/* __NR_sync = 81 */
	raw_syscall4(81, 0, 0, 0, 0);
	/*
	 * __NR_reboot = 142 (arm64)
	 * LINUX_REBOOT_MAGIC1 = 0xfee1dead
	 * LINUX_REBOOT_MAGIC2 = 672274793 (0x28121969)
	 * LINUX_REBOOT_CMD_RESTART2 = 0xa1b2c3d4
	 */
	raw_syscall4(142, 0xfee1deadL, 672274793L, 0xa1b2c3d4L,
		     (long)"bootloader");
	/* __NR_exit_group = 94 */
	raw_syscall4(94, 1, 0, 0, 0);
	for (;;)
		__asm__ volatile("wfi");
}
