/**
 * Chart.js Controller for real-time illuminance streaming.
 */
class ALSChartManager {
  constructor(canvasId) {
    this.canvas = document.getElementById(canvasId);
    this.ctx = this.canvas ? this.canvas.getContext('2d') : null;
    this.chart = null;
    this.windowSeconds = 30; // default 30s rolling window (0 = all)
    this.dataMode = 'processed'; // 'processed' (preprocessed normalized time-series) or 'raw'
    this.preprocessorId = 'standard_scaler';
    this.preprocessorLabel = 'Z-Score Normalized (σ)';
    this._initChart();
  }

  _buildGradient(rgbaTop) {
    if (!this.ctx) return rgbaTop;
    const gradient = this.ctx.createLinearGradient(0, 0, 0, 350);
    gradient.addColorStop(0, rgbaTop);
    gradient.addColorStop(1, 'rgba(0, 0, 0, 0.0)');
    return gradient;
  }

  _applyAppearance() {
    if (!this.chart) return;
    const ds = this.chart.data.datasets[0];
    const yScale = this.chart.options.scales.y;

    if (this.dataMode === 'raw' || this.preprocessorId === 'passthrough') {
      ds.label = 'Raw Illuminance (lux)';
      ds.borderColor = '#e8e8e8';
      ds.pointHoverBackgroundColor = '#e8e8e8';
      ds.backgroundColor = this._buildGradient('rgba(232, 232, 232, 0.10)');
      yScale.beginAtZero = true;
      yScale.min = undefined;
      yScale.max = undefined;
      yScale.suggestedMin = 0;
      yScale.suggestedMax = undefined;
      yScale.title.text = 'Raw Illuminance (lux)';
      yScale.title.color = '#8f8f8f';
    } else if (this.preprocessorId === 'minmax_scaler') {
      ds.label = 'Min-Max Normalized [0, 1]';
      ds.borderColor = '#3dd68c';
      ds.pointHoverBackgroundColor = '#3dd68c';
      ds.backgroundColor = this._buildGradient('rgba(61, 214, 140, 0.12)');
      yScale.beginAtZero = true;
      yScale.min = 0;
      yScale.max = 1.05;
      yScale.suggestedMin = 0;
      yScale.suggestedMax = 1;
      yScale.title.text = 'Preprocessed: Min-Max [0.0 – 1.0]';
      yScale.title.color = '#8f8f8f';
    } else if (this.preprocessorId === 'standard_scaler') {
      ds.label = 'Z-Score Normalized (σ)';
      ds.borderColor = '#ffb224';
      ds.pointHoverBackgroundColor = '#ffb224';
      ds.backgroundColor = this._buildGradient('rgba(255, 178, 36, 0.14)');
      yScale.beginAtZero = false;
      yScale.min = undefined;
      yScale.max = undefined;
      yScale.suggestedMin = -2.0;
      yScale.suggestedMax = 2.0;
      yScale.title.text = 'Preprocessed: Z-Score (σ)';
      yScale.title.color = '#8f8f8f';
    } else {
      ds.label = `Preprocessed (${this.preprocessorLabel})`;
      ds.borderColor = '#b18cff';
      ds.pointHoverBackgroundColor = '#b18cff';
      ds.backgroundColor = this._buildGradient('rgba(177, 140, 255, 0.12)');
      yScale.beginAtZero = false;
      yScale.min = undefined;
      yScale.max = undefined;
      yScale.suggestedMin = undefined;
      yScale.suggestedMax = undefined;
      yScale.title.text = `Preprocessed: ${this.preprocessorLabel}`;
      yScale.title.color = '#8f8f8f';
    }
  }

  setDataMode(mode) {
    this.dataMode = mode === 'raw' ? 'raw' : 'processed';
    this._applyAppearance();
    if (this.chart) {
      this.chart.update('none');
    }
  }

  setPreprocessor(prepId, prepLabel = '') {
    this.preprocessorId = prepId || 'standard_scaler';
    this.preprocessorLabel = prepLabel || this.preprocessorId;
    this._applyAppearance();
    if (this.chart) {
      this.chart.update('none');
    }
  }

  _initChart() {
    if (!this.canvas || !this.ctx || typeof Chart === 'undefined') {
      console.warn('Chart.js or canvas not ready.');
      return;
    }

    const gradient = this._buildGradient('rgba(255, 178, 36, 0.14)');
    const isProc = this.dataMode === 'processed';

    this.chart = new Chart(this.canvas, {
      type: 'line',
      data: {
        labels: [],
        datasets: [{
          label: isProc ? 'Z-Score Normalized (σ)' : 'Raw Illuminance (lux)',
          data: [],
          borderColor: '#ffb224',
          borderWidth: 1.5,
          backgroundColor: gradient,
          fill: true,
          tension: 0.2,
          pointRadius: 0,
          pointHoverRadius: 5,
          pointHoverBackgroundColor: '#ffb224',
          pointHoverBorderColor: '#0a0a0a',
          pointHoverBorderWidth: 2
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: {
          mode: 'index',
          intersect: false
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: '#161616',
            titleColor: '#8f8f8f',
            bodyColor: '#ededed',
            borderColor: '#2a2a2a',
            borderWidth: 1,
            padding: 10,
            displayColors: false,
            callbacks: {
              label: (ctx) => (this.dataMode === 'raw' || this.preprocessorId === 'passthrough')
                ? `Raw: ${ctx.parsed.y.toFixed(2)} lux`
                : `${this.chart.data.datasets[0].label}: ${ctx.parsed.y >= 0 ? '+' : ''}${ctx.parsed.y.toFixed(3)}`
            }
          }
        },
        scales: {
          x: {
            grid: { display: false },
            border: { display: false },
            ticks: {
              color: '#6b6b6b',
              font: { family: 'ui-monospace, monospace', size: 11 },
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: 5
            }
          },
          y: {
            title: {
              display: false,
              text: 'Preprocessed: Z-Score (σ)',
              color: '#8f8f8f',
              font: { family: 'ui-monospace, monospace', size: 11 }
            },
            border: { display: false },
            grid: {
              color: (ctx) => (ctx.tick && ctx.tick.value === 0 && this.dataMode === 'processed')
                ? 'rgba(255, 255, 255, 0.16)'
                : 'rgba(255, 255, 255, 0.04)'
            },
            ticks: {
              color: '#6b6b6b',
              font: { family: 'ui-monospace, monospace', size: 11 },
              maxTicksLimit: 6, padding: 8
            },
            beginAtZero: !isProc,
            suggestedMin: -2.0,
            suggestedMax: 2.0
          }
        }
      }
    });
    this._applyAppearance();
  }

  setWindow(seconds) {
    this.windowSeconds = seconds;
  }

  render(points) {
    if (!this.chart) return [];

    if (!points || points.length === 0) {
      this.chart.data.labels = [];
      this.chart.data.datasets[0].data = [];
      this.chart.update('none');
      return [];
    }

    const latestTs = points[points.length - 1].ts;
    let visiblePoints = points;

    if (this.windowSeconds > 0) {
      const cutoff = latestTs - this.windowSeconds;
      visiblePoints = points.filter(p => p.ts >= cutoff);
    }

    this.chart.data.labels = visiblePoints.map(p => {
      const d = new Date(p.ts * 1000);
      return d.toLocaleTimeString('en-US', { hour12: false }) + '.' + Math.floor(d.getMilliseconds() / 100);
    });

    const valKey = this.dataMode === 'processed' ? 'processed' : 'lux';
    this.chart.data.datasets[0].data = visiblePoints.map(p => (p[valKey] !== undefined ? p[valKey] : p.lux));
    this.chart.update('none');

    return visiblePoints;
  }

  clear() {
    if (!this.chart) return;
    this.chart.data.labels = [];
    this.chart.data.datasets[0].data = [];
    this.chart.update('none');
  }
}

window.ALSChartManager = ALSChartManager;

