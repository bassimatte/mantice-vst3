"""Preset and journey playback shared by the VST worker and local editor."""
from __future__ import annotations

import base64
import hashlib
import math
import os
from pathlib import Path
import random
import re
import tempfile
from copy import deepcopy

import numpy as np

from engine import web_server as web
from engine.granular_layer import _PITCH_CACHE
from engine.preset_loader import load_preset
from engine.streaming_engine import StreamingDroneEngine
from .automation import HostControls

ROOT = Path(__file__).resolve().parent.parent
FACTORY_SAMPLES = ROOT / "samples"
SAMPLES = Path(os.environ["MANTICE_SAMPLE_DIR"]).resolve()
MAX_STATE = 48 * 1024 * 1024
MAX_ASSETS = 32 * 1024 * 1024
DEFAULT = "presets/essentials/Warm Pad.yaml"
DEFAULT_WAVETABLE = "wavetables/fm-table_sine-fm-saw-to-mild_designed_phaseplant.wav"


def factory_path(value):
    path = (ROOT / str(value)).resolve()
    if not any(path.is_relative_to(ROOT / folder) for folder in ("presets", "shared")):
        raise ValueError("Choose a factory preset or import a YAML file.")
    if path.suffix != ".yaml" or not path.is_file():
        raise ValueError("Preset file is unavailable.")
    return path


def sample_path(source):
    if not isinstance(source, str) or not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*\.(wav|ogg|flac|mp3)", source, re.I):
        raise ValueError("Invalid sample name.")
    path = (SAMPLES / source).resolve()
    if not path.is_relative_to(SAMPLES) or ".." in Path(source).parts:
        raise ValueError("Invalid sample path.")
    return path


def default_params():
    return web._preset_to_ui_params(load_preset(factory_path(DEFAULT)))


def patch_layers(program):
    for params in [program.get("params"), *(step.get("params") for step in program.get("journey", {}).get("steps", []))]:
        for layer in (params or {}).get("layers", []):
            if layer.get("type") == "wavetable":
                yield layer, "wavetable_source"
            elif layer.get("type") == "granular":
                yield layer, "source"


def pack(program):
    """Embed the nonfactory samples this project references."""
    contents = {}
    total = 0
    program.pop("assets", None)
    for layer, key in patch_layers(program):
        source = layer.get(key)
        if not source:
            continue
        path = sample_path(source)
        bundled_shared = source.startswith("wavetables/shared/") and (ROOT / "shared/wavetables" / path.name).is_file()
        if source in contents or (FACTORY_SAMPLES / source).is_file() or bundled_shared or not path.is_file():
            continue
        size = path.stat().st_size
        total += size
        if total > MAX_ASSETS:
            raise ValueError("This project uses more than 32 MB of imported samples.")
        contents[source] = base64.b64encode(path.read_bytes()).decode("ascii")
    if contents:
        program["assets"] = contents
    return program


def atomic_bytes(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content)
            file.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def unpack(program):
    """Return a playable copy with portable samples materialized in the library."""
    packed = program.get("assets", {})
    program = deepcopy({key: value for key, value in program.items() if key != "assets"})
    total = 0
    restored = {}
    for layer, key in patch_layers(program):
        source = layer.get(key)
        if source not in packed:
            continue
        if source not in restored:
            sample_path(source)
            audio = base64.b64decode(packed[source], validate=True)
            total += len(audio)
            if total > MAX_ASSETS:
                raise ValueError("Project sample data exceeds 32 MB.")
            digest = hashlib.sha256(audio).hexdigest()
            path = sample_path(source)
            if path.is_file() and path.read_bytes() != audio:
                folder = "wavetables" if key == "wavetable_source" else "freesound_cache"
                path = SAMPLES / folder / (digest + path.suffix)
            if not path.is_file():
                atomic_bytes(path, audio)
            restored[source] = path.relative_to(SAMPLES).as_posix()
        layer[key] = restored[source]
    return program


def engine_params(params):
    # Some project YAMLs refer to previously cached Freesound previews. All
    # other sample sources must resolve inside the MANTICE library.
    for layer, key in patch_layers({"params": params}):
        source = layer.get(key)
        if source:
            sample_path(source)
    preset = web._ui_params_to_preset(params)
    layers = preset["layers"]
    for layer in layers:
        if layer["type"] == "wavetable" and not layer["wavetable_source"]:
            layer["wavetable_source"] = DEFAULT_WAVETABLE
    if any(layer["type"] != "granular" and layer["voices"] < 1 for layer in layers):
        raise ValueError("Each pitched layer needs at least one voice.")
    return preset


def transposed(preset, semitones):
    if not semitones:
        return preset
    preset = deepcopy(preset)
    ratio = 2 ** (semitones / 12)
    preset["tonic_hz"] *= ratio
    for layer in preset["layers"]:
        layer["root"] *= ratio
        if layer["type"] == "granular":
            native_root = layer.get("sample_root_hz") or _PITCH_CACHE.get(layer.get("source"))
            if not native_root:
                layer["pitch_semitones"] += semitones
    return preset


class Voice:
    """An engine and its own RNG streams, including when a second voice morphs in."""

    def __init__(self, preset, seed, rate, transpose=0):
        self.engine = StreamingDroneEngine(preset, seed=seed, render_mode=True, sample_rate=rate)
        self.engine.host_pitch_ratio = 2 ** (transpose / 12)
        self.capture_rng()

    def capture_rng(self):
        self.py_state = random.getstate()
        self.np_state = np.random.get_state()

    def render(self, frames, host_controls=None):
        random.setstate(self.py_state)
        np.random.set_state(self.np_state)
        audio = self.engine.next_chunk(frames, host_controls)
        self.capture_rng()
        return audio


class Journey:
    """Incremental hold and smoothstep morph with a warmed incoming voice."""

    def __init__(self, steps, loop, seed, rate, transpose):
        self.steps = steps
        self.order = list(range(len(steps)))
        if loop == "pingpong":
            self.order += list(reversed(self.order[1:-1]))
        self.repeat = loop in ("loop", "pingpong")
        self.seed, self.rate, self.transpose = seed, rate, transpose
        self.slot = 0
        self.position = 0
        self.next_voice = None
        self.done = False
        self.voice = self.make_voice(0)

    @property
    def index(self):
        return self.order[self.slot]

    def make_voice(self, slot):
        preset, hold, morph = self.steps[self.order[slot]]
        return Voice({**transposed(preset, self.transpose), "duration": max(1, hold + morph)},
                     self.seed, self.rate, self.transpose)

    def render(self, frames, host_controls=None):
        output = np.zeros((frames, 2), dtype=np.float32)
        written = 0
        while written < frames and not self.done:
            _, hold, morph = self.steps[self.index]
            next_slot = (self.slot + 1) % len(self.order)
            last = next_slot == 0 and not self.repeat
            hold_frames = round(hold * self.rate)
            morph_frames = 0 if last else round(morph * self.rate)
            is_hold = self.position < hold_frames
            remaining = hold_frames + (0 if is_hold else morph_frames) - self.position
            if remaining <= 0:
                if last:
                    self.done = True
                    break
                self.slot, self.position = next_slot, 0
                self.voice = self.next_voice or self.make_voice(next_slot)
                self.next_voice = None
                continue
            count = min(frames - written, remaining)
            audio = self.voice.render(count, host_controls)
            if not is_hold:
                if self.next_voice is None:
                    self.next_voice = self.make_voice(next_slot)
                x = (self.position - hold_frames + np.arange(count)) / morph_frames
                fade = (x * x * (3 - 2 * x))[:, None]
                audio = audio * (1 - fade) + self.next_voice.render(count, host_controls) * fade
            elif 0 < morph_frames and remaining <= self.rate // 2:
                if self.next_voice is None:
                    self.next_voice = self.make_voice(next_slot)
                self.next_voice.render(count, host_controls)
            elif last:
                # A finite journey can end without a discontinuity.
                fade = np.minimum(1, (remaining - np.arange(count)) / max(1, self.rate * 0.02))
                audio = audio * fade[:, None]
            output[written:written + count] = audio
            written += count
            self.position += count
        return output


def seconds(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Journey time must be finite.")
    return min(max(value, 0.0), 3600.0)


class Program:
    def __init__(self):
        self.seed = 42
        self.default_ui = default_params()
        self.preset = engine_params(self.default_ui)
        self.host_controls = HostControls()
        self.steps = []
        self.loop = "none"
        self.voice = None
        self.rate = self.transpose = None
        self.pending = False
        self.crossfade = 0.1
        self.serialized = {}

    def configure(self, state):
        state = unpack(state)
        preset = engine_params(state.get("params") or self.default_ui)
        seed = int(state.get("seed", 42)) & 0x7FFFFFFF
        steps = []
        journey = state.get("journey") or {}
        for step in (journey.get("steps") or [])[:32]:
            data = step.get("params")
            from_file = None if data else load_preset(factory_path(step["preset_path"]))
            steps.append((engine_params(data) if data else from_file, seconds(step["hold_s"]), seconds(step["morph_s"])))
        steps = steps if len(steps) >= 2 else []
        if steps and not any(hold or morph for _, hold, morph in steps):
            raise ValueError("Give at least one journey step a duration.")
        loop = journey.get("loop", "none")
        crossfade = min(3.0, max(0.02, seconds(state.get("crossfade", 0.1))))
        if self.seed != seed or self.steps != steps or self.loop != loop:
            self.voice = None
        self.pending = self.pending or self.preset != preset
        self.seed, self.preset, self.steps, self.loop = seed, preset, steps, loop
        self.crossfade = crossfade
        self.serialized = state

    def render(self, frames, rate, transpose, restart, controls=None):
        if restart or rate != self.rate or self.voice is None:
            self.voice = (Journey(self.steps, self.loop, self.seed, rate, transpose) if self.steps
                          else Voice(transposed(self.preset, transpose), self.seed, rate, transpose))
        elif self.steps and transpose != self.transpose:
            self.voice.transpose = transpose  # use the new key for the next voice of an evolving morph
        elif not self.steps and (self.pending or transpose != self.transpose):
            engine = self.voice.engine
            engine.host_pitch_ratio = 2 ** (transpose / 12)
            preset = transposed(self.preset, transpose)
            accepted, _ = engine.queue_live_controls(preset)
            if not accepted:
                engine.reload(preset, min(0.05, self.crossfade) if transpose != self.transpose else self.crossfade)
        self.pending = False
        self.rate, self.transpose = rate, transpose
        audio = self.voice.render(frames, self.host_controls.update(controls))
        return np.nan_to_num(audio, nan=0.0, posinf=0.0, neginf=0.0).clip(-1, 1).astype("<f4")
