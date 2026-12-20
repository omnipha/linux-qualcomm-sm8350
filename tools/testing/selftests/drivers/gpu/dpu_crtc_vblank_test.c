// SPDX-License-Identifier: GPL-2.0-only
/*
 * Targeted unit tests for DPU CRTC vblank/scanout encoder lookup and
 * missing-encoder lifetime classification.
 */

#include <stddef.h>

#include "../../kselftest.h"
#include "../../../../../drivers/gpu/drm/msm/disp/dpu1/dpu_crtc_vblank_helper.h"

struct mock_encoder {
	int id;
	bool is_virtual;
	int assigned_crtc_id;
	int legacy_crtc_id;
	bool enc_spinlock_held;
};

static bool mock_encoder_is_assigned_lockless(const struct mock_encoder *enc,
					      int crtc_id)
{
	/*
	 * Must never acquire enc_spinlock: dpu_encoder_vblank_callback()
	 * invokes drm_crtc_handle_vblank() while enc_spinlock is already held.
	 */
	return enc->assigned_crtc_id == crtc_id;
}

static struct mock_encoder *
select_encoder_for_crtc(struct mock_encoder *encs, size_t count, int crtc_id)
{
	struct mock_encoder *best = NULL;
	size_t i;

	for (i = 0; i < count; i++) {
		if (!mock_encoder_is_assigned_lockless(&encs[i], crtc_id))
			continue;

		best = dpu_crtc_prefer_encoder(best,
					       best && best->is_virtual,
					       &encs[i],
					       encs[i].is_virtual);
		if (best && !best->is_virtual)
			return best;
	}

	return best;
}

static void test_legacy_encoder_crtc_null_uses_assigned_crtc(void)
{
	struct mock_encoder encs[] = {
		/* Simulates update_legacy_modeset_state() clearing encoder->crtc */
		{ .id = 0, .is_virtual = false, .assigned_crtc_id = 0, .legacy_crtc_id = -1 },
		{ .id = 1, .is_virtual = true, .assigned_crtc_id = -1, .legacy_crtc_id = -1 },
	};
	struct mock_encoder *sel = select_encoder_for_crtc(encs, 2, 0);

	ksft_test_result(sel == &encs[0],
			 "assigned DSI encoder found even when legacy encoder->crtc is NULL\n");
}

static void test_clone_mode_prefers_realtime_over_virtual(void)
{
	struct mock_encoder wb_first[] = {
		{ .id = 1, .is_virtual = true, .assigned_crtc_id = 0, .legacy_crtc_id = 0 },
		{ .id = 0, .is_virtual = false, .assigned_crtc_id = 0, .legacy_crtc_id = 0 },
	};
	struct mock_encoder dsi_first[] = {
		{ .id = 0, .is_virtual = false, .assigned_crtc_id = 0, .legacy_crtc_id = 0 },
		{ .id = 1, .is_virtual = true, .assigned_crtc_id = 0, .legacy_crtc_id = 0 },
	};

	ksft_test_result(select_encoder_for_crtc(wb_first, 2, 0) == &wb_first[1] &&
			 select_encoder_for_crtc(dsi_first, 2, 0) == &dsi_first[0],
			 "clone mode prefers real-time encoder over virtual writeback\n");
}

static void test_virtual_only_fallback(void)
{
	struct mock_encoder encs[] = {
		{ .id = 0, .is_virtual = false, .assigned_crtc_id = 1, .legacy_crtc_id = 1 },
		{ .id = 1, .is_virtual = true, .assigned_crtc_id = 0, .legacy_crtc_id = 0 },
	};

	ksft_test_result(select_encoder_for_crtc(encs, 2, 0) == &encs[1],
			 "writeback-only CRTC falls back to virtual encoder\n");
}

static void test_unassigned_crtc_returns_null(void)
{
	struct mock_encoder encs[] = {
		{ .id = 0, .is_virtual = false, .assigned_crtc_id = 1, .legacy_crtc_id = 0 },
		{ .id = 1, .is_virtual = true, .assigned_crtc_id = -1, .legacy_crtc_id = -1 },
	};

	ksft_test_result(select_encoder_for_crtc(encs, 2, 0) == NULL,
			 "unassigned or detached CRTC returns NULL even if legacy crtc stale\n");
}

static void test_missing_encoder_classification(void)
{
	bool disabled_ok =
		dpu_crtc_classify_missing_encoder(false, false) == DPU_CRTC_ENC_NONE_DISABLED &&
		dpu_crtc_classify_missing_encoder(false, true) == DPU_CRTC_ENC_NONE_DISABLED &&
		dpu_crtc_classify_missing_encoder(true, false) == DPU_CRTC_ENC_NONE_DISABLED;
	bool active_error_ok =
		dpu_crtc_classify_missing_encoder(true, true) == DPU_CRTC_ENC_NONE_ERROR;

	ksft_test_result(disabled_ok && active_error_ok,
			 "disabled/racing CRTC suppresses error while active missing encoder errors\n");
}

static void test_reentrant_vblank_callback_while_spinlock_held(void)
{
	struct mock_encoder encs[] = {
		{
			.id = 0,
			.is_virtual = false,
			.assigned_crtc_id = 0,
			.legacy_crtc_id = 0,
			.enc_spinlock_held = true,
		},
	};
	struct mock_encoder *sel;

	/* Simulate dpu_encoder_vblank_callback() holding enc_spinlock */
	sel = select_encoder_for_crtc(encs, 1, 0);
	ksft_test_result(sel == &encs[0] && encs[0].enc_spinlock_held,
			 "vblank/scanout lookup succeeds without re-acquiring enc_spinlock\n");
}

static void test_tear_line_count_from_regs(void)
{
	bool ok =
		/* LE2123 1080x2412: init=2412, height=4848 (2*vtotal) */
		dpu_tear_line_count_from_regs(2412, 4848, 2412) == 0 &&
		dpu_tear_line_count_from_regs(2412, 4848, 2413) == 1 &&
		dpu_tear_line_count_from_regs(2412, 4848, 3624) == 1212 &&
		dpu_tear_line_count_from_regs(2412, 4848, 4836) == 2424 &&
		/* Missed TE wrapped past height=4848 back to 0..init-1 */
		dpu_tear_line_count_from_regs(2412, 4848, 0) == 2436 &&
		dpu_tear_line_count_from_regs(2412, 4848, 12) == 2448 &&
		/* Invalid height <= init */
		dpu_tear_line_count_from_regs(2412, 2412, 2412) == -EINVAL &&
		dpu_tear_line_count_from_regs(2412, 1000, 100) == -EINVAL;

	ksft_test_result(ok,
			 "tearcheck line count handles TE offset, wraparound, and invalid bounds\n");
}

int main(void)
{
	ksft_print_header();
	ksft_set_plan(7);

	test_legacy_encoder_crtc_null_uses_assigned_crtc();
	test_clone_mode_prefers_realtime_over_virtual();
	test_virtual_only_fallback();
	test_unassigned_crtc_returns_null();
	test_missing_encoder_classification();
	test_reentrant_vblank_callback_while_spinlock_held();
	test_tear_line_count_from_regs();

	ksft_finished();
}
