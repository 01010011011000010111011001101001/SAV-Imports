"""Name fields for the measured 1.0.2.1 vehicle fragment layout."""
import re
import struct


def name_pointer(system, field):
    if field < 0 or field + 8 > len(system):
        raise ValueError("name reference field outside the virtual section")
    pointer, = struct.unpack_from("<Q", system, field)
    at = pointer & 0x0fffffff
    if pointer >> 28 != 5 or at >= len(system):
        raise ValueError("expected an in-section virtual pointer")
    return at


def name_fields(system):
    group = name_pointer(system, 0x10)
    primary = name_pointer(system, 0xa8)
    secondary = name_pointer(system, group + 0x18)
    if primary != secondary:
        raise ValueError("unsupported fragment name layout")
    end = system.find(b"\0", primary)
    if end == -1:
        raise ValueError("unterminated fragment name")
    name = system[primary:end].decode("ascii")
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError("unsupported fragment name")
    return name, (0xa8, group + 0x18)


def write_fragment_name(system, expected, new_name, *, string_offset, reserved_size):
    """Populate an explicitly allocated string slot and relocate its two measured references.

    The layout allocator owns the slot. Zero bytes alone do not identify free space.
    Callers must finalize section sizes and the block map independently.
    """
    if not re.fullmatch(r"[a-z0-9_]+", new_name):
        raise ValueError("invalid fragment name")
    original, fields = name_fields(system)
    if original != expected:
        raise ValueError("fragment reference name mismatch")
    encoded = new_name.encode("ascii") + b"\0"
    end = string_offset + reserved_size
    if (string_offset < 0 or end > min(len(system), 1 << 28) or
            len(encoded) > reserved_size or any(system[string_offset:end])):
        raise ValueError("invalid allocated string slot")
    if any(field < end and string_offset < field + 8 for field in fields):
        raise ValueError("name field overlaps the allocated string slot")
    out = bytearray(system)
    out[string_offset:string_offset + len(encoded)] = encoded
    for field in fields:
        struct.pack_into("<Q", out, field, 0x50000000 + string_offset)
    return bytes(out)

def drawable_name_field(system):
    """Return the tagged root drawable name and its pointer field."""
    field = name_pointer(system, 0x18) + 0xa8
    start = name_pointer(system, field)
    end = system.find(b"\0", start)
    if end == -1:
        raise ValueError("unterminated drawable name")
    match = re.fullmatch(rb"([a-z0-9_]+)\.#ft", system[start:end])
    if not match:
        raise ValueError("unsupported tagged drawable name")
    return match[1].decode("ascii"), field


def write_drawable_name(system, expected, new_name, *, string_offset, reserved_size):
    name, field = drawable_name_field(system)
    if name != expected or not re.fullmatch(r"[a-z0-9_]+", new_name):
        raise ValueError("unexpected drawable name")
    encoded = new_name.encode("ascii") + b".#ft\0"
    end = string_offset + reserved_size
    if (string_offset < 0 or end > min(len(system), 1 << 28) or
            len(encoded) > reserved_size or any(system[string_offset:end]) or
            (field < end and string_offset < field+8)):
        raise ValueError("invalid allocated drawable name slot")
    result = bytearray(system)
    result[string_offset:string_offset+len(encoded)] = encoded
    struct.pack_into("<Q",result,field,0x50000000+string_offset)
    return bytes(result)
