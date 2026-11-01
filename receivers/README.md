# Receivers & Signal Processing Pipeline

This module implements the **receiver side** of the optical communication / covert channel architecture.

It processes the incoming ambient light sensor (ALS) time-series stream before it reaches the visualizer or analysis tools.

---

## Architecture Overview

```
receivers/
├── base.py                   # Data models (RawSample, ProcessedSample, DecodingResult) and ABCs
├── pipeline.py               # ReceiverPipeline (Preprocessor -> Decoder orchestration)
├── registry.py               # Dynamic auto-discovery of preprocessors and decoders
│
├── preprocessors/            # 📊 Signal Preprocessing (Filtering, Detrending, Normalization)
│   ├── standard_scaler.py    # Z-score normalization: z = (x - μ) / σ with rolling statistics
│   ├── minmax_scaler.py      # Min-Max scaling to [0.0, 1.0] using rolling extrema
│   └── passthrough.py        # Raw signal passthrough with statistical monitoring
│
└── decoders/                 # 🔓 Symbol & Code Decoders (Optical Demodulation)
    └── null_decoder.py       # Placeholder / Null decoder for baseline monitoring
```

---

## Processing Stages

### 1. Preprocessing (`prepross`)
Transforms the raw illuminance time-series $x(t)$:
- **Standard Scaler (Z-Score)**:
  Estimates rolling local mean ($\mu$) and standard deviation ($\sigma$).
  Outputs centered and variance-normalized signal $z(t) = \frac{x(t) - \mu}{\sigma}$.
  This removes slow ambient lighting drift and isolates intentional pulses.
- **Min-Max Scaler**:
  Maps values to $[0.0, 1.0]$ based on local dynamic range.
- **Passthrough**:
  Preserves raw lux values.

### 2. Decoding (`decoding`)
Consumes `ProcessedSample` streams to recover transmitted bits, clock sync, or packets.
Decoders are modular and implement `BaseDecoder`:
```python
class MyDecoder(BaseDecoder):
    @property
    def id(self) -> str:
        return "my_decoder"

    ...
```

---

## Adding a Custom Preprocessor

1. Create a Python file in `receivers/preprocessors/` (e.g. `receivers/preprocessors/bandpass_filter.py`).
2. Inherit from `BasePreprocessor`.
3. Implement `id`, `name`, `description`, `reset()`, and `process_sample(sample: RawSample) -> ProcessedSample`.
4. Your preprocessor is **automatically discovered** and available in the web dashboard and API.
