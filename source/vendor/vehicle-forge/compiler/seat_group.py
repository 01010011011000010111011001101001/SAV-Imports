"""Translate a complete rigid seat subtree in a pinned 1.0.2.1 skeleton."""
import struct
import numpy as np

def anchor_offsets(doc,cfg,reference):
    from complex_drawable import scene_instances
    placement=np.array(scene_instances(doc,cfg,reference,placement_only=True))
    bones=reference["drawable"]["skeleton"]
    # The editor expresses neutral seat positions relative to template
    # seating markers, in oriented glTF coordinates (X, Y up, Z rear).
    out={}
    for side,seat in cfg.get("seat_preview",{}).items():
        name={"left":"seat_dside_f","right":"seat_pside_f"}[side]
        bone,=(b for b in bones if b["name"]==name)
        x,y,z,_=placement@np.r_[seat["position"],1.]
        out[side]=(np.array([x,-z,y])-bone["pivot"]).tolist()
    if not out:raise ValueError("Set a seat anchor before enabling native seat translation")
    return out


def translate(section, bones, offsets, base):
    out=bytearray(section)
    for side,xyz in offsets.items():
        # The entry marker and ped origin follow seat_dside_f. Seated IK
        # follows the seat base instead. Keep the animated mover untouched.
        name={"left":"seat_base_lf","right":"seat_base_rf"}[side]
        root,=(b for b in bones if b["name"]==name)
        delta=np.asarray(xyz,dtype=float)
        if delta.shape!=(3,) or not np.isfinite(delta).all() or np.linalg.norm(delta)>.35:
            raise ValueError("Seat offset outside test envelope")
        if not np.allclose(np.array(bones[root["parent"]]["bind_matrix"]).reshape(4,4)[:3,:3],np.eye(3)):
            raise ValueError("Parent frame mismatch")
        def move(pos,expected,shift):
            old=np.array(struct.unpack_from("<3f",section,pos))
            if not np.allclose(old,expected,atol=2e-6,rtol=0):
                raise ValueError(f"Seat pose mismatch at {pos}")
            struct.pack_into("<3f",out,pos,*(old+shift))
        i=root["index"]
        for pos in (288+80*i,23920+64*i):
            move(pos,root["translation"],delta)
        subtree={i}
        for b in bones:
            j=b["index"]
            if b["parent"] in subtree:subtree.add(j)
            if j not in subtree:continue
            bind=np.asarray(b["bind_matrix"]).reshape(4,4)
            inv=np.linalg.inv(bind)
            move(42800+64*j,inv[3,:3],-delta@inv[:3,:3])
            if base:move(96384+48*j,bind[3,:3],delta)
        if len(subtree)!=1:raise ValueError("Unexpected seat hierarchy")
    return bytes(out)
