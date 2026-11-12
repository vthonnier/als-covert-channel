/**
 * Optical Code Transmitter & Video Generator Client Controller
 * Handles generator selection, code synthesis, frame rendering,
 * and high-precision playback in embedded and fullscreen modes.
 */

(() => {
  // Transmitter State
  let availableGenerators = [];
  let currentGenerator = null;
  let loadedResult = null; // GenerationResult from server
  let preloadedImages = [];

  // Playback State
  let isPlaying = false;
  let currentFrameIndex = 0;
  let playbackTimer = null;
  let isFullscreenActive = false;
  let playbackAnchor = 0; // performance.now() of frame 0 (drift-free scheduling)
  let txArmed = false; // live beacon decoder armed for this transmission
  let renderedParams = {};
  let videoMode = false; // beacon generator playing a rendered video
  let txVideo = null; // sidecar of that video
  let txVideos = [];

  // DOM Elements
  const genSelect = document.getElementById('gen-select');
  const genDesc = document.getElementById('gen-desc');
  const codeInput = document.getElementById('code-input');
  const btnGenerateCode = document.getElementById('btn-generate-code');
  const fpsRange = document.getElementById('fps-range');
  const fpsVal = document.getElementById('fps-val');
  const modeSelect = document.getElementById('mode-select');
  const loopToggle = document.getElementById('loop-toggle');

  const btnRenderLoad = document.getElementById('btn-render-load');
  const btnPlayPause = document.getElementById('btn-play-pause');
  const btnStop = document.getElementById('btn-stop');
  const btnDownloadGif = document.getElementById('btn-download-gif');
  const btnFullscreenToggle = document.getElementById('btn-fullscreen-toggle');

  const playbackProgress = document.getElementById('playback-progress');
  const playbackFrameCounter = document.getElementById('playback-frame-counter');
  const playbackCurrentSymbol = document.getElementById('playback-current-symbol');
  const playbackElapsed = document.getElementById('playback-elapsed');

  // Screen Viewports (Embedded & Fullscreen)
  const screenPlaceholder = document.getElementById('screen-placeholder');
  const screenImage = document.getElementById('screen-image');
  const screenSymbolOverlay = document.getElementById('screen-symbol-overlay');
  const screenLumOverlay = document.getElementById('screen-lum-overlay');

  const txVideoSel = document.getElementById('tx-video');
  const txVideoEl = document.getElementById('tx-video-el');
  const screenDisplay = document.getElementById('screen-display');
  const fsOverlay = document.getElementById('fullscreen-overlay');
  const fsImage = document.getElementById('fullscreen-image');
  const fsSymbolBadge = document.getElementById('fullscreen-symbol');
  const fsFrameCounter = document.getElementById('fullscreen-counter');
  const btnFsClose = document.getElementById('btn-fullscreen-close');
  const btnFsPlayPause = document.getElementById('btn-fullscreen-play');

  // Load available generators from backend
  async function loadGenerators() {
    try {
      const resp = await fetch('/api/generators');
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      availableGenerators = data.generators || [];

      genSelect.innerHTML = '';
      if (availableGenerators.length === 0) {
        genSelect.innerHTML = '<option value="">No generators found</option>';
        return;
      }

      availableGenerators.forEach((gen, idx) => {
        const opt = document.createElement('option');
        opt.value = gen.id;
        opt.textContent = gen.name;
        if (idx === 0) opt.selected = true;
        genSelect.appendChild(opt);
      });

      onGeneratorSelected(availableGenerators[0].id);
    } catch (err) {
      console.error('Failed to load generators:', err);
      genDesc.textContent = 'Error connecting to generator service.';
    }
  }

  // Handle generator selection change
  function onGeneratorSelected(genId) {
    currentGenerator = availableGenerators.find(g => g.id === genId);
    if (!currentGenerator) return;
    if (!txArmed) {
      disarmReceiver();
      renderReceiver(null);
    }
    syncBeaconControls();

    genDesc.textContent = currentGenerator.description;
    codeInput.value = currentGenerator.default_code || '';
    if (currentGenerator.default_fps) {
      fpsRange.value = currentGenerator.default_fps;
      fpsVal.textContent = `${parseFloat(currentGenerator.default_fps).toFixed(1)} Hz`;
    }

    resetLoadedData();
  }

  // Request newly generated code from backend
  async function generateNewCode() {
    if (!currentGenerator) return;

    btnGenerateCode.disabled = true;
    btnGenerateCode.textContent = '⏳ Generating...';

    try {
      const resp = await fetch(`/api/generators/${currentGenerator.id}/code`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ length: 16 }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      codeInput.value = data.code;
      resetLoadedData();
    } catch (err) {
      console.error('Code generation failed:', err);
      alert(`Could not generate new code: ${err.message}`);
    } finally {
      btnGenerateCode.disabled = false;
      btnGenerateCode.textContent = '🎲 New Code';
    }
  }

  // Reset loaded frames and UI controls
  function resetLoadedData() {
    stopPlayback();
    loadedResult = null;
    preloadedImages = [];
    currentFrameIndex = 0;

    btnPlayPause.disabled = true;
    btnPlayPause.textContent = '▶ Start Transmission';
    btnStop.disabled = true;
    btnDownloadGif.disabled = true;

    if (txVideoEl) {
      txVideoEl.pause();
      txVideoEl.style.display = 'none';
    }
    videoMode = false;
    screenPlaceholder.style.display = 'flex';
    screenImage.style.display = 'none';
    screenSymbolOverlay.textContent = '--';
    screenLumOverlay.textContent = '0%';

    playbackProgress.style.width = '0%';
    playbackFrameCounter.textContent = 'Frame: 0 / 0';
    playbackCurrentSymbol.textContent = 'Symbol: --';
    playbackElapsed.textContent = '0.0s / 0.0s';
  }

  // Render optical frames from server and preload images in browser
  async function renderAndLoad() {
    if (!currentGenerator) return;
    if (isBeacon() && txVideoSel && txVideoSel.value) {
      loadVideoMode(txVideoSel.value);
      return;
    }
    const code = codeInput.value.trim();
    if (!code) {
      alert('Please enter or generate a code sequence first.');
      return;
    }

    const fps = parseFloat(fpsRange.value);
    const mode = modeSelect.value;
    syncBeaconControls();
    // The beacon generator takes its parameters from Beacon Lab > Build
    // (video-only options like fps/width are dropped: the slider sets the frame rate)
    if (isBeacon() && window.BeaconLab) {
      const { fps: _videoFps, width: _w, crf: _c, preset: _p, source: _s, ...beaconParams } = window.BeaconLab.getParams();
      renderedParams = { ...beaconParams, mode };
    } else {
      renderedParams = { mode };
    }

    btnRenderLoad.disabled = true;
    btnRenderLoad.textContent = '⏳ Rendering...';

    try {
      const resp = await fetch(`/api/generators/${currentGenerator.id}/render`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          code: code,
          fps: fps,
          params: renderedParams,
        }),
      });

      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${resp.status}`);
      }

      loadedResult = await resp.json();

      // Preload image objects for zero-latency frame flipping
      preloadedImages = [];
      const preloadPromises = loadedResult.frames.map((frame, idx) => {
        return new Promise((resolve) => {
          const img = new Image();
          img.onload = () => {
            preloadedImages[idx] = img;
            resolve();
          };
          img.onerror = () => resolve();
          img.src = frame.data_url;
        });
      });

      await Promise.all(preloadPromises);

      currentFrameIndex = 0;
      displayFrame(0);

      btnPlayPause.disabled = false;
      btnStop.disabled = false;
      btnDownloadGif.disabled = false;
      btnRenderLoad.textContent = '⚡ Render & Load';

      // Update counters
      const totalSec = (loadedResult.total_duration_ms / 1000).toFixed(1);
      playbackElapsed.textContent = `0.0s / ${totalSec}s`;
      playbackFrameCounter.textContent = `Frame: 1 / ${loadedResult.frame_count}`;
    } catch (err) {
      console.error('Render failed:', err);
      alert(`Render error: ${err.message}`);
      btnRenderLoad.textContent = '⚡ Render & Load';
    } finally {
      btnRenderLoad.disabled = false;
    }
  }

  // Display a specific frame on both embedded screen and fullscreen HUD
  function displayFrame(index) {
    if (!loadedResult || !loadedResult.frames || loadedResult.frames.length === 0) return;
    if (index < 0 || index >= loadedResult.frames.length) return;

    const frame = loadedResult.frames[index];
    const dataUrl = frame.data_url;

    // Embedded Screen
    screenPlaceholder.style.display = 'none';
    screenImage.style.display = 'block';
    screenImage.src = dataUrl;

    const lumPct = Math.round(frame.luminance_level * 100);
    screenSymbolOverlay.textContent = frame.symbol || `F#${index + 1}`;
    screenLumOverlay.textContent = `${lumPct}% lum`;

    // Fullscreen Viewport
    if (fsImage) fsImage.src = dataUrl;
    if (fsSymbolBadge) fsSymbolBadge.textContent = `${frame.symbol} (${lumPct}%)`;
    if (fsFrameCounter) fsFrameCounter.textContent = `${index + 1} / ${loadedResult.frame_count}`;

    // Update Progress bar & labels
    const progressPct = ((index + 1) / loadedResult.frame_count) * 100;
    playbackProgress.style.width = `${progressPct.toFixed(1)}%`;
    playbackFrameCounter.textContent = `Frame: ${index + 1} / ${loadedResult.frame_count}`;
    playbackCurrentSymbol.textContent = `Symbol: ${frame.symbol} (${lumPct}%)`;

    const elapsedMs = loadedResult.frames.slice(0, index + 1).reduce((acc, f) => acc + f.duration_ms, 0);
    const elapsedSec = (elapsedMs / 1000).toFixed(1);
    const totalSec = (loadedResult.total_duration_ms / 1000).toFixed(1);
    playbackElapsed.textContent = `${elapsedSec}s / ${totalSec}s`;
  }

  function isBeacon() {
    return !!currentGenerator && currentGenerator.output_kind === 'video';
  }

  // Elapsed time (ms) at the start of frame `index`
  function elapsedAt(index) {
    let ms = 0;
    for (let i = 0; i < index && i < loadedResult.frames.length; i++) ms += loadedResult.frames[i].duration_ms;
    return ms;
  }

  // Tell the server about beacon transmissions (arms the live decoder, drives the mock sensor)
  function frameSchedule() {
    return loadedResult.frames.map((f) => ({
      d: f.duration_ms / 1000,
      level: f.luminance_level,
      symbol: f.symbol,
      tag: (f.metadata && f.metadata.tag) || null,
    }));
  }

  function txNotify(action, positionS = 0) {
    if (!loadedResult) return;
    const body = { action, position: positionS, loop: loopToggle.checked };
    if (isBeacon()) {
      body.beacon_id = loadedResult.code;
      body.params = renderedParams;
    } else {
      // OOK / PAM / RGBW: the generic level decoder needs the frame schedule
      body.generator_id = currentGenerator.id;
      if (action === 'start') body.schedule = frameSchedule();
    }
    fetch('/api/beacon/transmitter', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).catch((err) => console.warn('transmitter notify failed', err));
  }

  // Non-beacon generators have no live decoder: release the beacon decoder
  function disarmReceiver() {
    fetch('/api/beacon/transmitter', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'disarm' }),
    }).catch(() => {});
  }

  // Schedule next frame playback, anchored on an absolute clock (no drift)
  function stepPlayback() {
    if (!isPlaying || !loadedResult) return;

    displayFrame(currentFrameIndex);
    currentFrameIndex++;

    if (currentFrameIndex >= loadedResult.frame_count) {
      if (!loopToggle.checked) {
        const last = loadedResult.frames[loadedResult.frame_count - 1];
        playbackTimer = setTimeout(stopPlayback, last ? last.duration_ms : 200);
        return;
      }
      const loopStart = playbackAnchor + elapsedAt(loadedResult.frame_count);
      currentFrameIndex = 0;
      playbackAnchor = loopStart;
      playbackTimer = setTimeout(() => { if (isBeacon()) txNotify('restart', 0); stepPlayback(); },
        Math.max(0, loopStart - performance.now()));
      return;
    }
    const due = playbackAnchor + elapsedAt(currentFrameIndex);
    playbackTimer = setTimeout(stepPlayback, Math.max(0, due - performance.now()));
  }

  function startPlayback() {
    if (videoMode) { videoPlay(); return; }
    if (!loadedResult || loadedResult.frames.length === 0) return;
    isPlaying = true;
    btnPlayPause.textContent = '⏸ Pause Transmission';
    btnPlayPause.classList.remove('btn-success');
    btnPlayPause.classList.add('btn-warning');
    if (btnFsPlayPause) btnFsPlayPause.textContent = '⏸ Pause';

    const positionMs = elapsedAt(currentFrameIndex);
    playbackAnchor = performance.now() - positionMs;
    txNotify(txArmed ? 'resume' : 'start', positionMs / 1000);
    txArmed = true;
    stepPlayback();
  }

  function pausePlayback() {
    if (videoMode) { txVideoEl.pause(); return; }
    isPlaying = false;
    if (playbackTimer) clearTimeout(playbackTimer);
    txNotify('pause');
    btnPlayPause.textContent = '▶ Resume Transmission';
    btnPlayPause.classList.remove('btn-warning');
    btnPlayPause.classList.add('btn-success');
    if (btnFsPlayPause) btnFsPlayPause.textContent = '▶ Play';
  }

  function stopPlayback() {
    if (videoMode) { videoStop(); return; }
    isPlaying = false;
    if (playbackTimer) clearTimeout(playbackTimer);
    currentFrameIndex = 0;
    if (txArmed) txNotify('stop');
    txArmed = false;
    btnPlayPause.textContent = '▶ Start Transmission';
    btnPlayPause.classList.remove('btn-warning');
    btnPlayPause.classList.add('btn-success');
    if (btnFsPlayPause) btnFsPlayPause.textContent = '▶ Play';

    if (loadedResult && loadedResult.frames.length > 0) {
      displayFrame(0);
    }
  }

  function togglePlayPause() {
    if (isPlaying) {
      pausePlayback();
    } else {
      startPlayback();
    }
  }

  // Fullscreen Overlay Toggle
  function openFullscreen() {
    isFullscreenActive = true;
    fsOverlay.classList.add('active');

    // Attempt browser Fullscreen API for seamless experience
    if (document.documentElement.requestFullscreen) {
      document.documentElement.requestFullscreen().catch(() => {});
    }

    if (videoMode) {
      fsImage.style.display = 'none';
      moveVideo(fsOverlay);
    } else if (fsImage) {
      fsImage.style.display = '';
    }
    if (!videoMode && loadedResult && loadedResult.frames.length > 0) {
      displayFrame(currentFrameIndex);
    }
  }

  function closeFullscreen() {
    isFullscreenActive = false;
    fsOverlay.classList.remove('active');
    if (videoMode) moveVideo(screenDisplay);

    if (document.fullscreenElement && document.exitFullscreen) {
      document.exitFullscreen().catch(() => {});
    }
  }

  // Download GIF export
  function downloadGif() {
    if (!currentGenerator || !loadedResult) return;
    const code = encodeURIComponent(codeInput.value.trim());
    const fps = encodeURIComponent(fpsRange.value);
    const mode = encodeURIComponent(modeSelect.value);
    window.location.href = `/api/generators/${currentGenerator.id}/export-gif?code=${code}&fps=${fps}&mode=${mode}`;
  }

  // ---------------------------------------------------------------------------
  // Rendered beacon video played live (beacon generator, "Play on" = a video)
  // ---------------------------------------------------------------------------
  async function loadTxVideos() {
    if (!txVideoSel) return;
    try {
      const resp = await fetch('/api/beacon/videos');
      txVideos = resp.ok ? (await resp.json()).videos || [] : [];
    } catch { txVideos = []; }
    const keep = txVideoSel.value;
    txVideoSel.innerHTML = '<option value="">Gray preview (live frames)</option>' + txVideos.map((v) => {
      const amp = (v.config.amplitude * 100).toFixed(2).replace(/\.?0+$/, '');
      const a = v.analysis || {};
      const lock = a.lock_pred_snr === undefined || a.lock_pred_snr === null ? ''
        : ` · LOCK SNR ${Number(a.lock_pred_snr).toFixed(1)}${a.lock_pred_ok ? '' : ' ⚠'}`;
      return `<option value="${v.video_id}">ID ${v.beacon_id} · ${v.config.scheme} ±${amp}% · ${v.source.name}${v.source.start_s ? ` @${v.source.start_s}s` : ''}${lock}</option>`;
    }).join('');
    if ([...txVideoSel.options].some((o) => o.value === keep)) txVideoSel.value = keep;
    onVideoChoice();
  }

  function onVideoChoice() {
    const useVideo = !!(txVideoSel && txVideoSel.value);
    [txAmp, txLockAmp].forEach((el) => { if (el) el.disabled = useVideo; });
    const note = document.getElementById('tx-amp-note');
    if (note) {
      note.textContent = useVideo
        ? 'Amplitude is fixed by the rendered video (render another one in Beacon Lab › Build). Click Render & Load to load it.'
        : 'Changing it re-renders (and restarts) the transmission. Other parameters: Beacon Lab › Build.';
    }
  }

  function reportVideo(event) {
    if (!txVideo) return;
    fetch('/api/beacon/playback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_id: txVideo.video_id, event, position: txVideoEl.currentTime, variant: 'beacon' }),
    }).catch(() => {});
  }

  function loadVideoMode(videoId) {
    const meta = txVideos.find((v) => v.video_id === videoId);
    if (!meta) { alert('Video not found, refresh the list'); return; }
    resetLoadedData();
    videoMode = true;
    txVideo = meta;
    codeInput.value = String(meta.beacon_id);
    loadedResult = { code: String(meta.beacon_id), frames: [], frame_count: 0,
      total_duration_ms: meta.video.duration_s * 1000, video: meta };
    screenPlaceholder.style.display = 'none';
    screenImage.style.display = 'none';
    txVideoEl.style.display = 'block';
    if (!txVideoEl.src.endsWith(meta.url)) txVideoEl.src = meta.url;
    txVideoEl.currentTime = 0;
    btnPlayPause.disabled = false;
    btnStop.disabled = false;
    btnDownloadGif.disabled = true;
    playbackFrameCounter.textContent = `Video: ${meta.video.width}×${meta.video.height} @ ${meta.video.fps} fps`;
    playbackElapsed.textContent = `0.0s / ${meta.video.duration_s.toFixed(1)}s`;
    screenSymbolOverlay.textContent = `ID ${meta.beacon_id}`;
    screenLumOverlay.textContent = meta.source.name;
  }

  async function videoPlay() {
    if (!txArmed) {
      // arm the live beacon decoder with this video's configuration
      await fetch('/api/beacon/transmitter', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'start', video_id: txVideo.video_id }),
      }).catch((err) => console.warn('arm failed', err));
      txArmed = true;
    }
    await txVideoEl.play().catch((err) => console.warn(err));
  }

  function videoStop() {
    txVideoEl.pause();
    txVideoEl.currentTime = 0;
    reportVideo('stop');
    isPlaying = false;
    txArmed = false;
    setPlayButtons(false, false);
    playbackProgress.style.width = '0%';
  }

  function setPlayButtons(playing, resumable) {
    btnPlayPause.textContent = playing ? '⏸ Pause Transmission' : resumable ? '▶ Resume Transmission' : '▶ Start Transmission';
    btnPlayPause.classList.toggle('btn-warning', playing);
    btnPlayPause.classList.toggle('btn-success', !playing);
    if (btnFsPlayPause) btnFsPlayPause.textContent = playing ? '⏸ Pause' : '▶ Play';
  }

  // Move the single <video> between the embedded screen and the overlay
  function moveVideo(target) {
    if (!txVideoEl || txVideoEl.parentElement === target) return;
    const wasPlaying = !txVideoEl.paused;
    if (target === fsOverlay) target.insertBefore(txVideoEl, target.firstChild);
    else target.appendChild(txVideoEl);
    txVideoEl.style.display = 'block';
    if (wasPlaying) txVideoEl.play().catch(() => {});
  }

  function segmentLabel(t) {
    if (!txVideo || !txVideo.summary) return '--';
    const frameS = txVideo.summary.frame_s;
    const tf = t % frameS;
    const seg = (txVideo.segments || []).find((s) => s.start <= tf && tf < s.end);
    if (!seg) return '--';
    return seg.index >= 0 ? `${seg.kind} ${seg.index} = ${seg.value}` : seg.kind;
  }

  if (txVideoEl) {
    txVideoEl.addEventListener('playing', () => {
      isPlaying = true;
      setPlayButtons(true, false);
      reportVideo('playing');
    });
    txVideoEl.addEventListener('pause', () => {
      if (txVideoEl.ended || !videoMode) return;
      isPlaying = false;
      if (txVideoEl.currentTime > 0) setPlayButtons(false, true);
      reportVideo('pause');
    });
    txVideoEl.addEventListener('ended', () => {
      if (loopToggle.checked) {
        txVideoEl.currentTime = 0;
        txVideoEl.play().catch(() => {});
        return;
      }
      reportVideo('ended');
      isPlaying = false;
      txArmed = false;
      setPlayButtons(false, false);
    });
    txVideoEl.addEventListener('timeupdate', () => {
      if (!videoMode || !txVideo) return;
      const t = txVideoEl.currentTime;
      const total = txVideo.video.duration_s;
      playbackProgress.style.width = `${Math.min(100, (t / total) * 100).toFixed(1)}%`;
      playbackElapsed.textContent = `${t.toFixed(1)}s / ${total.toFixed(1)}s`;
      const label = segmentLabel(t);
      playbackCurrentSymbol.textContent = `Segment: ${label}`;
      if (fsSymbolBadge) fsSymbolBadge.textContent = label;
      if (fsFrameCounter) fsFrameCounter.textContent = `${t.toFixed(1)} / ${total.toFixed(1)} s`;
    });
  }

  // ---------------------------------------------------------------------------
  // Live receiver: what the phone's beacon decoder sees, in real time
  // ---------------------------------------------------------------------------
  const rx = {
    state: document.getElementById('tx-rx-state'),
    progress: document.getElementById('tx-rx-progress'),
    expected: document.getElementById('tx-rx-expected'),
    units: document.getElementById('tx-rx-units'),
    result: document.getElementById('tx-rx-result'),
    sub: document.getElementById('tx-rx-sub'),
    history: document.getElementById('tx-rx-history'),
    fs: document.getElementById('fullscreen-rx'),
  };
  let lastRxRender = 0;

  function num(v, nd = 2) {
    return v === null || v === undefined ? '--' : Number(v).toFixed(nd);
  }

  // ---------------------------------------------------------------------------
  // Live beacon amplitude (synced with Beacon Lab > Build)
  // ---------------------------------------------------------------------------
  const beaconCtl = document.getElementById('beacon-tx-controls');
  const txAmp = document.getElementById('tx-amp');
  const txLockAmp = document.getElementById('tx-lock-amp');

  function syncBeaconControls() {
    if (!beaconCtl) return;
    beaconCtl.style.display = isBeacon() ? '' : 'none';
    if (isBeacon() && txVideoSel && !txVideoSel.dataset.loaded) {
      txVideoSel.dataset.loaded = '1';
      loadTxVideos();
    }
    if (isBeacon() && window.BeaconLab) {
      const p = window.BeaconLab.getParams();
      if (p.amplitude_pct !== undefined) txAmp.value = p.amplitude_pct;
      if (p.lock_amplitude_pct !== undefined) txLockAmp.value = p.lock_amplitude_pct;
    }
  }

  async function onAmplitudeChange() {
    if (!isBeacon()) return;
    const amp = parseFloat(txAmp.value);
    const lockAmp = parseFloat(txLockAmp.value) || 0;
    if (!(amp >= 0)) return;
    if (window.BeaconLab) window.BeaconLab.setParams({ amplitude_pct: amp, lock_amplitude_pct: lockAmp });
    const wasPlaying = isPlaying;
    const wasLoaded = !!loadedResult;
    if (wasPlaying || txArmed) stopPlayback();
    if (wasLoaded) {
      await renderAndLoad();
      if (wasPlaying && loadedResult) startPlayback();
    }
  }

  // ---------------------------------------------------------------------------
  // History of decoded frames (kept in the browser)
  // ---------------------------------------------------------------------------
  const LOG_KEY = 'tx.rxlog';
  const logEl = document.getElementById('tx-rx-log');
  const fsLogEl = document.getElementById('fs-rx-log');
  let rxLog = [];
  try { rxLog = JSON.parse(localStorage.getItem(LOG_KEY) || '[]'); } catch { rxLog = []; }
  let lastLoggedBeacon = null; // `${t0}:${frame_index}` of the last logged beacon frame
  let lastLoggedCycle = null;

  function saveLog() {
    try { localStorage.setItem(LOG_KEY, JSON.stringify(rxLog.slice(-100))); } catch { /* ignore */ }
  }

  function renderLog() {
    if (!logEl) return;
    if (!rxLog.length) {
      logEl.innerHTML = '<span class="muted small">No decoded frame yet</span>';
      if (fsLogEl) fsLogEl.innerHTML = '';
      return;
    }
    const rows = rxLog.slice(-8).reverse().map((e) => {
      const cls = e.ok === true ? 'ok' : e.ok === false ? 'ko' : 'muted';
      return `<div class="log-row"><span class="muted">${e.time}</span><span>${e.gen}</span><span>${e.amp}</span>`
        + `<span>sent <b>${e.sent}</b></span><span>got <b class="${cls}">${e.got}</b> ${e.ok === true ? '✓' : e.ok === false ? '✗' : ''}</span>`
        + `<span class="muted">${e.info}</span></div>`;
    }).join('');
    logEl.innerHTML = rows;
    if (fsLogEl) {
      fsLogEl.innerHTML = rxLog.slice(-4).reverse().map((e) => {
        const cls = e.ok === true ? 'ok' : e.ok === false ? 'ko' : 'muted';
        return `<div class="log-row"><span class="muted">${e.time}</span><span>${e.amp}</span>`
          + `<span>sent <b>${e.sent}</b></span><span>got <b class="${cls}">${e.got}</b></span></div>`;
      }).join('');
    }
  }

  function pushLog(entry) {
    rxLog.push({ time: new Date().toLocaleTimeString('en-GB'), ...entry });
    saveLog();
    renderLog();
  }

  function ampLabel() {
    if (!isBeacon()) return `${parseFloat(fpsRange.value).toFixed(1)} fps`;
    if (videoMode && txVideo) {
      const a = (txVideo.config.amplitude * 100).toFixed(2).replace(/\.?0+$/, '');
      return `±${a}% · ${txVideo.source.name}`;
    }
    const a = renderedParams.amplitude_pct;
    const l = renderedParams.lock_amplitude_pct;
    return `±${a}%${l ? ` / LOCK ±${l}%` : ''}`;
  }

  function logBeacon(st) {
    const f = st.last_frame;
    if (!f) return;
    const key = `${f.frame_start}:${st.frame_index}`;
    if (key === lastLoggedBeacon) return;
    lastLoggedBeacon = key;
    pushLog({
      gen: `beacon ${st.scheme}`, amp: ampLabel(), sent: st.expected_id ?? '--', got: f.beacon_id,
      ok: f.correct, info: `margin ${num(f.min_ratio, 2)}${f.checksum_ok === false ? ' · checksum ✗' : ''}`
        + (st.calibration && st.calibration.lux_per_pct ? ` · ${num(st.calibration.lux_per_pct, 2)} lux/%` : ''),
    });
  }

  function logLevel(st) {
    if (!st.cycle_complete || st.cycle_start_k === null || st.cycle_start_k === lastLoggedCycle) return;
    if (!st.cycle.every((d) => d.final)) return; // only log frozen decisions
    lastLoggedCycle = st.cycle_start_k;
    const short = (sym) => String(sym ?? '?').replace(/^bit_/, '').replace(/^Color_/, '').replace(/^L/, '');
    const payload = st.cycle.filter((d) => d.tag === 'payload' || !d.tag);
    const errs = payload.filter((d) => d.correct === false).length;
    pushLog({
      gen: currentGenerator ? currentGenerator.id : 'level', amp: ampLabel(),
      sent: payload.map((d) => short(d.sent)).join(''), got: payload.map((d) => short(d.decoded)).join(''),
      ok: errs === 0, info: `${errs}/${payload.length} errors · latency ${num(st.latency_s, 2)} s`,
    });
  }

  // Copy the embedded Sent / Detected panel into the fullscreen overlay
  const fsRx = {
    state: document.getElementById('fs-rx-state'),
    expected: document.getElementById('fs-rx-expected'),
    units: document.getElementById('fs-rx-units'),
    result: document.getElementById('fs-rx-result'),
    history: document.getElementById('fs-rx-history'),
  };
  function mirrorFullscreen() {
    if (!fsRx.state) return;
    fsRx.state.textContent = rx.state.textContent;
    fsRx.state.className = rx.state.className;
    fsRx.expected.innerHTML = rx.expected.innerHTML;
    fsRx.units.innerHTML = rx.units.innerHTML;
    fsRx.result.innerHTML = rx.result.innerHTML;
    fsRx.history.innerHTML = rx.history.innerHTML;
  }

  function renderLevel(st) {
    logLevel(st);
    rx.state.textContent = st.state;
    rx.state.className = 'mon-state s-decoding';
    rx.progress.style.width = `${Math.max(0, Math.min(1, st.progress || 0)) * 100}%`;
    const cyc = st.cycle || [];
    const short = (sym) => String(sym ?? '·').replace(/^bit_/, '').replace(/^Color_/, '');
    rx.expected.innerHTML = cyc.map((d) => `<span class="chip" title="${d.tag || ''}">${short(d.sent)}</span>`).join('');
    rx.units.innerHTML = cyc.map((d) => {
      const cls = d.correct === true ? 'good' : d.correct === false ? 'bad' : 'pending';
      const prov = d.final ? '' : ' prov';
      return `<span class="chip ${cls}${prov}" title="${d.lux ?? '--'} lux · ${d.n} pts${d.final ? '' : ' · provisional (calibrating)'}">${short(d.decoded)}</span>`;
    }).join('');
    const ser = st.symbol_error_rate;
    const payload = st.payload_total
      ? ` · payload errors ${st.payload_errors}/${st.payload_total}`
      : '';
    const calib = st.calibrated ? '' : ' <span class="muted">· calibrating levels (dashed = provisional)</span>';
    rx.result.innerHTML = (st.frames_decided
      ? `Symbol errors <b>${st.symbol_errors}/${st.frames_decided}</b> (${num((ser || 0) * 100, 1)} %)${payload}`
      : 'Waiting for the first frames…') + calib;
    const centers = (st.centers_lux || []).map((c) => num(c, 0)).join(' / ');
    rx.sub.textContent = `${st.levels.length} levels · centers ${centers || '--'} lux · separation ${num(st.separation, 2)} · `
      + `latency ${num(st.latency_s, 2)} s · ${num(st.frame_s * 1000, 0)} ms / frame`;
    rx.history.innerHTML = st.warning ? `<span class="ko">⚠ ${st.warning}</span>` : '';
    mirrorFullscreen();
  }

  function renderReceiver(info) {
    if (!rx.state) return;
    const st = info && info.state;
    if (st && st.active && st.kind === 'level' && !isBeacon()) {
      renderLevel(st);
      return;
    }
    if (!st || !st.active || !isBeacon() || st.kind === 'level') {
      rx.state.textContent = 'IDLE';
      rx.state.className = 'mon-state';
      rx.progress.style.width = '0%';
      rx.expected.innerHTML = '';
      rx.units.innerHTML = '';
      rx.sub.textContent = '';
      rx.history.textContent = '';
      rx.result.textContent = isBeacon()
        ? 'Start a transmission to arm the beacon decoder.'
        : 'Start a transmission to arm the live decoder (blind level clustering).';
      mirrorFullscreen();
      return;
    }
    rx.state.textContent = st.state;
    rx.state.className = `mon-state s-${st.state.toLowerCase()}`;
    rx.progress.style.width = `${Math.max(0, Math.min(1, st.progress || 0)) * 100}%`;

    const exp = st.expected_units || [];
    rx.expected.innerHTML = exp.map((u) => `<span class="chip">${u}</span>`).join('');
    const units = st.units || [];
    rx.units.innerHTML = Array.from({ length: st.n_units }, (_, k) => {
      const u = units[k];
      if (!u) return `<span class="chip pending">${k === st.unit_index && st.state === 'DECODING' ? '…' : '·'}</span>`;
      const cls = u.correct === true ? 'good' : u.correct === false ? 'bad' : '';
      return `<span class="chip ${cls}" title="margin ${num(u.ratio)}">${u.value}<small>${num(u.ratio, 1)}</small></span>`;
    }).join('');

    let sub = '';
    if (st.state === 'LOCKING' && st.lock_score) {
      const ls = st.lock_score;
      const th = st.thresholds || {};
      const okS = ls.snr >= (th.lock_snr ?? 8) ? '✓' : '✗';
      const okR = ls.ratio >= (th.lock_ratio ?? 2) ? '✓' : '✗';
      sub = `LOCK detector: tone ${num(ls.amp, 2)} lux · SNR ${num(ls.snr, 1)} ${okS} (≥ ${th.lock_snr ?? 8}) · `
        + `ratio ${num(ls.ratio, 1)} ${okR} (≥ ${th.lock_ratio ?? 2}) · ${ls.n} pts · lux ${num(ls.lux_mean, 1)} ± ${num(ls.lux_std, 2)}`;
      if (ls.n < 10) sub += ' · too few samples (sensor only reports on change?)';
    } else if (st.state === 'LOCKING') {
      sub = 'LOCK detector: filling the window…';
    }
    const lb = st.lock_best;
    if (st.state === 'LOCKING' && lb) {
      const exp = st.lock_expected_pct;
      rx.history.innerHTML = `Best since start: SNR <b>${num(lb.snr, 1)}</b> · ratio ${num(lb.ratio, 1)} · tone ${num(lb.amp, 2)} lux`
        + ` = <b>${num(lb.rel_amp_pct, 2)} %</b> of ${num(lb.lux_mean, 0)} lux (LOCK sent at ±${exp} %)`
        + (lb.rel_amp_pct !== undefined && exp && lb.rel_amp_pct < exp / 4
          ? ' · <span class="ko">the sensor sees far less modulation than sent: patch too small / phone not on the pattern?</span>' : '');
    }
    else if (st.state === 'CALIBRATING') sub = 'LOCK found, checking gap / calibrating…';
    else if (st.state === 'DECODING') sub = `unit ${st.unit_index + 1}/${st.n_units}`;
    const cal = st.calibration;
    if (cal && cal.lux_per_pct) sub += ` · ${num(cal.lux_per_pct, 3)} lux/% · noise ${num(cal.gap_noise_lux, 3)} lux`;
    if (st.rejected_locks) {
      const rj = st.last_rejection || {};
      sub += ` · ${st.rejected_locks} rejected lock(s) (tone still ${num(rj.gap_ratio, 2)}× in the gap, max ${(st.thresholds || {}).gap_ratio ?? 0.45})`;
    }
    rx.sub.textContent = sub;

    logBeacon(st);
    const best = st.combined || st.last_frame;
    const mark = (v) => (v === true ? '✓' : v === false ? '✗' : '');
    if (best) {
      rx.result.innerHTML = `Detected ID <b>${best.beacon_id}</b> ${mark(best.correct)} · sent ${st.expected_id} · checksum ${mark(best.checksum_ok) || '–'}${st.combined ? ` · combined over ${st.combined.n_frames} frames` : ''}`;
    } else {
      rx.result.textContent = `Sent ID ${st.expected_id ?? '--'} · waiting for a full frame`;
    }
    const frames = st.frames || [];
    if (frames.length) {
      rx.history.textContent = `History: ${frames.map((f) => `${f.beacon_id}${mark(f.correct)}`).join('  ')}`;
    } else if (!(st.state === 'LOCKING' && lb)) {
      rx.history.textContent = '';
    }

    mirrorFullscreen();
  }

  window.addEventListener('als-sse', (ev) => {
    const msg = ev.detail;
    if (!msg || msg.type !== 'decoder_state') return;
    const now = performance.now();
    if (now - lastRxRender < 150) return;
    lastRxRender = now;
    renderReceiver(msg.data);
  });

  // Event Listeners setup
  function setupTransmitterBindings() {
    if (txAmp) txAmp.addEventListener('change', onAmplitudeChange);
    if (txVideoSel) {
      txVideoSel.addEventListener('focus', loadTxVideos);
      txVideoSel.addEventListener('change', () => { resetLoadedData(); onVideoChoice(); });
    }
    if (txLockAmp) txLockAmp.addEventListener('change', onAmplitudeChange);
    const clear = document.getElementById('tx-log-clear');
    if (clear) clear.addEventListener('click', () => { rxLog = []; saveLog(); renderLog(); });
    renderLog();
    genSelect.addEventListener('change', () => onGeneratorSelected(genSelect.value));
    btnGenerateCode.addEventListener('click', generateNewCode);

    fpsRange.addEventListener('input', () => {
      fpsVal.textContent = `${parseFloat(fpsRange.value).toFixed(1)} Hz`;
    });

    btnRenderLoad.addEventListener('click', renderAndLoad);
    btnPlayPause.addEventListener('click', togglePlayPause);
    btnStop.addEventListener('click', stopPlayback);
    btnDownloadGif.addEventListener('click', downloadGif);

    btnFullscreenToggle.addEventListener('click', openFullscreen);
    btnFsClose.addEventListener('click', closeFullscreen);
    btnFsPlayPause.addEventListener('click', togglePlayPause);

    // Escape key closes fullscreen
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && isFullscreenActive) {
        closeFullscreen();
      } else if (e.key === ' ' && isFullscreenActive) {
        e.preventDefault();
        togglePlayPause();
      }
    });

    // Space bar toggles play/pause when transmitter or fullscreen has focus
    document.addEventListener('fullscreenchange', () => {
      if (!document.fullscreenElement && isFullscreenActive) {
        closeFullscreen();
      }
    });
  }

  window.addEventListener('load', () => {
    setupTransmitterBindings();
    loadGenerators();
  });
})();

