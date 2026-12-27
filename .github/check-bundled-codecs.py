"""Run with the extracted plug-in's own Python."""
from pathlib import Path
import importlib.metadata as md
import sys
import io
import ctypes
import numpy as np
import lameenc
import soundfile as sf

root = Path(sys.executable).resolve().parents[1]
assert Path(sys.prefix).resolve() == root
pins = (root.parent / 'Notices/requirements.txt').read_text()
for line in pins.splitlines():
    if '==' in line:
        name, want = line.split('==')
        assert md.version(name) == want, name
        assert Path(md.distribution(name).locate_file('')).resolve().is_relative_to(root)
assert Path(lameenc.__file__).resolve().is_relative_to(root)
assert sf.__libsndfile_version__ == '1.2.2'
dyld = ctypes.CDLL(None)
dyld._dyld_get_image_name.restype = ctypes.c_char_p
loaded = [Path(dyld._dyld_get_image_name(i).decode()) for i in range(dyld._dyld_image_count())]
assert any('libsndfile' in p.name and p.resolve().is_relative_to(root) for p in loaded), loaded
signal = (0.25 * np.sin(2 * np.pi * 440 * np.arange(48000) / 48000)).astype('float32')
for fmt in ('WAV', 'FLAC', 'OGG', 'MP3'):
    buf = io.BytesIO()
    if fmt == 'MP3':
        enc = lameenc.Encoder()
        enc.set_channels(1)
        enc.set_in_sample_rate(48000)
        enc.set_bit_rate(192)
        buf.write(enc.encode((signal * 32767).astype('<i2').tobytes()))
        buf.write(enc.flush())
    else:
        sf.write(buf, signal, 48000, format=fmt)
    buf.seek(0)
    y, rate = sf.read(buf)
    assert rate == 48000 and abs(len(y)-48000) < 4000
    assert np.isfinite(y).all() and .1 < np.max(np.abs(y)) < .5
    print(fmt, len(y), 'frames, peak', float(np.max(np.abs(y))))

for name in ('numpy', 'scipy', 'soundfile', 'lameenc'):
    wheel = md.distribution(name).read_text('WHEEL')
    print(name, [line for line in wheel.splitlines() if line.startswith('Tag:')])
    if name in ('numpy','scipy'):
        assert 'macosx_14_0_arm64' in wheel
print('Dynamic libraries:', sorted(p.name for p in root.rglob('*.dylib')))
