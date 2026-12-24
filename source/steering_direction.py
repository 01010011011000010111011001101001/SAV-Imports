"""Physical signed steering rotation in the fitted vehicle frame."""
import numpy as np

def direction(axis,reverse=False):
    """Positive front steer rotates towards GTA -X; the steering rim top must follow.

    An axle pointing toward the driver (-Y) needs positive rotation.  The
    opposite representation of the same plane needs negative rotation.
    Nearly sideways axes cannot prove the driver-facing sign; retain legacy
    fallback sign and offer explicit correction instead.
    """
    a=np.asarray(axis,float)
    if a.shape!=(3,) or not np.isfinite(a).all() or np.linalg.norm(a)<1e-9:raise ValueError("Invalid steering rotation axis.")
    a=a/np.linalg.norm(a)
    inferred=abs(float(a[1]))>=.35
    sign=(-1 if a[1]>0 else 1) if inferred else -1
    return -sign if reverse else sign,inferred
