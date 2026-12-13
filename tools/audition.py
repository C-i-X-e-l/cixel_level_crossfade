"""Local audition CLI to test cixel_level_crossfade transitions on real audio files."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

# Allow running directly as `python tools/audition.py` without installing package
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cixel_level_crossfade.config import PRESETS, CrossfadeConfig
from cixel_level_crossfade.engine import mix_arrays
from cixel_level_crossfade.pcm import decode_pcm, encode_pcm


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    fmt_map = {1: "u8", 2: "s16le", 3: "s24le", 4: "s32le"}
    if sampwidth not in fmt_map:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")
    return decode_pcm(raw, fmt_map[sampwidth], channels), sample_rate


def _read_with_ffmpeg(path: Path, sample_rate: int = 44100, channels: int = 2, ffmpeg_bin: str = "ffmpeg") -> tuple[np.ndarray, int]:
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-f",
        "f32le",
        "-acodec",
        "pcm_f32le",
        "-ar",
        str(sample_rate),
        "-ac",
        str(channels),
        "-",
    ]
    proc = subprocess.run(cmd, check=True, capture_output=True)
    return decode_pcm(proc.stdout, "f32le", channels), sample_rate


def _load_audio(path: Path, target_sr: int, ffmpeg_bin: str | None) -> tuple[np.ndarray, int]:
    if path.suffix.lower() == ".wav" and not ffmpeg_bin:
        return _read_wav(path)
    if ffmpeg_bin:
        return _read_with_ffmpeg(path, sample_rate=target_sr, channels=2, ffmpeg_bin=ffmpeg_bin)
    if path.suffix.lower() == ".wav":
        return _read_wav(path)
    raise RuntimeError(
        f"Cannot decode {path.suffix} without ffmpeg on PATH. "
        "Convert to WAV or pass --ffmpeg <path-to-ffmpeg>."
    )


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    pcm = encode_pcm(samples, "s16le")
    channels = samples.shape[1] if samples.ndim > 1 else 1
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audition a cixel_level_crossfade transition between two audio files."
    )
    parser.add_argument("track_a", type=Path, help="Outgoing track (WAV, or MP3/FLAC with ffmpeg)")
    parser.add_argument("track_b", type=Path, help="Incoming track (WAV, or MP3/FLAC with ffmpeg)")
    parser.add_argument("-o", "--output", type=Path, default=Path("audition_mix.wav"), help="Output WAV path")
    parser.add_argument("--preset", choices=sorted(PRESETS.keys()), default="radio", help="Base preset (default: radio)")
    parser.add_argument("--config", type=Path, default=None, help="Optional JSON config file")
    parser.add_argument("--trigger-db", type=float, default=None, help="Override trigger_db (e.g. -25.0)")
    parser.add_argument("--reference", choices=["peak_relative", "absolute"], default=None, help="Override level_reference")
    parser.add_argument("--curve", type=float, default=None, help="Override fade_out_curve exponent (e.g. 2.0)")
    parser.add_argument(
        "--tail-window",
        type=float,
        default=None,
        help="Lookahead buffer window in seconds (default: preset lookahead_sec)",
    )
    parser.add_argument("--preview-sec", type=float, default=20.0, help="Keep last/first N seconds of A/B for fast listening (0 = full tracks)")
    parser.add_argument("--ffmpeg", type=str, default=None, help="Explicit path to ffmpeg executable")
    args = parser.parse_args()

    if args.config is not None:
        raw = json.loads(args.config.read_text(encoding="utf-8"))
        cfg = CrossfadeConfig.from_preset(str(raw.get("preset", args.preset)), raw)
    else:
        cfg = CrossfadeConfig.from_preset(args.preset)

    if args.trigger_db is not None:
        cfg.trigger_db = args.trigger_db
    if args.reference is not None:
        cfg.level_reference = args.reference  # type: ignore[assignment]
    if args.curve is not None:
        cfg.fade_out_curve = args.curve

    ffmpeg_bin = args.ffmpeg or shutil.which("ffmpeg")
    arr_a, sr_a = _load_audio(args.track_a, target_sr=44100, ffmpeg_bin=ffmpeg_bin)
    arr_b, sr_b = _load_audio(args.track_b, target_sr=sr_a, ffmpeg_bin=ffmpeg_bin)
    if sr_a != sr_b:
        raise RuntimeError(f"Sample rates differ ({sr_a} vs {sr_b}); install ffmpeg to auto-resample.")
    if arr_a.shape[1] != arr_b.shape[1]:
        raise RuntimeError(f"Channel counts differ ({arr_a.shape[1]} vs {arr_b.shape[1]}).")

    dur_a = arr_a.shape[0] / sr_a
    dur_b = arr_b.shape[0] / sr_b

    tail_window = cfg.lookahead_sec if args.tail_window is None else args.tail_window

    if args.preview_sec > 0:
        keep_frames = int(round(max(args.preview_sec, tail_window + 2.0) * sr_a))
        arr_a = arr_a[-keep_frames:] if arr_a.shape[0] > keep_frames else arr_a
        arr_b = arr_b[:keep_frames] if arr_b.shape[0] > keep_frames else arr_b

    mixed, plan = mix_arrays(
        arr_a,
        arr_b,
        sr_a,
        cfg,
        out_track_duration_sec=dur_a,
        in_track_duration_sec=dur_b,
        tail_window_sec=tail_window,
    )
    _write_wav(args.output, mixed, sr_a)

    print(f"Preset:         {cfg.preset} ({cfg.level_reference})")
    print(f"Track A:        {args.track_a.name} ({dur_a:.1f}s)")
    print(f"Track B:        {args.track_b.name} ({dur_b:.1f}s)")
    print(f"Out tail ref:   {plan.tail_ref_db:.1f} dB -> trigger: {plan.effective_trigger_db:.1f} dB")
    print(f"Gap Killer:     out_trim={plan.trailing_silence_seconds:.2f}s | in_trim={plan.fadein_trim_seconds:.2f}s")
    print(f"Transition:     overlap={plan.overlap_seconds:.2f}s | pre={plan.pre_seconds:.2f}s | in_fade={cfg.fade_in_time_pct:.0f}% | out_curve={cfg.fade_out_curve:.1f}")
    print(f"Wrote preview:  {args.output} ({mixed.shape[0] / sr_a:.2f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
