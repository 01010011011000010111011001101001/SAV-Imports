"""Encoder for measured vehicle mesh streams. Input vectors use target axes."""
import math
import struct


def unit(vector):
    if len(vector) != 3 or not all(map(math.isfinite, vector)):
        raise ValueError("expected three finite components")
    length = math.hypot(*vector)
    if not math.isclose(length, 1, abs_tol=0.005):
        raise ValueError("expected a unit direction")
    return tuple(v / length for v in vector)


def quantize10(value):
    return min(1023, max(0, round((value + 1) * 511.5)))


def normal_word(normal, auxiliary):
    """Format 0x21. Caller supplies bits 20..30 from its mesh layout."""
    if not 0 <= auxiliary < 2048:
        raise ValueError("invalid auxiliary normal bits")
    x, y, z = unit(normal)
    scale = abs(x) + abs(y) + abs(z)
    x, y = x / scale, y / scale
    if z < 0:
        x, y = math.copysign(1 - abs(y), x), math.copysign(1 - abs(x), y)
    return 0x80000000 | auxiliary << 20 | quantize10(y) << 10 | quantize10(x)


def tangent_word(tangent):
    """Format 0x27 uses 10-bit RGB direction and two-bit handedness."""
    if len(tangent) != 4 or tangent[3] not in (-1, 1):
        raise ValueError("invalid tangent handedness")
    x, y, z = map(quantize10, unit(tangent[:3]))
    return x | y << 10 | z << 20 | (3 if tangent[3] < 0 else 0) << 30


def encode_uv(uvs, fmt):
    if fmt not in (0x28, 0x42):
        raise ValueError("unsupported UV stream format")
    out = bytearray()
    for uv in uvs:
        if len(uv) != 2 or not all(map(math.isfinite, uv)):
            raise ValueError("expected two finite UV coordinates")
        if fmt == 0x42:
            out.extend(struct.pack("<ff", *uv))
        else:
            values = tuple(round(v * 8192) for v in uv)
            if any(not -32768 <= n <= 32767 for n in values):
                raise ValueError("UV outside the fixed-point range")
            out.extend(struct.pack("<hh", *values))
    return bytes(out)

def encode_shading_streams(normals, tangents, texcoords, auxiliary, *, uv_format):
    """Build slots 2, 11 and 3 from glTF attributes and per-vertex auxiliary bits.

    Converts glTF Y-up directions to RAGE Z-up using a proper rotation.
    """
    normal_data, tangent_data = bytearray(), bytearray()
    for normal, tangent, extras in zip(normals, tangents, auxiliary, strict=True):
        x, y, z = normal
        tx, ty, tz, sign = tangent
        normal_data.extend(struct.pack("<I", normal_word((x, -z, y), extras)))
        tangent_data.extend(struct.pack("<I", tangent_word((tx, -tz, ty, sign))))
    uv_data = encode_uv(texcoords, uv_format)
    uv_stride = 4 if uv_format == 0x28 else 8
    if not normal_data or len(normal_data)//4 != len(uv_data)//uv_stride:
        raise ValueError("inconsistent shading attribute counts")
    return {2:bytes(normal_data), 3:uv_data, 11:bytes(tangent_data)}
