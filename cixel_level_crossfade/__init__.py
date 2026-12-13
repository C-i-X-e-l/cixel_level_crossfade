"""cixel_level_crossfade: Level-aware asymmetric audio crossfade engine."""

from .config import PRESETS, CrossfadeConfig, load_config
from .engine import CixelTransitionPlan, analyze_incoming_head, mix_arrays, plan_transition
from .pcm import decode_pcm, encode_pcm, frame_size_bytes

__all__ = [
    "PRESETS",
    "CixelTransitionPlan",
    "CrossfadeConfig",
    "analyze_incoming_head",
    "decode_pcm",
    "encode_pcm",
    "frame_size_bytes",
    "load_config",
    "mix_arrays",
    "plan_transition",
]
