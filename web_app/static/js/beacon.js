/**
 * Beacon Lab client: build beacon videos, play them (A/B, fullscreen), run
 * trials and parameter-sweep campaigns, monitor the live decoder and plot
 * aggregated results.
 */

(() => {
  const $ = (id) => document.getElementById(id);
  const api = async (url, opts = {}) => {
    const resp = await fetch(url, {
      headers: { 'Content-Type': 'application/json' },
      ...opts,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    return data;
  };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const fmt = (v, nd = 2) => (v === null || v === undefined || Number.isNaN(v) ? '--'
    : typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toFixed(nd)) : String(v));
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const tick = (v) => (v === true ? '<span class="ok">✓</span>' : v === false ? '<span class="ko">✗</span>' : '<span class="muted">–</span>');
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* ignore */ } },
  };

  // ------------------------------------------------------------------ state
  let schema = {};
  let sources = [];
  let videos = [];
  let currentVideo = null;
  let activeTrial = null;
  let waveChart = null;
  let resultsChart = null;
  let selectedCampaign = null;
  let campaignRunning = false;
  let stopRequested = false;

  const GROUPS = [
    ['Protocol', ['scheme', 'amplitude_pct', 'id_bits', 'checksum', 'repeats']],
    ['LOCK preamble & framing', ['preamble', 'lock_freq', 'lock_s', 'lock_amplitude_pct', 'gap_s', 'lead_s', 'tail_s']],
    ['FSK', ['freqs', 'slot_s', 'margin_s']],
    ['PN / BPSK', ['chip_rate', 'pn_length']],
    ['Content-adaptive', ['adaptive', 'adaptive_target_luma', 'adaptive_max_pct', 'adaptive_window_s', 'start_mode']],
    ['Source & encoding', ['source', 'source_start_s', 'gray_level', 'width', 'fps', 'crf', 'preset', 'dither', 'dither_block', 'build_reference']],
  ];

  // Human-readable labels for the Build form (the raw key stays in the tooltip).
  const LABELS = {
    scheme: 'Scheme', amplitude_pct: 'Amplitude (%)', id_bits: 'ID bits', checksum: 'Checksum', repeats: 'Repeats',
    preamble: 'LOCK preamble', lock_freq: 'LOCK tone (Hz)', lock_s: 'LOCK length (s)', lock_amplitude_pct: 'LOCK amplitude (%)',
    gap_s: 'Gap (s)', lead_s: 'Lead-in (s)', tail_s: 'Tail (s)',
    freqs: 'Tones (Hz)', slot_s: 'Slot (s)', margin_s: 'Slot margin (s)',
    chip_rate: 'Chip rate (Hz)', pn_length: 'PN length',
    adaptive: 'Adaptive gain', adaptive_target_luma: 'Target luma', adaptive_max_pct: 'Max amplitude (%)',
    adaptive_window_s: 'Window (s)', start_mode: 'Start',
    source: 'Source', source_start_s: 'Source start (s)', gray_level: 'Gray level', width: 'Width (px)', fps: 'FPS',
    crf: 'CRF', preset: 'x264 preset', dither: 'Dither', dither_block: 'Dither block (px)', build_reference: 'Reference video',
  };

  // Recommended since the 2026-12-06 batches (docs/results/2026-12-06b.md): high tones
  // with 10 s slots or PN, and the content-adaptive beacon (boost on dark content,
  // frame placed on the brightest stretch of the clip).
  const ADAPTIVE_ON = { adaptive: 'boost', adaptive_target_luma: 0.3, adaptive_max_pct: 12, adaptive_window_s: 2, start_mode: 'brightest' };
  const ADAPTIVE_OFF = { adaptive: 'off', start_mode: 'fixed' };
  const PRESETS = {
    pn_adaptive: { scheme: 'pn', amplitude_pct: 3, preamble: true, checksum: true, chip_rate: 2.5, pn_length: 15, lock_s: 6, gap_s: 2, lead_s: 3, tail_s: 2, id_bits: 8, repeats: 1, ...ADAPTIVE_ON },
    fsk_hi10_adaptive: { scheme: 'fsk', amplitude_pct: 3, preamble: true, checksum: true, slot_s: 10, margin_s: 1, lock_s: 6, gap_s: 2, lead_s: 3, tail_s: 2, id_bits: 8, repeats: 1, freqs: '1.1,1.5,1.9,2.3', ...ADAPTIVE_ON },
    fsk_default: { scheme: 'fsk', amplitude_pct: 1, preamble: true, checksum: true, slot_s: 20, margin_s: 1, lock_s: 6, gap_s: 2, lead_s: 3, tail_s: 2, id_bits: 8, repeats: 1, freqs: '0.5,0.8,1.1,1.4', ...ADAPTIVE_OFF },
    fsk_legacy: { scheme: 'fsk', amplitude_pct: 0.5, preamble: false, checksum: false, slot_s: 20, margin_s: 1, lead_s: 5, tail_s: 0, id_bits: 8, repeats: 1, freqs: '0.5,0.8,1.1,1.4' },
    pn_default: { scheme: 'pn', amplitude_pct: 1, preamble: true, checksum: true, chip_rate: 2, pn_length: 15, lock_s: 6, gap_s: 2, lead_s: 3, tail_s: 2, id_bits: 8, repeats: 1 },
    fast_test: { scheme: 'fsk', amplitude_pct: 1, preamble: true, checksum: true, slot_s: 6, margin_s: 1, lock_s: 4, gap_s: 1.5, lead_s: 2, tail_s: 1, id_bits: 4, repeats: 1 },
    // 8 tones (3 bits/slot) + 5 s slots: a full 8-bit ID in ~28 s instead of 113 s.
    fsk_fast: { scheme: 'fsk', amplitude_pct: 3, preamble: true, checksum: true, slot_s: 5, margin_s: 0.8, lock_s: 4, gap_s: 1.5, lead_s: 2, tail_s: 1, id_bits: 8, repeats: 1, freqs: '0.4,0.6,0.8,1.0,1.2,1.4,1.6,1.8' },
  };

  // ------------------------------------------------------------------- tabs
  function setupTabs() {
    document.querySelectorAll('[data-lab-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('[data-lab-tab]').forEach((b) => b.classList.toggle('active', b === btn));
        document.querySelectorAll('[data-lab-pane]').forEach((p) => p.classList.toggle('active', p.dataset.labPane === btn.dataset.labTab));
        store.set('lab.tab', btn.dataset.labTab);
        if (btn.dataset.labTab === 'trials') loadVideos();
        if (btn.dataset.labTab === 'campaigns') loadCampaigns();
        if (btn.dataset.labTab === 'results') loadResults();
      });
    });
    const tab = store.get('lab.tab', 'build');
    const btn = document.querySelector(`[data-lab-tab="${tab}"]`);
    if (btn) btn.click();
  }

  // -------------------------------------------------------------- the form
  function inputFor(key, spec, value) {
    const id = `bp-${key}`;
    if (key === 'source') {
      const opts = sources.map((s) => `<option value="${esc(s.id)}" ${s.id === value ? 'selected' : ''}>${esc(s.name)}${s.duration ? ` (${s.duration.toFixed(0)} s, ${s.width}×${s.height})` : ''}</option>`).join('');
      return `<select id="${id}" data-key="${key}" data-type="str">${opts}</select>`;
    }
    if (spec.type === 'select') {
      const opts = spec.options.map((o) => `<option value="${esc(o)}" ${String(o) === String(value) ? 'selected' : ''}>${esc(o)}</option>`).join('');
      return `<select id="${id}" data-key="${key}" data-type="${typeof spec.options[0] === 'number' ? 'int' : 'str'}">${opts}</select>`;
    }
    if (spec.type === 'bool') {
      return `<input type="checkbox" id="${id}" data-key="${key}" data-type="bool" ${value ? 'checked' : ''}>`;
    }
    const step = spec.type === 'int' ? '1' : 'any';
    const type = spec.type === 'str' ? 'text' : 'number';
    return `<input type="${type}" step="${step}" id="${id}" data-key="${key}" data-type="${spec.type}" value="${esc(value)}">`;
  }

  function renderForm(values) {
    const form = $('b-form');
    form.innerHTML = GROUPS.map(([title, keys]) => {
      const rows = keys.filter((k) => schema[k]).map((k) => {
        const spec = schema[k];
        const v = values[k] !== undefined ? values[k] : spec.default;
        return `<label class="param" title="${esc(k)}${spec.description ? ` · ${esc(spec.description)}` : ''}"><span>${esc(LABELS[k] || k)}</span>${inputFor(k, spec, v)}</label>`;
      }).join('');
      return `<fieldset data-group="${esc(title)}"><legend>${esc(title)}</legend>${rows}</fieldset>`;
    }).join('');
    form.querySelectorAll('[data-key]').forEach((el) => el.addEventListener('change', onFormChange));
    syncSchemeGroups();
  }

  function syncSchemeGroups() {
    const scheme = (getParams().scheme || 'fsk');
    document.querySelectorAll('#b-form fieldset').forEach((fs) => {
      const g = fs.dataset.group;
      fs.classList.toggle('dimmed', (g === 'FSK' && scheme !== 'fsk') || (g === 'PN / BPSK' && scheme !== 'pn'));
    });
  }

  function readInput(el) {
    const t = el.dataset.type;
    if (t === 'bool') return el.checked;
    if (t === 'int') return parseInt(el.value, 10);
    if (t === 'float') return parseFloat(el.value);
    return el.value;
  }

  function getParams() {
    const out = {};
    document.querySelectorAll('#b-form [data-key]').forEach((el) => { out[el.dataset.key] = readInput(el); });
    return out;
  }

  function getBeaconId() { return parseInt($('b-id').value, 10) || 0; }

  let previewTimer = null;
  function onFormChange() {
    store.set('lab.params', getParams());
    store.set('lab.id', getBeaconId());
    syncSchemeGroups();
    clearTimeout(previewTimer);
    previewTimer = setTimeout(updatePreview, 250);
  }

  async function updatePreview() {
    try {
      const data = await api('/api/beacon/preview', { method: 'POST', body: { beacon_id: getBeaconId(), params: getParams() } });
      const s = data.summary;
      $('b-summary').innerHTML = `
        <b>${s.scheme.toUpperCase()}</b> · ±${s.amplitude_pct}% ${s.lock_amplitude_pct ? `(LOCK ±${s.lock_amplitude_pct}%)` : '(no LOCK)'} ·
        ${s.n_units} units × ${s.unit_s}s · frame ${s.frame_s}s · total <b>${s.total_s}s</b> · ${s.bitrate_bps} bit/s<br>
        units: <code>${data.units.join(' ')}</code> · video id <code>${esc(data.video_id)}</code>`;
      drawWave(data);
    } catch (err) {
      $('b-summary').innerHTML = `<span class="ko">${esc(err.message)}</span>`;
    }
  }

  function drawWave(data) {
    const g = data.waveform.gain;
    const pts = g.map((v, i) => ({ x: i * data.waveform.dt, y: v * 100 }));
    if (!waveChart) {
      waveChart = new Chart($('b-wave').getContext('2d'), {
        type: 'line',
        data: { datasets: [{ data: pts, borderColor: '#ffb224', borderWidth: 1, pointRadius: 0, tension: 0 }] },
        options: {
          animation: false, responsive: true, maintainAspectRatio: false, parsing: false,
          plugins: { legend: { display: false } },
          scales: {
            x: { type: 'linear', title: { display: true, text: 't (s)', color: '#8f8f8f' }, ticks: { color: '#8f8f8f' }, grid: { display: false }, border: { display: false } },
            y: { title: { display: true, text: 'gain (%)', color: '#8f8f8f' }, ticks: { color: '#8f8f8f' }, grid: { color: 'rgba(255,255,255,0.06)' } },
          },
        },
      });
    } else {
      waveChart.data.datasets[0].data = pts;
      waveChart.update('none');
    }
  }

  async function loadSchema() {
    const [sc, src] = await Promise.all([api('/api/beacon/schema'), api('/api/beacon/sources')]);
    schema = sc.parameters_schema;
    sources = src.sources;
    const saved = store.get('lab.params', null);
    const values = saved || Object.fromEntries(Object.entries(schema).map(([k, v]) => [k, v.default]));
    $('b-id').value = store.get('lab.id', 228);
    renderForm(values);
    updatePreview();
    renderSweepRows();
  }

  function applyPreset(name) {
    if (!PRESETS[name]) return;
    const current = getParams();
    renderForm({ ...current, ...PRESETS[name] });
    onFormChange();
  }

  // ------------------------------------------------------------- render jobs
  async function render(force) {
    try {
      const job = await api('/api/beacon/render', { method: 'POST', body: { beacon_id: getBeaconId(), params: getParams(), force } });
      pollJobs();
      if (job.status === 'done') loadVideos();
    } catch (err) {
      alert(`Render error: ${err.message}`);
    }
  }

  let jobsTimer = null;
  let lastDone = new Set();
  async function pollJobs() {
    clearTimeout(jobsTimer);
    let busy = false;
    try {
      const { jobs } = await api('/api/beacon/jobs');
      busy = jobs.some((j) => j.status === 'queued' || j.status === 'running');
      $('b-jobs').innerHTML = jobs.length === 0 ? '<li class="muted">Render queue is empty</li>' : jobs.slice(0, 12).map((j) => `
        <li class="job ${j.status}">
          <div class="job-head"><code>${esc(j.video_id)}</code><span>${esc(j.status)}</span></div>
          <div class="progress-container"><div class="progress-bar" style="width:${(j.progress * 100).toFixed(1)}%"></div></div>
          <div class="job-msg">${esc(j.error || j.message)} ${j.status === 'queued' || j.status === 'running' ? `<button type="button" class="link" data-cancel="${j.job_id}">cancel</button>` : ''}</div>
        </li>`).join('');
      $('b-jobs').querySelectorAll('[data-cancel]').forEach((b) => b.addEventListener('click', () => api(`/api/beacon/jobs/${b.dataset.cancel}/cancel`, { method: 'POST' }).then(pollJobs)));
      const done = new Set(jobs.filter((j) => j.status === 'done').map((j) => j.job_id));
      if ([...done].some((id) => !lastDone.has(id))) { loadVideos(); if (selectedCampaign) showCampaign(selectedCampaign); }
      lastDone = done;
    } catch (err) {
      console.warn('jobs poll failed', err);
    }
    jobsTimer = setTimeout(pollJobs, busy ? 1000 : 5000);
  }

  // ----------------------------------------------------------------- videos
  async function loadVideos() {
    try {
      videos = (await api('/api/beacon/videos')).videos;
    } catch { videos = []; }
    const rows = videos.map((v) => {
      const a = v.analysis || {};
      return `<tr class="${currentVideo && currentVideo.video_id === v.video_id ? 'selected' : ''}">
        <td><code title="${esc(v.video_id)}">${esc(v.video_id.slice(0, 26))}</code></td>
        <td>${v.beacon_id}</td><td>${esc(v.config.scheme)}</td>
        <td>${fmt(v.config.amplitude * 100, 2)}</td>
        <td>${esc(v.source.name)}${v.source.start_s ? ` @${v.source.start_s}s` : ''}</td>
        <td>${a.realized_amplitude !== null && a.realized_amplitude !== undefined ? fmt(a.realized_amplitude * 100, 3) : '--'}</td>
        <td>${fmt(a.content_interference, 2)}</td>
        <td class="${a.lock_pred_ok === false ? 'ko' : a.lock_pred_ok ? 'ok' : ''}" title="ideal-sensor LOCK SNR (scene fluctuation as noise) / ratio; live detector needs SNR ≥ 8">${fmt(a.lock_pred_snr, 1)}</td>
        <td>${fmt(v.video.duration_s, 0)}s</td>
        <td class="actions"><button type="button" data-load="${esc(v.video_id)}">Load</button><button type="button" class="btn-danger" data-del="${esc(v.video_id)}">Delete</button></td>
      </tr>`;
    }).join('');
    $('v-table').innerHTML = `<thead><tr><th>video</th><th>ID</th><th>scheme</th><th>amp %</th><th>source</th>
      <th title="Amplitude measured after x264 encoding (%)">realized %</th><th title="Scene luminance fluctuation at the beacon frequencies, relative to the beacon amplitude">content ×</th><th title="Predicted LOCK SNR with an ideal sensor (needs ≥ 8)">LOCK SNR</th><th>dur</th><th></th></tr></thead>
      <tbody>${rows || '<tr><td colspan="10" class="muted">No rendered video yet. Render one in the Build tab.</td></tr>'}</tbody>`;
    $('v-table').querySelectorAll('[data-load]').forEach((b) => b.addEventListener('click', () => loadVideo(b.dataset.load)));
    $('v-table').querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Delete this video (and its reference)?')) return;
      await api(`/api/beacon/videos/${b.dataset.del}`, { method: 'DELETE' });
      loadVideos();
    }));
    const sel = $('a-video');
    const keep = sel.value;
    sel.innerHTML = '<option value="__legacy__">legacy layout (make_id.py)</option><option value="__build__">Build tab parameters</option>'
      + videos.map((v) => `<option value="${esc(v.video_id)}">${esc(v.video_id)}</option>`).join('');
    if ([...sel.options].some((o) => o.value === keep)) sel.value = keep;
  }

  function loadVideo(videoId) {
    currentVideo = videos.find((v) => v.video_id === videoId) || null;
    if (!currentVideo) return;
    $('p-title').textContent = `Player — ${currentVideo.video_id} (ID ${currentVideo.beacon_id})`;
    setPlayerVariant($('p-variant').value);
    $('p-video-ref').src = currentVideo.reference_url || '';
    loadVideos();
  }

  function setPlayerVariant(variant) {
    if (!currentVideo) return;
    const v = $('p-video');
    const url = variant === 'reference' && currentVideo.reference_url ? currentVideo.reference_url : currentVideo.url;
    v.dataset.variant = variant === 'reference' && currentVideo.reference_url ? 'reference' : 'beacon';
    v.dataset.videoId = currentVideo.video_id;
    v.src = url;
  }

  // Report player events to the server (timing for trials & mock simulation)
  function bindReporting(videoEl) {
    const send = (event) => {
      if (!videoEl.dataset.videoId || videoEl.dataset.report === 'off') return;
      api('/api/beacon/playback', {
        method: 'POST',
        body: { video_id: videoEl.dataset.videoId, event, position: videoEl.currentTime, variant: videoEl.dataset.variant || 'beacon' },
      }).catch(() => {});
    };
    videoEl.addEventListener('playing', () => send('playing'));
    videoEl.addEventListener('pause', () => { if (!videoEl.ended) send('pause'); });
    videoEl.addEventListener('ended', () => send('ended'));
    videoEl.addEventListener('seeked', () => { if (!videoEl.paused) send('seeked'); });
  }

  function toggleAB() {
    const box = $('p-box');
    const on = !box.classList.contains('ab');
    box.classList.toggle('ab', on);
    $('p-video-ref').style.display = on ? 'block' : 'none';
    if (on) {
      $('p-variant').value = 'beacon';
      setPlayerVariant('beacon');
    }
  }

  async function playInline() {
    const v = $('p-video');
    if (!currentVideo) return alert('Load a video first');
    if (!v.paused) { v.pause(); if ($('p-box').classList.contains('ab')) $('p-video-ref').pause(); return; }
    if ($('p-box').classList.contains('ab')) {
      const r = $('p-video-ref');
      r.currentTime = v.currentTime;
      await Promise.all([v.play(), r.play()]).catch(() => {});
    } else {
      await v.play().catch(() => {});
    }
  }

  // ------------------------------------------------------------- fullscreen
  const fs = { el: null, video: null, hudTimer: null };
  function openFs() {
    fs.el.classList.add('active');
    if (fs.el.requestFullscreen && !document.fullscreenElement) fs.el.requestFullscreen().catch(() => {});
    showHud();
  }
  function closeFs() {
    fs.video.pause();
    fs.el.classList.remove('active');
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
  }
  function showHud(text) {
    if (text !== undefined) $('lab-fs-info').textContent = text;
    const hud = $('lab-fs-hud');
    hud.classList.add('visible');
    clearTimeout(fs.hudTimer);
    fs.hudTimer = setTimeout(() => hud.classList.remove('visible'), 2500);
  }
  function loadFsVideo(video, variant = 'beacon') {
    return new Promise((resolve) => {
      const v = fs.video;
      v.dataset.videoId = video.video_id;
      v.dataset.variant = variant;
      const url = variant === 'reference' ? video.reference_url : video.url;
      if (v.src.endsWith(url)) { v.currentTime = 0; resolve(); return; }
      const done = () => { v.removeEventListener('loadeddata', done); resolve(); };
      v.addEventListener('loadeddata', done);
      v.src = url;
      v.load();
      setTimeout(done, 8000);
    });
  }
  function waitEnded(maxSeconds) {
    return new Promise((resolve) => {
      const v = fs.video;
      let timer = null;
      const finish = (reason) => { v.removeEventListener('ended', onEnd); clearInterval(poll); clearTimeout(timer); resolve(reason); };
      const onEnd = () => finish('ended');
      v.addEventListener('ended', onEnd);
      const poll = setInterval(() => { if (stopRequested) finish('stopped'); }, 200);
      timer = setTimeout(() => finish('timeout'), maxSeconds * 1000);
    });
  }

  // ----------------------------------------------------------------- trials
  function conditions() {
    return {
      distance_cm: parseFloat($('c-distance').value),
      angle_deg: parseFloat($('c-angle').value),
      flashlight_level: parseFloat($('c-flash').value),
      screen_diag_in: parseFloat($('c-screen-in').value),
      screen_brightness_pct: parseFloat($('c-brightness').value),
      display: $('c-display').value,
      phone: $('c-phone').value,
      ambient: $('c-ambient').value,
      notes: $('c-notes').value,
    };
  }

  // variant 'reference' = baseline pass: the same content without the beacon,
  // recorded with the same setup and subtracted from the beacon trials (A1)
  async function runOneTrial(video, extra = {}, variant = 'beacon') {
    const settle = Math.max(0, parseFloat($('k-settle').value) || 0);
    activeTrial = await api('/api/beacon/trials', { method: 'POST', body: { video_id: video.video_id, conditions: conditions(), ...extra, variant } });
    $('t-stop').disabled = false;
    $('mon-trial').textContent = activeTrial.trial_id;
    await loadFsVideo(video, variant);
    fs.video.pause();
    fs.video.currentTime = 0;
    const what = variant === 'reference' ? 'baseline pass (no beacon)' : `ID ${video.beacon_id}`;
    showHud(`Settling ${settle}s · ${what} · ${video.video_id}`);
    await sleep(settle * 1000);
    if (stopRequested) return finishTrial(true);
    showHud(`Playing · ${what}`);
    await fs.video.play().catch((e) => console.warn(e));
    const reason = await waitEnded((video.video.duration_s || 120) + 20);
    if (reason !== 'ended') return finishTrial(true);
    showHud('Capturing tail…');
    await sleep(2500);
    return finishTrial(false);
  }

  async function finishTrial(aborted) {
    if (!activeTrial) return null;
    const id = activeTrial.trial_id;
    activeTrial = null;
    $('t-stop').disabled = true;
    $('mon-trial').textContent = 'none';
    try {
      const res = await api(`/api/beacon/trials/${id}/stop`, { method: 'POST', body: { aborted } });
      const row = res.row;
      const measured = row.measured_id !== null && row.measured_id !== undefined
        ? ` · measured ${fmt(row.measured_id)} ${row.measured_correct ? '✓' : '✗'}` : '';
      const msg = aborted ? `Trial ${id} aborted` : row.variant === 'reference'
        ? `Baseline pass saved (${row.n_samples} samples) · used by the beacon trials of this content + setup`
        : `Trial saved · expected ${row.expected_id} · known-start ${fmt(row.known_id)} ${row.known_correct ? '✓' : '✗'} · LOCK ${fmt(row.lock_id)} ${row.lock_correct ? '✓' : '✗'} · live ${fmt(row.live_id)}${measured}`;
      $('t-status').textContent = msg;
      showHud(msg);
      return res;
    } catch (err) {
      $('t-status').textContent = `Stop failed: ${err.message}`;
      return null;
    }
  }

  async function runSingleTrial(variant = 'beacon') {
    if (!currentVideo) return alert('Load a video first (table on the left)');
    if (campaignRunning) return;
    if (variant === 'reference' && !currentVideo.reference_url) return alert('This video has no reference render (enable build_reference and render again)');
    stopRequested = false;
    openFs();
    try {
      await runOneTrial(currentVideo, {}, variant);
    } catch (err) {
      alert(`Trial error: ${err.message}`);
    }
    await sleep(1500);
    closeFs();
    loadResults();
  }

  // -------------------------------------------------------------- campaigns
  function sweepKeys() {
    return ['beacon_id', ...GROUPS.flatMap(([, keys]) => keys).filter((k) => schema[k])];
  }

  function renderSweepRows(rows) {
    const saved = rows || store.get('lab.sweeps', [{ key: 'amplitude_pct', values: '0.25,0.5,1,2' }]);
    $('k-sweeps').innerHTML = '';
    saved.forEach((r) => addSweepRow(r.key, r.values));
    updateGridInfo();
  }

  function addSweepRow(key = 'amplitude_pct', values = '') {
    if ($('k-sweeps').children.length >= 3) return;
    const div = document.createElement('div');
    div.className = 'lab-row sweep-row';
    div.innerHTML = `<select class="sw-key">${sweepKeys().map((k) => `<option ${k === key ? 'selected' : ''}>${k}</option>`).join('')}</select>
      <input type="text" class="sw-values grow" placeholder="comma separated values" value="${esc(values)}">
      <button type="button" class="btn-danger sw-del">✕</button>`;
    div.querySelector('.sw-del').addEventListener('click', () => { div.remove(); saveSweeps(); });
    div.querySelectorAll('select,input').forEach((el) => el.addEventListener('change', saveSweeps));
    $('k-sweeps').appendChild(div);
  }

  function parseValue(key, raw) {
    const spec = schema[key] || { type: key === 'beacon_id' ? 'int' : 'str' };
    const s = raw.trim();
    if (spec.type === 'int') return parseInt(s, 10);
    if (spec.type === 'float') return parseFloat(s);
    if (spec.type === 'bool') return ['1', 'true', 'yes', 'on'].includes(s.toLowerCase());
    if (spec.type === 'select' && typeof spec.options[0] === 'number') return Number(s);
    return s;
  }

  function getSweep() {
    const sweep = {};
    document.querySelectorAll('.sweep-row').forEach((row) => {
      const key = row.querySelector('.sw-key').value;
      const raw = row.querySelector('.sw-values').value;
      // 'freqs' values contain commas themselves: separate them with '|'
      const parts = key === 'freqs' ? raw.split('|') : raw.split(/[,;]/);
      const vals = parts.filter((p) => p.trim() !== '').map((p) => parseValue(key, p));
      if (vals.length) sweep[key] = vals;
    });
    return sweep;
  }

  function saveSweeps() {
    store.set('lab.sweeps', [...document.querySelectorAll('.sweep-row')].map((row) => ({
      key: row.querySelector('.sw-key').value, values: row.querySelector('.sw-values').value,
    })));
    updateGridInfo();
  }

  // Physical conditions: not rendered, the operator changes the setup between blocks
  const CONDITION_KEYS = ['distance_cm', 'angle_deg', 'flashlight_level', 'room_light', 'screen_brightness_pct', 'ambient_lux'];

  function renderCondSweepRows() {
    $('k-csweeps').innerHTML = '';
    store.get('lab.csweeps', []).forEach((r) => addCondSweepRow(r.key, r.values));
  }

  function addCondSweepRow(key = 'distance_cm', values = '') {
    if ($('k-csweeps').children.length >= 2) return;
    const div = document.createElement('div');
    div.className = 'lab-row csweep-row';
    div.innerHTML = `<select class="cs-key">${CONDITION_KEYS.map((k) => `<option ${k === key ? 'selected' : ''}>${k}</option>`).join('')}</select>
      <input type="text" class="cs-values grow" placeholder="comma separated values, in the order you want to play them" value="${esc(values)}">
      <button type="button" class="btn-danger cs-del">✕</button>`;
    div.querySelector('.cs-del').addEventListener('click', () => { div.remove(); saveCondSweeps(); });
    div.querySelectorAll('select,input').forEach((el) => el.addEventListener('change', saveCondSweeps));
    $('k-csweeps').appendChild(div);
  }

  function getCondSweep() {
    const sweep = {};
    document.querySelectorAll('.csweep-row').forEach((row) => {
      const vals = row.querySelector('.cs-values').value.split(/[,;]/).map((v) => v.trim()).filter(Boolean)
        .map((v) => (Number.isNaN(Number(v)) ? v : Number(v)));
      if (vals.length) sweep[row.querySelector('.cs-key').value] = vals;
    });
    return sweep;
  }

  function saveCondSweeps() {
    store.set('lab.csweeps', [...document.querySelectorAll('.csweep-row')].map((row) => ({
      key: row.querySelector('.cs-key').value, values: row.querySelector('.cs-values').value,
    })));
    updateGridInfo();
  }

  function updateGridInfo() {
    const sweep = getSweep();
    const n = Object.values(sweep).reduce((acc, v) => acc * v.length, 1);
    const setups = Object.values(getCondSweep()).reduce((acc, v) => acc * v.length, 1);
    const per = parseInt($('k-n').value, 10) || 1;
    const total = n * setups * per;
    $('k-grid-info').textContent = `${n} point(s) × ${setups} setup(s) × ${per} trial(s) = ${total} trials (${n} video renders)`;
  }

  // ------------------------------------------------- ready-made experiments
  // Gray background, FSK default at 1 %, fixed ID: only the physical setup changes.
  const EXP_BASE = { ...PRESETS.fsk_default, source: '__gray__', gray_level: 160, beacon_id: 228 };
  // E6 uses the fast 8-FSK config; E7 embeds the beacon in real footage (video-aware
  // decoding needs the reference luminance, so build_reference stays on).
  const FAST_BASE = { ...PRESETS.fsk_fast, source: '__gray__', gray_level: 160, beacon_id: 228 };
  const VIDEO_BASE = { ...PRESETS.fsk_default, amplitude_pct: 3, source: '__gray__', gray_level: 160, beacon_id: 228, build_reference: true };
  // fast 8-FSK on real footage (the source is set to a real clip at creation)
  const FAST_REAL = { ...FAST_BASE, amplitude_pct: 6, build_reference: true };
  const EXPERIMENTS = [
    { id: 'E0', name: 'E0 sanity check', desc: '1 trial at 2 cm. Must decode before anything else.',
      sweep: {}, csweep: { distance_cm: [2] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'off' }, n: 1 },
    { id: 'E1', name: 'E1 distance × amplitude', desc: '2 → 75 cm × amplitude 1, 3, 5, 10 % (1 trial each; SNR is continuous). Far points = TVs / monitors (lab-equivalent distance). LOCK stays capped at 5 %.',
      sweep: { amplitude_pct: [1, 3, 5, 10] }, csweep: { distance_cm: [2, 5, 10, 20, 35, 55, 75] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'off' }, n: 1 },
    { id: 'E2', name: 'E2 horizontal angle', desc: 'Phone turned 0 → 75° sideways (vertical axis through the sensor), at 30 cm, amplitude 3 %, then −45° as a symmetry check.',
      sweep: { amplitude_pct: [3] }, csweep: { angle_deg: [0, 15, 30, 45, 60, 75, -45] }, fixed: { distance_cm: 30, flashlight_level: 0, room_light: 'off', angle_axis: 'horizontal' }, n: 2 },
    { id: 'E3', name: 'E3 ambient light', desc: 'iPhone flashlight off → level 4, at 30 cm, 0°, amplitude 3 % (level 0 = E2 at 0°).',
      sweep: { amplitude_pct: [3] }, csweep: { flashlight_level: [0, 1, 2, 3, 4] }, fixed: { distance_cm: 30, angle_deg: 0, room_light: 'off' }, n: 2 },
    { id: 'E4', name: 'E4 tone frequencies (optional)', desc: '0.5–1.4 Hz vs 1.1–2.0 Hz tone set, at 5 cm: does 2 Hz lose margin?',
      sweep: { freqs: ['0.5,0.8,1.1,1.4', '1.1,1.4,1.7,2.0'] }, csweep: { distance_cm: [5] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'off' }, n: 2 },
    { id: 'E5', name: 'E5 ceiling LED lamp: FSK vs PN', desc: 'Lamp off / on (its PWM flicker aliases to ~1.43 + 0.49 Hz, on the FSK tones) × FSK vs PN/BPSK × 1, 3, 5 %, at 5 cm.',
      sweep: { scheme: ['fsk', 'pn'], amplitude_pct: [1, 3, 5] }, csweep: { room_light: ['off', 'on'] }, fixed: { distance_cm: 5, angle_deg: 0, flashlight_level: 0 }, n: 1 },
    { id: 'E6', name: 'E6 fast ID (8-FSK, 5 s slots)', base: FAST_BASE,
      desc: '8 tones (3 bits/slot) + 5 s slots: one 8-bit ID in ~28 s instead of 113 s. Error rates at 35, 55, 75 cm × amplitude 3, 5 % (10 trials/point). Compare success to E1 at the same distances.',
      sweep: { amplitude_pct: [3, 5] }, csweep: { distance_cm: [35, 55, 75] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'off' }, n: 10 },
    { id: 'E7', name: 'E7 real video: blind vs video-aware', base: VIDEO_BASE, dynamicSource: true, estSources: 3,
      desc: 'Beacon embedded in real footage at 3 %, 5 cm. Blind decoder (treats the scene as noise) vs video-aware decoder (subtracts the known luminance and syncs on it — no LOCK). Sweeps every real clip in experiments/videos/ (+ gray baseline).',
      sweep: {}, csweep: { distance_cm: [5] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'off' }, n: 2 },
    { id: 'E8', name: 'E8 real video: LOCK vs content-sync over distance', base: VIDEO_BASE, realSource: true,
      desc: 'Real footage swept in distance: blind LOCK (added tone preamble) vs video-aware content-sync (correlate the known luminance, no added signal). Shows the content sync still finds the frame where the LOCK fails. Amplitude 3/6/10 % (3 % is stealthy; higher = visible upper bound). Compares all 3 decoders (known / LOCK / content-aware) per trial.',
      sweep: { amplitude_pct: [3, 6, 10] }, csweep: { distance_cm: [5, 35, 55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient' }, n: 2 },
    // ---- batch of 2026-12 (docs/NEXT_STEPS.md): real footage only, best pipeline.
    // Every trial is decoded blind (known start + LOCK), video-aware (content sync,
    // tile footprint) and with the measured baseline, both from its own setup and
    // from the experiment's REFERENCE setup (cross-setup: does a baseline recorded
    // elsewhere still work?). Baseline passes are recorded by the runner itself.
    { id: 'E7b', name: 'E7b real video extended', base: VIDEO_BASE, dynamicSource: true, realOnly: true, estSources: 3,
      baselinePasses: 1,
      desc: 'B3. E7 with n = 10 per point, every real clip in experiments/videos/ (no gray), amplitude 3 % (as E7) and 6 %, 5 cm, steady ambient light. One baseline pass per clip.',
      sweep: { amplitude_pct: [3, 6] }, csweep: { distance_cm: [5] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient' }, n: 10 },
    { id: 'E9', name: 'E9 measured baseline across distances', base: VIDEO_BASE, realSource: true, baselinePasses: 1,
      // reference at 35 cm: the sensor sees most of the screen (5 cm only sees a patch,
      // a poor whole-frame model). Room always in its steady ambient light (no lamp-off
      // condition: the real setup is never dark, and that light does not flicker).
      baselineSetup: { distance_cm: 35 },
      desc: 'B4 + A1. Real clip at 3 %, 5/35/55 cm, steady ambient light, 5 trials/point. Baseline passes in the REFERENCE setup (35 cm) and in each tested setup: every trial is decoded with the theoretical model, its own setup baseline and the reference setup baseline (cross-setup). Does a baseline survive a change of distance?',
      sweep: { amplitude_pct: [3] }, csweep: { distance_cm: [5, 35, 55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient' }, n: 5 },
    { id: 'E10', name: 'E10 fast ID on real video × amplitude', base: FAST_REAL, realSource: true, baselinePasses: 1,
      baselineSetup: { distance_cm: 35 },
      desc: 'A6 + A3. Fast 8-FSK (28 s) on a real clip at 3/6/10 %, 35/55/75 cm, steady ambient light, 5 trials/point, baselines in each setup + reference setup 35 cm. Does a stronger beacon bring back the range E6 lost beyond 35 cm, on real footage?',
      sweep: { amplitude_pct: [3, 6, 10] }, csweep: { distance_cm: [35, 55, 75] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient' }, n: 5 },
    { id: 'E11', name: 'E11 fast ID on real video × repetitions', base: FAST_REAL, realSource: true, baselinePasses: 1,
      baselineSetup: { distance_cm: 55 },
      desc: 'A5 + A6. Fast 8-FSK on a real clip at 6 %, frame sent once vs 3 times (soft-combined), 55/75 cm, steady ambient light, 5 trials/point: time traded for range.',
      sweep: { repeats: [1, 3] }, csweep: { distance_cm: [55, 75] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient' }, n: 5 },
    // ---- batch of 2026-12-06 b (docs/BITRATE_LEVERS.md): every real clip in
    // experiments/videos/ (run experiments/code/fetch_clips.py first), steady ambient
    // light, 35-55 cm (~1-1.5x the 14" diagonal). Order matters: E15 ends with the
    // display's content-adaptive brightness OFF, the following campaigns keep it off.
    { id: 'E15', name: 'E15 display content-adaptive brightness on/off', base: VIDEO_BASE, realSource: true,
      baselinePasses: 1,
      desc: 'Lever L1. The model residual on real video is ~10x the sensor floor and mostly a per-scene gain error: does the laptop adapt its backlight to the content (Windows "content adaptive brightness" / Intel DPST / AMD Vari-Bright)? 4-FSK 20 s, 3 %, 35 cm, CABC on then off, 3 trials + 1 reference pass each. Compare the residual and the success rate.',
      sweep: {}, csweep: { cabc: ['on', 'off'] }, fixed: { distance_cm: 35, angle_deg: 0, flashlight_level: 0, room_light: 'ambient' }, n: 3 },
    { id: 'E12', name: 'E12 multi-clip: current best pipeline', base: VIDEO_BASE, dynamicSource: true, realOnly: true, estSources: 5,
      baselinePasses: 1, baselineSetup: { distance_cm: 35 },
      desc: 'Does E9 hold on other content? 4-FSK 20 s slots at 3 %, every real clip (bright / dark / fast-cut / static + BBB), 35 and 55 cm, 3 trials per point + 1 reference pass per clip and distance (noise floor per clip for capacity_analysis.py).',
      sweep: {}, csweep: { distance_cm: [35, 55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient', cabc: 'off' }, n: 3 },
    { id: 'E13', name: 'E13 tone placement: low vs high tones, 10 s slots', base: { ...VIDEO_BASE, amplitude_pct: 3, slot_s: 10, margin_s: 1 },
      dynamicSource: true, realOnly: true, estSources: 5,
      desc: 'Lever L3. The content residual is red (5-10x more power at 0.3-0.5 Hz than at 1-2.5 Hz): move the 4 tones up (1.1/1.5/1.9/2.3 Hz instead of 0.5/0.8/1.1/1.4) and halve the slot (63 s frame instead of 113 s). 3 % (simulation with the measured residual shape: high tones 11/12, low tones 2/12), every clip, 35 and 55 cm, 2 trials per point.',
      sweep: { freqs: ['0.5,0.8,1.1,1.4', '1.1,1.5,1.9,2.3'] }, csweep: { distance_cm: [35, 55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient', cabc: 'off' }, n: 2 },
    { id: 'E14', name: 'E14 coherent PN/BPSK vs FSK on real video', base: { ...VIDEO_BASE, amplitude_pct: 3, slot_s: 10, margin_s: 1, freqs: '1.1,1.5,1.9,2.3', chip_rate: 2.5, pn_length: 15 },
      dynamicSource: true, realOnly: true, estSources: 5,
      desc: 'Lever L4 (first step). Spread-spectrum BPSK (PN 15 chips at 2.5 Hz, 6 s/bit, coherent: the content sync gives the phase) vs the high-tone 4-FSK of E13, same amplitude 3 %, every clip, 55 cm (simulation: PN 12/12 in a 73 s frame), 3 trials per point.',
      sweep: { scheme: ['fsk', 'pn'] }, csweep: { distance_cm: [55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient', cabc: 'off' }, n: 3 },
    { id: 'E16', name: 'E16 fast 8-FSK × 3 repetitions on every clip', base: { ...FAST_REAL, repeats: 3 }, dynamicSource: true, realOnly: true, estSources: 5,
      desc: 'E11 on other content: fast 8-FSK 6 %, frame sent 3 times (85.5 s, soft-combined), every clip, 55 cm, 3 trials. Separates the repetition gain from the brighter BBB segment.',
      sweep: {}, csweep: { distance_cm: [55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient', cabc: 'off' }, n: 3 },
    // ---- batch of 2026-12-07 (docs/results/2026-12-06b.md): confirmation of the
    // content-adaptive beacon on every clip, n = 5, all 35 cm then all 55 cm.
    { id: 'E17', name: 'E17 PN + adaptive beacon, every clip', base: { ...VIDEO_BASE, ...PRESETS.pn_adaptive, build_reference: true },
      dynamicSource: true, realOnly: true, estSources: 5, batch: true,
      desc: 'Lever L6 + L4. PN/BPSK 15 chips @ 2.5 Hz (73 s), 3 % boosted up to 12 % on dark content (target linear luma 0.3), frame on the brightest stretch of each clip. Every clip, 35 and 55 cm, 5 trials per point. Simulation (calibrated on the 06/12 batch): dark clips 0/6 → 6/6.',
      sweep: {}, csweep: { distance_cm: [35, 55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient', cabc: 'off' }, n: 5 },
    { id: 'E18', name: 'E18 high-tone FSK 10 s + adaptive beacon, every clip', base: { ...VIDEO_BASE, ...PRESETS.fsk_hi10_adaptive, build_reference: true },
      dynamicSource: true, realOnly: true, estSources: 5, batch: true,
      desc: 'Lever L6 + L3. 4-FSK 1.1/1.5/1.9/2.3 Hz, 10 s slots (63 s), same adaptive beacon as E17. Every clip, 35 and 55 cm, 5 trials per point.',
      sweep: {}, csweep: { distance_cm: [35, 55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient', cabc: 'off' }, n: 5 },
    { id: 'E19', name: 'E19 control: PN without adaptive beacon', base: { ...VIDEO_BASE, ...PRESETS.pn_adaptive, ...ADAPTIVE_OFF, build_reference: true },
      dynamicSource: true, realOnly: true, estSources: 5, batch: true,
      desc: 'Control for E17: same PN frame at a fixed 3 %, starting at the beginning of the clip (no boost, no placement). Every clip, 35 and 55 cm, 3 trials per point.',
      sweep: {}, csweep: { distance_cm: [35, 55] }, fixed: { angle_deg: 0, flashlight_level: 0, room_light: 'ambient', cabc: 'off' }, n: 3 },
  ];
  const TRIAL_OVERHEAD_S = 8; // settle + tail + save

  // seconds of one frame for a given base config (FSK slots or PN bits)
  function frameSeconds(base) {
    const b = { ...EXP_BASE, ...(base || {}) };
    const lead = (b.lead_s || 0) + (b.preamble ? (b.lock_s || 0) + (b.gap_s || 0) : 0) + (b.tail_s || 0);
    let units;
    if (b.scheme === 'pn') {
      units = Math.ceil((b.id_bits || 8) / 1) + (b.checksum ? 2 : 0);
      return lead + units * ((b.pn_length || 15) / (b.chip_rate || 2));
    }
    const nf = String(b.freqs || '0.5,0.8,1.1,1.4').split(/[,|;]/).filter((s) => s.trim()).length;
    const bps = Math.max(1, Math.round(Math.log2(nf)));
    units = Math.ceil((b.id_bits || 8) / bps) + (b.checksum ? 1 : 0);
    return lead + units * (b.slot_s || 20);
  }

  function expMinutes(e) {
    const n = (o) => Object.values(o).reduce((acc, v) => acc * v.length, 1);
    const points = n(e.sweep) * (e.dynamicSource ? (e.estSources || 2) : 1);
    const reps = e.sweep.repeats ? e.sweep.repeats.reduce((a, b) => a + b, 0) / e.sweep.repeats.length
      : ((e.base || {}).repeats || 1);
    const frame = frameSeconds(e.base) * reps;
    // baseline passes: one set per content (= per source) and setup
    const sources = e.dynamicSource ? (e.estSources || 2) : 1;
    const passes = (e.baselinePasses || 0) * sources * n(e.csweep);
    return Math.round(((points * n(e.csweep) * e.n + passes) * (frame + TRIAL_OVERHEAD_S)) / 60);
  }

  function renderExperimentButtons() {
    $('k-presets').innerHTML = EXPERIMENTS.map((e) => `<button type="button" class="exp-preset" data-exp="${e.id}">
      <b>${esc(e.name)} · ≈ ${expMinutes(e)} min</b><span>${esc(e.desc)}</span></button>`).join('');
    $('k-presets').querySelectorAll('[data-exp]').forEach((b) => b.addEventListener('click', () => createExperiment(b.dataset.exp)));
  }

  // batch = true: no dialog; resumes an unfinished campaign of the same experiment,
  // returns the campaign id, or throws with the reason it cannot be created
  async function createExperiment(id, batch = false) {
    const e = EXPERIMENTS.find((x) => x.id === id);
    // an unfinished campaign of this experiment exists: resume it instead of starting over
    let existing = [];
    try { existing = (await api('/api/beacon/campaigns')).campaigns; } catch { /* none */ }
    const open = existing.filter((c) => c.name.startsWith(`${e.name} · `) && c.trials_done < c.trials_total)
      .sort((a, b) => b.trials_done - a.trials_done)[0];
    if (open && batch) return open.campaign_id;
    if (open && confirm(`"${open.name}" is unfinished (${open.trials_done}/${open.trials_total} trials).\n\nOK = resume it (then ▶ Run campaign)\nCancel = create a new campaign from zero`)) {
      selectedCampaign = open.campaign_id;
      await loadCampaigns();
      $('k-status').textContent = `${open.name} selected: ▶ Run campaign resumes at the first unfinished point`;
      return;
    }
    const sweep = { ...e.sweep };
    let base = e.base || EXP_BASE;
    // experiments that need real footage: find usable clips (long enough, not a
    // previous beacon output) in experiments/videos/
    if (e.dynamicSource || e.realSource) {
      let sources = [];
      try { sources = (await api('/api/beacon/sources')).sources; } catch { /* none */ }
      const frame = frameSeconds(base);
      const clips = sources.filter((s) => s.kind === 'file' && !s.name.startsWith('beacon_')
        && (!(s.duration > 0) || s.duration >= frame + 1)).map((s) => s.id);
      if (!clips.length) {
        if (batch) throw new Error(`no usable clip in experiments/videos/ (needs ≥ ${Math.round(frame)} s)`);
        alert('No usable source video found.\n\nDrop a real clip at least '
          + `${Math.round(frame)} s long into experiments/videos/, then click ${e.id} again.`);
        return;
      }
      // gray = flat-content control; realOnly experiments skip it
      if (e.dynamicSource) sweep.source = e.realOnly ? clips : ['__gray__', ...clips];
      else base = { ...base, source: clips[0] }; // realSource: one fixed clip, sweep conditions
    }
    if (!batch && !confirm(`Create "${e.name}" (≈ ${expMinutes(e)} min of playback)?\n\nBefore running: display auto-brightness off, brightness ${$('c-brightness').value} %, Display / Phone / Ambient / Screen diagonal filled in the Player & Trials tab.`)) return;
    try {
      const camp = await api('/api/beacon/campaigns', { method: 'POST', body: {
        name: `${e.name} · ${new Date().toLocaleString([], { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}`, description: e.desc,
        base_params: base, sweep, trials_per_point: e.n, conditions: conditions(),
        condition_sweep: e.csweep, fixed_conditions: e.fixed, baseline_passes: e.baselinePasses || 0,
        baseline_setup: e.baselineSetup || {},
      } });
      if (batch) return camp.campaign_id;
      selectedCampaign = camp.campaign_id;
      await loadCampaigns();
      pollJobs();
      $('k-status').textContent = `${e.name} created: wait for "ready", then ▶ Run campaign`;
    } catch (err) {
      if (batch) throw err;
      alert(`Campaign error: ${err.message}`);
    }
    return null;
  }

  // ------------------------------------------------------------------ batch
  // Create every checked experiment at once (renders queued), then run them back
  // to back in one fullscreen session: the operator only answers setup prompts.
  function renderBatch() {
    const saved = store.get('lab.batch.sel.v3', null);
    $('k-batch-list').innerHTML = EXPERIMENTS.filter((e) => e.batch).map((e) => `<label class="batch-item">
      <input type="checkbox" data-batch="${e.id}" ${!saved || saved.includes(e.id) ? 'checked' : ''}> ${esc(e.name)} · ≈ ${expMinutes(e)} min</label>`).join('');
    const update = () => {
      const sel = [...document.querySelectorAll('[data-batch]:checked')].map((c) => c.dataset.batch);
      store.set('lab.batch.sel.v3', sel);
      const total = EXPERIMENTS.filter((e) => sel.includes(e.id)).reduce((a, e) => a + expMinutes(e), 0);
      $('k-batch-info').textContent = `${sel.length} experiments · ≈ ${Math.round(total / 6) / 10} h of playback`;
    };
    document.querySelectorAll('[data-batch]').forEach((c) => c.addEventListener('change', update));
    update();
  }

  async function createBatch() {
    const sel = store.get('lab.batch.sel.v3', []);
    if (!sel.length) return alert('Select at least one experiment');
    if (!confirm(`Create ${sel.length} campaigns and queue their renders?\n\nUnfinished campaigns of the same experiments are resumed, not duplicated.`)) return;
    const ids = [];
    const skipped = [];
    for (const id of sel) {
      $('k-batch-info').textContent = `Creating ${id}…`;
      try {
        const cid = await createExperiment(id, true);
        if (cid) ids.push(cid);
      } catch (err) { skipped.push(`${id}: ${err.message}`); }
    }
    store.set('lab.batch.ids', ids);
    await loadCampaigns();
    pollJobs();
    $('k-batch-info').textContent = `${ids.length} campaigns ready to run (renders in progress)${skipped.length ? ` · skipped ${skipped.join(' · ')}` : ''}`;
    $('k-batch-run').disabled = !ids.length;
  }

  async function runBatch() {
    const ids = store.get('lab.batch.ids', []);
    if (!ids.length || campaignRunning) return;
    campaignRunning = true;
    stopRequested = false;
    $('k-run').disabled = true;
    $('k-batch-run').disabled = true;
    $('k-stop').disabled = false;
    openFs();
    try {
      // play every campaign at the first distance, then every campaign at the next
      // one, ...: the phone is moved once per distance, not once per campaign
      const camps = [];
      for (const id of ids) {
        try { camps.push(await api(`/api/beacon/campaigns/${id}`)); } catch { camps.push({ campaign_id: id }); }
      }
      const dists = new Set();
      camps.forEach((c) => {
        const fx = (c.fixed_conditions || {}).distance_cm;
        if (fx !== undefined) dists.add(Number(fx));
        ((c.condition_sweep || {}).distance_cm || []).forEach((d) => dists.add(Number(d)));
      });
      const phases = [...[...dists].sort((a, b) => a - b).map((d) => ({ distance_cm: d })), null];
      const state = {};
      for (const only of phases) {
        for (let i = 0; i < ids.length && !stopRequested; i++) {
          selectedCampaign = ids[i];
          const tag = only ? ` · ${only.distance_cm} cm` : '';
          $('k-batch-info').textContent = `Batch ${i + 1}/${ids.length}${tag}`;
          await campaignLoop(ids[i], `batch ${i + 1}/${ids.length}${tag} · `, only, state);
        }
        if (stopRequested) break;
      }
      if (!stopRequested) { $('k-batch-info').textContent = 'Batch complete'; showHud('Batch complete'); }
    } catch (err) {
      alert(`Batch error: ${err.message}`);
    } finally {
      if (activeTrial) await finishTrial(true);
      campaignRunning = false;
      $('k-stop').disabled = true;
      $('k-batch-run').disabled = false;
      closeFs();
      showCampaign(selectedCampaign);
      loadResults();
    }
  }

  // Positioning instructions shown in the fullscreen prompt
  function rEq(diagIn) { // radius of the disk with the same area as a 16:9 screen (cm)
    const d = diagIn * 2.54;
    return Math.sqrt(((d * 16) / Math.hypot(16, 9)) * ((d * 9) / Math.hypot(16, 9)) / Math.PI);
  }
  const REAL_SCREENS = [['27" monitor', 27], ['55" TV', 55], ['65" TV', 65]];
  function distanceEquivalent(cm, diagIn) {
    if (!(cm > 0) || !(diagIn > 0)) return '';
    const rLab = rEq(diagIn);
    const keep = (R) => cm * (R / rLab); // same d / R -> same fraction of the screen light
    const parts = REAL_SCREENS.map(([name, inch]) => {
      const d = keep(rEq(inch));
      return `${name} at ${d >= 100 ? `${(d / 100).toFixed(1)} m` : `${Math.round(d)} cm`}`;
    });
    const frac = (rLab ** 2) / (rLab ** 2 + cm ** 2);
    return `≈ same geometry as ${parts.join(' · ')} (model: ${Math.round(frac * 100)} % of the light at contact)`;
  }
  function setupLine(key, v, diagIn) {
    if (key === 'distance_cm') {
      const eq = distanceEquivalent(Number(v), diagIn);
      return `Distance <b>${esc(v)} cm</b>: from the light sensor (next to the front camera) to the screen surface, sensor on the tape cross.${eq ? `<br><span class="equiv">${esc(eq)}</span>` : ''}`;
    }
    if (key === 'angle_deg') {
      return Number(v) === 0 ? 'Angle <b>0°</b>: phone upright, parallel to the screen, facing it.'
        : `Angle <b>${esc(v)}°</b>: turn the upright phone ${esc(Math.abs(Number(v)))}° sideways${Number(v) < 0 ? ' <b>to the OTHER side</b> (symmetry check)' : ''} (protractor on the table), pivoting around the sensor so it stays in front of the tape cross.`;
    }
    if (key === 'flashlight_level') {
      return Number(v) === 0 ? 'iPhone flashlight <b>OFF</b>.'
        : `iPhone flashlight <b>ON, level ${esc(v)}/4</b> (Control Center), aimed at the light sensor from the front-side (~45°), out of the screen's light path. Do not move the iPhone.`;
    }
    if (key === 'room_light') {
      if (v === 'ambient') return 'Room in its usual <b>steady ambient light</b> (small light on, no flicker).';
      return v === 'on' ? 'Ceiling lamp <b>ON</b>.' : 'Ceiling lamp <b>OFF</b> (its LED flicker lands on the beacon tones).';
    }
    if (key === 'screen_brightness_pct') return `Screen brightness <b>${esc(v)} %</b>.`;
    if (key === 'cabc') {
      return v === 'on' ? 'Display <b>content-adaptive brightness ON</b> (Windows default): Settings → System → Display → Brightness → "Change brightness based on content" = Always.'
        : 'Display <b>content-adaptive brightness OFF</b>: Settings → System → Display → Brightness → "Change brightness based on content" = Off (and Intel Graphics Command Center → Display → Power → "Display Power Savings" off, if present).';
    }
    return `${esc(key)} = <b>${esc(v)}</b>`;
  }

  // Fullscreen prompt between physical setups; resolves true to continue, false if stopped
  let promptLux = null;
  const promptHist = [];
  function askSetup(values, info = {}) {
    const box = $('lab-fs-prompt');
    const changed = new Set(info.changed || Object.keys(values));
    const diagIn = Number(values.screen_diag_in) || parseFloat($('c-screen-in').value) || 0;
    $('lab-fs-prompt-title').textContent = info.title || 'Change the setup';
    $('lab-fs-prompt-body').innerHTML = [...changed].filter((k) => k in values).map((k) => `${esc(k)} = ${esc(values[k])}`).join(' · ') || 'Check the setup';
    const keys = ['distance_cm', 'angle_deg', 'flashlight_level', 'room_light', 'cabc'].filter((k) => k in values);
    $('lab-fs-prompt-steps').innerHTML = keys.map((k) => `<li class="${changed.has(k) ? 'changed' : ''}">${setupLine(k, values[k], diagIn)}</li>`).join('')
      + '<li>Keep your hands and body out of the screen light, then wait until the lux below is stable.</li>';
    promptHist.length = 0;
    box.classList.add('visible');
    return new Promise((resolve) => {
      const done = (ok) => {
        box.classList.remove('visible');
        document.removeEventListener('keydown', onKey, true);
        $('lab-fs-prompt-go').removeEventListener('click', onGo);
        clearInterval(poll);
        resolve(ok);
      };
      // distance changed: the light on the sensor must change too. If the lux is
      // still where it was when the prompt opened, the phone was probably not moved:
      // the first Continue only warns, a second one forces it.
      const moveKeys = ['distance_cm', 'angle_deg'].filter((k) => changed.has(k) && info.prevValues
        && k in info.prevValues && String(info.prevValues[k]) !== String(values[k]));
      const luxAtOpen = promptLux;
      let warned = false;
      const go = $('lab-fs-prompt-go');
      const goLabel = go.textContent;
      const tryGo = () => {
        const now = promptLux;
        const same = moveKeys.length && luxAtOpen && now !== null && Math.abs(now - luxAtOpen) / luxAtOpen < 0.08;
        if (same && !warned) {
          warned = true;
          $('lab-fs-prompt-body').innerHTML = `<b style="color:var(--danger)">The light did not change (${luxAtOpen.toFixed(0)} → ${now.toFixed(0)} lux): did you really move the phone to ${moveKeys.map((k) => `${esc(k)} = ${esc(values[k])}`).join(', ')}?</b><br>Move it, or press Continue again to keep going anyway.`;
          go.textContent = 'Continue anyway';
          return;
        }
        go.textContent = goLabel;
        done(true);
      };
      const onKey = (e) => {
        if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); tryGo(); }
      };
      const onGo = () => tryGo();
      document.addEventListener('keydown', onKey, true);
      $('lab-fs-prompt-go').addEventListener('click', onGo);
      const poll = setInterval(() => {
        $('lab-fs-prompt-lux').textContent = promptLux === null ? '--' : promptLux.toFixed(1);
        if (promptLux !== null) promptHist.push(promptLux);
        if (promptHist.length > 15) promptHist.shift(); // last ~3 s
        const st = $('lab-fs-prompt-stable');
        if (promptHist.length >= 10) {
          const span = Math.max(...promptHist) - Math.min(...promptHist);
          const stable = span <= Math.max(2, 0.02 * Math.max(...promptHist));
          st.textContent = stable ? '· stable' : `· moving (±${(span / 2).toFixed(1)})`;
          st.className = stable ? 'ok' : 'wait';
        } else { st.textContent = ''; st.className = ''; }
        if (stopRequested) done(false);
      }, 200);
    });
  }

  async function createCampaign() {
    const idsMode = $('k-ids').value;
    const body = {
      name: $('k-name').value,
      base_params: { ...getParams(), beacon_id: getBeaconId() },
      sweep: getSweep(),
      trials_per_point: parseInt($('k-n').value, 10) || 1,
      random_ids: idsMode === 'random',
      beacon_ids: idsMode === 'list' ? $('k-idlist').value.split(/[,; ]+/).filter(Boolean).map(Number) : null,
      conditions: conditions(),
      condition_sweep: getCondSweep(),
      baseline_passes: parseInt($('k-baseline').value, 10) || 0,
    };
    try {
      const camp = await api('/api/beacon/campaigns', { method: 'POST', body });
      selectedCampaign = camp.campaign_id;
      await loadCampaigns();
      pollJobs();
    } catch (err) {
      alert(`Campaign error: ${err.message}`);
    }
  }

  async function loadCampaigns() {
    let list = [];
    try { list = (await api('/api/beacon/campaigns')).campaigns; } catch { /* empty */ }
    $('k-table').innerHTML = `<thead><tr><th>name</th><th>sweep</th><th>videos</th><th>trials</th><th></th></tr></thead><tbody>${
      list.map((c) => `<tr class="${c.campaign_id === selectedCampaign ? 'selected' : ''}">
        <td>${esc(c.name)}</td><td>${esc(Object.entries({ ...c.sweep, ...(c.condition_sweep || {}) }).map(([k, v]) => `${k}=[${v.join(', ')}]`).join(' × ') || '—')}</td>
        <td>${c.videos_ready}/${c.n_points}</td><td>${c.trials_done}/${c.trials_total}</td>
        <td class="actions"><button type="button" data-open="${c.campaign_id}">Open</button><button type="button" data-res="${c.campaign_id}">Plot</button><button type="button" class="btn-danger" data-delc="${c.campaign_id}">🗑</button></td></tr>`).join('')
      || '<tr><td colspan="5" class="muted">No campaign yet. Pick a ready-made experiment or create one.</td></tr>'}</tbody>`;
    $('k-table').querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => { selectedCampaign = b.dataset.open; loadCampaigns(); }));
    $('k-table').querySelectorAll('[data-res]').forEach((b) => b.addEventListener('click', () => {
      $('r-campaign').value = b.dataset.res;
      document.querySelector('[data-lab-tab="results"]').click();
    }));
    $('k-table').querySelectorAll('[data-delc]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Delete this campaign? (trials and videos are kept)')) return;
      await api(`/api/beacon/campaigns/${b.dataset.delc}`, { method: 'DELETE' });
      if (selectedCampaign === b.dataset.delc) selectedCampaign = null;
      loadCampaigns();
    }));
    const sel = $('r-campaign');
    const keep = sel.value;
    sel.innerHTML = '<option value="">all trials</option>' + list.map((c) => `<option value="${c.campaign_id}">${esc(c.name)}</option>`).join('');
    sel.value = [...sel.options].some((o) => o.value === keep) ? keep : '';
    if (selectedCampaign) showCampaign(selectedCampaign);
    else { $('k-points').innerHTML = ''; $('k-run').disabled = true; }
  }

  async function showCampaign(id) {
    let camp;
    try { camp = await api(`/api/beacon/campaigns/${id}`); } catch { return; }
    const fixedTxt = Object.entries(camp.fixed_conditions || {}).map(([k, v]) => `${k}=${v}`).join(', ');
    $('k-detail-title').textContent = `Points — ${camp.name} (${camp.trials_done}/${camp.trials_total} trials)${fixedTxt ? ` · fixed: ${fixedTxt}` : ''}`;
    const keys = [...Object.keys(camp.sweep), ...Object.keys(camp.condition_sweep || {})];
    $('k-points').innerHTML = `<thead><tr>${keys.map((k) => `<th>${esc(k)}</th>`).join('')}<th>ID</th><th>dur</th><th>render</th><th>trials</th></tr></thead><tbody>${
      camp.points.map((p) => `<tr><td>${keys.map((k) => esc(p.values[k])).join('</td><td>')}</td><td>${p.beacon_id}</td><td>${fmt(p.duration_s, 0)}s</td>
        <td>${p.ready ? '<span class="ok">ready</span>' : p.job ? `${esc(p.job.status)} ${(p.job.progress * 100).toFixed(0)}%${p.job.error ? ` <span class="ko">${esc(p.job.error)}</span>` : ''}` : '—'}</td>
        <td>${p.trials_done}/${camp.trials_per_point}</td></tr>`).join('')}</tbody>`;
    $('k-run').disabled = campaignRunning || camp.videos_ready === 0;
    const remaining = camp.points.reduce((acc, p) => acc + Math.max(0, camp.trials_per_point - p.trials_done) * (p.duration_s + 8), 0);
    $('k-status').textContent = campaignRunning ? $('k-status').textContent : `≈ ${Math.round(remaining / 60)} min of playback remaining`;
  }

  // Play one campaign to the end (or until Stop). The fullscreen player must be open.
  // canonical setup string (key order independent): no prompt when nothing changed
  const setupKey = (o) => JSON.stringify(Object.keys(o).sort().map((k) => [k, String(o[k])]));

  // only: restrict to setups matching these conditions (batch phases, e.g. one distance).
  // state: shared across campaigns of a batch, so an unchanged setup is not asked again.
  async function campaignLoop(campaignId, prefix = '', only = null, state = {}) {
    let lastSetup = state.lastSetup || null;
    let lastValues = state.lastValues || null;
    let camp = null;
    try { camp = await api(`/api/beacon/campaigns/${campaignId}`); } catch { /* keep going */ }
    const fixed = (camp && camp.fixed_conditions) || {};
    const nSetups = camp ? new Set(camp.points.map((pt) => pt.setup ?? 0)).size : 1;
    while (!stopRequested) {
      const next = await api(`/api/beacon/campaigns/${campaignId}/next${only ? `?only=${encodeURIComponent(JSON.stringify(only))}` : ''}`);
      if (next.done) {
        const msg = only ? `${prefix}done at ${Object.entries(only).map(([k, v]) => `${k}=${v}`).join(' ')}` : `${prefix}Campaign complete`;
        $('k-status').textContent = msg; showHud(msg); break;
      }
      if (!next.point) { showHud(`${prefix}Waiting for renders…`); $('k-status').textContent = 'Waiting for renders…'; await sleep(3000); continue; }
      const p = next.point;
      const label = Object.entries(p.values).map(([k, v]) => `${k}=${v}`).join(' ');
      const baseline = next.baseline_needed > 0;
      $('k-status').textContent = baseline
        ? `${prefix}Baseline pass (no beacon) for point #${p.index} (${label}), ${next.baseline_needed} left`
        : `${prefix}Running point #${p.index} (${label}), trial ${p.trials_done + 1}`;
      // a baseline pass may be asked in the campaign's REFERENCE setup (cross-setup test)
      const setup = baseline && next.baseline_conditions ? next.baseline_conditions : { ...fixed, ...(p.conditions || {}) };
      if (Object.keys(setup).length && setupKey(setup) !== lastSetup) {
        // show the video's first frame so the phone can be positioned on the real screen
        await loadFsVideo(next.video, 'beacon');
        fs.video.pause();
        const changed = lastValues ? Object.keys(setup).filter((k) => String(setup[k]) !== String(lastValues[k])) : Object.keys(setup);
        const moved = lastValues && 'distance_cm' in setup && String(setup.distance_cm) !== String(lastValues.distance_cm);
        const title = `${moved ? `⚠ MOVE THE PHONE: ${lastValues.distance_cm} → ${setup.distance_cm} cm · ` : ''}${prefix}${camp ? camp.name : 'Campaign'} · ${baseline ? 'baseline pass (no beacon)' : `setup ${(p.setup ?? 0) + 1}/${nSetups}`}`;
        if (!(await askSetup({ ...conditions(), ...setup }, { changed, title, prevValues: lastValues }))) { stopRequested = true; break; }
        lastSetup = setupKey(setup);
        lastValues = setup;
        state.lastSetup = lastSetup;
        state.lastValues = lastValues;
      }
      if (baseline) {
        // measured baseline: reference pass of this content + setup (not a campaign trial)
        await runOneTrial(next.video, { campaign_id: campaignId, conditions: { ...conditions(), ...setup } }, 'reference');
        await sleep(1500);
        continue;
      }
      await runOneTrial(next.video, {
        campaign_id: campaignId, point: p.values, point_index: p.index,
        conditions: { ...conditions(), ...setup },
      });
      showCampaign(campaignId);
      await sleep(1500);
    }
  }

  async function runCampaign() {
    if (!selectedCampaign || campaignRunning) return;
    campaignRunning = true;
    stopRequested = false;
    $('k-run').disabled = true;
    $('k-stop').disabled = false;
    openFs();
    try {
      await campaignLoop(selectedCampaign);
    } catch (err) {
      alert(`Campaign error: ${err.message}`);
    } finally {
      if (activeTrial) await finishTrial(true);
      campaignRunning = false;
      $('k-stop').disabled = true;
      closeFs();
      showCampaign(selectedCampaign);
      loadResults();
    }
  }

  // ---------------------------------------------------------------- results
  async function loadResults() {
    const params = new URLSearchParams();
    const x = $('r-x').value || store.get('lab.rx', 'amplitude_pct');
    params.set('x', x);
    const series = $('r-series').value || store.get('lab.rseries', '');
    if (series) params.set('series', series);
    if ($('r-campaign').value) params.set('campaign_id', $('r-campaign').value);
    if ($('r-input').value) params.set('input_source', $('r-input').value);
    let agg;
    try { agg = await api(`/api/beacon/results?${params}`); } catch (err) { console.warn(err); return; }
    const cols = agg.columns.length ? agg.columns : ['amplitude_pct'];
    const fill = (sel, value, withNone) => {
      sel.innerHTML = (withNone ? '<option value="">none</option>' : '') + cols.map((c) => `<option ${c === value ? 'selected' : ''}>${esc(c)}</option>`).join('');
      if (!cols.includes(value) && !withNone) sel.innerHTML += `<option selected>${esc(value)}</option>`;
    };
    fill($('r-x'), x, false);
    fill($('r-series'), series, true);
    drawResults(agg);
    renderAggTable(agg);
    loadTrialsTable();
  }

  const PALETTE = ['#ffb224', '#52a9ff', '#3dd68c', '#ff6369', '#b18cff', '#f76ac0', '#e8e8e8', '#2ec8c8'];
  function drawResults(agg) {
    const metric = $('r-metric').value;
    const bySeries = {};
    agg.points.forEach((p) => { (bySeries[p.series ?? 'all'] ||= []).push(p); });
    const numericX = agg.points.every((p) => typeof p.x === 'number');
    const labels = numericX ? undefined : [...new Set(agg.points.map((p) => String(p.x)))];
    const datasets = Object.entries(bySeries).map(([s, pts], i) => ({
      label: agg.series ? `${agg.series}=${s}` : metric,
      data: pts.filter((p) => p[metric] !== null && p[metric] !== undefined).map((p) => ({ x: numericX ? p.x : String(p.x), y: p[metric], n: p.n, sd: p[`${metric}_std`] })),
      borderColor: PALETTE[i % PALETTE.length], backgroundColor: PALETTE[i % PALETTE.length],
      pointRadius: 4, borderWidth: 2, tension: 0,
    }));
    const isRate = /success|rate|detect/.test(metric);
    const cfg = {
      type: 'line',
      data: { labels, datasets },
      options: {
        animation: false, responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: '#bdbdbd', boxWidth: 10, boxHeight: 10 } },
          tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${fmt(ctx.raw.y, 3)} (n=${ctx.raw.n}${ctx.raw.sd ? `, sd ${fmt(ctx.raw.sd, 3)}` : ''})` } },
        },
        scales: {
          x: { type: numericX ? 'linear' : 'category', title: { display: true, text: agg.x, color: '#8f8f8f' }, ticks: { color: '#8f8f8f' }, grid: { display: false }, border: { display: false } },
          y: { min: isRate ? 0 : undefined, max: isRate ? 1 : undefined, title: { display: true, text: metric, color: '#8f8f8f' }, ticks: { color: '#8f8f8f' }, grid: { color: 'rgba(255,255,255,0.06)' } },
        },
      },
    };
    if (resultsChart) resultsChart.destroy();
    resultsChart = new Chart($('r-chart').getContext('2d'), cfg);
  }

  function renderAggTable(agg) {
    const keys = ['n', 'known_success', 'lock_success', 'live_success', 'informed_success', 'measured_success', 'lock_detect',
      'informed_residual_pct', 'measured_residual_pct', 'known_unit_error_rate', 'known_min_ratio', 'lock_min_ratio', 'snr_db', 'signal_lux', 'lux_mean', 'lux_per_pct', 'noise_lux', 'latency_s', 'realized_amplitude_pct', 'content_interference'];
    $('r-agg').innerHTML = `<thead><tr>${agg.series ? `<th>${esc(agg.series)}</th>` : ''}<th>${esc(agg.x)}</th>${keys.map((k) => `<th>${k.replace(/_/g, ' ')}</th>`).join('')}</tr></thead><tbody>${
      agg.points.map((p) => `<tr>${agg.series ? `<td>${esc(p.series)}</td>` : ''}<td>${esc(p.x)}</td>${keys.map((k) => `<td>${fmt(p[k], 3)}</td>`).join('')}</tr>`).join('')
      || `<tr><td colspan="${keys.length + 2}" class="muted">No completed trial yet.</td></tr>`}</tbody>`;
  }

  async function loadTrialsTable() {
    let rows = [];
    try { rows = (await api('/api/beacon/trials')).trials; } catch { /* empty */ }
    const camp = $('r-campaign').value;
    if (camp) rows = rows.filter((r) => r.campaign_id === camp);
    $('r-trials').innerHTML = `<thead><tr><th>time</th><th>status</th><th>input</th><th>video</th><th>amp %</th><th>exp</th>
      <th>known</th><th>LOCK</th><th>live</th><th title="content-compensated (informed) decoding">informed</th><th title="measured baseline subtracted (A1); 📏 = baseline pass">measured</th><th>margin</th><th>lux/%</th><th>noise</th><th>latency</th><th></th></tr></thead><tbody>${
      rows.slice(0, 300).map((r) => `<tr>
        <td>${r.created ? new Date(r.created * 1000).toLocaleString() : '--'}</td><td>${esc(r.status)}</td><td>${esc(r.input_source)}</td>
        <td><code title="${esc(r.video_id)}">${esc((r.video_id || '').slice(0, 22))}</code></td><td>${fmt(r.amplitude_pct, 2)}</td><td>${fmt(r.expected_id)}</td>
        <td>${fmt(r.known_id)} ${tick(r.known_correct)}</td><td>${fmt(r.lock_id)} ${tick(r.lock_correct)}</td><td>${fmt(r.live_id)} ${tick(r.live_correct)}</td><td title="${esc(r.informed_model || '')} · residual ${fmt(r.informed_residual_pct, 2)} %">${fmt(r.informed_id)} ${tick(r.informed_correct)}</td>
        <td title="${r.variant === 'reference' ? 'baseline pass (video without beacon)' : `${fmt(r.baseline_passes)} pass(es) · residual ${fmt(r.measured_residual_pct, 2)} %`}">${r.variant === 'reference' ? '📏' : `${fmt(r.measured_id)} ${tick(r.measured_correct)}`}</td>
        <td>${fmt(r.known_min_ratio, 2)}</td><td>${fmt(r.lux_per_pct, 3)}</td><td>${fmt(r.noise_lux, 3)}</td><td>${fmt(r.latency_s, 3)}</td>
        <td class="actions"><button type="button" data-detail="${esc(r.trial_id)}">ⓘ</button><a href="/api/beacon/trials/${encodeURIComponent(r.trial_id)}/samples.csv">CSV</a>
          <button type="button" data-rean="${esc(r.trial_id)}" title="Re-run offline analysis">↻</button><button type="button" class="btn-danger" data-delt="${esc(r.trial_id)}">🗑</button></td></tr>`).join('')
      || '<tr><td colspan="16" class="muted">No trial yet. Run one from Player &amp; trials or a campaign.</td></tr>'}</tbody>`;
    const t = $('r-trials');
    t.querySelectorAll('[data-detail]').forEach((b) => b.addEventListener('click', async () => {
      const rec = await api(`/api/beacon/trials/${encodeURIComponent(b.dataset.detail)}`);
      $('a-out').textContent = JSON.stringify({ outcome: rec.analysis && rec.analysis.outcome, calibration: rec.analysis && rec.analysis.calibration, analysis: rec.analysis, live: rec.live, conditions: rec.conditions }, null, 1);
      $('a-out').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }));
    t.querySelectorAll('[data-rean]').forEach((b) => b.addEventListener('click', async () => {
      await api(`/api/beacon/trials/${encodeURIComponent(b.dataset.rean)}/reanalyze`, { method: 'POST' });
      loadResults();
    }));
    t.querySelectorAll('[data-delt]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Delete this trial and its samples?')) return;
      await api(`/api/beacon/trials/${encodeURIComponent(b.dataset.delt)}`, { method: 'DELETE' });
      loadResults();
    }));
  }

  async function analyzeFile() {
    const file = $('a-file').files[0];
    if (!file) return alert('Choose a CSV file');
    const csv = await file.text();
    const target = $('a-video').value;
    const body = { csv, beacon_id: parseInt($('a-id').value, 10), start: $('a-start').value };
    if (target === '__legacy__') body.config = { ...PRESETS.fsk_legacy, amplitude_pct: 0.5 };
    else if (target === '__build__') body.config = getParams();
    else body.video_id = target;
    try {
      const res = await api('/api/beacon/analyze', { method: 'POST', body });
      $('a-out').textContent = JSON.stringify({ outcome: res.outcome, calibration: res.calibration, informed: res.informed, known_start: res.known_start, lock: res.lock }, null, 1);
    } catch (err) {
      $('a-out').textContent = `Error: ${err.message}`;
    }
  }

  // --------------------------------------------------------- live monitor
  function renderMonitor(info) {
    const st = info && info.state;
    if (!st || !st.active || info.id !== 'beacon') {
      $('mon-state').textContent = info && info.id !== 'none' ? `${info.id.toUpperCase()} (not a beacon)` : 'IDLE';
      $('mon-state').className = 'mon-state';
      return;
    }
    const stateEl = $('mon-state');
    stateEl.textContent = st.state;
    stateEl.className = `mon-state s-${st.state.toLowerCase()}`;
    let sub = `${st.scheme.toUpperCase()} · ${st.summary.n_units} units · frame ${st.summary.frame_s}s`;
    if (st.state === 'LOCKING' && st.lock_score) sub = `Searching LOCK · ${fmt(st.lock_score.amp, 2)} lux · SNR ${fmt(st.lock_score.snr, 1)} · ratio ${fmt(st.lock_score.ratio, 1)}`;
    if (st.state === 'DECODING') sub = `Unit ${st.unit_index + 1}/${st.n_units} · frame #${st.frame_index + 1}`;
    if (st.rejected_locks) sub += ` · ${st.rejected_locks} rejected lock(s)`;
    $('mon-sub').textContent = sub;
    $('mon-progress').style.width = `${Math.max(0, Math.min(1, st.progress || 0)) * 100}%`;

    // live bars
    const live = st.live;
    const expectedUnit = st.expected_units ? st.expected_units[st.unit_index] : null;
    if (live && live.scores) {
      if (st.scheme === 'fsk') {
        const max = Math.max(...live.scores, 1e-6);
        $('mon-bars').innerHTML = live.scores.map((s, i) => `<div class="bar-row ${i === expectedUnit ? 'expected' : ''}">
          <span>${st.freqs[i]} Hz</span><div class="bar"><div style="width:${(s / max) * 100}%"></div></div><span>${fmt(s, 2)}</span></div>`).join('')
          + `<div class="muted small">noise floor ${fmt(live.noise, 3)} lux · ${live.n} pts · ${fmt(live.elapsed, 0)}/${fmt(live.length, 0)} s</div>`;
      } else {
        const c = live.scores[0];
        $('mon-bars').innerHTML = `<div class="bar-row ${expectedUnit !== null && (c > 0) === (expectedUnit === 1) ? 'expected' : ''}"><span>coef</span>
          <div class="bar signed"><div style="width:${Math.min(50, Math.abs(c / (live.noise || 1)) * 5)}%;${c < 0 ? 'right:50%' : 'left:50%'}"></div></div><span>${fmt(c, 3)}</span></div>
          <div class="muted small">SNR ${fmt(Math.abs(c) / (live.noise || 1), 1)} · expected bit ${expectedUnit ?? '?'}</div>`;
      }
    } else if (st.state !== 'DECODING') {
      $('mon-bars').innerHTML = '<div class="muted small">—</div>';
    }

    // decoded units
    const units = st.units || [];
    $('mon-units').innerHTML = Array.from({ length: st.n_units }, (_, k) => {
      const u = units[k];
      if (!u) return `<span class="chip pending">${k === st.unit_index && st.state === 'DECODING' ? '…' : '·'}</span>`;
      const cls = u.correct === true ? 'good' : u.correct === false ? 'bad' : '';
      return `<span class="chip ${cls}" title="ratio ${fmt(u.ratio, 2)} · snr ${fmt(u.snr, 1)}">${u.value}<small>${fmt(u.ratio, 1)}</small></span>`;
    }).join('');
    const best = st.combined || st.last_frame;
    if (best) {
      $('mon-result').innerHTML = `ID <b>${best.beacon_id}</b> ${tick(best.correct)} · checksum ${tick(best.checksum_ok)} · margin ${fmt(best.min_ratio, 2)}${st.combined ? ` · combined over ${st.combined.n_frames} frames` : ''}`;
    } else {
      $('mon-result').textContent = st.expected_id !== null ? `Expected ID ${st.expected_id}` : 'ID: --';
    }
    const cal = st.calibration || {};
    $('mon-luxpct').textContent = fmt(cal.lux_per_pct, 3);
    $('mon-noise').textContent = fmt(cal.gap_noise_lux, 3);
    $('mon-locksnr').textContent = fmt(cal.lock_snr, 1);
  }

  let lastMonitor = 0;
  function onSse(ev) {
    const msg = ev.detail;
    if (!msg || !msg.type) return;
    if (msg.type === 'decoder_state') {
      const now = performance.now();
      if (now - lastMonitor > 150) { lastMonitor = now; renderMonitor(msg.data); }
    } else if (msg.type === 'point' && msg.data) {
      promptLux = typeof msg.data.lux === 'number' ? msg.data.lux : promptLux;
    } else if (msg.type === 'beacon_trial') {
      if (msg.data && msg.data.status && msg.data.status !== 'armed' && msg.data.status !== 'running') loadResults();
    }
  }

  // ------------------------------------------------------------------ init
  function bind() {
    $('b-random-id').addEventListener('click', () => {
      const bits = getParams().id_bits || 8;
      $('b-id').value = Math.floor(Math.random() * (2 ** bits));
      onFormChange();
    });
    $('b-id').addEventListener('change', onFormChange);
    $('b-preset').addEventListener('change', (e) => { applyPreset(e.target.value); e.target.value = ''; });
    $('b-render').addEventListener('click', () => render(false));
    $('b-render-force').addEventListener('click', () => render(true));

    $('p-variant').addEventListener('change', (e) => setPlayerVariant(e.target.value));
    $('p-ab').addEventListener('click', toggleAB);
    $('p-play').addEventListener('click', playInline);
    $('p-fs').addEventListener('click', async () => {
      if (!currentVideo) return alert('Load a video first');
      stopRequested = false;
      openFs();
      await loadFsVideo(currentVideo, $('p-variant').value === 'reference' && currentVideo.reference_url ? 'reference' : 'beacon');
      fs.video.play().catch(() => {});
    });
    $('t-run').addEventListener('click', () => runSingleTrial('beacon'));
    $('t-baseline').addEventListener('click', () => runSingleTrial('reference'));
    $('t-stop').addEventListener('click', () => { stopRequested = true; });

    $('k-add-sweep').addEventListener('click', () => { addSweepRow('amplitude_pct', ''); saveSweeps(); });
    $('k-add-csweep').addEventListener('click', () => { addCondSweepRow('distance_cm', ''); saveCondSweeps(); });
    renderExperimentButtons();
    renderBatch();
    $('k-batch-create').addEventListener('click', createBatch);
    $('k-batch-run').addEventListener('click', runBatch);
    $('k-batch-run').disabled = !store.get('lab.batch.ids', []).length;
    renderCondSweepRows();
    $('k-n').addEventListener('change', updateGridInfo);
    $('k-ids').addEventListener('change', (e) => { $('k-idlist-wrap').style.display = e.target.value === 'list' ? '' : 'none'; });
    $('k-create').addEventListener('click', createCampaign);
    $('k-run').addEventListener('click', runCampaign);
    $('k-stop').addEventListener('click', () => { stopRequested = true; });

    ['r-x', 'r-series', 'r-campaign', 'r-input'].forEach((id) => $(id).addEventListener('change', () => {
      store.set('lab.rx', $('r-x').value);
      store.set('lab.rseries', $('r-series').value);
      loadResults();
    }));
    $('r-metric').addEventListener('change', loadResults);
    $('r-refresh').addEventListener('click', loadResults);
    $('r-export').addEventListener('click', () => {
      const c = $('r-campaign').value;
      window.location.href = `/api/beacon/results.csv${c ? `?campaign_id=${encodeURIComponent(c)}` : ''}`;
    });
    $('a-run').addEventListener('click', analyzeFile);

    fs.el = $('lab-fs');
    fs.video = $('lab-fs-video');
    $('lab-fs-close').addEventListener('click', () => { stopRequested = true; closeFs(); });
    fs.el.addEventListener('mousemove', () => showHud());
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && fs.el.classList.contains('active')) { stopRequested = true; closeFs(); }
    });
    document.addEventListener('fullscreenchange', () => {
      if (!document.fullscreenElement && fs.el.classList.contains('active') && (campaignRunning || activeTrial)) {
        stopRequested = true;
        closeFs();
      }
    });
    bindReporting($('p-video'));
    bindReporting(fs.video);
    $('p-video-ref').dataset.report = 'off';
    window.addEventListener('als-sse', onSse);
  }

  // Shared with the image transmitter (beacon preview uses the Build parameters)
  // Update some Build parameters from elsewhere (e.g. the transmitter amplitude)
  function setParams(values) {
    Object.entries(values).forEach(([k, v]) => {
      const el = document.getElementById(`bp-${k}`);
      if (!el) return;
      if (el.dataset.type === 'bool') el.checked = !!v;
      else el.value = v;
    });
    onFormChange();
  }

  window.BeaconLab = { getParams, getBeaconId, setParams };

  window.addEventListener('load', async () => {
    bind();
    try {
      await loadSchema();
    } catch (err) {
      $('b-summary').textContent = `Beacon Lab unavailable: ${err.message}`;
      return;
    }
    setupTabs();
    pollJobs();
    loadVideos();
    loadCampaigns();
    try {
      const st = await api('/api/receivers/status');
      renderMonitor(st.decoder);
    } catch { /* ignore */ }
  });
})();
