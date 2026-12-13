# cixel_level_crossfade

Level-aware audio crossfade engine for **Music Assistant**.

Adds **`Smart crossfade (level-triggered)`** (`CrossfadeMode.LEVEL_CROSSFADE`) as a first-class crossfade mode alongside Music Assistant's built-in **Standard crossfade** and **Smart crossfade (beat-matched)**—leaving both existing modes completely untouched, with full native UI settings right inside Music Assistant.

Instead of DJ beat-matching or blind fixed-time fades that step on cold endings, `cixel_level_crossfade` analyzes the outgoing track's tail envelope and the incoming track's opening silence floor in pure NumPy (< 5 ms per transition, zero FFmpeg subprocesses, no ML analysis required):

- **Gap Killer (Fall & Rise):** Strips trailing silence (`-46 dB`) and leading silence (`-24 dB`) with a `20 ms` anti-click micro-ramp while protecting quiet acoustic/ambient intros and reverb tails.
- **Level-Aware Cue Detection:** Scans backward from the trimmed outgoing end (default `20 s` lookahead) to find where the track drops below `trigger_db` (`-25 dB` default). Cold endings and quiet outros stay crisp (`0.05 s` floor); long fade-outs overlap smoothly (capped at `8.5 s`).
- **Peak-Relative Reference (`peak_relative`):** Measures `trigger_db` relative to each track's own tail loudness so EBU-R128 volume normalization (`-14 LUFS`) and quieter acoustic tracks cue just as reliably as loud masters.
- **Asymmetric Curves (`radio` default):** Incoming track punches in immediately at **100%** (`0%` fade-in), while the outgoing track ramps down across the overlap on a `1.7` power curve.
- **Preset Library & Live Editing:** Ships with 8 pre-populated presets in `/data/crossfade_presets/` (**Radio**, **Auto**, **Classic Crossfade (5s)**, **Club**, **Gap Killer Only**, **Live Music**, **Variable Time**, **Continuous Output**). Every slider is directly editable on top of any preset—tweaks automatically pseudo-save into a working **`Current`** preset so your saved presets stay clean, and you can load, save, delete, export, or import `.json` / legacy `.apf` presets right inside the Music Assistant UI.

---

## Usage

### Pre-built Container Image
1. Point your Music Assistant container image to:
   ```text
   ghcr.io/c-i-x-e-l/cixel_level_crossfade:2.10.16
   ```
   *(All existing `/data` volumes, music providers, and player settings remain unchanged.)*

### Direct Python / Non-Docker Install
Install the package into your Music Assistant Python environment and apply the idempotent patcher:
```bash
pip install .
python docker/patch_ma.py
```

### Enabling in Music Assistant
1. Inside Music Assistant, go to **Settings → System → Player Queues → Crossfade**:
   - Set **Crossfade mode** to **`Smart crossfade (level-triggered)`**.
   - Pick a **Level-triggered preset** (**Radio** is default), click **Load selected preset into sliders** to inspect or tweak its settings directly, and click **Save**—tweaks automatically save to **`Current`** and apply on the very next track.
   - Optionally override per player under **Settings → Players → `<Player>` → Queue Settings**.
2. Check **Settings → System → Logs** to see each transition's exact computed cue points:
   ```text
   cixel_level_crossfade [radio/peak_relative]: Track A -> Track B | out_trim=1.20s in_trim=0.35s ref=-12.4dB trig=-37.4dB -> overlap=4.10s (pre=14.70s, in_fade=0%, out_curve=1.7)
   ```

## Settings & Presets (UI)

Under **Settings → System → Player Queues → Crossfade** (when **Crossfade mode** is **`Smart crossfade (level-triggered)`**):

### Primary Controls
| Setting | Range / Default | Description |
| :--- | :--- | :--- |
| **Level-triggered preset** | All presets in `/data/crossfade_presets/` + `Current` (`Radio`) | Applies a preset immediately. Editing any slider and clicking Save automatically stores tweaks in `Current`. |
| **Load selected preset into sliders** | Button | Populates all sliders below with the selected preset's values so you can inspect or tweak them. |
| **Lookahead buffer (seconds)** | `3–30` (`20`) | Outgoing track tail window scanned for fade-outs and trailing silence. |
| **Trigger threshold (dB)** | `-48` to `-1` (`-25`) | Level drop where the incoming track starts. Higher values (e.g. `-9 dB`) overlap earlier; more negative values (e.g. `-25 dB`) wait longer so hard endings aren't stepped on. |

### Advanced Controls *(toggle "Show advanced settings")*
| Setting | Range / Default | Description |
| :--- | :--- | :--- |
| **Level reference** | `Peak-relative` / `Absolute` (`Peak-relative`) | `Peak-relative` adapts automatically to track loudness and volume normalization. |
| **Minimum overlap floor (seconds)** | `0–5` (`0.05`) | Minimum overlap floor (`0.05 s` lets cold endings finish cleanly without stepping on them). |
| **Maximum overlap cap (seconds)** | `0–30` (`8.5`) | Maximum overlap duration on long fade-outs (`0` = Gap Killer only), clamped to lookahead buffer. |
| **Fade-out curve exponent** | `0.5–4.0` (`1.7`) | Outgoing ramp-down curve (`1.0` = linear, `1.7` = smooth radio duck, `2.0` = steeper). |
| **Incoming fade-in (% of overlap)** | `0–100` (`0`) | `0%` starts incoming tracks immediately at full 100% volume. |
| **Trailing silence floor (dB)** | `-60` to `-10` (`-46`) | Gap Killer outgoing silence floor. |
| **Leading silence floor (dB)** | `-50` to `-6` (`-24`) | Gap Killer incoming silence floor. |
| **Gap Killer smoothing (ms)** | `0–100` (`20`) | Anti-click micro-ramp applied at Gap Killer silence cuts. |
| **Minimum track duration (seconds)** | `0–120` (`0`) | Skip overlapping tracks shorter than this (`0` = apply to all tracks). |
| **Preset name / Save / Delete** | Text + buttons | Save your active settings under a new or existing preset name in `/data/crossfade_presets/`, or delete the selected preset (protects `Radio` and `Current`). |
| **Preset data / Export / Import** | Text + buttons | Export active settings as shareable JSON, or import pasted JSON / legacy INI preset data into `/data/crossfade_presets/`. |

## Offline CLI & Testing

You can audition transitions offline on any pair of audio files (`WAV` natively, or `MP3`/`FLAC`/etc. with `ffmpeg` installed) and run the test suite locally:

```bash
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate
pip install -r requirements-dev.txt

# Run unit and patcher tests
pytest -v

# Audition a transition offline
python tools/audition.py track_a.wav track_b.wav -o mix.wav --preset radio
```

## Building for Newer Music Assistant Releases

Trigger **Actions → Build & Publish cixel_level_crossfade Docker Image → Run workflow** and pass the upstream `ma_version` tag (e.g., `2.10.17`). The Dockerfile automatically patches, compiles, and runs an in-container verification check against the target Music Assistant release before publishing.
