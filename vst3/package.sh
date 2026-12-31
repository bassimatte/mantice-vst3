#!/bin/bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
    echo "Usage: $0 /path/to/MANTICE.vst3 /path/to/output.zip" >&2
    exit 2
fi

here=$(cd "$(dirname "$0")" && pwd)
bundle=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
output=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
notices="$bundle/Contents/Resources/Notices"

if [[ $(basename "$bundle") != MANTICE.vst3 || ! -d "$bundle" || "$output" != *.zip || -e "$output" ]]; then
    echo "Expected a staged MANTICE.vst3 bundle and a new .zip file in an existing output directory." >&2
    exit 2
fi

for name in "NATIVE-CODECS.md" "native-sources.tar.gz" "AUDIO-CREDITS.md" "Bassimat Software License.txt" "Third-party notices.md" "Steinberg VST3 SDK.txt" "CPython.txt" "Browser codec notices.txt"; do
    if [[ ! -s "$notices/$name" ]]; then
        echo "Missing required notice: $name. Rebuild and stage MANTICE before packaging." >&2
        exit 1
    fi
done
cmp "$here/requirements.txt" "$notices/requirements.txt"
cmp "$here/../docs/browser-audio/codecs/encoder-source.tar.gz" "$notices/encoder-source.tar.gz"
cmp "$here/native-sources.tar.gz" "$notices/native-sources.tar.gz"
cmp "$here/NATIVE-CODECS.md" "$notices/NATIVE-CODECS.md"
cmp "$here/../docs/browser-audio/codecs/encoder-source.tar.gz" "$bundle/Contents/Resources/Mantice/docs/browser-audio/codecs/encoder-source.tar.gz"
cmp "$here/../AUDIO-CREDITS.md" "$notices/AUDIO-CREDITS.md"
cmp "$here/../LICENSE" "$notices/Bassimat Software License.txt"
[[ -d "$notices/Python packages" ]]
diff -qr "$here/python-notices" "$notices/Python runtime"
cmp "$here/THIRD_PARTY_NOTICES.md" "$notices/Third-party notices.md"
python3 "$here/tools/verify_preset_assets.py" "$bundle/Contents/Resources/Mantice"
codesign --verify --deep --strict "$bundle"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/archive"
ditto "$bundle" "$work/archive/MANTICE.vst3"
cp "$notices/Bassimat Software License.txt" "$work/archive/LICENSE"
ditto "$notices" "$work/archive/NOTICES"
ditto -c -k --sequesterRsrc "$work/archive" "$work/MANTICE.zip"
zipinfo -1 "$work/MANTICE.zip" > "$work/entries.txt"
grep -Fx 'LICENSE' "$work/entries.txt" > /dev/null
grep -Fx 'NOTICES/Third-party notices.md' "$work/entries.txt" > /dev/null
grep -Fx 'MANTICE.vst3/Contents/MacOS/MANTICE' "$work/entries.txt" > /dev/null

# Do not overwrite an existing release artifact.
mv -n "$work/MANTICE.zip" "$output"
if [[ -f "$work/MANTICE.zip" ]]; then
    echo "Output appeared during packaging: $output" >&2
    exit 1
fi
echo "$output"
