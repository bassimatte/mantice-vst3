"""Regression coverage for the read-only catalog and portable synced assets."""
from __future__ import annotations

import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from urllib.error import URLError

import numpy as np
import soundfile
import yaml

from vst3.worker import prepare_library


class CommunityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        cls.scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        env = mock.patch.dict(os.environ, {"MANTICE_VST3_DATA": cls.scratch.name})
        env.start()
        cls.addClassCleanup(env.stop)
        prepare_library()

    def setUp(self):
        from vst3 import community, program
        temporary = tempfile.TemporaryDirectory(dir=self.scratch.name)
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        location = mock.patch.object(program, "SAMPLES", self.directory / "samples")
        location.start()
        self.addCleanup(location.stop)
        import os
        environment = mock.patch.dict(os.environ, {"MANTICE_SAMPLE_DIR": str(program.SAMPLES)})
        environment.start()
        self.addCleanup(environment.stop)
        self.community = community
        self.program = program
        self.library = community.CommunityCatalog(self.directory)
        self.library._bundled = {"presets": {}, "synced_at": None}
        self.requests = []

    def fixture(self, preset_id, root, revision, label):
        cm = self.community
        start = self.program.default_params()
        wave = io.BytesIO()
        signal = np.sin(np.arange(4096, dtype=np.float64) * (2 * np.pi * root / 2048))
        soundfile.write(wave, signal, 48000, format="WAV", subtype="FLOAT")
        audio = wave.getvalue()
        table = f"shared/wavetables/{hashlib.sha256(audio).hexdigest()}.wav"
        params = {**start, "name": label, "layers": [
            {**start["layers"][0], "type": "wavetable", "root": float(root), "wavetable_source": table}
        ]}
        path = f"shared/{preset_id}.yaml"
        manifest = {preset_id: {"name": label, "author": "Fixture", "plays": 12}, "removed": "Removed"}
        files = {
            cm.MANIFEST: json.dumps(manifest).encode(),
            table: audio,
            path: yaml.safe_dump(cm.web._ui_params_to_preset(params)).encode(),
        }
        commit = revision * 40
        tree = revision * 39 + "0"
        catalog = [{"type": "blob", "path": name, "sha": cm.git_blob(contents)} for name, contents in files.items()]

        def server(url, limit, etag=None):
            self.requests.append((url, etag))
            if url == f"{cm.API}/commits/main":
                if etag == commit:
                    return None, etag
                return json.dumps({"sha": commit, "commit": {"tree": {"sha": tree}}}).encode(), commit
            if url == f"{cm.API}/git/trees/{tree}?recursive=1":
                return json.dumps({"tree": catalog}).encode(), None
            self.assertTrue(url.startswith(f"{cm.RAW}/{commit}/"), url)
            return files[url.removeprefix(f"{cm.RAW}/{commit}/")], None

        return server, files, table

    def test_revision_and_offline_reopen_with_project_assets(self):
        first, _, _ = self.fixture("amber", 42, "a", "Amber")
        with mock.patch.object(self.community, "get", side_effect=first):
            saved = self.library.refresh()
            reopened = self.community.CommunityCatalog(self.directory)
            self.assertEqual(reopened.snapshot(), saved)
            params = saved["presets"]["amber"]["params"]
            self.assertNotIn("plays", saved["presets"]["amber"]["entry"])
            reference = params["layers"][0]["wavetable_source"]
            packed = self.program.pack({"params": params})
            self.assertIn(reference, packed["assets"])
            voice = self.program.Program()
            voice.configure(packed)
            expected = voice.render(512, 48000, 0, True)
            check_time = datetime(2099, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
            with mock.patch.object(self.community, "datetime", wraps=datetime) as clock:
                clock.now.return_value = check_time
                checked = self.library.refresh()
            self.assertEqual(checked["synced_at"], check_time.isoformat())
            self.assertEqual(reopened.snapshot(), checked)
            self.assertEqual(self.requests[-1], (self.community.API + "/commits/main", "a" * 40))

        second, _, _ = self.fixture("bronze", 61, "b", "Bronze")
        with mock.patch.object(self.community, "get", side_effect=second):
            replacement = self.library.refresh()
        self.assertEqual(list(replacement["presets"]), ["bronze"])
        self.assertEqual(reopened.snapshot(), replacement)
        self.program.sample_path(reference).unlink()
        restored = self.program.Program()
        restored.configure(packed)
        self.assertTrue(np.array_equal(restored.render(512, 48000, 0, True), expected))
        self.assertTrue(self.program.sample_path(reference).is_file())

    def test_failed_or_corrupt_refresh_preserves_the_last_complete_catalog(self):
        server, _, _ = self.fixture("amber", 42, "a", "Amber")
        with mock.patch.object(self.community, "get", side_effect=server):
            saved = self.library.refresh()
        with mock.patch.object(self.community, "get", side_effect=URLError("offline")):
            with self.assertRaises(URLError):
                self.library.refresh()
            self.assertEqual(self.library.snapshot(), saved)
        server, files, table = self.fixture("bronze", 61, "b", "Bronze")
        files[table] = b"incomplete download"
        with mock.patch.object(self.community, "get", side_effect=server):
            with self.assertRaisesRegex(ValueError, "integrity"):
                self.library.refresh()
        self.assertEqual(self.library.snapshot(), saved)
