"""VST3 sound controls and their live DSP destinations."""
from __future__ import annotations

import csv
from dataclasses import dataclass
import math
from pathlib import Path

import numpy as np

from engine.granular_layer import StreamingGranularLayer
from engine.streaming_engine import LayerDistortion, StreamingLayer, StreamingSubtractiveLayer
from engine.wavetable_layer import StreamingWavetableLayer


@dataclass(frozen=True)
class Control:
    key: str
    title: str
    unit: str
    minimum: float
    maximum: float
    default: float
    logarithmic: bool
    input: str

    def plain(self, value):
        if self.logarithmic:
            return self.minimum * (self.maximum / self.minimum) ** value
        return self.minimum + (self.maximum - self.minimum) * value

    def normalized(self, value):
        value = float(value)
        if not math.isfinite(value):
            value = self.default
        value = max(self.minimum, min(self.maximum, value))
        if self.logarithmic:
            return math.log(value / self.minimum) / math.log(self.maximum / self.minimum)
        return (value - self.minimum) / (self.maximum - self.minimum)

    def preset_value(self, params):
        for key in self.key.split("."):
            params = params.get(key) if isinstance(params, dict) else None
        return self.default if params is None else params


def load_controls():
    groups = {"GLOBAL": [], "LAYER": []}
    for row in Path(__file__).with_name("automation.def").read_text().splitlines():
        if not row or row.startswith("//"):
            continue
        group, fields = row[:-1].split("(", 1)
        key, title, unit, low, high, default, logarithmic, element = next(csv.reader([fields], skipinitialspace=True))
        groups[group].append(Control(key, title, unit, float(low), float(high), float(default),
                                     logarithmic == "true", element))
    return tuple(groups["GLOBAL"]), tuple(groups["LAYER"])


GLOBAL_CONTROLS, LAYER_CONTROLS = load_controls()
LAYER_LIMIT = 24
CONTROL_COUNT = len(GLOBAL_CONTROLS) + LAYER_LIMIT * len(LAYER_CONTROLS)


def preset_controls(params):
    def value(control, obj):
        if control.key == "speed":
            obj = obj.get("spatial_motion") or obj
        return control.normalized(control.preset_value(obj))

    layers = params.get("layers", [])
    controls = [value(control, params) for control in GLOBAL_CONTROLS]
    for index in range(LAYER_LIMIT):
        layer = layers[index] if index < len(layers) else {}
        controls.extend(value(control, layer) for control in LAYER_CONTROLS)
    return np.asarray(controls, dtype="<f4")


_LAYER_CURVE_KEYS = {
    "filter_lfo_rate": "lfo_rate",
    "position": "granular_position",
}
_GLOBAL_CURVE_KEYS = {
    "reverb.mix": "reverb_mix",
    "reverb.decay_trim": "reverb_decay_trim",
    "binaural.beat_hz": "binaural_beat_hz",
    "shimmer.wet": "shimmer_wet",
    "master.eq_air_db": "master_air_db",
    "master.output_gain_db": "master_output_db",
}
_PANNER_KEYS = ("width", "speed", "elevation", "elevation_speed", "elevation_range")
_GRAIN_ATTRS = {
    "grain_size": "grain_size_ms", "density": "density", "position": "position", "scatter": "scatter",
    "pitch_spread": "pitch_spread", "position_chaos": "position_chaos", "mix": "mix",
}
_WAVETABLE_ATTRS = {
    "wavetable_position": "position", "wavetable_scan_rate": "scan_rate", "wavetable_tremor_rate": "tremor_rate",
}


class HostControls:
    def __init__(self):
        self.previous = None
        self.global_values = {}
        self.layer_values = {}

    def update(self, values):
        if values is None:
            self.previous = None
            self.global_values.clear()
            self.layer_values.clear()
        elif self.previous is None or not np.array_equal(values, self.previous):
            self.previous = values
            self.global_values = self.decode(GLOBAL_CONTROLS, values[:len(GLOBAL_CONTROLS)])
            layers = values[len(GLOBAL_CONTROLS):].reshape(LAYER_LIMIT, len(LAYER_CONTROLS))
            self.layer_values = {int(slot): self.decode(LAYER_CONTROLS, layers[slot])
                                 for slot in np.flatnonzero((layers >= 0).any(axis=1))}
        return self.apply if self.global_values or self.layer_values else None

    @staticmethod
    def decode(controls, values):
        return {control.key: control.plain(min(float(value), 1.0))
                for control, value in zip(controls, values) if math.isfinite(value) and value >= 0}

    def apply(self, engine, ramps, frames):
        for slot, index in enumerate(engine._layer_source_indices):
            values = self.layer_values.get(index)
            if values:
                for key in values:
                    ramps.get("layer", {}).get(slot, {}).pop(_LAYER_CURVE_KEYS.get(key, key), None)
                self.apply_layer(engine, slot, values, frames)
        for key in self.global_values:
            ramps.get("global", {}).pop(_GLOBAL_CURVE_KEYS.get(key, key), None)
        if self.global_values:
            self.apply_global(engine, self.global_values)

    @staticmethod
    def apply_layer(engine, slot, values, frames):
        layer = engine.layers[slot]
        if "volume_db" in values:
            base = engine._layer_base_volume_db[slot]
            if hasattr(layer, "_gain"):
                layer._gain = np.float32(10.0 ** (base / 20.0))
            muted = engine.preset["layers"][engine._layer_source_indices[slot]].get("muted", False)
            gain = 0.0 if muted else 10.0 ** ((values["volume_db"] - base) / 20.0)
            if abs(gain - float(engine._layer_control_target[slot])) > 1e-7:
                engine._layer_control_target[slot] = gain
                engine._layer_control_remaining[slot] = max(1, int(engine.SR * 0.01))

        panner = engine.panners[slot]
        if "pan" in values:
            panner.base_pan = (values["pan"] + 1.0) * 0.5
        for attr in _PANNER_KEYS:
            if attr in values:
                setattr(panner, attr, values[attr])

        layer_filter = engine.filters[slot]
        cutoff = values.get("filter_cutoff")
        rebuild = False
        if cutoff is not None:
            # Smooth each block in log-frequency while keeping filter history.
            previous = layer_filter.base_cutoff
            if layer_filter.filter_type in ("lp", "hp", "bp"):
                alpha = math.exp(-frames / (0.008 * engine.SR))
                cutoff *= (max(20, previous) / cutoff) ** alpha
            if abs(cutoff - previous) > 0.01:
                layer_filter.base_cutoff = cutoff
                rebuild = True
                if layer_filter.filter_type == "comb":
                    layer_filter._init_comb(cutoff)
        resonance = values.get("filter_resonance")
        if resonance is not None and (not layer_filter.host_resonance or layer_filter.resonance != resonance):
            layer_filter.resonance = resonance
            layer_filter.host_resonance = True
            rebuild = True
        if rebuild and layer_filter.filter_type in ("lp", "hp", "bp"):
            layer_filter._build_filter(layer_filter.base_cutoff)
        if "filter_lfo_rate" in values:
            layer_filter.lfo_rate = values["filter_lfo_rate"]
        if "filter_lfo_depth" in values:
            layer_filter.lfo_depth = values["filter_lfo_depth"]

        chorus = engine.choruses[slot]
        if "chorus_depth" in values:
            chorus.depth = values["chorus_depth"]
            chorus.center_delay = max(chorus.center_delay, int(chorus.depth * chorus._sample_rate) + 16)
        for attribute in ("rate", "mix"):
            key = "chorus_" + attribute
            if key in values:
                setattr(chorus, attribute, values[key])
        drive = values.get("distortion_drive")
        if drive is not None:
            distortion = engine.distortions[slot]
            if drive > 0 and distortion._aa_sos is None:
                engine.distortions[slot] = LayerDistortion(drive, distortion.dist_type, distortion._sample_rate)
            else:
                distortion.drive = drive
        for name, effect, attributes in (
            ("flanger_", engine.flangers[slot], ("wet", "rate", "depth", "feedback")),
            ("phaser_", engine.phasers[slot], ("wet", "rate", "depth", "center_hz", "feedback")),
        ):
            for attribute in attributes:
                if name + attribute in values:
                    setattr(effect, attribute, values[name + attribute])

        root = values.get("root")
        if root is not None:
            root *= engine.host_pitch_ratio
        if isinstance(layer, StreamingLayer):
            if root is not None:
                ratio = root / max(1.0, getattr(layer, "_host_root", layer.cfg["root"]))
                layer.carrier_freqs *= ratio
                layer.mod_freqs *= ratio
                layer._mod_omega *= ratio
                layer._host_root = root
            if "fm_index" in values:
                layer.fm_indices.fill(values["fm_index"])
            if "drift" in values:
                layer.drifts.fill(values["drift"])
            for attribute in ("noise_amount", "harmonic_decay"):
                if attribute in values:
                    setattr(layer, attribute, values[attribute])
            if "spread" in values:
                center = np.float32(np.pi / 4)
                half = np.float32(values["spread"] * np.pi / 8) if len(layer.carrier_freqs) > 1 else 0
                layer._voice_pan_angles = np.linspace(center - half, center + half, len(layer.carrier_freqs), dtype=np.float32)
            if "blend" in values and len(layer.carrier_freqs) > 1:
                positions = np.linspace(-1, 1, len(layer.carrier_freqs), dtype=np.float32)
                layer._blend_weights = 1 - (1 - values["blend"]) * np.abs(positions)
        elif isinstance(layer, StreamingSubtractiveLayer):
            if root is not None and root != layer.root:
                ratio = root / layer.root
                layer.osc1_freqs *= ratio
                layer.osc2_freqs *= ratio
                layer.sub_freq *= ratio
                layer.root = root
            if "detune_cents" in values:
                layer.set_detune_cents(values["detune_cents"])
            for attribute in ("sub_mix", "drift"):
                if attribute in values:
                    setattr(layer, attribute, values[attribute])
        elif isinstance(layer, StreamingGranularLayer):
            if root is not None:
                old_root = getattr(layer, "_host_root", layer.cfg.get("root") or 110.0)
                layer._base_ratio *= root / old_root
                layer._host_root = root
            for key, attribute in _GRAIN_ATTRS.items():
                if key in values:
                    setattr(layer, attribute, values[key])
            if "pitch_semitones" in values:
                old_pitch = getattr(layer, "_host_pitch", layer.cfg.get("pitch_semitones", 0))
                layer._base_ratio *= 2.0 ** ((values["pitch_semitones"] - old_pitch) / 12)
                layer._host_pitch = values["pitch_semitones"]
        elif isinstance(layer, StreamingWavetableLayer):
            layer.set_live_pitch(root if root is not None else layer.root,
                                 values.get("wavetable_detune_cents", layer.detune))
            spread = values.get("wavetable_unison_spread", layer.unison_spread)
            blend = values.get("wavetable_unison_blend", layer.unison_blend)
            if (spread, blend) != (layer.unison_spread, layer.unison_blend):
                layer.set_unison_mix(spread, blend)
            for key, attribute in _WAVETABLE_ATTRS.items():
                if key in values:
                    setattr(layer, attribute, values[key])
            layer.audio_rate_scan = bool(layer.cfg.get("wavetable_audio_rate_scan")) or layer.scan_rate > 20
            if "wavetable_scan_start" in values or "wavetable_scan_end" in values:
                start = values.get("wavetable_scan_start", layer.cfg.get("wavetable_scan_start", 0))
                end = values.get("wavetable_scan_end", layer.cfg.get("wavetable_scan_end", 1))
                layer.scan_start, layer.scan_end = sorted((start, end))
            if "wavetable_tremor_amount" in values:
                layer.tremor_amount = min(values["wavetable_tremor_amount"], layer.frame_count - 1)

    @staticmethod
    def apply_global(engine, values):
        if "saturation" in values:
            engine.saturation = values["saturation"]
        for key, target, attribute in (
            ("reverb.mix", engine._reverb, "mix"), ("reverb.modulation_depth", engine._reverb, "mod_depth"),
            ("shimmer.wet", engine._shimmer, "wet"), ("shimmer.feedback", engine._shimmer, "feedback"),
            ("flanger.wet", engine._master_flanger, "wet"), ("flanger.rate", engine._master_flanger, "rate"),
            ("flanger.depth", engine._master_flanger, "depth"), ("flanger.feedback", engine._master_flanger, "feedback"),
        ):
            if key in values:
                setattr(target, attribute, values[key])
        if "reverb.decay_trim" in values:
            engine._reverb.decay = 0.60 + values["reverb.decay_trim"] * 0.36
        if "reverb.pre_delay_ms" in values:
            engine._reverb.set_live_pre_delay(values["reverb.pre_delay_ms"])
        for name, config in (("binaural", engine._binaural_cfg), ("earth", engine.earth_cfg), ("air", engine.air_cfg)):
            if config:
                for key, value in values.items():
                    if key.startswith(name + "."):
                        config[key.split(".", 1)[1]] = value
        master = {key[7:]: value for key, value in values.items() if key.startswith("master.")}
        if master:
            engine._master.set_live_controls(master)
