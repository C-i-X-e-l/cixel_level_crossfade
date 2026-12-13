"""Integration tests for Music Assistant adapter and mixer.py patcher."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import numpy as np
import pytest

from cixel_level_crossfade.ma_adapter import CixelLevelCrossFade, build_cixel_level_crossfade
from cixel_level_crossfade.ma_config import (
    CONF_LEVEL_FADE_OUT_CURVE,
    CONF_LEVEL_LOOKAHEAD,
    CONF_LEVEL_MAX_OVERLAP,
    CONF_LEVEL_MIN_OVERLAP,
    CONF_LEVEL_PRESET,
    CONF_LEVEL_SMOOTH_MS,
    CONF_LEVEL_TRIGGER_DB,
    TRANSLATION_ENTRIES,
    config_from_mass,
    get_lookahead_from_mass,
    on_level_crossfade_config_updated,
)
from cixel_level_crossfade.presets import PRESET_CURRENT, load_preset_by_slug
from cixel_level_crossfade.pcm import decode_pcm, encode_pcm
from docker.patch_ma import (
    MARKER,
    OPTION_KEY,
    OPTION_LABEL,
    patch_enums_source,
    patch_mixer_source,
    patch_player_queues_config_source,
    patch_player_queues_controller_source,
    patch_streams_audio_source,
    patch_streams_controller_source,
    patch_translations_source,
)

SR = 44100


class _FakeContentType(Enum):
    PCM_F32LE = "f32le"
    PCM_S16LE = "s16le"


@dataclass
class _FakeAudioFormat:
    content_type: _FakeContentType = _FakeContentType.PCM_F32LE
    sample_rate: int = SR
    bit_depth: int = 32
    channels: int = 2

    @property
    def pcm_sample_size(self) -> int:
        return self.sample_rate * self.channels * (self.bit_depth // 8)


class _FakeAudioBuffer:
    def __init__(self, chunks: list[bytes], pcm_format: _FakeAudioFormat) -> None:
        self._chunks = chunks
        self.pcm_format = pcm_format

    @property
    def seconds_available(self) -> int:
        return len(self._chunks)

    async def read_chunk_for_analysis(self, chunk_number: int) -> bytes:
        if chunk_number >= len(self._chunks):
            raise IndexError("EOF")
        return self._chunks[chunk_number]


@dataclass
class _FakeStreamDetails:
    item_id: str
    provider: str = "filesystem"
    duration: float | None = 200.0
    seek_position: float = 0.0
    stream_title: str | None = None
    buffer: _FakeAudioBuffer | None = None


def _sine(seconds: float, amp: float = 0.5, freq: float = 440.0) -> np.ndarray:
    t = np.arange(int(round(seconds * SR)), dtype=np.float32) / float(SR)
    w = (amp * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    return np.repeat(w[:, np.newaxis], 2, axis=1)


def _silence(seconds: float) -> np.ndarray:
    return np.zeros((int(round(seconds * SR)), 2), dtype=np.float32)


@pytest.mark.asyncio
async def test_ma_adapter_streaming_fade_and_timing_accuracy(tmp_path: Path) -> None:
    cfg_path = tmp_path / "cixel_level_crossfade.json"
    cfg_path.write_text(json.dumps({"preset": "radio"}), encoding="utf-8")

    flow_fmt = _FakeAudioFormat(_FakeContentType.PCM_F32LE, SR, 32, 2)
    buf_fmt = _FakeAudioFormat(_FakeContentType.PCM_S16LE, SR, 16, 2)

    # Outgoing 12s tail: 5s full, 6s exponential fade-out (0 -> -40 dB), 1s silence
    ramp = (10.0 ** (-2.0 * np.linspace(0.0, 1.0, 6 * SR, dtype=np.float32)))[:, np.newaxis]
    tail_arr = np.concatenate([_sine(5.0, 0.6, 300.0), _sine(6.0, 0.6, 300.0) * ramp, _silence(1.0)], axis=0)
    tail_bytes = encode_pcm(tail_arr, "f32le")

    # Incoming 12s head: 1.5s silence + 10.5s full-volume track (stored as s16le in AudioBuffer!)
    head_arr = np.concatenate([_silence(1.5), _sine(10.5, 0.6, 600.0)], axis=0)
    head_s16_chunks = [
        encode_pcm(head_arr[i * SR : (i + 1) * SR], "s16le") for i in range(6)
    ]
    head_f32_bytes = encode_pcm(head_arr, "f32le")

    out_sd = _FakeStreamDetails(item_id="track_a", stream_title="Song A", duration=210.0)
    in_sd = _FakeStreamDetails(
        item_id="track_b",
        stream_title="Song B",
        duration=190.0,
        buffer=_FakeAudioBuffer(head_s16_chunks, buf_fmt),
    )

    fade = await build_cixel_level_crossfade(
        logger=logging.getLogger("test"),
        fade_in_streamdetails=in_sd,
        fade_out_streamdetails=out_sd,
        fade_out_data=tail_bytes,
        fade_in_bytes_len=len(head_f32_bytes),
        pcm_format=flow_fmt,
        standard_crossfade_duration=12,
        config_path=str(cfg_path),
    )
    assert isinstance(fade, CixelLevelCrossFade)
    assert fade.timing_info.fadein_trimmed_duration == pytest.approx(1.5, abs=0.05)
    assert fade.timing_info.crossfade_duration > 1.5

    # Stream fade_in_part in deliberately awkward non-frame-aligned chunk sizes (7777 bytes)
    async def _awkward_chunks() -> AsyncGenerator[bytes]:
        step = 7777
        for off in range(0, len(head_f32_bytes), step):
            yield head_f32_bytes[off : off + step]

    rendered = bytearray()
    async for chunk in fade.apply(tail_bytes, _awkward_chunks(), flow_fmt):
        rendered.extend(chunk)

    expected_seconds = (
        fade.timing_info.pre_crossfade_duration
        + fade.timing_info.crossfade_duration
        + fade.timing_info.post_crossfade_duration
    )
    rendered_arr = decode_pcm(rendered, "f32le", 2)
    rendered_seconds = rendered_arr.shape[0] / SR
    assert rendered_seconds == pytest.approx(expected_seconds, abs=0.01)


@pytest.mark.asyncio
async def test_ma_adapter_disabled_returns_none(tmp_path: Path) -> None:
    cfg_path = tmp_path / "cixel_level_crossfade.json"
    cfg_path.write_text(json.dumps({"enabled": False}), encoding="utf-8")

    flow_fmt = _FakeAudioFormat()
    fade = await build_cixel_level_crossfade(
        logger=logging.getLogger("test"),
        fade_in_streamdetails=None,
        fade_out_streamdetails=None,
        fade_out_data=b"\x00" * flow_fmt.pcm_sample_size * 4,
        fade_in_bytes_len=flow_fmt.pcm_sample_size * 4,
        pcm_format=flow_fmt,
        standard_crossfade_duration=12,
        config_path=str(cfg_path),
    )
    assert fade is None


@pytest.mark.asyncio
async def test_ma_adapter_zero_overlap_cold_ending_streams_cleanly(tmp_path: Path) -> None:
    cfg_path = tmp_path / "cixel_level_crossfade.json"
    cfg_path.write_text(json.dumps({"preset": "gap_killer"}), encoding="utf-8")

    flow_fmt = _FakeAudioFormat()
    tail_arr = np.concatenate([_sine(4.0, 0.5), _silence(2.0)], axis=0)
    head_arr = np.concatenate([_silence(1.0), _sine(5.0, 0.5)], axis=0)
    tail_bytes = encode_pcm(tail_arr, "f32le")
    head_bytes = encode_pcm(head_arr, "f32le")

    buf_chunks = [encode_pcm(head_arr[i * SR : (i + 1) * SR], "f32le") for i in range(4)]
    in_sd = _FakeStreamDetails(item_id="b", buffer=_FakeAudioBuffer(buf_chunks, flow_fmt))
    out_sd = _FakeStreamDetails(item_id="a")

    fade = await build_cixel_level_crossfade(
        logger=logging.getLogger("test"),
        fade_in_streamdetails=in_sd,
        fade_out_streamdetails=out_sd,
        fade_out_data=tail_bytes,
        fade_in_bytes_len=len(head_bytes),
        pcm_format=flow_fmt,
        standard_crossfade_duration=12,
        config_path=str(cfg_path),
    )
    assert fade is not None
    assert fade.plan.overlap_frames == 0

    rendered = bytearray()
    async for chunk in fade.apply(tail_bytes, head_bytes, flow_fmt):
        rendered.extend(chunk)
    # 4s usable out + 5s usable in + 2 * 50ms smooth_ms pads ≈ 9.10s (~2.9s of silence removed cleanly!)
    assert (len(rendered) / flow_fmt.pcm_sample_size) == pytest.approx(9.10, abs=0.05)


def test_all_patchers_inline_and_idempotent() -> None:
    """Verify every patcher cleanly applies, compiles, and is idempotent (runs in CI)."""
    enums_sample = (
        'class CrossfadeMode(StrEnum):\n'
        '    SMART_CROSSFADE = "smart_crossfade"  # Use smart crossfade with beat matching and EQ filters\n'
        '    STANDARD_CROSSFADE = "standard_crossfade"  # Use standard crossfade only\n'
    )
    enums_patched = patch_enums_source(enums_sample)
    assert 'LEVEL_CROSSFADE = "level_crossfade"' in enums_patched
    assert patch_enums_source(enums_patched) == enums_patched
    compile(enums_patched, "enums.py", "exec")

    pq_sample = (
        "def _crossfade_entries():\n"
        "    mode_options = [\n"
        "        ConfigValueOption(CrossfadeMode.STANDARD_CROSSFADE.value),\n"
        "        ConfigValueOption(CrossfadeMode.SMART_CROSSFADE.value, disabled=not smart_fades_available),\n"
        "    ]\n"
        "    if not per_queue:\n"
        "        entries.append(CONF_ENTRY_CROSSFADE_DURATION)\n"
    )
    pq_patched = patch_player_queues_config_source(pq_sample)
    assert "CrossfadeMode.LEVEL_CROSSFADE.value" in pq_patched
    assert "build_level_crossfade_entries" in pq_patched
    assert patch_player_queues_config_source(pq_patched) == pq_patched
    compile(pq_patched, "config.py", "exec")

    tr_sample = json.dumps(
        {
            "core.player_queues.config_entries.crossfade_mode.description": "old",
            "core.player_queues.config_entries.crossfade_mode.options.standard_crossfade": "Standard crossfade",
        }
    )
    tr_patched = patch_translations_source(tr_sample)
    parsed_tr = json.loads(tr_patched)
    assert parsed_tr[OPTION_KEY] == OPTION_LABEL
    for k, v in TRANSLATION_ENTRIES.items():
        assert parsed_tr[k] == v
    assert patch_translations_source(tr_patched) == tr_patched

    ctrl_sample = (
        "class C:\n"
        "    def get_crossfade_mode(self, mode):\n"
        "        if mode == CrossfadeMode.SMART_CROSSFADE and self.smart_fades_available:\n"
        "            return CrossfadeMode.SMART_CROSSFADE\n"
        "        return CrossfadeMode.STANDARD_CROSSFADE\n"
    )
    ctrl_patched = patch_streams_controller_source(ctrl_sample)
    assert "CrossfadeMode.LEVEL_CROSSFADE" in ctrl_patched
    assert patch_streams_controller_source(ctrl_patched) == ctrl_patched
    compile(ctrl_patched, "controller.py", "exec")

    mixer_sample = (
        "class SmartFadesMixer:\n"
        "    async def build(self, fade_in_streamdetails, fade_out_streamdetails, pcm_format,\n"
        "                    standard_crossfade_duration, mode, fade_out_data, fade_in_bytes_len):\n"
        "        smart_fade = None\n"
        "        if smart_fade is None:\n"
        "            smart_fade = await self._build_standard_crossfade(\n"
        "                fade_out_data=fade_out_data,\n"
        "            )\n"
        "        return smart_fade\n"
    )
    mixer_patched = patch_mixer_source(mixer_sample)
    assert MARKER in mixer_patched
    assert "mode == CrossfadeMode.LEVEL_CROSSFADE" in mixer_patched
    assert "mass=self.streams.mass" in mixer_patched
    assert "build_cixel_level_crossfade" in mixer_patched
    assert patch_mixer_source(mixer_patched) == mixer_patched
    compile(mixer_patched, "mixer.py", "exec")


def test_config_from_mass_live_sliders_and_current_pseudo_preset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify sliders are always live, edits pseudo-save to Current, and dropdown switches load presets."""
    pdir = tmp_path / "crossfade_presets"
    monkeypatch.setenv("CIXEL_PRESETS_DIR", str(pdir))

    class _FakeConfig:
        def __init__(self, vals: dict[str, object]) -> None:
            self.vals = dict(vals)
            self.saved_count = 0

        def get_raw_core_config_value(self, domain: str, key: str, default: object = None) -> object:
            assert domain == "player_queues"
            return self.vals.get(key, default)

        def set_raw_core_config_value(self, domain: str, key: str, value: object) -> None:
            assert domain == "player_queues"
            self.vals[key] = value

        def save(self, immediate: bool = False) -> None:
            self.saved_count += 1

    class _FakeMass:
        def __init__(self, vals: dict[str, object]) -> None:
            self.config = _FakeConfig(vals)

    # Default (Radio slider defaults)
    mass = _FakeMass({})
    assert get_lookahead_from_mass(mass) == 20.0
    radio_cfg = config_from_mass(mass)
    assert radio_cfg.preset == "radio"
    assert radio_cfg.trigger_db == -25.0
    assert radio_cfg.fade_out_curve == 1.7
    assert radio_cfg.min_overlap_sec == 0.05
    assert radio_cfg.max_overlap_sec == 8.5

    # Tweaking any slider pseudo-saves to Current (current.json) and selects Current
    mass.config.vals[CONF_LEVEL_TRIGGER_DB] = -14
    mass.config.vals[CONF_LEVEL_MAX_OVERLAP] = 18.0
    mass.config.vals[CONF_LEVEL_LOOKAHEAD] = 15  # max_overlap clamps to lookahead (15)
    mass.config.vals[CONF_LEVEL_SMOOTH_MS] = 25
    result = on_level_crossfade_config_updated(mass, {f"values/{CONF_LEVEL_TRIGGER_DB}"})
    assert result == PRESET_CURRENT
    assert mass.config.vals[CONF_LEVEL_PRESET] == PRESET_CURRENT
    saved_cur = load_preset_by_slug(PRESET_CURRENT, pdir)
    assert saved_cur is not None
    assert saved_cur.trigger_db == -14.0
    assert saved_cur.lookahead_sec == 15.0
    assert saved_cur.max_overlap_sec == 15.0
    assert saved_cur.smooth_ms == 25.0

    # Switching dropdown to Club loads Club into sliders without clobbering Current on disk
    mass.config.vals[CONF_LEVEL_PRESET] = "club"
    switched = on_level_crossfade_config_updated(mass, {f"values/{CONF_LEVEL_PRESET}"})
    assert switched == "club"
    assert get_lookahead_from_mass(mass) == 16.0
    club_cfg = config_from_mass(mass)
    assert club_cfg.preset == "club"
    assert club_cfg.trigger_db == -3.0

    # Switching back to Current restores the tweaked settings from current.json!
    mass.config.vals[CONF_LEVEL_PRESET] = PRESET_CURRENT
    restored = on_level_crossfade_config_updated(mass, {f"values/{CONF_LEVEL_PRESET}"})
    assert restored == PRESET_CURRENT
    cur_cfg = config_from_mass(mass)
    assert cur_cfg.trigger_db == -14.0
    assert cur_cfg.lookahead_sec == 15.0
    assert cur_cfg.max_overlap_sec == 15.0

    # Safe clamping on live sliders
    clamp_mass = _FakeMass(
        {
            CONF_LEVEL_LOOKAHEAD: 12,
            CONF_LEVEL_TRIGGER_DB: -6,
            CONF_LEVEL_MIN_OVERLAP: 1.5,
            CONF_LEVEL_MAX_OVERLAP: 18.0,  # exceeds lookahead -> clamps to 12
            CONF_LEVEL_FADE_OUT_CURVE: 1.5,
        }
    )
    cfg = config_from_mass(clamp_mass)
    assert cfg.lookahead_sec == 12.0
    assert cfg.trigger_db == -6.0
    assert cfg.min_overlap_sec == 1.5
    assert cfg.max_overlap_sec == 12.0
    assert cfg.fade_out_curve == 1.5


def test_patch_ma_against_upstream_2_10_16_files() -> None:
    """Verify every patcher cleanly patches the real upstream MA 2.10.16 files when MA_SERVER_DIR is set."""
    ma_dir = os.environ.get("MA_SERVER_DIR")
    if not ma_dir:
        pytest.skip("Set MA_SERVER_DIR to a music-assistant/server checkout to run upstream patch test")
    root = Path(ma_dir) / "music_assistant"
    if not root.is_dir():
        pytest.skip(f"Upstream music_assistant dir not found at {root}")

    cases = [
        (root / "controllers" / "player_queues" / "config.py", patch_player_queues_config_source, True),
        (root / "controllers" / "player_queues" / "controller.py", patch_player_queues_controller_source, True),
        (root / "translations" / "en.json", patch_translations_source, False),
        (root / "controllers" / "streams" / "controller.py", patch_streams_controller_source, True),
        (root / "controllers" / "streams" / "audio.py", patch_streams_audio_source, True),
        (root / "controllers" / "streams" / "smart_fades" / "mixer.py", patch_mixer_source, True),
    ]
    for path, fn, is_py in cases:
        original = path.read_text(encoding="utf-8")
        patched = fn(original)
        assert patched != original, f"Patcher was a no-op on {path}"
        assert fn(patched) == patched, f"Patcher not idempotent on {path}"
        if is_py:
            try:
                compile(original, str(path), "exec")
            except SyntaxError:
                # Upstream MA 2.10+ uses Python 3.14 syntax (PEP 758) not parseable on Python 3.12;
                # full Python 3.14 compilation is verified inside the Docker build.
                pass
            else:
                compile(patched, str(path), "exec")
        else:
            parsed = json.loads(patched)
            assert parsed[OPTION_KEY] == OPTION_LABEL
