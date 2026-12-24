"""Validate the full Windows package namespace before creating output files."""
import stat
from zipfile import ZIP_DEFLATED, ZIP_STORED
from asset_paths import safe_member_segment

def check_members(archive):
    members = archive.infolist()
    if len(members) > 4096 or sum(i.file_size for i in members) > 2**30:
        raise ValueError("Package exceeds 4096 files or 1 GiB")
    seen = set()
    for entry in members:
        key = entry.filename
        parts = key.split("/")
        if (entry.orig_filename != key or entry.flag_bits & 1
                or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)
                or entry.external_attr & 0x400 or len(parts) > 32):
            raise ValueError("Unsupported archive member")
        for part in parts:
            if not safe_member_segment(part):
                raise ValueError("Unsafe member path")
        if key == "vehicle.json":
            if entry.file_size > 4 * 1024**2:
                raise ValueError("Project JSON exceeds 4 MiB")
        elif len(parts) < 2 or parts[0] != "assets" or not key.lower().endswith((".glb",".gltf",".bin",".png",".jpg",".jpeg")):
            raise ValueError("Unexpected archive member")
        if key.casefold() in seen:
            raise ValueError("Duplicate package member")
        seen.add(key.casefold())
    if "vehicle.json" not in seen:
        raise ValueError("Missing vehicle.json")
