"""Private 1.0.2.1 structural readback. A passing result says nothing about runtime assembly."""
import struct
import numpy as np
from vehicle_glass import WINDOW_BONES, geometry_slot, is_glass, read_windows

REQUIRED = {"chassis", "steeringwheel", "seat_dside_f", "seat_pside_f",
            "wheel_turn_lf", "wheel_turn_rf"} | {
    part+"_"+corner for part in ("wheel","caliper","brakedisc") for corner in ("lf","rf","lr","rr")}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify_pose(parents, local, inverse):
    # The fourth column includes native tags. Only the 4x3 affine data are floats.
    check(len(parents)>0 and local.shape==inverse.shape==(len(parents),4,3),"Incomplete bind pose")
    check(np.isfinite(local).all() and np.isfinite(inverse).all(),"Non-finite bind pose")
    world=np.tile(np.eye(4),(len(parents),1,1))
    inv=world.copy()
    world[:,:,:3]=local
    inv[:,:,:3]=inverse
    for i,parent in enumerate(parents):
        if i==0:
            check(parent==65535,"Invalid chassis root")
        else:
            check(0<=parent<i,f"Missing or cyclic parent at joint {i}")
            world[i]=world[i]@world[parent]
    error=np.abs(world@inv-np.eye(4))
    check(np.isfinite(error).all() and error.max()<.001,
          f"Invalid parent or inverse bind at joint {error.max((1,2)).argmax()}")


def check_windows(v, group, windows, materials, joints, layout):
    for child,record in windows.items():
        slot=geometry_slot(record)
        check(slot<len(joints),
              f"Glass child {child} targets section {slot} of {len(joints)} sections (zero-based)")
        material=struct.unpack_from("<H",v,materials+2*slot)[0]
        check(is_glass(v,group,material),f"Glass child {child} targets non-glass section {slot}")
        check(layout[joints[slot]][0]==WINDOW_BONES.get(child),
              f"Glass child {child} targets the wrong joint in section {slot}")


def inspect_fragment(raw, *, lamp_levels=None):
    check(raw[:8]==b"RSC8\x62\x1f\0\0","Unsupported fragment header")
    size,gpu=(x&~15 for x in struct.unpack_from("<II",raw,8))
    check(size+gpu+16==len(raw),"Truncated fragment")
    v=memoryview(raw)[16:16+size]
    p=memoryview(raw)[16+size:]
    def word(at,fmt="H"):
        return struct.unpack_from("<"+fmt,v,at)[0]
    def ptr(at,length):
        start=word(at,"Q")-0x50000000
        check(0<=start<=size-length,f"Missing or invalid resource link at {at:#x}")
        return start
    draw=ptr(24,112)
    sk=ptr(draw+24,112)
    count=word(sk+108)
    check(count>0,"Missing primary skeleton")
    bones=ptr(sk+40,count*80)
    pose=[np.frombuffer(v,"<f4",count*16,ptr(sk+field,count*64)).reshape(count,4,4)[:,:,:3]
          for field in (56,48)]
    layout=[]
    for i in range(count):
        a=bones+80*i
        name=bytes(v[ptr(a+48,1):][:128]).split(b"\0")[0].decode("ascii")
        check(word(a+72)==i and word(a+76)==i,f"Invalid joint reference for {name}")
        layout.append((name,word(a+70),word(a+74)))
    missing=REQUIRED-{row[0] for row in layout}
    check(not missing,"Missing mechanical or occupant joints "+", ".join(sorted(missing)))
    verify_pose([row[1] for row in layout],*pose)
    windows=read_windows(v)
    check(not windows or word(draw+80,"Q"),"Missing first drawable level for breakable glass")
    levels=0
    for field in range(draw+80,draw+112,8):
        if not word(field,"Q"):continue
        levels+=1
        level=ptr(field,16)
        check(word(level+8)==word(level+10)==1,"Unexpected drawable model count")
        m=ptr(ptr(level,8),64)
        n=word(m+16)
        check(n and n==word(m+18)==word(m+54),"Inconsistent geometry and material slot counts")
        table=ptr(m+8,n*8)
        materials=ptr(m+32,2*n)
        from native_palette import MASK_STRIDE, validate_section_masks
        mask=ptr(m+40,MASK_STRIDE*n)
        check(mask+n*MASK_STRIDE<=table,"Section masks overlap the geometry table. Recompile this legacy package")
        joints=[]
        for j in range(n):
            g=ptr(table+8*j,80)
            check(word(g+44)==count,"Geometry palette does not match the primary skeleton")
            vb=ptr(g+8,80)
            decl=ptr(vb+64,320)
            length=4*word(vb+8,"I")
            offset=word(vb+24,"Q")-0x60000000
            check(0<=offset<=gpu-length and length>=128,"Invalid vertex allocation")
            start=(struct.unpack_from("<I",p,offset+32)[0]>>8)*2
            widths=[v[decl+208+i] for i in range(52) if word(decl+4*i,"I")==start and v[decl+208+i]]
            check(widths in ([1],[2]),"Invalid rigid bone channel")
            width=widths[0]
            vertices=word(decl+312,"Q")>>10
            check(vertices and 128<=start<=length-vertices*width,"Truncated joint stream")
            ids=np.frombuffer(p,"<u"+str(width),vertices,offset+start)
            bone=int(ids[0])
            check(bone<count and (ids==bone).all(),f"Section {j} has an invalid rigid joint")
            joints.append(bone)
        if lamp_levels is not None:
            from vehicle_lighting import check_lamp_sections
            lamp_levels.append(check_lamp_sections(v,ptr(draw+16,26),materials,joints,layout))
        validate_section_masks(v[mask:mask+n*MASK_STRIDE],joints,count,v[m+49])
        if windows:
            check_windows(v,ptr(draw+16,26),windows,materials,joints,layout)
    check(levels,"No active drawable LOD")
    return layout,pose


def check_handling(path,model):
    import json
    from handling_info import validate_binding,inspect_private
    manifest=json.loads((path/"package.json").read_text(encoding="utf-8-sig"))
    private=manifest.get("privateHandlingInfo",False)
    import handling_catalog
    handling_catalog.validate(manifest.get("handlingOverrides",{}),private)
    resource=path/(model+"_handlinginfo.zmt")
    if type(private) is not bool or resource.is_file()!=private or (resource.name in manifest["files"])!=private:
        raise ValueError("Handling mode and local resource disagree for "+model)
    validate_binding((path/"startup.body").read_bytes(),model,private)
    if private:
        inspect_private(resource.read_bytes(),model)
        if manifest.get("handlingRevision")==2:
            from handling_info import validate_presets
            validate_presets((path/"startup.body").read_bytes(),model)
        elif "handlingRevision" in manifest or "handlingOverrides" in manifest:
            raise ValueError("Unsupported private handling revision")


def check_package(path,model):
    if (path/"package.json").is_file():
        check_handling(path,model)
    reference=None
    lamp_levels=[]
    for suffix in ("","_mid","_hi"):
        name=model+suffix+".zft"
        try:
            layout,pose=inspect_fragment((path/name).read_bytes(),lamp_levels=lamp_levels)
            check(all(level==lamp_levels[0] for level in lamp_levels),
                  "Inconsistent lamp joints across native LODs")
            if reference is None:
                reference=layout,pose
            else:
                check(layout==reference[0] and all(np.array_equal(a,b) for a,b in zip(pose,reference[1])),
                      "Inconsistent skeleton or bind transforms across LODs")
        except (ValueError,struct.error,IndexError) as exc:
            raise ValueError(f"{name} — {exc}. Rebuild all three LODs from the same native profile.") from exc
