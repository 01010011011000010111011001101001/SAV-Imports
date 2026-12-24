"""Private 1.0.2.1 handlinginfo dependency. No stock payload in exported projects."""
import hashlib
import struct
import zlib
from late_vehicle_package import hash32

DIGEST="b557fd1a32d332aa91acda45444fd41a4e16cbb54eba9a70c1bfd16eebdd0daa"

def clone(archive, model):
    with archive.open("rb") as stream:
        stream.seek(190263312)
        data=bytearray(zlib.decompress(stream.read(2415)))
    if hashlib.sha256(data).hexdigest()!=DIGEST:
        raise ValueError("Unsupported local Phoenix handlinginfo resource")
    key=hash32(model)
    if not key or key==hash32("phoenix"):
        raise ValueError("Reserved handling ID")
    # Two 528-byte groups, 16 controls and sixteen 32-byte slots per group.
    # Single occupied slot. Preserve the linked 0x103 map and all value bytes.
    start=14976
    entry=data[start+544:start+576]
    if struct.unpack_from("<I",entry)[0]!=hash32("phoenix"):
        raise ValueError("Unexpected donor handling ID")
    data[start:start+1056]=(bytes([128])*16+bytes(512))*2
    group=start+528*((key>>7)&1)
    data[group]=key&127
    struct.pack_into("<I",entry,0,key)
    data[group+16:group+48]=entry
    return struct.pack("<4s4BII",b"RSC8",3,31,0,0,len(data),3)+data



def inspect_private(resource, model):
    """Prove an identity-only clone still has every donor link and secondary byte."""
    key=hash32(model)
    if not key or key==hash32("phoenix"):
        raise ValueError("Reserved handling ID")
    data=bytearray(resource[16:])
    if len(data)!=17840 or resource[:16]!=struct.pack("<4s4BII",b"RSC8",3,31,0,0,len(data),3):
        raise ValueError("Invalid handling resource envelope")
    kind,length,ref=struct.unpack_from("<IIQ",data,16224)
    if (kind,length,ref)!=(0x101,1056,0x50000000+14976):
        raise ValueError("Unexpected handling map descriptor")
    start=ref-0x50000000
    group=start+528*((key>>7)&1)
    if data[group]!=key&127 or struct.unpack_from("<I",data,group+16)[0]!=key:
        raise ValueError("Incorrect handling map bucket, control or key")
    entry=data[group+16:group+48]
    data[group]=128
    data[group+16:group+48]=bytes(32)
    if data[start:start+1056]!=(bytes([128])*16+bytes(512))*2:
        raise ValueError("Unexpected additional handling entry")
    donor=hash32("phoenix")
    data[start+528]=donor&127
    struct.pack_into("<I",entry,0,donor)
    data[start+544:start+576]=entry
    if hashlib.sha256(data).hexdigest()!=DIGEST:
        raise ValueError("Handling clone differs from the verified linked donor data")
    return key


def binding(body, model_id):
    from late_vehicle_package import directory, address, model, u
    blocks=directory(body)
    at,_=model(body,blocks,model_id)
    _,deps=address(u("Q",body,at+72),blocks,12)
    return at+172,deps+8


def validate_presets(body,model_id):
    import mmh3
    from late_vehicle_package import directory,system,u
    tables=directory(body)
    ident=mmh3.hash64(model_id.encode(),signed=False)[0]
    def rows(kind,size):
        for schema,length,pointer in tables:
            if schema!=kind:continue
            if length%size:raise ValueError("Invalid preset pool")
            start=system(pointer)
            yield from range(start,start+length,size)
    groups=[u("I",body,i+8) for i in rows(0x78814510,208) if u("Q",body,i+24)==ident]
    if len(groups)!=1:raise ValueError("Missing or ambiguous private preset family")
    expected=hash32(model_id)
    for kind,size,parent,field in ((0x51019114,144,16,20),(0xfc1c7000,240,12,16)):
        found=[i for i in rows(kind,size) if u("I",body,i+parent)==groups[0]]
        if not found or any(u("I",body,i+field)!=expected for i in found):
            raise ValueError("Private handling preset mismatch: "+model_id)


def validate_binding(body, model_id, private):
    from late_vehicle_package import u
    field,resource=binding(body,model_id)
    if private:
        expected=(hash32(model_id),hash32(model_id+"_handlinginfo"))
    else:
        expected=(hash32("phoenix"),hash32("phoenix/handlinginfo"))
    if (u("I",body,field),u("I",body,resource))!=expected:
        raise ValueError("Handling definition and streaming dependency disagree for "+model_id)
    return field,resource
