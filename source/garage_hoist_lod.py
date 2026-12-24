"""Optional low-memory static display derivatives for the verified original
NVIDIA crane and V8. Original source files remain the high-detail option.
No import/review/export/runner assets are changed by this module."""
import functools,hashlib,json
from pathlib import Path
import numpy as np
from garage_photoprops import Asset,Primitive
ROOT=Path(__file__).resolve().parent/'assets'/'engine_hoist'/'preview_lod'
@functools.lru_cache(maxsize=1)
def _manifest():
    d=json.loads((ROOT/'manifest.json').read_text())
    for name,sha in d['files'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=sha:
            raise ValueError("Display derivative checksum mismatch: "+name)
    return d
@functools.lru_cache(maxsize=2)
def _rows(kind):
    d=_manifest()['rows'][kind];out=[]
    with np.load(ROOT/(kind+'.npz'),allow_pickle=False) as z:
        for row in d:
            prefix=f"{row['primitive']:02d}_"
            v=z[prefix+'v'];n=z[prefix+'n'];ix=z[prefix+'ix']
            attrs={k:z[prefix+k] for k in row['attributes']}
            assert len(ix)==row['triangles']*3 and len(v)==row['vertices'] and np.max(ix)<len(v)
            out.append(Primitive(row['mat'],v,n,ix,attrs))
    return tuple(out)
@functools.lru_cache(maxsize=1)
def preview_crane():
    p=ROOT.parent/'serviceTool_engine_hoist_a01'/'normalized.gltf'
    if hashlib.sha256(p.read_bytes()).hexdigest()!=_manifest()['sources']['crane_normalized_sha256']:
        raise ValueError("Crane source changed; regenerate display derivative")
    d=json.loads(p.read_text());prims=_rows('crane')
    a=Asset('nvidia_serviceTool_engine_hoist_a01',p,d,prims)
    # Already expressed in exact original validated local station pose.
    return a,tuple((p,p.xyz,p.normal) for p in prims)
@functools.lru_cache(maxsize=1)
def preview_v8():
    d=json.loads((ROOT/'v8-resources.json').read_text());b=(ROOT/'v8-images.bin').read_bytes()
    return d,b,[(p.mat,p.xyz,p.normal,p.index,p.attrs['TEXCOORD_0']) for p in _rows('v8')]
