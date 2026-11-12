"""Beacon frame protocol: layout, ID encoding and gain waveform.

A beacon *frame* is laid out as::

    | lead (flat) | LOCK preamble | gap (flat) | payload units ... | tail (flat) |

* ``lead``     -- flat reference before the frame (noise reference).
* ``LOCK``     -- sinusoid at ``lock_freq`` with a stronger amplitude, used by
                  the receiver to detect the frame start on its own and to
                  calibrate the sensor response (lux per % of modulation).
* ``gap``      -- flat segment used to validate the lock (the LOCK tone must
                  vanish) and to measure the noise floor.
* ``payload``  -- the identifier, as M-FSK symbols or as PN-spread BPSK bits,
                  followed by an optional checksum.
* ``tail``     -- flat segment so the last unit is not cut by player latency.

The frame can be repeated ``repeats`` times so the receiver can average.

The waveform ``g(t)`` is a *relative gain in linear light*: a pixel of linear
luminance ``L`` is rendered as ``L * (1 + g(t))``. An amplitude of 0.01 thus
means a ±1 % variation of the emitted light, whatever the scene.

Two schemes share this layout:

* ``fsk`` -- one frequency among ``freqs`` per slot of ``slot_s`` seconds;
             each slot carries log2(len(freqs)) bits. Checksum symbol =
             sum of data symbols mod M (detects any single symbol error).
* ``pn``  -- each bit is spread over a maximal-length PN sequence of
             ``pn_length`` chips at ``chip_rate`` chips/s, with half-sine chip
             shaping (continuous waveform, no hard steps). Bit 1 -> +PN,
             bit 0 -> -PN. Checksum = popcount(ID) mod 4 on 2 extra bits.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields
from typing import Any

import numpy as np

SCHEMES = ("fsk", "pn")

# Maximal-length LFSR taps (Fibonacci form, 1-indexed bit positions).
_PN_TAPS: dict[int, tuple[int, ...]] = {
    7: (3, 2),
    15: (4, 3),
    31: (5, 3),
    63: (6, 5),
}


def pn_sequence(length: int) -> np.ndarray:
    """Return a maximal-length PN sequence of ``length`` chips as ±1 floats."""
    if length not in _PN_TAPS:
        raise ValueError(f"pn_length must be one of {sorted(_PN_TAPS)}")
    n_bits = round(math.log2(length + 1))
    taps = _PN_TAPS[length]
    state = [1] * n_bits
    out = []
    for _ in range(length):
        out.append(state[-1])
        feedback = 0
        for tap in taps:
            feedback ^= state[tap - 1]
        state = [feedback, *state[:-1]]
    return np.array([1.0 if b else -1.0 for b in out])


@dataclass
class Segment:
    """One contiguous piece of a beacon frame (times relative to frame start)."""

    kind: str  # 'lead' | 'lock' | 'gap' | 'data' | 'check' | 'tail'
    start: float
    end: float
    index: int = -1  # payload unit index (data/check), -1 otherwise
    value: int | None = None  # symbol (fsk) or bit (pn) value

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BeaconConfig:
    """All parameters shared by the beacon emitter and the receivers."""

    scheme: str = "fsk"
    amplitude: float = 0.01  # relative gain in linear light (0.01 = ±1 %)
    id_bits: int = 8
    checksum: bool = True
    repeats: int = 1

    lead_s: float = 3.0
    tail_s: float = 2.0

    preamble: bool = True
    lock_freq: float = 1.0
    lock_s: float = 6.0
    lock_amplitude: float | None = None  # None -> 3 x amplitude (capped 5 %)
    gap_s: float = 2.0

    # FSK
    freqs: list[float] = field(default_factory=lambda: [0.5, 0.8, 1.1, 1.4])
    slot_s: float = 20.0
    margin_s: float = 1.0

    # PN / BPSK
    chip_rate: float = 2.0
    pn_length: int = 15

    # ------------------------------------------------------------------ build

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> BeaconConfig:
        """Build a config from a (possibly partial) dict, ignoring unknown keys."""
        data = dict(data or {})
        names = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in data.items() if k in names}
        if "freqs" in kwargs and kwargs["freqs"] is not None:
            kwargs["freqs"] = [float(f) for f in kwargs["freqs"]]
        cfg = cls(**kwargs)
        cfg.validate()
        return cfg

    @classmethod
    def legacy(cls, amplitude: float = 0.005) -> BeaconConfig:
        """Layout of the first experiments (make_id.py): 5 s flat then 4 slots.

        Note: those videos used ffmpeg ``eq brightness`` (additive, gamma
        domain), so their nominal amplitude is not a linear-light gain.
        """
        return cls(
            scheme="fsk",
            amplitude=amplitude,
            preamble=False,
            checksum=False,
            lead_s=5.0,
            tail_s=0.0,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def validate(self) -> None:
        if self.scheme not in SCHEMES:
            raise ValueError(f"scheme must be one of {SCHEMES}, got '{self.scheme}'")
        if not 0.0 <= self.amplitude <= 0.5:
            raise ValueError("amplitude must be in [0, 0.5]")
        if not 1 <= self.id_bits <= 32:
            raise ValueError("id_bits must be in [1, 32]")
        if self.repeats < 1:
            raise ValueError("repeats must be >= 1")
        if min(self.lead_s, self.tail_s, self.gap_s) < 0:
            raise ValueError("lead_s, tail_s and gap_s must be >= 0")
        if self.preamble and (self.lock_s <= 0 or self.lock_freq <= 0):
            raise ValueError("lock_s and lock_freq must be > 0")
        if self.scheme == "fsk":
            m = len(self.freqs)
            if m < 2 or (m & (m - 1)) != 0:
                raise ValueError("freqs must contain a power-of-two count (>= 2)")
            if len(set(self.freqs)) != m:
                raise ValueError("freqs must be distinct")
            if self.slot_s <= 2 * self.margin_s:
                raise ValueError("slot_s must be larger than 2 * margin_s")
        else:
            if self.pn_length not in _PN_TAPS:
                raise ValueError(f"pn_length must be one of {sorted(_PN_TAPS)}")
            if self.chip_rate <= 0:
                raise ValueError("chip_rate must be > 0")

    # --------------------------------------------------------------- geometry

    @property
    def effective_lock_amplitude(self) -> float:
        if self.lock_amplitude is not None:
            return float(self.lock_amplitude)
        return min(0.05, 3.0 * self.amplitude) if self.amplitude > 0 else 0.03

    @property
    def bits_per_symbol(self) -> int:
        return round(math.log2(len(self.freqs))) if self.scheme == "fsk" else 1

    @property
    def n_data_units(self) -> int:
        return math.ceil(self.id_bits / self.bits_per_symbol)

    @property
    def n_check_units(self) -> int:
        if not self.checksum:
            return 0
        return 1 if self.scheme == "fsk" else 2

    @property
    def n_units(self) -> int:
        return self.n_data_units + self.n_check_units

    @property
    def unit_s(self) -> float:
        if self.scheme == "fsk":
            return float(self.slot_s)
        return self.pn_length / self.chip_rate

    @property
    def lock_start(self) -> float:
        return float(self.lead_s)

    @property
    def data_start(self) -> float:
        """Start of the first payload unit, relative to the frame start."""
        offset = self.lead_s
        if self.preamble:
            offset += self.lock_s + self.gap_s
        return float(offset)

    @property
    def frame_s(self) -> float:
        return self.data_start + self.n_units * self.unit_s + self.tail_s

    @property
    def total_s(self) -> float:
        return self.frame_s * self.repeats

    @property
    def max_id(self) -> int:
        return (1 << self.id_bits) - 1

    # --------------------------------------------------------------- encoding

    def check_id(self, beacon_id: int) -> int:
        beacon_id = int(beacon_id)
        if not 0 <= beacon_id <= self.max_id:
            raise ValueError(f"ID must be in [0, {self.max_id}] for {self.id_bits} bits")
        return beacon_id

    def encode(self, beacon_id: int) -> list[int]:
        """Return the payload units (FSK symbols or PN bits), checksum included."""
        beacon_id = self.check_id(beacon_id)
        bps = self.bits_per_symbol
        n = self.n_data_units
        mask = (1 << bps) - 1
        total_bits = n * bps
        data = [(beacon_id >> (total_bits - bps * (k + 1))) & mask for k in range(n)]
        return data + self._checksum_units(data)

    def _checksum_units(self, data: list[int]) -> list[int]:
        if not self.checksum:
            return []
        if self.scheme == "fsk":
            return [sum(data) % len(self.freqs)]
        pop = sum(data) % 4
        return [(pop >> 1) & 1, pop & 1]

    def decode_units(self, units: list[int]) -> tuple[int, bool | None]:
        """Rebuild (ID, checksum_ok) from decoded payload units.

        ``checksum_ok`` is None when the config has no checksum.
        """
        bps = self.bits_per_symbol
        data = list(units[: self.n_data_units])
        value = 0
        for u in data:
            value = (value << bps) | (int(u) & ((1 << bps) - 1))
        value &= self.max_id
        if not self.checksum:
            return value, None
        expected = self._checksum_units(data)
        received = list(units[self.n_data_units : self.n_units])
        return value, expected == received

    # --------------------------------------------------------------- waveform

    def segments(self, beacon_id: int | None = None) -> list[Segment]:
        """Frame layout (relative to frame start), with unit values if ID given."""
        units = self.encode(beacon_id) if beacon_id is not None else None
        segs: list[Segment] = []
        t = 0.0
        if self.lead_s > 0:
            segs.append(Segment("lead", t, t + self.lead_s))
        t += self.lead_s
        if self.preamble:
            segs.append(Segment("lock", t, t + self.lock_s))
            t += self.lock_s
            if self.gap_s > 0:
                segs.append(Segment("gap", t, t + self.gap_s))
            t += self.gap_s
        for k in range(self.n_units):
            kind = "data" if k < self.n_data_units else "check"
            value = units[k] if units is not None else None
            segs.append(Segment(kind, t, t + self.unit_s, index=k, value=value))
            t += self.unit_s
        if self.tail_s > 0:
            segs.append(Segment("tail", t, t + self.tail_s))
        return segs

    def unit_window(self, k: int) -> tuple[float, float]:
        """Analysis window of payload unit k, relative to the frame start."""
        start = self.data_start + k * self.unit_s
        end = start + self.unit_s
        if self.scheme == "fsk":
            return start + self.margin_s, end - self.margin_s
        return start, end

    def pn_template(self, t_rel: np.ndarray) -> np.ndarray:
        """Unit-amplitude PN chip waveform for one bit, ``t_rel`` in [0, unit_s)."""
        chips = pn_sequence(self.pn_length)
        tc = 1.0 / self.chip_rate
        idx = np.floor(t_rel / tc).astype(int)
        valid = (idx >= 0) & (idx < self.pn_length)
        out = np.zeros_like(t_rel, dtype=float)
        phase = (t_rel - idx * tc) / tc
        out[valid] = chips[idx[valid]] * np.sin(np.pi * phase[valid])
        return out

    def frame_waveform(self, t_rel: np.ndarray, beacon_id: int) -> np.ndarray:
        """Gain g(t) for one frame, ``t_rel`` relative to the frame start."""
        t_rel = np.asarray(t_rel, dtype=float)
        g = np.zeros_like(t_rel)
        units = self.encode(beacon_id)
        if self.preamble:
            m = (t_rel >= self.lock_start) & (t_rel < self.lock_start + self.lock_s)
            g[m] = self.effective_lock_amplitude * np.sin(
                2 * np.pi * self.lock_freq * (t_rel[m] - self.lock_start)
            )
        for k, value in enumerate(units):
            u0 = self.data_start + k * self.unit_s
            m = (t_rel >= u0) & (t_rel < u0 + self.unit_s)
            if not m.any():
                continue
            if self.scheme == "fsk":
                f = self.freqs[value]
                g[m] = self.amplitude * np.sin(2 * np.pi * f * (t_rel[m] - u0))
            else:
                sign = 1.0 if value else -1.0
                g[m] = self.amplitude * sign * self.pn_template(t_rel[m] - u0)
        return g

    def waveform(self, t: np.ndarray, beacon_id: int) -> np.ndarray:
        """Gain g(t) over the full (repeated) beacon, ``t`` from beacon start."""
        t = np.asarray(t, dtype=float)
        g = np.zeros_like(t)
        inside = (t >= 0) & (t < self.total_s)
        if inside.any():
            g[inside] = self.frame_waveform(np.mod(t[inside], self.frame_s), beacon_id)
        return g

    def summary(self) -> dict[str, Any]:
        """Human-oriented summary used by the UI."""
        return {
            "scheme": self.scheme,
            "amplitude_pct": round(self.amplitude * 100, 3),
            "lock_amplitude_pct": round(self.effective_lock_amplitude * 100, 3)
            if self.preamble
            else None,
            "id_bits": self.id_bits,
            "n_units": self.n_units,
            "unit_s": round(self.unit_s, 3),
            "frame_s": round(self.frame_s, 3),
            "total_s": round(self.total_s, 3),
            "data_start_s": round(self.data_start, 3),
            "bitrate_bps": round(self.id_bits / self.frame_s, 4),
        }
