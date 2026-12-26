# Mantice VST3 codec sources and replacement

These materials accompany the published Apple Silicon releases 1.0.0 through 1.3.1. Their original terms remain in effect. The original ZIPs predate the current application license. See [audio credits](https://github.com/bassimatte/mantice-vst3/blob/main/AUDIO-CREDITS.md) for recording rights, including the attribution for xpoki. For browser modules use [encoder source](https://raw.githubusercontent.com/bassimatte/mantice-vst3/main/docs/browser-audio/codecs/encoder-source.tar.gz) and [instructions](https://github.com/bassimatte/mantice-vst3/blob/main/docs/browser-audio/codecs/NOTICES.txt).

[Download native codec sources and build scripts](native-sources.tar.gz). The archive includes the upstream licenses and notices, original macOS build script, a local variant that reads the provided tarballs and lets tar detect compression, and SHA256SUMS. Retain all upstream notices. You may modify and debug the LGPL libraries and reverse engineer for debugging those changes under the applicable terms.

For offline use the Notices folder includes AUDIO-CREDITS.md, Browser codec notices.txt, encoder-source.tar.gz and native-sources.tar.gz. The native archive contains the GNU GPL v3 and LGPL v2.1 and v3 texts.

## Evidence

All eight original ZIPs contain the same signed codec files. All 11 file-backed Mach-O sections in each match the corresponding macOS arm64 wheel for Python 3.12. Signatures can differ. The hashes below identify the files inside the original ZIPs.

- lameenc 1.8.1, LGPLv3 or later, d4d06f581c8a05979f111ff6c21a7597f4d1dc7531e7bb8f83958e13faa05191. [Build](https://github.com/chrisstaite/lameenc/tree/346b9363076cdb4dd1e4bf369a1be1a67ef1cc67) uses LAME 3.100. The archive matches the CMake hash.
- SoundFile 0.13.1, BSD wrapper, with libsndfile 1.2.2 under LGPL 2.1 or later, 58d6729077ac61845f7ed040e3a74b442351a36033bb651a91546a5d1d573b6d. [Wheel source](https://github.com/bastibe/python-soundfile/tree/1aee0c3cbbbb3f2ef8947b19e713b019fc7291f6) pins [the build recipe](https://github.com/bastibe/libsndfile-binaries/tree/a3e6f9769d0c7e91d2d036cf0fdbe5b4bbf18b87). Included source releases cover Ogg 1.3.5, Vorbis 1.3.7, FLAC 1.4.3, Opus 1.4, mpg123 1.32.3 and LAME 3.100.

## Rebuild or replace on Apple Silicon

Use a working copy of the bundle. Keep the original ZIP intact. Use Apple build tools, CMake, Make, xz, a native Python 3.12 environment and the wheel build dependencies. Extract native-sources.tar.gz into an empty working directory. From native-sources run `shasum -a 256 -c SHA256SUMS` before editing.

1. For libsndfile run `sh build-local.sh arm64` after applying desired changes to the supplied source archives or inserting a patch step after extraction. This produces libsndfile_arm64.dylib. For a compatible existing replacement skip compilation.
2. For lameenc extract lameenc-1.8.1.tar.gz and follow its README. Set the CMake external LAME URL to the absolute path of the supplied lame-3.100.tar.gz and update the hash if modifying it. Configure with `cmake -S . -B build -DCMAKE_OSX_ARCHITECTURES=arm64`, build with `cmake --build build` and extract the rebuilt Python extension from the resulting wheel.
3. In the copied MANTICE.vst3, locate Contents/Resources/Python/lib/python3.12/site-packages. Replace the matching file in _soundfile_data or the lameenc extension at the package root. Retain filenames, ABI and architecture. Alternatively install the rebuilt wheels in the build environment and follow the project build instructions.
4. Sign each changed library with `codesign --force --sign - PATH`, then sign the copied bundle with the same command. Verify with `codesign --verify --deep --strict PATH_TO_BUNDLE`. Rescan the plugin and test import, preview and export in a host accepting locally signed plugins. Host or OS policy may require a trusted signing identity.

Verify these steps on macOS and check all runtime and numerical library dependencies before publishing a new package. If versions change, refresh the sources and instructions for the exact build.
