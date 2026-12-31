# MANTICE VST3

MANTICE is a stereo drone instrument for Apple Silicon Macs running macOS 14 or later. This build bundles MANTICE's Python engine, the editor, and the sample and preset libraries. It runs without a Python installation or a separately launched server.

## Install and play

1. Unzip the release and copy `MANTICE.vst3` to `~/Library/Audio/Plug-Ins/VST3/`.
2. Rescan plug-ins in the DAW. In Live, enable **Use VST3 Plug-In System Folders** or select a dedicated **VST3 Plug-In Custom Folder**. [Ableton's macOS plug-in guide](https://help.ableton.com/hc/en-us/articles/209068929-Using-AU-and-VST-plug-ins-on-macOS)
3. Add **MANTICE** to an instrument track. Start the DAW transport or choose a playback mode in the plug-in header.

| Playback | Behavior |
|---|---|
| Transport | Plays with the DAW transport. Starts the drone and its automation when playback begins. |
| MIDI | A note starts and gates the drone. The most recent held note sets pitch and velocity. MIDI note 60 retains the preset pitch. During a journey, an incoming pitch applies to the next morphing voice. |
| Free Run | Plays whenever the DAW is processing the track. |

The editor's Play and Stop buttons control audition through the same DAW output. Toggle **Settings → Show visualizer** to hide or show the Aurora. MANTICE remembers the setting with the DAW project. **Settings → Automation duration** sets the time scale for MANTICE's own automation curves, which stay at their final value after the duration elapses. Journey rows have their own holds, morphs, and loop mode.

Essentials includes the four Drone Studies and the **Night Crossing** Morphing Journey. The Studio Play view offers a preset-specific control when the patch has an eligible parameter. The plug-in uses MANTICE’s native Python DSP for all playback and DAW renders.

DAW sessions store the patch, seed, automation curves, journey, output parameters, and any imported audio referenced by the patch or journey. The editor's Presets menu handles MANTICE YAML import and export. Use your DAW to bounce audio. MANTICE's per-user sample library lives under `~/Library/Application Support/MANTICE VST3/Library`.

## Freesound search

In version 1.5.0, open the magnifying glass in a granular layer. Search for *rain*, press ▶ to listen and press the same button to stop. Click ✓ to import the recording. Alternatively, paste the Freesound URL or numeric ID and click **Load**.

- Mantice sends search terms and IDs to its hosted service and Freesound. For direct searches you can set your own `FREESOUND_API_KEY` in the DAW environment before launching it. Keep your key private.
- Only sounds marked CC0 are offered. The editor downloads high-quality previews directly from Freesound. On Macs without OGG Vorbis playback in WebKit, audition uses the corresponding MP3. This leaves the file used for import unchanged.
- The first search can take a few seconds. If the service is asleep, unavailable or at its limit, try again later. A failed preview can still be imported if the original preview file is available.
- Imports go into `samples/freesound_cache` inside the local library. Each download is limited to 16 MB. A project can embed up to 32 MB of imported assets. Save your DAW project after importing to recall the sound offline.

## Host automation in Ableton Live

Expand MANTICE's device panel, click **Configure**, then move a control in the MANTICE editor. To map an actual layer filter, select a layer, open **Filter**, choose **Low Pass**, **High Pass**, or **Band Pass**, and move **Cutoff**. Live adds **Layer 1 Filter Cutoff** or the corresponding layer number. You can then draw automation or map that parameter to a Rack Macro or a Max for Live LFO.

The host can control layer tuning, levels, filters and filter LFOs, spatial motion, synthesis controls, and layer effects. Global controls include reverb, shimmer, flanger, saturation, Earth, Air, binaural, EQ, and compression. The original **Plug-in Output**, **Playback**, and **Bypass** parameters retain their IDs. Engine types, sample and wavetable selection, voice counts, effect modes, and other structural choices remain in MANTICE's editor.

Layer mappings follow numbered slots for up to 24 layers. An empty slot has no sound to control, and engine-specific parameters apply when the slot uses that synthesis engine. Host values override MANTICE's internal automation for the same control and are applied at the worker's 512-sample block rate. MANTICE keeps the current host values with the DAW project. The underlying preset still has its own settings and automation curves.

## My Presets

Choose **Presets → Save Preset**, name the patch, and save it. Your patches appear under **My Presets** in the sidebar and are available across DAW projects on the same Mac. For an existing patch, choose **Update Preset** to replace it or **Save as New** to keep both versions. Saved presets include the patch settings, seed, automation curves, and referenced imported audio. Save the DAW project to keep its complete session, including host mappings and Journeys.

The personal preset library lives at `~/Library/Application Support/MANTICE VST3/Library/My Presets.sqlite3`. Existing projects continue to play with the patches and audio they saved, including patches originally loaded from the community Gallery.

MANTICE reports 4,096 samples of processing latency for host compensation. The bundle is ad-hoc signed for local testing. Run the checks below on Apple Silicon before distributing a new build.

## Build from source

Use Xcode, CMake 3.25 or newer, Ninja, Git, and a relocatable CPython 3.12 from uv. The VST3 SDK is version `v3.8.0_build_66`.

```sh
git clone --branch v3.8.0_build_66 --recurse-submodules \
  https://github.com/steinbergmedia/vst3sdk.git
uv venv --python 3.12.16 --managed-python .vst3-venv
uv pip install --python .vst3-venv/bin/python -r vst3/requirements.txt
vst3/build.sh vst3sdk .vst3-venv/bin/python
```

With a full Xcode installation and Command Line Tools selected as the default developer directory, prepend `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` to the build command. The bundle is created under `vst3/build/VST3/Release/`.

## Package a release

After building, use the packaging helper to create a new ZIP containing the signed bundle, the Bassimat license and bundled third-party notices at the archive root:

```sh
vst3/package.sh vst3/build/VST3/Release/MANTICE.vst3 MANTICE-VST3-macOS-arm64.zip
```

The stage step collects the original-software license, SDK and CPython notices, browser codec notices and available Python wheel license metadata. See [Third-party notices](THIRD_PARTY_NOTICES.md). Use the component and asset review checklist in the notices before releasing, including confirming unresolved audio-asset provenance and the source/relinking obligations of the exact native binaries. This helper does not certify third-party license compliance. The existing published release archives are unchanged.

## Verification

Run the SDK validator and the included test host using a temporary sample library. The test host loads the installed format directly and exercises its audio and editor entry points.

```sh
bundle="$PWD/vst3/build/VST3/Release/MANTICE.vst3"
test_data=$(mktemp -d)
MANTICE_VST3_DATA="$test_data" vst3/build/bin/Release/validator "$bundle"
MANTICE_VST3_DATA="$test_data" vst3/build/mantice_smoke "$bundle"
MANTICE_VST3_DATA="$test_data" vst3/build/mantice_smoke "$bundle" --editor
.vst3-venv/bin/python -m unittest vst3.tests.test_worker
```

The VST3 callback uses a preallocated queue to communicate with a private DSP worker. The editor is a Cocoa WebKit view serving bundled MANTICE controls over an instance-local loopback endpoint. Preset generation and mutation run in a separate process.

Synced with MANTICE main at `fb1ec00f1a4cf3e88aeddf28c2074eeda4b27c74`. Original MANTICE by Matteo Bassi. [Upstream source](https://github.com/bassimatte/mantice)
