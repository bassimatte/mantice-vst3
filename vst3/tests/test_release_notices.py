from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vst3 import stage
from vst3.tools.verify_preset_assets import verify


class NoticeStagingTests(unittest.TestCase):
    def test_only_reviewed_legacy_wavetables_ship(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            shared = app / "shared"
            tables = shared / "wavetables"
            stage.copy_tree(stage.ROOT / "shared/wavetables", tables)
            verify(app)
            for relative in ("shared/preset.yaml", "shared/manifest.json",
                             "shared/wavetables/new.wav", "vst3/community.py"):
                with self.subTest(relative=relative):
                    extra = app / relative
                    extra.parent.mkdir(exist_ok=True)
                    extra.touch()
                    with self.assertRaises(ValueError):
                        verify(app)
                    extra.unlink()
            table = next(tables.glob("*.wav"))
            table.write_bytes(b"modified")
            with self.assertRaises(ValueError):
                verify(app)
            table.unlink()
            with self.assertRaises(ValueError):
                verify(app)

    def test_copies_project_upstream_and_wheel_notices(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            resources = root / "resources"
            sdk = root / "sdk"
            python_home = root / "python"
            packages = root / "packages"
            resources.mkdir()
            for relative, content in (
                ("LICENSE", "Bassimat terms"),
                ("AUDIO-CREDITS.md", "Audio rights"),
                ("vst3/NATIVE-CODECS.md", "Rebuild"),
                ("vst3/native-sources.tar.gz", "Source"),
                ("vst3/requirements.txt", "Pins"),
                ("vst3/python-notices/LICENSE.openssl-3.txt", "SSL notice"),
                ("docs/browser-audio/codecs/encoder-source.tar.gz", "WASM source"),
                ("vst3/THIRD_PARTY_NOTICES.md", "Index"),
                ("docs/browser-audio/codecs/NOTICES.txt", "Codec notice"),
                ("sdk/LICENSE.txt", "SDK terms"),
                ("python/lib/python3.12/LICENSE.txt", "Python terms"),
                ("packages/example-1.0.dist-info/METADATA", "Name: example"),
                ("packages/example-1.0.dist-info/licenses/LICENSE", "Wheel terms"),
                ("packages/example-1.0.dist-info/NOTICE", "Wheel notice"),
            ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            with patch.object(stage, "ROOT", root):
                stage.stage_notices(resources, sdk, python_home, packages)
                stage.stage_notices(resources, sdk, python_home, packages)
            notices = resources / "Notices"
            expected = {
                "AUDIO-CREDITS.md": "Audio rights",
                "NATIVE-CODECS.md": "Rebuild",
                "native-sources.tar.gz": "Source",
                "requirements.txt": "Pins",
                "encoder-source.tar.gz": "WASM source",
                "Bassimat Software License.txt": "Bassimat terms",
                "Third-party notices.md": "Index",
                "Steinberg VST3 SDK.txt": "SDK terms",
                "CPython.txt": "Python terms",
                "Python runtime/LICENSE.openssl-3.txt": "SSL notice",
                "Browser codec notices.txt": "Codec notice",
                "Python packages/example-1.0.dist-info/METADATA": "Name: example",
                "Python packages/example-1.0.dist-info/licenses/LICENSE": "Wheel terms",
                "Python packages/example-1.0.dist-info/NOTICE": "Wheel notice",
            }
            for relative, content in expected.items():
                self.assertEqual((notices / relative).read_text(encoding="utf-8"), content)


if __name__ == "__main__":
    unittest.main()
