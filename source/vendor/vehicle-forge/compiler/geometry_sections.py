"""Place native geometry objects in the caller's checked resource sections."""


import struct


def encode_material_bindings(indices):
    values = [0 if index is None else index for index in indices]
    if any(not isinstance(index, int) or not 0 <= index <= 65535 for index in values):
        raise ValueError("material index exceeds model field")
    return struct.pack(f"<{len(values)}H", *values)


def place_buffer(system, graphics, payload, kind, descriptor_size=32):
    flags = {8:4992, 9:5633}
    if kind not in flags or not payload or len(payload) % 4:
        raise ValueError("expected a word-aligned meshlet or vertex buffer")
    data = graphics.allocate(len(payload), "meshlet data" if kind == 8 else "vertex data")
    graphics.write(data, payload)
    descriptor = system.allocate(descriptor_size, "graphics buffer descriptor")
    system.put(descriptor, "QIHHII", 0,len(payload)//4,4,kind,flags[kind],0)
    system.pointer(descriptor+24, data)
    return descriptor


def place_model(system, primitives, header_size=0):
    count = len(primitives)
    if not 0 < count <= 65535:
        raise ValueError("invalid number of model primitives")
    geometries = system.allocate(8*count,"geometry pointers")
    materials = system.allocate(2*count,"material indices")
    system.write(materials, encode_material_bindings(record["material"] for record in primitives))
    for i, record in enumerate(primitives):
        holder = system.allocate(16 if header_size else 8,"index buffer holder")
        system.pointer(holder,record["indexDescriptor"])
        geom = system.allocate(0x48,"geometry")
        system.pointer(geom+8,record["vertexDescriptor"])
        system.pointer(geom+0x40,holder)
        system.pointer(geometries.element(i,8),geom)
        record["geometryRecord"]=geom
        if header_size:
            head,triangles,entries=record["meshletCounts"]
            system.put(holder+8,"HHI",head&65535,triangles,entries<<8)
    model = system.allocate(header_size+0x30,"model")
    fields = model+header_size
    system.pointer(fields,geometries)
    system.put(fields+8,"HH",count,count)
    system.pointer(fields+0x18,materials)
    return model
