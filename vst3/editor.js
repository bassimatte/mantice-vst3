/* Bridge the existing MANTICE controls to the hosting VST3 instance. */
(() => {
  const post = message => window.webkit.messageHandlers.mantice.postMessage(message);
  const modes = ['Transport', 'MIDI', 'Free Run'];
  let restoring = true;
  let presetListRequest = 0;
  let audition = false;
  let blockedUntil = 0;
  let playingRequest = 0;
  let pending;
  let syncSerial = 0;
  let lastSettings = '';
  let packJob;
  let packSources;
  let committedPack;
  let showMode;
  let lastError = '';
  let lastScopeFrame = 0;
  let scopeFFT;
  let windowedLeft;
  let windowedRight;
  let imaginary;
  let leftPower;
  let hann;
  let bins;
  const soundInputs = new Map();
  const soundEditTimes = new Map();
  const displayedSoundValues = new Map();

  function soundParameterId(control) {
    return control.layer ? 1000 + activeLayerIdx * 128 + control.index : 200 + control.index;
  }

  function soundValue(control, input) {
    if (control.key === 'root' || control.key.startsWith('wavetable_')) {
      return currentParams?.layers[activeLayerIdx]?.[control.key];
    }
    return input.valueAsNumber;
  }

  function bindSoundParameters() {
    api('/vst3/automation').then(groups => {
      for (const [group, controls] of Object.entries(groups)) {
        if (!Array.isArray(controls)) continue;
        controls.forEach((control, index) => {
          soundInputs.set(control.input, {...control, index, layer: group === 'layer'});
        });
      }
    });
    document.addEventListener('input', ({target}) => {
      const control = soundInputs.get(target.id);
      if (!control || restoring) return;
      displayedSoundValues.delete(target);
      const plain = soundValue(control, target);
      if (!Number.isFinite(plain)) return;
      const value = Math.max(control.minimum, Math.min(control.maximum, plain));
      const normalized = control.logarithmic
        ? Math.log(value / control.minimum) / Math.log(control.maximum / control.minimum)
        : (value - control.minimum) / (control.maximum - control.minimum);
      const id = soundParameterId(control);
      soundEditTimes.set(id, performance.now());
      post({action: 'parameter', id, value: normalized});
    });
  }

  function showHostControls(values) {
    if (!values || restoring) return;
    const now = performance.now();
    const layer = currentParams?.layers[activeLayerIdx];
    for (const [id, control] of soundInputs) {
      const param = soundParameterId(control);
      const normalized = values[param];
      if (!Number.isFinite(normalized) || now - (soundEditTimes.get(param) ?? -Infinity) < 200) continue;
      const input = $(id);
      if (!input || input.matches(':active')) continue;
      const {minimum, maximum, logarithmic, key, unit} = control;
      const plain = logarithmic ? minimum * (maximum / minimum) ** normalized : minimum + (maximum - minimum) * normalized;
      let slider = plain;
      let text = plain.toFixed(Math.min(3, (input.step.split('.')[1] || '').length)) + (unit ? ' ' + unit : '');
      if (key === 'pan') text = Math.abs(plain) < 0.005 ? 'C' : (plain < 0 ? 'L ' : 'R ') + Math.abs(plain).toFixed(2);
      if (key === 'wavetable_scan_rate') {
        slider = wavetableScanRateToSlider(plain, layer?.wavetable_audio_rate_scan || plain > 20 ? 100 : 20);
        text = wavetableScanRateLabel(plain);
      } else if (['wavetable_position', 'wavetable_scan_start', 'wavetable_scan_end'].includes(key)) {
        const phase = key === 'wavetable_position' && resolveWavetableScanAxes(layer).shape !== 'static';
        slider = Math.round(plain * (phase ? 100 : Math.max(0, (layer?.wavetable_frames ?? 256) - 1)));
        text = String(slider) + (phase ? '%' : '');
      } else if (key === 'wavetable_unison_spread' || key === 'wavetable_unison_blend') {
        slider = Math.round(100 * plain);
        text = slider + '%';
      } else if (key === 'root') {
        if (layer?.type === 'wavetable' && layer.rootSnap) slider = hzToMidiNote(plain);
        text = rootLabel(plain);
      }
      if (!control.layer && displayedSoundValues.get(input)?.display !== input.value)
        displayedSoundValues.set(input, {base: input.value});
      input.value = slider;
      if (!control.layer) displayedSoundValues.get(input).display = input.value;
      const label = $(id + '-val');
      if (label) label.textContent = text;
    }
  }

  // Live's audio automation is separate from the underlying preset. Capture
  // the user-set globals even when a host value is reflected on their sliders.
  window.manticeHostCollectParams = collect => {
    const displayed = [];
    for (const [input, value] of displayedSoundValues) {
      if (input.value === value.display) {
        input.value = value.base;
        displayed.push([input, value.display]);
      }
    }
    try {
      return collect();
    } finally {
      for (const [input, value] of displayed) input.value = value;
    }
  };
  window.manticeHostClearControlDisplay = () => displayedSoundValues.clear();

  function status(text) {
    setStatus(text);
  }

  function selectedSeed() {
    const field = $('seed-value');
    const value = Number(field.value);
    return $('seed-lock').dataset.state === '1' && Number.isInteger(value) && value >= 0 && value <= 99999
      ? value : (Number.isInteger(currentSeed) ? currentSeed : 42);
  }

  function program(crossfade) {
    const params = collectParams();
    if (!params) return null;
    const journey = _journeyPayload(false);
    // Keep unconfigured rows and display names for editing when this project is reopened.
    const steps = currentJourney.steps;
    return {
      params, presetPath: currentPresetPath, seed: selectedSeed(), seedLocked: $('seed-lock').dataset.state === '1',
      journey: {steps: journey.steps, loop: journey.loop, name: currentJourney.name},
      rows: steps.map(({presetPath, presetName, holdMin, morphMin}) => ({presetPath, presetName, holdMin, morphMin})),
      crossfade: crossfade ?? Number($('live-xfade').value)
    };
  }

  function sampleSources(state) {
    return [...new Set([state.params, ...state.journey.steps.map(step => step.params)]
      .flatMap(params => (params?.layers || []).flatMap(layer => {
        if (layer.type === 'wavetable') return [layer.wavetable_source];
        if (layer.type === 'granular') return [layer.source];
        return [];
      })).filter(Boolean))].sort().join('\n');
  }

  async function sendState(crossfade) {
    clearTimeout(pending);
    if (restoring) return false;
    const state = program(crossfade);
    if (!state) return false;
    const serial = ++syncSerial;
    const plainJSON = JSON.stringify(state);
    if (plainJSON === lastSettings) return true;
    const sources = sampleSources(state);
    try {
      if (!packJob || packSources !== sources) {
        packSources = sources;
        packJob = fetch('/vst3/pack', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: plainJSON
        }).then(async response => {
          const result = await response.json();
          if (!response.ok) throw Error(result.error || 'Could not save this patch.');
          return result.assets;
        });
      }
      const job = packJob;
      const assets = await job;
      if (serial !== syncSerial) return false;
      const message = {action: 'state', json: plainJSON};
      if (committedPack !== job) {
        message.assets = assets ? JSON.stringify(assets) : '';
        committedPack = job;
      }
      post(message);
      lastSettings = plainJSON;
      return true;
    } catch (error) {
      if (serial === syncSerial) {
        packJob = null;
        status(error.message);
      }
      return false;
    }
  }

  window.manticeHostSync = crossfade => {
    if (restoring) return;
    clearTimeout(pending);
    pending = setTimeout(() => sendState(crossfade), 35);
  };

  function load(params, presetPath = null) {
    currentParams = params;
    currentPresetPath = presetPath;
    currentSharedId = null;
    _autoCtx = null;
    currentJourney = {steps: [], loop: 'none'};
    applyParamsToUI(currentParams);
    markClean();
    updateNowPlaying();
  }
  window.manticeHostLoad = load;

  window.manticeHostRestore = async () => {
    try {
      const response = await fetch('/vst3/current');
      const saved = await response.json();
      load(saved.params, saved.presetPath);
      window.manticeHostApplyPresetSeed(saved);
      if (Number.isFinite(saved.crossfade)) $('live-xfade').value = saved.crossfade;
      if (saved.rows) {
        const configured = [...(saved.journey?.steps || [])];
        currentJourney = {
          steps: saved.rows.map(row => ({...row, presetParams: row.presetPath ? configured.shift()?.params : null})),
          loop: saved.journey?.loop || 'none',
          name: saved.journey?.name
        };
        renderJourneyCard();
        renderAutomationCard();
      }
      status('Ready · DAW transport');
    } catch (error) {
      status('Could not load the patch. ' + error.message);
    } finally {
      restoring = false;
    }
    await window.manticeHostRefreshUserPresets();
  };

  window.manticeHostApplyPresetSeed = ({seed, seedLocked}) => {
    currentSeed = seed ?? 42;
    $('seed-value').value = currentSeed;
    setToggle('seed-lock', !!seedLocked);
  };

  window.manticeHostNewSeed = () => {
    currentSeed = $('seed-lock').dataset.state === '1'
      ? selectedSeed() : Math.floor(Math.random() * 100000);
    $('seed-value').value = currentSeed;
    window.manticeHostSync();
  };

  window.manticeHostPlay = async (options = {}) => {
    if (!currentParams) return status('Load a preset first.');
    const request = ++playingRequest;
    if (Number.isInteger(options.seed)) {
      currentSeed = options.seed;
      $('seed-value').value = currentSeed;
    }
    if (!await sendState() || request !== playingRequest) return;
    audition = true;
    post({action: 'audition', enabled: true});
    if (options.restart) post({action: 'restart'});
    status('Auditioning through the DAW');
  };

  window.manticeHostStop = () => {
    ++playingRequest;
    if (!audition) return;
    audition = false;
    post({action: 'audition', enabled: false});
    status('Audition stopped');
  };

  window.manticeHostAudition = async preset => {
    if (!preset.params) return status('Preset unavailable');
    load(preset.params);
    await window.manticeHostPlay({seed: preset.previewSeed, restart: true});
  };

  window.manticeHostExportPreset = async () => {
    if (!currentParams) return status('Load a preset first.');
    const response = await fetch('/api/export-preset', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({params: collectParams()})
    });
    if (!response.ok) return status('Preset export failed');
    downloadAudio(await response.blob(), (currentParams.name || 'MANTICE') + '.yaml');
  };

  function setUserPresets(presets) {
    const official = allPresets.filter(preset => preset.source !== 'local');
    allPresets = official.concat(presets.sort((a, b) => a.name.localeCompare(b.name) || a.path.localeCompare(b.path)));
    renderPresetList();
  }

  window.manticeHostRefreshUserPresets = async () => {
    const request = ++presetListRequest;
    const result = await api('/vst3/my-presets');
    if (request !== presetListRequest) return;
    if (!result.ok) return status('Could not read My Presets.');
    const saved = allPresets.filter(preset => preset.source === 'local');
    if (saved.length !== result.presets.length ||
        result.presets.some(entry => !saved.some(p => p.path === entry.path && p.name === entry.name))) {
      setUserPresets(result.presets);
    }
  };

  function bindSavePreset() {
    const dialog = $('save-preset-dialog');
    const form = $('save-preset-form');
    const name = $('save-preset-name');
    const save = $('confirm-save-preset');
    const update = $('update-saved-preset');
    const cancel = $('cancel-save-preset');
    const error = $('save-preset-error');
    let existing;
    let saving = false;

    $('btn-save-preset').onclick = () => {
      if (!currentParams) return status('Load a preset first.');
      existing = allPresets.find(p => p.path === currentPresetPath && p.source === 'local');
      name.value = (currentParams.name || 'Untitled').slice(0, 120);
      save.textContent = existing ? 'Save as New' : 'Save Preset';
      update.hidden = !existing;
      error.hidden = true;
      dialog.showModal();
      name.select();
    };
    cancel.onclick = () => dialog.close();
    dialog.oncancel = event => {
      if (saving) event.preventDefault();
    };
    form.onsubmit = async event => {
      event.preventDefault();
      if (saving) return;
      const snapshot = currentParams;
      const data = {
        name: name.value.trim(), params: collectParams(),
        seed: selectedSeed(), seedLocked: $('seed-lock').dataset.state === '1',
      };
      if (event.submitter === update && existing) data.path = existing.path;
      if (!data.name) {
        error.textContent = 'Enter a preset name.';
        error.hidden = false;
        name.focus();
        return;
      }
      saving = true;
      for (const control of [name, save, update, cancel]) control.disabled = true;
      error.hidden = true;
      try {
        const result = await api('/vst3/my-presets', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
        });
        if (!result.ok) throw Error(result.error);
        const saved = result.preset;
        ++presetListRequest;
        if (snapshot === currentParams) {
          currentParams.name = saved.name;
          currentPresetPath = saved.path;
          markClean();
          updateNowPlaying();
        }
        setUserPresets(allPresets.filter(p => p.source === 'local' && p.path !== saved.path).concat(saved));
        dialog.close();
        status('Saved to My Presets: ' + saved.name);
      } catch (failure) {
        error.textContent = failure.message || 'Could not save this preset.';
        error.hidden = false;
      } finally {
        saving = false;
        for (const control of [name, save, update, cancel]) control.disabled = false;
      }
    };
  }

  // Older WebKit cannot decode Vorbis. Freesound pairs its HQ OGG and MP3
  // previews under the same sound and uploader IDs. Only audition changes.
  window.manticeHostPreviewURL = (url, player) => {
    if (/^https:\/\/cdn\.freesound\.org\/previews\/\d+\/\d+_\d+-hq\.ogg$/.test(url)
        && !player.canPlayType('audio/ogg; codecs="vorbis"')) {
      return url.slice(0, -3) + 'mp3';
    }
    return url;
  };

  window.manticeHostSampleImport = (selector, layer) => {
    const file = document.createElement('input');
    file.type = 'file';
    file.accept = '.wav,.ogg,.mp3,.flac';
    file.hidden = true;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-outline';
    button.textContent = 'Import sample';
    button.style.margin = '5px 0';
    selector.after(button, file);
    button.onclick = () => file.click();
    file.onchange = async () => {
      if (!file.files.length) return;
      const audio = file.files[0];
      try {
        const response = await fetch('/vst3/import-sample', {
          method: 'POST', headers: {'X-Filename': audio.name.replace(/[^\x20-\x7e]/g, '_')}, body: audio
        });
        const result = await response.json();
        if (!result.ok) throw Error(result.error || 'Sample import failed');
        if (!selector.isConnected || currentParams.layers[activeLayerIdx] !== layer) return;
        selector.add(new Option(result.label, result.source, false, true));
        selector.dispatchEvent(new Event('change'));
        status('Sample imported');
      } catch (error) {
        status(error.message);
      }
    };
  };

  function parameter(id, value) {
    blockedUntil = performance.now() + 200;
    post({action: 'parameter', id, value});
  }

  function setVisualizerVisible(visible) {
    $('play-visualizer').hidden = !visible;
    $('vst3-show-visualizer').checked = visible;
    if (!visible) {
      lastScopeFrame = 0;
      bins?.fill(0);
      stopAurora();
    }
  }

  window.manticeHostControls = () => {
    document.documentElement.classList.add('mantice-vst3');
    bindSoundParameters();
    $('vst3-visualizer-setting').hidden = false;
    const showVisualizer = $('vst3-show-visualizer');
    setVisualizerVisible(window.manticeVisualizerVisible !== false);
    showVisualizer.onchange = () => {
      setVisualizerVisible(showVisualizer.checked);
      post({action: 'visualizer', visible: showVisualizer.checked});
    };
    import('/browser-audio/wavetable-pilot.mjs').then(({fft}) => { scopeFFT = fft; })
      .catch(() => status('Could not load the Aurora visualizer'));

    document.querySelectorAll('.monitor-volume').forEach(control => {
      control.title = 'VST3 output trim';
    });
    document.querySelectorAll('[data-monitor-volume]').forEach(input => {
      input.min = '-36';
      input.max = '12';
      input.setAttribute('aria-label', 'Plug-in output trim');
      input.oninput = () => parameter(100, (Number(input.value) + 36) / 48);
    });
    document.querySelectorAll('[data-monitor-mute]').forEach(button => {
      button.title = 'VST3 bypass';
      button.setAttribute('aria-label', 'Bypass MANTICE');
      button.onclick = () => {
        const next = button.getAttribute('aria-pressed') !== 'true';
        button.setAttribute('aria-pressed', String(next));
        parameter(102, Number(next));
      };
    });
    const mode = document.createElement('select');
    mode.id = 'vst3-mode';
    mode.title = 'Choose when MANTICE plays. MIDI note 60 retains the preset pitch.';
    mode.setAttribute('aria-label', 'VST3 playback mode');
    modes.forEach((name, index) => mode.add(new Option(name, String(index))));
    mode.onchange = () => parameter(101, Number(mode.value) / 2);
    $('btn-header-stop').after(mode);
    showMode = mode;
    $('btn-header-play').title = $('btn-preview').title = 'Audition through the DAW [A]';
    $('btn-header-stop').title = $('btn-stop').title = 'Stop audition [S]';
    $('vst3-help-button').onclick = () => {
      setHeaderPanel('settings-dropdown', false);
      $('vst3-help').showModal();
    };
    $('btn-export').textContent = 'Export preset';
    const duration = $('duration');
    const durationRow = duration.closest('.settings-row');
    durationRow.querySelector('label').textContent = 'Automation duration';
    $('vst3-playback-settings').append(durationRow);
    bindSavePreset();
    duration.addEventListener('change', () => window.manticeHostSync());
  };

  function updateVisualizer(info) {
    const checkbox = $('vst3-show-visualizer');
    if (checkbox.checked !== info.visualizer) setVisualizerVisible(info.visualizer);
    if (!info.visualizer || !scopeFFT) return;

    const now = performance.now();
    if (!info.scopeAudio) {
      if (lastScopeFrame && now - lastScopeFrame > 350) {
        bins.fill(0);
        stopAurora();
        lastScopeFrame = 0;
      }
      return;
    }

    const bytes = Uint8Array.from(atob(info.scopeAudio), character => character.charCodeAt(0));
    const stereo = new Float32Array(bytes.buffer);
    const frames = stereo.length / 2;
    if (!hann || hann.length !== frames) {
      hann = Float32Array.from({length: frames}, (_, i) => 0.5 - 0.5 * Math.cos(2 * Math.PI * i / frames));
      windowedLeft = new Float32Array(frames);
      windowedRight = new Float32Array(frames);
      imaginary = new Float32Array(frames);
      bins = new Uint8Array(frames / 2);
      leftPower = new Float32Array(bins.length);
    }
    for (let i = 0; i < frames; i++) {
      windowedLeft[i] = stereo[2 * i] * hann[i];
      windowedRight[i] = stereo[2 * i + 1] * hann[i];
    }

    imaginary.fill(0);
    scopeFFT(windowedLeft, imaginary);
    // Keep channel power separate so wide or out-of-phase stereo still registers.
    for (let i = 0; i < bins.length; i++) leftPower[i] = windowedLeft[i] ** 2 + imaginary[i] ** 2;
    imaginary.fill(0);
    scopeFFT(windowedRight, imaginary);
    for (let i = 0; i < bins.length; i++) {
      const power = (leftPower[i] + windowedRight[i] ** 2 + imaginary[i] ** 2) / 2;
      const decibels = 20 * Math.log10(Math.max(1e-8, Math.sqrt(power) * 4 / frames));
      const level = Math.max(0, Math.min(255, (decibels + 96) * 255 / 72));
      bins[i] = Math.max(level, bins[i] * 0.8);
    }

    if (bins.some(level => level > 0)) {
      const elapsed = lastScopeFrame ? Math.min(0.1, (now - lastScopeFrame) / 1000) : 1 / 15;
      paintAurora(bins, info.scopeRate, frames, elapsed);
    } else {
      stopAurora();
    }
    lastScopeFrame = now;
  }

  window.manticeHostStatus = info => {
    updateVisualizer(info);
    showHostControls(info.controls);
    if (performance.now() > blockedUntil) {
      if (showMode) showMode.value = String(Math.round(info.mode * 2));
      const decibels = Math.round(info.gain * 48 - 36);
      document.querySelectorAll('[data-monitor-volume]').forEach(input => { input.value = decibels; });
      document.querySelectorAll('[data-monitor-value]').forEach(value => {
        value.textContent = info.bypass ? 'MUTE' : decibels + ' dB';
      });
      document.querySelectorAll('[data-monitor-mute]').forEach(button => {
        button.textContent = info.bypass ? '🔇' : '🔊';
        button.setAttribute('aria-pressed', String(Boolean(info.bypass)));
      });
    }
    const peak = Math.min(0, Math.max(-60, 20 * Math.log10(Math.max(0.001, info.peak))));
    document.querySelectorAll('[data-monitor-level]').forEach(meter => {
      meter.querySelector('.monitor-level-fill').style.height = ((peak + 60) * 100 / 60) + '%';
      meter.setAttribute('aria-valuenow', String(Math.round(peak)));
    });
    (info.meters || []).forEach((value, i) => {
      const bar = $('layer-meter-' + i);
      if (bar) bar.style.width = Math.min(100, Math.max(0, (value + 60) * 100 / 60)) + '%';
    });
    const step = currentJourney.steps.flatMap((row, i) => row.presetPath ? [i] : [])[info.journey] ?? -1;
    if (step !== _currentMorphingStep) {
      _currentMorphingStep = step;
      _updateMorphingStepHighlight();
    }
    audition = Boolean(info.audition);
    if (info.error && info.error !== lastError) status(info.error);
    lastError = info.error;
  };
})();
