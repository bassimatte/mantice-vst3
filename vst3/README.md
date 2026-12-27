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

DAW sessions store the patch, seed, automation curves, journey, output parameters, and any imported audio referenced by the patch or journey. The editor's Presets menu handles MANTICE YAML import and export. Use your DAW to bounce audio. MANTICE's per-user sample library lives under `~/Library/Application Support/MANTICE VST3/Library`. Freesound searches and pasted IDs use Mantice’s hosted search when online. The plugin retrieves CC0 audio directly from Freesound. To bypass the hosted search, set your own optional `FREESOUND_API_KEY` in the host environment.

## Host automation in Ableton Live

Expand MANTICE's device panel, click **Configure**, then move a control in the MANTICE editor. To map an actual layer filter, select a layer, open **Filter**, choose **Low Pass**, **High Pass**, or **Band Pass**, and move **Cutoff**. Live adds **Layer 1 Filter Cutoff** or the corresponding layer number. You can then draw automation or map that parameter to a Rack Macro or a Max for Live LFO.

The host can control layer tuning, levels, filters and filter LFOs, spatial motion, synthesis controls, and layer effects. Global controls include reverb, shimmer, flanger, saturation, Earth, Air, binaural, EQ, and compression. The original **Plug-in Output**, **Playback**, and **Bypass** parameters retain their IDs. Engine types, sample and wavetable selection, voice counts, effect modes, and other structural choices remain in MANTICE's editor.

Layer mappings follow numbered slots for up to 24 layers. An empty slot has no sound to control, and engine-specific parameters apply when the slot uses that synthesis engine. Host values override MANTICE's internal automation for the same control and are applied at the worker's 512-sample block rate. MANTICE keeps the current host values with the DAW project. The underlying preset still has its own settings and automation curves.

## Community presets

Open **Presets → Gallery** to see the bundled library or the latest offline cache immediately. Each time you open it, MANTICE checks the original public catalog on GitHub in the background. Use **Refresh presets** to check manually. **Last refreshed** shows the last successful check in local time, even when the catalog was already current. When MANTICE cannot reach GitHub, the Gallery shows **Offline** and keeps the cached or bundled presets available. A refresh downloads new or changed presets and their available audio assets. Sync does not send any edits or project data to GitHub. It also leaves patches in existing DAW projects as saved. When a preset references an unavailable external granular sample, it uses the bundled singing bowl; the gallery reports these substitutions.

MANTICE reports 4,096 samples of processing latency for host compensation. The bundle is ad-hoc signed for local testing. The release was built and verified on Apple Silicon macOS.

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

The VST3 callback uses a preallocated queue to communicate with a private DSP worker. The editor is a Cocoa WebKit view serving bundled MANTICE controls over an instance-local loopback endpoint. Preset generation and mutation run in a separate process. Community refresh runs outside the audio callback.

Synced with MANTICE main at `fb1ec00f1a4cf3e88aeddf28c2074eeda4b27c74`. Original MANTICE by Matteo Bassi. [Upstream source](https://github.com/bassimatte/mantice)
