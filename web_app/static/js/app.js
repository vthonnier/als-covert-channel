/**
 * ALS Dashboard Application Controller
 */

(() => {
  // Application State
  let chartManager = null;
  let allPoints = [];
  let isPaused = false;
  let eventSource = null;
  let sessionStartTime = null;

  // Rate estimation state
  let lastSampleTime = null;
  let intervalHistory = [];

  // Categorize illuminance into qualitative lighting conditions
  function getLuxCategory(lux) {
    if (lux < 1) return { text: "Pitch Black", bg: "rgba(100, 116, 139, 0.2)", color: "#cbd5e1" };
    if (lux < 20) return { text: "Very Dim / Night", bg: "rgba(99, 102, 241, 0.2)", color: "#a5b4fc" };
    if (lux < 100) return { text: "Dim Indoor / Hallway", bg: "rgba(56, 189, 248, 0.2)", color: "#7dd3fc" };
    if (lux < 500) return { text: "Office / Workspace", bg: "rgba(16, 185, 129, 0.2)", color: "#6ee7b7" };
    if (lux < 1500) return { text: "Bright Studio / Lab", bg: "rgba(245, 158, 11, 0.2)", color: "#fcd34d" };
    if (lux < 10000) return { text: "Daylight / Overcast", bg: "rgba(249, 115, 22, 0.2)", color: "#fdba74" };
    return { text: "Direct Sunlight", bg: "rgba(239, 68, 68, 0.2)", color: "#fca5a5" };
  }

  // Device connection alert banner controller
  function showDeviceAlert(show, message = "") {
    let alertBox = document.getElementById('device-alert-banner');
    if (!alertBox) {
      alertBox = document.createElement('div');
      alertBox.id = 'device-alert-banner';
      alertBox.className = 'device-alert-banner';
      const container = document.querySelector('.dashboard-container');
      if (container) {
        container.insertBefore(alertBox, container.querySelector('.metrics-grid'));
      }
    }
    if (show) {
      alertBox.innerHTML = `
        <div class="alert-content">
          <span>⚠️ <strong>Hardware notice:</strong> ${message || "No Android device detected on ADB."}</span>
          <button id="btn-quick-mock" class="btn-mock-switch">Switch to Simulated (Mock)</button>
        </div>
      `;
      alertBox.style.display = 'block';
      const btnMock = document.getElementById('btn-quick-mock');
      if (btnMock) {
        btnMock.addEventListener('click', () => {
          const sourceSelect = document.getElementById('source-select');
          if (sourceSelect) sourceSelect.value = 'mock';
          fetch('/api/control', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'set_source', source: 'mock' })
          });
          showDeviceAlert(false);
        });
      }
    } else {
      alertBox.style.display = 'none';
    }
  }

  // Update Top Status Pill
  function updateStatus(text, level = "info") {
    const statusText = document.getElementById('status-text');
    const statusDot = document.getElementById('status-dot');
    const statusPill = document.getElementById('status-pill');
    const tblStatus = document.getElementById('tbl-status');

    if (statusText) statusText.textContent = text;
    if (tblStatus) tblStatus.textContent = text;

    if (level === "success") {
      statusDot.style.backgroundColor = "var(--success)";
      statusDot.style.boxShadow = "0 0 8px var(--success)";
      statusPill.style.color = "var(--success)";
      statusPill.style.borderColor = "rgba(16, 185, 129, 0.3)";
      showDeviceAlert(false);
    } else if (level === "warning") {
      statusDot.style.backgroundColor = "var(--warning)";
      statusDot.style.boxShadow = "0 0 8px var(--warning)";
      statusPill.style.color = "var(--warning)";
      statusPill.style.borderColor = "rgba(245, 158, 11, 0.3)";
      if (text.includes("No Android") || text.includes("offline") || text.includes("unauthorized") || text.includes("error")) {
        showDeviceAlert(true, text);
      }
    } else {
      statusDot.style.backgroundColor = "var(--danger)";
      statusDot.style.boxShadow = "0 0 8px var(--danger)";
      statusPill.style.color = "var(--danger)";
      statusPill.style.borderColor = "rgba(239, 68, 68, 0.3)";
      if (text.includes("No Android") || text.includes("Device connection error") || text.includes("offline")) {
        showDeviceAlert(true, text);
      }
    }
  }

  // Refresh Hero card displays based on active dataMode
  function refreshHeroMetric(sample = null) {
    const isProc = chartManager && chartManager.dataMode === 'processed';
    const mainTitle = document.getElementById('metric-main-title');
    const valCurrent = document.getElementById('val-current');
    const valUnit = document.getElementById('val-unit');
    const procBadge = document.getElementById('processed-val-badge');

    if (isProc) {
      if (mainTitle) mainTitle.textContent = "Preprocessed Signal";
      if (valUnit) valUnit.textContent = "norm";
      if (sample && sample.lux !== undefined) {
        const pVal = sample.processed !== undefined ? sample.processed : sample.lux;
        if (valCurrent) {
          const sign = pVal > 0 ? '+' : '';
          valCurrent.textContent = `${sign}${pVal.toFixed(3)}`;
        }
        if (procBadge) {
          procBadge.textContent = `Raw Input: ${sample.lux.toFixed(1)} lux (μ=${sample.mean || 0}, σ=${sample.std || 0})`;
        }
      } else {
        if (valCurrent) valCurrent.textContent = "--";
        if (procBadge) procBadge.textContent = "Raw Input: -- lux";
      }
    } else {
      if (mainTitle) mainTitle.textContent = "Current Illuminance";
      if (valUnit) valUnit.textContent = "lux";
      if (sample && sample.lux !== undefined) {
        if (valCurrent) valCurrent.textContent = sample.lux.toFixed(1);
        if (procBadge && sample.processed !== undefined) {
          const sign = sample.processed > 0 ? '+' : '';
          procBadge.textContent = `Preprocessed: ${sign}${sample.processed.toFixed(2)} (μ=${sample.mean || 0}, σ=${sample.std || 0})`;
        }
      } else {
        if (valCurrent) valCurrent.textContent = "--";
        if (procBadge) procBadge.textContent = "Preprocessed: --";
      }
    }
  }

  // Calculate and Render Window Metrics
  function updateMetrics(visiblePoints) {
    const count = visiblePoints.length;
    const isProc = chartManager && chartManager.dataMode === 'processed';
    const valKey = isProc ? 'processed' : 'lux';
    const unitLabel = isProc ? 'norm' : 'lux';

    if (count === 0) {
      document.getElementById('val-mean').textContent = '--';
      document.getElementById('val-std').textContent = '--';
      document.getElementById('val-min').textContent = '--';
      document.getElementById('val-max').textContent = '--';
      document.getElementById('val-count').textContent = '0';
      document.getElementById('sub-span').textContent = `Range: -- ${unitLabel}`;
      document.getElementById('sub-std').textContent = '± 0.0%';
      return;
    }

    let sum = 0;
    let min = Infinity;
    let max = -Infinity;

    for (let i = 0; i < count; i++) {
      const v = visiblePoints[i][valKey] !== undefined ? visiblePoints[i][valKey] : visiblePoints[i].lux;
      sum += v;
      if (v < min) min = v;
      if (v > max) max = v;
    }

    const mean = sum / count;

    // Sample variance & standard deviation
    let sumSqDiff = 0;
    for (let i = 0; i < count; i++) {
      const v = visiblePoints[i][valKey] !== undefined ? visiblePoints[i][valKey] : visiblePoints[i].lux;
      const diff = v - mean;
      sumSqDiff += diff * diff;
    }
    const variance = count > 1 ? sumSqDiff / (count - 1) : 0;
    const std = Math.sqrt(variance);
    const cv = Math.abs(mean) > 1e-4 ? ((std / Math.abs(mean)) * 100).toFixed(1) : '0.0';

    const fmt = (n) => (isProc ? (n >= 0 ? `+${n.toFixed(2)}` : n.toFixed(2)) : n.toFixed(1));

    document.getElementById('val-mean').textContent = fmt(mean);
    document.getElementById('val-std').textContent = std.toFixed(2);
    document.getElementById('val-min').textContent = fmt(min);
    document.getElementById('val-max').textContent = fmt(max);
    document.getElementById('sub-span').textContent = `Range: ${(max - min).toFixed(2)} ${unitLabel}`;
    document.getElementById('sub-std').textContent = `± ${cv}% rel. noise`;
    document.getElementById('val-count').textContent = allPoints.length.toLocaleString();
  }

  // Handle incoming sample
  function onNewSample(sample) {
    if (!sessionStartTime) sessionStartTime = sample.ts;

    // Calculate dynamic sampling frequency
    if (lastSampleTime) {
      const dt = sample.ts - lastSampleTime;
      if (dt > 0) {
        intervalHistory.push(dt);
        if (intervalHistory.length > 15) intervalHistory.shift();
        const avgDt = intervalHistory.reduce((a, b) => a + b, 0) / intervalHistory.length;
        const hz = (1.0 / avgDt).toFixed(1);
        document.getElementById('rate-badge').textContent = `${hz} Hz`;
        document.getElementById('tbl-hz').textContent = `${hz} Hz (~${Math.round(avgDt * 1000)} ms)`;
      }
    }
    lastSampleTime = sample.ts;

    allPoints.push(sample);
    if (allPoints.length > 3000) allPoints.shift();

    // Update Hero card
    refreshHeroMetric(sample);

    const cat = getLuxCategory(sample.lux);
    const catBadge = document.getElementById('lux-category');
    catBadge.textContent = cat.text;
    catBadge.style.background = cat.bg;
    catBadge.style.color = cat.color;

    // Prepend to Live Stream FIFO list
    const isProc = chartManager && chartManager.dataMode === 'processed';
    const logList = document.getElementById('log-list');
    const timeStr = new Date(sample.ts * 1000).toLocaleTimeString('en-US', { hour12: false }) +
                    '.' + String(Math.floor((sample.ts % 1) * 1000)).padStart(3, '0');
    const li = document.createElement('li');
    li.className = 'log-entry';
    const dispVal = isProc
      ? `${(sample.processed ?? 0) >= 0 ? '+' : ''}${(sample.processed ?? 0).toFixed(2)} norm`
      : `${sample.lux.toFixed(1)} lx`;
    li.innerHTML = `<span>${timeStr}</span><span style="color: var(--accent); font-weight: bold;">${dispVal}</span>`;
    logList.insertBefore(li, logList.firstChild);
    while (logList.children.length > 20) {
      logList.removeChild(logList.lastChild);
    }

    // Update Uptime
    const elapsedSec = Math.floor(sample.ts - sessionStartTime);
    const mm = String(Math.floor(elapsedSec / 60)).padStart(2, '0');
    const ss = String(elapsedSec % 60).padStart(2, '0');
    document.getElementById('sub-uptime').textContent = `Uptime: ${mm}:${ss}`;

    // Render updated visible chart points
    const visible = chartManager.render(allPoints);
    updateMetrics(visible);
  }

  // Clear UI and Time-Series
  function clearDashboard() {
    allPoints = [];
    sessionStartTime = null;
    lastSampleTime = null;
    intervalHistory = [];

    document.getElementById('val-current').textContent = '--';
    document.getElementById('rate-badge').textContent = '-- Hz';
    document.getElementById('tbl-hz').textContent = '-- Hz';
    document.getElementById('sub-uptime').textContent = 'Uptime: 00:00';

    const catBadge = document.getElementById('lux-category');
    catBadge.textContent = 'Waiting for data...';
    catBadge.style.background = 'rgba(100, 116, 139, 0.2)';
    catBadge.style.color = '#cbd5e1';

    document.getElementById('log-list').innerHTML =
      '<li class="log-entry"><span>Buffer cleared. Waiting for events...</span><span>--</span></li>';

    chartManager.clear();
    updateMetrics([]);
    refreshHeroMetric(null);
  }

  // Establish SSE Stream Connection
  function initEventSource() {
    if (eventSource) {
      eventSource.close();
    }

    updateStatus("Connecting", "warning");
    eventSource = new EventSource('/api/stream');

    eventSource.onopen = () => {
      updateStatus("Streaming", "success");
    };

    eventSource.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);

        if (msg.type === "init") {
          if (msg.sensor_name) {
            document.getElementById('sensor-name').textContent = msg.sensor_name;
            document.getElementById('tbl-sensor').textContent = msg.sensor_name;
          }
          if (msg.source) {
            document.getElementById('source-select').value = msg.source;
            document.getElementById('tbl-source').textContent =
              msg.source === 'mock' ? 'Mock Simulation' : 'Android SensorManager';
          }
          if (msg.preprocessor) {
            const prepSel = document.getElementById('preprocessor-select');
            if (prepSel) prepSel.value = msg.preprocessor;
            const tblPrep = document.getElementById('tbl-preprocessor');
            if (tblPrep) tblPrep.textContent = msg.preprocessor;
          }
          if (msg.decoder) {
            const tblDec = document.getElementById('tbl-decoder');
            if (tblDec) tblDec.textContent = msg.decoder;
          }
          if (msg.history && msg.history.length > 0) {
            allPoints = msg.history;
            const visible = chartManager.render(allPoints);
            updateMetrics(visible);
            refreshHeroMetric(allPoints[allPoints.length - 1]);
          }
          const level = (msg.status && (msg.status.includes("error") || msg.status.includes("No Android") || msg.status.includes("offline")))
            ? "warning"
            : (msg.status && msg.status.includes("Streaming") ? "success" : "info");
          updateStatus(msg.status || "Streaming", level);
        } else if (msg.type === "status" && msg.data) {
          updateStatus(msg.data.status, msg.data.level);
          if (msg.data.sensor_name) {
            document.getElementById('sensor-name').textContent = msg.data.sensor_name;
            document.getElementById('tbl-sensor').textContent = msg.data.sensor_name;
          }
        } else if (msg.type === "point") {
          if (!isPaused) {
            onNewSample(msg.data);
          }
        } else if (msg.type === "cleared") {
          clearDashboard();
        }
      } catch (err) {
        console.error("SSE parse exception:", err);
      }
    };

    eventSource.onerror = () => {
      updateStatus("Disconnected (Retrying...)", "danger");
    };
  }

  // Event Listeners Setup
  function setupUIBindings() {
    // Window navigation buttons
    document.querySelectorAll('.time-window-nav button').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.time-window-nav button').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const secs = parseInt(btn.dataset.window, 10);
        chartManager.setWindow(secs);
        document.getElementById('tbl-window').textContent = secs === 0 ? "All samples" : `${secs} seconds`;
        const visible = chartManager.render(allPoints);
        updateMetrics(visible);
      });
    });

    // Pause / Resume Toggle
    const btnPause = document.getElementById('btn-pause');
    btnPause.addEventListener('click', () => {
      isPaused = !isPaused;
      if (isPaused) {
        document.getElementById('pause-icon').textContent = '▶';
        document.getElementById('pause-text').textContent = 'Resume';
        btnPause.classList.add('active');
        updateStatus("Paused", "warning");
      } else {
        document.getElementById('pause-icon').textContent = '⏸';
        document.getElementById('pause-text').textContent = 'Pause';
        btnPause.classList.remove('active');
        updateStatus("Streaming", "success");
      }
    });

    // Clear Button
    const btnClear = document.getElementById('btn-clear');
    btnClear.addEventListener('click', () => {
      fetch('/api/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'clear' })
      });
      clearDashboard();
    });

    // Source Selector
    const sourceSelect = document.getElementById('source-select');
    sourceSelect.addEventListener('change', () => {
      const src = sourceSelect.value;
      fetch('/api/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'set_source', source: src })
      });
      document.getElementById('sensor-name').textContent =
        src === 'mock' ? 'Simulated ALS (Mock)' : 'Detecting Android sensor...';
      document.getElementById('tbl-source').textContent =
        src === 'mock' ? 'Mock Simulation' : 'Android SensorManager';
    });

    // Signal View Navigation (Raw Lux vs Preprocessed Signal)
    const btnViewRaw = document.getElementById('btn-view-raw');
    const btnViewProc = document.getElementById('btn-view-processed');

    if (btnViewRaw && btnViewProc) {
      btnViewRaw.addEventListener('click', () => {
        btnViewRaw.classList.add('active');
        btnViewProc.classList.remove('active');
        chartManager.setDataMode('raw');
        const visible = chartManager.render(allPoints);
        updateMetrics(visible);
        const lastSample = allPoints.length > 0 ? allPoints[allPoints.length - 1] : null;
        refreshHeroMetric(lastSample);
      });

      btnViewProc.addEventListener('click', () => {
        btnViewProc.classList.add('active');
        btnViewRaw.classList.remove('active');
        chartManager.setDataMode('processed');
        const visible = chartManager.render(allPoints);
        updateMetrics(visible);
        const lastSample = allPoints.length > 0 ? allPoints[allPoints.length - 1] : null;
        refreshHeroMetric(lastSample);
      });
    }

    // Preprocessor Selector
    const prepSelect = document.getElementById('preprocessor-select');
    if (prepSelect) {
      prepSelect.addEventListener('change', () => {
        const prepId = prepSelect.value;
        fetch('/api/receivers/preprocessor', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: prepId }),
        });
        const tblPrep = document.getElementById('tbl-preprocessor');
        if (tblPrep) {
          tblPrep.textContent = prepSelect.options[prepSelect.selectedIndex].text;
        }
      });
    }

    // Export CSV
    const btnExport = document.getElementById('btn-export');
    btnExport.addEventListener('click', () => {
      window.location.href = '/api/export';
    });
  }

  // App initialization
  window.addEventListener('load', () => {
    chartManager = new ALSChartManager('luxChart');
    setupUIBindings();
    initEventSource();
  });
})();

