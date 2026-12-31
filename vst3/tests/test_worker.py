"""Integration tests for preset DSP, worker IPC, portable data, and editor calls."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import struct
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import build_opener, HTTPCookieProcessor, Request

import numpy as np
import soundfile
import yaml

from vst3.worker import prepare_library


class WorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        environment = mock.patch.dict(os.environ, {"MANTICE_VST3_DATA": cls.scratch.name})
        environment.start()
        cls.addClassCleanup(environment.stop)
        prepare_library()
        from vst3 import program
        paths = mock.patch.object(program, "SAMPLES", (Path(cls.scratch.name) / "samples").resolve())
        paths.start()
        cls.addClassCleanup(paths.stop)

    def test_factory_library(self):
        from vst3.program import Program, ROOT
        from engine import web_server as web
        from engine.preset_loader import load_preset
        paths = sorted((ROOT / "presets").rglob("*.yaml"))
        self.assertGreaterEqual(len(paths), 70)
        for path in paths:
            for rate in (44100, 48000, 96000):
                with self.subTest(preset=path.name, rate=rate):
                    program = Program()
                    program.configure({"params": web._preset_to_ui_params(load_preset(path))})
                    peak = 0.0
                    for block in range(48):
                        result = program.render(512, rate, 0, False)
                        self.assertTrue(np.all(np.isfinite(result)))
                        peak = max(peak, np.max(np.abs(result)))
                        if block >= 7 and peak > 1e-5:
                            break
                    self.assertGreater(peak, 1e-5)

    def test_legacy_community_patches_still_play_from_project_state(self):
        from vst3.program import Program, ROOT
        from engine import web_server as web
        paths = sorted((ROOT / "shared").glob("*.yaml"))
        self.assertGreaterEqual(len(paths), 58)
        for path in paths:
            with self.subTest(preset=path.name):
                data = yaml.safe_load(path.read_text())
                from vst3.program import SAMPLES
                with mock.patch.object(web, "_SAMPLES_DIR", SAMPLES):
                    web._materialize_shared_wavetables(data)
                program = Program()
                program.configure({"params": web._preset_to_ui_params(data)})
                result = np.concatenate([program.render(512, 48000, 0, False) for _ in range(8)])
                self.assertGreater(np.max(np.abs(result)), 1e-5)

    def test_embedded_assets_roundtrip(self):
        from vst3.program import default_params, pack, Program, SAMPLES
        patch = default_params()
        sample = SAMPLES / "freesound_cache/fixture.wav"
        table = SAMPLES / "wavetables/fixture.wav"
        sample.parent.mkdir(exist_ok=True)
        wave = np.sin(np.arange(4096, dtype=np.float64) * (2 * np.pi * 13 / 2048))
        for path in (sample, table):
            soundfile.write(path, wave, 48000, subtype="FLOAT")
        patch["layers"] = [
            {**patch["layers"][0], "type": "granular", "source": "freesound_cache/fixture.wav"},
            {**patch["layers"][0], "type": "wavetable", "wavetable_source": "wavetables/fixture.wav"},
        ]
        dry = Program()
        dry.configure({"params": patch})
        expected = dry.render(512, 48000, 3, True)
        bundle = pack({"params": patch, "seed": 42})
        self.assertEqual(len(bundle["assets"]), 2)
        sample.unlink()
        table.unlink()
        restored = Program()
        restored.configure(bundle)
        self.assertTrue(sample.exists() and table.exists())
        self.assertTrue(np.array_equal(expected, restored.render(512, 48000, 3, True)))

    def test_journey(self):
        from vst3.program import default_params, Program
        preset = default_params()
        second = {**preset, "layers": [{**layer, "root": layer["root"] * 1.5} for layer in preset["layers"]]}
        steps = [{"params": params, "hold_s": 0.06, "morph_s": 0.04} for params in (preset, second)]
        program = Program()
        program.configure({"params": preset, "journey": {"steps": steps, "loop": "none"}})
        blocks = [program.render(512, 48000, 0, False) for _ in range(20)]
        self.assertGreater(np.max(np.abs(blocks[6])), 0.01)
        self.assertEqual(np.max(np.abs(blocks[-1])), 0)
        program.configure({"params": preset, "journey": {"steps": steps, "loop": "loop"}})
        blocks = [program.render(512, 48000, 0, False) for _ in range(34)]
        self.assertGreater(np.max(np.abs(blocks[-1])), 0.01)

    def test_host_controls_keep_layer_slots_and_override_preset_curves(self):
        from vst3.automation import CONTROL_COUNT, GLOBAL_CONTROLS, LAYER_CONTROLS
        from vst3.program import Program, default_params

        preset = default_params()
        first = preset["layers"][0]
        preset["layers"] = [
            {**first, "muted": True},
            {**first, "muted": False, "type": "subtractive", "filter_type": "lp", "filter_cutoff": 20,
             "automation": {"filter_cutoff": {"enabled": True, "start": 80, "end": 80}}},
        ]
        program = Program()
        program.configure({"params": preset})
        values = np.full(CONTROL_COUNT, -1, dtype="<f4")
        layer2 = len(GLOBAL_CONTROLS) + len(LAYER_CONTROLS)
        cutoff = next(i for i, control in enumerate(LAYER_CONTROLS) if control.key == "filter_cutoff")
        root = next(i for i, control in enumerate(LAYER_CONTROLS) if control.key == "root")
        grain = next(i for i, control in enumerate(LAYER_CONTROLS) if control.key == "density")
        values[layer2 + cutoff] = LAYER_CONTROLS[cutoff].normalized(6000)
        values[layer2 + root] = LAYER_CONTROLS[root].normalized(330)
        values[layer2 + grain] = 1  # A granular-only control is safe on a subtractive layer.
        for _ in range(10):
            audio = program.render(512, 48000, 12, False, values)
        engine = program.voice.engine
        self.assertEqual(engine._layer_source_indices, [1])
        self.assertAlmostEqual(engine.layers[0].root, 660, places=3)
        self.assertGreater(engine.filters[0].base_cutoff, 5900)
        self.assertGreater(np.max(np.abs(audio)), 0.01)
        self.assertEqual(program.serialized["params"]["layers"][1]["filter_cutoff"], 20)

    def test_editor_jobs(self):
        from vst3.automation import CONTROL_COUNT
        from vst3.program import ROOT
        with socket.socket() as test_socket:
            try:
                test_socket.bind(("127.0.0.1", 0))
            except PermissionError:
                self.skipTest("Loopback networking is unavailable in this sandbox")
        command = [sys.executable, "-s", "-B", "-m", "vst3.worker"]
        with subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
            def receive():
                size, = struct.unpack("<I", worker.stdout.read(4))
                return bool(size & 0x80000000), worker.stdout.read(size & 0x7FFFFFFF)

            def send(command, data=b""):
                worker.stdin.write(struct.pack("<cI", command, len(data)) + data)
                worker.stdin.flush()
                return receive()

            try:
                self.assertEqual(receive(), (False, b""))
                failed, controls = send(b"S", b"{}")
                self.assertFalse(failed, controls)
                self.assertEqual(len(controls), CONTROL_COUNT * 4)
                failed, url = send(b"E")
                self.assertFalse(failed, url)
                origin = url.decode().split("/vst3/open/")[0]
                opener = build_opener(HTTPCookieProcessor())
                import time
                for attempt in range(20):
                    try:
                        self.assertIn(b"MANTICE", opener.open(url.decode(), timeout=6).read())
                        break
                    except URLError:
                        if attempt == 19:
                            raise
                        time.sleep(0.1)
                with self.assertRaises(HTTPError) as no_cookie:
                    build_opener().open(origin + "/vst3/current", timeout=6)
                self.assertEqual(no_cookie.exception.code, 403)

                def request(path, data=None, payload=None, headers=None):
                    fields = {"Origin": origin}
                    fields.update(headers or {})
                    if data is not None:
                        fields["Content-Type"] = "application/json"
                        payload = json.dumps(data).encode()
                    try:
                        with opener.open(Request(origin + path, data=payload, headers=fields), timeout=30) as reply:
                            return reply.read()
                    except HTTPError as exc:
                        self.fail(f"{path}: HTTP {exc.code}: {exc.read().decode(errors='replace')}")

                params = json.loads(request("/vst3/current"))["params"]
                presets = json.loads(request("/api/presets"))
                self.assertGreaterEqual(len(presets), 74)
                self.assertTrue(all(entry["source"] == "official" for entry in presets))
                self.assertTrue(json.loads(request("/api/generate", {"mood": "massive", "seed": 9}))["ok"])
                self.assertTrue(json.loads(request("/api/mutate", {"params": params, "amount": 0.25}))["ok"])
                wav = io.BytesIO()
                soundfile.write(wav, np.sin(np.arange(2048) * 0.07), 48000, format="WAV")
                imported = json.loads(request("/api/wavetables/import", payload=wav.getvalue(),
                                              headers={"Content-Type": "audio/wav", "X-Filename": "Fixture.wav"}))
                self.assertTrue(imported["ok"], imported)
                patch = {**params, "layers": [
                    {**params["layers"][0], "type": "wavetable", "wavetable_source": imported["source"]}
                ]}
                packed = json.loads(request("/vst3/pack", {"params": patch}))
                self.assertIn(imported["source"], packed["assets"])
                failed, controls = send(b"S", json.dumps(packed).encode())
                self.assertFalse(failed, controls)
                self.assertEqual(len(controls), CONTROL_COUNT * 4)
                self.assertTrue(json.loads(request("/vst3/automation"))["layer"])
                failed, raw = send(b"R", struct.pack("<IIiI", 512, 48000, 0, 1))
                self.assertFalse(failed, raw)
                self.assertEqual(len(raw), 4196)
                self.assertGreater(np.max(np.abs(np.frombuffer(raw[:4096], "<f4"))), 0.01)
                entry = {"name": "  Brass & Glass  ", "params": patch, "seed": 17, "seedLocked": True}
                saved = json.loads(request("/vst3/my-presets", entry))
                self.assertTrue(saved["ok"], saved)
                saved_path = saved["preset"]["path"]
                self.assertEqual(saved["preset"]["name"], "Brass & Glass")
                self.assertIn(saved["preset"], json.loads(request("/vst3/my-presets"))["presets"])
                imported_file = Path(os.environ["MANTICE_SAMPLE_DIR"]) / imported["source"]
                original_audio = imported_file.read_bytes()
                imported_file.unlink()
                restored = json.loads(request("/api/preset/load?path=" + quote(saved_path)))
                self.assertTrue(restored["saved"])
                self.assertEqual((restored["seed"], restored["seedLocked"]), (17, True))
                self.assertEqual(restored["params"], {**patch, "name": "Brass & Glass"})
                self.assertEqual(imported_file.read_bytes(), original_audio)

                saved = json.loads(request("/vst3/my-presets", {**entry, "name": "Updated", "path": saved_path}))
                self.assertEqual(saved["preset"]["path"], saved_path)
                self.assertEqual(json.loads(request("/vst3/my-presets"))["presets"], [saved["preset"]])
                self.assertFalse(json.loads(request("/vst3/my-presets", {**entry, "path": presets[0]["path"]}))["ok"])
                self.assertFalse(json.loads(request("/api/preset/load?path=" + quote(saved_path + "/")))["ok"])
                for path, data in (
                    ("/api/gallery", None), ("/api/load-shared?id=test", None),
                    ("/vst3/community/refresh", b"{}"), ("/api/share", b"{}"), ("/api/rename-shared", b"{}"),
                    ("/api/gallery/play", b"{}"), ("/vst3/render", b"{}"), ("/vst3/render-journey", b"{}"),
                ):
                    with self.subTest(path=path), self.assertRaises(HTTPError) as disabled:
                        opener.open(Request(origin + path, data=data, headers={"Origin": origin}))
                    self.assertEqual(disabled.exception.code, 404)
            finally:
                worker.stdin.close()
                worker.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
