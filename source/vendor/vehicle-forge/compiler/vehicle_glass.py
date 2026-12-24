"""Breakable windows on compiled Phoenix (1.0.2.1) rigid drawables."""
import struct
from collections import Counter

import numpy as np

from reference_fragment import VIRTUAL


# Phoenix fragment child IDs mapped to skeleton names.
WINDOW_BONES = {34: "windscreen", 35: "windscreen_r", 43: "window_lf", 46: "window_rf"}
GLASS_SHADER = 0xfa9cc069
GLASS_FIELD = 0xf0
HEADER = 0x70


def _directory_size(count):
    # HWGV stores an even number of directory slots and a trailing word.
    # See OpenRage gta6/headerless/fragment_records, VehicleGlass::encode.
    return 16 + 8 * (count + count % 2)


def read_windows(v):
    """Copy full CWGV records including their shatter maps and alignment."""
    link, = struct.unpack_from("<Q", v, GLASS_FIELD)
    if not link:
        return {}
    start = link - VIRTUAL
    if not 0 <= start <= len(v) - 12:
        raise ValueError("Invalid glass table link")
    magic, stride, count, size = struct.unpack_from("<4sHHI", v, start)
    cursor = _directory_size(count)
    if magic != b"HWGV" or stride != HEADER or not cursor <= size <= len(v) - start:
        raise ValueError("Invalid glass table header")
    records = {}
    for i in range(count):
        child, offset = struct.unpack_from("<II", v, start + 12 + 8*i)
        if offset != cursor or offset + HEADER > size or child in records:
            raise ValueError("Invalid glass directory")
        at = start + offset
        tag, key = struct.unpack_from("<4sH", v, at + 0x40)
        length, = struct.unpack_from("<H", v, at + 0x4c)
        cursor += (HEADER + length + 15) & ~15
        if tag != b"CWGV" or key != child or cursor > size:
            raise ValueError("Invalid glass window record")
        records[child] = bytes(v[at:start + cursor])
    if cursor != size:
        raise ValueError("Inconsistent glass table length")
    return records


def geometry_slot(record):
    return struct.unpack_from("<H", record, 0x46)[0]


def write_windows(v, records, slots):
    """Retain only resolved children. The replacement fits the original allocation."""
    if not slots:
        # No matching pane. The native damage lookup accepts an absent table.
        struct.pack_into("<Q", v, GLASS_FIELD, 0)
        return
    start = struct.unpack_from("<Q", v, GLASS_FIELD)[0] - VIRTUAL
    old_header = _directory_size(len(records))
    block = bytearray(_directory_size(len(slots)))
    block[-4:] = v[start + old_header - 4:start + old_header]
    for i, child in enumerate(sorted(slots)):
        offset = len(block)
        struct.pack_into("<II", block, 12 + 8*i, child, offset)
        block.extend(records[child])
        struct.pack_into("<H", block, offset + 0x46, slots[child])
    struct.pack_into("<4sHHI", block, 0, b"HWGV", HEADER, len(slots), len(block))
    v[start:start + len(block)] = block


def is_glass(v, group, material):
    table, count = struct.unpack_from("<QH", v, group + 16)
    table -= VIRTUAL
    if not 0 <= material < count or not 0 <= table <= len(v) - 8*count:
        raise ValueError("Invalid glass material index")
    shader = struct.unpack_from("<Q", v, table + 8*material)[0] - VIRTUAL
    if not 0 <= shader <= len(v) - 4:
        raise ValueError("Invalid glass shader link")
    return struct.unpack_from("<I", v, shader)[0] == GLASS_SHADER


def _components(points, indices):
    """Group triangles at shared positions, including duplicated UV seam vertices."""
    parent = list(range(len(points)))
    def root(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen = {}
    for i, p in enumerate(points):
        parent[i] = seen.setdefault(tuple(p), i)
    for i in range(0, len(indices), 3):
        a, b, c = map(root, indices[i:i+3])
        parent[b] = parent[c] = a
    groups = {}
    for i in indices:
        groups.setdefault(root(i), []).append(i)
    return groups.values()


def _matches(points, record, side):
    # Row-vector fit into the donor shatter map. X and Y are in map cells,
    # Z is distance to the pane in vehicle space. Phoenix side maps are cropped.
    width, height = struct.unpack_from("<HH", record, 0x48)
    if not width or not height:
        return False
    matrix = np.frombuffer(record, "<f4", 16).reshape(4, 4)
    uvz = (points @ matrix[:3, :3] + matrix[3, :3]) / (width, height, 1)
    (x0, y0, z0), (x1, y1, z1) = uvz.min(0), uvz.max(0)
    # Heuristic tolerances exclude small trim, offset lights and multi-pane shells.
    return (-.2 <= z0 <= z1 <= .2 and -.3 <= x0 <= x1 <= 1.3
            and x1-x0 >= .3 and abs((x0+x1)/2 - .5) <= .25
            and (-1.8 if side else -.4) <= y0 <= y1 <= 1.45 and y1-y0 >= .25
            and abs((y0+y1)/2 - .5) <= (.95 if side else .35))


def _subset(item, indices, joint):
    points, normals, uv, _, _, material = item
    local = {old:i for i,old in enumerate(dict.fromkeys(indices))}
    return ([points[i] for i in local], [normals[i] for i in local],
            {key: [values[i] for i in local] for key, values in uv.items()},
            [local[i] for i in indices], joint, material)


def bind_windows(items, fragment, base, bones, records, encode):
    """Return encoded sections in source order and each unique pane's final slot."""
    panes = {child: record for child, record in records.items()
             if WINDOW_BONES.get(child) in bones}
    # Encode ordinary geometry immediately. Hold only glass until competing matches across
    # materials or 16-bit batches are known. A CWGV can target just one section.
    sections = []
    pending = {}
    hits = Counter()
    for item in items:
        pts, _, _, ix, joint, material = item
        if (not panes or joint != bones["chassis"]
                or not is_glass(fragment.v, fragment.group, base + material)):
            sections.append(encode(item))
            continue
        points = np.asarray(pts)
        groups = {}
        for faces in _components(pts, ix):
            component = points[faces]
            matches = [child for child, record in panes.items()
                       if _matches(component, record, WINDOW_BONES[child].startswith("window_"))]
            child = matches[0] if len(matches) == 1 else None
            groups.setdefault(child, []).extend(faces)
        hits.update(groups.keys())
        pending[len(sections)] = item, groups
        sections.append(None)

    output = []
    slots = {}
    for i, section in enumerate(sections):
        if i not in pending:
            output.append(section)
            continue
        item, groups = pending.pop(i)
        remainder = []
        for child, faces in groups.items():
            if child is None or hits[child] != 1:
                remainder.extend(faces)
                continue
            slots[child] = len(output)
            output.append(encode(_subset(item, faces, bones[WINDOW_BONES[child]])))
        if remainder:
            if len(remainder) != len(item[3]):
                item = _subset(item, remainder, item[4])
            output.append(encode(item))
    return output, slots
