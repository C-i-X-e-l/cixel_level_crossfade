"""Preset library, on-disk /data/crossfade_presets/ store, and JSON/INI import-export."""

from __future__ import annotations

import configparser
import json
import logging
import math
import os
import re
from dataclasses import fields
from pathlib import Path
from typing import Any

from .config import PRESETS, CrossfadeConfig

LOGGER = logging.getLogger(__name__)

DEFAULT_PRESETS_DIR = "/data/crossfade_presets"
ENV_PRESETS_DIR = "CIXEL_PRESETS_DIR"
PRESET_CURRENT = "current"
CURRENT_PRESET_TITLE = "Current"

# Display titles for the 8 built-in default presets (brand-free, clean names)
PRESET_TITLES: dict[str, str] = {
    "radio": "Radio",
    "auto": "Auto",
    "classic_5s": "Classic Crossfade (5s)",
    "club": "Club",
    "gap_killer": "Gap Killer Only",
    "live_music": "Live Music",
    "variable_time": "Variable Time (Tight)",
    "continuous": "Continuous Output (1s)",
}


def get_presets_dir(explicit_dir: str | Path | None = None) -> Path:
    """Return the active presets directory path."""
    if explicit_dir is not None:
        return Path(explicit_dir)
    return Path(os.environ.get(ENV_PRESETS_DIR, DEFAULT_PRESETS_DIR))


def slugify_preset_name(name: str) -> str:
    """Turn a user-provided preset name into a safe lowercase filename slug."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    if not slug or slug in ("custom", PRESET_CURRENT):
        slug = "user_preset"
    return slug[:48]


def _linear_milli_to_db(milli: float, floor_db: float = -60.0) -> float:
    """Convert 0..1000 amplitude scale (1000 * 10^(dB/20)) to dB."""
    if milli <= 0:
        return floor_db
    return max(floor_db, round(20.0 * math.log10(milli / 1000.0), 1))


# Legacy untouched built-in Radio preset fingerprint (prior to -25 dB default)
_LEGACY_RADIO_DEFAULT_FINGERPRINT: dict[str, Any] = {
    "trigger_db": -9.0,
    "lookahead_sec": 20.0,
    "max_overlap_sec": 8.5,
    "min_overlap_sec": 0.05,
    "fade_out_curve": 1.7,
    "fade_in_time_pct": 0.0,
    "trim_fall_db": -46.0,
    "trim_rise_db": -24.0,
    "smooth_ms": 20.0,
    "min_track_duration_sec": 0.0,
}


def _upgrade_untouched_legacy_radio(target: Path) -> None:
    """
    Upgrade an untouched pre-release ``radio.json`` from the old ``-9.0`` dB default
    to the current ``-25.0`` dB default (leaving any user-customized ``radio.json`` intact).
    """
    radio_path = target / "radio.json"
    if not radio_path.is_file() or not os.access(radio_path, os.W_OK):
        return
    try:
        raw = json.loads(radio_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return
        if all(raw.get(k) == v for k, v in _LEGACY_RADIO_DEFAULT_FINGERPRINT.items()):
            raw["trigger_db"] = PRESETS["radio"]["trigger_db"]
            if raw.get("name") == "Radio (Default)":
                raw["name"] = PRESET_TITLES["radio"]
            radio_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
            LOGGER.info("Upgraded untouched default radio.json trigger_db to %.1f dB", raw["trigger_db"])
    except Exception as err:
        LOGGER.debug("Skipping radio.json migration check: %s", err)


def ensure_default_presets(presets_dir: str | Path | None = None) -> Path | None:
    """
    Populate default JSON preset files into ``presets_dir`` if the directory is new/empty.

    Users can freely edit, duplicate, add, or delete files inside this folder afterwards;
    customized files are never overwritten.
    """
    target = get_presets_dir(presets_dir)
    try:
        if target.exists():
            # Respect user's curated folder if it already has any presets
            if any(target.glob("*.json")) or any(target.glob("*.apf")):
                _upgrade_untouched_legacy_radio(target)
                return target
        else:
            if not target.parent.exists() or not os.access(target.parent, os.W_OK):
                return None
            target.mkdir(parents=True, exist_ok=True)

        if not os.access(target, os.W_OK):
            return None

        for slug, data in PRESETS.items():
            path = target / f"{slug}.json"
            if path.exists():
                continue
            cfg = CrossfadeConfig.from_preset(slug)
            payload = {"name": PRESET_TITLES.get(slug, slug.replace("_", " ").title()), **cfg.to_dict()}
            payload["preset"] = slug
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        LOGGER.info("Populated %d default crossfade presets in %s", len(PRESETS), target)
        return target
    except OSError as err:
        LOGGER.debug("Could not populate presets dir %s: %s", target, err)
        return None


def parse_ini_preset(text: str, fallback_name: str = "Imported Preset") -> tuple[str, CrossfadeConfig]:
    """
    Parse a legacy INI / .apf preset file into ``(display_name, CrossfadeConfig)``.

    Maps amplitude thresholds (0..1000 -> dB), curves (x1000 -> exponent), buffer/min/max
    lengths (ms -> s), and Gap Killer / short-track settings cleanly.
    """
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    # Handle files with or without a [Section] header
    stripped = text.strip()
    if not stripped.startswith("["):
        stripped = f"[{fallback_name}]\n{stripped}"
    parser.read_string(stripped)
    sections = parser.sections()
    if not sections:
        raise ValueError("No preset section or key=value pairs found")

    section = sections[0]
    sec = parser[section]

    def _int(key: str, default: int) -> int:
        raw = sec.get(key)
        if raw is None or raw.strip() == "":
            return default
        return int(float(raw.strip()))

    buffer_sec = max(3.0, min(30.0, _int("BufferSize", 12000) / 1000.0))
    crossfade_on = _int("Crossfade", 1) != 0
    auto_mix = _int("AutoMix", 1) != 0 and crossfade_on

    fade_in_pct = float(_int("FadeInTime", _int("FadeIn", 0)))
    fade_out_pct = float(_int("FadeOutTime", _int("FadeOut", 100)))
    fade_in_curve = max(0.1, _int("FadeInCurve", 1000) / 1000.0)
    fade_out_curve = max(0.1, _int("FadeOutCurve", 1700) / 1000.0)
    fade_in_lvl = max(0.0, min(1.0, _int("FadeInLevel", 0) / 1000.0))
    fade_out_lvl = max(0.0, min(1.0, _int("FadeOutLevel", 0) / 1000.0))

    trim_rise_on = _int("KillGapRise", 1) != 0
    trim_fall_on = _int("KillGapFall", 1) != 0
    trim_rise_db = _linear_milli_to_db(_int("TrimLevelRise", 63), floor_db=-50.0)
    trim_fall_db = _linear_milli_to_db(_int("TrimLevelFall", 5), floor_db=-60.0)

    smooth_on = _int("Smooth", _int("Smoth", 1)) != 0
    smooth_ms = float(_int("SmoothLvl", _int("SmothLvl", 20))) if smooth_on else 0.0

    # Min/Max overlap bounds (ms in newer files; derive sensibly for classic fixed/gap-killer files)
    if not crossfade_on:
        min_overlap = 0.0
        max_overlap = 0.0
    elif not auto_mix:
        # Classic fixed crossfade (Crossfade=1, AutoMix=0): overlap == BufferSize
        min_overlap = buffer_sec
        max_overlap = buffer_sec
        auto_mix = True
    else:
        min_overlap = _int("MinCrossfadeTime", 0) / 1000.0
        max_overlap = _int("MaxCrossfadeTime", int(buffer_sec * 1000)) / 1000.0
        max_overlap = min(buffer_sec, max(0.0, max_overlap))
        min_overlap = min(max_overlap, max(0.0, min_overlap))

    raw_auto_milli = _int("AutoMixLvl", 354)
    trigger_db = _linear_milli_to_db(raw_auto_milli, floor_db=-48.0)
    # If AutoMixLvl is below the silence floor (e.g. legacy 1 = -60 dB), keep a conservative -25 dB cue
    if auto_mix and trigger_db <= trim_fall_db:
        trigger_db = -25.0

    short_guard_on = _int("XFadeSmallSam", 1) != 0
    min_track_sec = float(_int("XFadeSmallLvl", 30)) if short_guard_on else 0.0

    display_name = section.strip() or fallback_name
    slug = slugify_preset_name(display_name)
    cfg = CrossfadeConfig(
        enabled=True,
        preset=slug,
        lookahead_sec=buffer_sec,
        max_overlap_sec=max_overlap,
        min_overlap_sec=min_overlap,
        min_track_duration_sec=min_track_sec,
        enable_truncate=False,
        auto_mix=auto_mix,
        level_reference="peak_relative",
        trigger_db=trigger_db,
        trim_fall_enabled=trim_fall_on,
        trim_fall_db=trim_fall_db,
        trim_rise_enabled=trim_rise_on,
        trim_rise_db=trim_rise_db,
        smooth_ms=smooth_ms,
        fade_in_time_pct=fade_in_pct,
        fade_in_start_level=fade_in_lvl,
        fade_in_curve=fade_in_curve,
        fade_out_time_pct=fade_out_pct,
        fade_out_end_level=fade_out_lvl,
        fade_out_curve=fade_out_curve,
    )
    return display_name, cfg


def parse_preset_text(text: str, fallback_name: str = "Imported Preset") -> tuple[str, CrossfadeConfig]:
    """
    Parse either a JSON preset payload or an INI/.apf preset text into ``(display_name, CrossfadeConfig)``.
    """
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Preset data is empty")

    if cleaned.startswith("{"):
        raw = json.loads(cleaned)
        if not isinstance(raw, dict):
            raise ValueError("JSON preset must be an object")
        display_name = str(raw.get("name") or raw.get("preset") or fallback_name).strip()
        slug = slugify_preset_name(display_name)
        valid_fields = {f.name for f in fields(CrossfadeConfig)}
        overrides: dict[str, Any] = {k: v for k, v in raw.items() if k in valid_fields}
        base_preset = str(raw.get("preset", "radio"))
        if base_preset not in PRESETS:
            base_preset = "radio"
        cfg = CrossfadeConfig.from_preset(base_preset, overrides)
        cfg.preset = slug
        # Enforce safe bounds
        cfg.lookahead_sec = max(3.0, min(30.0, float(cfg.lookahead_sec)))
        cfg.max_overlap_sec = min(cfg.lookahead_sec, max(0.0, float(cfg.max_overlap_sec)))
        cfg.min_overlap_sec = min(cfg.max_overlap_sec, max(0.0, float(cfg.min_overlap_sec)))
        return display_name, cfg

    return parse_ini_preset(cleaned, fallback_name=fallback_name)


def export_preset_json(cfg: CrossfadeConfig, display_name: str | None = None) -> str:
    """Serialize a CrossfadeConfig into a compact, shareable JSON string."""
    payload: dict[str, Any] = {
        "name": display_name or PRESET_TITLES.get(cfg.preset, cfg.preset.replace("_", " ").title()),
        **cfg.to_dict(),
    }
    return json.dumps(payload, separators=(",", ":"))


def save_preset_file(
    cfg: CrossfadeConfig,
    display_name: str,
    presets_dir: str | Path | None = None,
) -> tuple[str, Path]:
    """Save a preset to ``<presets_dir>/<slug>.json`` and return ``(slug, path)``."""
    target = get_presets_dir(presets_dir)
    target.mkdir(parents=True, exist_ok=True)
    slug = slugify_preset_name(display_name)
    cfg_copy = CrossfadeConfig.from_preset("radio", {**cfg.to_dict(), "preset": slug})
    cfg_copy.preset = slug
    payload = {"name": display_name.strip() or slug, **cfg_copy.to_dict()}
    out_path = target / f"{slug}.json"
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return slug, out_path


def save_current_preset(
    cfg: CrossfadeConfig,
    presets_dir: str | Path | None = None,
) -> Path | None:
    """
    Pseudo-save tweaked slider settings into ``<presets_dir>/current.json``.

    Returns the written path, or ``None`` if the presets directory is not writable.
    """
    target = get_presets_dir(presets_dir)
    try:
        target.mkdir(parents=True, exist_ok=True)
        cfg_copy = CrossfadeConfig.from_preset("radio", {**cfg.to_dict(), "preset": PRESET_CURRENT})
        cfg_copy.preset = PRESET_CURRENT
        payload = {"name": CURRENT_PRESET_TITLE, **cfg_copy.to_dict()}
        out_path = target / f"{PRESET_CURRENT}.json"
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return out_path
    except OSError as err:
        LOGGER.debug("Could not write current working preset to %s: %s", target, err)
        return None


def delete_preset_file(
    slug: str,
    presets_dir: str | Path | None = None,
) -> Path:
    """
    Delete a preset file by slug from ``presets_dir``.

    Protects the built-in fallback default ``radio`` and active ``current`` working preset.
    """
    key = slug.strip().lower()
    if key in ("", "custom", PRESET_CURRENT):
        raise ValueError("Cannot delete the active 'Current' working preset; select a saved preset to delete.")
    if key == "radio":
        raise ValueError("Cannot delete the default 'Radio' preset.")

    target = get_presets_dir(presets_dir)
    if not target.is_dir():
        raise FileNotFoundError(f"Presets directory not found: {target}")

    json_path = target / f"{key}.json"
    if json_path.is_file():
        json_path.unlink()
        return json_path

    for apf in target.glob("*.apf"):
        if slugify_preset_name(apf.stem) == key:
            apf.unlink()
            return apf

    raise FileNotFoundError(f"Preset '{key}' does not exist in {target}")


def list_presets(presets_dir: str | Path | None = None) -> list[tuple[str, str]]:
    """
    Return alphabetically ordered ``[(slug, display_title), ...]`` of all available presets.

    Populates defaults on first call. When ``presets_dir`` exists on disk, reflects
    the actual preset files present (so deleted presets disappear cleanly), ensuring
    ``radio`` is always available as the fallback default. Falls back to built-in
    ``PRESETS`` if disk is unavailable.
    """
    ensure_default_presets(presets_dir)
    target = get_presets_dir(presets_dir)

    if not target.is_dir():
        return sorted(
            [(slug, PRESET_TITLES.get(slug, slug.replace("_", " ").title())) for slug in PRESETS],
            key=lambda item: (item[1].lower(), item[0]),
        )

    disk_found: dict[str, str] = {}
    disk_files = sorted(
        [*target.glob("*.json"), *target.glob("*.apf")],
        key=lambda p: (p.suffix != ".json", p.stem.lower()),
    )
    for fpath in disk_files:
        raw_stem = fpath.stem.strip().lower()
        slug = PRESET_CURRENT if raw_stem == PRESET_CURRENT else slugify_preset_name(fpath.stem)
        if fpath.suffix.lower() == ".json":
            try:
                raw = json.loads(fpath.read_text(encoding="utf-8"))
                title = (
                    CURRENT_PRESET_TITLE
                    if slug == PRESET_CURRENT
                    else str(raw.get("name") or fpath.stem.replace("_", " ").title())
                )
                # MA appends "(Default)" automatically to the default option
                if slug == "radio" and title == "Radio (Default)":
                    title = "Radio"
            except Exception:
                continue
            disk_found[slug] = title
        elif slug not in disk_found:
            # Support dropping raw .apf files directly into the folder
            try:
                title, _ = parse_ini_preset(
                    fpath.read_text(encoding="utf-8", errors="replace"), fpath.stem
                )
                disk_found[slug] = title
            except Exception:
                continue

    if not disk_found:
        return sorted(
            [(slug, PRESET_TITLES.get(slug, slug.replace("_", " ").title())) for slug in PRESETS],
            key=lambda item: (item[1].lower(), item[0]),
        )

    if "radio" not in disk_found:
        disk_found["radio"] = PRESET_TITLES["radio"]

    return sorted(disk_found.items(), key=lambda item: (item[1].lower(), item[0]))


def load_preset_by_slug(
    slug: str, presets_dir: str | Path | None = None
) -> CrossfadeConfig | None:
    """Load a preset by slug from disk first (allowing user overrides), then built-ins."""
    ensure_default_presets(presets_dir)
    key = slug.strip().lower()
    target = get_presets_dir(presets_dir)

    if target.is_dir():
        json_path = target / f"{key}.json"
        if json_path.is_file():
            try:
                _, cfg = parse_preset_text(json_path.read_text(encoding="utf-8"), fallback_name=key)
                cfg.preset = key
                return cfg
            except Exception as err:
                LOGGER.warning("Failed to load preset %s: %s", json_path, err)

        # Fallback: match any .apf whose slugified stem equals key
        for apf in target.glob("*.apf"):
            if slugify_preset_name(apf.stem) == key:
                try:
                    _, cfg = parse_ini_preset(apf.read_text(encoding="utf-8", errors="replace"), apf.stem)
                    cfg.preset = key
                    return cfg
                except Exception as err:
                    LOGGER.warning("Failed to load preset %s: %s", apf, err)

    if key in PRESETS:
        return CrossfadeConfig.from_preset(key)
    return None
