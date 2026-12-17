// SPDX-License-Identifier: BSD-3-Clause
/*
 * venus_fp_probe.c - Self-contained Goodix GF3626 (/dev/goodix_fp + Netlink)
 * and Qualcomm QSEECOM TEE (/dev/tee0, /dev/teepriv0) diagnostic probe for
 * Xiaomi Mi 11 (venus, M2011K2G).
 *
 * Built as a static arm64 binary (aarch64-linux-gnu-gcc -static) with zero
 * external runtime dependencies.
 */

#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <limits.h>
#include <linux/netlink.h>
#include <linux/tee.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <unistd.h>

#ifndef TEE_IMPL_ID_QSEECOM
#define TEE_IMPL_ID_QSEECOM 5
#endif

/* Goodix GF3626 /dev/goodix_fp ABI matching drivers/input/misc/goodix_fp_spi.c */
#define GF_NETLINK_PROTO_EXPECT 25U
#define GF_NET_EVENT_IRQ        1U
#define GF_IOC_MAGIC            'g'
#define GF_IOC_INIT             _IOR(GF_IOC_MAGIC, 0, uint8_t)
#define GF_IOC_RESET            _IO(GF_IOC_MAGIC, 2)
#define GF_IOC_ENABLE_IRQ       _IO(GF_IOC_MAGIC, 3)
#define GF_IOC_DISABLE_IRQ      _IO(GF_IOC_MAGIC, 4)
#define GF_IOC_ENABLE_POWER     _IO(GF_IOC_MAGIC, 7)
#define GF_IOC_DISABLE_POWER    _IO(GF_IOC_MAGIC, 8)

#define FP_FW_SYSFS "/sys/devices/platform/fingerprint/firmware_name"

static bool read_trimmed_line(const char *path, char *out, size_t cap)
{
	FILE *f = fopen(path, "r");
	if (!f)
		return false;
	if (!fgets(out, (int)cap, f)) {
		fclose(f);
		return false;
	}
	fclose(f);
	size_t n = strlen(out);
	while (n > 0 && (out[n - 1] == '\n' || out[n - 1] == '\r'))
		out[--n] = '\0';
	return true;
}

static const char *tee_impl_name(uint32_t impl_id)
{
	switch (impl_id) {
	case 1: return "OPTEE";
	case 2: return "AMDTEE";
	case 3: return "TSTEE";
	case 4: return "QTEE";
	case TEE_IMPL_ID_QSEECOM: return "QSEECOM";
	default: return "UNKNOWN";
	}
}

static size_t build_nl_reg_msg(uint8_t *buf, size_t cap, uint32_t pid)
{
	size_t need = NLMSG_SPACE(4);

	if (cap < need)
		return 0;
	memset(buf, 0, need);
	struct nlmsghdr *nlh = (struct nlmsghdr *)buf;
	nlh->nlmsg_len = (uint32_t)need;
	nlh->nlmsg_pid = pid;
	return need;
}

static size_t build_qseecom_open_session_buf(uint8_t *buf, size_t cap,
					     uint32_t shm_id, size_t name_len)
{
	size_t need = sizeof(struct tee_ioctl_open_session_arg) +
		      sizeof(struct tee_ioctl_param);

	if (cap < need)
		return 0;
	memset(buf, 0, need);
	struct tee_ioctl_open_session_arg *arg =
		(struct tee_ioctl_open_session_arg *)buf;
	arg->clnt_login = TEE_IOCTL_LOGIN_PUBLIC;
	arg->num_params = 1;
	arg->params[0].attr = TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INPUT;
	arg->params[0].a = 0;
	arg->params[0].b = (uint64_t)name_len;
	arg->params[0].c = (uint64_t)shm_id;
	return need;
}

static size_t build_qseecom_listener_buf(uint8_t *buf, size_t cap,
					 uint32_t listener_id, uint32_t shm_id,
					 size_t shm_size)
{
	size_t need = sizeof(struct tee_ioctl_open_session_arg) +
		      2U * sizeof(struct tee_ioctl_param);

	if (cap < need)
		return 0;
	memset(buf, 0, need);
	struct tee_ioctl_open_session_arg *arg =
		(struct tee_ioctl_open_session_arg *)buf;
	arg->clnt_login = TEE_IOCTL_LOGIN_PUBLIC;
	arg->num_params = 2;
	arg->params[0].attr = TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INPUT;
	arg->params[0].a = (uint64_t)listener_id;
	arg->params[1].attr = TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INOUT;
	arg->params[1].a = 0;
	arg->params[1].b = (uint64_t)shm_size;
	arg->params[1].c = (uint64_t)shm_id;
	return need;
}

static void find_goodix_input_event(char *out, size_t cap)
{
	DIR *d = opendir("/sys/class/input");
	struct dirent *de;

	out[0] = '\0';
	if (!d)
		return;
	while ((de = readdir(d)) != NULL) {
		if (strncmp(de->d_name, "event", 5) != 0)
			continue;
		char p[512], name[128];
		snprintf(p, sizeof(p), "/sys/class/input/%s/device/name", de->d_name);
		if (read_trimmed_line(p, name, sizeof(name)) &&
		    strstr(name, "goodix") != NULL) {
			snprintf(out, cap, "%.64s (%.120s)", de->d_name, name);
			break;
		}
	}
	closedir(d);
}

static int run_inspect(void)
{
	char fw_name[128] = "<unreadable>";
	char ev_name[256] = "";
	bool have_fw_sysfs = read_trimmed_line(FP_FW_SYSFS, fw_name, sizeof(fw_name));

	find_goodix_input_event(ev_name, sizeof(ev_name));
	printf("sysfs firmware_name : %s (%s)\n",
	       have_fw_sysfs ? fw_name : "<missing>", FP_FW_SYSFS);
	printf("mod goodix_fp_spi   : %s\n",
	       access("/sys/module/goodix_fp_spi", F_OK) == 0 ? "loaded" : "not-loaded");
	printf("mod qcom_qseecom    : %s\n",
	       access("/sys/module/qcom_qseecom", F_OK) == 0 ? "loaded" : "not-loaded");
	printf("/dev/goodix_fp      : %s\n",
	       access("/dev/goodix_fp", F_OK) == 0 ? "present" : "missing");
	printf("/dev/tee0           : %s\n",
	       access("/dev/tee0", F_OK) == 0 ? "present" : "missing");
	printf("/dev/teepriv0       : %s\n",
	       access("/dev/teepriv0", F_OK) == 0 ? "present" : "missing");
	printf("uinput-goodix       : %s\n",
	       ev_name[0] ? ev_name : "not detected");
	printf("/lib/firmware/goodixfp.mdt : %s\n",
	       access("/lib/firmware/goodixfp.mdt", F_OK) == 0 ? "present" : "missing");
	printf("/lib/firmware/goodixfp.b00 : %s\n",
	       access("/lib/firmware/goodixfp.b00", F_OK) == 0 ? "present" : "missing");
	printf("/lib/firmware/goodixfp.b01 : %s\n",
	       access("/lib/firmware/goodixfp.b01", F_OK) == 0 ? "present" : "missing");
	printf("/lib/firmware/goodixfp.mbn : %s\n",
	       access("/lib/firmware/goodixfp.mbn", F_OK) == 0 ? "present" : "missing");
	printf("/lib/firmware/gfenu.mdt    : %s\n",
	       access("/lib/firmware/gfenu.mdt", F_OK) == 0 ? "present" : "missing");
	printf("/lib/firmware/gfenu.mbn    : %s\n",
	       access("/lib/firmware/gfenu.mbn", F_OK) == 0 ? "present" : "missing");
	printf("fprintd-list        : %s\n",
	       access("/usr/bin/fprintd-list", X_OK) == 0 ? "installed" : "missing");
	printf("fprintd daemon      : %s\n",
	       access("/usr/libexec/fprintd", X_OK) == 0 ? "installed" : "missing");
	return 0;
}

static int run_probe_dev(int wait_irq_ms)
{
	int fd = open("/dev/goodix_fp", O_RDWR);
	if (fd < 0) {
		perror("open(/dev/goodix_fp)");
		return 1;
	}

	/*
	 * goodix_fp_spi.c rejects every ioctl except GF_IOC_ENABLE_POWER and
	 * GF_IOC_DISABLE_POWER with -ENODEV while device_available is false.
	 */
	if (ioctl(fd, GF_IOC_ENABLE_POWER) < 0) {
		perror("ioctl(GF_IOC_ENABLE_POWER)");
		close(fd);
		return 1;
	}

	uint8_t nl_proto = 0;
	if (ioctl(fd, GF_IOC_INIT, &nl_proto) < 0) {
		perror("ioctl(GF_IOC_INIT)");
		ioctl(fd, GF_IOC_DISABLE_POWER);
		close(fd);
		return 1;
	}
	printf("GF_IOC_INIT: netlink_proto=%u (expected %u)\n",
	       nl_proto, GF_NETLINK_PROTO_EXPECT);

	int nlsock = socket(AF_NETLINK, SOCK_RAW, nl_proto);
	if (nlsock < 0) {
		perror("socket(AF_NETLINK)");
		ioctl(fd, GF_IOC_DISABLE_POWER);
		close(fd);
		return 1;
	}

	struct sockaddr_nl src = {
		.nl_family = AF_NETLINK,
		.nl_pid = (uint32_t)getpid(),
	};
	if (bind(nlsock, (struct sockaddr *)&src, sizeof(src)) < 0) {
		perror("bind(AF_NETLINK)");
		close(nlsock);
		ioctl(fd, GF_IOC_DISABLE_POWER);
		close(fd);
		return 1;
	}

	uint8_t reg_pkt[64];
	size_t reg_len = build_nl_reg_msg(reg_pkt, sizeof(reg_pkt), (uint32_t)getpid());
	struct sockaddr_nl dst = { .nl_family = AF_NETLINK, .nl_pid = 0 };
	int rc = 0;
	if (sendto(nlsock, reg_pkt, reg_len, 0, (struct sockaddr *)&dst, sizeof(dst)) < 0) {
		perror("sendto(AF_NETLINK register)");
		rc = 1;
		goto out_nl;
	}

	if (ioctl(fd, GF_IOC_RESET) < 0) {
		perror("ioctl(GF_IOC_RESET)");
		rc = 1;
		goto out_nl;
	}
	if (ioctl(fd, GF_IOC_ENABLE_IRQ) < 0) {
		perror("ioctl(GF_IOC_ENABLE_IRQ)");
		rc = 1;
		goto out_nl;
	}
	printf("GF_IOC_ENABLE_POWER + GF_IOC_INIT + GF_IOC_RESET + GF_IOC_ENABLE_IRQ: OK\n");

	if (wait_irq_ms > 0) {
		struct pollfd pfd = { .fd = nlsock, .events = POLLIN };
		int pr = poll(&pfd, 1, wait_irq_ms);
		if (pr > 0) {
			uint8_t evbuf[64];
			ssize_t n = recv(nlsock, evbuf, sizeof(evbuf), 0);
			if (n >= (ssize_t)NLMSG_HDRLEN + 1) {
				struct nlmsghdr *nlh = (struct nlmsghdr *)evbuf;
				uint8_t ev = ((uint8_t *)NLMSG_DATA(nlh))[0];
				printf("GF Netlink IRQ event=%u (GF_NET_EVENT_IRQ=%u)\n",
				       ev, GF_NET_EVENT_IRQ);
			}
		} else if (pr == 0) {
			printf("No GF Netlink IRQ within %d ms\n", wait_irq_ms);
		} else {
			perror("poll(AF_NETLINK)");
			rc = 1;
		}
	}

	ioctl(fd, GF_IOC_DISABLE_IRQ);
out_nl:
	ioctl(fd, GF_IOC_DISABLE_POWER);
	close(nlsock);
	close(fd);
	return rc;
}

static int run_probe_tee(const char *tee_dev, const char *app_name)
{
	const char *path = tee_dev;
	if (!path)
		path = access("/dev/teepriv0", R_OK | W_OK) == 0 ? "/dev/teepriv0" : "/dev/tee0";

	int fd = open(path, O_RDWR);
	if (fd < 0) {
		perror("open(tee)");
		return 1;
	}

	struct tee_ioctl_version_data ver = { 0 };
	if (ioctl(fd, TEE_IOC_VERSION, &ver) < 0) {
		perror("ioctl(TEE_IOC_VERSION)");
		close(fd);
		return 1;
	}
	printf("TEE %s: impl_id=%u (%s) impl_caps=0x%x gen_caps=0x%x\n",
	       path, ver.impl_id, tee_impl_name(ver.impl_id),
	       ver.impl_caps, ver.gen_caps);

	size_t name_sz = strlen(app_name) + 1U;
	struct tee_ioctl_shm_alloc_data shm_arg = {
		.size = 4096,
		.flags = 0,
	};
	int shm_fd = ioctl(fd, TEE_IOC_SHM_ALLOC, &shm_arg);
	if (shm_fd < 0) {
		perror("ioctl(TEE_IOC_SHM_ALLOC)");
		close(fd);
		return 1;
	}

	void *va = mmap(NULL, (size_t)shm_arg.size, PROT_READ | PROT_WRITE, MAP_SHARED, shm_fd, 0);
	if (va == MAP_FAILED) {
		perror("mmap(tee_shm)");
		close(shm_fd);
		close(fd);
		return 1;
	}
	memset(va, 0, (size_t)shm_arg.size);
	memcpy(va, app_name, name_sz);

	uint8_t sbuf[sizeof(struct tee_ioctl_open_session_arg) + sizeof(struct tee_ioctl_param)];
	size_t slen = build_qseecom_open_session_buf(sbuf, sizeof(sbuf),
						     (uint32_t)shm_arg.id, name_sz);
	struct tee_ioctl_buf_data bd = {
		.buf_ptr = (uint64_t)(uintptr_t)sbuf,
		.buf_len = (uint64_t)slen,
	};

	int rc = 0;
	if (ioctl(fd, TEE_IOC_OPEN_SESSION, &bd) < 0) {
		printf("TEE_IOC_OPEN_SESSION('%s') failed: errno=%d (%s)%s\n",
		       app_name, errno, strerror(errno),
		       errno == ENOENT ? " [stage .mdt+.b* or .mbn under /lib/firmware/]" : "");
		rc = 1;
	} else {
		struct tee_ioctl_open_session_arg *arg =
			(struct tee_ioctl_open_session_arg *)sbuf;
		if (arg->ret != 0) {
			printf("TEE_IOC_OPEN_SESSION('%s') TZ error: ret=0x%x origin=0x%x\n",
			       app_name, arg->ret, arg->ret_origin);
			rc = 1;
		} else {
			printf("TEE_IOC_OPEN_SESSION('%s') OK: session=%u ret=0x%x origin=0x%x\n",
			       app_name, arg->session, arg->ret, arg->ret_origin);
			struct tee_ioctl_close_session_arg carg = { .session = arg->session };
			ioctl(fd, TEE_IOC_CLOSE_SESSION, &carg);
		}
	}

	munmap(va, (size_t)shm_arg.size);
	close(shm_fd);
	close(fd);
	return rc;
}

static int run_self_test(void)
{
	uint8_t nl_pkt[64];
	size_t nl_len = build_nl_reg_msg(nl_pkt, sizeof(nl_pkt), 4242U);
	const struct nlmsghdr *nlh = (const struct nlmsghdr *)nl_pkt;

	if (nl_len == 0 || nlh->nlmsg_pid != 4242U || nlh->nlmsg_len != nl_len) {
		fprintf(stderr, "self-test: netlink registration packet invalid\n");
		return 1;
	}

	uint8_t open_buf[sizeof(struct tee_ioctl_open_session_arg) + sizeof(struct tee_ioctl_param)];
	size_t open_len = build_qseecom_open_session_buf(open_buf, sizeof(open_buf), 7U, 9U);
	const struct tee_ioctl_open_session_arg *arg =
		(const struct tee_ioctl_open_session_arg *)open_buf;
	uint8_t zero_uuid[TEE_IOCTL_UUID_LEN] = { 0 };

	if (open_len != sizeof(open_buf) ||
	    memcmp(arg->uuid, zero_uuid, TEE_IOCTL_UUID_LEN) != 0 ||
	    arg->num_params != 1 ||
	    arg->params[0].attr != TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INPUT ||
	    arg->params[0].b != 9U ||
	    arg->params[0].c != 7U) {
		fprintf(stderr, "self-test: QSEECOM open_session marshaling invalid\n");
		return 1;
	}

	uint8_t lst_buf[sizeof(struct tee_ioctl_open_session_arg) +
			2U * sizeof(struct tee_ioctl_param)];
	size_t lst_len = build_qseecom_listener_buf(lst_buf, sizeof(lst_buf), 2U, 9U, 8192U);
	const struct tee_ioctl_open_session_arg *larg =
		(const struct tee_ioctl_open_session_arg *)lst_buf;

	if (lst_len != sizeof(lst_buf) ||
	    memcmp(larg->uuid, zero_uuid, TEE_IOCTL_UUID_LEN) != 0 ||
	    larg->num_params != 2 ||
	    larg->params[0].attr != TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INPUT ||
	    larg->params[0].a != 2U ||
	    larg->params[1].attr != TEE_IOCTL_PARAM_ATTR_TYPE_MEMREF_INOUT ||
	    larg->params[1].b != 8192U ||
	    larg->params[1].c != 9U) {
		fprintf(stderr, "self-test: QSEECOM listener registration marshaling invalid\n");
		return 1;
	}

	if (_IOC_TYPE(GF_IOC_INIT) != GF_IOC_MAGIC || _IOC_NR(GF_IOC_INIT) != 0 ||
	    _IOC_NR(GF_IOC_ENABLE_POWER) != 7 || _IOC_NR(GF_IOC_RESET) != 2) {
		fprintf(stderr, "self-test: Goodix ioctl encoding mismatch\n");
		return 1;
	}

	puts("venus-fp-probe self-test OK (Goodix ioctl/Netlink + QSEECOM open_session+listener verified)");
	return 0;
}

static bool parse_nonneg_int(const char *s, int *out)
{
	char *end = NULL;
	long val;

	if (!s || !*s || s[0] == '-')
		return false;
	errno = 0;
	val = strtol(s, &end, 10);
	if (errno != 0 || end == s || *end != '\0' || val < 0 || val > INT_MAX)
		return false;
	*out = (int)val;
	return true;
}

static void usage(const char *prog)
{
	fprintf(stderr,
		"Usage: %s [OPTIONS]\n"
		"  --inspect              Inspect /dev/goodix_fp, /dev/tee*, firmware, and fprintd (default)\n"
		"  --probe-dev            Exercise /dev/goodix_fp power/reset/IRQ + Netlink proto 25\n"
		"  --wait-irq-ms MS       Wait MS milliseconds for finger IRQ during --probe-dev (default: 0)\n"
		"  --probe-tee            Query TEE_IOC_VERSION and test TEE_IOC_OPEN_SESSION\n"
		"  --tee-dev PATH         Override TEE device (default: /dev/teepriv0 else /dev/tee0)\n"
		"  --app NAME             QSEE TA app name for --probe-tee (default: goodixfp)\n"
		"  --self-test            Run offline ABI & marshaling self-test\n",
		prog);
}

int main(int argc, char **argv)
{
	bool do_inspect = true;
	bool do_dev = false;
	bool do_tee = false;
	bool do_self_test = false;
	int wait_irq_ms = 0;
	const char *tee_dev = NULL;
	const char *app_name = "goodixfp";

	static const struct option opts[] = {
		{ "inspect", no_argument, NULL, 'i' },
		{ "probe-dev", no_argument, NULL, 'd' },
		{ "wait-irq-ms", required_argument, NULL, 'w' },
		{ "probe-tee", no_argument, NULL, 't' },
		{ "tee-dev", required_argument, NULL, 'D' },
		{ "app", required_argument, NULL, 'a' },
		{ "self-test", no_argument, NULL, 'T' },
		{ "help", no_argument, NULL, 'h' },
		{ NULL, 0, NULL, 0 }
	};

	int opt;
	while ((opt = getopt_long(argc, argv, "idw:tD:a:Th", opts, NULL)) != -1) {
		switch (opt) {
		case 'i': do_inspect = true; break;
		case 'd': do_dev = true; do_inspect = false; break;
		case 'w':
			if (!parse_nonneg_int(optarg, &wait_irq_ms)) {
				fprintf(stderr, "Invalid --wait-irq-ms: %s\n", optarg);
				return 2;
			}
			break;
		case 't': do_tee = true; do_inspect = false; break;
		case 'D': tee_dev = optarg; break;
		case 'a': app_name = optarg; break;
		case 'T': do_self_test = true; break;
		default: usage(argv[0]); return opt == 'h' ? 0 : 2;
		}
	}

	if (do_self_test)
		return run_self_test();

	int rc = 0;
	if (do_inspect)
		rc |= run_inspect();
	if (do_dev)
		rc |= run_probe_dev(wait_irq_ms);
	if (do_tee)
		rc |= run_probe_tee(tee_dev, app_name);
	return rc ? 1 : 0;
}
