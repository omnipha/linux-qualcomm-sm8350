// SPDX-License-Identifier: BSD-3-Clause
/*
 * Decode MIPI CSI-2 10-bit packed GRBG Bayer frames (V4L2_PIX_FMT_SGRBG10P,
 * fourcc 'pgAA') captured from SM8350 CAMSS VFE RDI into 8-bit RGB24 PPM
 * or raw RGB24 video streams.
 */

#include <errno.h>
#include <limits.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DEFAULT_BLACK_LEVEL 64
#define MAX_BLACK_LEVEL 511

struct decode_opts {
	const char *input_path;
	const char *output_path;
	int width;
	int height;
	int stride;
	int black_level;
	int raw_rgb;
	int print_stats;
	int self_test;
};

static int clamp_int(int v, int lo, int hi)
{
	if (v < lo)
		return lo;
	if (v > hi)
		return hi;
	return v;
}

static size_t packed_row_bytes(int width)
{
	return ((size_t)width * 5U) / 4U;
}

static void unpack_grbg10p_row(const uint8_t *src, uint16_t *dst, int width)
{
	int x;

	for (x = 0; x + 3 < width; x += 4) {
		uint8_t lsb = src[4];

		dst[x + 0] = ((uint16_t)src[0] << 2) | ((lsb >> 0) & 0x3U);
		dst[x + 1] = ((uint16_t)src[1] << 2) | ((lsb >> 2) & 0x3U);
		dst[x + 2] = ((uint16_t)src[2] << 2) | ((lsb >> 4) & 0x3U);
		dst[x + 3] = ((uint16_t)src[3] << 2) | ((lsb >> 6) & 0x3U);
		src += 5;
	}
}

static void build_gamma_lut(uint8_t lut[1024])
{
	int i;

	for (i = 0; i < 1024; i++) {
		double norm = (double)i / 1023.0;
		double srgb = pow(norm, 1.0 / 2.2);
		int out = (int)(srgb * 255.0 + 0.5);

		lut[i] = (uint8_t)clamp_int(out, 0, 255);
	}
}

static int sub_black(int v, int black_level)
{
	return (v > black_level) ? (v - black_level) : 0;
}

/*
 * Bilinear demosaic for GRBG Bayer layout with OB black-level subtraction:
 *   even y, even x -> G
 *   even y, odd  x -> R
 *   odd  y, even x -> B
 *   odd  y, odd  x -> G
 */
static void demosaic_grbg_frame(const uint16_t *bayer, uint8_t *rgb,
				int width, int height, int black_level,
				const uint8_t lut[1024], double *out_mean_luma,
				uint16_t *out_min, uint16_t *out_max)
{
	double sum_r = 0.0, sum_g = 0.0, sum_b = 0.0, sum_luma = 0.0;
	long cnt_r = 0, cnt_g = 0, cnt_b = 0;
	uint16_t vmin = 1023, vmax = 0;
	double gain_r = 1.0, gain_b = 1.0, gain_scale = 1.0;
	double norm_scale = (black_level > 0) ? (1023.0 / (double)(1023 - black_level)) : 1.0;
	int vmax_net;
	int y, x;

	for (y = 0; y < height; y++) {
		const uint16_t *row = bayer + (size_t)y * (size_t)width;

		for (x = 0; x < width; x++) {
			uint16_t v = row[x];
			int net = sub_black((int)v, black_level);

			if (v < vmin)
				vmin = v;
			if (v > vmax)
				vmax = v;
			sum_luma += (double)v;
			if ((y & 1) == 0) {
				if ((x & 1) == 0) {
					sum_g += (double)net;
					cnt_g++;
				} else {
					sum_r += (double)net;
					cnt_r++;
				}
			} else {
				if ((x & 1) == 0) {
					sum_b += (double)net;
					cnt_b++;
				} else {
					sum_g += (double)net;
					cnt_g++;
				}
			}
		}
	}

	if (cnt_r > 0 && cnt_g > 0 && cnt_b > 0) {
		double avg_r = sum_r / (double)cnt_r;
		double avg_g = sum_g / (double)cnt_g;
		double avg_b = sum_b / (double)cnt_b;

		if (avg_r > 4.0)
			gain_r = avg_g / avg_r;
		if (avg_b > 4.0)
			gain_b = avg_g / avg_b;
		if (gain_r < 0.5)
			gain_r = 0.5;
		if (gain_r > 3.5)
			gain_r = 3.5;
		if (gain_b < 0.5)
			gain_b = 0.5;
		if (gain_b > 3.5)
			gain_b = 3.5;
	}

	vmax_net = sub_black((int)vmax, black_level);
	if (vmax_net > 32 && vmax_net < 900) {
		gain_scale = 960.0 / ((double)vmax_net * norm_scale);
		if (gain_scale > 4.0)
			gain_scale = 4.0;
	}

	for (y = 0; y < height; y++) {
		int ym = (y > 0) ? y - 1 : y + 1;
		int yp = (y + 1 < height) ? y + 1 : y - 1;

		for (x = 0; x < width; x++) {
			int xm = (x > 0) ? x - 1 : x + 1;
			int xp = (x + 1 < width) ? x + 1 : x - 1;
			int r, g, b;
			size_t idx = ((size_t)y * (size_t)width + (size_t)x) * 3U;

#define P(yy, xx) sub_black((int)bayer[(size_t)(yy) * (size_t)width + (size_t)(xx)], black_level)
			if ((y & 1) == 0) {
				if ((x & 1) == 0) {
					g = P(y, x);
					r = (P(y, xm) + P(y, xp)) / 2;
					b = (P(ym, x) + P(yp, x)) / 2;
				} else {
					r = P(y, x);
					g = (P(y, xm) + P(y, xp) + P(ym, x) + P(yp, x)) / 4;
					b = (P(ym, xm) + P(ym, xp) + P(yp, xm) + P(yp, xp)) / 4;
				}
			} else {
				if ((x & 1) == 0) {
					b = P(y, x);
					g = (P(y, xm) + P(y, xp) + P(ym, x) + P(yp, x)) / 4;
					r = (P(ym, xm) + P(ym, xp) + P(yp, xm) + P(yp, xp)) / 4;
				} else {
					g = P(y, x);
					b = (P(y, xm) + P(y, xp)) / 2;
					r = (P(ym, x) + P(yp, x)) / 2;
				}
			}
#undef P
			r = clamp_int((int)(((double)r * norm_scale) * gain_r * gain_scale + 0.5), 0, 1023);
			g = clamp_int((int)(((double)g * norm_scale) * gain_scale + 0.5), 0, 1023);
			b = clamp_int((int)(((double)b * norm_scale) * gain_b * gain_scale + 0.5), 0, 1023);

			rgb[idx + 0] = lut[r];
			rgb[idx + 1] = lut[g];
			rgb[idx + 2] = lut[b];
		}
	}

	if (out_mean_luma)
		*out_mean_luma = sum_luma / ((double)width * (double)height);
	if (out_min)
		*out_min = vmin;
	if (out_max)
		*out_max = vmax;
}

static void pack_grbg10p_row(const uint16_t *src, uint8_t *dst, int width)
{
	int x;

	for (x = 0; x + 3 < width; x += 4) {
		uint16_t p0 = src[x + 0] & 0x3ffU;
		uint16_t p1 = src[x + 1] & 0x3ffU;
		uint16_t p2 = src[x + 2] & 0x3ffU;
		uint16_t p3 = src[x + 3] & 0x3ffU;

		dst[0] = (uint8_t)(p0 >> 2);
		dst[1] = (uint8_t)(p1 >> 2);
		dst[2] = (uint8_t)(p2 >> 2);
		dst[3] = (uint8_t)(p3 >> 2);
		dst[4] = (uint8_t)(((p0 & 0x3U) << 0) | ((p1 & 0x3U) << 2) |
				   ((p2 & 0x3U) << 4) | ((p3 & 0x3U) << 6));
		dst += 5;
	}
}

static int run_self_test(void)
{
	const int w = 32, h = 24, stride = 48;
	uint8_t packed[24 * 48];
	uint16_t bayer[24 * 32];
	uint8_t rgb[24 * 32 * 3];
	uint8_t lut[1024];
	double mean_luma = 0.0;
	uint16_t vmin = 0, vmax = 0;
	int y, x;

	memset(packed, 0, sizeof(packed));
	build_gamma_lut(lut);

	for (y = 0; y < h; y++) {
		uint16_t row[32];

		for (x = 0; x < w; x++) {
			uint16_t val = 64;

			if (y < 8 && (y & 1) == 0 && (x & 1) == 1)
				val = 900; /* Red bar */
			else if (y >= 8 && y < 16 && (((y ^ x) & 1) == 0))
				val = 900; /* Green bar */
			else if (y >= 16 && (y & 1) == 1 && (x & 1) == 0)
				val = 900; /* Blue bar */
			row[x] = val;
		}
		pack_grbg10p_row(row, packed + (size_t)y * (size_t)stride, w);
	}

	for (y = 0; y < h; y++)
		unpack_grbg10p_row(packed + (size_t)y * (size_t)stride,
				   bayer + (size_t)y * (size_t)w, w);

	demosaic_grbg_frame(bayer, rgb, w, h, DEFAULT_BLACK_LEVEL, lut,
			    &mean_luma, &vmin, &vmax);

	{
		size_t r_idx = (4U * (size_t)w + 16U) * 3U;
		size_t g_idx = (12U * (size_t)w + 16U) * 3U;
		size_t b_idx = (20U * (size_t)w + 16U) * 3U;

		if (!(rgb[r_idx + 0] > rgb[r_idx + 1] && rgb[r_idx + 0] > rgb[r_idx + 2] &&
		      rgb[r_idx + 1] == 0 && rgb[r_idx + 2] == 0)) {
			fprintf(stderr, "self-test: red patch mismatch (%u,%u,%u)\n",
				rgb[r_idx + 0], rgb[r_idx + 1], rgb[r_idx + 2]);
			return 1;
		}
		if (!(rgb[g_idx + 1] > rgb[g_idx + 0] && rgb[g_idx + 1] > rgb[g_idx + 2])) {
			fprintf(stderr, "self-test: green patch mismatch (%u,%u,%u)\n",
				rgb[g_idx + 0], rgb[g_idx + 1], rgb[g_idx + 2]);
			return 1;
		}
		if (!(rgb[b_idx + 2] > rgb[b_idx + 0] && rgb[b_idx + 2] > rgb[b_idx + 1])) {
			fprintf(stderr, "self-test: blue patch mismatch (%u,%u,%u)\n",
				rgb[b_idx + 0], rgb[b_idx + 1], rgb[b_idx + 2]);
			return 1;
		}
	}

	printf("venus-raw10-decode: self-test PASS (%dx%d luma=%.1f range=%u..%u)\n",
	       w, h, mean_luma, vmin, vmax);
	return 0;
}

static void usage(const char *argv0)
{
	fprintf(stderr,
		"Usage: %s --self-test | --input <raw|-> --output <ppm|-> --width W --height H [--stride S] [--black-level N] [--raw-rgb] [--stats]\n",
		argv0);
}

static int parse_int_arg(const char *s, int *out)
{
	char *end = NULL;
	long val;

	if (!s || !*s)
		return -1;
	errno = 0;
	val = strtol(s, &end, 10);
	if (errno != 0 || end == s || *end != '\0' || val < INT_MIN || val > INT_MAX)
		return -1;
	*out = (int)val;
	return 0;
}

static int parse_args(int argc, char **argv, struct decode_opts *opts)
{
	int i;

	memset(opts, 0, sizeof(*opts));
	opts->black_level = DEFAULT_BLACK_LEVEL;
	for (i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--self-test") == 0) {
			opts->self_test = 1;
		} else if (strcmp(argv[i], "--raw-rgb") == 0) {
			opts->raw_rgb = 1;
		} else if (strcmp(argv[i], "--stats") == 0) {
			opts->print_stats = 1;
		} else if (strcmp(argv[i], "--input") == 0 && i + 1 < argc) {
			opts->input_path = argv[++i];
		} else if (strcmp(argv[i], "--output") == 0 && i + 1 < argc) {
			opts->output_path = argv[++i];
		} else if (strcmp(argv[i], "--width") == 0 && i + 1 < argc) {
			if (parse_int_arg(argv[++i], &opts->width) != 0) {
				fprintf(stderr, "Invalid --width: %s\n", argv[i]);
				return -1;
			}
		} else if (strcmp(argv[i], "--height") == 0 && i + 1 < argc) {
			if (parse_int_arg(argv[++i], &opts->height) != 0) {
				fprintf(stderr, "Invalid --height: %s\n", argv[i]);
				return -1;
			}
		} else if (strcmp(argv[i], "--stride") == 0 && i + 1 < argc) {
			if (parse_int_arg(argv[++i], &opts->stride) != 0) {
				fprintf(stderr, "Invalid --stride: %s\n", argv[i]);
				return -1;
			}
		} else if (strcmp(argv[i], "--black-level") == 0 && i + 1 < argc) {
			if (parse_int_arg(argv[++i], &opts->black_level) != 0) {
				fprintf(stderr, "Invalid --black-level: %s\n", argv[i]);
				return -1;
			}
		} else {
			usage(argv[0]);
			return -1;
		}
	}

	if (opts->black_level < 0 || opts->black_level > MAX_BLACK_LEVEL) {
		fprintf(stderr, "black-level %d out of range 0..%d\n",
			opts->black_level, MAX_BLACK_LEVEL);
		return -1;
	}

	if (opts->self_test)
		return 0;

	if (!opts->input_path || !opts->output_path ||
	    opts->width < 4 || opts->height < 4 || (opts->width % 4) != 0) {
		usage(argv[0]);
		return -1;
	}

	if (opts->stride == 0)
		opts->stride = (int)packed_row_bytes(opts->width);
	if (opts->stride < (int)packed_row_bytes(opts->width)) {
		fprintf(stderr, "stride %d too small for width %d\n",
			opts->stride, opts->width);
		return -1;
	}
	return 0;
}

int main(int argc, char **argv)
{
	struct decode_opts opts;
	FILE *fin = NULL, *fout = NULL;
	uint8_t *raw_buf = NULL, *rgb_buf = NULL;
	uint16_t *bayer_buf = NULL;
	uint8_t lut[1024];
	size_t frame_bytes, rgb_bytes;
	int y, frames = 0;

	if (parse_args(argc, argv, &opts) != 0)
		return 2;
	if (opts.self_test)
		return run_self_test();

	build_gamma_lut(lut);
	frame_bytes = (size_t)opts.stride * (size_t)opts.height;
	rgb_bytes = (size_t)opts.width * (size_t)opts.height * 3U;

	raw_buf = malloc(frame_bytes);
	bayer_buf = malloc((size_t)opts.width * (size_t)opts.height * sizeof(uint16_t));
	rgb_buf = malloc(rgb_bytes);
	if (!raw_buf || !bayer_buf || !rgb_buf) {
		fprintf(stderr, "out of memory allocating frame buffers\n");
		free(raw_buf);
		free(bayer_buf);
		free(rgb_buf);
		return 1;
	}

	fin = (strcmp(opts.input_path, "-") == 0) ? stdin : fopen(opts.input_path, "rb");
	if (!fin) {
		fprintf(stderr, "cannot open input %s: %s\n", opts.input_path, strerror(errno));
		free(raw_buf);
		free(bayer_buf);
		free(rgb_buf);
		return 1;
	}

	fout = (strcmp(opts.output_path, "-") == 0) ? stdout : fopen(opts.output_path, "wb");
	if (!fout) {
		fprintf(stderr, "cannot open output %s: %s\n", opts.output_path, strerror(errno));
		if (fin != stdin)
			fclose(fin);
		free(raw_buf);
		free(bayer_buf);
		free(rgb_buf);
		return 1;
	}

	while (fread(raw_buf, 1, frame_bytes, fin) == frame_bytes) {
		double mean_luma = 0.0;
		uint16_t vmin = 0, vmax = 0;

		for (y = 0; y < opts.height; y++)
			unpack_grbg10p_row(raw_buf + (size_t)y * (size_t)opts.stride,
					   bayer_buf + (size_t)y * (size_t)opts.width,
					   opts.width);

		demosaic_grbg_frame(bayer_buf, rgb_buf, opts.width, opts.height,
				    opts.black_level, lut, &mean_luma, &vmin,
				    &vmax);

		if (opts.print_stats)
			fprintf(stderr, "frame=%d width=%d height=%d mean_luma=%.1f min=%u max=%u\n",
				frames, opts.width, opts.height, mean_luma, vmin, vmax);

		if (!opts.raw_rgb)
			fprintf(fout, "P6\n%d %d\n255\n", opts.width, opts.height);
		if (fwrite(rgb_buf, 1, rgb_bytes, fout) != rgb_bytes) {
			fprintf(stderr, "short write on output\n");
			break;
		}
		fflush(fout);
		frames++;
		if (!opts.raw_rgb)
			break;
	}

	if (fin != stdin)
		fclose(fin);
	if (fout != stdout)
		fclose(fout);
	free(raw_buf);
	free(bayer_buf);
	free(rgb_buf);

	return (frames > 0) ? 0 : 1;
}
