"""Display-only showroom LOD selection, never affects source/import/native fit.

The original asset loader remains available. Optimized aliases use measured
source bounds, original texture bytes, material IDs and exact retained vertex
attributes. All logical source names are retained for garage audit/placement.
"""
from functools import lru_cache
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parent
REGISTRY=ROOT/"assets"/"garage-display-lod-registry.json"
OPTIMIZED="optimized"
ORIGINAL="original"

@lru_cache(maxsize=1)
def registry():
    raw=json.loads(REGISTRY.read_text(encoding="utf-8"))
    aliases=raw["aliases"]
    if not isinstance(aliases,dict) or any(not isinstance(k,str) or v!=k+"_display_lod" for k,v in aliases.items()):
        raise ValueError("Invalid display-only LOD registry.")
    return aliases

def resolve_name(name,quality=OPTIMIZED):
    if quality not in (OPTIMIZED,ORIGINAL):
        raise ValueError("Showroom quality must be optimized or original.")
    return registry().get(name,name) if quality==OPTIMIZED else name

@lru_cache(maxsize=96)
def display_source_asset(name,quality=OPTIMIZED):
    """Load a preview-only source while preserving its logical asset name.

    Explicit original quality uses the immutable original source. A missing
    staged derivative safely falls back to that same source, logging the issue.
    """
    from garage_photoprops import source_asset,Asset
    try:selected=resolve_name(name,quality)
    except FileNotFoundError:return source_asset(name)
    if selected==name:return source_asset(name)
    folder=ROOT/"assets"/"polyhaven"/selected
    if not (folder/"display-lod-provenance.json").is_file():
        print("Display LOD unavailable; using original:",name,flush=True)
        return source_asset(name)
    try:a=source_asset(selected)
    except (OSError,ValueError,KeyError,TypeError,IndexError) as exc:
        print("Display LOD incomplete; using original:",name,exc,flush=True)
        return source_asset(name)
    return Asset(name,a.path,a.doc,a.prims)
