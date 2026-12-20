#!/bin/bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "Usage: $0 /path/to/recursive-vst3-sdk /path/to/uv-venv/bin/python [build-directory]" >&2
    exit 2
fi

here=$(cd "$(dirname "$0")" && pwd)
sdk=$(cd "$1" && pwd)
python=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
build=${3:-"$here/build"}
arch=$("$python" -c 'import platform; print(platform.machine())')

cmake -S "$here" -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DVST3_SDK_DIR="$sdk" -DCMAKE_OSX_ARCHITECTURES="$arch"
cmake --build "$build" --target MANTICE validator mantice_smoke --parallel
"$python" "$here/stage.py" "$build/VST3/Release/MANTICE.vst3" --sdk "$sdk"
codesign --verify --deep --strict "$build/VST3/Release/MANTICE.vst3"
