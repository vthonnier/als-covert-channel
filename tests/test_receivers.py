"""Unit tests for receiver pipeline, preprocessors, and decoders."""

import math

from receivers.base import RawSample
from receivers.decoders.null_decoder import NullDecoder
from receivers.pipeline import ReceiverPipeline
from receivers.preprocessors.minmax_scaler import MinMaxPreprocessor
from receivers.preprocessors.passthrough import PassthroughPreprocessor
from receivers.preprocessors.standard_scaler import StandardScalerPreprocessor
from receivers.registry import get_decoder_registry, get_preprocessor_registry


def test_registries_discovery():
    prep_reg = get_preprocessor_registry()
    preprocessors = prep_reg.list_all()
    assert len(preprocessors) >= 3
    prep_ids = [p.id for p in preprocessors]
    assert "standard_scaler" in prep_ids
    assert "minmax_scaler" in prep_ids
    assert "passthrough" in prep_ids

    dec_reg = get_decoder_registry()
    decoders = dec_reg.list_all()
    assert len(decoders) >= 1
    assert "none" in [d.id for d in decoders]


def test_standard_scaler_preprocessor():
    prep = StandardScalerPreprocessor(window_size=10)

    # 1. Single sample edge case
    s1 = prep.process_sample(RawSample(ts=1.0, lux=100.0, dev_ts=1000))
    assert s1.value == 0.0
    assert s1.mean == 100.0
    assert s1.std == 0.0

    # 2. Constant signal (std == 0) - should not crash with ZeroDivisionError
    s_const = None
    for i in range(5):
        s_const = prep.process_sample(
            RawSample(ts=1.0 + i, lux=100.0, dev_ts=1000 + i * 200)
        )
    assert s_const is not None
    assert s_const.value == 0.0
    assert s_const.std == 0.0

    # 3. Known variance signal
    prep.reset()
    s_alt = None
    # Feed alternating 0 and 100
    for i in range(10):
        val = 100.0 if i % 2 == 1 else 0.0
        s_alt = prep.process_sample(
            RawSample(ts=1.0 + i, lux=val, dev_ts=1000 + i * 200)
        )

    assert s_alt is not None
    # Mean should be 50.0
    assert math.isclose(s_alt.mean, 50.0, abs_tol=1e-2)
    assert s_alt.std > 0.0
    # For val=100, z-score should be positive
    assert s_alt.value > 0.0


def test_minmax_preprocessor():
    prep = MinMaxPreprocessor(window_size=10)
    prep.process_sample(RawSample(ts=1.0, lux=10.0, dev_ts=1000))
    prep.process_sample(RawSample(ts=2.0, lux=20.0, dev_ts=2000))
    s = prep.process_sample(RawSample(ts=3.0, lux=15.0, dev_ts=3000))

    assert 0.0 <= s.value <= 1.0
    assert s.metadata["min"] == 10.0
    assert s.metadata["max"] == 20.0


def test_passthrough_preprocessor():
    prep = PassthroughPreprocessor()
    s = prep.process_sample(RawSample(ts=1.0, lux=123.45, dev_ts=1000))
    assert s.raw_lux == 123.45
    assert s.value == 123.45


def test_null_decoder():
    dec = NullDecoder()
    assert dec.id == "none"
    prep = StandardScalerPreprocessor()
    s = prep.process_sample(RawSample(ts=1.0, lux=50.0, dev_ts=1000))
    res = dec.process_sample(s)
    assert res is None


def test_receiver_pipeline():
    pipeline = ReceiverPipeline()
    assert pipeline.preprocessor.id == "standard_scaler"
    assert pipeline.decoder.id == "none"

    # Process through pipeline
    res = pipeline.process(host_ts=10.0, lux=500.0, dev_ts=10000)
    assert res.raw_lux == 500.0
    assert res.ts == 10.0
    assert res.decoded is None

    # Switch preprocessor dynamically by string ID
    pipeline.set_preprocessor("minmax_scaler")
    assert pipeline.preprocessor.id == "minmax_scaler"

    # Switch decoder dynamically by string ID
    pipeline.set_decoder("none")
    assert pipeline.decoder.id == "none"
