# syntax=docker/dockerfile:1

ARG MA_VERSION=2.10.16
FROM ghcr.io/music-assistant/server:${MA_VERSION}

ARG MA_VERSION
LABEL org.opencontainers.image.title="Music Assistant + cixel_level_crossfade" \
      org.opencontainers.image.description="Music Assistant server overlaid with Smart crossfade (level-triggered) via cixel_level_crossfade" \
      org.opencontainers.image.source="https://github.com/C-i-X-e-l/cixel_level_crossfade" \
      org.opencontainers.image.version="${MA_VERSION}"

COPY cixel_level_crossfade /tmp/cixel_level_crossfade_pkg/cixel_level_crossfade
COPY docker/patch_ma.py /tmp/cixel_level_crossfade_pkg/patch_ma.py

RUN set -eu \
    && SITE_PACKAGES="$("$VIRTUAL_ENV/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')" \
    && rm -rf "${SITE_PACKAGES}/cixel_level_crossfade" \
    && cp -r /tmp/cixel_level_crossfade_pkg/cixel_level_crossfade "${SITE_PACKAGES}/cixel_level_crossfade" \
    && "$VIRTUAL_ENV/bin/python" /tmp/cixel_level_crossfade_pkg/patch_ma.py "${SITE_PACKAGES}" \
    && "$VIRTUAL_ENV/bin/python" -m compileall -q \
        "${SITE_PACKAGES}/cixel_level_crossfade" \
        "${SITE_PACKAGES}/music_assistant_models/enums.py" \
        "${SITE_PACKAGES}/music_assistant/controllers/player_queues/config.py" \
        "${SITE_PACKAGES}/music_assistant/controllers/player_queues/controller.py" \
        "${SITE_PACKAGES}/music_assistant/controllers/streams/controller.py" \
        "${SITE_PACKAGES}/music_assistant/controllers/streams/audio.py" \
        "${SITE_PACKAGES}/music_assistant/controllers/streams/smart_fades/mixer.py" \
    && "$VIRTUAL_ENV/bin/python" /tmp/cixel_level_crossfade_pkg/patch_ma.py --verify "${SITE_PACKAGES}" \
    && chmod -R a+rX "${SITE_PACKAGES}/cixel_level_crossfade" \
    && rm -rf /tmp/cixel_level_crossfade_pkg
