"""Recover only approved build data from the exact public SAV Imports v1.0 executable.

The executable is never launched. Requires Python 3.11+ and PyInstaller 6.22.3.
This release-specific helper does not extract Qt, application code, donor geometry or game archives.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat

EXE_BYTES = 1187347863
EXE_SHA = 'b6de918f1fcc1929d5eb362f2fc176e94b638b117a9f45a462d8f9c58c16bfcb'
INDEX_SHA = '7a7a7bdc3f38782a95e16420f4f4ed81472a88d308312970f3c3b0a2010b6f85'
ENTRY_COUNT = 1380
RAW_BYTES = 1854498652
ROOTS = {"assets", "addon-parts", "starter-cars", "vise-repair", "native-resources"}
SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9_.+ \[\]-]+$")
RESERVED = {"con", "prn", "aux", "nul", *(f"com{x}" for x in range(1, 10)), *(f"lpt{x}" for x in range(1, 10))}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def ordinary(path, directory=False):
    st = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    require(expected(st.st_mode) and not stat.S_ISLNK(st.st_mode) and not (getattr(st, "st_file_attributes", 0) & 0x400), f"Not an ordinary {'folder' if directory else 'file'}: {path}")
    return st

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def namesafe(label):
    require(isinstance(label, str) and chr(92) not in label, "Expected a forward-slash path")
    p = PurePosixPath(label)
    require(len(p.parts) >= 2 and p.parts[0] in ROOTS and p.as_posix() == label, f"Off-list asset path: {label}")
    for part in p.parts:
        require(part not in (".", "..") and SAFE_COMPONENT.fullmatch(part) and not part.endswith((".", " ")) and part.split(".")[0].lower() not in RESERVED, f"Unsafe path component: {label}")
    require(not PureWindowsPath(label).drive, f"Drive in asset path: {label}")
    return p

def extract(exe, index, out):
    from PyInstaller.archive.readers import CArchiveReader
    old = ordinary(exe)
    require(old.st_size == EXE_BYTES and digest(exe) == EXE_SHA, "EXE is not the verified steering-free v1.0 release")
    require(ordinary(index).st_size <= 1024*1024, "Manifest is too large")
    raw = index.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == INDEX_SHA, "Manifest does not match the exact v1.0 source archive")
    rows = json.loads(raw)["inputs"]
    require(len(rows) == ENTRY_COUNT, "Wrong asset count")
    reader = CArchiveReader(str(exe))
    archive = {}
    for key, info in reader.toc.items():
        norm = key.replace(chr(92), "/").casefold()
        require(norm not in archive, f"Duplicate archive name: {key}")
        archive[norm] = (key, info)
    work = []
    seen = set()
    for row in rows:
        rel = namesafe(row["path"])
        key = rel.as_posix().casefold()
        require(key not in seen and key in archive, f"Missing or duplicate approved asset: {rel}")
        seen.add(key)
        exact, info = archive[key]
        require(exact.replace(chr(92),"/") == rel.as_posix() and info[-1] in ("b","x") and info[2] == row["size"], f"Archive metadata mismatch: {rel}")
        require(type(row["size"]) is int and 0 < row["size"] <= 128*1024**2 and re.fullmatch(r"[0-9a-f]{64}", row["sha256"]), f"Invalid expected size or hash: {rel}")
        work.append((rel, exact, row["size"], row["sha256"]))
    require(sum(x[2] for x in work) == RAW_BYTES, "Wrong uncompressed total")
    parent = out.parent.resolve(strict=True)
    ordinary(parent, directory=True)
    out = parent / out.name
    require(shutil.disk_usage(parent).free >= RAW_BYTES+64*1024**2, "Need 1.92 GB free on the destination drive")
    out.mkdir(exist_ok=False)
    print(f"Extracting to new folder: {out}", flush=True)
    bytes_written = 0
    for i, (rel, name, size, sha) in enumerate(work, 1):
        data = reader.extract(name)
        require(len(data)==size and hashlib.sha256(data).hexdigest()==sha, f"Asset check failed: {rel}")
        target = out
        for part in rel.parts[:-1]:
            target /= part
            target.mkdir(exist_ok=True)
            ordinary(target, directory=True)
        dest = target/rel.name
        require(dest.parent.resolve().is_relative_to(out), f"Destination escaped runtime-assets: {rel}")
        with dest.open("xb") as stream:
            stream.write(data)
        bytes_written += size
        if i % 250 == 0:
            print(f"Verified {i}/{len(work)} inputs", flush=True)
    now=ordinary(exe)
    require((old.st_size, old.st_mtime_ns)==(now.st_size, now.st_mtime_ns), "Input EXE changed during extraction")
    print(f"Verified {len(work)} files / {bytes_written} bytes; no executable code was run or extracted.",flush=True)

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe",type=Path,help="Exact released SAV Imports v1.0 EXE (spaced or dotted name)")
    parser.add_argument("output",type=lambda s:Path(s).absolute(),help="New nonexisting output folder, with existing parent")
    parser.add_argument("--index",type=Path,default=Path(__file__).with_name("runtime-input-index-public.json"))
    args=parser.parse_args()
    try:
        extract(args.exe,args.index,args.output)
    except (OSError, ValueError, KeyError, ImportError) as e:
        parser.exit(1, f"Asset recovery failed: {e}" + chr(10) + "A newly started output directory may be partial. Choose a new path on retry." + chr(10))


