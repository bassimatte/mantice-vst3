# MANTICE VST3

MANTICE is a procedural stereo drone instrument for Apple Silicon Macs running macOS 14 or later. This port brings the original MANTICE engine and editor into a DAW as a VST3 instrument.

[Download MANTICE VST3 for macOS](https://github.com/bassimatte/mantice-vst3/releases/latest)

Unzip the release, copy `MANTICE.vst3` to `~/Library/Audio/Plug-Ins/VST3/`, and rescan plug-ins in your DAW. The plug-in includes its audio engine, editor, preset library, and samples.

- FM, subtractive, granular, and wavetable synthesis
- DAW transport, MIDI gate and pitch, and free-run playback
- Preset journeys, patch automation, and stereo effects
- DAW project recall with imported samples and wavetables
- Read-only community preset refresh with offline caching

The macOS build is ad-hoc signed for local testing. It passed the Steinberg VST3 validator and the included audio and editor tests.

[Build instructions and usage guide](vst3/README.md) · [Original MANTICE project](https://github.com/bassimatte/mantice) · [Upstream documentation](README.upstream.md)
