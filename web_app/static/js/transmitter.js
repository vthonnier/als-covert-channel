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
    const code = codeInput.value.trim();
    if (!code) {
      alert('Please enter or generate a code sequence first.');
      return;
    }

    const fps = parseFloat(fpsRange.value);
    const mode = modeSelect.value;

    btnRenderLoad.disabled = true;
    btnRenderLoad.textContent = '⏳ Rendering...';

    try {
      const resp = await fetch(`/api/generators/${currentGenerator.id}/render`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          code: code,
          fps: fps,
          params: { mode: mode },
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

  // Schedule next frame playback
  function stepPlayback() {
    if (!isPlaying || !loadedResult) return;

    displayFrame(currentFrameIndex);
    const frame = loadedResult.frames[currentFrameIndex];
    const duration = frame ? frame.duration_ms : 200;

    currentFrameIndex++;

    if (currentFrameIndex >= loadedResult.frame_count) {
      if (loopToggle.checked) {
        currentFrameIndex = 0;
        playbackTimer = setTimeout(stepPlayback, duration);
      } else {
        stopPlayback();
      }
    } else {
      playbackTimer = setTimeout(stepPlayback, duration);
    }
  }

  function startPlayback() {
    if (!loadedResult || loadedResult.frames.length === 0) return;
    isPlaying = true;
    btnPlayPause.textContent = '⏸ Pause Transmission';
    btnPlayPause.classList.remove('btn-success');
    btnPlayPause.classList.add('btn-warning');
    if (btnFsPlayPause) btnFsPlayPause.textContent = '⏸ Pause';

    stepPlayback();
  }

  function pausePlayback() {
    isPlaying = false;
    if (playbackTimer) clearTimeout(playbackTimer);
    btnPlayPause.textContent = '▶ Resume Transmission';
    btnPlayPause.classList.remove('btn-warning');
    btnPlayPause.classList.add('btn-success');
    if (btnFsPlayPause) btnFsPlayPause.textContent = '▶ Play';
  }

  function stopPlayback() {
    isPlaying = false;
    if (playbackTimer) clearTimeout(playbackTimer);
    currentFrameIndex = 0;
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

    if (loadedResult && loadedResult.frames.length > 0) {
      displayFrame(currentFrameIndex);
    }
  }

  function closeFullscreen() {
    isFullscreenActive = false;
    fsOverlay.classList.remove('active');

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

  // Event Listeners setup
  function setupTransmitterBindings() {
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

