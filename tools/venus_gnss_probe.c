// SPDX-License-Identifier: BSD-3-Clause
/*
 * venus_gnss_probe.c - Self-contained QRTR svc=16 (QMI_LOC) initializer and
 * single-client GNSS telemetry/NMEA probe for Xiaomi Mi 11 (venus, SM8350).
 *
 * Built as a static arm64 binary (aarch64-linux-gnu-gcc -static) so:
 *  - venus-remoteproc-init can unlock/configure QMI_LOC atomically before
 *    ModemManager starts (avoiding GeneralError on Location.Setup);
 *  - one AF_QIPCRTR client can RegisterEvents + Start + receive NMEA/SV/position
 *    indications without hitting qmi-proxy's indication-before-response timeout
 *    or qmicli's missing Start across separate invocations.
 */

#define _GNU_SOURCE
#include <endian.h>
#include <errno.h>
#include <getopt.h>
#include <linux/qrtr.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#ifndef AF_QIPCRTR
#define AF_QIPCRTR 42
#endif

#define QMI_LOC_QRTR_SERVICE            16U

#define QMI_CTL_REQ                     0x00U
#define QMI_CTL_RESP                    0x02U
#define QMI_CTL_IND                     0x04U

#define QMI_LOC_REG_EVENTS_REQ          0x0021U
#define QMI_LOC_START_REQ               0x0022U
#define QMI_LOC_STOP_REQ                0x0023U
#define QMI_LOC_EVENT_POS_IND           0x0024U
#define QMI_LOC_EVENT_SV_INFO_IND       0x0025U
#define QMI_LOC_EVENT_NMEA_IND          0x0026U
#define QMI_LOC_INJECT_UTC_TIME_REQ     0x0038U
#define QMI_LOC_SET_ENGINE_LOCK_REQ     0x003AU
#define QMI_LOC_SET_NMEA_TYPES_REQ      0x003EU
#define QMI_LOC_SET_OP_MODE_REQ         0x004AU

#define QMI_TLV_RESULT                  0x02U
#define QMI_LOC_EVENT_MASK_ALL          0x07ULL /* pos | sv | nmea */
#define QMI_LOC_LOCK_NONE               1U
#define QMI_LOC_OP_MODE_STANDALONE      4U
#define QMI_LOC_NMEA_TYPES_ALL          0x0000ffffU

#define MAX_BUF                         4096U

static volatile sig_atomic_t g_stop;

static void handle_signal(int sig)
{
	(void)sig;
	g_stop = 1;
}

static uint16_t get_le16(const uint8_t *p)
{
	return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t get_le32(const uint8_t *p)
{
	return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
	       ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t get_le64(const uint8_t *p)
{
	return (uint64_t)get_le32(p) | ((uint64_t)get_le32(p + 4) << 32);
}

static void put_le16(uint8_t *p, uint16_t v)
{
	p[0] = (uint8_t)(v & 0xffU);
	p[1] = (uint8_t)((v >> 8) & 0xffU);
}

static void put_le32(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)(v & 0xffU);
	p[1] = (uint8_t)((v >> 8) & 0xffU);
	p[2] = (uint8_t)((v >> 16) & 0xffU);
	p[3] = (uint8_t)((v >> 24) & 0xffU);
}

static void put_le64(uint8_t *p, uint64_t v)
{
	put_le32(p, (uint32_t)(v & 0xffffffffU));
	put_le32(p + 4, (uint32_t)(v >> 32));
}

struct qmi_pkt {
	uint8_t buf[MAX_BUF];
	size_t len;
};

static bool qmi_pkt_init(struct qmi_pkt *p, uint16_t txid, uint16_t msg_id)
{
	p->buf[0] = QMI_CTL_REQ;
	put_le16(p->buf + 1, txid);
	put_le16(p->buf + 3, msg_id);
	put_le16(p->buf + 5, 0);
	p->len = 7;
	return true;
}

static bool qmi_pkt_add_tlv(struct qmi_pkt *p, uint8_t type, const void *val, uint16_t vlen)
{
	if (p->len + 3U + vlen > sizeof(p->buf))
		return false;
	p->buf[p->len] = type;
	put_le16(p->buf + p->len + 1, vlen);
	if (vlen > 0)
		memcpy(p->buf + p->len + 3, val, vlen);
	p->len += 3U + vlen;
	put_le16(p->buf + 5, (uint16_t)(p->len - 7U));
	return true;
}

static bool qmi_find_tlv(const uint8_t *tlvs, size_t tlvs_len, uint8_t want_type,
			 const uint8_t **out_val, uint16_t *out_len)
{
	size_t off = 0;

	while (off + 3U <= tlvs_len) {
		uint8_t t = tlvs[off];
		uint16_t l = get_le16(tlvs + off + 1);

		if (off + 3U + l > tlvs_len)
			return false;
		if (t == want_type) {
			*out_val = tlvs + off + 3U;
			*out_len = l;
			return true;
		}
		off += 3U + l;
	}
	return false;
}

static int hex_val(char c)
{
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'A' && c <= 'F')
		return c - 'A' + 10;
	if (c >= 'a' && c <= 'f')
		return c - 'a' + 10;
	return -1;
}

static bool is_valid_nmea_sentence(const char *s, size_t len)
{
	if (len < 6 || s[0] != '$')
		return false;

	const char *star = memchr(s, '*', len);
	if (!star || (size_t)(star - s) + 3U > len)
		return false;

	int hi = hex_val(star[1]);
	int lo = hex_val(star[2]);
	if (hi < 0 || lo < 0)
		return false;

	uint8_t sum = 0;
	for (const char *p = s + 1; p < star; p++)
		sum ^= (uint8_t)*p;

	return sum == (uint8_t)((hi << 4) | lo);
}

/*
 * Mask latitude/longitude fields in $xxGGA, $xxRMC, and $xxGLL sentences
 * so outdoor NMEA captures never leak exact coordinates into issue logs.
 */
static void redact_nmea_coords(const char *s, size_t len, char *out, size_t out_sz)
{
	if (out_sz == 0)
		return;

	int lat_f = -1, ns_f = -1, lon_f = -1, ew_f = -1;
	if (len >= 6 && s[0] == '$') {
		if (memcmp(s + 3, "GGA,", 4) == 0) {
			lat_f = 2; ns_f = 3; lon_f = 4; ew_f = 5;
		} else if (memcmp(s + 3, "RMC,", 4) == 0) {
			lat_f = 3; ns_f = 4; lon_f = 5; ew_f = 6;
		} else if (memcmp(s + 3, "GLL,", 4) == 0) {
			lat_f = 1; ns_f = 2; lon_f = 3; ew_f = 4;
		}
	}

	if (lat_f < 0) {
		size_t n = len < out_sz - 1U ? len : out_sz - 1U;
		memcpy(out, s, n);
		out[n] = '\0';
		return;
	}

	size_t o = 0, i = 0;
	int field = 0;
	while (i < len && o + 1U < out_sz) {
		size_t fstart = i;
		while (i < len && s[i] != ',' && s[i] != '*')
			i++;
		size_t flen = i - fstart;
		const char *rep = NULL;
		if (field == lat_f && flen > 0)
			rep = "<LAT>";
		else if (field == ns_f && flen > 0)
			rep = "<NS>";
		else if (field == lon_f && flen > 0)
			rep = "<LON>";
		else if (field == ew_f && flen > 0)
			rep = "<EW>";

		const char *src = rep ? rep : (s + fstart);
		size_t clen = rep ? strlen(rep) : flen;
		if (o + clen >= out_sz)
			clen = out_sz - 1U - o;
		memcpy(out + o, src, clen);
		o += clen;

		if (i < len && o + 1U < out_sz) {
			out[o++] = s[i];
			if (s[i] == ',')
				field++;
			else
				field = -1; /* checksum tail after '*' verbatim */
			i++;
		}
	}
	out[o] = '\0';
}

static int qrtr_lookup_svc(int sock, uint32_t service, uint32_t *out_node, uint32_t *out_port)
{
	struct sockaddr_qrtr local = { 0 };
	socklen_t slen = sizeof(local);
	struct sockaddr_qrtr ctrl = { 0 };
	struct qrtr_ctrl_pkt req = { 0 };
	struct qrtr_ctrl_pkt resp = { 0 };
	bool found = false;

	if (getsockname(sock, (struct sockaddr *)&local, &slen) < 0)
		return -errno;

	ctrl.sq_family = AF_QIPCRTR;
	ctrl.sq_node = local.sq_node;
	ctrl.sq_port = QRTR_PORT_CTRL;

	req.cmd = htole32(QRTR_TYPE_NEW_LOOKUP);
	req.server.service = htole32(service);

	if (sendto(sock, &req, sizeof(req), 0, (struct sockaddr *)&ctrl, sizeof(ctrl)) < 0)
		return -errno;

	for (;;) {
		struct pollfd pfd = { .fd = sock, .events = POLLIN };
		int pr = poll(&pfd, 1, 2000);
		if (pr <= 0)
			return pr == 0 ? -ETIMEDOUT : -errno;

		ssize_t n = recvfrom(sock, &resp, sizeof(resp), 0, NULL, NULL);
		if (n < (ssize_t)sizeof(resp))
			continue;
		if (le32toh(resp.cmd) != QRTR_TYPE_NEW_SERVER)
			continue;
		if (le32toh(resp.server.service) == 0 &&
		    le32toh(resp.server.node) == 0 &&
		    le32toh(resp.server.port) == 0)
			break;
		if (le32toh(resp.server.service) == service && !found) {
			*out_node = le32toh(resp.server.node);
			*out_port = le32toh(resp.server.port);
			found = true;
		}
	}
	return found ? 0 : -ENOENT;
}

static int qmi_loc_rpc(int sock, uint32_t node, uint32_t port,
		       uint16_t txid, uint16_t msg_id, const struct qmi_pkt *req,
		       bool wait_ind)
{
	struct sockaddr_qrtr dst = {
		.sq_family = AF_QIPCRTR,
		.sq_node = node,
		.sq_port = port,
	};
	bool got_resp = false;
	bool got_ind = !wait_ind;
	int resp_err = -ETIMEDOUT;

	if (sendto(sock, req->buf, req->len, 0, (struct sockaddr *)&dst, sizeof(dst)) < 0)
		return -errno;

	for (int waits = 0; waits < 30 && !(got_resp && got_ind); waits++) {
		struct pollfd pfd = { .fd = sock, .events = POLLIN };
		int timeout_ms = got_resp ? 300 : 2000;
		int pr = poll(&pfd, 1, timeout_ms);
		if (pr <= 0)
			break;

		uint8_t rbuf[MAX_BUF];
		ssize_t n = recvfrom(sock, rbuf, sizeof(rbuf), 0, NULL, NULL);
		if (n < 7)
			continue;
		uint8_t ctrl = rbuf[0];
		uint16_t rmid = get_le16(rbuf + 3);
		uint16_t blen = get_le16(rbuf + 5);
		if (7U + blen > (size_t)n || rmid != msg_id)
			continue;

		const uint8_t *val = NULL;
		uint16_t vlen = 0;

		if (ctrl == QMI_CTL_RESP && get_le16(rbuf + 1) == txid) {
			got_resp = true;
			resp_err = 0;
			if (qmi_find_tlv(rbuf + 7, blen, QMI_TLV_RESULT, &val, &vlen) && vlen >= 4) {
				uint16_t res = get_le16(val);
				uint16_t qerr = get_le16(val + 2);
				if (res != 0) {
					fprintf(stderr, "QMI_LOC 0x%04x resp error res=%u err=0x%04x\n",
						msg_id, res, qerr);
					resp_err = -EIO;
				}
			}
		} else if (ctrl == QMI_CTL_IND && wait_ind) {
			got_ind = true;
			if (qmi_find_tlv(rbuf + 7, blen, 0x01U, &val, &vlen) && vlen >= 4) {
				uint32_t ind_st = get_le32(val);
				if (ind_st != 0) {
					fprintf(stderr, "QMI_LOC 0x%04x ind error status=%u\n",
						msg_id, ind_st);
					return -EIO;
				}
			}
		}
	}
	return got_resp ? resp_err : -ETIMEDOUT;
}

static int send_u32_cmd(int sock, uint32_t node, uint32_t port, uint16_t txid,
			uint16_t msg_id, uint32_t val, bool wait_ind)
{
	struct qmi_pkt req;
	uint8_t le[4];

	put_le32(le, val);
	qmi_pkt_init(&req, txid, msg_id);
	qmi_pkt_add_tlv(&req, 0x01U, le, sizeof(le));
	return qmi_loc_rpc(sock, node, port, txid, msg_id, &req, wait_ind);
}

static int init_qmi_loc(int sock, uint32_t node, uint32_t port, uint16_t *txid)
{
	int rc;

	rc = send_u32_cmd(sock, node, port, (*txid)++, QMI_LOC_SET_ENGINE_LOCK_REQ,
			  QMI_LOC_LOCK_NONE, true);
	if (rc < 0)
		return rc;
	rc = send_u32_cmd(sock, node, port, (*txid)++, QMI_LOC_SET_OP_MODE_REQ,
			  QMI_LOC_OP_MODE_STANDALONE, true);
	if (rc < 0)
		return rc;
	return send_u32_cmd(sock, node, port, (*txid)++, QMI_LOC_SET_NMEA_TYPES_REQ,
			    QMI_LOC_NMEA_TYPES_ALL, true);
}

static int inject_utc_time(int sock, uint32_t node, uint32_t port, uint16_t *txid)
{
	struct timespec ts;
	struct qmi_pkt req;
	uint8_t ms_le[8], unc_le[4];

	if (clock_gettime(CLOCK_REALTIME, &ts) < 0)
		return -errno;
	uint64_t now_ms = (uint64_t)ts.tv_sec * 1000ULL + (uint64_t)(ts.tv_nsec / 1000000L);
	put_le64(ms_le, now_ms);
	put_le32(unc_le, 5000U);
	qmi_pkt_init(&req, *txid, QMI_LOC_INJECT_UTC_TIME_REQ);
	qmi_pkt_add_tlv(&req, 0x01U, ms_le, sizeof(ms_le));
	qmi_pkt_add_tlv(&req, 0x02U, unc_le, sizeof(unc_le));
	return qmi_loc_rpc(sock, node, port, (*txid)++, QMI_LOC_INJECT_UTC_TIME_REQ, &req, true);
}

static int run_self_test(void)
{
	struct qmi_pkt pkt;
	const uint8_t *val = NULL;
	uint16_t vlen = 0;
	uint8_t le[4];

	put_le32(le, QMI_LOC_NMEA_TYPES_ALL);
	qmi_pkt_init(&pkt, 7, QMI_LOC_SET_NMEA_TYPES_REQ);
	if (!qmi_pkt_add_tlv(&pkt, 0x01U, le, sizeof(le)) || pkt.len != 14U)
		return 1;
	if (pkt.buf[0] != QMI_CTL_REQ || get_le16(pkt.buf + 1) != 7U ||
	    get_le16(pkt.buf + 3) != QMI_LOC_SET_NMEA_TYPES_REQ ||
	    get_le16(pkt.buf + 5) != 7U)
		return 1;
	if (!qmi_find_tlv(pkt.buf + 7, pkt.len - 7, 0x01U, &val, &vlen) ||
	    vlen != 4U || get_le32(val) != QMI_LOC_NMEA_TYPES_ALL)
		return 1;

	const char *pstis = "$PSTIS,*61\r\n";
	if (!is_valid_nmea_sentence(pstis, strlen(pstis)))
		return 1;
	if (is_valid_nmea_sentence("$PSTIS,*00\r\n", 12))
		return 1;
	if (is_valid_nmea_sentence("not_nmea", 8))
		return 1;

	const char *gga = "$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47";
	char scrubbed[256];
	redact_nmea_coords(gga, strlen(gga), scrubbed, sizeof(scrubbed));
	if (strstr(scrubbed, "4807.038") != NULL || strstr(scrubbed, "01131.000") != NULL)
		return 1;
	if (strstr(scrubbed, "<LAT>,<NS>,<LON>,<EW>") == NULL)
		return 1;

	printf("venus-gnss-probe: self-test PASS\n");
	return 0;
}

int main(int argc, char **argv)
{
	bool self_test = false;
	bool init_only = false;
	bool do_utc = false;
	bool raw_nmea = false;
	int duration_s = 10;

	static const struct option long_opts[] = {
		{ "self-test", no_argument, NULL, 't' },
		{ "init", no_argument, NULL, 'i' },
		{ "duration", required_argument, NULL, 'd' },
		{ "inject-utc", no_argument, NULL, 'u' },
		{ "raw-nmea", no_argument, NULL, 'r' },
		{ "help", no_argument, NULL, 'h' },
		{ NULL, 0, NULL, 0 }
	};

	for (;;) {
		int c = getopt_long(argc, argv, "tid:urh", long_opts, NULL);
		if (c == -1)
			break;
		switch (c) {
		case 't': self_test = true; break;
		case 'i': init_only = true; break;
		case 'd': {
			char *endp = NULL;
			long v = strtol(optarg, &endp, 10);
			if (!optarg[0] || *endp != '\0' || v < 1 || v > 86400) {
				fprintf(stderr, "invalid --duration: %s\n", optarg);
				return 2;
			}
			duration_s = (int)v;
			break;
		}
		case 'u': do_utc = true; break;
		case 'r': raw_nmea = true; break;
		case 'h':
			printf("Usage: %s [--init] [--duration SECS] [--inject-utc] [--raw-nmea] [--self-test]\n", argv[0]);
			return 0;
		default:
			return 2;
		}
	}

	if (self_test)
		return run_self_test();
	if (duration_s < 1)
		duration_s = 1;

	signal(SIGINT, handle_signal);
	signal(SIGTERM, handle_signal);

	int sock = socket(AF_QIPCRTR, SOCK_DGRAM, 0);
	if (sock < 0) {
		perror("socket(AF_QIPCRTR)");
		return 1;
	}

	uint32_t node = 0, port = 0;
	int rc = qrtr_lookup_svc(sock, QMI_LOC_QRTR_SERVICE, &node, &port);
	if (rc < 0) {
		fprintf(stderr, "QMI_LOC (svc=%u) lookup failed: %s\n",
			QMI_LOC_QRTR_SERVICE, strerror(-rc));
		close(sock);
		return 1;
	}

	uint16_t txid = 1;
	rc = init_qmi_loc(sock, node, port, &txid);
	if (rc < 0) {
		fprintf(stderr, "QMI_LOC init failed: %s\n", strerror(-rc));
		close(sock);
		return 1;
	}
	printf("QMI_LOC %u:%u lock=none mode=standalone nmea=0x%08x\n",
	       node, port, QMI_LOC_NMEA_TYPES_ALL);

	if (init_only) {
		close(sock);
		return 0;
	}

	if (do_utc) {
		rc = inject_utc_time(sock, node, port, &txid);
		if (rc < 0)
			fprintf(stderr, "QMI_LOC UTC inject failed: %s\n", strerror(-rc));
	}

	struct qmi_pkt req;
	uint8_t mask_le[8];
	put_le64(mask_le, QMI_LOC_EVENT_MASK_ALL);
	qmi_pkt_init(&req, txid, QMI_LOC_REG_EVENTS_REQ);
	qmi_pkt_add_tlv(&req, 0x01U, mask_le, sizeof(mask_le));
	rc = qmi_loc_rpc(sock, node, port, txid++, QMI_LOC_REG_EVENTS_REQ, &req, false);
	if (rc < 0) {
		fprintf(stderr, "QMI_LOC REG_EVENTS failed: %s\n", strerror(-rc));
		close(sock);
		return 1;
	}

	uint8_t sess = 0, rec_le[4], inter_le[4], intv_le[4];
	put_le32(rec_le, 1U);     /* PERIODIC */
	put_le32(inter_le, 1U);   /* ENABLE intermediate position reports */
	put_le32(intv_le, 1000U); /* 1000 ms */
	qmi_pkt_init(&req, txid, QMI_LOC_START_REQ);
	qmi_pkt_add_tlv(&req, 0x01U, &sess, 1);
	qmi_pkt_add_tlv(&req, 0x10U, rec_le, 4);
	qmi_pkt_add_tlv(&req, 0x12U, inter_le, 4);
	qmi_pkt_add_tlv(&req, 0x13U, intv_le, 4);
	rc = qmi_loc_rpc(sock, node, port, txid++, QMI_LOC_START_REQ, &req, false);
	if (rc < 0) {
		fprintf(stderr, "QMI_LOC START failed: %s\n", strerror(-rc));
		close(sock);
		return 1;
	}
	printf("QMI_LOC session=0 started (duration=%ds)\n", duration_s);
	fflush(stdout);

	struct timespec t0, now;
	clock_gettime(CLOCK_MONOTONIC, &t0);
	unsigned int pos_cnt = 0, sv_cnt = 0, nmea_cnt = 0;

	while (!g_stop) {
		clock_gettime(CLOCK_MONOTONIC, &now);
		long elapsed_ms = (now.tv_sec - t0.tv_sec) * 1000L +
				  (now.tv_nsec - t0.tv_nsec) / 1000000L;
		long rem_ms = (long)duration_s * 1000L - elapsed_ms;
		if (rem_ms <= 0)
			break;

		struct pollfd pfd = { .fd = sock, .events = POLLIN };
		int pr = poll(&pfd, 1, (int)(rem_ms > 1000L ? 1000L : rem_ms));
		if (pr <= 0)
			continue;

		uint8_t rbuf[MAX_BUF];
		ssize_t n = recvfrom(sock, rbuf, sizeof(rbuf), 0, NULL, NULL);
		if (n < 7 || rbuf[0] != QMI_CTL_IND)
			continue;
		uint16_t mid = get_le16(rbuf + 3);
		uint16_t blen = get_le16(rbuf + 5);
		if (7U + blen > (size_t)n)
			continue;

		const uint8_t *val = NULL;
		uint16_t vlen = 0;
		if (mid == QMI_LOC_EVENT_NMEA_IND &&
		    qmi_find_tlv(rbuf + 7, blen, 0x01U, &val, &vlen) && vlen > 0) {
			nmea_cnt++;
			size_t slen = vlen;
			while (slen > 0 && (val[slen - 1] == '\r' || val[slen - 1] == '\n' || val[slen - 1] == '\0'))
				slen--;
			if (raw_nmea) {
				printf("NMEA: %.*s\n", (int)slen, (const char *)val);
			} else {
				char scrubbed[512];
				redact_nmea_coords((const char *)val, slen, scrubbed, sizeof(scrubbed));
				printf("NMEA: %s\n", scrubbed);
			}
			fflush(stdout);
		} else if (mid == QMI_LOC_EVENT_SV_INFO_IND) {
			sv_cnt++;
			uint8_t nsv = 0;
			if (qmi_find_tlv(rbuf + 7, blen, 0x10U, &val, &vlen) && vlen >= 1)
				nsv = val[0];
			printf("SV_INFO: sv_list_len=%u\n", nsv);
			fflush(stdout);
		} else if (mid == QMI_LOC_EVENT_POS_IND) {
			pos_cnt++;
			uint32_t st = 0xffU;
			uint64_t clk = 0;
			if (qmi_find_tlv(rbuf + 7, blen, 0x01U, &val, &vlen) && vlen >= 4)
				st = get_le32(val);
			if (qmi_find_tlv(rbuf + 7, blen, 0x3fU, &val, &vlen) && vlen >= 8)
				clk = get_le64(val);
			printf("POS #%u: status=%u (%s) xo_ticks=%llu\n",
			       pos_cnt, st,
			       st == 0 ? "SUCCESS" : (st == 1 ? "IN_PROGRESS" : "OTHER"),
			       (unsigned long long)clk);
			fflush(stdout);
		}
	}

	qmi_pkt_init(&req, txid, QMI_LOC_STOP_REQ);
	qmi_pkt_add_tlv(&req, 0x01U, &sess, 1);
	(void)qmi_loc_rpc(sock, node, port, txid++, QMI_LOC_STOP_REQ, &req, false);

	printf("SUMMARY: pos=%u sv=%u nmea=%u\n", pos_cnt, sv_cnt, nmea_cnt);
	close(sock);
	return 0;
}
