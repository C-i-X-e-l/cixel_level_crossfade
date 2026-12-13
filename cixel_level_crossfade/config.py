"""Configuration, presets, and live-reload JSON loader for cixel_level_crossfade."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Literal

LOGGER = logging.getLogger(__name__)

LevelReference = Literal["peak_relative", "absolute"]

DEFAULT_CONFIG_PATH = "/data/cixel_level_crossfade.json"
ENV_CONFIG_PATH = "CIXEL_LEVEL_CROSSFADE_CONFIG"


@dataclass(slots=True)
class CrossfadeConfig:
    """All tunable DSP parameters for level-aware asymmetric crossfading."""

    # Master switch: set False to revert to vanilla Music Assistant standard crossfade
    enabled: bool = True
    # Base preset name (see PRESETS keys; e.g. "radio", "auto", "club", "gap_killer")
    preset: str = "radio"

    # Lookahead / overlap constraints (seconds)
    lookahead_sec: float = 20.0
    max_overlap_sec: float = 8.5
    min_overlap_sec: float = 0.05
    min_track_duration_sec: float = 0.0
    enable_truncate: bool = False
    max_track_duration_sec: float = 300.0

    # Level-aware cue detection on the outgoing track tail
    auto_mix: bool = True
    # "peak_relative": trigger_db below the tail's 95th-percentile RMS (handles volume normalization
    #                  and quiet acoustic tracks gracefully)
    # "absolute":      trigger_db relative to 0 dBFS full scale
    level_reference: LevelReference = "peak_relative"
    # Outgoing cue threshold in dB (e.g., -25.0 = radio, -6.0 = classic_5s, -3.0 = club)
    trigger_db: float = -25.0
    # Sliding RMS window and step for envelope tracking (ms)
    envelope_window_ms: float = 200.0
    envelope_hop_ms: float = 10.0
    # Percentile (0..100) of non-silent tail RMS used as reference in peak_relative mode
    tail_reference_percentile: float = 95.0

    # Gap Killer (leading/trailing silence removal)
    trim_fall_enabled: bool = True
    trim_fall_db: float = -46.0
    trim_rise_enabled: bool = True
    trim_rise_db: float = -24.0
    # Safety cap on leading silence trim so slow ambient intros aren't eaten
    max_in_trim_sec: float = 4.0
    # Anti-click micro-ramp applied at Gap Killer cuts (ms)
    smooth_ms: float = 20.0

    # Asymmetric fade curves
    # Incoming track: 0.0% fade-in = immediate 100% punch-in
    fade_in_time_pct: float = 0.0
    fade_in_start_level: float = 0.0
    fade_in_curve: float = 1.0
    # Outgoing track: 100.0% ramp-down across the overlap with 1.7 curve
    fade_out_time_pct: float = 100.0
    fade_out_end_level: float = 0.0
    fade_out_curve: float = 1.7

    # Soft limiter above 0.95 full-scale to prevent harsh digital clipping during overlaps
    soft_clip: bool = True
    # Log every transition's computed cue points at INFO level for easy ear-tuning
    log_transitions: bool = True

    @classmethod
    def from_preset(cls, preset_name: str, overrides: dict[str, Any] | None = None) -> CrossfadeConfig:
        """Build a config from a named preset plus optional field overrides."""
        key = preset_name.lower().strip()
        base = dict(PRESETS.get(key, PRESETS["radio"]))
        base["preset"] = key if key in PRESETS else "radio"
        if overrides:
            valid_fields = {f.name for f in fields(cls)}
            for k, v in overrides.items():
                if k in valid_fields and k != "preset":
                    base[k] = v
        return cls(**base)

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a JSON-friendly dict."""
        return asdict(self)


PRESETS: dict[str, dict[str, Any]] = {
    # Broadcast-style default: incoming punches in immediately at 100%,
    # outgoing ramps down along a 1.7 curve with 20s lookahead and 0.05-8.5s bounds.
    "radio": {
        "auto_mix": True,
        "level_reference": "peak_relative",
        "trigger_db": -25.0,
        "lookahead_sec": 20.0,
        "trim_fall_enabled": True,
        "trim_fall_db": -46.0,
        "trim_rise_enabled": True,
        "trim_rise_db": -24.0,
        "max_in_trim_sec": 4.0,
        "smooth_ms": 20.0,
        "fade_in_time_pct": 0.0,
        "fade_in_start_level": 0.0,
        "fade_in_curve": 1.0,
        "fade_out_time_pct": 100.0,
        "fade_out_end_level": 0.0,
        "fade_out_curve": 1.7,
        "min_overlap_sec": 0.05,
        "max_overlap_sec": 8.5,
        "min_track_duration_sec": 0.0,
        "enable_truncate": False,
    },
    # Classic balanced auto-mix: -3 dB cue, gentle 1.5 outgoing curve, 10s lookahead.
    "auto": {
        "auto_mix": True,
        "level_reference": "peak_relative",
        "trigger_db": -3.0,
        "lookahead_sec": 10.0,
        "trim_fall_enabled": True,
        "trim_fall_db": -46.0,
        "trim_rise_enabled": True,
        "trim_rise_db": -24.0,
        "max_in_trim_sec": 4.0,
        "smooth_ms": 5.0,
        "fade_in_time_pct": 0.0,
        "fade_in_start_level": 0.0,
        "fade_in_curve": 2.0,
        "fade_out_time_pct": 100.0,
        "fade_out_end_level": 0.0,
        "fade_out_curve": 1.5,
        "min_overlap_sec": 0.0,
        "max_overlap_sec": 10.0,
        "min_track_duration_sec": 30.0,
        "enable_truncate": False,
    },
    # Fixed 5-second asymmetric crossfade (100% incoming, 1.75 outgoing curve).
    "classic_5s": {
        "auto_mix": True,
        "level_reference": "peak_relative",
        "trigger_db": -6.0,
        "lookahead_sec": 5.0,
        "trim_fall_enabled": True,
        "trim_fall_db": -46.0,
        "trim_rise_enabled": True,
        "trim_rise_db": -24.0,
        "max_in_trim_sec": 4.0,
        "smooth_ms": 5.0,
        "fade_in_time_pct": 0.0,
        "fade_in_start_level": 0.0,
        "fade_in_curve": 1.0,
        "fade_out_time_pct": 100.0,
        "fade_out_end_level": 0.0,
        "fade_out_curve": 1.75,
        "min_overlap_sec": 5.0,
        "max_overlap_sec": 5.0,
        "min_track_duration_sec": 30.0,
        "enable_truncate": False,
    },
    # High-energy club mix: 16s lookahead, -3 dB cue, steeper 2.0 curve, aggressive gap trim.
    "club": {
        "auto_mix": True,
        "level_reference": "peak_relative",
        "trigger_db": -3.0,
        "lookahead_sec": 16.0,
        "trim_fall_enabled": True,
        "trim_fall_db": -18.0,
        "trim_rise_enabled": True,
        "trim_rise_db": -12.0,
        "max_in_trim_sec": 4.0,
        "smooth_ms": 50.0,
        "fade_in_time_pct": 0.0,
        "fade_in_start_level": 0.0,
        "fade_in_curve": 1.0,
        "fade_out_time_pct": 100.0,
        "fade_out_end_level": 0.0,
        "fade_out_curve": 2.0,
        "min_overlap_sec": 0.0,
        "max_overlap_sec": 12.0,
        "min_track_duration_sec": 30.0,
        "enable_truncate": False,
    },
    # Pure silence trimming with zero overlap between songs.
    "gap_killer": {
        "auto_mix": False,
        "level_reference": "peak_relative",
        "trigger_db": -46.0,
        "lookahead_sec": 5.0,
        "trim_fall_enabled": True,
        "trim_fall_db": -24.0,
        "trim_rise_enabled": True,
        "trim_rise_db": -18.0,
        "max_in_trim_sec": 4.0,
        "smooth_ms": 50.0,
        "fade_in_time_pct": 0.0,
        "fade_in_start_level": 0.0,
        "fade_in_curve": 1.0,
        "fade_out_time_pct": 100.0,
        "fade_out_end_level": 0.0,
        "fade_out_curve": 1.0,
        "min_overlap_sec": 0.0,
        "max_overlap_sec": 0.0,
        "min_track_duration_sec": 0.0,
        "enable_truncate": False,
    },
    # Continuous live concert playback: gap trim only, long 75s track guard.
    "live_music": {
        "auto_mix": False,
        "level_reference": "peak_relative",
        "trigger_db": -9.0,
        "lookahead_sec": 3.0,
        "trim_fall_enabled": True,
        "trim_fall_db": -18.0,
        "trim_rise_enabled": True,
        "trim_rise_db": -18.0,
        "max_in_trim_sec": 4.0,
        "smooth_ms": 50.0,
        "fade_in_time_pct": 0.0,
        "fade_in_start_level": 0.0,
        "fade_in_curve": 2.0,
        "fade_out_time_pct": 100.0,
        "fade_out_end_level": 0.0,
        "fade_out_curve": 1.5,
        "min_overlap_sec": 0.0,
        "max_overlap_sec": 0.0,
        "min_track_duration_sec": 75.0,
        "enable_truncate": False,
    },
    # Variable-time aggressive cue (-1 dB) for long seamless overlaps.
    "variable_time": {
        "auto_mix": True,
        "level_reference": "peak_relative",
        "trigger_db": -1.0,
        "lookahead_sec": 10.0,
        "trim_fall_enabled": True,
        "trim_fall_db": -24.0,
        "trim_rise_enabled": True,
        "trim_rise_db": -18.0,
        "max_in_trim_sec": 4.0,
        "smooth_ms": 5.0,
        "fade_in_time_pct": 0.0,
        "fade_in_start_level": 0.0,
        "fade_in_curve": 2.0,
        "fade_out_time_pct": 100.0,
        "fade_out_end_level": 0.0,
        "fade_out_curve": 1.5,
        "min_overlap_sec": 0.0,
        "max_overlap_sec": 10.0,
        "min_track_duration_sec": 30.0,
        "enable_truncate": False,
    },
    # Short 1-second continuous transition with linear fade-out.
    "continuous": {
        "auto_mix": True,
        "level_reference": "peak_relative",
        "trigger_db": -1.0,
        "lookahead_sec": 3.0,
        "trim_fall_enabled": True,
        "trim_fall_db": -46.0,
        "trim_rise_enabled": True,
        "trim_rise_db": -24.0,
        "max_in_trim_sec": 4.0,
        "smooth_ms": 5.0,
        "fade_in_time_pct": 0.0,
        "fade_in_start_level": 0.0,
        "fade_in_curve": 1.0,
        "fade_out_time_pct": 100.0,
        "fade_out_end_level": 0.0,
        "fade_out_curve": 1.0,
        "min_overlap_sec": 0.0,
        "max_overlap_sec": 1.0,
        "min_track_duration_sec": 30.0,
        "enable_truncate": False,
    },
}


class _ConfigCache:
    """Stat-based live reload cache so JSON edits take effect on the next track."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.mtime_ns: int = -1
        self.config: CrossfadeConfig = CrossfadeConfig.from_preset("radio")

    def get(self, config_path: str | Path | None = None, *, auto_create: bool = False) -> CrossfadeConfig:
        target = Path(
            config_path
            if config_path is not None
            else os.environ.get(ENV_CONFIG_PATH, DEFAULT_CONFIG_PATH)
        )
        if not target.exists():
            if auto_create and target.parent.exists() and os.access(target.parent, os.W_OK):
                try:
                    default_cfg = CrossfadeConfig.from_preset("radio")
                    target.write_text(json.dumps(default_cfg.to_dict(), indent=2) + "\n", encoding="utf-8")
                    LOGGER.info("Created default cixel_level_crossfade config at %s", target)
                except OSError as err:
                    LOGGER.debug("Could not write default config to %s: %s", target, err)
            if self.path != target or self.mtime_ns != 0:
                self.path = target
                self.mtime_ns = 0
                self.config = CrossfadeConfig.from_preset("radio")
            return self.config

        try:
            stat = target.stat()
        except OSError:
            return self.config

        if self.path == target and self.mtime_ns == stat.st_mtime_ns:
            return self.config

        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Top-level JSON value must be an object")
            preset_name = str(raw.get("preset", "radio"))
            cfg = CrossfadeConfig.from_preset(preset_name, raw)
            self.path = target
            self.mtime_ns = stat.st_mtime_ns
            self.config = cfg
            LOGGER.info(
                "Loaded cixel_level_crossfade config from %s (enabled=%s, preset=%s, ref=%s, trigger=%.1fdB)",
                target,
                cfg.enabled,
                cfg.preset,
                cfg.level_reference,
                cfg.trigger_db,
            )
        except Exception as err:
            LOGGER.warning("Failed to parse %s (%s); keeping previous config", target, err)
        return self.config


_CACHE = _ConfigCache()


def load_config(config_path: str | Path | None = None, *, auto_create: bool = False) -> CrossfadeConfig:
    """Load (and live-reload on file change) the cixel_level_crossfade configuration."""
    return _CACHE.get(config_path=config_path, auto_create=auto_create)
