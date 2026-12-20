/* Bridge the existing MANTICE controls to the hosting VST3 instance. */
(() => {
  const post = message => window.webkit.messageHandlers.mantice.postMessage(message);
  const modes = ['Transport', 'MIDI', 'Free Run'];
  let restoring = true;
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
      params, seed: selectedSeed(), seedLocked: $('seed-lock').dataset.state === '1',
      journey: {steps: journey.steps, loop: journey.loop},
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

  function load(params) {
    currentParams = params;
    currentPresetPath = null;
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
      load(saved.params);
      currentSeed = saved.seed ?? 42;
      $('seed-value').value = currentSeed;
      setToggle('seed-lock', !!saved.seedLocked);
      if (Number.isFinite(saved.crossfade)) $('live-xfade').value = saved.crossfade;
      if (saved.rows) {
        const configured = [...(saved.journey?.steps || [])];
        currentJourney = {
          steps: saved.rows.map(row => ({...row, presetParams: row.presetPath ? configured.shift()?.params : null})),
          loop: saved.journey?.loop || 'none'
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
    const params = preset.params || (await api('/api/load-shared?id=' + encodeURIComponent(preset.id)))?.params;
    if (!params) return status('Preset unavailable');
    load(params);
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

  window.manticeHostExport = async () => {
    if (browserRender || !currentParams) return;
    const controller = browserRender = new AbortController();
    const isJourney = _morphingActive();
    const params = collectParams();
    const format = $('format').value;
    const payload = isJourney ? _journeyPayload(false) : {params, format,
      seed: selectedSeed(), hires: $('hires-toggle').dataset.state === '1',
      normalize_loudness: $('normalize-loudness-toggle').dataset.state === '1'};
    window.manticeHostStop();
    setLiveIndicator(true);
    status('Rendering audio…');
    try {
      const response = await fetch(isJourney ? '/vst3/render-journey' : '/vst3/render', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload), signal: controller.signal
      });
      if (!response.ok) throw Error((await response.json()).error || 'Audio export failed');
      downloadAudio(await response.blob(), (isJourney ? 'MANTICE Journey' : params.name || 'MANTICE') + '.' + format);
      status('Audio is ready to save');
    } catch (error) {
      status(controller.signal.aborted ? 'Download cancelled' : error.message);
    } finally {
      browserRender = null;
      setLiveIndicator(false);
    }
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

  window.manticeHostControls = () => {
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
    mode.className = 'zoom-btn';
    mode.title = 'Choose when MANTICE plays. MIDI note 60 retains the preset pitch.';
    mode.setAttribute('aria-label', 'VST3 playback mode');
    modes.forEach((name, index) => mode.add(new Option(name, String(index))));
    mode.style.cssText = 'width:auto;padding:0 6px;font-size:10px;font-family:inherit';
    mode.onchange = () => parameter(101, Number(mode.value) / 2);
    $('btn-stop').after(mode);
    showMode = mode;
    $('btn-preview').title = 'Audition through the DAW [A]';
    $('btn-stop').title = 'Stop audition [S]';
    $('btn-share').hidden = true;
    $('btn-share').style.display = 'none';
    document.querySelectorAll('#btn-report-problem, #app-version-link').forEach(item => {
      item.style.display = 'none';
    });
  };

  function drawScope(samples) {
    const canvas = $('spectrum-canvas');
    if (!canvas) return;
    const context = canvas.getContext('2d');
    const scale = window.devicePixelRatio || 1;
    const width = Math.round(canvas.clientWidth * scale);
    const height = Math.round(canvas.clientHeight * scale);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    context.clearRect(0, 0, width, height);
    if (!samples?.length) return;
    context.strokeStyle = getComputedStyle(canvas).getPropertyValue('--accent').trim() || '#d8a457';
    context.lineWidth = scale;
    context.beginPath();
    samples.forEach((value, i) => {
      const x = i * width / (samples.length - 1);
      const y = height * (0.5 - Math.max(-1, Math.min(1, value * 2)) * 0.43);
      if (i) context.lineTo(x, y); else context.moveTo(x, y);
    });
    context.stroke();
  }

  window.manticeHostStatus = info => {
    drawScope(info.wave);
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
