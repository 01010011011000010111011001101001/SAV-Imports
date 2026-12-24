"""Serialize the rigid translation-only skeleton of an original vehicle fixture."""
import math
import struct


def bone_name_hash(name):
    value = 0
    for byte in name.lower():
        value = (value + byte) & 0xffffffff
        value = (value + (value << 10)) & 0xffffffff
        value ^= value >> 6
    value = (value + (value << 3)) & 0xffffffff
    value ^= value >> 11
    return (value + (value << 15)) & 0xffffffff


def joint_tag(name):
    value = 0
    for byte in name.upper().encode("ascii"):
        value = (value << 4) + byte
        high = value & 0xf0000000
        value = (value ^ (high >> 24)) & ~high
    return value % 0xfe8f + 0x170


def encode_inverse_bind(columns):
    """Four native XYZ columns; the fourth lane of each is numerical zero."""
    if len(columns)!=4 or any(len(c)!=3 for c in columns):
        raise ValueError("expected four affine columns")
    if not all(math.isfinite(v) for c in columns for v in c):
        raise ValueError("nonfinite inverse bind")
    return b"".join(struct.pack("<4f",*column,0.0) for column in columns)


def place_skeleton(system, nodes, skin, inverse_binds, header=None):
    joints = skin["joints"]
    if not joints or len(joints) > 65535 or len(joints)!=len(inverse_binds):
        raise ValueError("invalid joint count")
    lookup = {node:i for i,node in enumerate(joints)}
    if len(lookup)!=len(joints) or any(type(n)!=int or not 0<=n<len(nodes) for n in joints):
        raise ValueError("invalid joint index")
    if joints[0]!=skin.get("skeleton"):
        raise ValueError("expected root-first rigid vehicle skin")
    parents = [65535]*len(joints)
    siblings = [65535]*len(joints)
    for i, index in enumerate(joints):
        children = [lookup[c] for c in nodes[index].get("children",[]) if c in lookup]
        for j,child in enumerate(children):
            if child<=i or parents[child]!=65535:
                raise ValueError("expected unique, parent-first joints")
            parents[child] = i
            if j+1<len(children):
                siblings[child] = children[j+1]
    if 65535 in parents[1:]:
        raise ValueError("disconnected vehicle joint")
    if header is None:
        header = system.allocate(32, "skeleton fields")
    bones = system.allocate(80*len(joints), "bones")
    matrices = system.allocate(64*len(joints), "inverse binds")
    tree = system.allocate(2*len(joints), "parent indices")
    for delta,target in ((0,bones),(8,matrices),(24,tree)):
        system.pointer(header+delta,target)
    for i,(index,matrix) in enumerate(zip(joints,inverse_binds)):
        node = nodes[index]
        if "matrix" in node or node.get("rotation",[0,0,0,1])!=[0,0,0,1] or node.get("scale",[1,1,1])!=[1,1,1]:
            raise ValueError("only rigid translated joints supported")
        if tuple(matrix[:12])!=(1,0,0,0,0,1,0,0,0,0,1,0) or matrix[15]!=1:
            raise ValueError("unsupported inverse bind transform")
        name = node["name"].encode("ascii")
        if not name or len(name)>95 or bytes(1) in name:
            raise ValueError("invalid joint name")
        name_at = system.allocate(len(name)+1,"bone name")
        system.write(name_at,name)
        x,y,z = node.get("translation",[0,0,0])
        if not all(map(math.isfinite,(*matrix,x,y,z))):
            raise ValueError("nonfinite joint transform")
        at = bones.element(i,80)
        system.put(at,"4f",0,0,0,1)
        system.put(at+16,"3f",x,-z,y)
        system.put(at+0x1c,"I",bone_name_hash(name))
        system.put(at+32,"3f",1,1,1)
        system.pointer(at+48,name_at)
        system.put(at+68,"HHH",siblings[i],parents[i],i)
        system.put(at+74,"H",0 if i==0 else joint_tag(node["name"]))
        system.put(tree.element(i,2),"H",parents[i])
        columns = (matrix[0:3],matrix[4:7],matrix[8:11],(matrix[12],-matrix[14],matrix[13]))
        system.write(matrices.element(i,64),encode_inverse_bind(columns))
    return header
