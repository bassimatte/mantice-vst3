# Third-party notices for MANTICE VST3

The [Bassimat Software License](../LICENSE) covers only Matteo Bassi's original software. Third-party components retain their own licenses, and previously granted rights are unaffected.

## Included components and notices

- **Steinberg VST3 SDK v3.8.0_build_66:** MIT. See the SDK's [license and source](https://github.com/steinbergmedia/vst3sdk/tree/v3.8.0_build_66). The build copies the SDK license into the bundle's Notices directory.
- **CPython 3.12:** see the runtime's CPython license, copied at build time, and the [CPython project](https://www.python.org/).
- **Python runtime wheels:** the pinned dependencies are listed in [requirements.txt](requirements.txt). The stage step preserves the wheel records and copies the bundled distribution license files, notices and METADATA where supplied, into `Notices/Python packages/`. Wheel metadata and any associated licenses shipped elsewhere in the package remain in the bundled Python runtime.
- **Browser codec assets:** see [upstream codec notices](../docs/browser-audio/codecs/NOTICES.txt), copied into the Notices directory. These include notices for FLAC and MP3-related components; their upstream terms still apply.
- **Samples, presets and other assets:** retain any individual credits and license terms; those rights are not changed by the software license.

In a packaged release, `LICENSE` and `NOTICES/` accompany `MANTICE.vst3`. The plugin also carries the notices in `Contents/Resources/Notices/`. This file is an index, not a substitute for individual third-party license texts. Before redistributing a release, review the actual bundled libraries and assets, including source-availability, replacement/relinking and any other obligations of applicable copyleft licenses (such as LGPL); retain the necessary sources or offers and notices.
