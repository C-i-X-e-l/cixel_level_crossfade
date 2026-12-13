"""Idempotent build-time patcher that adds Smart crossfade (level-triggered) to Music Assistant.

Adds CrossfadeMode.LEVEL_CROSSFADE ("level_crossfade") as a first-class mode alongside
"Standard crossfade" and "Smart crossfade (beat-matched)" with full native UI settings
under Settings -> System -> Player Queues -> Crossfade.
"""

from __future__ import annotations

import json
import pathlib
import sys
import sysconfig

# Allow importing sibling cixel_level_crossfade package when run directly during Docker build
_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path and (_REPO_ROOT / "cixel_level_crossfade").is_dir():
    sys.path.insert(0, str(_REPO_ROOT))

from cixel_level_crossfade.ma_config import TRANSLATION_ENTRIES

MARKER = "# cixel_level_crossfade hook"
OPTION_KEY = "core.player_queues.config_entries.crossfade_mode.options.level_crossfade"
OPTION_LABEL = TRANSLATION_ENTRIES[OPTION_KEY]


# ---------------------------------------------------------------------------
# 1. music_assistant_models/enums.py — add CrossfadeMode.LEVEL_CROSSFADE
# ---------------------------------------------------------------------------
ENUMS_ANCHOR = '    SMART_CROSSFADE = "smart_crossfade"  # Use smart crossfade with beat matching and EQ filters'
ENUMS_REPLACEMENT = (
    '    SMART_CROSSFADE = "smart_crossfade"  # Use smart crossfade with beat matching and EQ filters\n'
    f'    LEVEL_CROSSFADE = "level_crossfade"  # Use level-triggered asymmetric crossfade  {MARKER}'
)


def patch_enums_source(source: str) -> str:
    if "LEVEL_CROSSFADE" in source:
        return source
    if ENUMS_ANCHOR not in source:
        raise RuntimeError("Could not find CrossfadeMode.SMART_CROSSFADE anchor in enums.py")
    return source.replace(ENUMS_ANCHOR, ENUMS_REPLACEMENT, 1)


# ---------------------------------------------------------------------------
# 2. player_queues/config.py — expose LEVEL_CROSSFADE mode + native UI settings
# ---------------------------------------------------------------------------
PQ_MODE_ANCHOR = (
    "        ConfigValueOption(CrossfadeMode.SMART_CROSSFADE.value, disabled=not smart_fades_available),"
)
PQ_MODE_REPLACEMENT = (
    "        ConfigValueOption(CrossfadeMode.SMART_CROSSFADE.value, disabled=not smart_fades_available),\n"
    f"        ConfigValueOption(CrossfadeMode.LEVEL_CROSSFADE.value),  {MARKER}"
)

PQ_DURATION_ANCHOR = "        entries.append(CONF_ENTRY_CROSSFADE_DURATION)"
PQ_DURATION_REPLACEMENT = (
    "        entries.append(CONF_ENTRY_CROSSFADE_DURATION)\n"
    "        from cixel_level_crossfade.ma_config import build_level_crossfade_entries\n"
    "\n"
    "        entries.extend(build_level_crossfade_entries(mass))"
)


def patch_player_queues_config_source(source: str) -> str:
    if MARKER in source:
        return source
    if PQ_MODE_ANCHOR not in source:
        raise RuntimeError("Could not find crossfade mode_options anchor in player_queues/config.py")
    if PQ_DURATION_ANCHOR not in source:
        raise RuntimeError("Could not find CONF_ENTRY_CROSSFADE_DURATION anchor in player_queues/config.py")
    patched = source.replace(PQ_MODE_ANCHOR, PQ_MODE_REPLACEMENT, 1)
    return patched.replace(PQ_DURATION_ANCHOR, PQ_DURATION_REPLACEMENT, 1)


# ---------------------------------------------------------------------------
# 2b. player_queues/controller.py — handle preset actions & sync sliders/Current
# ---------------------------------------------------------------------------
PQ_CTRL_ANCHOR = """    async def get_config_entries(self) -> tuple[ConfigEntry, ...]:
        \"\"\"Return the core-module (global) config entries: the queue-controller defaults.\"\"\"
        # kept cheap (no library lookup): the config controller populates the global autoplay
        # playlist dropdown for the UI, so this stays fast on the config value/parse path
        return core_config_entries(self.mass)

    async def update_config(self, config: CoreConfig, changed_keys: set[str]) -> None:
        \"\"\"Apply a global queue-settings change: refresh derived per-queue state and notify clients.\"\"\"
        await super().update_config(config, changed_keys)
        if not any(key.startswith("values/") for key in changed_keys):
            return"""

PQ_CTRL_REPLACEMENT = f"""    async def get_config_entries(self) -> tuple[ConfigEntry, ...]:
        \"\"\"Return the core-module (global) config entries: the queue-controller defaults.\"\"\"
        # kept cheap (no library lookup): the config controller populates the global autoplay
        # playlist dropdown for the UI, so this stays fast on the config value/parse path
        return core_config_entries(self.mass)

    async def handle_config_action(self, action: str) -> tuple[ConfigEntry, ...]:  {MARKER}
        \"\"\"Handle level-triggered crossfade preset Load / Save / Delete / Export / Import actions.\"\"\"
        if action.startswith("level_crossfade_"):
            from cixel_level_crossfade.ma_config import handle_level_crossfade_action

            return handle_level_crossfade_action(self.mass, action)
        return await super().handle_config_action(action)  # type: ignore[return-value]

    async def update_config(self, config: CoreConfig, changed_keys: set[str]) -> None:
        \"\"\"Apply a global queue-settings change: refresh derived per-queue state and notify clients.\"\"\"
        await super().update_config(config, changed_keys)
        if not any(key.startswith("values/") for key in changed_keys):
            return
        from cixel_level_crossfade.ma_config import on_level_crossfade_config_updated

        on_level_crossfade_config_updated(self.mass, changed_keys)"""


def patch_player_queues_controller_source(source: str) -> str:
    if MARKER in source:
        return source
    if PQ_CTRL_ANCHOR not in source:
        raise RuntimeError(
            "Could not find get_config_entries/update_config anchor in player_queues/controller.py"
        )
    return source.replace(PQ_CTRL_ANCHOR, PQ_CTRL_REPLACEMENT, 1)


# ---------------------------------------------------------------------------
# 3. translations/en.json — add UI labels & descriptions for all LEVEL_CROSSFADE controls
# ---------------------------------------------------------------------------
def patch_translations_source(source: str) -> str:
    data = json.loads(source)
    changed = False
    for key, value in TRANSLATION_ENTRIES.items():
        if data.get(key) != value:
            data[key] = value
            changed = True
    if not changed:
        return source
    return json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


# ---------------------------------------------------------------------------
# 4. streams/controller.py — route LEVEL_CROSSFADE in get_crossfade_mode()
# ---------------------------------------------------------------------------
CTRL_ANCHOR = """        if mode == CrossfadeMode.SMART_CROSSFADE and self.smart_fades_available:
            return CrossfadeMode.SMART_CROSSFADE
        return CrossfadeMode.STANDARD_CROSSFADE"""

CTRL_REPLACEMENT = f"""        if mode == CrossfadeMode.SMART_CROSSFADE and self.smart_fades_available:
            return CrossfadeMode.SMART_CROSSFADE
        if mode == CrossfadeMode.LEVEL_CROSSFADE:  {MARKER}
            return CrossfadeMode.LEVEL_CROSSFADE
        return CrossfadeMode.STANDARD_CROSSFADE"""


def patch_streams_controller_source(source: str) -> str:
    if MARKER in source:
        return source
    if CTRL_ANCHOR not in source:
        raise RuntimeError("Could not find get_crossfade_mode anchor in streams/controller.py")
    return source.replace(CTRL_ANCHOR, CTRL_REPLACEMENT, 1)


# ---------------------------------------------------------------------------
# 5. streams/audio.py — size lookahead buffer from UI setting & preserve applied_mode
# ---------------------------------------------------------------------------
AUDIO_HELPER_ANCHOR = "MIN_CROSSFADE_DURATION = 3"
AUDIO_HELPER_REPLACEMENT = f"""MIN_CROSSFADE_DURATION = 3


def _crossfade_window_duration(  {MARKER}
    mass: Any, crossfade_mode: CrossfadeMode, standard_crossfade_duration: int
) -> float:
    \"\"\"Return lookahead window ceiling (seconds) for the active crossfade mode.\"\"\"
    if crossfade_mode == CrossfadeMode.SMART_CROSSFADE:
        return float(SMART_CROSSFADE_DURATION)
    if crossfade_mode == CrossfadeMode.LEVEL_CROSSFADE:
        from cixel_level_crossfade.ma_config import get_lookahead_from_mass

        return float(max(MIN_CROSSFADE_DURATION, get_lookahead_from_mass(mass)))
    return float(standard_crossfade_duration)"""

AUDIO_REPLACES: list[tuple[str, str, str]] = [
    (
        "helper definition",
        AUDIO_HELPER_ANCHOR,
        AUDIO_HELPER_REPLACEMENT,
    ),
    (
        "prefetcher overlap window",
        """        overlap: float = (
            SMART_CROSSFADE_DURATION
            if crossfade_mode == CrossfadeMode.SMART_CROSSFADE
            else standard_crossfade_duration
        )""",
        "        overlap: float = _crossfade_window_duration(self._audio.mass, crossfade_mode, standard_crossfade_duration)",
    ),
    (
        "single-item tail window",
        """        crossfade_buffer_duration = (
            SMART_CROSSFADE_DURATION
            if crossfade_mode == CrossfadeMode.SMART_CROSSFADE
            else standard_crossfade_duration
        )""",
        "        crossfade_buffer_duration = _crossfade_window_duration(self.mass, crossfade_mode, standard_crossfade_duration)",
    ),
    (
        "single-item applied_mode",
        """                    applied_mode = (
                        CrossfadeMode.STANDARD_CROSSFADE
                        if isinstance(smart_fade, StandardCrossFade)
                        else transition_mode
                    )""",
        """                    applied_mode = (
                        CrossfadeMode.STANDARD_CROSSFADE
                        if type(smart_fade) is StandardCrossFade
                        else transition_mode
                    )""",
    ),
    (
        "flow-mode tail window",
        """                crossfade_buffer_duration = (
                    SMART_CROSSFADE_DURATION
                    if item_crossfade_mode == CrossfadeMode.SMART_CROSSFADE
                    else standard_crossfade_duration
                )""",
        "                crossfade_buffer_duration = _crossfade_window_duration(self.mass, item_crossfade_mode, standard_crossfade_duration)",
    ),
    (
        "flow-mode applied_mode",
        """                        if isinstance(crossfade_smart_fade, StandardCrossFade):
                            # the mixer degrades to a standard fade when the smart one
                            # cannot be planned, so that is what will really be applied
                            applied_mode = CrossfadeMode.STANDARD_CROSSFADE""",
        """                        if isinstance(crossfade_smart_fade, StandardCrossFade):
                            # preserve LEVEL_CROSSFADE when CixelLevelCrossFade succeeded;
                            # report STANDARD_CROSSFADE only on actual standard fade / fallback
                            if type(crossfade_smart_fade) is StandardCrossFade:
                                applied_mode = CrossfadeMode.STANDARD_CROSSFADE""",
    ),
    (
        "buffered crossfade window",
        """        window = min(
            SMART_CROSSFADE_DURATION
            if crossfade_mode == CrossfadeMode.SMART_CROSSFADE
            else standard_crossfade_duration,
            fade_out_seconds,
        )""",
        """        window = min(
            _crossfade_window_duration(self.mass, crossfade_mode, standard_crossfade_duration),
            fade_out_seconds,
        )""",
    ),
]


def patch_streams_audio_source(source: str) -> str:
    if MARKER in source:
        return source
    patched = source
    for label, anchor, replacement in AUDIO_REPLACES:
        if anchor not in patched:
            raise RuntimeError(f"Could not find {label} anchor in streams/audio.py")
        patched = patched.replace(anchor, replacement, 1)
    return patched


# ---------------------------------------------------------------------------
# 6. streams/smart_fades/mixer.py — dispatch ONLY CrossfadeMode.LEVEL_CROSSFADE
# ---------------------------------------------------------------------------
MIXER_ANCHOR = """        if smart_fade is None:
            smart_fade = await self._build_standard_crossfade("""

MIXER_REPLACEMENT = f"""        if mode == CrossfadeMode.LEVEL_CROSSFADE and smart_fade is None:  {MARKER}
            from cixel_level_crossfade.ma_adapter import build_cixel_level_crossfade

            smart_fade = await build_cixel_level_crossfade(
                logger=self.logger,
                fade_in_streamdetails=fade_in_streamdetails,
                fade_out_streamdetails=fade_out_streamdetails,
                fade_out_data=fade_out_data,
                fade_in_bytes_len=fade_in_bytes_len,
                pcm_format=pcm_format,
                standard_crossfade_duration=standard_crossfade_duration,
                mass=self.streams.mass,
            )
        if smart_fade is None:
            smart_fade = await self._build_standard_crossfade("""


def patch_mixer_source(source: str) -> str:
    """Return patched mixer.py source text; idempotent if already patched."""
    if MARKER in source:
        return source
    if MIXER_ANCHOR not in source:
        raise RuntimeError(
            "Upstream Music Assistant mixer.py changed: could not find SmartFadesMixer.build() anchor. "
            "Inspect smart_fades/mixer.py before upgrading."
        )
    return source.replace(MIXER_ANCHOR, MIXER_REPLACEMENT, 1)


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------
def _apply_file_patch(path: pathlib.Path, patch_fn) -> bool:
    if not path.is_file():
        raise FileNotFoundError(f"Expected upstream file not found: {path}")
    original = path.read_text(encoding="utf-8")
    patched = patch_fn(original)
    if patched == original:
        print(f"Already patched: {path}")
        return False
    path.write_text(patched, encoding="utf-8")
    print(f"Patched:         {path}")
    return True


def patch_site_packages(site_packages: pathlib.Path) -> list[pathlib.Path]:
    """Apply all first-class LEVEL_CROSSFADE patches inside a Python site-packages directory."""
    targets: list[tuple[pathlib.Path, object]] = [
        (site_packages / "music_assistant_models" / "enums.py", patch_enums_source),
        (site_packages / "music_assistant" / "controllers" / "player_queues" / "config.py", patch_player_queues_config_source),
        (site_packages / "music_assistant" / "controllers" / "player_queues" / "controller.py", patch_player_queues_controller_source),
        (site_packages / "music_assistant" / "translations" / "en.json", patch_translations_source),
        (site_packages / "music_assistant" / "controllers" / "streams" / "controller.py", patch_streams_controller_source),
        (site_packages / "music_assistant" / "controllers" / "streams" / "audio.py", patch_streams_audio_source),
        (site_packages / "music_assistant" / "controllers" / "streams" / "smart_fades" / "mixer.py", patch_mixer_source),
    ]
    modified: list[pathlib.Path] = []
    for path, fn in targets:
        if _apply_file_patch(path, fn):
            modified.append(path)
    return modified


def verify_overlay(site_packages: pathlib.Path) -> None:
    """Verify patched Music Assistant imports, enum, UI ConfigEntries, and translations."""
    from music_assistant_models.enums import CrossfadeMode  # type: ignore[import-not-found]

    assert CrossfadeMode.LEVEL_CROSSFADE == "level_crossfade"

    from cixel_level_crossfade.ma_adapter import CixelLevelCrossFade, build_cixel_level_crossfade
    from cixel_level_crossfade.ma_config import build_level_crossfade_entries
    from music_assistant.controllers.player_queues import config as _pq_config  # type: ignore[import-not-found]
    from music_assistant.controllers.player_queues import controller as _pq_ctrl  # type: ignore[import-not-found]
    from music_assistant.controllers.streams import audio as streams_audio  # type: ignore[import-not-found]
    from music_assistant.controllers.streams import controller as _streams_ctrl  # type: ignore[import-not-found]
    from music_assistant.controllers.streams.smart_fades.fades import StandardCrossFade  # type: ignore[import-not-found]
    from music_assistant.controllers.streams.smart_fades.mixer import SmartFadesMixer  # type: ignore[import-not-found]

    assert issubclass(CixelLevelCrossFade, StandardCrossFade)
    assert callable(build_cixel_level_crossfade)
    assert _pq_config is not None and _pq_ctrl is not None and _streams_ctrl is not None and SmartFadesMixer is not None
    assert hasattr(_pq_ctrl.PlayerQueuesController, "handle_config_action")
    assert streams_audio._crossfade_window_duration(None, CrossfadeMode.LEVEL_CROSSFADE, 8) == 20.0

    entries = build_level_crossfade_entries()
    assert len(entries) == 19
    preset_entry = entries[0]
    assert len(preset_entry.options) >= 8  # 8 default presets (plus Current once modified)
    en_path = site_packages / "music_assistant" / "translations" / "en.json"
    en = json.loads(en_path.read_text(encoding="utf-8"))
    assert en[OPTION_KEY] == OPTION_LABEL
    for entry in entries:
        assert f"core.player_queues.config_entries.{entry.key}.label" in en, f"Missing label: {entry.key}"
        assert f"core.player_queues.config_entries.{entry.key}.description" in en, f"Missing description: {entry.key}"

    print(
        f"Verified cixel_level_crossfade LEVEL_CROSSFADE overlay ({len(entries)} UI ConfigEntries, "
        f"{len(preset_entry.options)} preset options, label='{OPTION_LABEL}')"
    )


def main() -> int:
    args = sys.argv[1:]
    verify_only = "--verify" in args
    positional = [a for a in args if not a.startswith("--")]
    site_packages = pathlib.Path(positional[0]) if positional else pathlib.Path(sysconfig.get_path("purelib"))
    if verify_only:
        verify_overlay(site_packages)
    else:
        patch_site_packages(site_packages)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
