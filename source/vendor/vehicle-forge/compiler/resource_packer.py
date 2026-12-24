"""Lossless reference packaging. No game bytes are included with the SDK."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import zlib


class ResourcePacker:
    @staticmethod
    def extract_streams(archive, reference):
        output = bytearray()
        sections = []
        previous_end = None
        with archive.open("rb") as source:
            for entry in reference["streams"]:
                offset, size = entry["offset"], entry["stored"]
                if previous_end is not None and offset != (previous_end + 15) & ~15:
                    raise ValueError("non-contiguous source stream group")
                source.seek(offset)
                packed = source.read(size)
                decoder = zlib.decompressobj()
                body = decoder.decompress(packed, entry["decoded"] + 1)
                if (not decoder.eof or decoder.unused_data or len(body) != entry["decoded"]
                        or hashlib.sha256(body).hexdigest() != entry["sha256"]):
                    raise ValueError("archive stream identity mismatch")
                sections.append(body)
                output.extend(packed)
                output.extend(bytes(-len(output) % 16))
                previous_end = offset + size
        return bytes(output), sections

    @staticmethod
    def reconstruct_sections(sections, decoded_system):
        """Reassemble a measured map with one zlib member per declared block."""
        if len(decoded_system) < 16:
            raise ValueError("truncated system section")
        root, pointer = struct.unpack_from("<QQ", decoded_system)
        at = pointer & 0x0fffffff
        if root or pointer >> 28 != 5 or at + 10 > len(decoded_system):
            raise ValueError("invalid virtual block map")
        virtual, physical = decoded_system[at + 8:at + 10]
        if len(sections) != virtual + physical or b"".join(sections[:virtual]) != decoded_system:
            raise ValueError("reference requires a different block/chunk mapping")
        return decoded_system, b"".join(sections[virtual:]), virtual, physical

    @classmethod
    def from_archive(cls, archive, reference, decoded_system):
        packed, streams = cls.extract_streams(archive, reference)
        _, _, virtual, physical = cls.reconstruct_sections(streams, decoded_system)
        return packed, virtual, physical

    @staticmethod
    def stored_archive_reference(system, graphics, entry, expected_version):
        """Serialize a stored reference using its measured archive descriptors."""
        v, p = entry["virtualDescriptor"], entry["physicalDescriptor"]
        if not entry["isResource"] or entry["type"] != 3:
            raise ValueError("expected an archive vehicle fragment")
        if ((v & ~15), (p & ~15)) != (len(system), len(graphics)):
            raise ValueError("section sizes differ from the archive descriptors")
        if len(system) + len(graphics) != entry["entrySize"]:
            raise ValueError("entry size differs from the decoded resource size")
        version = ((v & 15) << 4) | (p & 15)
        if version != expected_version:
            raise ValueError("archive version differs from the streaming module")
        return ResourcePacker.stored_vehicle_fragment(system, graphics, version)

    @staticmethod
    def stored_vehicle_fragment(system, graphics, version=0x62):
        """Package finalized, aligned fragment sections with virtual then physical bytes."""
        if version != 0x62:
            raise ValueError("unsupported vehicle fragment version")
        sizes = (len(system), len(graphics))
        if any(size == 0 or size % 16 or size >= (1 << 28) for size in sizes):
            raise ValueError("expected nonempty 16-byte aligned fragment sections in pointer range")
        virtual = sizes[0] | (version >> 4)
        physical = sizes[1] | (version & 15)
        header = struct.pack("<4s4BII", b"RSC8", version, 0x1f, 0, 0, virtual, physical)
        return header + system + graphics

    @staticmethod
    def stored_rsc8(system, graphics, config):
        if graphics:
            raise ValueError("OpenRage GTA VI stored RSC8 writer does not support a physical section")
        if config not in (0, 1) or len(system) % 16 or len(system) >= 1 << 28:
            raise ValueError("unsupported stored resource layout")
        return struct.pack("<4s4BII", b"RSC8", 0x41, 0x1f, 0, config, len(system) | 4, 1) + system


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "manifest", "system", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--model", default="phoenix")
    parser.add_argument("--block-map-diagnostic", action="store_true",
                        help="write the validated archive-block representation for offline comparison")
    args = parser.parse_args()
    ref, = (r for r in json.loads(args.manifest.read_bytes())["resources"] if r["name"] == args.model)
    data, virtual, physical = ResourcePacker.from_archive(args.archive, ref, args.system.read_bytes())
    if not args.block_map_diagnostic:
        parser.error("use pack_reference_set.py with measured descriptors to export loose fragments")
    if args.output.suffix.lower() == ".zft":
        parser.error("block-map diagnostics require a non-streaming extension such as .blocks")
    with args.output.open("xb") as dest:
        dest.write(data)
    print(json.dumps(dict(form="OpenRage block-mapped", sha256=hashlib.sha256(data).hexdigest(),
                          size=len(data), virtualBlocks=virtual, physicalBlocks=physical)))

