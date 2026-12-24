"""Bake glTF factors once before native compression. Pillow is needed only for images."""
from io import BytesIO


def bake(data, factors, *, linear_rg=False):
    from PIL import Image
    from native_materials import srgb
    with Image.open(BytesIO(data)) as source:
        r,g,b,a = source.convert("RGBA").split()
    if linear_rg:
        # glTF metallic=B, roughness=G. The reference encoder accepts RG.
        channels = (b.point(lambda x: round(x*factors[0])),
                    g.point(lambda x: round(x*factors[1])),
                    Image.new("L",r.size,0), Image.new("L",r.size,255))
    else:
        def linear(x):
            return x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4
        channels = [ch.point([srgb(linear(v/255)*f) for v in range(256)])
                    for ch,f in zip((r,g,b),factors)]
        channels.append(a.point(lambda x: round(x*factors[3])))
    output=BytesIO()
    Image.merge("RGBA",channels).save(output,format="PNG")
    return output.getvalue()
