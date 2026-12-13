"""Unit tests for the /data/crossfade_presets/ store and JSON/INI import-export."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cixel_level_crossfade.config import PRESETS, CrossfadeConfig
from cixel_level_crossfade.presets import (
    CURRENT_PRESET_TITLE,
    PRESET_CURRENT,
    delete_preset_file,
    ensure_default_presets,
    export_preset_json,
    list_presets,
    load_preset_by_slug,
    parse_ini_preset,
    parse_preset_text,
    save_current_preset,
    save_preset_file,
    slugify_preset_name,
)


def test_ensure_default_presets_populates_all_eight_profiles(tmp_path: Path) -> None:
    pdir = tmp_path / "crossfade_presets"
    created = ensure_default_presets(pdir)
    assert created == pdir
    json_files = sorted(p.stem for p in pdir.glob("*.json"))
    assert set(json_files) == set(PRESETS.keys())
    assert len(json_files) == 8

    # Calling again does not overwrite user edits
    radio_file = pdir / "radio.json"
    edited = json.loads(radio_file.read_text(encoding="utf-8"))
    edited["trigger_db"] = -11.0
    radio_file.write_text(json.dumps(edited), encoding="utf-8")

    ensure_default_presets(pdir)
    reloaded = load_preset_by_slug("radio", pdir)
    assert reloaded is not None
    assert reloaded.trigger_db == -11.0


def test_export_and_import_json_roundtrip(tmp_path: Path) -> None:
    pdir = tmp_path / "crossfade_presets"
    orig = CrossfadeConfig.from_preset(
        "radio",
        {"trigger_db": -7.5, "fade_out_curve": 1.85, "min_overlap_sec": 0.2, "max_overlap_sec": 9.0},
    )
    exported = export_preset_json(orig, display_name="Late Night")
    name, parsed = parse_preset_text(exported)
    assert name == "Late Night"
    assert parsed.trigger_db == -7.5
    assert parsed.fade_out_curve == 1.85
    assert parsed.min_overlap_sec == 0.2
    assert parsed.max_overlap_sec == 9.0

    slug, saved_path = save_preset_file(parsed, name, pdir)
    assert slug == "late_night"
    assert saved_path.is_file()

    listed = dict(list_presets(pdir))
    assert listed["late_night"] == "Late Night"


def test_import_legacy_ini_preset_format(tmp_path: Path) -> None:
    ini_text = """
[My Custom Radio]
BufferSize=20000
FadeInTime=0
FadeInLevel=0
FadeInCurve=1000
FadeOutTime=100
FadeOutLevel=0
FadeOutCurve=1700
AutoMix=1
AutoMixLvl=354
Crossfade=1
XFadeSmallSam=0
XFadeSmallLvl=15
KillGapRise=1
KillGapFall=1
TrimLevelRise=63
TrimLevelFall=5
Smooth=1
SmoothLvl=20
MinCrossfadeTime=50
MaxCrossfadeTime=8500
"""
    name, cfg = parse_preset_text(ini_text)
    assert name == "My Custom Radio"
    assert cfg.lookahead_sec == 20.0
    assert cfg.fade_in_time_pct == 0.0
    assert cfg.fade_out_curve == 1.7
    assert cfg.trigger_db == pytest.approx(-9.0, abs=0.1)
    assert cfg.min_overlap_sec == 0.05
    assert cfg.max_overlap_sec == 8.5
    assert cfg.trim_rise_db == pytest.approx(-24.0, abs=0.1)
    assert cfg.trim_fall_db == pytest.approx(-46.0, abs=0.1)
    assert cfg.smooth_ms == 20.0
    assert cfg.min_track_duration_sec == 0.0

    # Dropping an .apf file directly into presets_dir makes it auto-discoverable
    pdir = tmp_path / "crossfade_presets"
    ensure_default_presets(pdir)
    (pdir / "MyCustomRadio.apf").write_text(ini_text, encoding="utf-8")
    listed = dict(list_presets(pdir))
    assert "mycustomradio" in listed
    loaded = load_preset_by_slug("mycustomradio", pdir)
    assert loaded is not None
    assert loaded.fade_out_curve == 1.7


def test_import_ini_fixed_classic_and_gap_killer() -> None:
    classic_ini = "[Fixed 5s]\nBufferSize=5000\nCrossfade=1\nAutoMix=0\nFadeOutCurve=1750\n"
    _, classic = parse_ini_preset(classic_ini)
    assert classic.min_overlap_sec == 5.0
    assert classic.max_overlap_sec == 5.0
    assert classic.fade_out_curve == 1.75

    gk_ini = "[No Overlap]\nBufferSize=5000\nCrossfade=0\nAutoMix=0\n"
    _, gk = parse_ini_preset(gk_ini)
    assert gk.auto_mix is False
    assert gk.max_overlap_sec == 0.0

    # Legacy AutoMixLvl=1 (below silence floor) defaults to conservative -25 dB cue
    low_ini = "[RadioLow]\nBufferSize=20000\nCrossfade=1\nAutoMix=1\nAutoMixLvl=1\nTrimLevelFall=5\n"
    _, low = parse_ini_preset(low_ini)
    assert low.trigger_db == -25.0


def test_slugify_avoids_reserved_names() -> None:
    assert slugify_preset_name("Custom") == "user_preset"
    assert slugify_preset_name("Current") == "user_preset"
    assert slugify_preset_name("  Holiday Mix #2! ") == "holiday_mix_2"


def test_save_current_preset_and_alphabetical_ordering(tmp_path: Path) -> None:
    pdir = tmp_path / "crossfade_presets"
    ensure_default_presets(pdir)
    assert PRESET_CURRENT not in dict(list_presets(pdir))

    tweaked = CrossfadeConfig.from_preset("radio", {"trigger_db": -14.0, "max_overlap_sec": 6.5})
    cur_path = save_current_preset(tweaked, pdir)
    assert cur_path is not None and cur_path.name == "current.json"

    listed = list_presets(pdir)
    titles = [title for _, title in listed]
    assert titles == sorted(titles, key=str.lower)
    assert (PRESET_CURRENT, CURRENT_PRESET_TITLE) in listed
    assert ("radio", "Radio") in listed

    loaded = load_preset_by_slug(PRESET_CURRENT, pdir)
    assert loaded is not None
    assert loaded.trigger_db == -14.0
    assert loaded.max_overlap_sec == 6.5


def test_untouched_legacy_radio_json_auto_upgrades_to_minus_25(tmp_path: Path) -> None:
    pdir = tmp_path / "crossfade_presets"
    pdir.mkdir(parents=True, exist_ok=True)
    # Simulate an untouched radio.json created by an earlier build (-9.0 dB + old label)
    legacy_radio = CrossfadeConfig.from_preset("radio", {"trigger_db": -9.0}).to_dict()
    legacy_radio["name"] = "Radio (Default)"
    (pdir / "radio.json").write_text(json.dumps(legacy_radio, indent=2), encoding="utf-8")

    loaded = load_preset_by_slug("radio", pdir)
    assert loaded is not None
    assert loaded.trigger_db == -25.0
    assert dict(list_presets(pdir))["radio"] == "Radio"


def test_delete_preset_removes_file_and_protects_radio_and_current(tmp_path: Path) -> None:
    pdir = tmp_path / "crossfade_presets"
    ensure_default_presets(pdir)
    assert "club" in dict(list_presets(pdir))

    deleted = delete_preset_file("club", pdir)
    assert deleted.name == "club.json"
    assert not deleted.exists()
    assert "club" not in dict(list_presets(pdir))

    with pytest.raises(ValueError, match="Radio"):
        delete_preset_file("radio", pdir)
    with pytest.raises(ValueError, match="Current"):
        delete_preset_file("current", pdir)
    with pytest.raises(ValueError, match="Current"):
        delete_preset_file("custom", pdir)
    with pytest.raises(FileNotFoundError):
        delete_preset_file("nonexistent", pdir)
