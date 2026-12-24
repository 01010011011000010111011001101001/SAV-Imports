"""Opt-in fitting for stored compiler-generated vehicle drawables."""
import struct

def fit_brakes(section, factor):
    """Uniformly resize rigid brake mounts without moving their pivots."""
    if not 0 < factor <= 1:raise ValueError("invalid brake scale")
    buf=bytearray(section)
    def ptr(field):
        pos=struct.unpack_from("<Q",buf,field)[0]-0x50000000
        if not 0<=pos<len(buf):raise ValueError("bad skeleton pointer")
        return pos
    sk=ptr(ptr(24)+24)
    bones,inv,local=[ptr(sk+i) for i in (40,48,56)]
    count=struct.unpack_from("<H",buf,sk+108)[0]
    parents={struct.unpack_from("<H",buf,bones+i*80+70)[0] for i in range(count)}
    found=set()
    for i in range(count):
        a=bones+i*80
        p=ptr(a+48)
        name=bytes(buf[p:p+40]).split(b"\0")[0].decode("ascii")
        kind,_,corner=name.rpartition("_")
        if kind not in ("brakedisc","caliper","brakedisc_guard") or corner not in ("lf","rf","lr","rr"):continue
        if i in parents or name in found or struct.unpack_from("<3f",buf,a+32)!=(1.,1.,1.):
            raise ValueError("expected an unscaled brake leaf")
        found.add(name)
        struct.pack_into("<3f",buf,a+32,*([factor]*3))
        # Local basis scales about the joint. The inverse also scales translation.
        for start,n,m in ((local,3,factor),(inv,4,1/factor)):
            for j in range(n):
                at=start+i*64+j*16
                v=struct.unpack_from("<3f",buf,at)
                struct.pack_into("<3f",buf,at,*(x*m for x in v))
    if not all(f"{part}_{wheel}" in found for part in ("caliper","brakedisc") for wheel in ("lf","rf","lr","rr")):
        raise ValueError("incomplete brake mounts")
    return bytes(buf)

def exclude_sections(section, box, expected):
    """Filter complete generated rigid sections contained in a vehicle-local box."""
    buf=bytearray(section)
    def ptr(field):
        pos=struct.unpack_from("<Q",buf,field)[0]-0x50000000
        if not 0<=pos<len(buf):raise ValueError("invalid drawable link")
        return pos
    def compact(pos,width,indices,count):
        if pos+width*count>len(buf):raise ValueError("array extent")
        raw=b"".join(buf[pos+i*width:pos+(i+1)*width] for i in indices)
        buf[pos:pos+len(raw)]=raw
    draw=ptr(24)
    if buf[draw+184]!=3 or len(box)!=6 or expected<1:raise ValueError("unsupported filter")
    stream=ptr(draw+176)
    selected=[]
    models=set()
    counts=set()
    from vehicle_glass import geometry_slot, read_windows, write_windows
    windows=read_windows(buf)
    slots=None
    for lod in range(4):
        field=draw+80+8*lod
        if not struct.unpack_from("<Q",buf,field)[0]:continue
        level=ptr(field)
        if struct.unpack_from("<HH",buf,level+8)!=(1,1):raise ValueError("expected single compiled model")
        model=ptr(ptr(level))
        if model in models:raise ValueError("shared model")
        models.add(model)
        n,cap=struct.unpack_from("<HH",buf,model+16)
        counts.add(n)
        if n!=cap or n<=expected or struct.unpack_from("<H",buf,model+54)[0]!=n:
            raise ValueError("invalid section count")
        bounds=ptr(model+24)
        keep=[]
        for i in range(n):
            row=struct.unpack_from("<8f",buf,bounds+32*(i+1))
            if not all(box[j]<=row[j]<=row[j+4]<=box[j+3] for j in range(3)):
                keep.append(i)
        if len(keep)!=n-expected:raise ValueError("unexpected number of excluded sections")
        if windows:
            remap={old:new for new,old in enumerate(keep)}
            current={}
            for key,record in windows.items():
                slot=geometry_slot(record)
                if slot>=n:raise ValueError("Invalid glass section before exclusion")
                if slot in remap:current[key]=remap[slot]
            if slots is not None and slots!=current:
                raise ValueError("Inconsistent glass geometry after section exclusion")
            slots=current
        selected.extend((len(models)-1)*n+i for i in keep)
        from native_palette import MASK_STRIDE
        for offset,width in ((8,8),(32,2),(40,MASK_STRIDE)):
            compact(ptr(model+offset),width,keep,n)
        compact(bounds+32,32,keep,n)
        struct.pack_into("<HH",buf,model+16,len(keep),len(keep))
        struct.pack_into("<H",buf,model+54,len(keep))
    if len(counts)!=1:raise ValueError("expected uniform generated LOD sections")
    if windows:write_windows(buf,windows,slots)
    n=counts.pop()
    levels=len(models)
    for i,(units,width) in enumerate(((4,16),(1,4),(1,4),(1,4),(1,80))):
        field=stream+16*i
        at=ptr(field)
        old=levels if i in (1,2) else n*levels
        if struct.unpack_from("<HH",buf,field+8)!=(old*units,old*units):
            raise ValueError("streaming table mismatch")
        if i==1:continue
        if i in (2,3):
            num=levels if i==2 else len(selected)
            step=n-expected if i==2 else 1
            for j in range(num):
                struct.pack_into("<HH",buf,at+4*j,j*step,(j+1)*step)
        else:
            compact(at,width,selected,old)
            num=len(selected)
        struct.pack_into("<HH",buf,field+8,num*units,num*units)
    return bytes(buf)

def orient_right_wheels(section):
    """Orient the verified native rim sockets without changing wheel quaternions.

    A second pass on an already corrected resource leaves it byte-identical.
    Imported wheel geometry must retain its authored scene-space transforms.
    """
    buf=bytearray(section)
    def ptr(field):
        pos=struct.unpack_from("<Q",buf,field)[0]-0x50000000
        if not 0<=pos<len(buf):raise ValueError("bad skeleton pointer")
        return pos
    sk=ptr(ptr(24)+24)
    bones,inv,local=[ptr(sk+i) for i in (40,48,56)]
    count=struct.unpack_from("<H",buf,sk+108)[0]
    parents={struct.unpack_from("<H",buf,bones+i*80+70)[0] for i in range(count)}
    found=set()
    for i in range(count):
        a=bones+80*i
        p=ptr(a+48)
        name=bytes(buf[p:p+40]).split(b"\0")[0]
        if name not in (b"wheel_rf",b"wheel_rr"):continue
        if i in parents or name in found:
            raise ValueError("expected two right wheel leaves")
        found.add(name)
        scale=struct.unpack_from("<3f",buf,a+32)
        basis_x=struct.unpack_from("<f",buf,inv+i*64)[0]
        if scale==(-1.,1.,-1.) and basis_x < -0.99:
            continue
        if scale!=(1.,1.,1.) or not basis_x >= 0.99:
            raise ValueError("unexpected native right wheel orientation")
        # Preserve the physical wheel quaternion. Paired sign changes keep
        # the basis right-handed and turn the rim face outwards.
        struct.pack_into("<3f",buf,a+32,-1.,1.,-1.)
        for j in (0,2):
            at=local+i*64+16*j
            struct.pack_into("<3f",buf,at,*(-v for v in struct.unpack_from("<3f",buf,at)))
        for j in range(4):
            at=inv+i*64+16*j
            vx,vy,vz=struct.unpack_from("<3f",buf,at)
            struct.pack_into("<3f",buf,at,-vx,vy,-vz)
    if len(found)!=2:raise ValueError("missing right wheel leaves")
    return bytes(buf)
