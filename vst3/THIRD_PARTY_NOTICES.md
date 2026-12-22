# Third-party notices for MANTICE VST3

The [Bassimat Software License](../LICENSE) covers only Matteo Bassi's original software. Third-party components retain their own licenses, and previously granted rights are unaffected.

## Included components and notices

- **Steinberg VST3 SDK v3.8.0_build_66:** MIT. See the SDK's [license and source](https://github.com/steinbergmedia/vst3sdk/tree/v3.8.0_build_66). The build copies the SDK license into the bundle's Notices directory.
- **CPython 3.12:** see the runtime's CPython license, copied at build time, and the [CPython project](https://www.python.org/).
- **Python runtime wheels:** the pinned dependencies are listed in [requirements.txt](requirements.txt). The stage step preserves the wheel records and copies the bundled distribution license files, notices and METADATA where supplied, into `Notices/Python packages/`. Wheel metadata and any associated licenses shipped elsewhere in the package remain in the bundled Python runtime.
- **Browser codec assets:** see [upstream codec notices](../docs/browser-audio/codecs/NOTICES.txt), copied into the Notices directory. These include notices for FLAC and MP3-related components; their upstream terms still apply.
- **Samples, presets and other assets:** retain any individual credits and license terms; those rights are not changed by the software license.

In a packaged release, `LICENSE` and `NOTICES/` accompany `MANTICE.vst3`. The plugin also carries the notices in `Contents/Resources/Notices/`. This file is an index, not a substitute for individual third-party license texts. Before redistributing a release, review the actual bundled libraries and assets, including source-availability, replacement/relinking and any other obligations of applicable copyleft licenses (such as LGPL); retain the necessary sources or offers and notices.

## Asset provenance and release review (2026-12-22)

The following inventory is from `samples/manifest.json` and the linked source pages. It records source license evidence, not an assertion that the local bytes have been independently matched to each original. Retain the author, title, source URL and applicable license; state conversions or other changes where required. The terms of these assets remain separate from the software license. CC BY material may require attribution when redistributed or used in an adaptation; not every output is free of third-party obligations.

| Bundled file | Source | License evidence / release status |
| --- | --- | --- |
| `singing_bowl.ogg` | [mttvn, 535950](https://freesound.org/people/mttvn/sounds/535950/) | CC0 shown on source page; match file and provenance at release |
| `bowed_glass.ogg` | [robin.kaf, 711891](https://freesound.org/people/robin.kaf/sounds/711891/) | CC0 shown on source page; match file and provenance at release |
| `gong.ogg` | [jdagenet, 395422](https://freesound.org/people/jdagenet/sounds/395422/) | **Unverified — resolve before new distribution** |
| `metal_resonance.ogg` | [AudioPapkin, 814881](https://freesound.org/people/AudioPapkin/sounds/814881/) | CC0 shown on source page; match file and provenance at release |
| `wind.ogg` | [Mjeno, 405136](https://freesound.org/people/Mjeno/sounds/405136/) | CC0 shown on source page; match file and provenance at release |
| `water_waves.ogg` | [skrafft, 681374](https://freesound.org/people/skrafft/sounds/681374/) | CC0 shown on source page; match file and provenance at release |
| `water_drops.ogg` | [ecfike, 476318](https://freesound.org/people/ecfike/sounds/476318/) | CC0 shown on source page; match file and provenance at release |
| `singing_saw.ogg` | Not recorded | **Unverified — resolve before new distribution** |
| `chime.ogg` | Not recorded | **Unverified — resolve before new distribution** |
| `breath.ogg` | Not recorded | **Unverified — resolve before new distribution** |
| `throat_singing.ogg` | [xpoki, 432764](https://freesound.org/people/xpoki/sounds/432764/) | CC BY 3.0 in existing manifest; original page not independently retrievable |
| `rock_scrape.ogg` | [NikoletB, 846434](https://freesound.org/people/NikoletB/sounds/846434/) | CC0 shown on source page; match file and provenance at release |
| `gravel.ogg` | [IlMotografo, 679104](https://freesound.org/people/IlMotografo/sounds/679104/) | CC0 shown on source page; match file and provenance at release |
| `fire_crackle.ogg` | [StevenMyat_, 676385](https://freesound.org/people/StevenMyat_/sounds/676385/) | CC0 shown on source page; match file and provenance at release |
| `rain.ogg` | [pillonoise, 329576](https://freesound.org/people/pillonoise/sounds/329576/) | CC0 shown on source page; match file and provenance at release |
| `leaf_rustle.ogg` | [happygummy, 581234](https://freesound.org/people/happygummy/sounds/581234/) | CC0 shown on source page; match file and provenance at release |
| `bubbles.ogg` | [xUMR, 478653](https://freesound.org/people/xUMR/sounds/478653/) | CC0 shown on source page; match file and provenance at release |
| `sub_rumble.ogg` | [newagesoup, 338869](https://freesound.org/people/newagesoup/sounds/338869/) | CC0 shown on source page; match file and provenance at release |
| `stick_crack.ogg` | [Elements-Library, 683793](https://freesound.org/people/Elements-Library/sounds/683793/) | CC0 shown on source page; match file and provenance at release |
| `gears.ogg` | [itickets, 490919](https://freesound.org/people/itickets/sounds/490919/) | CC0 shown on source page; match file and provenance at release |
| `ice.ogg` | [northern87, 369982](https://freesound.org/people/northern87/sounds/369982/) | CC0 shown on source page; match file and provenance at release |
| `alien_mountains.wav` | [simonus18, 744161](https://freesound.org/people/simonus18/sounds/744161/) | **Unverified — resolve before new distribution** |
| `washing_machine.wav` | [bassimat, 824247](https://freesound.org/people/bassimat/sounds/824247/) | Current source CC0; older manifest says CC BY 4.0 (retain credit and prior grant) |
| `rice_grains.wav` | [bassimat, 823855](https://freesound.org/people/bassimat/sounds/823855/) | Current source CC0; older manifest says CC BY 4.0 (retain credit and prior grant) |

The upstream source of `sub_rumble.ogg` is also credited as [SoundCollectah, 158479](https://freesound.org/people/SoundCollectah/sounds/158479/) (CC0).

The three CAT-FOX ALEX wavetables are documented in `samples/wavetables/SOURCES.md` as CC0. The four remaining `ct-wt-*.wav` files, the five impulse responses under `engine/impulse_responses/`, and nine community wavetable files under `shared/wavetables/` require a provenance/redistribution-rights check; a filename or presence in a shared preset is not evidence of permission. Record the actual origin, license, author, and processing for each. If rights cannot be established, omit the asset from a future release or replace it with a documented equivalent, after testing dependent presets. Do not remove or alter existing assets as part of this documentation update.

## Release checklist: compiled dependencies

Before publishing the next ZIP, review the **actual staged bundle** and record a bill of materials with exact versions and origins (including the Python distribution, libraries embedded in wheels and dynamic native libraries). In particular:

- `lameenc==1.8.1`: [upstream binding and build configuration](https://github.com/chrisstaite/lameenc/blob/main/setup.py) declare LGPL-3.0-or-later; inspect the exact wheel and its bundled LAME library (which may be statically linked). Preserve the relevant full license texts, corresponding source and build/relinking material as required. A link to upstream alone does not establish compliance for a particular binary.
- `soundfile==0.13.1`: [Python wrapper](https://github.com/bastibe/python-soundfile) is BSD-3-Clause and typical platform wheels include [libsndfile](https://github.com/libsndfile/libsndfile), an LGPL library. Inspect the exact wheel for its native library and transitive codec licenses, preserve the original notices, and verify that the user can replace/relink the covered library as required. Review macOS signing implications; source, replacement and rebuild instructions must correspond to the actual distribution.
- Inspect the numerical wheels (NumPy/SciPy) for bundled native BLAS/Fortran runtimes and their notices, and the managed CPython runtime for third-party native components. Copy full notices from each exact artifact; do not infer native dependency licenses solely from the top-level Python package metadata.
- For shipped WebAssembly codecs, retain the exact upstream sources/build information and applicable license texts and provide the replacement/relinking materials required by their licenses (see `docs/browser-audio/codecs/NOTICES.txt`).
- Check the asset table above and all bundled sample, impulse-response, factory and community preset assets. A future release must not include assets whose distribution rights cannot be established. Credit and link CC BY material, record modifications, and keep each asset's license separate.
- Use `vst3/package.sh` after staging; extract the ZIP, confirm the root `LICENSE`, `NOTICES/` and bundle notices are present and readable. Match the archive to the source build and test installation and playback in the intended DAW. Do not publish until the exact distributed artifact has been reviewed.

This is a release-preparation audit. No binary/package has been rebuilt or independently inspected, and no existing ZIP has been changed. The unresolved asset provenance and binary-specific licensing obligations must be resolved before the next release.
