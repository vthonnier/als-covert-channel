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
      ds.borderColor = '#f59e0b';
      ds.pointHoverBackgroundColor = '#f59e0b';
      ds.backgroundColor = this._buildGradient('rgba(245, 158, 11, 0.30)');
      yScale.beginAtZero = true;
      yScale.min = undefined;
      yScale.max = undefined;
      yScale.suggestedMin = 0;
      yScale.suggestedMax = undefined;
      yScale.title.text = 'Raw Illuminance (lux)';
      yScale.title.color = '#fbbf24';
    } else if (this.preprocessorId === 'minmax_scaler') {
      ds.label = 'Min-Max Normalized [0, 1]';
      ds.borderColor = '#10b981';
      ds.pointHoverBackgroundColor = '#10b981';
      ds.backgroundColor = this._buildGradient('rgba(16, 185, 129, 0.30)');
      yScale.beginAtZero = true;
      yScale.min = 0;
      yScale.max = 1.05;
      yScale.suggestedMin = 0;
      yScale.suggestedMax = 1;
      yScale.title.text = 'Preprocessed: Min-Max [0.0 – 1.0]';
      yScale.title.color = '#34d399';
    } else if (this.preprocessorId === 'standard_scaler') {
      ds.label = 'Z-Score Normalized (σ)';
      ds.borderColor = '#38bdf8';
      ds.pointHoverBackgroundColor = '#38bdf8';
      ds.backgroundColor = this._buildGradient('rgba(56, 189, 248, 0.35)');
      yScale.beginAtZero = false;
      yScale.min = undefined;
      yScale.max = undefined;
      yScale.suggestedMin = -2.0;
      yScale.suggestedMax = 2.0;
      yScale.title.text = 'Preprocessed: Z-Score (σ)';
      yScale.title.color = '#38bdf8';
    } else {
      ds.label = `Preprocessed (${this.preprocessorLabel})`;
      ds.borderColor = '#a78bfa';
      ds.pointHoverBackgroundColor = '#a78bfa';
      ds.backgroundColor = this._buildGradient('rgba(167, 139, 250, 0.30)');
      yScale.beginAtZero = false;
      yScale.min = undefined;
      yScale.max = undefined;
      yScale.suggestedMin = undefined;
      yScale.suggestedMax = undefined;
      yScale.title.text = `Preprocessed: ${this.preprocessorLabel}`;
      yScale.title.color = '#a78bfa';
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

    const gradient = this._buildGradient('rgba(56, 189, 248, 0.35)');
    const isProc = this.dataMode === 'processed';

    this.chart = new Chart(this.canvas, {
      type: 'line',
      data: {
        labels: [],
        datasets: [{
          label: isProc ? 'Z-Score Normalized (σ)' : 'Raw Illuminance (lux)',
          data: [],
          borderColor: '#38bdf8',
          borderWidth: 2,
          backgroundColor: gradient,
          fill: true,
          tension: 0.2,
          pointRadius: 0,
          pointHoverRadius: 5,
          pointHoverBackgroundColor: '#38bdf8',
          pointHoverBorderColor: '#ffffff',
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
            backgroundColor: '#131c2e',
            titleColor: '#94a3b8',
            bodyColor: '#f8fafc',
            borderColor: '#1e293b',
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
            grid: { color: 'rgba(255, 255, 255, 0.05)' },
            ticks: {
              color: '#64748b',
              font: { family: 'monospace', size: 11 },
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: 8
            }
          },
          y: {
            title: {
              display: true,
              text: 'Preprocessed: Z-Score (σ)',
              color: '#38bdf8',
              font: { family: 'monospace', size: 11, weight: 'bold' }
            },
            grid: {
              color: (ctx) => (ctx.tick && ctx.tick.value === 0 && this.dataMode === 'processed')
                ? 'rgba(255, 255, 255, 0.22)'
                : 'rgba(255, 255, 255, 0.05)'
            },
            ticks: {
              color: '#94a3b8',
              font: { family: 'monospace', size: 11 }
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

