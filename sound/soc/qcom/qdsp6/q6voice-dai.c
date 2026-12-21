// SPDX-License-Identifier: GPL-2.0
// Copyright (c) 2012-2017, The Linux Foundation. All rights reserved.
// Copyright (c) 2020, Stephan Gerhold

#include <linux/limits.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <sound/soc.h>
#include <dt-bindings/sound/qcom,q6afe.h>
#include <dt-bindings/sound/qcom,q6voice.h>
#include "q6voice.h"

#define DRV_NAME	"q6voice-dai"

static enum q6voice_path_type q6voice_get_path(unsigned int dai_id)
{
	switch (dai_id) {
	case CS_VOICE:
		return Q6VOICE_PATH_VOICE;
	case VOICEMMODE1:
		return Q6VOICE_PATH_VOICEMMODE1;
	default:
		return Q6VOICE_PATH_COUNT;
	}
}

static int q6voice_dai_startup(struct snd_pcm_substream *substream,
			       struct snd_soc_dai *dai)
{
	struct q6voice *v = snd_soc_dai_get_drvdata(dai);
	enum q6voice_path_type path = q6voice_get_path(dai->driver->id);

	if (path == Q6VOICE_PATH_COUNT) {
		dev_err(dai->dev, "Invalid DAI ID %u\n", dai->driver->id);
		return -EINVAL;
	}

	return q6voice_start(v, path, substream->stream);
}

static void q6voice_dai_shutdown(struct snd_pcm_substream *substream,
				 struct snd_soc_dai *dai)
{
	struct q6voice *v = snd_soc_dai_get_drvdata(dai);
	enum q6voice_path_type path = q6voice_get_path(dai->driver->id);

	if (path == Q6VOICE_PATH_COUNT) {
		dev_err(dai->dev, "Invalid DAI ID %u\n", dai->driver->id);
		return;
	}

	q6voice_stop(v, path, substream->stream);
}

static const struct snd_soc_dai_ops q6voice_dai_ops = {
	.startup = q6voice_dai_startup,
	.shutdown = q6voice_dai_shutdown,
};

#define Q6VOICE_DAI_DRIVER(dai_id, dai_name) {			\
	.id = dai_id,						\
	.name = dai_name,					\
	.playback = {						\
		.stream_name = dai_name " Playback",		\
		.formats = SNDRV_PCM_FMTBIT_S16_LE,		\
		.rates = SNDRV_PCM_RATE_8000,			\
		.rate_min = 8000,				\
		.rate_max = 8000,				\
		.channels_min = 1,				\
		.channels_max = 1,				\
	},							\
	.capture = {						\
		.stream_name = dai_name " Capture",		\
		.formats = SNDRV_PCM_FMTBIT_S16_LE,		\
		.rates = SNDRV_PCM_RATE_8000,			\
		.rate_min = 8000,				\
		.rate_max = 8000,				\
		.channels_min = 1,				\
		.channels_max = 1,				\
	},							\
	.ops = &q6voice_dai_ops,				\
}

static struct snd_soc_dai_driver q6voice_dais[] = {
	Q6VOICE_DAI_DRIVER(CS_VOICE, "CS-VOICE"),
	Q6VOICE_DAI_DRIVER(VOICEMMODE1, "VOICEMMODE1"),
};

/* Hostless FE hardware constraints for opening voice sessions from userspace. */
static const struct snd_pcm_hardware q6voice_dai_hardware = {
	.info =			SNDRV_PCM_INFO_INTERLEAVED,
	.buffer_bytes_max =	4096 * 4,
	.period_bytes_min =	320,
	.period_bytes_max =	4096,
	.periods_min =		2,
	.periods_max =		8,
	.fifo_size =		0,
};

static int q6voice_dai_open(struct snd_soc_component *component,
			    struct snd_pcm_substream *substream)
{
	substream->runtime->hw = q6voice_dai_hardware;
	return 0;
}

static int q6voice_get_mixer(struct snd_kcontrol *kcontrol,
			     struct snd_ctl_elem_value *ucontrol, bool capture)
{
	struct snd_soc_dapm_context *dapm = snd_soc_dapm_kcontrol_to_dapm(kcontrol);
	struct snd_soc_component *c = snd_soc_dapm_to_component(dapm);
	struct soc_mixer_control *mc =
		(struct soc_mixer_control *)kcontrol->private_value;
	struct q6voice *v = snd_soc_component_get_drvdata(c);
	enum q6voice_path_type path = q6voice_get_path(mc->shift);

	if (path == Q6VOICE_PATH_COUNT) {
		dev_err(c->dev, "Invalid DAI ID %u\n", mc->shift);
		return -EINVAL;
	}

	ucontrol->value.integer.value[0] =
		q6voice_get_port(v, path, capture) == mc->reg;
	return 0;
}

static int q6voice_put_mixer(struct snd_kcontrol *kcontrol,
			     struct snd_ctl_elem_value *ucontrol, bool capture)
{
	struct snd_soc_dapm_context *dapm = snd_soc_dapm_kcontrol_to_dapm(kcontrol);
	struct snd_soc_component *c = snd_soc_dapm_to_component(dapm);
	struct soc_mixer_control *mc =
		(struct soc_mixer_control *)kcontrol->private_value;
	struct q6voice *v = snd_soc_component_get_drvdata(c);
	bool val = !!ucontrol->value.integer.value[0];
	enum q6voice_path_type path = q6voice_get_path(mc->shift);

	if (path == Q6VOICE_PATH_COUNT) {
		dev_err(c->dev, "Invalid DAI ID %u\n", mc->shift);
		return -EINVAL;
	}

	if (val)
		q6voice_set_port(v, path, capture, mc->reg);
	else if (q6voice_get_port(v, path, capture) == mc->reg)
		q6voice_set_port(v, path, capture, 0);

	snd_soc_dapm_mixer_update_power(dapm, kcontrol, val, NULL);
	return 1;
}

static int q6voice_get_mixer_capture(struct snd_kcontrol *kcontrol,
				     struct snd_ctl_elem_value *ucontrol)
{
	return q6voice_get_mixer(kcontrol, ucontrol, true);
}

static int q6voice_get_mixer_playback(struct snd_kcontrol *kcontrol,
				      struct snd_ctl_elem_value *ucontrol)
{
	return q6voice_get_mixer(kcontrol, ucontrol, false);
}

static int q6voice_put_mixer_capture(struct snd_kcontrol *kcontrol,
				     struct snd_ctl_elem_value *ucontrol)
{
	return q6voice_put_mixer(kcontrol, ucontrol, true);
}

static int q6voice_put_mixer_playback(struct snd_kcontrol *kcontrol,
				      struct snd_ctl_elem_value *ucontrol)
{
	return q6voice_put_mixer(kcontrol, ucontrol, false);
}

static int q6voice_get_topology_kctrl(struct snd_kcontrol *kcontrol,
				      struct snd_ctl_elem_value *ucontrol)
{
	struct snd_soc_component *c = snd_kcontrol_chip(kcontrol);
	struct soc_mixer_control *mc =
		(struct soc_mixer_control *)kcontrol->private_value;
	struct q6voice *v = snd_soc_component_get_drvdata(c);
	enum q6voice_path_type path = q6voice_get_path(mc->reg);
	bool capture = !!mc->shift;

	if (path == Q6VOICE_PATH_COUNT) {
		dev_err(c->dev, "Invalid DAI ID %u\n", mc->reg);
		return -EINVAL;
	}

	ucontrol->value.integer.value[0] =
		q6voice_get_topology(v, path, capture);

	return 0;
}

static int q6voice_put_topology_kctrl(struct snd_kcontrol *kcontrol,
				      struct snd_ctl_elem_value *ucontrol)
{
	struct snd_soc_component *c = snd_kcontrol_chip(kcontrol);
	struct soc_mixer_control *mc =
		(struct soc_mixer_control *)kcontrol->private_value;
	struct q6voice *v = snd_soc_component_get_drvdata(c);
	u32 val = ucontrol->value.integer.value[0];
	enum q6voice_path_type path = q6voice_get_path(mc->reg);
	bool capture = !!mc->shift;

	if (path == Q6VOICE_PATH_COUNT) {
		dev_err(c->dev, "Invalid DAI ID %u\n", mc->reg);
		return -EINVAL;
	}

	q6voice_set_topology(v, path, capture, val);

	return 1;
}

static const struct snd_kcontrol_new q6voice_kcontrols[] = {
	SOC_SINGLE_EXT("VoiceMMode1 TX Topology", VOICEMMODE1, 1, S32_MAX, 0,
		       q6voice_get_topology_kctrl, q6voice_put_topology_kctrl),
	SOC_SINGLE_EXT("VoiceMMode1 RX Topology", VOICEMMODE1, 0, S32_MAX, 0,
		       q6voice_get_topology_kctrl, q6voice_put_topology_kctrl),
};

#define Q6VOICE_TX_MIXER_CONTROLS(dai_id)					\
	SOC_SINGLE_EXT("PRI_MI2S_TX", PRIMARY_MI2S_TX, dai_id, 1, 0,		\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("SEC_MI2S_TX", SECONDARY_MI2S_TX, dai_id, 1, 0,		\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("TERT_MI2S_TX", TERTIARY_MI2S_TX, dai_id, 1, 0,		\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("QUAT_MI2S_TX", QUATERNARY_MI2S_TX, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("QUIN_MI2S_TX", QUINARY_MI2S_TX, dai_id, 1, 0,		\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("SEN_MI2S_TX", SENARY_MI2S_TX, dai_id, 1, 0,		\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("TX_CODEC_DMA_TX_0", TX_CODEC_DMA_TX_0, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("TX_CODEC_DMA_TX_1", TX_CODEC_DMA_TX_1, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("TX_CODEC_DMA_TX_2", TX_CODEC_DMA_TX_2, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("TX_CODEC_DMA_TX_3", TX_CODEC_DMA_TX_3, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("TX_CODEC_DMA_TX_4", TX_CODEC_DMA_TX_4, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("TX_CODEC_DMA_TX_5", TX_CODEC_DMA_TX_5, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("VA_CODEC_DMA_TX_0", VA_CODEC_DMA_TX_0, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("VA_CODEC_DMA_TX_1", VA_CODEC_DMA_TX_1, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture),	\
	SOC_SINGLE_EXT("VA_CODEC_DMA_TX_2", VA_CODEC_DMA_TX_2, dai_id, 1, 0,	\
		       q6voice_get_mixer_capture, q6voice_put_mixer_capture)

static const struct snd_kcontrol_new cs_voice_tx_mixer_controls[] = {
	Q6VOICE_TX_MIXER_CONTROLS(CS_VOICE),
};

static const struct snd_kcontrol_new voicemmode1_tx_mixer_controls[] = {
	Q6VOICE_TX_MIXER_CONTROLS(VOICEMMODE1),
};

#define Q6VOICE_RX_MIXER_CONTROLS(port)						\
	static const struct snd_kcontrol_new port##_voice_mixer_controls[] = { \
		SOC_SINGLE_EXT("CS-Voice", port, CS_VOICE, 1, 0,		\
			       q6voice_get_mixer_playback,			\
			       q6voice_put_mixer_playback),			\
		SOC_SINGLE_EXT("VoiceMMode1", port, VOICEMMODE1, 1, 0,		\
			       q6voice_get_mixer_playback,			\
			       q6voice_put_mixer_playback),			\
	}

Q6VOICE_RX_MIXER_CONTROLS(PRIMARY_MI2S_RX);
Q6VOICE_RX_MIXER_CONTROLS(SECONDARY_MI2S_RX);
Q6VOICE_RX_MIXER_CONTROLS(TERTIARY_MI2S_RX);
Q6VOICE_RX_MIXER_CONTROLS(QUATERNARY_MI2S_RX);
Q6VOICE_RX_MIXER_CONTROLS(QUINARY_MI2S_RX);
Q6VOICE_RX_MIXER_CONTROLS(SENARY_MI2S_RX);
Q6VOICE_RX_MIXER_CONTROLS(RX_CODEC_DMA_RX_0);
Q6VOICE_RX_MIXER_CONTROLS(RX_CODEC_DMA_RX_1);
Q6VOICE_RX_MIXER_CONTROLS(RX_CODEC_DMA_RX_2);
Q6VOICE_RX_MIXER_CONTROLS(RX_CODEC_DMA_RX_3);
Q6VOICE_RX_MIXER_CONTROLS(WSA_CODEC_DMA_RX_0);
Q6VOICE_RX_MIXER_CONTROLS(WSA_CODEC_DMA_RX_1);

#define Q6VOICE_RX_DAPM_WIDGET(wname, port)					\
	SND_SOC_DAPM_MIXER(wname " Voice Mixer", SND_SOC_NOPM, 0, 0,		\
			   port##_voice_mixer_controls,			\
			   ARRAY_SIZE(port##_voice_mixer_controls))

static const struct snd_soc_dapm_widget q6voice_dapm_widgets[] = {
	SND_SOC_DAPM_AIF_IN("CS-VOICE_DL1", "CS-VOICE Playback", 0, SND_SOC_NOPM, 0, 0),
	SND_SOC_DAPM_AIF_OUT("CS-VOICE_UL1", "CS-VOICE Capture", 0, SND_SOC_NOPM, 0, 0),
	SND_SOC_DAPM_MIXER("CS-Voice Capture Mixer", SND_SOC_NOPM, 0, 0,
			   cs_voice_tx_mixer_controls,
			   ARRAY_SIZE(cs_voice_tx_mixer_controls)),
	SND_SOC_DAPM_AIF_IN("VOICEMMODE1_DL1", "VOICEMMODE1 Playback", 0, SND_SOC_NOPM, 0, 0),
	SND_SOC_DAPM_AIF_OUT("VOICEMMODE1_UL1", "VOICEMMODE1 Capture", 0, SND_SOC_NOPM, 0, 0),
	SND_SOC_DAPM_MIXER("VoiceMMode1 Capture Mixer", SND_SOC_NOPM, 0, 0,
			   voicemmode1_tx_mixer_controls,
			   ARRAY_SIZE(voicemmode1_tx_mixer_controls)),
	Q6VOICE_RX_DAPM_WIDGET("PRI_MI2S_RX", PRIMARY_MI2S_RX),
	Q6VOICE_RX_DAPM_WIDGET("SEC_MI2S_RX", SECONDARY_MI2S_RX),
	Q6VOICE_RX_DAPM_WIDGET("TERT_MI2S_RX", TERTIARY_MI2S_RX),
	Q6VOICE_RX_DAPM_WIDGET("QUAT_MI2S_RX", QUATERNARY_MI2S_RX),
	Q6VOICE_RX_DAPM_WIDGET("QUIN_MI2S_RX", QUINARY_MI2S_RX),
	Q6VOICE_RX_DAPM_WIDGET("SEN_MI2S_RX", SENARY_MI2S_RX),
	Q6VOICE_RX_DAPM_WIDGET("RX_CODEC_DMA_RX_0", RX_CODEC_DMA_RX_0),
	Q6VOICE_RX_DAPM_WIDGET("RX_CODEC_DMA_RX_1", RX_CODEC_DMA_RX_1),
	Q6VOICE_RX_DAPM_WIDGET("RX_CODEC_DMA_RX_2", RX_CODEC_DMA_RX_2),
	Q6VOICE_RX_DAPM_WIDGET("RX_CODEC_DMA_RX_3", RX_CODEC_DMA_RX_3),
	Q6VOICE_RX_DAPM_WIDGET("WSA_CODEC_DMA_RX_0", WSA_CODEC_DMA_RX_0),
	Q6VOICE_RX_DAPM_WIDGET("WSA_CODEC_DMA_RX_1", WSA_CODEC_DMA_RX_1),
};

#define Q6VOICE_TX_DAPM_ROUTES(mix_name, ul_widget)		\
	{ mix_name, "PRI_MI2S_TX", "PRI_MI2S_TX" },		\
	{ mix_name, "SEC_MI2S_TX", "SEC_MI2S_TX" },		\
	{ mix_name, "TERT_MI2S_TX", "TERT_MI2S_TX" },		\
	{ mix_name, "QUAT_MI2S_TX", "QUAT_MI2S_TX" },		\
	{ mix_name, "QUIN_MI2S_TX", "QUIN_MI2S_TX" },		\
	{ mix_name, "SEN_MI2S_TX", "SEN_MI2S_TX" },		\
	{ mix_name, "TX_CODEC_DMA_TX_0", "TX_CODEC_DMA_TX_0" },	\
	{ mix_name, "TX_CODEC_DMA_TX_1", "TX_CODEC_DMA_TX_1" },	\
	{ mix_name, "TX_CODEC_DMA_TX_2", "TX_CODEC_DMA_TX_2" },	\
	{ mix_name, "TX_CODEC_DMA_TX_3", "TX_CODEC_DMA_TX_3" },	\
	{ mix_name, "TX_CODEC_DMA_TX_4", "TX_CODEC_DMA_TX_4" },	\
	{ mix_name, "TX_CODEC_DMA_TX_5", "TX_CODEC_DMA_TX_5" },	\
	{ mix_name, "VA_CODEC_DMA_TX_0", "VA_CODEC_DMA_TX_0" },	\
	{ mix_name, "VA_CODEC_DMA_TX_1", "VA_CODEC_DMA_TX_1" },	\
	{ mix_name, "VA_CODEC_DMA_TX_2", "VA_CODEC_DMA_TX_2" },	\
	{ ul_widget, NULL, mix_name }

#define Q6VOICE_RX_DAPM_ROUTES(wname)				\
	{ wname " Voice Mixer", "CS-Voice", "CS-VOICE_DL1" },	\
	{ wname " Voice Mixer", "VoiceMMode1", "VOICEMMODE1_DL1" }, \
	{ wname, NULL, wname " Voice Mixer" }

static const struct snd_soc_dapm_route q6voice_dapm_routes[] = {
	Q6VOICE_TX_DAPM_ROUTES("CS-Voice Capture Mixer", "CS-VOICE_UL1"),
	Q6VOICE_TX_DAPM_ROUTES("VoiceMMode1 Capture Mixer", "VOICEMMODE1_UL1"),

	Q6VOICE_RX_DAPM_ROUTES("PRI_MI2S_RX"),
	Q6VOICE_RX_DAPM_ROUTES("SEC_MI2S_RX"),
	Q6VOICE_RX_DAPM_ROUTES("TERT_MI2S_RX"),
	Q6VOICE_RX_DAPM_ROUTES("QUAT_MI2S_RX"),
	Q6VOICE_RX_DAPM_ROUTES("QUIN_MI2S_RX"),
	Q6VOICE_RX_DAPM_ROUTES("SEN_MI2S_RX"),
	Q6VOICE_RX_DAPM_ROUTES("RX_CODEC_DMA_RX_0"),
	Q6VOICE_RX_DAPM_ROUTES("RX_CODEC_DMA_RX_1"),
	Q6VOICE_RX_DAPM_ROUTES("RX_CODEC_DMA_RX_2"),
	Q6VOICE_RX_DAPM_ROUTES("RX_CODEC_DMA_RX_3"),
	Q6VOICE_RX_DAPM_ROUTES("WSA_CODEC_DMA_RX_0"),
	Q6VOICE_RX_DAPM_ROUTES("WSA_CODEC_DMA_RX_1"),
};

static unsigned int q6voice_reg_read(struct snd_soc_component *component,
				     unsigned int reg)
{
	return 0;
}

static int q6voice_reg_write(struct snd_soc_component *component,
			     unsigned int reg, unsigned int val)
{
	return 0;
}

static const struct snd_soc_component_driver q6voice_dai_component = {
	.name = DRV_NAME,
	.open = q6voice_dai_open,

	.controls = q6voice_kcontrols,
	.num_controls = ARRAY_SIZE(q6voice_kcontrols),
	.dapm_widgets = q6voice_dapm_widgets,
	.num_dapm_widgets = ARRAY_SIZE(q6voice_dapm_widgets),
	.dapm_routes = q6voice_dapm_routes,
	.num_dapm_routes = ARRAY_SIZE(q6voice_dapm_routes),
	.read = q6voice_reg_read,
	.write = q6voice_reg_write,

	/* Needs to probe after q6afe */
	.probe_order = SND_SOC_COMP_ORDER_LATE,
};

static int q6voice_dai_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct device_node *np = dev_of_node(dev);
	struct q6voice *v;
	bool cvd_v2_3;

	cvd_v2_3 = of_property_read_bool(np, "qcom,cvd-v2.3");

	v = q6voice_create(dev, cvd_v2_3);
	if (IS_ERR(v))
		return PTR_ERR(v);

	dev_set_drvdata(dev, v);

	return devm_snd_soc_register_component(dev, &q6voice_dai_component,
					       q6voice_dais,
					       ARRAY_SIZE(q6voice_dais));
}

static const struct of_device_id q6voice_dai_device_id[] = {
	{ .compatible = "qcom,q6voice-dais" },
	{},
};
MODULE_DEVICE_TABLE(of, q6voice_dai_device_id);

static struct platform_driver q6voice_dai_platform_driver = {
	.driver = {
		.name = "q6voice-dai",
		.of_match_table = of_match_ptr(q6voice_dai_device_id),
	},
	.probe = q6voice_dai_probe,
};
module_platform_driver(q6voice_dai_platform_driver);

MODULE_AUTHOR("Stephan Gerhold <stephan@gerhold.net>");
MODULE_DESCRIPTION("Q6Voice DAI driver");
MODULE_LICENSE("GPL");
