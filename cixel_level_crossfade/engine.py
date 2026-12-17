"""Pure-NumPy level-aware asymmetric crossfade DSP engine (cixel_level_crossfade)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from .config import CrossfadeConfig

_MIN_LINEAR = 1e-12


def db_to_linear(db: float) -> float:
    """Convert decibels to linear amplitude."""
    return float(10.0 ** (db / 20.0))


def linear_to_db(linear: float) -> float:
    """Convert linear amplitude to decibels."""
    return 20.0 * math.log10(max(float(linear), _MIN_LINEAR))


@dataclass(slots=True)
class CixelTransitionPlan:
    """Exact frame- and second-level transition plan for one track boundary."""

    sample_rate: int
    total_out_frames: int
    # Outgoing track breakdown: [0 .. pre_frames) untouched | [pre_frames .. usable_out_frames) fade out | [usable_out_frames ..) trimmed silence
    pre_frames: int
    overlap_frames: int
    usable_out_frames: int
    trailing_silence_frames: int
    # Incoming track breakdown: [0 .. fadein_trim_frames) trimmed silence | [fadein_trim_frames .. +overlap_frames) blended in
    fadein_trim_frames: int
    # Diagnostic telemetry for easy log inspection & ear-tuning
    tail_ref_db: float
    effective_trigger_db: float
    in_peak_db: float
    short_track_bypass: bool = False

    @property
    def pre_seconds(self) -> float:
        return self.pre_frames / self.sample_rate

    @property
    def overlap_seconds(self) -> float:
        return self.overlap_frames / self.sample_rate

    @property
    def trailing_silence_seconds(self) -> float:
        return self.trailing_silence_frames / self.sample_rate

    @property
    def fadein_trim_seconds(self) -> float:
        return self.fadein_trim_frames / self.sample_rate


def _array_peak(samples: npt.NDArray[np.float32]) -> float:
    """Global maximum absolute amplitude with zero temporary allocations."""
    if samples.size == 0:
        return 0.0
    return max(-float(samples.min()), float(samples.max()))


def _mono_abs_peak(samples: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
    """Per-frame max absolute amplitude across channels."""
    if samples.ndim == 1:
        return np.abs(samples)
    return np.max(np.abs(samples), axis=1)


def _windowed_rms(
    samples: npt.NDArray[np.float32],
    window_frames: int,
    hop_frames: int,
) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.int64]]:
    """
    Compute sliding RMS envelope in O(N) using hop-block energy accumulation.

    Returns ``(rms_values, window_center_frame_indices)``.
    """
    n_frames = int(samples.shape[0])
    if n_frames == 0:
        return np.empty(0, dtype=np.float32), np.empty(0, dtype=np.int64)

    win = max(1, min(window_frames, n_frames))
    hop = max(1, hop_frames)
    channels = 1 if samples.ndim == 1 else int(samples.shape[1])

    if win % hop == 0 and n_frames >= win:
        k = win // hop
        n_hops = n_frames // hop
        block_width = hop * channels
        blocks = samples[: n_hops * hop].reshape(n_hops, block_width)
        hop_energy = np.einsum("ij,ij->i", blocks, blocks).astype(np.float64)
        csum = np.empty(n_hops + 1, dtype=np.float64)
        csum[0] = 0.0
        np.cumsum(hop_energy, out=csum[1:])
        mean_sq = np.maximum(0.0, (csum[k:] - csum[:-k]) / float(win * channels))
        rms = np.sqrt(mean_sq).astype(np.float32)
        centers = np.arange(0, n_hops - k + 1, dtype=np.int64) * hop + (win // 2)
        return rms, centers

    csum = np.empty(n_frames + 1, dtype=np.float64)
    csum[0] = 0.0
    chunk_frames = 65536
    acc = 0.0
    for start in range(0, n_frames, chunk_frames):
        end = min(n_frames, start + chunk_frames)
        blk = samples[start:end]
        sq = (
            np.square(blk).astype(np.float64)
            if blk.ndim == 1
            else np.mean(np.square(blk), axis=1, dtype=np.float64)
        )
        np.cumsum(sq, out=csum[start + 1 : end + 1])
        if acc != 0.0:
            csum[start + 1 : end + 1] += acc
        acc = float(csum[end])

    starts = np.arange(0, n_frames - win + 1, hop, dtype=np.int64)
    if starts.size == 0:
        starts = np.array([0], dtype=np.int64)
    ends = starts + win
    mean_sq = np.maximum(0.0, (csum[ends] - csum[starts]) / float(win))
    rms = np.sqrt(mean_sq).astype(np.float32)
    centers = starts + (win // 2)
    return rms, centers


def detect_trailing_silence_cut(
    tail_samples: npt.NDArray[np.float32],
    sample_rate: int,
    cfg: CrossfadeConfig,
) -> int:
    """
    Return the frame index where audible outgoing audio ends (Gap Killer Fall).

    Scans backward in L1-friendly blocks using peak amplitude so quiet reverb tails are
    preserved down to ``cfg.trim_fall_db`` while dead digital silence is removed.
    In ``peak_relative`` mode, lowers the silence floor proportionally on quieter
    or volume-normalized tracks (clamped at -64 dBFS) so soft ballad endings aren't
    chopped prematurely.
    """
    n_frames = int(tail_samples.shape[0])
    if not cfg.trim_fall_enabled or n_frames == 0:
        return n_frames

    abs_thresh = db_to_linear(cfg.trim_fall_db)
    if cfg.level_reference == "peak_relative":
        tail_peak = _array_peak(tail_samples)
        if tail_peak > _MIN_LINEAR:
            threshold = max(db_to_linear(-64.0), min(abs_thresh, tail_peak * abs_thresh))
        else:
            threshold = abs_thresh
    else:
        threshold = abs_thresh

    block = max(1, int(round(sample_rate * 0.100)))  # 100 ms L1-friendly blocks
    n_blocks = math.ceil(n_frames / block)

    for b in range(n_blocks - 1, -1, -1):
        start = b * block
        end = min(n_frames, start + block)
        chunk = tail_samples[start:end]
        if _array_peak(chunk) >= threshold:
            above = np.flatnonzero(_mono_abs_peak(chunk) >= threshold)
            last_audible = start + int(above[-1]) + 1
            pad = int(round(sample_rate * (cfg.smooth_ms / 1000.0)))
            return min(n_frames, last_audible + pad)

    return 0


# Content above this level that lasts at least this long before the first loud hit is
# treated as part of the intro and never trimmed by Gap Killer Rise.
_INTRO_GUARD_FLOOR_DB = -50.0
_INTRO_GUARD_MIN_MS = 250.0


def _first_sustained_frame(
    samples: npt.NDArray[np.float32], floor: float, min_frames: int
) -> int | None:
    """
    Return the start of the first run that stays above ``floor`` for ``min_frames``.

    Uses ~10 ms peak blocks so waveform zero-crossings and short dips don't break a run.
    """
    block = max(1, min_frames // 25)  # ~10 ms at the 250 ms default
    n_blocks = int(samples.shape[0]) // block
    if n_blocks == 0:
        return None
    channels = 1 if samples.ndim == 1 else int(samples.shape[1])
    blocks = samples[: n_blocks * block].reshape(n_blocks, block * channels)
    block_peaks = np.maximum(-blocks.min(axis=1), blocks.max(axis=1))
    need = max(1, math.ceil(min_frames / block))
    run = 0
    for i, loud in enumerate((block_peaks >= floor).tolist()):
        run = run + 1 if loud else 0
        if run >= need:
            return (i - need + 1) * block
    return None


def analyze_incoming_head(
    head_samples: npt.NDArray[np.float32],
    sample_rate: int,
    cfg: CrossfadeConfig,
) -> tuple[float, float]:
    """
    Measure leading silence duration (seconds) on the incoming track (Gap Killer Rise).

    Returns ``(trim_seconds, head_peak_db)``.
    Uses peak-relative clamping in ``peak_relative`` mode so quiet acoustic intros on
    volume-normalized tracks aren't accidentally clipped.
    """
    n_frames = int(head_samples.shape[0])
    if n_frames == 0:
        return 0.0, -120.0

    head_peak = _array_peak(head_samples)
    head_peak_db = linear_to_db(head_peak)

    if not cfg.trim_rise_enabled or cfg.max_in_trim_sec <= 0.0:
        return 0.0, head_peak_db

    abs_thresh = db_to_linear(cfg.trim_rise_db)
    if cfg.level_reference == "peak_relative" and head_peak > _MIN_LINEAR:
        # Never raise the silence threshold above the absolute configured floor,
        # and lower it proportionally for soft/normalized intros (down to -52 dBFS).
        rel_thresh = head_peak * abs_thresh
        threshold = max(db_to_linear(-52.0), min(abs_thresh, rel_thresh))
    else:
        threshold = abs_thresh

    max_trim_frames = min(n_frames, int(round(sample_rate * cfg.max_in_trim_sec)))
    block = max(1, int(round(sample_rate * 0.100)))
    first_audible: int | None = None
    for start in range(0, max_trim_frames, block):
        end = min(max_trim_frames, start + block)
        chunk = head_samples[start:end]
        if _array_peak(chunk) >= threshold:
            above = np.flatnonzero(_mono_abs_peak(chunk) >= threshold)
            first_audible = start + int(above[0])
            break

    if first_audible is None:
        # Entire inspected prefix stayed below threshold (e.g. long ambient intro):
        # if it's truly dead digital silence (<-55 dBFS), trim up to max_in_trim_sec;
        # if there is audible soft music in it, don't chop the intro!
        if head_peak < db_to_linear(-55.0):
            return max_trim_frames / sample_rate, head_peak_db
        return 0.0, head_peak_db

    # Intro guard: a soft intro (guitar, pad, piano) can sit below the threshold and then
    # get mistaken for silence once a loud first hit raises it. If anything before the
    # first hit stays above the true-silence floor for long enough, it is music: stop the
    # trim where that sustained content begins.
    guard_frames = max(1, int(round(sample_rate * (_INTRO_GUARD_MIN_MS / 1000.0))))
    if first_audible >= guard_frames:
        sustained = _first_sustained_frame(
            head_samples[:first_audible], db_to_linear(_INTRO_GUARD_FLOOR_DB), guard_frames
        )
        if sustained is not None:
            first_audible = sustained

    # Step back by smooth_ms so the micro-ramp lands cleanly right before the first transient
    pre_roll = int(round(sample_rate * (cfg.smooth_ms / 1000.0)))
    cut_frame = max(0, first_audible - pre_roll)
    return cut_frame / sample_rate, head_peak_db


def plan_transition(
    tail_samples: npt.NDArray[np.float32],
    sample_rate: int,
    cfg: CrossfadeConfig,
    *,
    max_fade_in_frames: int,
    fadein_trim_seconds: float = 0.0,
    in_peak_db: float = 0.0,
    out_track_duration_sec: float | None = None,
    in_track_duration_sec: float | None = None,
) -> CixelTransitionPlan:
    """
    Compute the exact level-aware transition cue points for one track boundary.

    Scans backward from the Gap-Killer-trimmed end of the outgoing tail to find
    the last RMS window above the trigger threshold. Cold endings keep overlap near
    zero (no stepping on vocals/hits); long fade-outs overlap smoothly.
    """
    total_out = tail_samples.shape[0]
    usable_out = detect_trailing_silence_cut(tail_samples, sample_rate, cfg)
    trailing_silence = total_out - usable_out

    fadein_trim_frames = min(
        max(0, int(round(fadein_trim_seconds * sample_rate))),
        max(0, max_fade_in_frames),
    )

    # Short-track guard (e.g. skits/interludes < 30s): apply Gap Killer only, zero overlap
    short_track = False
    if cfg.min_track_duration_sec > 0.0:
        if out_track_duration_sec is not None and out_track_duration_sec < cfg.min_track_duration_sec:
            short_track = True
        if in_track_duration_sec is not None and in_track_duration_sec < cfg.min_track_duration_sec:
            short_track = True

    if usable_out == 0 or not cfg.auto_mix or short_track or cfg.max_overlap_sec <= 0.0:
        return CixelTransitionPlan(
            sample_rate=sample_rate,
            total_out_frames=total_out,
            pre_frames=usable_out,
            overlap_frames=0,
            usable_out_frames=usable_out,
            trailing_silence_frames=trailing_silence,
            fadein_trim_frames=fadein_trim_frames,
            tail_ref_db=-120.0,
            effective_trigger_db=cfg.trigger_db,
            in_peak_db=in_peak_db,
            short_track_bypass=short_track,
        )

    usable_audio = tail_samples[:usable_out]
    win_frames = max(1, int(round(sample_rate * (cfg.envelope_window_ms / 1000.0))))
    hop_frames = max(1, int(round(sample_rate * (cfg.envelope_hop_ms / 1000.0))))
    rms, centers = _windowed_rms(usable_audio, win_frames, hop_frames)

    if rms.size == 0:
        return CixelTransitionPlan(
            sample_rate=sample_rate,
            total_out_frames=total_out,
            pre_frames=usable_out,
            overlap_frames=0,
            usable_out_frames=usable_out,
            trailing_silence_frames=trailing_silence,
            fadein_trim_frames=fadein_trim_frames,
            tail_ref_db=-120.0,
            effective_trigger_db=cfg.trigger_db,
            in_peak_db=in_peak_db,
        )

    # Reference loudness of this outgoing tail (ignoring pure silence frames)
    noise_floor = db_to_linear(cfg.trim_fall_db)
    audible_rms = rms[rms >= noise_floor]
    if audible_rms.size == 0:
        tail_ref_lin = float(np.max(rms))
    else:
        pct = min(100.0, max(50.0, cfg.tail_reference_percentile))
        tail_ref_lin = float(np.percentile(audible_rms, pct))
    tail_ref_db = linear_to_db(tail_ref_lin)

    if cfg.level_reference == "peak_relative":
        # Match detect_trailing_silence_cut's peak-relative silence floor (clamped at -64 dBFS)
        effective_floor_db = max(-64.0, min(cfg.trim_fall_db, tail_ref_db + cfg.trim_fall_db))
        effective_trigger_db = max(effective_floor_db, tail_ref_db + cfg.trigger_db)
        trigger_lin = db_to_linear(effective_trigger_db)
    else:
        effective_trigger_db = max(cfg.trim_fall_db, cfg.trigger_db)
        trigger_lin = db_to_linear(effective_trigger_db)

    # Scan BACKWARD from the trimmed end to find the LAST point where outgoing energy
    # is still >= trigger_lin. Everything after that point is the fade-out overlap.
    above = np.flatnonzero(rms >= trigger_lin)
    if above.size == 0:
        # Entire tail is already below trigger threshold -> start overlap at beginning of tail
        cue_frame = 0
    else:
        last_idx = int(above[-1])
        # Use window end (center + win/2) as the cue point so we don't step on the last loud beat
        cue_frame = min(usable_out, int(centers[last_idx]) + (win_frames // 2))

    raw_overlap = usable_out - cue_frame

    # Clamp overlap to configured [min_overlap, max_overlap] and available incoming audio
    min_ov = int(round(cfg.min_overlap_sec * sample_rate))
    max_ov = int(round(cfg.max_overlap_sec * sample_rate))
    avail_in = max(0, max_fade_in_frames - fadein_trim_frames)

    overlap_frames = max(min_ov, raw_overlap)
    overlap_frames = min(overlap_frames, max_ov, usable_out, avail_in)
    overlap_frames = max(0, overlap_frames)
    pre_frames = usable_out - overlap_frames

    return CixelTransitionPlan(
        sample_rate=sample_rate,
        total_out_frames=total_out,
        pre_frames=pre_frames,
        overlap_frames=overlap_frames,
        usable_out_frames=usable_out,
        trailing_silence_frames=trailing_silence,
        fadein_trim_frames=fadein_trim_frames,
        tail_ref_db=tail_ref_db,
        effective_trigger_db=effective_trigger_db,
        in_peak_db=in_peak_db,
        short_track_bypass=False,
    )


def build_fade_out_curve(
    num_frames: int,
    cfg: CrossfadeConfig,
    sample_rate: int,
) -> npt.NDArray[np.float32]:
    """
    Build per-frame gain envelope for the outgoing track across the overlap window.

    Matches asymmetric broadcast behavior:
      - ``fade_out_time_pct == 100`` -> ramp from 1.0 to ``fade_out_end_level`` across entire overlap
      - ``fade_out_curve == 2.0``    -> quadratic ramp-down ``(1 - u) ** 2.0``
      - ``fade_out_time_pct == 0``   -> hold at 1.0 and apply anti-click micro-ramp at end
    """
    if num_frames <= 0:
        return np.empty(0, dtype=np.float32)

    frac = min(1.0, max(0.0, cfg.fade_out_time_pct / 100.0))
    end_lvl = min(1.0, max(0.0, cfg.fade_out_end_level))
    curve_exp = max(0.1, cfg.fade_out_curve)

    fade_frames = int(round(num_frames * frac))
    if fade_frames <= 1:
        # Hold full level with a tiny anti-click tail ramp
        gain = np.ones(num_frames, dtype=np.float32)
        smooth_n = min(num_frames, max(1, int(round(sample_rate * (cfg.smooth_ms / 1000.0)))))
        gain[-smooth_n:] = np.linspace(1.0, end_lvl, smooth_n, dtype=np.float32)
        return gain

    hold_frames = num_frames - fade_frames
    if curve_exp == 1.0:
        ramp = np.linspace(1.0, end_lvl, fade_frames, dtype=np.float32)
    else:
        ramp = np.linspace(1.0, 0.0, fade_frames, dtype=np.float32)
        if curve_exp == 2.0:
            ramp *= ramp
        else:
            np.power(ramp, np.float32(curve_exp), out=ramp)
        if end_lvl > 0.0:
            ramp *= np.float32(1.0 - end_lvl)
            ramp += np.float32(end_lvl)

    if hold_frames > 0:
        out = np.empty(num_frames, dtype=np.float32)
        out[:hold_frames] = 1.0
        out[hold_frames:] = ramp
        return out
    return ramp


def build_fade_in_curve(
    num_frames: int,
    cfg: CrossfadeConfig,
    sample_rate: int,
    *,
    apply_cut_smoothing: bool = False,
) -> npt.NDArray[np.float32]:
    """
    Build per-frame gain envelope for the incoming track across the overlap window.

    When ``fade_in_time_pct == 0`` (radio default), the incoming track punches in
    immediately at 100% volume (with an optional ``smooth_ms`` anti-click micro-ramp if
    Gap Killer sliced into leading audio).
    """
    if num_frames <= 0:
        return np.empty(0, dtype=np.float32)

    frac = min(1.0, max(0.0, cfg.fade_in_time_pct / 100.0))
    start_lvl = min(1.0, max(0.0, cfg.fade_in_start_level))
    curve_exp = max(0.1, cfg.fade_in_curve)

    fade_frames = int(round(num_frames * frac))
    if fade_frames <= 1:
        gain = np.ones(num_frames, dtype=np.float32)
        if apply_cut_smoothing and cfg.smooth_ms > 0.0:
            smooth_n = min(num_frames, max(1, int(round(sample_rate * (cfg.smooth_ms / 1000.0)))))
            gain[:smooth_n] = np.linspace(0.0, 1.0, smooth_n, dtype=np.float32)
        return gain

    if curve_exp == 1.0:
        ramp = np.linspace(start_lvl, 1.0, fade_frames, dtype=np.float32)
    else:
        ramp = np.linspace(0.0, 1.0, fade_frames, dtype=np.float32)
        if curve_exp == 2.0:
            ramp *= ramp
        else:
            np.power(ramp, np.float32(curve_exp), out=ramp)
        if start_lvl > 0.0:
            ramp *= np.float32(1.0 - start_lvl)
            ramp += np.float32(start_lvl)

    tail_frames = num_frames - fade_frames
    if tail_frames > 0:
        out = np.empty(num_frames, dtype=np.float32)
        out[:fade_frames] = ramp
        out[fade_frames:] = 1.0
        return out
    return ramp


def soft_limit(
    samples: npt.NDArray[np.float32],
    knee: float = 0.95,
    ceiling: float = 0.999,
    *,
    in_place: bool = False,
) -> npt.NDArray[np.float32]:
    """
    Transparent soft-clipper: identity below ``knee``, smooth tanh roll-off in ``[knee, ceiling]``.

    Prevents harsh digital clipping and inter-sample overs if an incoming transient
    hits during an overlap while keeping audio below ``knee`` bit-transparent.
    """
    if samples.size == 0 or _array_peak(samples) <= knee:
        return samples
    out = samples if in_place else samples.copy()
    mask = (out > knee) | (out < -knee)
    hot = out[mask]
    knee32 = np.float32(knee)
    headroom32 = np.float32(ceiling - knee)
    limited = knee32 + headroom32 * np.tanh((np.abs(hot) - knee32) / headroom32)
    out[mask] = np.copysign(limited, hot)
    return out


def apply_micro_ramp_out(
    samples: npt.NDArray[np.float32],
    sample_rate: int,
    smooth_ms: float,
) -> npt.NDArray[np.float32]:
    """Apply a tiny anti-click ramp-out at the end of a trimmed audio slice."""
    n_frames = samples.shape[0]
    if n_frames == 0 or smooth_ms <= 0.0:
        return samples
    smooth_n = min(n_frames, max(1, int(round(sample_rate * (smooth_ms / 1000.0)))))
    out = samples.copy()
    ramp = np.linspace(1.0, 0.0, smooth_n, dtype=np.float32)[:, np.newaxis]
    out[-smooth_n:] *= ramp
    return out


def apply_micro_ramp_in(
    samples: npt.NDArray[np.float32],
    sample_rate: int,
    smooth_ms: float,
) -> npt.NDArray[np.float32]:
    """Apply a tiny anti-click ramp-in at the start of a trimmed audio slice."""
    n_frames = samples.shape[0]
    if n_frames == 0 or smooth_ms <= 0.0:
        return samples
    smooth_n = min(n_frames, max(1, int(round(sample_rate * (smooth_ms / 1000.0)))))
    out = samples.copy()
    ramp = np.linspace(0.0, 1.0, smooth_n, dtype=np.float32)[:, np.newaxis]
    out[:smooth_n] *= ramp
    return out


def mix_overlap_slice(
    out_overlap: npt.NDArray[np.float32],
    in_overlap: npt.NDArray[np.float32],
    out_gain: npt.NDArray[np.float32],
    in_gain: npt.NDArray[np.float32],
    *,
    use_soft_clip: bool = True,
) -> npt.NDArray[np.float32]:
    """Blend one aligned chunk of the overlap using precomputed gain slices."""
    mixed = np.multiply(out_overlap, out_gain[:, np.newaxis])
    mixed += in_overlap * in_gain[:, np.newaxis]
    if use_soft_clip:
        soft_limit(mixed, in_place=True)
    return mixed.astype(np.float32, copy=False)


def mix_arrays(
    out_samples: npt.NDArray[np.float32],
    in_samples: npt.NDArray[np.float32],
    sample_rate: int,
    cfg: CrossfadeConfig,
    *,
    out_track_duration_sec: float | None = None,
    in_track_duration_sec: float | None = None,
    tail_window_sec: float | None = None,
) -> tuple[npt.NDArray[np.float32], CixelTransitionPlan]:
    """
    Offline helper: mix two complete (or partial) float32 tracks using cixel_level_crossfade.

    Returns ``(combined_audio, transition_plan)``. Great for local auditioning & unit tests.
    """
    window_sec = cfg.lookahead_sec if tail_window_sec is None else tail_window_sec
    tail_frames = min(out_samples.shape[0], int(round(window_sec * sample_rate)))
    body_out = out_samples[:-tail_frames] if tail_frames < out_samples.shape[0] else out_samples[:0]
    tail_out = out_samples[-tail_frames:] if tail_frames > 0 else out_samples[:0]

    inspect_in_frames = min(in_samples.shape[0], int(round((cfg.max_in_trim_sec + 2.0) * sample_rate)))
    fadein_trim_sec, in_peak_db = analyze_incoming_head(in_samples[:inspect_in_frames], sample_rate, cfg)

    plan = plan_transition(
        tail_out,
        sample_rate,
        cfg,
        max_fade_in_frames=in_samples.shape[0],
        fadein_trim_seconds=fadein_trim_sec,
        in_peak_db=in_peak_db,
        out_track_duration_sec=out_track_duration_sec,
        in_track_duration_sec=in_track_duration_sec,
    )

    pre_tail = tail_out[: plan.pre_frames]
    in_trimmed = in_samples[plan.fadein_trim_frames :]

    if plan.overlap_frames == 0:
        if plan.trailing_silence_frames > 0 and pre_tail.shape[0] > 0:
            pre_tail = apply_micro_ramp_out(pre_tail, sample_rate, cfg.smooth_ms)
        if plan.fadein_trim_frames > 0 and in_trimmed.shape[0] > 0:
            in_trimmed = apply_micro_ramp_in(in_trimmed, sample_rate, cfg.smooth_ms)
        combined = np.concatenate([body_out, pre_tail, in_trimmed], axis=0)
        return combined, plan

    ov = plan.overlap_frames
    out_ov = tail_out[plan.pre_frames : plan.pre_frames + ov]
    in_ov = in_trimmed[:ov]
    in_post = in_trimmed[ov:]

    g_out = build_fade_out_curve(ov, cfg, sample_rate)
    g_in = build_fade_in_curve(
        ov,
        cfg,
        sample_rate,
        apply_cut_smoothing=(plan.fadein_trim_frames > 0),
    )
    blended = mix_overlap_slice(out_ov, in_ov, g_out, g_in, use_soft_clip=cfg.soft_clip)
    combined = np.concatenate([body_out, pre_tail, blended, in_post], axis=0)
    return combined, plan
