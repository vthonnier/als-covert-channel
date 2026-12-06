"""Content-adaptive beacon (beacon/adaptive.py)."""

import numpy as np

from beacon.adaptive import boost_envelope, brightest_start, envelope_at
from beacon.informed import informed_decode
from beacon.protocol import BeaconConfig


def test_boost_envelope_bounds_and_target():
    fps = 30.0
    luma = np.r_[np.full(300, 0.05), np.full(300, 0.6)]
    env = boost_envelope(luma, fps, 0.03, target_luma=0.3, max_amplitude=0.12, window_s=1.0)
    assert env.min() >= 1.0 and env.max() <= 4.0 + 1e-9
    assert abs(env[100] - 4.0) < 1e-9  # dark: capped at 12 % / 3 %
    assert env[-100] == 1.0  # bright: no boost


def test_brightest_start_finds_bright_stretch():
    fps = 10.0
    luma = np.r_[np.full(500, 0.05), np.full(300, 0.5), np.full(200, 0.05)]
    assert abs(brightest_start(luma, fps, 30.0) - 50.0) < 1.0


def test_informed_decode_divides_envelope():
    cfg = BeaconConfig.from_dict({"scheme": "fsk", "amplitude": 0.03, "slot_s": 10, "margin_s": 1,
                                  "freqs": [1.1, 1.5, 1.9, 2.3]})
    fps, T = 30.0, cfg.total_s
    n = int(T * fps)
    rng = np.random.default_rng(0)
    # dark content with slow scene changes
    scenes = np.repeat(rng.uniform(0.05, 0.15, n // 90 + 1), 90)[:n]
    env = boost_envelope(scenes, fps, cfg.amplitude)
    g = cfg.waveform(np.arange(n) / fps, 9) * env
    t0 = 1000.0
    t = np.arange(t0 - 2, t0 + T + 2, 1 / 5.557)
    idx = np.clip(((t - t0) * fps).astype(int), 0, n - 1)
    x = np.round(220 * scenes[idx] * (1 + g[idx]) + rng.normal(0, 0.5, t.size))
    res = informed_decode(t, x, cfg, scenes, fps, 9, start_ts=t0, envelope=env)
    assert res["frames"][0]["correct"]
    assert envelope_at(env, fps, np.array([-1.0, 1e6]))[0] == 1.0
