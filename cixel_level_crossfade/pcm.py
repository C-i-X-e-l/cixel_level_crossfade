"""Pure-NumPy PCM byte <-> float32 conversion helpers for all Music Assistant PCM formats."""

from __future__ import annotations

import sys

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
_NATIVE_F32_SPEC = "<f4" if sys.byteorder == "little" else ">f4"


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


def decode_pcm(
    data: bytes | bytearray | memoryview,
    fmt: str,
    channels: int,
    *,
    copy: bool = True,
) -> npt.NDArray[np.float32]:
    """
    Decode raw interleaved PCM bytes into a float32 array of shape ``(frames, channels)`` in ``[-1, 1]``.

    Trailing partial frames (if any) are dropped safely. When ``copy=False`` and the format
    matches native float32, returns a read-only zero-copy view.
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
        # Pack 24-bit samples into upper 3 bytes of int32 in L2-sized chunks so bit 31 is
        # already the sign bit; scaling by 2^-31 yields the exact float32 value with tiny RAM.
        n_samples = usable // 3
        raw = np.frombuffer(buf, dtype=np.uint8).reshape(n_samples, 3)
        out = np.empty(n_samples, dtype=np.float32)
        chunk_samples = min(n_samples, 65536)
        padded = np.zeros((chunk_samples, 4), dtype=np.uint8)
        scale = np.float32(1.0 / (256.0 * _SCALE_S24))
        is_le = dtype_spec == "s24le"
        view_dtype = "<i4" if is_le else ">i4"
        for start in range(0, n_samples, chunk_samples):
            end = min(n_samples, start + chunk_samples)
            k = end - start
            if is_le:
                padded[:k, 1:] = raw[start:end]
            else:
                padded[:k, :3] = raw[start:end]
            sl = out[start:end]
            sl[:] = padded[:k].view(view_dtype).ravel()
            sl *= scale
        return out.reshape(-1, channels)

    if not copy and dtype_spec == _NATIVE_F32_SPEC:
        return np.frombuffer(buf, dtype=np.float32).reshape(-1, channels)

    arr = np.frombuffer(buf, dtype=np.dtype(dtype_spec))
    if dtype_spec in ("<f4", ">f4"):
        out = arr.astype(np.float32, copy=True)
    elif dtype_spec in ("<f8", ">f8"):
        out = arr.astype(np.float32)
    elif dtype_spec in ("<i4", ">i4"):
        out = arr.astype(np.float32)
        out *= np.float32(1.0 / _SCALE_S32)
    elif dtype_spec in ("<i2", ">i2"):
        out = arr.astype(np.float32)
        out *= np.float32(1.0 / _SCALE_S16)
    elif dtype_spec == "u1":
        out = arr.astype(np.float32)
        out -= np.float32(128.0)
        out *= np.float32(1.0 / 128.0)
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

    if dtype_spec == _NATIVE_F32_SPEC:
        if samples.dtype == np.float32 and samples.flags.c_contiguous:
            return samples.tobytes()
        return np.ascontiguousarray(samples, dtype=np.float32).tobytes()
    if dtype_spec in ("<f4", ">f4", "<f8", ">f8"):
        return np.ascontiguousarray(samples, dtype=np.dtype(dtype_spec)).tobytes()

    flat = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1)
    clipped = np.clip(flat, np.float32(-1.0), np.float32(1.0))

    if dtype_spec in ("s24le", "s24be"):
        scaled = np.multiply(clipped, _SCALE_S24 - 1.0, dtype=np.float64)
        np.rint(scaled, out=scaled)
        np.clip(scaled, -0x800000, 0x7FFFFF, out=scaled)
        if dtype_spec == "s24le":
            return scaled.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
        return scaled.astype(">i4").view(np.uint8).reshape(-1, 4)[:, 1:].tobytes()

    if dtype_spec in ("<i4", ">i4"):
        scaled = np.multiply(clipped, _SCALE_S32 - 1.0, dtype=np.float64)
        np.rint(scaled, out=scaled)
        np.clip(scaled, -2147483648.0, 2147483647.0, out=scaled)
        return scaled.astype(np.dtype(dtype_spec)).tobytes()

    if dtype_spec in ("<i2", ">i2"):
        clipped *= np.float32(_SCALE_S16 - 1.0)
        np.rint(clipped, out=clipped)
        np.clip(clipped, -32768.0, 32767.0, out=clipped)
        return clipped.astype(np.dtype(dtype_spec)).tobytes()

    if dtype_spec == "u1":
        clipped *= np.float32(127.0)
        clipped += np.float32(128.0)
        np.rint(clipped, out=clipped)
        np.clip(clipped, 0.0, 255.0, out=clipped)
        return clipped.astype(np.uint8).tobytes()

    raise ValueError(f"Unhandled PCM dtype: {dtype_spec}")
