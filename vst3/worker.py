"""Private DSP subprocess. Only the VST3's render thread talks to this pipe."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parent.parent

def prepare_library():
    default = Path.home() / "Library/Application Support/MANTICE VST3/Library"
    library = Path(os.environ.get("MANTICE_VST3_DATA", default)).resolve()
    library.mkdir(parents=True, exist_ok=True)
    samples = library / "samples"
    libraries = [(ROOT / "samples", samples),
                 (ROOT / "shared/wavetables", samples / "wavetables/shared")]
    for stock, target in libraries:
        for source in stock.rglob("*"):
            if not source.is_file():
                continue
            destination = target / source.relative_to(stock)
            if not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as file:
                    temporary = Path(file.name)
                    try:
                        with source.open("rb") as original:
                            shutil.copyfileobj(original, file)
                        file.close()
                        os.replace(temporary, destination)
                    finally:
                        temporary.unlink(missing_ok=True)
    os.environ["MANTICE_VST3_DATA"] = str(library)
    os.environ["MANTICE_SAMPLE_DIR"] = str(samples.resolve())


def run():
    # Keep error reports and upstream print() calls out of the binary protocol.
    output = sys.stdout.buffer
    sys.stdout = sys.stderr
    source = sys.stdin.buffer

    def send(data=b"", *, error=False):
        output.write(struct.pack("<I", len(data) | (0x80000000 if error else 0)))
        output.write(data)
        output.flush()

    try:
        prepare_library()
        import numpy as np
        from vst3.automation import CONTROL_COUNT, preset_controls
        from vst3.program import Journey, MAX_STATE, Program
        from vst3.editor_server import start_editor
        program = Program()
        send()
    except Exception as exc:
        send(str(exc).encode("utf-8"), error=True)
        return

    editor_url = None
    while header := source.read(5):
        if len(header) != 5:
            break
        command, length = struct.unpack("<cI", header)
        if length > MAX_STATE:
            break
        data = source.read(length)
        if len(data) != length:
            break
        try:
            if command == b"S":
                program.configure(json.loads(data))
                send(preset_controls(program.serialized.get("params") or program.default_ui).tobytes())
            elif command == b"E":
                editor_url = editor_url or start_editor(program)
                send(editor_url.encode())
            elif command == b"R":
                frames, rate, transpose, restart = struct.unpack_from("<IIiI", data)
                if (frames != 512 or not 8000 <= rate <= 384000 or not -64 <= transpose <= 67
                        or len(data) not in (16, 16 + 4 * CONTROL_COUNT)):
                    raise ValueError("Unsupported audio request.")
                values = np.frombuffer(data, dtype="<f4", offset=16) if len(data) > 16 else None
                audio = program.render(frames, rate, transpose, bool(restart), values)
                journey = program.voice if isinstance(program.voice, Journey) else None
                voice = journey.voice if journey else program.voice
                peaks = [-60.0] * 24
                engine = voice.engine
                for index, value in zip(engine._layer_source_indices, engine.get_peak_meters()):
                    if index < len(peaks):
                        peaks[index] = value
                meters = struct.pack("<24fi", *peaks, journey.index if journey and not journey.done else -1)
                send(audio.tobytes(order="C") + meters)
            else:
                raise ValueError("Unknown MANTICE command.")
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            # If a DSP object could be partially updated, the next request rebuilds it.
            if command == b"R":
                program.voice = None
            send(str(exc).encode("utf-8")[:512], error=True)


if __name__ == "__main__":
    run()
