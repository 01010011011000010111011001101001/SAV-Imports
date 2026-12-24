"""Checked ownership and section-relative addresses for stored RSC8 resources."""
from dataclasses import dataclass
import struct


@dataclass(frozen=True)
class Allocation:
    section: object
    start: int
    size: int
    name: str
    alignment: int


@dataclass(frozen=True)
class Address:
    owner: Allocation
    displacement: int = 0

    def __add__(self, delta):
        if not isinstance(delta, int):
            return NotImplemented
        return Address(self.owner, self.displacement + delta)

    def __sub__(self, delta):
        return self + (-delta)

    def offset(self, size):
        if size < 0 or self.displacement < 0 or self.displacement + size > self.owner.size:
            raise ValueError(f"{self.owner.name}: field exceeds its allocation")
        return self.owner.start + self.displacement

    def element(self, index, stride):
        if index < 0 or stride <= 0:
            raise ValueError("invalid array element")
        start = (self + index * stride).offset(stride)
        owner = Allocation(self.owner.section, start, stride,
                           f"{self.owner.name}[{index}]", 1)
        return Address(owner)


# These are lower bounds on space consumed, not complete native type sizes.
# The trailing member at each offset was observed in native initialization.
MINIMUM_EXTENTS = {"fragment drawable": 0x110, "shader group": 0x38,
                   "composite collision": 0xa8}


class Section:
    def __init__(self, tag):
        if tag not in (0x50000000, 0x60000000):
            raise ValueError("unknown resource section")
        self.tag = tag
        self.data = bytearray()
        self.allocations = []
        self.pointers = {}

    def allocate(self, size, name, alignment=16):
        if size < max(1, MINIMUM_EXTENTS.get(name, 0)):
            raise ValueError(f"{name}: allocation below minimum extent")
        if alignment <= 0 or alignment & (alignment - 1):
            raise ValueError("invalid alignment")
        start = (len(self.data) + alignment - 1) & -alignment
        if start + size > 1 << 28:
            raise ValueError(f"{name}: resource section limit exceeded")
        self.data.extend(bytes(start + size - len(self.data)))
        owner = Allocation(self, start, size, name, alignment)
        self.allocations.append(owner)
        return Address(owner)

    def write(self, at, payload):
        if at.owner.section is not self:
            raise ValueError("field belongs to another resource section")
        start = at.offset(len(payload))
        self.data[start:start+len(payload)] = payload

    def put(self, at, fmt, *values):
        self.write(at, struct.pack("<" + fmt, *values))

    def pointer(self, at, target):
        encoded = target.owner.section.tag + target.offset(1)
        self.put(at, "Q", encoded)
        self.pointers[at.offset(8)] = (target, encoded)

    def finish(self):
        for at, (target, expected) in self.pointers.items():
            if target.offset(1) >= len(target.owner.section.data) or struct.unpack_from("<Q",self.data,at)[0] != expected:
                raise ValueError(f"invalid relocation at {at:#x}")
        self.data.extend(bytes(-len(self.data) % 16))
        return self.data
