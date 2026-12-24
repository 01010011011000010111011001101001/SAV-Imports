"""Stored 1.0.2.1 rigid add-ons with the Phoenix two-layer paint profile."""
import struct

def bind_vehicle_paint(section, material_count, paint_indices, accents=()):
    """Use the embedded body shader for generated opaque paint slots."""
    buf=bytearray(section)
    def ptr(offset):
        v=struct.unpack_from("<Q",buf,offset)[0]-0x50000000
        if not 0<=v<len(buf):raise ValueError("invalid shader pointer")
        return v
    def link(offset,target):struct.pack_into("<Q",buf,offset,0x50000000+target)
    group=ptr(ptr(24)+16)
    table=ptr(group+16)
    base=struct.unpack_from("<H",buf,group+24)[0]-material_count
    if base not in (3,25,33):raise ValueError("unexpected reference shader count")
    if len(set(paint_indices))!=len(paint_indices):raise ValueError("duplicate paint index")
    paint=(0x4aa38282,0x476ac73a)
    def shader(i):return ptr(table+8*i)
    def family(q):return struct.unpack_from("<I",buf,q)[0]
    source=shader(0)
    if family(source)!=(paint[1] if base==3 else paint[0]):
        raise ValueError("missing native paint permutation")
    def diffuse(q):
        info=ptr(q+32)
        slots=[struct.unpack_from("<I",buf,info+12+8*i)[0]>>2
               for i in range(buf[info+4])
               if struct.unpack_from("<I",buf,info+8+8*i)[0]==0xc8e8c282]
        if len(slots)!=1 or slots[0]>=buf[info+1]:
            raise ValueError("unresolved diffuse texture")
        return 8*slots[0]
    page=ptr(8)
    cursor=(page+48+15)&~15
    def copy(at,size):
        nonlocal cursor
        dst=cursor
        cursor=(dst+size+15)&~15
        if cursor>len(buf):
            if len(buf)%65536 or buf[page+8]!=1:
                raise ValueError("unsupported virtual page map")
            buf.extend(bytes(65536))
        if any(buf[dst:cursor]) or at+size>len(buf):
            raise ValueError("insufficient free shader space")
        buf[dst:dst+size]=buf[at:at+size]
        return dst
    # Recompile cached emissive slots as opaque without sharing mutable
    # constant buffers. Preserve each material's own diffuse and specular maps.
    def texture(q,key):
        h=ptr(q+32)
        index,=[struct.unpack_from("<I",buf,h+12+8*j)[0]>>2
                for j in range(buf[h+4]) if struct.unpack_from("<I",buf,h+8+8*j)[0]==key]
        if index>=buf[h+1]:raise ValueError("bad texture index")
        return ptr(q+16)+8*index
    for i in accents:
        dst=shader(base+i)
        if family(dst) in (0x412da645,0x476ac73a):continue
        if family(dst)!=0x5a693bbe:raise ValueError("unexpected accent shader")
        src=next(shader(j) for j in range(base,base+material_count) if family(shader(j))==0x412da645)
        maps={k:ptr(texture(dst,k)) for k in (0xc8e8c282,0xc6f46e79)}
        old=ptr(src+8)
        block=ptr(dst+8)
        info=ptr(src+32)
        params=ptr(dst+32)
        if (ptr(src+16)-old,buf[info],buf[info+1],buf[info+4])!=(248,1,7,50) or (
                ptr(dst+16)-block<248 or buf[params+4]<50 or not old<=ptr(old)<old+248):
            raise ValueError("incompatible accent template")
        buf[block:block+304]=buf[old:old+304]
        buf[params:params+408]=buf[info:info+408]
        buf[dst:dst+64]=buf[src:src+64]
        link(dst+8,block)
        link(dst+16,block+248)
        link(dst+32,params)
        link(block,block+ptr(old)-old)
        for k,value in maps.items():link(texture(dst,k),value)
    for i in paint_indices:
        if not 0<=i<material_count:raise ValueError("bad paint slot")
        dst=shader(base+i)
        current=family(dst)
        if current not in (*paint,0x412da645):raise ValueError("expected opaque vehicle material")
        color=ptr(ptr(dst+16)+diffuse(dst))
        old=ptr(source+8)
        info=ptr(source+32)
        span=ptr(source+16)-old
        if span!=360 or buf[info:info+2]!=bytes((1,23)):
            raise ValueError("unexpected two-layer vehicle layout")
        if current==family(source):
            block=ptr(dst+8)
            if ptr(dst+16)-block!=span:raise ValueError("unexpected paint allocation")
            buf[block:block+span+184]=buf[old:old+span+184]
            params=ptr(dst+32)
        else:
            block=copy(old,span+184)
            params=copy(info,8+8*buf[info+4])
        buf[dst:dst+64]=buf[source:source+64]
        link(dst+8,block)
        link(dst+16,block+span)
        link(dst+32,params)
        link(block,block+ptr(old)-old)
        link(block+span+diffuse(source),color)
    return bytes(buf)

def paint_attributes(section, graphics, material_count, paint_indices):
    def ptr(offset):
        v=struct.unpack_from("<Q",section,offset)[0]-0x50000000
        if not 0<=v<len(section):raise ValueError("invalid paint geometry pointer")
        return v
    draw=ptr(24)
    base=struct.unpack_from("<H",section,ptr(draw+16)+24)[0]-material_count
    out=bytearray(graphics)
    for lod in range(4):
        field=draw+80+8*lod
        if not struct.unpack_from("<Q",section,field)[0]:continue
        model=ptr(ptr(ptr(field)))
        n=struct.unpack_from("<H",section,model+16)[0]
        slots=struct.unpack_from(f"<{n}H",section,ptr(model+32))
        if not all(base+i in slots for i in paint_indices):
            raise ValueError("missing paint geometry in compiled LOD")
        for i,slot in enumerate(slots):
            if slot-base not in paint_indices:continue
            vb=ptr(ptr(ptr(model+8)+8*i)+8)
            start=struct.unpack_from("<Q",section,vb+24)[0]-0x60000000
            count=struct.unpack_from("<Q",section,ptr(vb+64)+312)[0]>>10
            limit=start+4*struct.unpack_from("<I",section,vb+8)[0]
            if not 0<=start<limit<=len(out):raise ValueError("bad paint vertex buffer")
            part=paint_indices[slot-base] if isinstance(paint_indices,dict) else 36
            # Keep native material lookup
            # independent of the arbitrary first vertex of the source LOD.
            for channel,value in ((1,bytes((237,0,0,part))),(12,b"\x40\x80\xff\x3f")):
                word=struct.unpack_from("<I",out,start+4*channel)[0]
                at=start+2*(word>>8)
                if word&255!=0x26 or at<start+128 or at+count*4>limit:
                    raise ValueError("invalid paint colour stream")
                out[at:at+count*4]=value*count
    return bytes(out)

def paint_info(data):
    from late_vehicle_package import directory,system
    out=bytearray(data)
    t=directory(data[16:])
    if t[7][:2]!=(0x3d9aef8b,3072):raise ValueError("unexpected part colour table")
    at=16+system(t[7][2])+12*36
    if struct.unpack_from("<I",out,at)[0]!=0x2a13d29a:raise ValueError("unexpected part")
    struct.pack_into("<I",out,at,0x6fe585fc)
    return bytes(out)
