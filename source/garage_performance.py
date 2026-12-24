"""Low-budget Paint preview: open floor, actual podium and car lifts only.

No building geometry, displays, workshop props, photographic room maps or
asset warmup. Ordinary installed previews are attached by the same caller.
"""
import numpy as np

def performance_stage_count():return 3

def append_performance_workshop(doc,blob,parts,cx,cz,top,car_extent=None,
                                *,lift_count=4,progress=None):
    from garage_scene import Workshop,WALL_IDS,append_contact_shadow
    from garage_floor import FLOOR_DROP,FLOOR_MATS,_floor_plane,_turntable
    from garage_annex import build_annex_floor,lift_placements,width
    from garage_parking_lift import append_parking_lifts
    from garage_progress import Progress
    assert len(doc.get("buffers",()))==1
    width(lift_count) # reject illegal wing sizes before allocating geometry
    reporter=Progress(progress);total=performance_stage_count()
    reporter.emit(0,total,"Building the open floor and fitting podium")
    floor=top-FLOOR_DROP;hx,hz=3.65,4.25
    w=Workshop();w.group="floor";w.transform=lambda p:np.asarray(p,dtype=float)
    _floor_plane(w,cx,cz,floor,hx,hz)
    _turntable(w,cx,cz,floor,top)
    build_annex_floor(w,cx,cz,top,hx,hz,lift_count)
    pbr_mats=doc.setdefault("materials",[])
    ids={"floor":set(),"performance":set()}
    seen={item[0] for item in parts}
    for i,((group,key),(v,n,ix,uv)) in enumerate(w.batches.items()):
        if group!="floor":raise ValueError("Performance garage must not contain architecture")
        mid=WALL_IDS["floor"]+i
        if mid in seen:raise ValueError("Performance floor ID collides with imported car")
        rgb,rough,metal,emit=FLOOR_MATS[key]
        # Keep actual metallic podium/frame values; the rest is intentionally
        # matte. Existing vehicle textures are untouched by this profile.
        col=[c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4 for c in rgb]
        mat={"name":"Garage "+key,"doubleSided":True,
            "pbrMetallicRoughness":{"baseColorFactor":[*col,1.],
                "roughnessFactor":max(rough,.65) if key=="floor_slab" else rough,
                "metallicFactor":metal}}
        if emit:mat["emissiveFactor"]=[min(1.,c*emit) for c in rgb]
        slot=len(pbr_mats);pbr_mats.append(mat)
        parts.append((mid,slot,np.asarray(v,"f"),np.asarray(n,"f"),np.asarray(ix,"u4")))
        parts.source.append(({},np.eye(3)))
        ids["floor"].add(mid)
    reporter.emit(1,total,"Placing the existing parking lifts")
    from garage_optional import optional_append
    combined,groups=optional_append(append_parking_lifts,doc,blob,parts,lift_placements(cx,cz,floor,lift_count=lift_count),
                                       performance=True)
    ids.update(groups)
    reporter.emit(2,total,"Preparing the fitted-car contact preview")
    combined=append_contact_shadow(doc,combined,parts,cx,cz,top,car_extent,ids)
    reporter.emit(3,total,"Performance Garage CPU data prepared")
    return bytes(combined),ids
