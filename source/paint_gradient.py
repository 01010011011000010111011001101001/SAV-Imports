"""Vehicle-space paint gradient sampling and portable glTF texture generation."""
from collections.abc import Mapping
from io import BytesIO
from math import isfinite
import re
import numpy as np

MATERIAL_KEY = "savPaintGradient"
PREVIEW_MAPS_KEY = "savPaintPreviewSuppression"
PREVIEW_STOPS_KEY = "savPaintPreviewStops"
DOCUMENT_KEY = "savPaintGradients"
MAX_STOPS = 8
NATIVE_UNSUPPORTED = (
    "Gradient paint is saved in the fitted GLB. This paint layout cannot be built for GTA: "
    "the GTA material exporter cannot preserve the gradient UV and the original material maps together. "
    "Switch to Solid in Paint before building native props."
)

def normalize(stops):
    if stops is None:
        return None
    if not isinstance(stops, (tuple, list)) or not 2 <= len(stops) <= MAX_STOPS:
        raise ValueError("A paint gradient needs 2 to 8 colour stops.")
    result = []
    previous = -1.0
    for stop in stops:
        if not isinstance(stop, Mapping):
            raise ValueError("Invalid gradient stop.")
        value, rgb = stop.get("position"), stop.get("colour")
        if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 1 or value <= previous:
            raise ValueError("Gradient positions must be unique and increasing from 0 to 100%.")
        if not isinstance(rgb, str) or not re.fullmatch("#?[0-9A-Fa-f]{6}", rgb):
            raise ValueError("Invalid gradient colour.")
        previous = float(value)
        result.append({"position":previous, "colour":"#"+rgb.lstrip("#").lower()})
    return result

def linear_stops(stops):
    stops = normalize(stops)
    values = np.asarray([[int(x["colour"][j:j+2],16)/255 for j in (1,3,5)] for x in stops])
    rgb = np.where(values <= .04045, values/12.92, ((values+.055)/1.055)**2.4)
    return np.ascontiguousarray(np.c_[rgb,[x["position"] for x in stops]], dtype=np.float32)

def fitted_axis(fit, *, preview=False):
    """Return (front-z, rear-z) from the oriented fit, before turntable rotation."""
    lo,hi = (float(fit.source_bounds[k][2]) for k in range(2))
    wheels = getattr(fit,"source_wheels",None)
    front = -1
    delta = None
    if wheels is not None:
        w = np.asarray(wheels, dtype=float)
        if w.shape == (4,3) and np.isfinite(w).all():
            delta = float(w[:2,2].mean()-w[2:,2].mean())
    if delta is None or abs(delta) <= 1e-6:
        # The fit tool already confirms the steering position. A decisive
        # steering-to-centre offset guides models without four separate wheels.
        a = getattr(fit, "source_anchor", None)
        if a is not None and getattr(fit, "source_confirmed", False):
            dz = float(a[2])-(lo+hi)*.5
            if isfinite(dz) and abs(dz) > .025*abs(hi-lo):
                delta=dz
    if delta is not None and delta > 1e-6:
        front = 1
    scale = float(fit.scale.value())
    offset = float(fit.get_values(fit.offset)[2])
    l,r = lo*scale+offset,hi*scale+offset
    if preview:
        c, factor = float(fit.center[2]), float(fit.factor)
        l,r = (l-c)*factor,(r-c)*factor
    if not isfinite(l) or not isfinite(r) or r-l <= 1e-6:
        raise ValueError("Gradient paint requires a nonzero vehicle length.")
    return (r,l) if front>0 else (l,r)

def texture(stops, width=4096):
    """Generate an embedded sRGB ramp with clamp-to-edge and pixel-centre UVs."""
    from PIL import Image
    keys = linear_stops(stops)
    t = np.linspace(0.,1.,width)
    lin = np.stack([np.interp(t,keys[:,3],keys[:,i]) for i in range(3)],axis=-1)
    srgb=np.where(lin <= .0031308,12.92*lin,1.055*np.maximum(lin,0)**(1/2.4)-.055)
    data=np.rint(np.clip(srgb,0,1)*255).astype(np.uint8)
    out=BytesIO()
    Image.fromarray(data.reshape(1,width,3),"RGB").save(out,"PNG")
    return out.getvalue()

def uv(positions,axis,width=4096):
    t = np.clip((positions[:,2]-axis[0])/(axis[1]-axis[0]),0,1)
    return np.c_[ (.5+(width-1)*t)/width,np.full(len(t),.5)].astype("<f4")

def preview_suppression(material):
    extras=material.get("extras")
    value=extras.get(PREVIEW_MAPS_KEY) if isinstance(extras,Mapping) else None
    if isinstance(value,(list,tuple)) and len(value)==2 and all(type(x) is bool for x in value):
        return tuple(value)
    return False,False

def preview_stops(material):
    extras=material.get("extras")
    # Only a new showcase draft gets shader stops. A parked or reimported
    # export samples its baked texture even when it has saved stop metadata.
    return extras.get(PREVIEW_STOPS_KEY) if isinstance(extras,Mapping) else None

def _gradient_slots(doc):
    result={}
    for i,mat in enumerate(doc.get("materials",())):
        ex=mat.get("extras")
        if isinstance(ex,Mapping) and ex.get(MATERIAL_KEY):
            result[i]=mat
    return result

def native_diffuse_gradient_material(mat):
    """Scalar clearcoat is supported by the existing automotive compiler.
    Texture-bearing or other extensions cannot safely change UV0.
    """
    p=mat.get("pbrMetallicRoughness",{})
    ext=mat.get("extensions",{})
    if set(ext)-{"KHR_materials_clearcoat","KHR_materials_specular"}:return False
    if set(ext.get("KHR_materials_clearcoat",{}))-{"clearcoatFactor","clearcoatRoughnessFactor"}:return False
    if set(ext.get("KHR_materials_specular",{}))-{"specularFactor","specularColorFactor"}:return False
    return mat.get("alphaMode","OPAQUE")=="OPAQUE" and not any(mat.get("emissiveFactor",())) and not any(k.endswith("Texture") and k!="baseColorTexture" for d in (mat,p) for k in d)

def native_gradient_safe(doc):
    """Measured compatibility profile: native diffuse samples UV0.
    Do not drop unrelated samplers or overwrite any source UV to force a match.
    """
    ex=doc.get("extras")
    axis=ex.get(DOCUMENT_KEY) if isinstance(ex,Mapping) else None
    mats=_gradient_slots(doc)
    if not isinstance(axis,Mapping) or axis.get("axis")!="vehicle_front_to_rear" or not mats:return False
    try:
        lo,hi=float(axis["front_z"]),float(axis["rear_z"])
        if not isfinite(lo) or not isfinite(hi) or abs(hi-lo)<1e-6:return False
    except (ValueError,TypeError,KeyError):return False
    for mat in mats.values():
        p=mat.get("pbrMetallicRoughness",{})
        ref=p.get("baseColorTexture")
        if not isinstance(ref,Mapping) or set(ref)!={"index","texCoord"} or ref["texCoord"]!=0:return False
        if not native_diffuse_gradient_material(mat):return False
        if any(k.endswith("Texture") and k!="baseColorTexture" for d in (mat,p) for k in d):return False
        if list(p.get("baseColorFactor",()))!=[1,1,1,1] or any(mat.get("emissiveFactor",())):return False
    used=set()
    for mesh in doc.get("meshes",()):
        for prim in mesh.get("primitives",()):
            i=prim.get("material")
            if i not in mats:continue
            a=prim.get("attributes",{})
            if "TEXCOORD_0" not in a or any(k.startswith("COLOR_") for k in a):return False
            used.add(i)
    return used==mats.keys()

def guard_native(doc,paint=None,*,allow_fitted=False):
    extras=doc.get("extras",{})
    gradient_doc=isinstance(extras,Mapping) and bool(extras.get(DOCUMENT_KEY))
    gradient_mat=bool(_gradient_slots(doc))
    gradient_record=isinstance(paint,Mapping) and any(isinstance(layer,Mapping) and layer.get("gradient") and layer.get("materials")
                     for layer in (paint,paint.get("secondary"),paint.get("interior")))
    if gradient_doc or gradient_mat or gradient_record:
        if allow_fitted and native_gradient_safe(doc):return
        raise ValueError(NATIVE_UNSUPPORTED)


def prepare_native_textures(appearance, output):
    """Native-only square gradient atlases avoid the thin-ramp rendering artefact.

    The fitted GLB, its geometry, UV0, original textures, and paint stops are
    unchanged. Repeat the same one-dimensional ramp across 1024 rows; both
    legacy fitted ramps and newly exported ramps take this same native path.
    """
    import hashlib
    from PIL import Image
    changed = set()
    for mat in appearance.get("materials", ()):
        stops = mat.get("extras", {}).get(MATERIAL_KEY)
        if not stops:
            continue
        image_idx = appearance["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]
        if image_idx in changed:
            continue
        with Image.open(BytesIO(texture(stops, 1024))) as ramp:
            square = ramp.convert("RGB").resize((1024, 1024), Image.Resampling.NEAREST)
        buf = BytesIO()
        square.save(buf, format="PNG")
        data = buf.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        path = output / "images" / (digest + ".png")
        path.write_bytes(data)
        appearance["images"][image_idx] = {"path": path.relative_to(output).as_posix(), "sha256": digest}
        changed.add(image_idx)
    return appearance
