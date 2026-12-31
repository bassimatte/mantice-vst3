# MANTICE VST3 — The Breath Behind the Drone

**A free ambient drone instrument for your DAW.**

MANTICE brings the original engine and editor into a VST3 instrument for Apple Silicon Macs running macOS 14 or later. Build slowly evolving textures from multiple independent synthesis layers.

[**Download MANTICE VST3 for macOS**](https://github.com/bassimatte/mantice-vst3/releases/latest)

[Recording credits](AUDIO-CREDITS.md) · [Codec sources and replacement for v1.0.0–1.3.1](vst3/NATIVE-CODECS.md) · [Third-party notices](vst3/THIRD_PARTY_NOTICES.md)

Unzip the release, copy `MANTICE.vst3` to `~/Library/Audio/Plug-Ins/VST3/`, and rescan plug-ins in your DAW. The plug-in includes its audio engine, editor, preset library, and samples.

- FM, subtractive, granular, and wavetable synthesis
- DAW transport, MIDI gate and pitch, and free-run playback
- Preset journeys, patch automation, and stereo effects
- DAW project recall with imported samples and wavetables
- Local My Presets library shared across DAW projects

The macOS build is ad-hoc signed for local testing. Check the release notes for the version you installed.

### Freesound in v1.5.0

Open a granular layer, click the magnifying glass and search for *rain*. Preview a CC0 recording, then click the checkmark to use it. You can also paste a Freesound link or ID. The editor uses [Mantice’s hosted search](vst3/README.md#freesound-search) without requiring a personal API key. Version 1.4.0 still needs a personal key for searches.

[Build instructions and usage guide](vst3/README.md) · [Original MANTICE project](https://github.com/bassimatte/mantice) · [Upstream documentation](README.upstream.md)

## License

Matteo Bassi's original software code is licensed under the [Bassimat Software License v1.1](LICENSE), matching the web instrument for this revision. Free personal and professional use and commercial use of your own original creative output are permitted under its terms. Commercial redistribution or incorporation of the covered software into a commercial software product or service requires prior written permission. Existing rights and separately licensed components are unaffected.

See the [third-party notice index](vst3/THIRD_PARTY_NOTICES.md). Future release packages include the license and bundled notices. Previously published release archives are unchanged.

## Recording rights

See [audio credits](AUDIO-CREDITS.md) before sharing music or distributing files. Review each render before filling the blank license field in Freesound metadata. Never assume a preset or exported recording is CC0.

### My Presets and older projects

Starting with 1.4.0, My Presets saves patches locally on your Mac. The plugin no longer includes the community preset catalog or refreshes it from GitHub. Nine wavetables remain available for projects saved with earlier versions. Older community presets remain in the source repository for compatibility tests and retain their original terms. [Mantice Web contribution terms](https://github.com/bassimatte/mantice#publishing-contributions-mantice-10) apply only when accepted.

## Listening guides and FAQs

- [Mantice VST3 · VST3](https://bassimatte.github.io/guides/mantice-vst3/)
