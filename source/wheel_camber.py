"""Visual wheel camber around measured wheel hubs; no donor physics changes."""
import math
import numpy as np
MAX_CAMBER=20.0
def degrees_for_fit(fit):
    front=float(getattr(fit,"front_camber",None).value()) if hasattr(fit,"front_camber") else 0.
    rear=float(getattr(fit,"rear_camber",None).value()) if hasattr(fit,"rear_camber") else 0.
    if not all(math.isfinite(x) and abs(x)<=MAX_CAMBER for x in (front,rear)):raise ValueError("Wheel camber outside ±20 degrees.")
    return [front,rear]
def angle(fit,corner):
    values=degrees_for_fit(fit)
    return values[corner//2]*(-1 if corner%2==0 else 1)
def matrix(fit,corner):
    a=math.radians(angle(fit,corner));c,s=math.cos(a),math.sin(a)
    return np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])
def tilt(fit,corner,points,normals,hub):
    """Apply one rigid tilt after diameter/width but before translating the hub."""
    r=matrix(fit,corner)
    if angle(fit,corner)==0:return points,normals
    return (points-hub)@r.T+hub,normals@r.T
def spin_axis(fit,corner):
    """Fitted glTF axle direction, mapped to native GTA axes by package builder."""
    return matrix(fit,corner)[:,0]

def validate_binding(fit_record):
    """Verify optional camber metadata is internally consistent; old fits return None."""
    keys=("wheel_camber_degrees","wheel_spin_axes","wheel_spin_radii")
    if not any(k in fit_record for k in keys):return None
    values=fit_record.get(keys[0]);axes=np.asarray(fit_record.get(keys[1]),float);radii=np.asarray(fit_record.get(keys[2]),float)
    if not isinstance(values,dict) or set(values)!={"front","rear"} or any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>MAX_CAMBER for v in values.values()):raise ValueError("Invalid front/rear camber.")
    if axes.shape!=(4,3) or radii.shape!=(4,) or not np.isfinite(axes).all() or not np.isfinite(radii).all() or np.any(radii<.1) or np.any(radii>2.5):raise ValueError("Invalid cambered wheel axes/radii.")
    expected=[]
    for c in range(4):
        a=math.radians(values["front" if c<2 else "rear"]*(-1 if c%2==0 else 1))
        expected.append([math.cos(a),math.sin(a),0.])
    if not np.allclose(axes,expected,rtol=0,atol=1e-6):raise ValueError("Tilted axle metadata disagrees with the recorded camber.")
    return axes,radii
