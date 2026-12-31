# Third-party notices for MANTICE VST3

The [Bassimat Software License](https://github.com/bassimatte/mantice-vst3/blob/main/LICENSE) covers only Matteo Bassi's original software. Third-party components retain their own licenses, and previously granted rights are unaffected.

See [native codec sources and replacement instructions](NATIVE-CODECS.md) for existing releases.

## Included components and notices

- **Steinberg VST3 SDK v3.8.0_build_66:** MIT. See the SDK's [license and source](https://github.com/steinbergmedia/vst3sdk/tree/v3.8.0_build_66). The build copies the SDK license into the bundle's Notices directory.
- **CPython 3.12.16** — The build copies the installed license to `CPython.txt`. The `Python runtime` folder includes the additional notices identified in the [python-build-standalone 20261110 distribution](https://github.com/astral-sh/python-build-standalone/releases/tag/20261110) for Apple Silicon. See the [source records](https://github.com/bassimatte/mantice-vst3/blob/main/vst3/python-notices/README.md) for the exact builds and checksums.
- **Python runtime wheels:** the pinned dependencies are listed in [requirements.txt](requirements.txt). The stage step preserves the wheel records and copies the bundled distribution license files, notices and METADATA where supplied, into `Notices/Python packages/`. Wheel metadata and any associated licenses shipped elsewhere in the package remain in the bundled Python runtime.
- **Browser codec assets:** see [upstream codec notices](https://github.com/bassimatte/mantice-vst3/blob/main/docs/browser-audio/codecs/NOTICES.txt), copied into the Notices directory. These include notices for FLAC and MP3-related components; their upstream terms still apply.
- **Samples, presets and other assets:** retain any individual credits and license terms; those rights are not changed by the software license.

In a packaged release, `LICENSE` and `NOTICES/` accompany `MANTICE.vst3`. The plugin also carries the notices in `Contents/Resources/Notices/`. This file is an index, not a substitute for individual third-party license texts. Before redistributing a release, review the actual bundled libraries and assets, including source-availability, replacement/relinking and any other obligations of applicable copyleft licenses (such as LGPL); retain the necessary sources or offers and notices.

## Audio library

See [audio credits](https://github.com/bassimatte/mantice-vst3/blob/main/AUDIO-CREDITS.md), also packaged as AUDIO-CREDITS.md in Notices, and the per-file SHA-256 values in samples/manifest.json. Retain the historical CC0 record for AudioPapkin. Matteo Bassi confirmed authorship of the five CarveToy renders listed in the audio credits. Review the music-box composition separately. Earlier files retain their original terms. In particular, xpoki's recording requires attribution.

## Numerical libraries on Apple Silicon

The CPython 3.12 macOS 14 arm64 wheels for [NumPy 2.4.3](https://pypi.org/project/numpy/2.4.3/#files) and [SciPy 1.17.1](https://pypi.org/project/scipy/1.17.1/#files) use Apple Accelerate. The SciPy wheel includes three GCC runtime libraries in `scipy/.dylibs`. The wheel license file under `Python packages` includes the notices for libgcc and libgfortran under GPLv3 with the GCC Runtime Library Exception, and libquadmath under LGPL 2.1 or later.

The library build paths identify GCC 13.4.0. See the [GCC source archive](https://ftp.gnu.org/gnu/gcc/gcc-13.4.0/gcc-13.4.0.tar.xz) (SHA-256 `9c4ce6dbb040568fdc545588ac03c5cbc95a8dbf0c7aa490170843afb59ca8f5`), [Homebrew build recipe for macOS](https://github.com/Homebrew/homebrew-core/blob/af36c21c1e30bdae763ec747504dff4ea25540f3/Formula/g/gcc%4013.rb), [Darwin patch](https://raw.githubusercontent.com/Homebrew/formula-patches/8bbfd6c920e63f6ed1bf143771bfbfed0a3aaa1d/gcc/gcc-13.4.0.diff) and [SciPy wheel build steps](https://github.com/scipy/scipy/blob/v1.17.1/tools/wheels/cibw_before_build_macos.sh). Check the specific wheel and build provenance again if the platform or package versions change.

To replace a library, use a working copy of the bundle. Keep the same filename, architecture, ABI and loader paths under `Contents/Resources/Python/lib/python3.12/site-packages/scipy/.dylibs`. Follow the signing and verification steps in [NATIVE-CODECS.md](NATIVE-CODECS.md). The LGPL permits changing covered libraries and reverse engineering to debug those changes.

## Release checklist: compiled dependencies

Before publishing the next ZIP, review the **actual staged bundle** and record a bill of materials with exact versions and origins (including the Python distribution, libraries embedded in wheels and dynamic native libraries). In particular:

- `lameenc==1.8.1`: [upstream binding and build configuration](https://github.com/chrisstaite/lameenc/blob/main/setup.py) declare LGPL-3.0-or-later; inspect the exact wheel and its bundled LAME library (which may be statically linked). Preserve the relevant full license texts, corresponding source and build/relinking material as required. A link to upstream alone does not establish compliance for a particular binary.
- `soundfile==0.13.1`: [Python wrapper](https://github.com/bastibe/python-soundfile) is BSD-3-Clause and typical platform wheels include [libsndfile](https://github.com/libsndfile/libsndfile), an LGPL library. Inspect the exact wheel for its native library and transitive codec licenses, preserve the original notices, and verify that the user can replace/relink the covered library as required. Review macOS signing implications; source, replacement and rebuild instructions must correspond to the actual distribution.
- Inspect the numerical wheels (NumPy/SciPy) for bundled native BLAS/Fortran runtimes and their notices, and the managed CPython runtime for third-party native components. Copy full notices from each exact artifact; do not infer native dependency licenses solely from the top-level Python package metadata.
- For shipped WebAssembly codecs, retain the exact upstream sources/build information and applicable license texts and provide the replacement/relinking materials required by their licenses (see `docs/browser-audio/codecs/NOTICES.txt`).
- Check the audio credits and all bundled samples, impulse responses and factory presets. For 1.4.0 onward, keep the retired community catalog out of the bundle. The packaging check verifies the nine documented compatibility wavetables by SHA-256. Review permissions for the earlier community presets separately when maintaining older releases and source archives. A future release must not include assets whose distribution rights cannot be established. Credit and link CC BY material, record modifications, and keep each asset's license separate.
- Use `vst3/package.sh` after staging; extract the ZIP, confirm the root `LICENSE`, `NOTICES/` and bundle notices are present and readable. Match the archive to the source build and test installation and playback in the intended DAW. Do not publish until the exact distributed artifact has been reviewed.

This is a release-preparation audit. Original published ZIPs are unchanged. The unresolved asset provenance and binary-specific licensing obligations must be resolved before the next release.
