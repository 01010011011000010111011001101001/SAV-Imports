"""Session-lifetime canonical full-workshop preload, entirely CPU-side."""
from dataclasses import dataclass
from threading import Lock
from time import monotonic_ns
import numpy as np

_LOCK=Lock()
_TEMPLATE=None
_BUILDING=False
_STATUS=(0,11,"Waiting to prepare the full workshop")

class Parts(list):
    def __init__(self):
        super().__init__();self.source=[]

@dataclass(frozen=True)
class Template:
    key:tuple
    doc:dict
    blob:bytes
    parts:Parts
    groups:dict
    cache_token:int=0

def status():
    with _LOCK:return _STATUS,_BUILDING

def active_template():
    with _LOCK:return _TEMPLATE

def ready_template(lift_count,display_quality="optimized",warehouse_walls=True):
    key=(int(lift_count),display_quality,bool(warehouse_walls))
    with _LOCK:return _TEMPLATE if _TEMPLATE is not None and _TEMPLATE.key==key else None

def prepare_static(lift_count,display_quality="optimized",warehouse_walls=True,progress=None,*,early_feed=False):
    """Build the empty annex and main bay without touching any editable car."""
    global _TEMPLATE,_BUILDING,_STATUS
    key=(int(lift_count),display_quality,bool(warehouse_walls))
    with _LOCK:
        if _TEMPLATE is not None and _TEMPLATE.key==key:return _TEMPLATE
        if _BUILDING:return None
        _BUILDING=True
    token=monotonic_ns();feed=None
    try:
        from garage_scene import append_workshop
        doc={"buffers":[{"byteLength":0}],"materials":[]}
        parts=Parts()
        if early_feed:
            from garage_gpu_preload import begin_texture_feed
            feed=begin_texture_feed(token)
        def report(done,total,label):
            global _STATUS
            with _LOCK:_STATUS=(done,total,label)
            if progress is not None:progress(done,total,label)
        blob,groups=append_workshop(doc,b"",parts,0.,0.,0.,annex=True,lift_count=lift_count,
                    warehouse_walls=warehouse_walls,display_quality=display_quality,
                    static_template=True,progress=report,
                    texture_feed=feed.offer if feed is not None else None)
        result=Template(key,doc,bytes(blob),parts,groups,token)
        if feed is not None:feed.template=result
        with _LOCK:_TEMPLATE=result
        return result
    finally:
        if feed is not None:feed.closed.set()
        with _LOCK:_BUILDING=False

def prepare_startup(progress=None):
    from garage_installed import enumerate_installed
    # First draw does not depend on one chosen runner. If Paint chooses a
    # different bay count/quality we retain the normal direct-decode path.
    inventory=enumerate_installed(max_cars=16)
    lift_count=max(4,(len(inventory)+1)//2)
    return prepare_static(lift_count,progress=progress,early_feed=True)

def _merge(doc,blob,parts,template,cx,cz,top):
    from garage_installed import _merge_payload,_ref
    source=template.doc
    start=(len(blob)+3)&~3
    pending,offsets,counts=_merge_payload(doc,source,start,len(template.blob))
    snapped=np.asarray((round(cx,4),round(top,4),round(cz,4)),dtype=np.float32)
    exact=np.asarray((cx,top,cz),dtype=np.float32)
    # Preserve the exact deck ID and the culler/showroom group memberships;
    # all methods allocate room IDs above the hero editor range.
    collision={p[0] for p in parts}&{p[0] for p in template.parts}
    if collision:raise ValueError("Prepared workshop IDs collide with the fitted car")
    updated=[];attributes=[]
    for (mid,mat,v,n,ix),(attrib,rot) in zip(template.parts,template.parts.source):
        slot=_ref(mat,counts["materials"],offsets["materials"],"workshop material") if mat>=0 else -1
        av={k:_ref(i,counts["accessors"],offsets["accessors"],"workshop attribute") for k,i in attrib.items()}
        delta=snapped if mid<269999 else exact
        updated.append((mid,slot,v+delta if delta.any() else v,n,ix))
        attributes.append((av,rot))
    # Every reference and transform has been validated before committing.
    combined=b"".join((blob,b"\0"*(start-len(blob)),template.blob))
    for key,rows in pending.items():
        if rows:doc.setdefault(key,[]).extend(rows)
    for ext in source.get("extensionsUsed",()):
        used=doc.setdefault("extensionsUsed",[])
        if ext not in used:used.append(ext)
    # In-process preview cache metadata only; never exported or written.
    doc["_savStaticImageOrigin"]=(template.cache_token,offsets["images"],counts["images"])
    parts.extend(updated);parts.source.extend(attributes)
    doc["buffers"][0]["byteLength"]=len(combined)
    return combined,{k:set(v) for k,v in template.groups.items()}

def append_cached_workshop(doc,blob,parts,cx,cz,top,car_extent=None,annex=False,lift_count=4,
                           warehouse_walls=True,*,progress=None,display_quality="optimized",garage_mode="complex"):
    if garage_mode=="performance":
        from garage_performance import append_performance_workshop
        return append_performance_workshop(doc,blob,parts,cx,cz,top,car_extent,lift_count=lift_count,progress=progress)
    if garage_mode!="complex":raise ValueError("Unknown Garage mode")
    from garage_scene import append_workshop,append_contact_shadow,workshop_stage_count
    from garage_progress import Progress
    template=ready_template(lift_count,display_quality,warehouse_walls) if annex else None
    total=workshop_stage_count(annex=annex)
    reporter=Progress(progress)
    built_here=False
    if template is None and annex and display_quality=="optimized":
        from garage_warmup import _available,MIN_AVAILABLE,FULL_ROOM_BUDGET
        if _available()>=MIN_AVAILABLE+3*FULL_ROOM_BUDGET:
            try:
                template=prepare_static(lift_count,display_quality,warehouse_walls,
                    progress=lambda done,count,label:reporter.emit(
                        int(done*max(1,total-3)/max(1,count)),total,label))
                built_here=template is not None
            except (OSError,ValueError,KeyError,TypeError,IndexError,MemoryError) as exc:
                print("Workshop template not retained; assembling directly:",exc,flush=True)
    if template is None:
        return append_workshop(doc,blob,parts,cx,cz,top,car_extent,annex=annex,
                  lift_count=lift_count,warehouse_walls=warehouse_walls,
                  progress=progress,display_quality=display_quality)
    reporter.emit(total-3 if built_here else 0,total,"Attaching the prepared workshop to the fitted car")
    try:full,groups=_merge(doc,blob,parts,template,cx,cz,top)
    except (OSError,ValueError,KeyError,TypeError,IndexError,OverflowError,MemoryError) as exc:
        print("Prepared workshop unavailable; assembling normally:",exc,flush=True)
        return append_workshop(doc,blob,parts,cx,cz,top,car_extent,annex=annex,
                       lift_count=lift_count,warehouse_walls=warehouse_walls,
                       progress=progress,display_quality=display_quality)
    reporter.emit(total-3,total,"Preloaded architecture, equipment, lamps and lifts attached")
    full=append_contact_shadow(doc,full,parts,cx,cz,top,car_extent,groups)
    from garage_floor import FLOOR_DROP
    from garage_lg_diagnostics import OLED,CURVED,LAPTOP,append_oled_diagnostics,append_workshop_displays
    from garage_photoprops import source_asset
    try:source_asset(OLED)
    except (FileNotFoundError,OSError,KeyError,ValueError):
        from garage_diagnostics import append_diagnostics
        wall_screens=append_diagnostics
    else:wall_screens=append_oled_diagnostics
    from garage_optional import optional_append
    full,tv_groups=optional_append(wall_screens,doc,full,parts,cx,cz,top-FLOOR_DROP,3.65,4.25)
    for side,ids in tv_groups.items():groups.setdefault(side,set()).update(ids)
    reporter.emit(total-2,total,"Wall diagnostics use the current fitted car")
    try:source_asset(CURVED);source_asset(LAPTOP)
    except (FileNotFoundError,OSError,KeyError,ValueError) as exc:
        print("LG bench screens unavailable:",exc,flush=True)
    else:
        from garage_annex import width
        from garage_optional import optional_append
        full,bench_groups=optional_append(append_workshop_displays,doc,full,parts,cx,cz,top-FLOOR_DROP,3.65,width(lift_count))
        for side,ids in bench_groups.items():groups.setdefault(side,set()).update(ids)
    reporter.emit(total-1,total,"Live display and fitted-car overlays attached")
    full=bytes(full)
    reporter.emit(total,total,"Workshop CPU data prepared from the preloaded room")
    return full,groups
