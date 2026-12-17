"""Music Assistant SmartFade / StandardCrossFade adapter for cixel_level_crossfade."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING, Any

import numpy as np

from .config import CrossfadeConfig, load_config
from .engine import (
    CixelTransitionPlan,
    analyze_incoming_head,
    apply_micro_ramp_in,
    apply_micro_ramp_out,
    build_fade_in_curve,
    build_fade_out_curve,
    plan_transition,
    soft_limit,
)
from .ma_config import config_from_mass
from .pcm import decode_pcm, encode_pcm, frame_size_bytes

if TYPE_CHECKING:
    from music_assistant_models.media_items import AudioFormat
    from music_assistant_models.streamdetails import StreamDetails

# Import Music Assistant base classes when running inside MA; fall back to lightweight stubs
# ONLY when music_assistant itself is not installed (standalone local tests).
try:
    from music_assistant.controllers.streams.smart_fades.fades import StandardCrossFade as _MABaseFade
    from music_assistant.controllers.streams.smart_fades.models import CrossfadeTimingInfo as _MATimingInfo
    from music_assistant.helpers.audio import iter_pcm_slices as _ma_iter_pcm_slices
except ModuleNotFoundError as _imp_err:  # pragma: no cover - local standalone testing path
    if _imp_err.name != "music_assistant" and not (_imp_err.name or "").startswith("music_assistant."):
        raise
    from dataclasses import dataclass

    @dataclass(slots=True)
    class _MATimingInfo:  # type: ignore[no-redef]
        pre_crossfade_duration: float = 0.0
        crossfade_duration: float = 0.0
        fadein_trimmed_duration: float = 0.0
        post_crossfade_duration: float = 0.0

    class _MABaseFade:  # type: ignore[no-redef]
        def __init__(
            self,
            logger: logging.Logger,
            crossfade_duration: float = 10.0,
            trailing_silence_bytes: int = 0,
        ) -> None:
            self.logger = logger
            self.filters: list[Any] = []
            self.crossfade_duration = crossfade_duration
            self.trailing_silence_bytes = trailing_silence_bytes
            self.crossfade_size = 0
            self.timing_info = _MATimingInfo()

    def _ma_iter_pcm_slices(  # type: ignore[misc]
        audio_data: bytes, pcm_format: Any, target_duration_ms: int = 1000
    ):
        bps = max(1, pcm_format.bit_depth // 8)
        fsize = bps * pcm_format.channels
        slice_bytes = max(fsize, int(round((target_duration_ms / 1000.0) * pcm_format.sample_rate)) * fsize)
        for off in range(0, len(audio_data), slice_bytes):
            yield audio_data[off : off + slice_bytes]


def _pcm_format_token(pcm_format: Any) -> str:
    """Extract normalized PCM format string (e.g. 'f32le', 's16le') from MA AudioFormat."""
    ct = getattr(pcm_format, "content_type", None)
    if ct is None:
        raise ValueError("AudioFormat missing content_type")
    val = getattr(ct, "value", None)
    if isinstance(val, str) and val:
        return val.lower()
    name = getattr(ct, "name", str(ct))
    return str(name).lower()


async def _peek_incoming_head(
    fade_in_streamdetails: StreamDetails | None,
    cfg: CrossfadeConfig,
    logger: logging.Logger,
) -> tuple[float, float]:
    """
    Non-destructively peek at Track B's AudioBuffer to compute Gap Killer Rise trim.

    Uses ``AudioBuffer.read_chunk_for_analysis`` so playback buffering is untouched.
    Never blocks playback: uses already-resident chunks first and bounds any wait.
    """
    if not cfg.trim_rise_enabled or cfg.max_in_trim_sec <= 0.0 or fade_in_streamdetails is None:
        return 0.0, 0.0

    if getattr(fade_in_streamdetails, "seek_position", 0):
        return 0.0, 0.0

    audio_buffer = getattr(fade_in_streamdetails, "buffer", None)
    if audio_buffer is None or not hasattr(audio_buffer, "read_chunk_for_analysis"):
        return 0.0, 0.0

    buf_fmt = getattr(audio_buffer, "pcm_format", None)
    if buf_fmt is None:
        return 0.0, 0.0

    try:
        fmt_token = _pcm_format_token(buf_fmt)
        channels = int(buf_fmt.channels)
        sample_rate = int(buf_fmt.sample_rate)
    except Exception as err:
        logger.debug("cixel_level_crossfade: cannot inspect incoming format (%s)", err)
        return 0.0, 0.0

    max_chunks = max(1, math.ceil(cfg.max_in_trim_sec) + 1)
    resident = int(getattr(audio_buffer, "seconds_available", 0))
    # Always inspect at least 1 chunk (bounded short wait); beyond that prefer resident chunks
    chunks_to_read = max(1, min(max_chunks, resident if resident > 0 else 2))

    raw_chunks = bytearray()
    for idx in range(chunks_to_read):
        timeout = 0.35 if idx >= resident else 0.1
        try:
            chunk = await asyncio.wait_for(audio_buffer.read_chunk_for_analysis(idx), timeout=timeout)
        except Exception:
            break
        if not chunk:
            break
        raw_chunks.extend(chunk)

    if not raw_chunks:
        return 0.0, 0.0

    try:
        head_arr = decode_pcm(raw_chunks, fmt_token, channels, copy=False)
    except Exception as err:
        logger.debug("cixel_level_crossfade: decoding incoming head failed (%s)", err)
        return 0.0, 0.0

    return analyze_incoming_head(head_arr, sample_rate, cfg)


def _track_label(streamdetails: StreamDetails | None) -> str:
    """Best-effort human-readable track label for INFO transition logs."""
    if streamdetails is None:
        return "?"
    title = getattr(streamdetails, "stream_title", None)
    if title:
        return str(title)
    item_id = getattr(streamdetails, "item_id", None)
    provider = getattr(streamdetails, "provider", None)
    if provider and item_id:
        return f"{provider}://{item_id}"
    return str(item_id or "?")


class CixelLevelCrossFade(_MABaseFade):  # type: ignore[misc]
    """
    Pure-NumPy level-aware asymmetric crossfade compatible with Music Assistant's mixer.

    Subclasses ``StandardCrossFade`` so ``audio.py`` preserves low-latency streaming
    semantics, exact elapsed-time / Album Art tracking, and clean fallback behavior.
    """

    def __init__(
        self,
        logger: logging.Logger,
        config: CrossfadeConfig,
        plan: CixelTransitionPlan,
        pcm_format: AudioFormat,
        fade_in_bytes_len: int,
    ) -> None:
        fmt_token = _pcm_format_token(pcm_format)
        fsize = frame_size_bytes(fmt_token, pcm_format.channels)
        super().__init__(
            logger=logger,
            crossfade_duration=plan.overlap_seconds,
            trailing_silence_bytes=plan.trailing_silence_frames * fsize,
        )
        self.config = config
        self.plan = plan
        self.pcm_format = pcm_format
        self.fmt_token = fmt_token
        self.frame_size = fsize
        self.crossfade_size = plan.overlap_frames * fsize

        fade_in_seconds = fade_in_bytes_len / pcm_format.pcm_sample_size
        post_seconds = max(0.0, fade_in_seconds - plan.fadein_trim_seconds - plan.overlap_seconds)
        self.timing_info = _MATimingInfo(
            pre_crossfade_duration=plan.pre_seconds,
            crossfade_duration=plan.overlap_seconds,
            fadein_trimmed_duration=plan.fadein_trim_seconds,
            post_crossfade_duration=post_seconds,
        )

    def build(
        self,
        fade_out_bytes_len: int,
        fade_in_bytes_len: int,
        pcm_format: AudioFormat,
    ) -> None:
        """No-op: plan and timing_info are already computed during construction."""

    def __repr__(self) -> str:
        p = self.plan
        return (
            f"<CixelLevelCrossFade[{self.config.preset}]: "
            f"pre={p.pre_seconds:.2f}s overlap={p.overlap_seconds:.2f}s "
            f"out_trim={p.trailing_silence_seconds:.2f}s in_trim={p.fadein_trim_seconds:.2f}s "
            f"curve={self.config.fade_out_curve:.1f}>"
        )

    async def apply(
        self,
        fade_out_part: bytes,
        fade_in_part: bytes | AsyncGenerator[bytes],
        pcm_format: AudioFormat,
    ) -> AsyncGenerator[bytes]:
        """Stream PRE | CF | POST mixed PCM chunks in pure NumPy (zero FFmpeg spawn)."""
        plan = self.plan
        cfg = self.config
        fmt_token = _pcm_format_token(pcm_format)
        channels = int(pcm_format.channels)
        sample_rate = int(pcm_format.sample_rate)
        fsize = frame_size_bytes(fmt_token, channels)

        pre_bytes = min(len(fade_out_part), plan.pre_frames * fsize)
        pre_bytes = (pre_bytes // fsize) * fsize
        overlap_bytes = min(len(fade_out_part) - pre_bytes, plan.overlap_frames * fsize)
        overlap_bytes = (overlap_bytes // fsize) * fsize
        actual_overlap_frames = overlap_bytes // fsize
        trim_in_bytes = plan.fadein_trim_frames * fsize

        # 1. Emit PRE (untouched outgoing audio before the cue point)
        if actual_overlap_frames == 0:
            # No overlap: apply optional smooth_ms anti-click ramp only at the trimmed outgoing end
            pre_chunk = fade_out_part[:pre_bytes]
            if pre_chunk and plan.trailing_silence_frames > 0 and cfg.smooth_ms > 0.0:
                smooth_frames = min(
                    pre_bytes // fsize,
                    max(1, int(round(sample_rate * (cfg.smooth_ms / 1000.0)))),
                )
                smooth_bytes = smooth_frames * fsize
                head_raw = pre_chunk[:-smooth_bytes]
                tail_raw = pre_chunk[-smooth_bytes:]
                if head_raw:
                    for pcm_slice in _ma_iter_pcm_slices(head_raw, pcm_format, 1000):
                        yield pcm_slice
                tail_arr = decode_pcm(tail_raw, fmt_token, channels)
                tail_arr = apply_micro_ramp_out(tail_arr, sample_rate, cfg.smooth_ms)
                yield encode_pcm(tail_arr, fmt_token)
            elif pre_chunk:
                for pcm_slice in _ma_iter_pcm_slices(pre_chunk, pcm_format, 1000):
                    yield pcm_slice

            # Stream Track B: skip leading silence, micro-ramp in if trimmed, then pass through raw
            async for out_chunk in self._stream_unmixed_incoming(
                fade_in_part,
                trim_in_bytes=trim_in_bytes,
                apply_rise_smooth=(plan.fadein_trim_frames > 0 and cfg.smooth_ms > 0.0),
                fmt_token=fmt_token,
                channels=channels,
                sample_rate=sample_rate,
                fsize=fsize,
                pcm_format=pcm_format,
            ):
                yield out_chunk
            return

        # Overlap active: emit PRE completely bit-for-bit untouched without copying the full tail
        if pre_bytes > 0:
            slice_bytes = max(fsize, (pcm_format.pcm_sample_size // fsize) * fsize)
            for off in range(0, pre_bytes, slice_bytes):
                yield fade_out_part[off : min(pre_bytes, off + slice_bytes)]

        # 2. Pre-fade outgoing overlap window in place and compute only non-unity incoming gain prefix
        out_overlap = decode_pcm(
            memoryview(fade_out_part)[pre_bytes : pre_bytes + overlap_bytes],
            fmt_token,
            channels,
            copy=True,
        )
        actual_overlap_frames = int(out_overlap.shape[0])
        g_out = build_fade_out_curve(actual_overlap_frames, cfg, sample_rate)
        out_overlap *= g_out[:, np.newaxis]

        frac = min(1.0, max(0.0, cfg.fade_in_time_pct / 100.0))
        fade_frames = int(round(actual_overlap_frames * frac))
        if fade_frames <= 1:
            if plan.fadein_trim_frames > 0 and cfg.smooth_ms > 0.0:
                smooth_n = min(
                    actual_overlap_frames,
                    max(1, int(round(sample_rate * (cfg.smooth_ms / 1000.0)))),
                )
                g_in_prefix: np.ndarray | None = np.linspace(0.0, 1.0, smooth_n, dtype=np.float32)
            else:
                g_in_prefix = None
        else:
            g_in_prefix = build_fade_in_curve(
                actual_overlap_frames,
                cfg,
                sample_rate,
                apply_cut_smoothing=(plan.fadein_trim_frames > 0),
            )[:fade_frames]
        g_in_len = 0 if g_in_prefix is None else int(g_in_prefix.shape[0])

        # 3. Stream incoming audio, discarding leading silence and blending overlap chunks live
        trim_remaining = trim_in_bytes
        ov_pos = 0
        pending = bytearray()

        async def _iter_in() -> AsyncGenerator[bytes]:
            if isinstance(fade_in_part, (bytes, bytearray, memoryview)):
                yield bytes(fade_in_part)
            else:
                async for c in fade_in_part:
                    if c:
                        yield c

        async for chunk in _iter_in():
            data = memoryview(chunk)

            # Discard Gap Killer Rise silence prefix
            if trim_remaining > 0:
                if len(data) <= trim_remaining:
                    trim_remaining -= len(data)
                    continue
                data = data[trim_remaining:]
                trim_remaining = 0

            # Blend overlap frames as they arrive (in-place into pre-faded out_overlap)
            if ov_pos < actual_overlap_frames:
                if pending:
                    pending.extend(data)
                    avail_frames = len(pending) // fsize
                    if avail_frames == 0:
                        continue
                    take_frames = min(avail_frames, actual_overlap_frames - ov_pos)
                    take_bytes = take_frames * fsize
                    in_raw = bytes(pending[:take_bytes])
                    del pending[:take_bytes]
                    in_slice = decode_pcm(in_raw, fmt_token, channels, copy=False)
                    trailing: memoryview | None = None
                else:
                    avail_frames = len(data) // fsize
                    if avail_frames == 0:
                        pending.extend(data)
                        continue
                    take_frames = min(avail_frames, actual_overlap_frames - ov_pos)
                    take_bytes = take_frames * fsize
                    in_slice = decode_pcm(data[:take_bytes], fmt_token, channels, copy=False)
                    trailing = data[take_bytes:] if take_bytes < len(data) else None

                out_sl = out_overlap[ov_pos : ov_pos + take_frames]
                if g_in_prefix is None or ov_pos >= g_in_len:
                    out_sl += in_slice
                else:
                    g_sl = g_in_prefix[ov_pos : min(g_in_len, ov_pos + take_frames)]
                    if g_sl.shape[0] < in_slice.shape[0]:
                        k = int(g_sl.shape[0])
                        out_sl[:k] += in_slice[:k] * g_sl[:, np.newaxis]
                        out_sl[k:] += in_slice[k:]
                    else:
                        out_sl += in_slice * g_sl[:, np.newaxis]
                if cfg.soft_clip:
                    soft_limit(out_sl, in_place=True)
                ov_pos += take_frames
                yield encode_pcm(out_sl, fmt_token)

                # Once overlap completes, flush any residual POST bytes immediately
                if trailing is not None:
                    if ov_pos >= actual_overlap_frames:
                        rem_bytes = (len(trailing) // fsize) * fsize
                        if rem_bytes > 0:
                            yield bytes(trailing[:rem_bytes])
                        if rem_bytes < len(trailing):
                            pending.extend(trailing[rem_bytes:])
                    else:
                        pending.extend(trailing)
                elif ov_pos >= actual_overlap_frames and pending:
                    rem_frames = len(pending) // fsize
                    if rem_frames > 0:
                        rem_bytes = rem_frames * fsize
                        yield bytes(pending[:rem_bytes])
                        del pending[:rem_bytes]
            else:
                # POST region: pass through untouched with zero copy when chunk is whole
                if pending:
                    pending.extend(data)
                    rem_frames = len(pending) // fsize
                    if rem_frames > 0:
                        rem_bytes = rem_frames * fsize
                        yield bytes(pending[:rem_bytes])
                        del pending[:rem_bytes]
                elif len(data) == len(chunk):
                    yield chunk
                else:
                    yield bytes(data)

        # If incoming track ended early mid-overlap, emit remaining pre-faded Track A audio
        if ov_pos < actual_overlap_frames:
            yield encode_pcm(out_overlap[ov_pos:], fmt_token)

        if pending:
            rem_frames = len(pending) // fsize
            if rem_frames > 0:
                yield bytes(pending[: rem_frames * fsize])

    async def _stream_unmixed_incoming(
        self,
        fade_in_part: bytes | AsyncGenerator[bytes],
        *,
        trim_in_bytes: int,
        apply_rise_smooth: bool,
        fmt_token: str,
        channels: int,
        sample_rate: int,
        fsize: int,
        pcm_format: AudioFormat,
    ) -> AsyncGenerator[bytes]:
        """Yield Track B when overlap == 0, still honoring Gap Killer Rise + micro-ramp."""
        trim_remaining = trim_in_bytes
        smooth_bytes_needed = (
            max(1, int(round(sample_rate * (self.config.smooth_ms / 1000.0)))) * fsize
            if apply_rise_smooth
            else 0
        )
        smooth_buf = bytearray()

        async def _iter_in() -> AsyncGenerator[bytes]:
            if isinstance(fade_in_part, (bytes, bytearray, memoryview)):
                for s in _ma_iter_pcm_slices(bytes(fade_in_part), pcm_format, 1000):
                    yield s
            else:
                async for c in fade_in_part:
                    if c:
                        yield c

        async for chunk in _iter_in():
            data = memoryview(chunk)
            if trim_remaining > 0:
                if len(data) <= trim_remaining:
                    trim_remaining -= len(data)
                    continue
                data = data[trim_remaining:]
                trim_remaining = 0

            if smooth_bytes_needed > 0:
                smooth_buf.extend(data)
                if len(smooth_buf) < smooth_bytes_needed:
                    continue
                arr = decode_pcm(memoryview(smooth_buf)[:smooth_bytes_needed], fmt_token, channels)
                arr = apply_micro_ramp_in(arr, sample_rate, self.config.smooth_ms)
                yield encode_pcm(arr, fmt_token)
                rest = bytes(smooth_buf[smooth_bytes_needed:])
                smooth_buf.clear()
                smooth_bytes_needed = 0
                if rest:
                    yield rest
            elif len(data) == len(chunk):
                yield chunk
            else:
                yield bytes(data)

        if smooth_buf:
            usable = (len(smooth_buf) // fsize) * fsize
            if usable > 0:
                arr = decode_pcm(memoryview(smooth_buf)[:usable], fmt_token, channels)
                arr = apply_micro_ramp_in(arr, sample_rate, self.config.smooth_ms)
                yield encode_pcm(arr, fmt_token)


async def build_cixel_level_crossfade(
    *,
    logger: logging.Logger,
    fade_in_streamdetails: StreamDetails | None,
    fade_out_streamdetails: StreamDetails | None,
    fade_out_data: bytes,
    fade_in_bytes_len: int,
    pcm_format: AudioFormat,
    standard_crossfade_duration: int,
    mass: Any = None,
    config_path: str | None = None,
) -> CixelLevelCrossFade | None:
    """
    Build a ``CixelLevelCrossFade`` for Music Assistant's ``SmartFadesMixer``.

    Reads live settings directly from Music Assistant's Player Queues UI config when
    ``mass`` is provided, or from a JSON config file in standalone/CLI contexts.
    Returns ``None`` if disabled or if an error occurs, allowing Music Assistant to
    degrade cleanly to its built-in ``StandardCrossFade``.
    """
    if mass is not None and config_path is None:
        cfg = config_from_mass(mass)
    else:
        cfg = load_config(config_path=config_path, auto_create=False)
    if not cfg.enabled:
        return None

    try:
        fmt_token = _pcm_format_token(pcm_format)
        channels = int(pcm_format.channels)
        sample_rate = int(pcm_format.sample_rate)
        fsize = frame_size_bytes(fmt_token, channels)

        tail_samples = decode_pcm(fade_out_data, fmt_token, channels, copy=False)
        fadein_trim_sec, in_peak_db = await _peek_incoming_head(fade_in_streamdetails, cfg, logger)

        # Cap max_overlap_sec by the held-back tail buffer length as well as user config
        tail_seconds = tail_samples.shape[0] / float(sample_rate) if sample_rate > 0 else 0.0
        effective_cfg = cfg
        if tail_seconds > 0.0 and cfg.max_overlap_sec > tail_seconds:
            effective_cfg = CrossfadeConfig.from_preset(
                cfg.preset,
                {**cfg.to_dict(), "max_overlap_sec": tail_seconds},
            )
            effective_cfg.preset = cfg.preset

        out_dur = getattr(fade_out_streamdetails, "duration", None) if fade_out_streamdetails else None
        in_dur = getattr(fade_in_streamdetails, "duration", None) if fade_in_streamdetails else None

        plan = plan_transition(
            tail_samples,
            sample_rate,
            effective_cfg,
            max_fade_in_frames=fade_in_bytes_len // fsize,
            fadein_trim_seconds=fadein_trim_sec,
            in_peak_db=in_peak_db,
            out_track_duration_sec=float(out_dur) if out_dur else None,
            in_track_duration_sec=float(in_dur) if in_dur else None,
        )

        fade = CixelLevelCrossFade(
            logger=logger,
            config=effective_cfg,
            plan=plan,
            pcm_format=pcm_format,
            fade_in_bytes_len=fade_in_bytes_len,
        )

        if cfg.log_transitions:
            logger.info(
                "cixel_level_crossfade [%s/%s]: %s -> %s | out_trim=%.2fs in_trim=%.2fs "
                "ref=%.1fdB trig=%.1fdB -> overlap=%.2fs (pre=%.2fs, in_fade=%.0f%%, out_curve=%.1f%s)",
                cfg.preset,
                cfg.level_reference,
                _track_label(fade_out_streamdetails),
                _track_label(fade_in_streamdetails),
                plan.trailing_silence_seconds,
                plan.fadein_trim_seconds,
                plan.tail_ref_db,
                plan.effective_trigger_db,
                plan.overlap_seconds,
                plan.pre_seconds,
                cfg.fade_in_time_pct,
                cfg.fade_out_curve,
                ", short-track-bypass" if plan.short_track_bypass else "",
            )
        return fade
    except Exception as err:
        logger.warning(
            "cixel_level_crossfade failed (%s); falling back to Music Assistant StandardCrossFade",
            err,
            exc_info=True,
        )
        return None
