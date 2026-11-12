"""Live decoder for frame-based luminance codes (OOK, PAM, RGBW...).

The image transmitter sends its frame *schedule* when a transmission starts:
one entry per frame with its duration and its nominal luminance level. The
decoder knows the timing and the codebook (which levels exist and which
symbol each level stands for), but not which frame carries which symbol:

1. for every finished frame, average the raw lux of the samples falling in
   the middle of the frame window (shifted by the estimated latency);
2. cluster all frame means into K groups (K = number of distinct levels,
   1-D k-means), sort the clusters by lux and map them to the sorted levels;
3. estimate the display + sensor latency blindly, as the shift that best
   separates the clusters.

Decisions are recomputed as more frames arrive, so early frames improve once
the clusters are well estimated. With frames shorter than ~2 sensor periods
(~0.36 s, i.e. > ~2.8 fps) a frame holds at most one sample: the state then
carries a warning.
"""

from __future__ import annotations

import collections
from typing import Any, ClassVar

import numpy as np

from receivers.base import BaseDecoder, DecodingResult, ProcessedSample

MAX_LATENCY_S = 0.8
LATENCY_STEP_S = 0.04
MAX_FRAMES_KEPT = 2000


def _kmeans_1d(values: np.ndarray, k: int, iters: int = 25) -> np.ndarray:
    """Sorted cluster centers of 1-D values."""
    if values.size == 0:
        return np.zeros(k)
    centers = np.quantile(values, (np.arange(k) + 0.5) / k)
    for _ in range(iters):
        labels = np.argmin(np.abs(values[:, None] - centers[None, :]), axis=1)
        new = np.array([values[labels == j].mean() if np.any(labels == j) else centers[j]
                        for j in range(k)])
        if np.allclose(new, centers):
            break
        centers = new
    return np.sort(centers)


def _separation(values: np.ndarray, k: int) -> float:
    """Between-cluster / total variance (1 = perfectly separated levels)."""
    if values.size < k + 1 or np.var(values) <= 0:
        return 0.0
    centers = _kmeans_1d(values, k)
    labels = np.argmin(np.abs(values[:, None] - centers[None, :]), axis=1)
    within = sum(np.sum((values[labels == j] - centers[j]) ** 2) for j in range(k))
    total = np.sum((values - values.mean()) ** 2)
    return float(1.0 - within / total)


class LevelDecoder(BaseDecoder):
    """Blind level-clustering decoder for OOK / PAM / color frame sequences."""

    parameters_schema: ClassVar[dict[str, Any]] = {
        "schedule": {"type": "list", "default": None,
                     "description": "[{d: seconds, level: 0..1, symbol: str, tag: str}, ...]"},
        "start_ts": {"type": "float", "default": None,
                     "description": "Host time of frame 0 (set by the transmitter)"},
        "loop": {"type": "bool", "default": True, "description": "Schedule repeats"},
        "generator_id": {"type": "str", "default": None, "description": "Source generator"},
    }

    def __init__(
        self,
        schedule: list[dict[str, Any]] | None = None,
        start_ts: float | None = None,
        loop: bool = True,
        generator_id: str | None = None,
    ) -> None:
        self.schedule = list(schedule or [])
        self.loop = bool(loop)
        self.generator_id = generator_id
        self.durations = np.array([float(f.get("d", 0.2)) for f in self.schedule])
        self.starts = np.concatenate([[0.0], np.cumsum(self.durations)[:-1]]) if self.schedule else np.zeros(0)
        self.period = float(self.durations.sum()) if self.schedule else 0.0
        levels = sorted({round(float(f.get("level", 0.0)), 4) for f in self.schedule})
        self.levels = levels
        # codebook: level -> symbol label (first symbol seen for that level)
        self.level_symbol: dict[float, str] = {}
        for f in self.schedule:
            self.level_symbol.setdefault(round(float(f.get("level", 0.0)), 4), str(f.get("symbol", "")))
        self.initial_start_ts = start_ts
        self.reset()

    @property
    def id(self) -> str:
        return "level"

    @property
    def name(self) -> str:
        return "Luminance levels (OOK / PAM / color)"

    @property
    def description(self) -> str:
        return ("Per-frame lux averaging, blind 1-D k-means over the frame means, "
                "blind latency estimation. Needs the transmitter frame schedule.")

    def reset(self) -> None:
        self._t: collections.deque[float] = collections.deque()
        self._x: collections.deque[float] = collections.deque()
        self.start_ts: float | None = None
        self.next_frame = 0  # absolute frame counter (cycle * N + index)
        self.frames_done = 0
        self.latency = 0.25
        self.centers: np.ndarray | None = None
        self.separation = 0.0
        # once calibrated, every new decision is final (never re-decided)
        self.calibrated = False
        self.decisions: list[dict[str, Any]] = []
        self.now: float | None = None
        if self.initial_start_ts is not None:
            self.set_start_ts(self.initial_start_ts)

    def set_start_ts(self, start_ts: float | None) -> None:
        """(Re)anchor frame 0; previous decisions are kept for statistics."""
        self.start_ts = None if start_ts is None else float(start_ts)
        self.next_frame = 0
        # resume after a pause: frames that ended before now were already played
        if self.start_ts is not None and self.now is not None and self.schedule:
            while self.next_frame < len(self.schedule):
                _, e, _ = self._frame_window(self.next_frame)
                if e > self.now:
                    break
                self.next_frame += 1

    # ------------------------------------------------------------ geometry

    def _frame_window(self, k: int) -> tuple[float, float, int]:
        n = len(self.schedule)
        cycle, i = divmod(k, n)
        s = self.start_ts + cycle * self.period + self.starts[i]
        return s, s + self.durations[i], i

    def _frame_mean(self, t: np.ndarray, x: np.ndarray, s: float, e: float,
                    latency: float) -> tuple[float | None, int]:
        d = e - s
        a, b = s + latency + 0.2 * d, e + latency - 0.2 * d
        m = (t >= a) & (t < b)
        if m.any():
            return float(x[m].mean()), int(m.sum())
        # frame shorter than the sensor period: nearest sample to the center
        if t.size == 0:
            return None, 0
        c = 0.5 * (s + e) + latency
        j = int(np.argmin(np.abs(t - c)))
        if abs(t[j] - c) > max(d, 0.25):
            return None, 0
        return float(x[j]), 0

    # ------------------------------------------------------------- process

    def process_sample(self, sample: ProcessedSample) -> DecodingResult | None:
        now = float(sample.ts)
        self.now = now
        self._t.append(now)
        self._x.append(float(sample.raw_lux))
        horizon = max(60.0, 3 * self.period + 10.0)
        while self._t and self._t[0] < now - horizon:
            self._t.popleft()
            self._x.popleft()
        if self.start_ts is None or not self.schedule:
            return None

        new_frames = []
        n = len(self.schedule)
        while True:
            if not self.loop and self.next_frame >= n:
                break
            s, e, i = self._frame_window(self.next_frame)
            if now < e + MAX_LATENCY_S + 0.1:
                break
            new_frames.append((self.next_frame, s, e, i))
            self.next_frame += 1
        if not new_frames:
            return None

        for k, s, e, i in new_frames:
            f = self.schedule[i]
            self.decisions.append({
                "k": k, "i": i, "s": s, "e": e,
                "sent_level": round(float(f.get("level", 0.0)), 4),
                "sent": str(f.get("symbol", "")), "tag": f.get("tag"),
            })
        if len(self.decisions) > MAX_FRAMES_KEPT:
            drop = len(self.decisions) - MAX_FRAMES_KEPT
            self.decisions = self.decisions[drop:]
        self._redecide()
        self.frames_done += len(new_frames)
        last = self.decisions[-1]
        return DecodingResult(
            symbol=last.get("decoded"),
            confidence=float(self.separation),
            metadata={"event": "frame", "frame": last.get("i"), "correct": last.get("correct")},
        )

    def _redecide(self) -> None:
        t = np.fromiter(self._t, dtype=float, count=len(self._t))
        x = np.fromiter(self._x, dtype=float, count=len(self._x))
        k = max(1, len(self.levels))
        recent = [d for d in self.decisions if d["s"] >= (t[0] if t.size else 0)]

        def means(lat: float) -> np.ndarray:
            vals = [self._frame_mean(t, x, d["s"], d["e"], lat)[0] for d in recent]
            return np.array([v for v in vals if v is not None])

        # Latency: the shift that best separates the levels. Shifting by a
        # whole frame separates them just as well, so among the near-best
        # shifts keep the one matching the protocol frames whose content is
        # known in advance (guard / preamble / sync, i.e. not the payload).
        if k > 1 and len(recent) >= 2 * k + 2:
            grid = np.arange(0.0, MAX_LATENCY_S + 1e-9, LATENCY_STEP_S)
            seps = np.array([_separation(means(float(lat)), k) for lat in grid])
            near = [float(lat) for lat, sp in zip(grid, seps, strict=True)
                    if sp >= seps.max() - 0.02]
            refs = [d for d in recent if d.get("tag") not in (None, "payload")]
            if refs and len(near) > 1:
                scores = [self._reference_agreement(t, x, refs, lat, _kmeans_1d(means(lat), k))
                          for lat in near]
                best = max(scores)
                self.latency = near[scores.index(best)]
            else:
                self.latency = near[0] if near else self.latency

        vals = []
        for d in recent:
            if not d.get("final"):
                mean, n = self._frame_mean(t, x, d["s"], d["e"], self.latency)
                d["lux"] = None if mean is None else round(mean, 2)
                d["n"] = n
            if d.get("lux") is not None:
                vals.append(d["lux"])
        vals_arr = np.array(vals)
        if vals_arr.size >= k and k > 1:
            self.centers = _kmeans_1d(vals_arr, k)
            self.separation = _separation(vals_arr, k)
        elif vals_arr.size:
            self.centers = np.array([vals_arr.mean()])
        # Calibration phase: enough frames and well separated levels. Until
        # then decisions are provisional and re-decided as estimates improve;
        # afterwards each decision is frozen as soon as it is made.
        if not self.calibrated and vals_arr.size >= max(2 * k + 2, 8) and self.separation >= 0.6:
            self.calibrated = True
        for d in recent:
            if d.get("final"):
                continue
            if d.get("lux") is None or self.centers is None:
                d["decoded"], d["correct"] = None, None
                continue
            j = int(np.argmin(np.abs(self.centers - d["lux"])))
            level = self.levels[min(j, len(self.levels) - 1)] if self.levels else 0.0
            d["decoded_level"] = level
            d["decoded"] = self.level_symbol.get(level, str(j))
            d["correct"] = level == d["sent_level"]
            d["final"] = self.calibrated

    def _reference_agreement(self, t: np.ndarray, x: np.ndarray, refs: list[dict[str, Any]],
                             latency: float, centers: np.ndarray) -> float:
        """Fraction of known protocol frames decoded right with this latency."""
        ok, total = 0, 0
        for d in refs:
            v = self._frame_mean(t, x, d["s"], d["e"], latency)[0]
            if v is None:
                continue
            j = int(np.argmin(np.abs(centers - v)))
            ok += self.levels[min(j, len(self.levels) - 1)] == d["sent_level"]
            total += 1
        return ok / total if total else 0.0

    # --------------------------------------------------------------- state

    def get_state(self) -> dict[str, Any]:
        n = len(self.schedule)
        dur = float(np.median(self.durations)) if n else 0.0
        decided = [d for d in self.decisions if d.get("correct") is not None]
        errors = sum(1 for d in decided if not d["correct"])
        payload = [d for d in decided if d.get("tag") == "payload"]
        # current / last cycle as strings
        cycle = []
        first_k = None
        if n and self.decisions:
            last_k = self.decisions[-1]["k"]
            first_k = last_k - (last_k % n)
            cycle = [d for d in self.decisions if d["k"] >= first_k]
        progress = None
        if self.start_ts is not None and self.now is not None and self.period > 0:
            progress = ((self.now - self.start_ts) % self.period) / self.period
        warning = None
        if dur and dur < 0.36:
            warning = (f"frames last {dur * 1000:.0f} ms, less than 2 sensor periods (~180 ms): "
                       f"at most one sample per frame, decoding may be unreliable (FPS <= 2.5 is safer)")
        return {
            "active": self.start_ts is not None,
            "kind": "level",
            "state": "DECODING" if self.start_ts is not None else "WAITING",
            "generator_id": self.generator_id,
            "n_frames": n,
            "frame_s": round(dur, 3),
            "period_s": round(self.period, 3),
            "levels": self.levels,
            "codebook": {str(k): v for k, v in self.level_symbol.items()},
            "progress": progress,
            "latency_s": round(self.latency, 3),
            "centers_lux": None if self.centers is None else [round(float(c), 2) for c in self.centers],
            "separation": round(self.separation, 3),
            "frames_decided": len(decided),
            "symbol_errors": errors,
            "symbol_error_rate": round(errors / len(decided), 4) if decided else None,
            "payload_errors": sum(1 for d in payload if not d["correct"]),
            "payload_total": len(payload),
            "cycle_start_k": first_k,
            "cycle_complete": bool(n) and len(cycle) == n,
            "calibrated": self.calibrated,
            "cycle": [{"i": d["i"], "sent": d["sent"], "decoded": d.get("decoded"),
                       "final": bool(d.get("final")),
                       "correct": d.get("correct"), "tag": d.get("tag"), "lux": d.get("lux"),
                       "n": d.get("n")} for d in cycle],
            "warning": warning,
        }
