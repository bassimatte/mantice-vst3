#!/bin/bash
set -euo pipefail
export CMAKE_POLICY_VERSION_MINIMUM=3.5
root="$PWD"
build="$RUNNER_TEMP/codec-build"
mkdir -p "$build"
tar xzf "$BUNDLE/Contents/Resources/Notices/native-sources.tar.gz" -C "$build"
cd "$build/native-sources"
shasum -a 256 -c SHA256SUMS
sh build-local.sh arm64 > "$build/log" 2>&1 || { tail -75 "$build/log"; exit 1; }
tar xzf lameenc-1.8.1.tar.gz
uv venv --python 3.12.16 --managed-python "$build/py"
uv pip install --python "$build/py/bin/python" 'setuptools<81' wheel
(
  cd lameenc-1.8.1
  "$build/py/bin/python" setup.py build_ext --inplace --libdir="$PWD/../lame-3.100/libmp3lame/.libs" --incdir="$PWD/../lame-3.100/include"
)
bundle="$build/MANTICE.vst3"
ditto "$BUNDLE" "$bundle"
runtime="$bundle/Contents/Resources/Python"
pkgs="$runtime/lib/python3.12/site-packages"
for pair in "libsndfile_arm64.dylib:_soundfile_data/libsndfile_arm64.dylib" "lameenc-1.8.1/lameenc.cpython-312-darwin.so:lameenc.cpython-312-darwin.so"; do
  src="${pair%:*}"
  target="$pkgs/${pair#*:}"
  test -f "$target"
  cp "$src" "$target"
  codesign --force --sign - "$target"
  otool -L "$target"
done
codesign --force --sign - "$bundle"
codesign --verify --deep --strict "$bundle"
"$runtime/bin/python3.12" -I -B "$root/.github/check-bundled-codecs.py"
"$root/vst3/build/mantice_smoke" "$bundle"
