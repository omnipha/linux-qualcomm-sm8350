// SPDX-License-Identifier: BSD-3-Clause
/*
 * venus_ssc_probe.c - Self-contained QRTR svc=400 (Snapdragon Sensor Core)
 * discovery, attribute query, and streaming probe for Xiaomi Mi 11 (venus).
 *
 * Built as a static arm64 binary (aarch64-linux-gnu-gcc -static) with zero
 * external library dependencies so it can test SLPI sensors over AF_QIPCRTR
 * even when Debian trixie iio-sensor-proxy is built without libssc.
 */

#define _GNU_SOURCE
#include <errno.h>
#include <getopt.h>
#include <linux/qrtr.h>
#include <poll.h>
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

#define SSC_QRTR_SERVICE        400U
#define QMI_CTL_REQ             0x00U
#define QMI_CTL_RESP            0x02U
#define QMI_CTL_IND             0x04U
#define QMI_MSG_SNS_CLIENT_REQ  0x0020U

#define QMI_TLV_PAYLOAD         0x01U
#define QMI_TLV_RESULT          0x02U
#define QMI_TLV_IND_PAYLOAD     0x02U
#define QMI_TLV_CLIENT_ID       0x10U

#define SNS_STD_MSGID_ATTR_REQ          1U
#define SNS_STD_MSGID_ATTR_EVENT        128U
#define SNS_SUID_MSGID_REQ              512U
#define SNS_SUID_MSGID_EVENT            768U
#define SNS_STD_SENSOR_MSGID_CONFIG     513U
#define SNS_STD_SENSOR_MSGID_ON_CHANGE  514U
#define SNS_STD_SENSOR_MSGID_EVENT      1025U

#define SNS_ATTR_ID_NAME        0
#define SNS_ATTR_ID_VENDOR      1
#define SNS_ATTR_ID_TYPE        2
#define SNS_ATTR_ID_AVAILABLE   4
#define SNS_ATTR_ID_RATES       6
#define SNS_ATTR_ID_STREAM_TYPE 11

#define PB_WT_VARINT            0U
#define PB_WT_64BIT             1U
#define PB_WT_BYTES             2U
#define PB_WT_32BIT             5U

#define MAX_SUIDS               8
#define MAX_BUF                 8192

struct suid {
	uint64_t low;
	uint64_t high;
};

struct pb_buf {
	uint8_t *data;
	size_t len;
	size_t cap;
	bool oom;
};

static const struct suid SUID_LOOKUP = {
	0xababababababababULL,
	0xababababababababULL,
};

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

static void pb_append(struct pb_buf *b, const void *src, size_t n)
{
	if (b->oom || b->len + n > b->cap) {
		b->oom = true;
		return;
	}
	if (n > 0)
		memcpy(b->data + b->len, src, n);
	b->len += n;
}

static void pb_varint(struct pb_buf *b, uint64_t v)
{
	uint8_t tmp[10];
	size_t i = 0;

	do {
		uint8_t byte = (uint8_t)(v & 0x7fU);
		v >>= 7;
		if (v)
			byte |= 0x80U;
		tmp[i++] = byte;
	} while (v && i < sizeof(tmp));
	pb_append(b, tmp, i);
}

static void pb_tag(struct pb_buf *b, uint32_t field, uint32_t wt)
{
	pb_varint(b, ((uint64_t)field << 3) | wt);
}

static void pb_f_varint(struct pb_buf *b, uint32_t field, uint64_t v)
{
	pb_tag(b, field, PB_WT_VARINT);
	pb_varint(b, v);
}

static void pb_f_fixed32(struct pb_buf *b, uint32_t field, uint32_t v)
{
	uint8_t tmp[4];

	put_le32(tmp, v);
	pb_tag(b, field, PB_WT_32BIT);
	pb_append(b, tmp, sizeof(tmp));
}

static void pb_f_float(struct pb_buf *b, uint32_t field, float f)
{
	uint32_t bits = 0;

	memcpy(&bits, &f, sizeof(bits));
	pb_f_fixed32(b, field, bits);
}

static void pb_f_fixed64(struct pb_buf *b, uint32_t field, uint64_t v)
{
	uint8_t tmp[8];

	put_le64(tmp, v);
	pb_tag(b, field, PB_WT_64BIT);
	pb_append(b, tmp, sizeof(tmp));
}

static void pb_f_bytes(struct pb_buf *b, uint32_t field, const void *d, size_t n)
{
	pb_tag(b, field, PB_WT_BYTES);
	pb_varint(b, n);
	pb_append(b, d, n);
}

static bool pb_read_varint(const uint8_t *buf, size_t len, size_t *off, uint64_t *out)
{
	uint64_t val = 0;
	unsigned int shift = 0;

	while (*off < len && shift < 64) {
		uint8_t byte = buf[(*off)++];

		val |= (uint64_t)(byte & 0x7fU) << shift;
		if ((byte & 0x80U) == 0) {
			*out = val;
			return true;
		}
		shift += 7;
	}
	return false;
}

static bool pb_read_field(const uint8_t *buf, size_t len, size_t *off,
			  uint32_t *field, uint32_t *wt,
			  uint64_t *uval, const uint8_t **bptr, size_t *blen)
{
	uint64_t tag = 0;

	if (*off >= len)
		return false;
	if (!pb_read_varint(buf, len, off, &tag))
		return false;

	*field = (uint32_t)(tag >> 3);
	*wt = (uint32_t)(tag & 7U);
	*uval = 0;
	*bptr = NULL;
	*blen = 0;

	switch (*wt) {
	case PB_WT_VARINT:
		return pb_read_varint(buf, len, off, uval);
	case PB_WT_64BIT:
		if (*off + 8 > len)
			return false;
		*uval = get_le64(buf + *off);
		*off += 8;
		return true;
	case PB_WT_BYTES: {
		uint64_t n = 0;

		if (!pb_read_varint(buf, len, off, &n))
			return false;
		if (n > len - *off)
			return false;
		*bptr = buf + *off;
		*blen = (size_t)n;
		*off += (size_t)n;
		return true;
	}
	case PB_WT_32BIT:
		if (*off + 4 > len)
			return false;
		*uval = get_le32(buf + *off);
		*off += 4;
		return true;
	default:
		return false;
	}
}

static void encode_suid(struct pb_buf *b, const struct suid *s)
{
	pb_f_fixed64(b, 1, s->low);
	pb_f_fixed64(b, 2, s->high);
}

static size_t build_client_req_pb(uint8_t *out, size_t cap,
				  const struct suid *target, uint32_t msg_id,
				  const uint8_t *inner_pb, size_t inner_len)
{
	uint8_t suid_raw[32];
	uint8_t susp_raw[16];
	uint8_t batch_raw[16];
	uint8_t std_raw[256];
	struct pb_buf b_suid = { suid_raw, 0, sizeof(suid_raw), false };
	struct pb_buf b_susp = { susp_raw, 0, sizeof(susp_raw), false };
	struct pb_buf b_batch = { batch_raw, 0, sizeof(batch_raw), false };
	struct pb_buf b_std = { std_raw, 0, sizeof(std_raw), false };
	struct pb_buf b_top = { out, 0, cap, false };

	encode_suid(&b_suid, target);
	pb_f_varint(&b_susp, 1, 0); /* SNS_STD_CLIENT_PROCESSOR_APSS */
	pb_f_varint(&b_susp, 2, 0); /* SNS_CLIENT_DELIVERY_WAKEUP */

	pb_f_fixed32(&b_batch, 1, 0);
	pb_f_fixed32(&b_batch, 2, 0);
	pb_f_bytes(&b_std, 1, b_batch.data, b_batch.len);
	if (inner_pb && inner_len > 0)
		pb_f_bytes(&b_std, 2, inner_pb, inner_len);

	pb_f_bytes(&b_top, 1, b_suid.data, b_suid.len);
	pb_f_fixed32(&b_top, 2, msg_id);
	pb_f_bytes(&b_top, 3, b_susp.data, b_susp.len);
	pb_f_bytes(&b_top, 4, b_std.data, b_std.len);

	if (b_suid.oom || b_susp.oom || b_batch.oom || b_std.oom || b_top.oom)
		return 0;
	return b_top.len;
}

static size_t build_qmi_sns_req(uint8_t *pkt, size_t cap, uint16_t txn_id,
				const uint8_t *pb, size_t pb_len)
{
	size_t tlv_val_len = 2 + pb_len;
	size_t body_len = 3 + tlv_val_len;
	size_t total = 7 + body_len;

	if (total > cap)
		return 0;

	pkt[0] = QMI_CTL_REQ;
	put_le16(pkt + 1, txn_id);
	put_le16(pkt + 3, QMI_MSG_SNS_CLIENT_REQ);
	put_le16(pkt + 5, (uint16_t)body_len);

	pkt[7] = QMI_TLV_PAYLOAD;
	put_le16(pkt + 8, (uint16_t)tlv_val_len);
	put_le16(pkt + 10, (uint16_t)pb_len);
	memcpy(pkt + 12, pb, pb_len);
	return total;
}

static bool parse_suid(const uint8_t *buf, size_t len, struct suid *s)
{
	size_t off = 0;
	uint32_t f, wt;
	uint64_t uval;
	const uint8_t *bp;
	size_t bl;
	bool got_l = false, got_h = false;

	while (pb_read_field(buf, len, &off, &f, &wt, &uval, &bp, &bl)) {
		if (f == 1 && (wt == PB_WT_64BIT || wt == PB_WT_VARINT)) {
			s->low = uval;
			got_l = true;
		} else if (f == 2 && (wt == PB_WT_64BIT || wt == PB_WT_VARINT)) {
			s->high = uval;
			got_h = true;
		}
	}
	return got_l && got_h;
}

static void decode_suid_event(const uint8_t *buf, size_t len,
			      char *dtype_out, size_t dtype_cap,
			      struct suid *suids, size_t *nsuids, size_t max_suids)
{
	size_t off = 0;
	uint32_t f, wt;
	uint64_t uval;
	const uint8_t *bp;
	size_t bl;

	*nsuids = 0;
	if (dtype_cap > 0)
		dtype_out[0] = '\0';

	while (pb_read_field(buf, len, &off, &f, &wt, &uval, &bp, &bl)) {
		if (f == 1 && wt == PB_WT_BYTES && dtype_cap > 0) {
			size_t n = bl < dtype_cap - 1 ? bl : dtype_cap - 1;
			memcpy(dtype_out, bp, n);
			dtype_out[n] = '\0';
		} else if (f == 2 && wt == PB_WT_BYTES && *nsuids < max_suids) {
			if (parse_suid(bp, bl, &suids[*nsuids]))
				(*nsuids)++;
		}
	}
}

static void print_attr_value(const uint8_t *buf, size_t len)
{
	size_t off = 0;
	uint32_t f, wt;
	uint64_t uval;
	const uint8_t *bp;
	size_t bl;
	bool first = true;

	while (pb_read_field(buf, len, &off, &f, &wt, &uval, &bp, &bl)) {
		if (f != 1 || wt != PB_WT_BYTES)
			continue;
		size_t voff = 0;
		uint32_t vf, vwt;
		uint64_t vu;
		const uint8_t *vbp;
		size_t vbl;

		if (!first)
			printf(", ");
		first = false;

		while (pb_read_field(bp, bl, &voff, &vf, &vwt, &vu, &vbp, &vbl)) {
			if (vf == 2 && vwt == PB_WT_BYTES) {
				printf("\"%.*s\"", (int)vbl, (const char *)vbp);
			} else if (vf == 3 && vwt == PB_WT_32BIT) {
				float fv = 0.0f;
				uint32_t bits = (uint32_t)vu;
				memcpy(&fv, &bits, sizeof(fv));
				printf("%.4g", fv);
			} else if (vf == 4 && vwt == PB_WT_VARINT) {
				int64_t sv = (int64_t)((vu >> 1) ^ (uint64_t)-(int64_t)(vu & 1U));
				printf("%lld", (long long)sv);
			} else if (vf == 5 && vwt == PB_WT_VARINT) {
				printf("%s", vu ? "true" : "false");
			}
		}
	}
}

static void decode_attr_event(const uint8_t *buf, size_t len)
{
	size_t off = 0;
	uint32_t f, wt;
	uint64_t uval;
	const uint8_t *bp;
	size_t bl;

	while (pb_read_field(buf, len, &off, &f, &wt, &uval, &bp, &bl)) {
		if (f != 1 || wt != PB_WT_BYTES)
			continue;
		size_t aoff = 0;
		uint32_t af, awt;
		uint64_t au;
		const uint8_t *abp;
		size_t abl;
		int32_t attr_id = -1;
		const uint8_t *val_buf = NULL;
		size_t val_len = 0;

		while (pb_read_field(bp, bl, &aoff, &af, &awt, &au, &abp, &abl)) {
			if (af == 1 && awt == PB_WT_VARINT)
				attr_id = (int32_t)au;
			else if (af == 2 && awt == PB_WT_BYTES) {
				val_buf = abp;
				val_len = abl;
			}
		}
		if (val_buf) {
			const char *label = NULL;

			switch (attr_id) {
			case SNS_ATTR_ID_NAME: label = "name"; break;
			case SNS_ATTR_ID_TYPE: label = "type"; break;
			case SNS_ATTR_ID_VENDOR: label = "vendor"; break;
			case SNS_ATTR_ID_AVAILABLE: label = "available"; break;
			case SNS_ATTR_ID_RATES: label = "rates"; break;
			case SNS_ATTR_ID_STREAM_TYPE: label = "stream_type"; break;
			default: break;
			}
			if (label) {
				printf("    attr[%s]=", label);
				print_attr_value(val_buf, val_len);
				putchar('\n');
			}
		}
	}
}

static size_t decode_sensor_event(const uint8_t *buf, size_t len,
				  float *vals, size_t max_vals, uint32_t *status_out)
{
	size_t off = 0, count = 0;
	uint32_t f, wt;
	uint64_t uval;
	const uint8_t *bp;
	size_t bl;

	*status_out = 0;
	while (pb_read_field(buf, len, &off, &f, &wt, &uval, &bp, &bl)) {
		if (f == 1 && wt == PB_WT_32BIT && count < max_vals) {
			uint32_t bits = (uint32_t)uval;
			memcpy(&vals[count++], &bits, sizeof(float));
		} else if (f == 1 && wt == PB_WT_BYTES) {
			for (size_t i = 0; i + 4 <= bl && count < max_vals; i += 4) {
				uint32_t bits = get_le32(bp + i);
				memcpy(&vals[count++], &bits, sizeof(float));
			}
		} else if (f == 2 && wt == PB_WT_VARINT) {
			*status_out = (uint32_t)uval;
		}
	}
	return count;
}

static bool qmi_find_tlv(const uint8_t *body, size_t body_len, uint8_t tag,
			 const uint8_t **val, uint16_t *vlen)
{
	size_t off = 0;

	while (off + 3 <= body_len) {
		uint8_t t = body[off];
		uint16_t l = get_le16(body + off + 1);

		if (off + 3 + l > body_len)
			return false;
		if (t == tag) {
			*val = body + off + 3;
			*vlen = l;
			return true;
		}
		off += 3 + l;
	}
	return false;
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

static int send_ssc_request(int sock, uint32_t node, uint32_t port, uint16_t txn_id,
			    const struct suid *target, uint32_t msg_id,
			    const uint8_t *inner_pb, size_t inner_len,
			    uint64_t *client_id_out)
{
	uint8_t pb[512];
	uint8_t pkt[600];
	size_t pb_len = build_client_req_pb(pb, sizeof(pb), target, msg_id, inner_pb, inner_len);
	size_t pkt_len = build_qmi_sns_req(pkt, sizeof(pkt), txn_id, pb, pb_len);
	struct sockaddr_qrtr dst = {
		.sq_family = AF_QIPCRTR,
		.sq_node = node,
		.sq_port = port,
	};

	if (pb_len == 0 || pkt_len == 0)
		return -EMSGSIZE;

	if (sendto(sock, pkt, pkt_len, 0, (struct sockaddr *)&dst, sizeof(dst)) < 0)
		return -errno;

	struct pollfd pfd = { .fd = sock, .events = POLLIN };
	int pr = poll(&pfd, 1, 2000);
	if (pr <= 0)
		return pr == 0 ? -ETIMEDOUT : -errno;

	uint8_t rbuf[MAX_BUF];
	ssize_t n = recvfrom(sock, rbuf, sizeof(rbuf), 0, NULL, NULL);
	if (n < 7)
		return -EPROTO;

	if (rbuf[0] == QMI_CTL_RESP && get_le16(rbuf + 3) == QMI_MSG_SNS_CLIENT_REQ) {
		uint16_t blen = get_le16(rbuf + 5);
		const uint8_t *val = NULL;
		uint16_t vlen = 0;

		if (7U + blen > (size_t)n)
			return -EPROTO;
		if (qmi_find_tlv(rbuf + 7, blen, QMI_TLV_RESULT, &val, &vlen) && vlen >= 4) {
			uint16_t res = get_le16(val);
			uint16_t err = get_le16(val + 2);
			if (res != 0) {
				fprintf(stderr, "QMI SNS error: result=%u error=0x%04x\n", res, err);
				return -EIO;
			}
		}
		if (client_id_out &&
		    qmi_find_tlv(rbuf + 7, blen, QMI_TLV_CLIENT_ID, &val, &vlen) && vlen >= 8)
			*client_id_out = get_le64(val);
	}
	return 0;
}

static bool recv_ssc_ind_event(int sock, int timeout_ms,
			       struct suid *src_suid, uint32_t *ev_msg_id,
			       uint64_t *ev_ts, uint8_t *ev_payload, size_t *ev_plen,
			       size_t ev_pcap)
{
	struct pollfd pfd = { .fd = sock, .events = POLLIN };

	while (poll(&pfd, 1, timeout_ms) > 0) {
		uint8_t rbuf[MAX_BUF];
		ssize_t n = recvfrom(sock, rbuf, sizeof(rbuf), 0, NULL, NULL);

		if (n < 7 || rbuf[0] != QMI_CTL_IND)
			continue;
		uint16_t blen = get_le16(rbuf + 5);
		if (7U + blen > (size_t)n)
			continue;

		const uint8_t *val = NULL;
		uint16_t vlen = 0;
		if (!qmi_find_tlv(rbuf + 7, blen, QMI_TLV_IND_PAYLOAD, &val, &vlen) || vlen < 2)
			continue;

		uint16_t pblen = get_le16(val);
		if (2U + pblen > vlen)
			continue;
		const uint8_t *pb = val + 2;

		size_t off = 0;
		uint32_t f, wt;
		uint64_t uval;
		const uint8_t *bp;
		size_t bl;
		bool got_event = false;

		while (pb_read_field(pb, pblen, &off, &f, &wt, &uval, &bp, &bl)) {
			if (f == 1 && wt == PB_WT_BYTES && src_suid) {
				parse_suid(bp, bl, src_suid);
			} else if (f == 2 && wt == PB_WT_BYTES && !got_event) {
				size_t eoff = 0;
				uint32_t ef, ewt;
				uint64_t eu;
				const uint8_t *ebp;
				size_t ebl;

				*ev_msg_id = 0;
				*ev_ts = 0;
				*ev_plen = 0;
				while (pb_read_field(bp, bl, &eoff, &ef, &ewt, &eu, &ebp, &ebl)) {
					if (ef == 1 && (ewt == PB_WT_32BIT || ewt == PB_WT_VARINT))
						*ev_msg_id = (uint32_t)eu;
					else if (ef == 2 && (ewt == PB_WT_64BIT || ewt == PB_WT_VARINT))
						*ev_ts = eu;
					else if (ef == 3 && ewt == PB_WT_BYTES) {
						size_t cp = ebl < ev_pcap ? ebl : ev_pcap;
						memcpy(ev_payload, ebp, cp);
						*ev_plen = cp;
					}
				}
				got_event = true;
			}
		}
		if (got_event)
			return true;
	}
	return false;
}

static size_t lookup_data_type_suids(int sock, uint32_t node, uint32_t port,
				     uint16_t txn_id, const char *dtype,
				     struct suid *suids, size_t max_suids)
{
	uint8_t req_pb[128];
	struct pb_buf b = { req_pb, 0, sizeof(req_pb), false };
	uint64_t cid = 0;

	pb_f_bytes(&b, 1, dtype, strlen(dtype));
	pb_f_varint(&b, 2, 0);
	pb_f_varint(&b, 3, 1);
	if (b.oom)
		return 0;

	if (send_ssc_request(sock, node, port, txn_id, &SUID_LOOKUP,
			     SNS_SUID_MSGID_REQ, b.data, b.len, &cid) < 0)
		return 0;

	struct suid src = { 0 };
	uint32_t mid = 0;
	uint64_t ts = 0;
	uint8_t payload[512];
	size_t plen = 0;
	if (!recv_ssc_ind_event(sock, 1000, &src, &mid, &ts, payload, &plen, sizeof(payload)))
		return 0;
	if (mid != SNS_SUID_MSGID_EVENT)
		return 0;

	char got_dtype[64];
	size_t count = 0;
	decode_suid_event(payload, plen, got_dtype, sizeof(got_dtype), suids, &count, max_suids);
	return count;
}

static int run_self_test(void)
{
	uint8_t pb[256];
	uint8_t pkt[300];
	uint8_t suid_req[64];
	struct pb_buf b = { suid_req, 0, sizeof(suid_req), false };

	pb_f_bytes(&b, 1, "accel", 5);
	pb_f_varint(&b, 3, 1);
	size_t pb_len = build_client_req_pb(pb, sizeof(pb), &SUID_LOOKUP,
					    SNS_SUID_MSGID_REQ, b.data, b.len);
	size_t pkt_len = build_qmi_sns_req(pkt, sizeof(pkt), 7, pb, pb_len);
	if (pb_len == 0 || pkt_len < 12 || pkt[0] != QMI_CTL_REQ ||
	    get_le16(pkt + 1) != 7 || get_le16(pkt + 3) != QMI_MSG_SNS_CLIENT_REQ) {
		fprintf(stderr, "self-test: request encoding failed\n");
		return 1;
	}

	/* Verify synthetic sns_std_sensor_event packed float decode: {1.5f, -2.25f, 9.81f}, status=3 */
	uint8_t ev_buf[64];
	struct pb_buf eb = { ev_buf, 0, sizeof(ev_buf), false };
	uint8_t packed[12];
	float ref[3] = { 1.5f, -2.25f, 9.81f };
	for (size_t i = 0; i < 3; i++) {
		uint32_t bits = 0;
		memcpy(&bits, &ref[i], sizeof(bits));
		put_le32(packed + i * 4, bits);
	}
	pb_f_bytes(&eb, 1, packed, sizeof(packed));
	pb_f_varint(&eb, 2, 3);

	float out[4] = { 0 };
	uint32_t status = 0;
	size_t cnt = decode_sensor_event(eb.data, eb.len, out, 4, &status);
	if (cnt != 3 || status != 3 || out[0] != 1.5f || out[1] != -2.25f) {
		fprintf(stderr, "self-test: sensor event decode mismatch (cnt=%zu status=%u)\n",
			cnt, status);
		return 1;
	}

	/* Verify synthetic sns_suid_event encode/decode round-trip */
	uint8_t suid_ev[64], sraw[24];
	struct pb_buf sb = { sraw, 0, sizeof(sraw), false };
	struct pb_buf seb = { suid_ev, 0, sizeof(suid_ev), false };
	const struct suid expect_suid = { 0x1122334455667788ULL, 0x99aabbccddeeff00ULL };
	encode_suid(&sb, &expect_suid);
	pb_f_bytes(&seb, 1, "accel", 5);
	pb_f_bytes(&seb, 2, sb.data, sb.len);

	char dtype[32];
	struct suid got_suids[2];
	size_t nsuids = 0;
	decode_suid_event(seb.data, seb.len, dtype, sizeof(dtype), got_suids, &nsuids, 2);
	if (nsuids != 1 || strcmp(dtype, "accel") != 0 ||
	    got_suids[0].low != expect_suid.low || got_suids[0].high != expect_suid.high) {
		fprintf(stderr, "self-test: SUID decode mismatch\n");
		return 1;
	}

	puts("venus-ssc-probe self-test OK (QMI/protobuf SSC encode+decode verified)");
	return 0;
}

static void usage(const char *prog)
{
	fprintf(stderr,
		"Usage: %s [OPTIONS]\n"
		"  --list                 Query QRTR svc=400 SUIDs and attributes (default)\n"
		"  --stream TYPE          Stream sensor samples (e.g. accel, gyro, ambient_light)\n"
		"  --rate HZ              Sample rate in Hz for streaming (default: 10)\n"
		"  --count N              Number of samples to read before exit (default: 10)\n"
		"  --timeout SEC          Stream wait timeout in seconds (default: 5)\n"
		"  --node N --port P      Override QRTR lookup node/port\n"
		"  --self-test            Run offline QMI/protobuf encode+decode self-test\n",
		prog);
}

int main(int argc, char **argv)
{
	bool do_self_test = false;
	const char *stream_type = NULL;
	float rate_hz = 10.0f;
	unsigned int count = 10;
	int timeout_sec = 5;
	uint32_t node = 0, port = 0;
	bool have_addr = false;

	static const struct option opts[] = {
		{ "list", no_argument, NULL, 'l' },
		{ "stream", required_argument, NULL, 's' },
		{ "rate", required_argument, NULL, 'r' },
		{ "count", required_argument, NULL, 'c' },
		{ "timeout", required_argument, NULL, 't' },
		{ "node", required_argument, NULL, 'n' },
		{ "port", required_argument, NULL, 'p' },
		{ "self-test", no_argument, NULL, 'T' },
		{ "help", no_argument, NULL, 'h' },
		{ NULL, 0, NULL, 0 }
	};

	int opt;
	while ((opt = getopt_long(argc, argv, "ls:r:c:t:n:p:Th", opts, NULL)) != -1) {
		switch (opt) {
		case 'l': stream_type = NULL; break;
		case 's': stream_type = optarg; break;
		case 'r': rate_hz = strtof(optarg, NULL); break;
		case 'c': count = (unsigned int)strtoul(optarg, NULL, 10); break;
		case 't': timeout_sec = atoi(optarg); break;
		case 'n': node = (uint32_t)strtoul(optarg, NULL, 10); have_addr = true; break;
		case 'p': port = (uint32_t)strtoul(optarg, NULL, 10); have_addr = true; break;
		case 'T': do_self_test = true; break;
		default: usage(argv[0]); return opt == 'h' ? 0 : 2;
		}
	}

	if (do_self_test)
		return run_self_test();

	int sock = socket(AF_QIPCRTR, SOCK_DGRAM, 0);
	if (sock < 0) {
		perror("socket(AF_QIPCRTR)");
		return 1;
	}

	if (!have_addr) {
		int lr = qrtr_lookup_svc(sock, SSC_QRTR_SERVICE, &node, &port);
		if (lr < 0) {
			fprintf(stderr, "QRTR lookup svc=%u failed: %s\n",
				SSC_QRTR_SERVICE, strerror(-lr));
			close(sock);
			return 1;
		}
	}
	printf("QRTR svc=%u -> node=%u port=%u\n", SSC_QRTR_SERVICE, node, port);

	uint16_t txn = 1;
	if (!stream_type) {
		static const char *const types[] = {
			"accel", "gyro", "mag", "ambient_light", "proximity", "pressure"
		};
		size_t total_found = 0;

		for (size_t i = 0; i < sizeof(types) / sizeof(types[0]); i++) {
			struct suid suids[MAX_SUIDS];
			size_t n = lookup_data_type_suids(sock, node, port, txn++,
							  types[i], suids, MAX_SUIDS);
			printf("%-14s: %zu SUID(s)\n", types[i], n);
			for (size_t j = 0; j < n; j++) {
				uint8_t areq[16], payload[1024];
				struct pb_buf ab = { areq, 0, sizeof(areq), false };

				total_found++;
				printf("  suid[%zu] = 0x%016llx%016llx\n", j,
				       (unsigned long long)suids[j].high,
				       (unsigned long long)suids[j].low);
				pb_f_varint(&ab, 1, 0);
				if (send_ssc_request(sock, node, port, txn++, &suids[j],
						     SNS_STD_MSGID_ATTR_REQ,
						     ab.data, ab.len, NULL) == 0) {
					uint32_t mid = 0;
					uint64_t ts = 0;
					size_t plen = 0;
					if (recv_ssc_ind_event(sock, 1000, NULL, &mid, &ts,
							       payload, &plen, sizeof(payload)) &&
					    mid == SNS_STD_MSGID_ATTR_EVENT)
						decode_attr_event(payload, plen);
				}
			}
		}
		close(sock);
		return total_found > 0 ? 0 : 1;
	}

	struct suid suids[MAX_SUIDS];
	size_t n = lookup_data_type_suids(sock, node, port, txn++, stream_type, suids, MAX_SUIDS);
	if (n == 0) {
		fprintf(stderr, "No SUID found for sensor type '%s' (check hexagonrpcd + /var/lib/venus/sensors/)\n",
			stream_type);
		close(sock);
		return 1;
	}

	uint8_t cfg_pb[16];
	struct pb_buf cb = { cfg_pb, 0, sizeof(cfg_pb), false };
	uint32_t cfg_msgid = SNS_STD_SENSOR_MSGID_CONFIG;

	if (strcmp(stream_type, "proximity") == 0 || strcmp(stream_type, "ambient_light") == 0) {
		/* Allow rate-based config if rate_hz > 0, else on-change */
		if (rate_hz <= 0.0f)
			cfg_msgid = SNS_STD_SENSOR_MSGID_ON_CHANGE;
	}
	if (cfg_msgid == SNS_STD_SENSOR_MSGID_CONFIG)
		pb_f_float(&cb, 1, rate_hz > 0.0f ? rate_hz : 10.0f);

	if (send_ssc_request(sock, node, port, txn++, &suids[0],
			     cfg_msgid, cb.data, cb.len, NULL) < 0) {
		close(sock);
		return 1;
	}

	unsigned int got = 0;
	while (got < count) {
		uint32_t mid = 0;
		uint64_t ts = 0;
		uint8_t payload[512];
		size_t plen = 0;

		if (!recv_ssc_ind_event(sock, timeout_sec * 1000, NULL, &mid, &ts,
					payload, &plen, sizeof(payload)))
			break;
		if (mid != SNS_STD_SENSOR_MSGID_EVENT)
			continue;

		float vals[8] = { 0 };
		uint32_t status = 0;
		size_t nvals = decode_sensor_event(payload, plen, vals, 8, &status);
		printf("sample[%u] ts=%llu status=%u data=[",
		       got, (unsigned long long)ts, status);
		for (size_t k = 0; k < nvals; k++)
			printf("%s%.6f", k ? ", " : "", vals[k]);
		puts("]");
		got++;
	}

	close(sock);
	return got > 0 ? 0 : 1;
}
