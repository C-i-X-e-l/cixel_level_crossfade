"""Pure-NumPy PCM byte <-> float32 conversion helpers for all Music Assistant PCM formats."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

# Maps normalized ffmpeg/ContentType PCM format tokens to (numpy dtype or "s24le"/"s24be", bytes_per_sample)
_FORMAT_TABLE: dict[str, tuple[str, int]] = {
    "f32le": ("<f4", 4),
    "pcm_f32le": ("<f4", 4),
    "f32be": (">f4", 4),
    "pcm_f32be": (">f4", 4),
    "f64le": ("<f8", 8),
    "pcm_f64le": ("<f8", 8),
    "f64be": (">f8", 8),
    "pcm_f64be": (">f8", 8),
    "s32le": ("<i4", 4),
    "pcm_s32le": ("<i4", 4),
    "s32be": (">i4", 4),
    "pcm_s32be": (">i4", 4),
    "s24le": ("s24le", 3),
    "pcm_s24le": ("s24le", 3),
    "s24be": ("s24be", 3),
    "pcm_s24be": ("s24be", 3),
    "s16le": ("<i2", 2),
    "pcm_s16le": ("<i2", 2),
    "s16be": (">i2", 2),
    "pcm_s16be": (">i2", 2),
    "u8": ("u1", 1),
    "pcm_u8": ("u1", 1),
}

_SCALE_S16 = float(1 << 15)
_SCALE_S24 = float(1 << 23)
_SCALE_S32 = float(1 << 31)


def normalize_format_name(fmt: str) -> str:
    """Normalize a Music Assistant ContentType name/value to a lowercase key."""
    return fmt.strip().lower()


def bytes_per_sample(fmt: str) -> int:
    """Return byte width of a single PCM channel sample."""
    key = normalize_format_name(fmt)
    if key not in _FORMAT_TABLE:
        raise ValueError(f"Unsupported PCM format: {fmt!r}")
    return _FORMAT_TABLE[key][1]


def frame_size_bytes(fmt: str, channels: int) -> int:
    """Return byte width of a single multi-channel PCM frame."""
    return bytes_per_sample(fmt) * channels


def decode_pcm(data: bytes | bytearray | memoryview, fmt: str, channels: int) -> npt.NDArray[np.float32]:
    """
    Decode raw interleaved PCM bytes into a float32 array of shape ``(frames, channels)`` in ``[-1, 1]``.

    Trailing partial frames (if any) are dropped safely.
    """
    key = normalize_format_name(fmt)
    if key not in _FORMAT_TABLE:
        raise ValueError(f"Unsupported PCM format: {fmt!r}")
    dtype_spec, bps = _FORMAT_TABLE[key]
    fsize = bps * channels
    usable = (len(data) // fsize) * fsize
    if usable == 0:
        return np.empty((0, channels), dtype=np.float32)

    buf = memoryview(data)[:usable]

    if dtype_spec in ("s24le", "s24be"):
        raw = np.frombuffer(buf, dtype=np.uint8).reshape(-1, 3)
        if dtype_spec == "s24le":
            vals = (
                raw[:, 0].astype(np.int32)
                | (raw[:, 1].astype(np.int32) << 8)
                | (raw[:, 2].astype(np.int32) << 16)
            )
        else:
            vals = (
                (raw[:, 0].astype(np.int32) << 16)
                | (raw[:, 1].astype(np.int32) << 8)
                | raw[:, 2].astype(np.int32)
            )
        # Sign-extend 24-bit two's complement into int32
        vals = np.where(vals >= 0x800000, vals - 0x1000000, vals)
        out = (vals.astype(np.float32) / np.float32(_SCALE_S24)).reshape(-1, channels)
        return out

    arr = np.frombuffer(buf, dtype=np.dtype(dtype_spec))
    if dtype_spec in ("<f4", ">f4"):
        out = arr.astype(np.float32, copy=True)
    elif dtype_spec in ("<f8", ">f8"):
        out = arr.astype(np.float32)
    elif dtype_spec in ("<i4", ">i4"):
        out = (arr.astype(np.float64) / _SCALE_S32).astype(np.float32)
    elif dtype_spec in ("<i2", ">i2"):
        out = arr.astype(np.float32) / np.float32(_SCALE_S16)
    elif dtype_spec == "u1":
        out = (arr.astype(np.float32) - np.float32(128.0)) / np.float32(128.0)
    else:
        raise ValueError(f"Unhandled PCM dtype: {dtype_spec}")

    return out.reshape(-1, channels)


def encode_pcm(samples: npt.NDArray[np.float32], fmt: str) -> bytes:
    """Encode a float32 array of shape ``(frames, channels)`` back to raw interleaved PCM bytes."""
    key = normalize_format_name(fmt)
    if key not in _FORMAT_TABLE:
        raise ValueError(f"Unsupported PCM format: {fmt!r}")
    if samples.size == 0:
        return b""

    dtype_spec, _ = _FORMAT_TABLE[key]
    flat = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1)

    if dtype_spec in ("<f4", ">f4"):
        return flat.astype(np.dtype(dtype_spec), copy=False).tobytes()
    if dtype_spec in ("<f8", ">f8"):
        return flat.astype(np.dtype(dtype_spec)).tobytes()

    clipped = np.clip(flat, -1.0, 1.0)

    if dtype_spec in ("s24le", "s24be"):
        ints = np.clip(np.round(clipped.astype(np.float64) * (_SCALE_S24 - 1.0)), -0x800000, 0x7FFFFF).astype(np.int32)
        uvals = ints & 0xFFFFFF
        out = np.empty((uvals.size, 3), dtype=np.uint8)
        if dtype_spec == "s24le":
            out[:, 0] = (uvals & 0xFF).astype(np.uint8)
            out[:, 1] = ((uvals >> 8) & 0xFF).astype(np.uint8)
            out[:, 2] = ((uvals >> 16) & 0xFF).astype(np.uint8)
        else:
            out[:, 0] = ((uvals >> 16) & 0xFF).astype(np.uint8)
            out[:, 1] = ((uvals >> 8) & 0xFF).astype(np.uint8)
            out[:, 2] = (uvals & 0xFF).astype(np.uint8)
        return out.tobytes()

    if dtype_spec in ("<i4", ">i4"):
        ints = np.clip(
            np.round(clipped.astype(np.float64) * (_SCALE_S32 - 1.0)),
            -2147483648.0,
            2147483647.0,
        ).astype(np.dtype(dtype_spec))
        return ints.tobytes()

    if dtype_spec in ("<i2", ">i2"):
        ints = np.clip(np.round(clipped * (_SCALE_S16 - 1.0)), -32768.0, 32767.0).astype(np.dtype(dtype_spec))
        return ints.tobytes()

    if dtype_spec == "u1":
        u8 = np.clip(np.round(clipped * 127.0 + 128.0), 0.0, 255.0).astype(np.uint8)
        return u8.tobytes()

    raise ValueError(f"Unhandled PCM dtype: {dtype_spec}")
