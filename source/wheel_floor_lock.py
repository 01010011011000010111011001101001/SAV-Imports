"""Shared measured tyre contact for Fit, Paint and fitted export."""
import numpy as np
from wheel_camber import matrix
from review_geometry_edits import DELETED,hide_deleted_in_fit
def deleted_signature(fit):
    return frozenset(k for k,v in getattr(fit.studio,"face_overrides",{}).items() if v==DELETED)

def signature(fit):
    from addon_commit import preview_key
    return (fit.import_yaw,float(fit.scale.value()),tuple(fit.get_values(fit.offset)),tuple(fit.wheel_scales()),fit.front_width.value(),fit.rear_width.value(),fit.front_track.value(),fit.rear_track.value(),tuple(fit.wheel_longitudinal_offsets()),fit.front_camber.value(),fit.rear_camber.value(),fit.donor.currentData()["id"],preview_key(fit),deleted_signature(fit))

def original_heights(fit):
    return np.asarray([fit.front_height.value()]*2+[fit.rear_height.value()]*2,float)/1000.

def contact_points(fit):
    from addon_commit import preview_fit_data,preview_key
    key=(id(fit.source_parts),id(fit.wheel_face_masks),fit.import_yaw,preview_key(fit),deleted_signature(fit))
    cached=getattr(fit,"_floor_contact_cache",None)
    if cached and cached[0]==key:return cached[1]
    hidden,records,assets,replaced=preview_fit_data(fit)
    hidden=hide_deleted_in_fit(fit,hidden)
    rows=[[] for _ in range(4)];rubber=[[] for _ in range(4)]
    rubber_masks=getattr(fit,"_rubber_masks",None)
    if rubber_masks is None or len(rubber_masks)!=len(fit.source_parts):
        from paint_choice import wheel_rubber_masks
        from geometry_candidates import geometry_islands
        rubber_masks=wheel_rubber_masks(fit.source_doc,fit.source_parts,fit.wheel_face_masks,geometry_islands(fit.source_doc,fit.source_blob)) if hasattr(fit,"source_blob") else [np.zeros_like(m,dtype=bool) for m in fit.wheel_face_masks]
    for part,owner,hide,rm in zip(fit.source_parts,fit.wheel_face_masks,hidden,rubber_masks):
        _,_,v,_,ix=part;faces=ix.reshape(-1,3)
        for c in range(4):
            if c in replaced:continue
            mask=(owner==c)&~hide
            if mask.any():rows[c].append(v[np.unique(faces[mask])]);
            if (mask&rm).any():rubber[c].append(v[np.unique(faces[mask&rm])])
    yaw=np.array([-1.,1.,-1.]) if fit.import_yaw==180 else np.ones(3)
    for r,c,_ in records:
        if not isinstance(c,int) or r["category"] not in ("wheel","tire"):continue
        _,_,geometry,_,origin,normalization=assets[r["asset_sha256"]];m=np.asarray(r["matrix"],float)
        for _,_,v,_,ix in geometry:
            points=((v[np.unique(ix)]/normalization+origin)@m[:3,:3].T+m[:3,3])*yaw
            rows[c].append(points)
    result=[np.concatenate(rubber[c] or rows[c]) if rubber[c] or rows[c] else None for c in range(4)]
    if any(p is None or not len(p) or not np.isfinite(p).all() for p in result):return None
    fit._floor_contact_cache=(key,result);return result

def unshifted(fit):
    if getattr(fit,"source_wheels",None) is None:return None
    points=contact_points(fit)
    if points is None:return None
    s=float(fit.scale.value());off=fit.get_values(fit.offset);sizes=fit.wheel_scales()
    widths=np.asarray([fit.front_width.value()]*2+[fit.rear_width.value()]*2)/100
    hub=fit.source_wheels
    out=[]
    for c,p in enumerate(points):
        weight=matrix(fit,c)[1]*np.array([widths[c],1.,1.])*sizes[c]*s
        # The exact lowest referenced vertex after mirrored camber, relative to hub.
        low=np.min((p[:,0]-hub[c,0])*weight[0]+(p[:,1]-hub[c,1])*weight[1]+(p[:,2]-hub[c,2])*weight[2])
        out.append(hub[c,1]*s+off[1]+low)
    return np.asarray(out)

def heights(fit):
    if not hasattr(fit,"_floor_lock_enabled"):return original_heights(fit)
    if not fit._floor_lock_enabled:return original_heights(fit)
    old=getattr(fit,"_legacy_floor_signature",None)
    if old is not None:
        if old==signature(fit):return original_heights(fit)
        fit._legacy_floor_signature=None
    low=unshifted(fit)
    if low is None:return original_heights(fit)
    return float(np.median(fit.donor_floor))-low
