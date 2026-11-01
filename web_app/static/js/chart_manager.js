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
    this._initChart();
  }

  setDataMode(mode) {
    this.dataMode = mode === 'raw' ? 'raw' : 'processed';
    if (this.chart) {
      if (this.dataMode === 'processed') {
        this.chart.data.datasets[0].label = 'Preprocessed Signal (Normalized)';
        this.chart.options.scales.y.beginAtZero = false;
        this.chart.options.plugins.tooltip.callbacks.label = (ctx) =>
          `Normalized: ${ctx.parsed.y >= 0 ? '+' : ''}${ctx.parsed.y.toFixed(3)}`;
      } else {
        this.chart.data.datasets[0].label = 'Illuminance (lux)';
        this.chart.options.scales.y.beginAtZero = true;
        this.chart.options.plugins.tooltip.callbacks.label = (ctx) =>
          `${ctx.parsed.y.toFixed(2)} lux`;
      }
      this.chart.update('none');
    }
  }

  _initChart() {
    if (!this.ctx || typeof Chart === 'undefined') {
      console.warn('Chart.js or canvas not ready.');
      return;
    }

    const gradient = this.ctx.createLinearGradient(0, 0, 0, 350);
    gradient.addColorStop(0, 'rgba(56, 189, 248, 0.35)');
    gradient.addColorStop(1, 'rgba(56, 189, 248, 0.0)');

    const isProc = this.dataMode === 'processed';

    this.chart = new Chart(this.ctx, {
      type: 'line',
      data: {
        labels: [],
        datasets: [{
          label: isProc ? 'Preprocessed Signal (Normalized)' : 'Illuminance (lux)',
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
            bodyColor: '#38bdf8',
            borderColor: '#1e293b',
            borderWidth: 1,
            padding: 10,
            displayColors: false,
            callbacks: {
              label: (ctx) => this.dataMode === 'processed'
                ? `Normalized: ${ctx.parsed.y >= 0 ? '+' : ''}${ctx.parsed.y.toFixed(3)}`
                : `${ctx.parsed.y.toFixed(2)} lux`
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
            grid: { color: 'rgba(255, 255, 255, 0.05)' },
            ticks: {
              color: '#64748b',
              font: { family: 'monospace', size: 11 }
            },
            beginAtZero: !isProc
          }
        }
      }
    });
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

