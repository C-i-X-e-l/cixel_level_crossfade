"""Unit tests for cixel_level_crossfade DSP engine, PCM codecs, and live JSON config."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pytest

from cixel_level_crossfade.config import CrossfadeConfig, load_config
from cixel_level_crossfade.engine import (
    analyze_incoming_head,
    build_fade_in_curve,
    build_fade_out_curve,
    db_to_linear,
    detect_trailing_silence_cut,
    mix_arrays,
    plan_transition,
    soft_limit,
)
from cixel_level_crossfade.pcm import decode_pcm, encode_pcm

SR = 44100


def _sine(seconds: float, amp: float = 0.5, freq: float = 440.0, sr: int = SR, channels: int = 2) -> np.ndarray:
    t = np.arange(int(round(seconds * sr)), dtype=np.float32) / float(sr)
    wave = (amp * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    return np.repeat(wave[:, np.newaxis], channels, axis=1)


def _silence(seconds: float, sr: int = SR, channels: int = 2) -> np.ndarray:
    return np.zeros((int(round(seconds * sr)), channels), dtype=np.float32)


@pytest.mark.parametrize("fmt", ["f32le", "f64le", "s32le", "s24le", "s16le", "s16be", "u8"])
def test_pcm_roundtrip_all_formats(fmt: str) -> None:
    sig = _sine(0.05, amp=0.6)
    encoded = encode_pcm(sig, fmt)
    decoded = decode_pcm(encoded, fmt, channels=2)
    assert decoded.shape == sig.shape
    tol = 0.02 if fmt == "u8" else 1e-3
    np.testing.assert_allclose(decoded, sig, atol=tol)


def test_pcm_drops_partial_trailing_frame() -> None:
    sig = _sine(0.01, amp=0.4)
    raw = encode_pcm(sig, "s24le") + b"\x01\x02"  # 2 extra trailing bytes (< 6 byte stereo s24 frame)
    decoded = decode_pcm(raw, "s24le", channels=2)
    assert decoded.shape == sig.shape


def test_gap_killer_fall_trims_trailing_silence() -> None:
    cfg = CrossfadeConfig.from_preset("radio")
    tail = np.concatenate([_sine(4.0, amp=0.5), _silence(3.0)], axis=0)
    cut = detect_trailing_silence_cut(tail, SR, cfg)
    cut_sec = cut / SR
    # Should preserve the 4.0s tone (+ ~5ms pad) and strip almost all 3.0s of silence
    assert 3.98 <= cut_sec <= 4.05


def test_gap_killer_rise_trims_leading_silence() -> None:
    cfg = CrossfadeConfig.from_preset("radio")
    head = np.concatenate([_silence(1.5), _sine(3.0, amp=0.5)], axis=0)
    trim_sec, peak_db = analyze_incoming_head(head, SR, cfg)
    assert 1.45 <= trim_sec <= 1.52
    assert peak_db > -10.0


def test_gap_killer_rise_protects_soft_audible_intro() -> None:
    """A quiet audible piano/ambient intro (-38 dBFS) shouldn't be chopped by max_in_trim_sec."""
    cfg = CrossfadeConfig.from_preset("radio")
    soft_intro = _sine(5.0, amp=db_to_linear(-38.0))
    trim_sec, _ = analyze_incoming_head(soft_intro, SR, cfg)
    assert trim_sec == 0.0


def test_gap_killer_rise_keeps_soft_intro_before_loud_hit() -> None:
    """A -30 dBFS intro before a full-level hit is music, not silence, and must not be trimmed."""
    cfg = CrossfadeConfig.from_preset("radio")
    head = np.concatenate(
        [_silence(0.5), _sine(3.0, amp=db_to_linear(-30.0)), _sine(3.0, amp=db_to_linear(-1.0))],
        axis=0,
    )
    trim_sec, _ = analyze_incoming_head(head, SR, cfg)
    # Only the 0.5 s of real silence goes (minus the smooth_ms pre-roll)
    assert 0.45 <= trim_sec <= 0.5
    # Same answer when only the first second of the track has been buffered
    partial_sec, _ = analyze_incoming_head(head[:SR], SR, cfg)
    assert partial_sec == pytest.approx(trim_sec, abs=0.01)


def test_gap_killer_rise_still_skips_short_noise_blip() -> None:
    """A brief click before the music doesn't count as an intro."""
    cfg = CrossfadeConfig.from_preset("radio")
    head = np.concatenate(
        [_sine(0.05, amp=db_to_linear(-35.0)), _silence(1.0), _sine(3.0, amp=0.5)], axis=0
    )
    trim_sec, _ = analyze_incoming_head(head, SR, cfg)
    assert 1.0 <= trim_sec <= 1.05


def test_cold_ending_does_not_step_on_track() -> None:
    """Loud cold ending followed by trailing silence -> near-zero overlap (no stepping on vocals!)."""
    cfg = CrossfadeConfig.from_preset("radio")
    tail = np.concatenate([_sine(9.0, amp=0.7), _silence(3.0)], axis=0)
    plan = plan_transition(
        tail,
        SR,
        cfg,
        max_fade_in_frames=12 * SR,
        out_track_duration_sec=210.0,
        in_track_duration_sec=195.0,
    )
    assert 2.9 <= plan.trailing_silence_seconds <= 3.05
    # Cold ending should have virtually zero overlap (< 0.15s)
    assert plan.overlap_seconds <= 0.15


def test_long_fade_out_triggers_smooth_overlap() -> None:
    """Realistic 8-second exponential dB fade-out (0 -> -40 dB) cues right around -25 dB below body."""
    cfg = CrossfadeConfig.from_preset("radio")
    body = _sine(4.0, amp=0.7)
    fade_len = 8 * SR
    # Smooth 0 dB -> -40 dB fade-out over 8s crosses -25 dB at (25 / 40) * 8 = 5.0s, leaving ~3.0s
    ramp = (10.0 ** (-2.0 * np.linspace(0.0, 1.0, fade_len, dtype=np.float32)))[:, np.newaxis]
    fade_part = _sine(8.0, amp=0.7) * ramp
    tail = np.concatenate([body, fade_part], axis=0)

    plan = plan_transition(
        tail,
        SR,
        cfg,
        max_fade_in_frames=12 * SR,
        out_track_duration_sec=240.0,
        in_track_duration_sec=200.0,
    )
    assert 2.5 <= plan.overlap_seconds <= 3.5


def test_hard_cutoff_with_quiet_outro_not_stepped_on() -> None:
    """Loud rock body -> quieter outro (-14 dB) -> hard cutoff must not trigger early under Radio (-25 dB)."""
    cfg = CrossfadeConfig.from_preset("radio")
    body = _sine(8.0, amp=0.7)
    quiet_outro = _sine(2.0, amp=0.7 * db_to_linear(-14.0))
    tail = np.concatenate([body, quiet_outro, _silence(2.0)], axis=0)

    plan = plan_transition(
        tail,
        SR,
        cfg,
        max_fade_in_frames=12 * SR,
        out_track_duration_sec=220.0,
        in_track_duration_sec=210.0,
    )
    assert plan.overlap_seconds <= 0.15


def test_peak_relative_invariant_across_loudness_levels() -> None:
    """Peak-relative mode picks the same cue point for loud pop, -14 LUFS normalized, and quiet acoustic ballads."""
    cfg = CrossfadeConfig.from_preset("radio")
    assert cfg.level_reference == "peak_relative"

    overlaps = []
    for amp_db in (-2.0, -14.0, -24.0):
        amp = db_to_linear(amp_db)
        body = _sine(4.0, amp=amp)
        ramp = (10.0 ** (-2.0 * np.linspace(0.0, 1.0, 8 * SR, dtype=np.float32)))[:, np.newaxis]
        tail = np.concatenate([body, _sine(8.0, amp=amp) * ramp], axis=0)
        plan = plan_transition(
            tail,
            SR,
            cfg,
            max_fade_in_frames=12 * SR,
            out_track_duration_sec=200.0,
            in_track_duration_sec=200.0,
        )
        overlaps.append(plan.overlap_seconds)

    # All three loudness levels should cue within ~0.25s of each other
    assert abs(overlaps[0] - overlaps[1]) < 0.15
    assert abs(overlaps[1] - overlaps[2]) < 0.25


def test_dramatic_pause_before_final_hit_not_falsely_cued() -> None:
    """Backward scan finds the loud final tag after a dramatic mid-tail pause."""
    cfg = CrossfadeConfig.from_preset("radio")
    tail = np.concatenate(
        [
            _sine(6.0, amp=0.6),
            _silence(2.0),  # dramatic pause
            _sine(2.0, amp=0.6),  # loud final chorus hit
            _silence(2.0),
        ],
        axis=0,
    )
    plan = plan_transition(tail, SR, cfg, max_fade_in_frames=12 * SR)
    # Must NOT trigger back at the 2s pause (which would give ~4s overlap); should trigger after the final hit!
    assert plan.overlap_seconds <= 0.15


def test_radio_asymmetric_curves() -> None:
    """Radio preset: incoming starts immediately at 100%, outgoing follows 1.7 power ramp-down."""
    cfg = CrossfadeConfig.from_preset("radio")
    n = 1000
    g_in = build_fade_in_curve(n, cfg, SR, apply_cut_smoothing=False)
    g_out = build_fade_out_curve(n, cfg, SR)

    np.testing.assert_allclose(g_in, np.ones(n, dtype=np.float32))
    assert g_out[0] == pytest.approx(1.0, abs=1e-4)
    assert g_out[n // 2] == pytest.approx(0.5 ** cfg.fade_out_curve, abs=0.01)
    assert g_out[-1] == pytest.approx(0.0, abs=1e-4)


def test_short_track_guard_bypasses_overlap() -> None:
    """Tracks under min_track_duration_sec bypass overlap (preventing skits/interludes from being trampled)."""
    cfg = CrossfadeConfig.from_preset("radio", {"min_track_duration_sec": 30.0})
    ramp = np.linspace(1.0, 0.0, 8 * SR, dtype=np.float32)[:, np.newaxis]
    tail = np.concatenate([_sine(4.0, amp=0.6), _sine(8.0, amp=0.6) * ramp], axis=0)

    plan = plan_transition(
        tail,
        SR,
        cfg,
        max_fade_in_frames=12 * SR,
        out_track_duration_sec=18.0,  # short skit < 30s
        in_track_duration_sec=200.0,
    )
    assert plan.short_track_bypass is True
    assert plan.overlap_frames == 0


def test_soft_limit_transparent_below_knee_and_bounded_above() -> None:
    quiet = np.array([[0.5, -0.8], [0.94, -0.94]], dtype=np.float32)
    np.testing.assert_array_equal(soft_limit(quiet), quiet)

    hot = np.array([[1.6, -1.8], [0.2, 1.1]], dtype=np.float32)
    out = soft_limit(hot)
    assert float(np.max(np.abs(out))) < 1.0
    assert out[1, 0] == pytest.approx(0.2)


def test_offline_mix_arrays_end_to_end() -> None:
    cfg = CrossfadeConfig.from_preset("radio")
    ramp = (10.0 ** (-2.0 * np.linspace(0.0, 1.0, 6 * SR, dtype=np.float32)))[:, np.newaxis]
    track_a = np.concatenate([_sine(6.0, amp=0.6, freq=330.0), _sine(6.0, amp=0.6, freq=330.0) * ramp, _silence(1.0)], axis=0)
    track_b = np.concatenate([_silence(1.0), _sine(10.0, amp=0.6, freq=550.0)], axis=0)

    mixed, plan = mix_arrays(track_a, track_b, SR, cfg, out_track_duration_sec=180.0, in_track_duration_sec=180.0)
    assert plan.trailing_silence_seconds >= 0.9
    assert plan.fadein_trim_seconds >= 0.9
    assert plan.overlap_seconds > 1.5
    # Combined duration must be strictly shorter than raw sum due to silence trims + overlap
    assert mixed.shape[0] < track_a.shape[0] + track_b.shape[0] - int(3.0 * SR)


def test_live_config_reload(tmp_path: Path) -> None:
    cfg_file = tmp_path / "cixel_level_crossfade.json"
    cfg_file.write_text(json.dumps({"preset": "radio", "trigger_db": -25.0}), encoding="utf-8")
    c1 = load_config(cfg_file)
    assert c1.preset == "radio"
    assert c1.trigger_db == -25.0

    # Ensure filesystem mtime advances and live-reload picks up new settings immediately
    time.sleep(0.02)
    cfg_file.write_text(json.dumps({"preset": "club", "trigger_db": -4.5, "fade_out_curve": 1.8}), encoding="utf-8")
    c2 = load_config(cfg_file)
    assert c2.preset == "club"
    assert c2.trigger_db == -4.5
    assert c2.fade_out_curve == 1.8
