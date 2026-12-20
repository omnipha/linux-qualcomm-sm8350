/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _DPU_CRTC_VBLANK_HELPER_H_
#define _DPU_CRTC_VBLANK_HELPER_H_

#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/types.h>
#else
#include <errno.h>
#include <stdbool.h>
#endif

enum dpu_crtc_enc_lookup_status {
	DPU_CRTC_ENC_FOUND = 0,
	DPU_CRTC_ENC_NONE_DISABLED,
	DPU_CRTC_ENC_NONE_ERROR,
};

/**
 * dpu_crtc_classify_missing_encoder - classify a NULL encoder lookup on a CRTC
 * @enabled_before: CRTC enabled state sampled before encoder lookup
 * @enabled_after: CRTC enabled state sampled after encoder lookup
 *
 * Returns DPU_CRTC_ENC_NONE_DISABLED when the CRTC was disabled before, during,
 * or after the lockless lookup (expected before bring-up or after detach), and
 * DPU_CRTC_ENC_NONE_ERROR only when an active CRTC genuinely lacks an encoder.
 */
static inline enum dpu_crtc_enc_lookup_status
dpu_crtc_classify_missing_encoder(bool enabled_before, bool enabled_after)
{
	if (!enabled_before || !enabled_after)
		return DPU_CRTC_ENC_NONE_DISABLED;

	return DPU_CRTC_ENC_NONE_ERROR;
}

/**
 * dpu_crtc_prefer_encoder - pick preferred candidate encoder for vblank/scanout
 * @curr: currently selected candidate encoder, or NULL
 * @curr_is_virtual: true if @curr is a virtual (writeback) encoder
 * @candidate: matching assigned encoder to consider
 * @candidate_is_virtual: true if @candidate is a virtual (writeback) encoder
 *
 * Real-time encoders (DSI/DP/HDMI) take priority over virtual writeback
 * encoders in clone mode; a virtual encoder is kept as fallback.
 */
static inline void *dpu_crtc_prefer_encoder(void *curr,
					    bool curr_is_virtual,
					    void *candidate,
					    bool candidate_is_virtual)
{
	if (!candidate)
		return curr;

	if (!curr || (curr_is_virtual && !candidate_is_virtual))
		return candidate;

	return curr;
}

/**
 * dpu_tear_line_count_from_regs - compute TE-relative line offset
 * @init: tearcheck VSYNC_INIT_VAL (lower 16 bits)
 * @height: tearcheck SYNC_CONFIG_HEIGHT (lower 16 bits)
 * @raw_count: tearcheck INT_COUNT_VAL read-pointer line count (lower 16 bits)
 *
 * Returns the line offset since the TE reset point (>= 0), accounting for
 * wraparound at @height if a TE edge was missed, or -EINVAL on invalid bounds.
 */
static inline int dpu_tear_line_count_from_regs(unsigned int init,
						unsigned int height,
						unsigned int raw_count)
{
	init &= 0xffffU;
	height &= 0xffffU;
	raw_count &= 0xffffU;

	if (height <= init)
		return -EINVAL;

	if (raw_count < init)
		return (int)(raw_count + (height - init));

	return (int)(raw_count - init);
}

#endif /* _DPU_CRTC_VBLANK_HELPER_H_ */
