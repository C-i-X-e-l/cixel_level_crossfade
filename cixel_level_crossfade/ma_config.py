"""Native Music Assistant ConfigEntry definitions, editable preset sliders, and Import/Export actions."""

from __future__ import annotations

from typing import Any

from .config import CrossfadeConfig
from .presets import (
    CURRENT_PRESET_TITLE,
    PRESET_CURRENT,
    delete_preset_file,
    export_preset_json,
    list_presets,
    load_preset_by_slug,
    parse_preset_text,
    save_current_preset,
    save_preset_file,
)

CONF_PLAYER_QUEUES = "player_queues"
CONF_CROSSFADE_MODE = "crossfade_mode"
LEVEL_CROSSFADE_VALUE = "level_crossfade"
CATEGORY_CROSSFADE = "crossfade"

# Global Player Queues config keys (appear under Crossfade when Smart crossfade (level-triggered) is selected)
CONF_LEVEL_PRESET = "level_crossfade_preset"
CONF_LEVEL_LOOKAHEAD = "level_crossfade_lookahead"
CONF_LEVEL_TRIGGER_DB = "level_crossfade_trigger_db"
CONF_LEVEL_REFERENCE = "level_crossfade_reference"
CONF_LEVEL_MIN_OVERLAP = "level_crossfade_min_overlap"
CONF_LEVEL_MAX_OVERLAP = "level_crossfade_max_overlap"
CONF_LEVEL_FADE_OUT_CURVE = "level_crossfade_fade_out_curve"
CONF_LEVEL_FADE_IN_PCT = "level_crossfade_fade_in_pct"
CONF_LEVEL_TRIM_FALL_DB = "level_crossfade_trim_fall_db"
CONF_LEVEL_TRIM_RISE_DB = "level_crossfade_trim_rise_db"
CONF_LEVEL_SMOOTH_MS = "level_crossfade_smooth_ms"
CONF_LEVEL_MIN_TRACK_DURATION = "level_crossfade_min_track_duration"

# Preset management & Import/Export controls
CONF_LEVEL_PRESET_NAME = "level_crossfade_preset_name"
CONF_LEVEL_PRESET_DATA = "level_crossfade_preset_data"
ACTION_LOAD_PRESET = "level_crossfade_load_preset"
ACTION_SAVE_PRESET = "level_crossfade_save_preset"
ACTION_DELETE_PRESET = "level_crossfade_delete_preset"
ACTION_EXPORT_PRESET = "level_crossfade_export_preset"
ACTION_IMPORT_PRESET = "level_crossfade_import_preset"

SLIDER_KEYS: tuple[str, ...] = (
    CONF_LEVEL_LOOKAHEAD,
    CONF_LEVEL_TRIGGER_DB,
    CONF_LEVEL_REFERENCE,
    CONF_LEVEL_MIN_OVERLAP,
    CONF_LEVEL_MAX_OVERLAP,
    CONF_LEVEL_FADE_OUT_CURVE,
    CONF_LEVEL_FADE_IN_PCT,
    CONF_LEVEL_TRIM_FALL_DB,
    CONF_LEVEL_TRIM_RISE_DB,
    CONF_LEVEL_SMOOTH_MS,
    CONF_LEVEL_MIN_TRACK_DURATION,
)

DEFAULT_PRESET = "radio"
DEFAULT_LOOKAHEAD = 20
DEFAULT_TRIGGER_DB = -25
DEFAULT_REFERENCE = "peak_relative"
DEFAULT_MIN_OVERLAP = 0.05
DEFAULT_MAX_OVERLAP = 8.5
DEFAULT_FADE_OUT_CURVE = 1.7
DEFAULT_FADE_IN_PCT = 0
DEFAULT_TRIM_FALL_DB = -46
DEFAULT_TRIM_RISE_DB = -24
DEFAULT_SMOOTH_MS = 20
DEFAULT_MIN_TRACK_DURATION = 0

# Flat English translation keys merged into music_assistant/translations/en.json
TRANSLATION_ENTRIES: dict[str, str] = {
    "core.player_queues.config_entries.crossfade_mode.options.level_crossfade": (
        "Smart crossfade (level-triggered)"
    ),
    "common.config_entries.smart_fades_mode.options.level_crossfade": (
        "Smart crossfade (level-triggered)"
    ),
    "core.player_queues.config_entries.crossfade_mode.description": (
        "The crossfade type to use when crossfade is enabled. Beat-matched smart crossfade "
        "aligns beats using audio analysis; level-triggered smart crossfade detects track "
        "end/start audio levels for crisp, asymmetric transitions without stepping on cold endings."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_PRESET}.label": "Level-triggered preset",
    f"core.player_queues.config_entries.{CONF_LEVEL_PRESET}.description": (
        "Choose a preset from /data/crossfade_presets/. Editing any slider below and clicking Save "
        "automatically stores your working tweaks in the 'Current' preset so your saved presets stay intact."
    ),
    f"core.player_queues.config_entries.{ACTION_LOAD_PRESET}.label": "Load selected preset into sliders",
    f"core.player_queues.config_entries.{ACTION_LOAD_PRESET}.description": (
        "Populates all sliders below with the selected preset's values so you can inspect or tweak them."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_LOOKAHEAD}.label": "Lookahead buffer (seconds)",
    f"core.player_queues.config_entries.{CONF_LEVEL_LOOKAHEAD}.description": (
        "Outgoing track tail window scanned to detect fade-outs and trim trailing silence."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_TRIGGER_DB}.label": "Trigger threshold (dB)",
    f"core.player_queues.config_entries.{CONF_LEVEL_TRIGGER_DB}.description": (
        "Outgoing level drop where the incoming track starts. Higher values (e.g. -9 dB) overlap "
        "earlier; lower values (e.g. -25 dB) wait longer so hard endings and quiet outros aren't stepped on."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_REFERENCE}.label": "Level reference",
    f"core.player_queues.config_entries.{CONF_LEVEL_REFERENCE}.description": (
        "How the trigger threshold is measured. Peak-relative adapts automatically to volume "
        "normalization and quieter acoustic tracks."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_REFERENCE}.options.peak_relative": (
        "Peak-relative (adapts to track loudness)"
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_REFERENCE}.options.absolute": (
        "Absolute (relative to 0 dBFS)"
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_MIN_OVERLAP}.label": "Minimum overlap floor (seconds)",
    f"core.player_queues.config_entries.{CONF_LEVEL_MIN_OVERLAP}.description": (
        "Minimum overlap duration between tracks (e.g. 0.05 s lets cold endings finish cleanly "
        "without stepping on them)."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_MAX_OVERLAP}.label": "Maximum overlap cap (seconds)",
    f"core.player_queues.config_entries.{CONF_LEVEL_MAX_OVERLAP}.description": (
        "Maximum allowed overlap duration on long fade-outs (0 = Gap Killer only, no overlap)."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_FADE_OUT_CURVE}.label": "Fade-out curve exponent",
    f"core.player_queues.config_entries.{CONF_LEVEL_FADE_OUT_CURVE}.description": (
        "Outgoing fade curve shape (1.0 = linear, 1.7 = smooth radio ramp-down, 2.0 = steeper duck)."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_FADE_IN_PCT}.label": "Incoming fade-in (% of overlap)",
    f"core.player_queues.config_entries.{CONF_LEVEL_FADE_IN_PCT}.description": (
        "0% starts the incoming track immediately at 100% volume (radio style); 100% fades in "
        "across the full overlap."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_TRIM_FALL_DB}.label": "Trailing silence floor (dB)",
    f"core.player_queues.config_entries.{CONF_LEVEL_TRIM_FALL_DB}.description": (
        "Gap Killer trims outgoing silence below this floor."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_TRIM_RISE_DB}.label": "Leading silence floor (dB)",
    f"core.player_queues.config_entries.{CONF_LEVEL_TRIM_RISE_DB}.description": (
        "Gap Killer trims incoming silence below this floor (soft acoustic intros are protected "
        "in peak-relative mode)."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_SMOOTH_MS}.label": "Gap Killer smoothing (ms)",
    f"core.player_queues.config_entries.{CONF_LEVEL_SMOOTH_MS}.description": (
        "Anti-click micro-ramp applied at Gap Killer silence cuts."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_MIN_TRACK_DURATION}.label": (
        "Minimum track duration (seconds)"
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_MIN_TRACK_DURATION}.description": (
        "Skip overlapping tracks shorter than this duration (0 = apply to all tracks)."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_PRESET_NAME}.label": "Preset name",
    f"core.player_queues.config_entries.{CONF_LEVEL_PRESET_NAME}.description": (
        "Name for the saved preset (enter a name to save 'Current' permanently, or leave blank to "
        "update the currently selected named preset)."
    ),
    f"core.player_queues.config_entries.{ACTION_SAVE_PRESET}.label": "Save current settings as preset",
    f"core.player_queues.config_entries.{ACTION_SAVE_PRESET}.description": (
        "Saves the active settings into /data/crossfade_presets/. Click Save at the bottom first "
        "if you have unsaved slider edits."
    ),
    f"core.player_queues.config_entries.{ACTION_DELETE_PRESET}.label": "Delete selected preset",
    f"core.player_queues.config_entries.{ACTION_DELETE_PRESET}.description": (
        "Deletes the currently selected preset file from /data/crossfade_presets/ (cannot delete Radio or Current)."
    ),
    f"core.player_queues.config_entries.{CONF_LEVEL_PRESET_DATA}.label": "Preset data (JSON or INI)",
    f"core.player_queues.config_entries.{CONF_LEVEL_PRESET_DATA}.description": (
        "Click Export to populate JSON for your current settings, or paste JSON / INI preset text and click Import."
    ),
    f"core.player_queues.config_entries.{ACTION_EXPORT_PRESET}.label": "Export current settings to JSON",
    f"core.player_queues.config_entries.{ACTION_EXPORT_PRESET}.description": (
        "Populates the Preset data field above with shareable JSON for your active settings."
    ),
    f"core.player_queues.config_entries.{ACTION_IMPORT_PRESET}.label": "Import preset from Preset data",
    f"core.player_queues.config_entries.{ACTION_IMPORT_PRESET}.description": (
        "Parses JSON or INI text from Preset data, saves it to /data/crossfade_presets/, and loads it into the sliders."
    ),
}


def build_level_crossfade_entries(mass: Any = None) -> list[Any]:
    """
    Build native Music Assistant ConfigEntry objects for Smart crossfade (level-triggered).

    All sliders are directly editable whenever level-triggered crossfade is active so any
    preset can be loaded, tweaked live on the next song (auto-saved to the 'Current' working
    preset), and saved permanently under any name.
    """
    from music_assistant_models.config_entries import ConfigEntry, ConfigValueOption
    from music_assistant_models.enums import ConfigEntryType

    presets = list_presets()
    if (
        mass is not None
        and str(_get_raw(mass, CONF_LEVEL_PRESET, DEFAULT_PRESET)).strip().lower() == PRESET_CURRENT
        and not any(slug == PRESET_CURRENT for slug, _ in presets)
    ):
        presets.append((PRESET_CURRENT, CURRENT_PRESET_TITLE))
        presets.sort(key=lambda item: (item[1].lower(), item[0]))

    preset_options = [
        ConfigValueOption(value=slug, title=title) for slug, title in presets
    ]

    mode_common = {
        "category": CATEGORY_CROSSFADE,
        "depends_on": CONF_CROSSFADE_MODE,
        "depends_on_value": LEVEL_CROSSFADE_VALUE,
        "requires_reload": False,
    }

    return [
        # Preset selector + immediate Load button
        ConfigEntry(
            key=CONF_LEVEL_PRESET,
            type=ConfigEntryType.STRING,
            options=preset_options,
            default_value=DEFAULT_PRESET,
            immediate_apply=True,
            advanced=False,
            **mode_common,
        ),
        ConfigEntry(
            key=ACTION_LOAD_PRESET,
            type=ConfigEntryType.ACTION,
            action=ACTION_LOAD_PRESET,
            immediate_apply=True,
            advanced=False,
            **mode_common,
        ),
        # Primary sliders (always editable when level-triggered mode is active)
        ConfigEntry(
            key=CONF_LEVEL_LOOKAHEAD,
            type=ConfigEntryType.INTEGER,
            range=(3, 30),
            default_value=DEFAULT_LOOKAHEAD,
            advanced=False,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_TRIGGER_DB,
            type=ConfigEntryType.INTEGER,
            range=(-48, -1),
            default_value=DEFAULT_TRIGGER_DB,
            advanced=False,
            **mode_common,
        ),
        # Advanced tuning sliders (always editable under Show advanced settings)
        ConfigEntry(
            key=CONF_LEVEL_REFERENCE,
            type=ConfigEntryType.STRING,
            options=[
                ConfigValueOption("peak_relative"),
                ConfigValueOption("absolute"),
            ],
            default_value=DEFAULT_REFERENCE,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_MIN_OVERLAP,
            type=ConfigEntryType.FLOAT,
            range=(0, 5),
            default_value=DEFAULT_MIN_OVERLAP,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_MAX_OVERLAP,
            type=ConfigEntryType.FLOAT,
            range=(0, 30),
            default_value=DEFAULT_MAX_OVERLAP,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_FADE_OUT_CURVE,
            type=ConfigEntryType.FLOAT,
            range=(0.5, 4.0),
            default_value=DEFAULT_FADE_OUT_CURVE,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_FADE_IN_PCT,
            type=ConfigEntryType.INTEGER,
            range=(0, 100),
            default_value=DEFAULT_FADE_IN_PCT,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_TRIM_FALL_DB,
            type=ConfigEntryType.INTEGER,
            range=(-60, -10),
            default_value=DEFAULT_TRIM_FALL_DB,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_TRIM_RISE_DB,
            type=ConfigEntryType.INTEGER,
            range=(-50, -6),
            default_value=DEFAULT_TRIM_RISE_DB,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_SMOOTH_MS,
            type=ConfigEntryType.INTEGER,
            range=(0, 100),
            default_value=DEFAULT_SMOOTH_MS,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_MIN_TRACK_DURATION,
            type=ConfigEntryType.INTEGER,
            range=(0, 120),
            default_value=DEFAULT_MIN_TRACK_DURATION,
            advanced=True,
            **mode_common,
        ),
        # Preset Save / Delete / Export / Import (Show advanced settings)
        ConfigEntry(
            key=CONF_LEVEL_PRESET_NAME,
            type=ConfigEntryType.STRING,
            default_value="",
            required=False,
            immediate_apply=True,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=ACTION_SAVE_PRESET,
            type=ConfigEntryType.ACTION,
            action=ACTION_SAVE_PRESET,
            immediate_apply=True,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=ACTION_DELETE_PRESET,
            type=ConfigEntryType.ACTION,
            action=ACTION_DELETE_PRESET,
            immediate_apply=True,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=CONF_LEVEL_PRESET_DATA,
            type=ConfigEntryType.STRING,
            default_value="",
            required=False,
            immediate_apply=True,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=ACTION_EXPORT_PRESET,
            type=ConfigEntryType.ACTION,
            action=ACTION_EXPORT_PRESET,
            advanced=True,
            **mode_common,
        ),
        ConfigEntry(
            key=ACTION_IMPORT_PRESET,
            type=ConfigEntryType.ACTION,
            action=ACTION_IMPORT_PRESET,
            immediate_apply=True,
            advanced=True,
            **mode_common,
        ),
    ]


def _get_raw(mass: Any, key: str, default: Any) -> Any:
    if mass is None or not hasattr(mass, "config"):
        return default
    val = mass.config.get_raw_core_config_value(CONF_PLAYER_QUEUES, key, default)
    return default if val is None else val


def _cfg_to_slider_values(cfg: CrossfadeConfig) -> dict[str, Any]:
    return {
        CONF_LEVEL_LOOKAHEAD: int(round(max(3.0, min(30.0, cfg.lookahead_sec)))),
        CONF_LEVEL_TRIGGER_DB: int(round(max(-48.0, min(-1.0, cfg.trigger_db)))),
        CONF_LEVEL_REFERENCE: cfg.level_reference,
        CONF_LEVEL_MIN_OVERLAP: round(max(0.0, min(5.0, float(cfg.min_overlap_sec))), 2),
        CONF_LEVEL_MAX_OVERLAP: round(max(0.0, min(30.0, float(cfg.max_overlap_sec))), 2),
        CONF_LEVEL_FADE_OUT_CURVE: round(max(0.5, min(4.0, float(cfg.fade_out_curve))), 2),
        CONF_LEVEL_FADE_IN_PCT: int(round(max(0.0, min(100.0, cfg.fade_in_time_pct)))),
        CONF_LEVEL_TRIM_FALL_DB: int(round(max(-60.0, min(-10.0, cfg.trim_fall_db)))),
        CONF_LEVEL_TRIM_RISE_DB: int(round(max(-50.0, min(-6.0, cfg.trim_rise_db)))),
        CONF_LEVEL_SMOOTH_MS: int(round(max(0.0, min(100.0, cfg.smooth_ms)))),
        CONF_LEVEL_MIN_TRACK_DURATION: int(round(max(0.0, min(120.0, cfg.min_track_duration_sec)))),
    }


def _persist_values(mass: Any, values: dict[str, Any]) -> None:
    for key, val in values.items():
        mass.config.set_raw_core_config_value(CONF_PLAYER_QUEUES, key, val)
    if hasattr(mass.config, "save"):
        mass.config.save(immediate=True)


def get_lookahead_from_mass(mass: Any) -> float:
    """Read the live lookahead buffer duration (seconds) directly from the active slider."""
    try:
        return max(3.0, float(_get_raw(mass, CONF_LEVEL_LOOKAHEAD, DEFAULT_LOOKAHEAD)))
    except (TypeError, ValueError):
        return float(DEFAULT_LOOKAHEAD)


def config_from_mass(mass: Any) -> CrossfadeConfig:
    """
    Build a CrossfadeConfig directly from the live sliders in Music Assistant.

    Sliders are always the active source of truth so any preset can be tweaked live
    without switching into a separate mode.
    """
    preset = str(_get_raw(mass, CONF_LEVEL_PRESET, DEFAULT_PRESET)).lower().strip() or DEFAULT_PRESET
    lookahead = max(3.0, float(_get_raw(mass, CONF_LEVEL_LOOKAHEAD, DEFAULT_LOOKAHEAD)))
    max_overlap = min(
        lookahead, max(0.0, float(_get_raw(mass, CONF_LEVEL_MAX_OVERLAP, DEFAULT_MAX_OVERLAP)))
    )
    min_overlap = min(
        max_overlap, max(0.0, float(_get_raw(mass, CONF_LEVEL_MIN_OVERLAP, DEFAULT_MIN_OVERLAP)))
    )
    ref = str(_get_raw(mass, CONF_LEVEL_REFERENCE, DEFAULT_REFERENCE))
    if ref not in ("peak_relative", "absolute"):
        ref = DEFAULT_REFERENCE

    cfg = CrossfadeConfig.from_preset(
        "radio",
        {
            "enabled": True,
            "auto_mix": max_overlap > 0.0,
            "lookahead_sec": lookahead,
            "trigger_db": float(_get_raw(mass, CONF_LEVEL_TRIGGER_DB, DEFAULT_TRIGGER_DB)),
            "level_reference": ref,
            "min_overlap_sec": min_overlap,
            "max_overlap_sec": max_overlap,
            "fade_out_curve": max(
                0.1, float(_get_raw(mass, CONF_LEVEL_FADE_OUT_CURVE, DEFAULT_FADE_OUT_CURVE))
            ),
            "fade_in_time_pct": min(
                100.0, max(0.0, float(_get_raw(mass, CONF_LEVEL_FADE_IN_PCT, DEFAULT_FADE_IN_PCT)))
            ),
            "trim_fall_db": float(_get_raw(mass, CONF_LEVEL_TRIM_FALL_DB, DEFAULT_TRIM_FALL_DB)),
            "trim_rise_db": float(_get_raw(mass, CONF_LEVEL_TRIM_RISE_DB, DEFAULT_TRIM_RISE_DB)),
            "smooth_ms": max(0.0, float(_get_raw(mass, CONF_LEVEL_SMOOTH_MS, DEFAULT_SMOOTH_MS))),
            "min_track_duration_sec": max(
                0.0,
                float(_get_raw(mass, CONF_LEVEL_MIN_TRACK_DURATION, DEFAULT_MIN_TRACK_DURATION)),
            ),
        },
    )
    cfg.preset = preset
    return cfg


def on_level_crossfade_config_updated(mass: Any, changed_keys: set[str]) -> str | None:
    """
    Keep presets and live sliders synchronized whenever Player Queues config is saved.

    - If any tuning slider changed: pseudo-save the live slider parameters to the working
      ``Current`` preset (``/data/crossfade_presets/current.json``) and mark ``Current`` as
      the active preset so named presets stay clean and tweaks remain recoverable.
    - If only the Preset dropdown changed: load that preset's parameters into the stored
      sliders immediately (without overwriting ``current.json``) so the next track plays it.
    """
    sliders_changed = any(f"values/{k}" in changed_keys for k in SLIDER_KEYS)
    preset_changed = f"values/{CONF_LEVEL_PRESET}" in changed_keys

    if sliders_changed:
        cfg = config_from_mass(mass)
        cfg.preset = PRESET_CURRENT
        save_current_preset(cfg)
        _persist_values(mass, {CONF_LEVEL_PRESET: PRESET_CURRENT})
        return PRESET_CURRENT

    if preset_changed:
        selected = str(_get_raw(mass, CONF_LEVEL_PRESET, DEFAULT_PRESET)).strip().lower()
        loaded = load_preset_by_slug(selected)
        if loaded is None:
            return None
        _persist_values(mass, _cfg_to_slider_values(loaded))
        return selected

    return None


def handle_level_crossfade_action(mass: Any, action: str) -> tuple[Any, ...]:
    """
    Execute Load / Save / Delete / Export / Import preset actions for PlayerQueuesController.

    Returns updated config entries with refreshed preset options and live slider values so
    Music Assistant re-renders the settings form in place.
    """
    from music_assistant_models.errors import InvalidDataError

    from music_assistant.controllers.player_queues.config import core_config_entries

    if action == ACTION_LOAD_PRESET:
        selected = str(_get_raw(mass, CONF_LEVEL_PRESET, DEFAULT_PRESET)).strip().lower()
        loaded = load_preset_by_slug(selected)
        if loaded is None:
            raise InvalidDataError(f"Preset '{selected}' not found.")
        slider_vals = _cfg_to_slider_values(loaded)
        _persist_values(mass, {CONF_LEVEL_PRESET: selected, **slider_vals})
        updated_values: dict[str, Any] = {CONF_LEVEL_PRESET: selected, **slider_vals}

    elif action == ACTION_SAVE_PRESET:
        cfg = config_from_mass(mass)
        selected = str(_get_raw(mass, CONF_LEVEL_PRESET, DEFAULT_PRESET)).strip().lower()
        name_input = str(_get_raw(mass, CONF_LEVEL_PRESET_NAME, "")).strip()
        if name_input:
            display_name = name_input
        elif selected in ("", "custom", PRESET_CURRENT):
            raise InvalidDataError(
                "Enter a Preset name above to save your Current tweaks as a named preset."
            )
        else:
            # Blank name updates the currently selected named preset in place
            existing_titles = dict(list_presets())
            display_name = existing_titles.get(selected, selected.replace("_", " ").title())
        slug, _ = save_preset_file(cfg, display_name)
        exported = export_preset_json(cfg, display_name=display_name)
        slider_vals = _cfg_to_slider_values(cfg)
        all_vals = {
            CONF_LEVEL_PRESET: slug,
            CONF_LEVEL_PRESET_NAME: "",
            CONF_LEVEL_PRESET_DATA: exported,
            **slider_vals,
        }
        _persist_values(mass, all_vals)
        updated_values = all_vals

    elif action == ACTION_DELETE_PRESET:
        selected = str(_get_raw(mass, CONF_LEVEL_PRESET, DEFAULT_PRESET)).strip().lower()
        try:
            delete_preset_file(selected)
        except Exception as err:
            raise InvalidDataError(str(err)) from err
        fallback_cfg = load_preset_by_slug(DEFAULT_PRESET) or CrossfadeConfig.from_preset(DEFAULT_PRESET)
        slider_vals = _cfg_to_slider_values(fallback_cfg)
        all_vals = {
            CONF_LEVEL_PRESET: DEFAULT_PRESET,
            CONF_LEVEL_PRESET_NAME: "",
            CONF_LEVEL_PRESET_DATA: "",
            **slider_vals,
        }
        _persist_values(mass, all_vals)
        updated_values = all_vals

    elif action == ACTION_EXPORT_PRESET:
        cfg = config_from_mass(mass)
        selected = str(_get_raw(mass, CONF_LEVEL_PRESET, DEFAULT_PRESET)).strip().lower()
        existing_titles = dict(list_presets())
        name_hint = (
            str(_get_raw(mass, CONF_LEVEL_PRESET_NAME, "")).strip()
            or existing_titles.get(selected)
            or None
        )
        exported = export_preset_json(cfg, display_name=name_hint)
        _persist_values(mass, {CONF_LEVEL_PRESET_DATA: exported})
        updated_values = {CONF_LEVEL_PRESET_DATA: exported}

    elif action == ACTION_IMPORT_PRESET:
        raw_text = str(_get_raw(mass, CONF_LEVEL_PRESET_DATA, "")).strip()
        if not raw_text:
            raise InvalidDataError("Paste a JSON or INI preset into 'Preset data' before clicking Import.")
        name_override = str(_get_raw(mass, CONF_LEVEL_PRESET_NAME, "")).strip()
        try:
            parsed_name, cfg = parse_preset_text(raw_text, fallback_name=name_override or "Imported Preset")
        except Exception as err:
            raise InvalidDataError(f"Invalid preset data: {err}") from err
        final_name = name_override or parsed_name
        slug, _ = save_preset_file(cfg, final_name)
        exported = export_preset_json(cfg, display_name=final_name)
        slider_vals = _cfg_to_slider_values(cfg)
        all_vals = {
            CONF_LEVEL_PRESET: slug,
            CONF_LEVEL_PRESET_NAME: "",
            CONF_LEVEL_PRESET_DATA: exported,
            **slider_vals,
        }
        _persist_values(mass, all_vals)
        updated_values = all_vals

    else:
        raise InvalidDataError(f"Unknown level crossfade action: {action}")

    entries = core_config_entries(mass)
    for entry in entries:
        if entry.key in updated_values:
            entry.value = updated_values[entry.key]
    return entries
