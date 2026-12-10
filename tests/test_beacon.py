"""Tests for the luminance beacon: protocol, demodulation, live decoder,
video embedding and the Beacon Lab trial / campaign workflow."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from beacon.analysis import analyze_capture, load_capture_csv
from beacon.demod import combine_frames, decode_frame, find_locks
from beacon.protocol import BeaconConfig, pn_sequence
from receivers.decoders.beacon_decoder import BeaconDecoder
from receivers.pipeline import ReceiverPipeline
from receivers.preprocessors.standard_scaler import StandardScalerPreprocessor

ROOT = Path(__file__).resolve().parent.parent

# Short layout so tests run fast (24 s frame)
SHORT = {"slot_s": 6.0, "margin_s": 0.5, "lock_s": 3.0, "gap_s": 1.5, "lead_s": 1.0,
         "tail_s": 0.5, "id_bits": 4, "amplitude": 0.02}


def simulate(cfg: BeaconConfig, beacon_id: int, t0=1000.0, latency=0.2, noise=0.4,
             seed=0, pad=4.0, base=195.0):
    """Irregular ~5.6 Hz integer-lux capture of a screen showing the beacon."""
    rng = np.random.default_rng(seed)
    n = int((cfg.total_s + 2 * pad) / 0.18)
    t = t0 - pad + np.cumsum(rng.uniform(0.16, 0.20, n))
    g = cfg.waveform(t - t0 - latency, beacon_id)
    x = np.round(base * (1 + g) + rng.normal(0, noise, t.size) + 3 * np.sin(0.1 * t))
    return t, x


# ------------------------------------------------------------------ protocol


def test_pn_sequence_is_balanced_m_sequence():
    for n in (7, 15, 31, 63):
        seq = pn_sequence(n)
        assert seq.size == n
        assert seq.sum() == 1  # m-sequence: one more +1 than -1


@pytest.mark.parametrize("scheme", ["fsk", "pn"])
def test_encode_decode_roundtrip_and_checksum(scheme):
    cfg = BeaconConfig(scheme=scheme)
    for bid in (0, 1, 77, 228, 255):
        units = cfg.encode(bid)
        assert len(units) == cfg.n_units
        assert cfg.decode_units(units) == (bid, True)
    units = cfg.encode(228)
    units[0] = (units[0] + 1) % (len(cfg.freqs) if scheme == "fsk" else 2)
    assert cfg.decode_units(units)[1] is False


def test_layout_and_waveform():
    cfg = BeaconConfig()
    assert cfg.frame_s == pytest.approx(3 + 6 + 2 + 5 * 20 + 2)
    t = np.arange(0, cfg.total_s, 0.01)
    g = cfg.waveform(t, 228)
    assert np.abs(g).max() <= cfg.effective_lock_amplitude + 1e-9
    assert np.all(g[t < cfg.lead_s] == 0)
    with pytest.raises(ValueError):
        cfg.check_id(256)
    with pytest.raises(ValueError):
        BeaconConfig.from_dict({"freqs": [0.5, 0.8, 1.1]})


# --------------------------------------------------------------------- demod


@pytest.mark.parametrize("scheme", ["fsk", "pn"])
def test_offline_decode_known_start_and_lock(scheme):
    cfg = BeaconConfig(scheme=scheme, amplitude=0.006, repeats=2)
    t, x = simulate(cfg, 173)
    fr = decode_frame(t, x, cfg, 1000.0, expected_id=173)
    assert fr.beacon_id == 173 and fr.checksum_ok
    locks = find_locks(t, x, cfg)
    assert len(locks) == 2
    for r, lk in enumerate(locks):
        offset = lk["lock_start"] - cfg.lead_s - 1000.0 - r * cfg.frame_s
        assert offset == pytest.approx(0.2, abs=0.08)
        assert lk["lux_per_pct"] == pytest.approx(1.95, rel=0.15)
    frames = [decode_frame(t, x, cfg, lk["lock_start"] - cfg.lead_s, "lock", 173) for lk in locks]
    comb = combine_frames(frames, cfg, 173)
    assert comb.beacon_id == 173 and comb.correct


def test_legacy_measurement_regression():
    """The first manual experiment (ID 228 at 0.5 %) must still decode."""
    path = ROOT / "experiments" / "measurements" / "228_05_1.csv"
    if not path.exists():
        pytest.skip("measurement file not available")
    t, x = load_capture_csv(path.read_text())
    cfg = BeaconConfig.legacy(0.005)
    fr = decode_frame(t, x, cfg, t[0], expected_id=228)
    assert fr.beacon_id == 228
    assert [round(u.ratio, 1) for u in fr.units] == [2.0, 2.3, 5.6, 1.6]


def test_analyze_capture_outcome():
    cfg = BeaconConfig.from_dict(SHORT)
    t, x = simulate(cfg, 9)
    res = analyze_capture(t, x, cfg, 9, start_ts=1000.0)
    assert res["outcome"]["known_start"]["correct"] is True
    assert res["outcome"]["lock"]["correct"] is True
    assert res["calibration"]["latency_s"] == pytest.approx(0.2, abs=0.1)


# ------------------------------------------------------------- live decoder


@pytest.mark.parametrize("scheme,preamble", [("fsk", True), ("pn", True), ("fsk", False)])
def test_live_decoder_state_machine(scheme, preamble):
    cfg = BeaconConfig(scheme=scheme, amplitude=0.006, repeats=2, preamble=preamble)
    t, x = simulate(cfg, 173, seed=3)
    dec = BeaconDecoder(cfg.to_dict(), expected_id=173, start_ts=None if preamble else 1000.0)
    # the z-score preprocessor must not matter: the decoder reads raw lux
    pipe = ReceiverPipeline(StandardScalerPreprocessor(), dec)
    events = []
    for ti, xi in zip(t, x, strict=True):
        out = pipe.process(ti, xi)
        if out.decoded:
            events.append(out.decoded.metadata["event"])
    assert events.count("frame") == 2
    if preamble:
        assert events.count("lock") == 2 and events.count("calibrated") == 2
    state = dec.get_state()
    assert state["combined"]["beacon_id"] == 173
    assert all(f["correct"] for f in state["frames"])


def test_live_decoder_rejects_flat_signal():
    dec = BeaconDecoder(BeaconConfig.from_dict(SHORT).to_dict())
    pipe = ReceiverPipeline(StandardScalerPreprocessor(), dec)
    rng = np.random.default_rng(1)
    t = 100 + np.cumsum(rng.uniform(0.16, 0.2, 400))
    for ti in t:
        pipe.process(ti, float(np.round(195 + rng.normal(0, 0.4))))
    assert dec.state == "LOCKING" and not dec.frames


# ---------------------------------------------------------------- embedding


def test_embed_gray_video_realizes_amplitude(tmp_path):
    from beacon.embed import embed_beacon_video

    cfg = BeaconConfig.from_dict({**SHORT, "amplitude": 0.01})
    meta = embed_beacon_video(tmp_path / "b.mp4", cfg, 5, None, width=192, fps=15, preset="ultrafast")
    assert (tmp_path / "b.mp4").exists() and (tmp_path / "b_ref.mp4").exists()
    assert (tmp_path / "b.json").exists()
    assert meta["video"]["frames"] == round(cfg.total_s * 15)
    # block dithering must survive x264 on flat content
    assert meta["analysis"]["realized_ratio"] == pytest.approx(1.0, abs=0.2)
    assert len(meta["traces"]["out_luma"]) == meta["video"]["frames"]


# ------------------------------------------------------- Beacon Lab workflow


@pytest.fixture
def lab(tmp_path, monkeypatch):
    import web_app.beacon_service as svc
    from web_app.bridge import ALSStreamBridge

    gen_dir = tmp_path / "videos" / "generated"
    gen_dir.mkdir(parents=True)
    monkeypatch.setattr(svc, "VIDEOS_DIR", tmp_path / "videos")
    monkeypatch.setattr(svc, "GENERATED_VIDEOS_DIR", gen_dir)
    monkeypatch.setattr(svc, "TRIALS_DIR", tmp_path / "trials")
    monkeypatch.setattr(svc, "CAMPAIGNS_DIR", tmp_path / "campaigns")
    bridge = ALSStreamBridge(default_source="mock")
    bridge.source = "mock"
    return svc.BeaconLab(bridge)


def _wait_jobs(lab, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        jobs = lab.list_jobs()
        if jobs and all(j["status"] not in ("queued", "running") for j in jobs):
            return jobs
        time.sleep(0.2)
    raise TimeoutError("render jobs did not finish")


PARAMS = {"scheme": "fsk", "amplitude_pct": 2.0, "slot_s": 6.0, "margin_s": 0.5, "lock_s": 3.0,
          "gap_s": 1.5, "lead_s": 1.0, "tail_s": 0.5, "id_bits": 4, "width": 160, "fps": 15,
          "preset": "ultrafast", "source": "__gray__"}


def _play_trial(lab, video_id, point=None, campaign_id=None, variant="beacon"):
    """Simulate one fullscreen playback with mock sensor samples."""
    trial = lab.start_trial(video_id, {"distance_cm": 3}, campaign_id, point, variant=variant)
    lab.report_playback(video_id, "playing", 0.0, variant)
    t0 = lab.playback["t0"]
    meta = lab.get_video(video_id)
    ts = t0 - 1.0
    rng = np.random.default_rng(0)
    while ts < t0 + meta["video"]["duration_s"] + 2.0:
        lux = lab.mock_screen_lux(ts)
        lab.bridge.record_sample(ts, lux if lux is not None else 180.0, int(ts * 1000))
        ts += rng.uniform(0.16, 0.20)
    lab.report_playback(video_id, "ended", meta["video"]["duration_s"], variant)
    return lab.stop_trial(trial["trial_id"])


def test_trial_end_to_end_with_mock_screen(lab):
    job = lab.enqueue_render(PARAMS, 11)
    _wait_jobs(lab)
    assert lab.jobs[job["job_id"]]["status"] == "done", lab.jobs[job["job_id"]]
    rec = _play_trial(lab, job["video_id"])
    assert rec["status"] == "done"
    out = rec["analysis"]["outcome"]
    assert out["known_start"]["correct"] is True
    assert out["lock"]["correct"] is True
    assert rec["live"]["last_frame"]["beacon_id"] == 11
    assert out["informed"]["correct"] is True  # gray: normalized fallback
    rows = lab.results_rows()
    assert len(rows) == 1 and rows[0]["known_correct"] is True
    assert rows[0]["informed_correct"] is True
    assert lab.trial_samples_path(rec["trial_id"]).exists()


def test_campaign_sweep_and_aggregation(lab):
    camp = lab.create_campaign("sweep", {**PARAMS, "beacon_id": 6},
                               {"amplitude_pct": [1.0, 3.0]}, trials_per_point=1)
    assert camp["n_points"] == 2
    _wait_jobs(lab)
    played = 0
    while True:
        nxt = lab.next_campaign_point(camp["campaign_id"])
        if nxt["done"]:
            break
        assert nxt["point"] is not None
        _play_trial(lab, nxt["point"]["video_id"], nxt["point"]["values"], camp["campaign_id"])
        played += 1
    assert played == 2
    agg = lab.aggregate(lab.results_rows(camp["campaign_id"]), "amplitude_pct")
    assert [p["x"] for p in agg["points"]] == [1, 3]
    assert all(p["n"] == 1 for p in agg["points"])
    assert "amplitude_pct" in lab.rows_to_csv(lab.results_rows())


def test_campaign_condition_sweep_blocks_and_snr(lab):
    """Physical sweep: setups played in blocks, trials counted per point, SNR reported."""
    camp = lab.create_campaign("distance", {**PARAMS, "beacon_id": 5}, {}, trials_per_point=2,
                               condition_sweep={"distance_cm": [2, 20]})
    assert camp["n_points"] == 2
    assert len({p["video_id"] for p in camp["points"]}) == 1  # one render for all setups
    _wait_jobs(lab)
    order = []
    while True:
        nxt = lab.next_campaign_point(camp["campaign_id"])
        if nxt["done"]:
            break
        p = nxt["point"]
        order.append(p["conditions"]["distance_cm"])
        trial = lab.start_trial(p["video_id"], {"distance_cm": p["conditions"]["distance_cm"]},
                                camp["campaign_id"], p["values"], p["index"])
        lab.report_playback(p["video_id"], "playing", 0.0)
        t0 = lab.playback["t0"]
        dur = lab.get_video(p["video_id"])["video"]["duration_s"]
        ts, rng = t0 - 1.0, np.random.default_rng(len(order))
        while ts < t0 + dur + 2.0:
            lab.bridge.record_sample(ts, lab.mock_screen_lux(ts), int(ts * 1000))
            ts += rng.uniform(0.16, 0.20)
        lab.report_playback(p["video_id"], "ended", dur)
        lab.stop_trial(trial["trial_id"])
    assert order == [2, 2, 20, 20]
    rows = lab.results_rows(camp["campaign_id"])
    assert all(r["snr_db"] is not None for r in rows)
    agg = lab.aggregate(rows, "distance_cm")
    near, far = agg["points"]
    assert near["x"] == 2 and far["x"] == 20
    assert near["signal_lux"] > far["signal_lux"]  # mock geometry: farther = weaker


def test_trial_start_reanchored_after_player_stall(lab):
    job = lab.enqueue_render(PARAMS, 3)
    _wait_jobs(lab)
    trial = lab.start_trial(job["video_id"], {})
    lab.report_playback(job["video_id"], "playing", 0.0)
    first = lab.active_trial["start_ts"]
    time.sleep(0.6)  # player froze at 0.1 s, then resumed: the time origin moved
    lab.report_playback(job["video_id"], "playing", 0.1)
    assert lab.active_trial["start_ts"] == pytest.approx(first + 0.5, abs=0.1)
    assert len(lab.active_trial["stalls"]) == 1
    lab.report_playback(job["video_id"], "playing", 0.1 + 0.05)  # tiny jitter: ignored
    assert len(lab.active_trial["stalls"]) == 1
    lab.stop_trial(trial["trial_id"], aborted=True)


def test_image_transmitter_arms_live_decoder(lab):
    """Optical Code Transmitter playing the beacon preview: live decode in mock mode."""
    params = {k: v for k, v in PARAMS.items() if k not in ("width", "fps", "preset", "source")}
    res = lab.transmitter_event("start", 9, params, 0.0)
    assert res["expected_units"] == BeaconConfig.from_dict(
        {**SHORT, "amplitude": 0.02}).encode(9)
    assert lab.bridge.pipeline.decoder.id == "beacon"
    t0 = lab.tx_playback["t0"]
    total = res["summary"]["total_s"]
    rng = np.random.default_rng(2)
    ts = t0
    while ts < t0 + total + 1.0:
        lab.bridge.record_sample(ts, lab.mock_screen_lux(ts), int(ts * 1000))
        ts += rng.uniform(0.16, 0.20)
    state = lab.bridge.pipeline.decoder.get_state()
    assert state["last_frame"]["beacon_id"] == 9
    assert state["last_frame"]["correct"] is True
    lab.transmitter_event("stop")
    assert lab.mock_screen_lux(ts) is None


# ------------------------------------------------- level decoder (OOK / PAM)


def _ook_schedule(fps):
    """On/off frame schedule (sync preamble + payload), as a transmitter sends it."""
    d = max(10, int(1000.0 / fps)) / 1000
    bits = [("0", "guard_start")] * 2 + [(b, "preamble") for b in "10101"]
    bits += [(b, "payload") for b in "1011001110001011"] + [("0", "guard_end")] * 2
    return [{"d": d, "level": 1.0 if b == "1" else 0.0, "symbol": b, "tag": tag} for b, tag in bits]


@pytest.mark.parametrize("fps,latency", [(2.0, 0.3), (4.0, 0.15), (1.0, 0.5)])
def test_level_decoder_ook_blind_clustering(fps, latency):
    from receivers.base import ProcessedSample
    from receivers.decoders.level_decoder import LevelDecoder

    sched = _ook_schedule(fps)
    period = sum(s["d"] for s in sched)
    ends = np.cumsum([s["d"] for s in sched])
    dec = LevelDecoder(sched, start_ts=100.0, loop=True)
    rng = np.random.default_rng(0)
    t, y = 99.0, 5.0
    while t < 100.0 + 3 * period + 2:
        dt = rng.uniform(0.16, 0.2)
        t += dt
        r = (t - latency - 100.0) % period if t - latency >= 100.0 else -1
        lvl = sched[int(np.searchsorted(ends, r, side="right"))]["level"] if r >= 0 else 0
        y += (5 + 550 * lvl**2.2 - y) * (1 - np.exp(-dt / 0.08))  # sensor smoothing
        dec.process_sample(ProcessedSample(t, int(t * 1000), float(round(y + rng.normal(0, 0.8))), 0, 0, 0))
    st = dec.get_state()
    assert st["frames_decided"] >= 3 * len(sched) - 2
    assert st["symbol_errors"] <= 2
    # with long frames many shifts give the same decisions: latency is loosely identified
    assert st["latency_s"] == pytest.approx(latency, abs=0.2 + 0.3 / fps)


def test_transmitter_ook_arms_level_decoder(lab):
    sched = _ook_schedule(2.0)
    lab.transmitter_event("start", schedule=sched, generator_id="binary_ook", position=0.0)
    assert lab.bridge.pipeline.decoder.id == "level"
    t0 = lab.tx_playback["t0"]
    period = lab.tx_playback["period"]
    ts, rng = t0, np.random.default_rng(1)
    while ts < t0 + 2 * period + 1.5:
        lab.bridge.record_sample(ts, lab.mock_screen_lux(ts), int(ts * 1000))
        ts += rng.uniform(0.16, 0.20)
    st = lab.bridge.pipeline.decoder.get_state()
    assert st["frames_decided"] >= len(sched)
    assert st["symbol_errors"] <= 1
    lab.transmitter_event("disarm")
    assert lab.bridge.pipeline.decoder.id == "none"


@pytest.mark.parametrize("preamble", [True, False])
def test_transmitter_plays_rendered_video_live(lab, preamble):
    """Optical Code Transmitter playing a rendered beacon video (no trial)."""
    job = lab.enqueue_render({**PARAMS, "preamble": preamble}, 13)
    _wait_jobs(lab)
    vid = job["video_id"]
    res = lab.transmitter_event("start", video_id=vid)
    assert lab.bridge.pipeline.decoder.id == "beacon"
    assert res["expected_units"] == BeaconConfig.from_dict(
        lab.get_video(vid)["config"]).encode(13)
    lab.report_playback(vid, "playing", 0.0)
    t0 = lab.playback["t0"]
    dur = lab.get_video(vid)["video"]["duration_s"]
    ts, rng = t0 - 0.5, np.random.default_rng(4)
    while ts < t0 + dur + 1.5:
        lux = lab.mock_screen_lux(ts)
        lab.bridge.record_sample(ts, lux if lux is not None else 180.0, int(ts * 1000))
        ts += rng.uniform(0.16, 0.20)
    st = lab.bridge.pipeline.decoder.get_state()
    assert st["last_frame"]["beacon_id"] == 13 and st["last_frame"]["correct"] is True
    assert lab.list_trials() == []  # live test: nothing saved
    lab.transmitter_event("disarm")
    assert lab.tx_video_id is None


# ------------------------------------------- informed (content-compensated) decoding


def _scene(n_frames, fps, seed=0, grid=(5, 8)):
    """Synthetic footage: per-tile luma with scene cuts and slow motion (0.05–0.4 Hz)."""
    rng = np.random.default_rng(seed)
    k = grid[0] * grid[1]
    t = np.arange(n_frames) / fps
    tiles = np.empty((n_frames, k))
    level = rng.uniform(0.05, 0.6, k)
    freq, phase = rng.uniform(0.05, 0.4, k), rng.uniform(0, 2 * np.pi, k)
    for i in range(n_frames):
        if rng.random() < 1.0 / (4 * fps):  # a cut every ~4 s
            level = rng.uniform(0.05, 0.6, k)
            freq, phase = rng.uniform(0.05, 0.4, k), rng.uniform(0, 2 * np.pi, k)
        tiles[i] = level * (1 + 0.15 * np.sin(2 * np.pi * freq * t[i] + phase))
    return tiles


def _capture(screen, fps, t0=1000.0, lat=0.3, seed=0, gain=450.0):
    rng = np.random.default_rng(seed)
    n = screen.size
    t = t0 - 3 + np.cumsum(rng.uniform(0.16, 0.20, int((n / fps + 6) / 0.18)))
    k = 3
    sm = np.convolve(screen, np.ones(k) / k, "full")[:n]
    idx = np.clip(((t - t0 - lat) * fps).astype(int), 0, n - 1)
    lux = 5 + gain * np.where(t - t0 - lat >= 0, sm[idx], screen[0])
    return t, np.round(lux + rng.normal(0, 0.5, t.size))


def test_informed_beats_blind_on_moving_content():
    from beacon.informed import informed_decode

    cfg = BeaconConfig.from_dict({**SHORT, "amplitude": 0.01, "repeats": 2})
    fps = 15.0
    n = int(cfg.total_s * fps)
    tiles = _scene(n, fps, seed=1)
    orig = tiles.mean(axis=1)
    g = cfg.waveform(np.arange(n) / fps, 9)
    t, x = _capture(orig * (1 + g), fps)
    blind = analyze_capture(t, x, cfg, 9, start_ts=1000.0)["outcome"]["known_start"]
    inf = informed_decode(t, x, cfg, orig, fps, 9, start_ts=1000.0)
    # true effective delay: 0.3 s latency + ~0.07 s centroid of the 3-frame sensor box
    assert inf["alignment"]["latency_s"] == pytest.approx(0.37, abs=0.08)
    assert all(f["correct"] for f in inf["frames"]) and len(inf["frames"]) == 2
    assert inf["fit"]["recovered_amplitude_pct"] == pytest.approx(1.0, rel=0.3)
    # the scene is far louder than the beacon: blind decoding is not expected to cope
    assert inf["frames"][0]["min_ratio"] > (blind["min_ratio"] or 0)


def test_informed_unknown_start_and_local_footprint():
    from beacon.informed import informed_decode

    cfg = BeaconConfig.from_dict({**SHORT, "amplitude": 0.01})
    fps = 15.0
    n = int(cfg.total_s * fps)
    tiles = _scene(n, fps, seed=2)
    g = cfg.waveform(np.arange(n) / fps, 6)
    yy, xx = np.mgrid[0:5, 0:8]
    fp = np.exp(-((yy - 1) ** 2 + (xx - 6) ** 2) / 1.6)
    fp /= fp.sum()
    t, x = _capture((tiles * (1 + g[:, None])) @ fp.ravel(), fps, seed=3)
    res = informed_decode(t, x, cfg, tiles.mean(axis=1), fps, 6, start_ts=None,
                          tiles=tiles, tile_grid=(5, 8))
    assert res["fit"]["model"] == "tiles"
    assert res["alignment"]["effective_ts"] == pytest.approx(1000.37, abs=0.08)
    assert res["frames"][0]["beacon_id"] == 6
    learned = np.array(res["fit"]["footprint"]).reshape(5, 8)
    assert np.unravel_index(learned.argmax(), learned.shape) == (1, 6)


def test_informed_flat_content_falls_back_to_normalized():
    from beacon.informed import informed_decode

    cfg = BeaconConfig.from_dict(SHORT)
    t, x = simulate(cfg, 5)
    res = informed_decode(t, x, cfg, np.full(400, 0.35), 15.0, 5, start_ts=1000.0)
    assert res["fit"]["model"] == "flat"
    assert res["frames"][0]["correct"] is True


# ------------------------------------------------ measured baseline (A1)


def _real_sensor(tiles, g, fps, t0, seed, lat=0.3):
    """A sensor the theoretical model gets wrong: local footprint (phone close
    to the screen) and a compressive response (capture gamma, nonlinearity)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:5, 0:8]
    fp = np.exp(-((yy - 3) ** 2 + (xx - 2) ** 2) / 2.0)
    fp /= fp.sum()
    light = (tiles * (1 + g[:, None])) @ fp.ravel()
    n = light.size
    t = t0 - 3 + np.cumsum(rng.uniform(0.16, 0.20, int((n / fps + 6) / 0.18)))
    sm = np.convolve(light, np.ones(3) / 3, "full")[:n]
    idx = np.clip(((t - t0 - lat) * fps).astype(int), 0, n - 1)
    seen = np.where(t - t0 - lat >= 0, sm[idx], light[0])
    return t, np.round(5 + 600 * seen ** 0.75 + rng.normal(0, 0.5, t.size))


def test_measured_baseline_beats_theoretical_model():
    from beacon.baseline import build_baseline, measured_decode
    from beacon.informed import informed_decode

    cfg = BeaconConfig.from_dict({**SHORT, "amplitude": 0.01, "repeats": 2})
    fps = 15.0
    n = int(cfg.total_s * fps)
    tiles = _scene(n, fps, seed=4)
    orig = tiles.mean(axis=1)
    g = cfg.waveform(np.arange(n) / fps, 9)
    # two reference passes (no beacon) of the same setup, at other times
    passes = [(*_real_sensor(tiles, np.zeros(n), fps, t0, seed), t0)
              for t0, seed in ((500.0, 11), (700.0, 12))]
    base = build_baseline(passes, orig, fps, tiles)
    assert base["n_passes"] == 2
    assert base["latency_s"] == pytest.approx(0.37, abs=0.08)
    t, x = _real_sensor(tiles, g, fps, 1000.0, seed=13)
    mea = measured_decode(t, x, cfg, base, 9, start_ts=1000.0)
    inf = informed_decode(t, x, cfg, orig, fps, 9, start_ts=1000.0)
    assert mea["alignment"]["shift_vs_start_s"] == pytest.approx(0.0, abs=0.05)
    assert all(f["correct"] for f in mea["frames"]) and len(mea["frames"]) == 2
    # the measured trace removes what the full-frame model misses
    assert mea["fit"]["residual_pct"] < 0.5 * inf["fit"]["residual_pct"]
    assert mea["frames"][0]["min_ratio"] > inf["frames"][0]["min_ratio"]
    # unknown start: the baseline itself synchronizes the capture
    auto = measured_decode(t, x, cfg, base, 9, start_ts=None)
    assert auto["alignment"]["shift_ts"] == pytest.approx(1000.0, abs=0.05)
    assert auto["frames"][0]["beacon_id"] == 9


def test_analyze_capture_reports_measured_method():
    from beacon.baseline import build_baseline

    cfg = BeaconConfig.from_dict(SHORT)
    tb, xb = simulate(BeaconConfig.from_dict({**SHORT, "amplitude": 0.0}), 5, t0=500.0, seed=3)
    base = build_baseline([(tb, xb, 500.0)])
    t, x = simulate(cfg, 5)
    out = analyze_capture(t, x, cfg, 5, start_ts=1000.0, baseline=base)["outcome"]
    assert out["measured"]["correct"] is True
    assert out["measured"]["n_passes"] == 1


def test_baseline_pass_workflow(lab):
    """Reference pass recorded, then reused by every beacon video of the same content."""
    job = lab.enqueue_render(PARAMS, 11)
    other = lab.enqueue_render({**PARAMS, "amplitude_pct": 3.0}, 11)
    _wait_jobs(lab)
    vid = job["video_id"]
    # no baseline yet: no measured decoding
    rec = _play_trial(lab, vid)
    assert "measured" not in rec["analysis"]
    ref = _play_trial(lab, vid, variant="reference")
    assert ref["status"] == "done" and ref["variant"] == "reference"
    assert ref["analysis"]["baseline_pass"] is True and ref["live"] is None
    # the 3 % render plays the same footage: same content, same baseline
    assert lab.content_key(vid) == lab.content_key(other["video_id"])
    rec = _play_trial(lab, other["video_id"])
    mea = rec["analysis"]["measured"]
    assert mea["baseline_trials"] == [ref["trial_id"]]
    assert rec["analysis"]["outcome"]["measured"]["correct"] is True
    # another setup does not reuse it
    assert lab.baseline_trials(lab.content_key(vid), {"distance_cm": 30}) == []
    # reanalysis picks the baseline up for the earlier trial
    first = next(r for r in lab.list_trials() if r["video_id"] == vid and r["variant"] == "beacon")
    again = lab.reanalyze_trial(first["trial_id"])
    assert again["analysis"]["outcome"]["measured"]["correct"] is True
    rows = lab.results_rows()
    assert len(rows) == 2 and all(r["variant"] == "beacon" for r in rows)
    assert all(r["measured_correct"] is True and r["baseline_passes"] == 1 for r in rows)
    assert len(lab.results_rows(include_reference=True)) == 3
    agg = lab.aggregate(rows, "amplitude_pct")
    assert all(p["measured_success"] == 1.0 for p in agg["points"])


def test_campaign_requests_baseline_passes(lab):
    camp = lab.create_campaign("a1", {**PARAMS, "beacon_id": 4}, {"amplitude_pct": [2.0, 3.0]},
                               trials_per_point=1, condition_sweep={"distance_cm": [3, 20]},
                               baseline_passes=1)
    _wait_jobs(lab)
    nxt = lab.next_campaign_point(camp["campaign_id"])
    assert nxt["baseline_needed"] == 1
    p = nxt["point"]
    trial = lab.start_trial(p["video_id"], {"distance_cm": 3}, camp["campaign_id"],
                            variant="reference")
    lab.report_playback(p["video_id"], "playing", 0.0, "reference")
    t0 = lab.playback["t0"]
    for k in range(60):
        lab.bridge.record_sample(t0 + 0.18 * k, 190.0, int((t0 + 0.18 * k) * 1000))
    lab.stop_trial(trial["trial_id"])
    nxt = lab.next_campaign_point(camp["campaign_id"])
    # both amplitudes share the content: one pass covers the whole 3 cm setup
    assert nxt["baseline_needed"] == 0
    # the baseline pass is not a campaign trial
    assert lab.campaign_status(camp["campaign_id"])["trials_done"] == 0


def _play_mock(lab, video_id, conditions, campaign_id=None, point=None, point_index=None,
               variant="beacon", seed=0):
    trial = lab.start_trial(video_id, conditions, campaign_id, point, point_index, variant)
    lab.report_playback(video_id, "playing", 0.0, variant)
    t0 = lab.playback["t0"]
    dur = lab.get_video(video_id)["video"]["duration_s"]
    ts, rng = t0 - 1.0, np.random.default_rng(seed)
    while ts < t0 + dur + 2.0:
        lab.bridge.record_sample(ts, lab.mock_screen_lux(ts), int(ts * 1000))
        ts += rng.uniform(0.16, 0.20)
    lab.report_playback(video_id, "ended", dur, variant)
    return lab.stop_trial(trial["trial_id"])


def test_cross_setup_baseline_campaign(lab):
    """Baseline recorded once in a reference setup, trials elsewhere: each trial
    is decoded with its own setup's baseline AND the reference setup's one."""
    camp = lab.create_campaign("x", {**PARAMS, "beacon_id": 7}, {}, trials_per_point=1,
                               condition_sweep={"distance_cm": [20, 3]},
                               fixed_conditions={"room_light": "off"}, baseline_passes=1,
                               baseline_setup={"distance_cm": 3})
    cid = camp["campaign_id"]
    _wait_jobs(lab)
    seen = []
    for k in range(10):
        nxt = lab.next_campaign_point(cid)
        if nxt["done"]:
            break
        p = nxt["point"]
        if nxt["baseline_needed"]:
            cond = nxt["baseline_conditions"]
            seen.append(("ref", cond["distance_cm"]))
            _play_mock(lab, p["video_id"], cond, cid, variant="reference", seed=k)
            continue
        cond = {"room_light": "off", **p["conditions"]}
        seen.append(("trial", cond["distance_cm"]))
        _play_mock(lab, p["video_id"], cond, cid, p["values"], p["index"], seed=k)
    # reference setup first, then the tested setup's own baseline, then the trial
    assert seen == [("ref", 3), ("ref", 20), ("trial", 20), ("trial", 3)]
    rows = {r["cond_distance_cm"]: r for r in lab.results_rows(cid)}
    far, near = rows[20], rows[3]
    assert far["measured_correct"] is True and far["measured_cross_correct"] is True
    assert far["baseline_cross_diff"] == "distance_cm 3->20"
    # in the reference setup itself there is nothing "cross" to test
    assert near["measured_correct"] is True and near["measured_cross_correct"] is None
    agg = lab.aggregate(lab.results_rows(cid), "distance_cm")
    assert [p["measured_cross_success"] for p in agg["points"]] == [None, 1.0]
