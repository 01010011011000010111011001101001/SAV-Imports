"""Curved sidewall lettering projected exclusively onto verified rubber faces."""
import numpy as np
from PySide6.QtGui import QImage,QPainter,QFont,QFontMetrics,QColor
from PySide6.QtCore import Qt
def raster(text,family):
    font=QFont(family);font.setPixelSize(36);font.setBold(True)
    fm=QFontMetrics(font);w=max(4,fm.horizontalAdvance(text)+6);h=fm.height()+4
    image=QImage(w,h,QImage.Format_Grayscale8);image.fill(0)
    p=QPainter(image);p.setFont(font);p.setPen(QColor("white"));p.drawText(3,2+fm.ascent(),text);p.end()
    a=np.frombuffer(image.bits(),dtype=np.uint8).reshape(h,image.bytesPerLine())[:,:w]
    y,x=np.where(a>100)
    if not len(x):return None
    return (a[y.min():y.max()+1,x.min():x.max()+1]>100).copy()
MAX_REPEAT=12

def repeat_count(value,default=1):
    """Keep older saved fits single-lettering when they have no repeat field."""
    return value if type(value) is int and 1<=value<=MAX_REPEAT else default

def _strip_cells(mask,max_columns):
    """Keep each stroke, but merge short horizontal runs into quads."""
    rows=[]
    for y,row in enumerate(mask):
        edges=np.flatnonzero(np.diff(np.r_[False,row,False]))
        for start,stop in edges.reshape(-1,2):
            for lo in range(int(start),int(stop),max_columns):
                hi=min(lo+max_columns,int(stop))
                rows.append(((lo,y),(hi,y),(hi,y+1),(lo,y+1)))
    if not rows:return None,None
    grid,inv=np.unique(np.asarray(rows).reshape(-1,2),axis=0,return_inverse=True)
    return grid,inv.reshape(-1,4)

def _outward_depth(triangles,q,side):
    """Interpolate actual rubber depths at the lettering grid points."""
    p=triangles[:,:,1:];a,b,c=p.transpose(1,0,2);ab=b-a;ac=c-a
    det=ab[:,0]*ac[:,1]-ab[:,1]*ac[:,0];ok=np.abs(det)>1e-12
    den=np.where(ok,det,1)
    xs=np.full(len(q),np.nan)
    for k in range(0,len(q),192):
        delta=q[k:k+192,None,:]-a[None,:,:]
        u=(delta[:,:,0]*ac[:,1]-delta[:,:,1]*ac[:,0])/den
        v=(ab[:,0]*delta[:,:,1]-ab[:,1]*delta[:,:,0])/den
        hit=ok[None,:]&(u>=-1e-6)&(v>=-1e-6)&(u+v<=1.000001)
        x=(triangles[:,0,0]+u*(triangles[:,1,0]-triangles[:,0,0])+v*(triangles[:,2,0]-triangles[:,0,0]))*side
        depth=np.max(np.where(hit,x,-np.inf),axis=1)
        xs[k:k+len(depth)]=np.where(np.isfinite(depth),side*(depth+.0007),np.nan)
    return xs

def project_ring(triangles,hub,mask,size,attempt=0,*,repeat=1):
    """Project one full phrase or evenly spaced identical copies.
    
    A long phrase is scaled uniformly to the available angle instead of being
    squeezed or clipped. Every stroke must land on verified outward rubber;
    try smaller/more centred placements before giving up on an incomplete tyre.
    """
    if len(triangles)<24 or mask is None or not np.any(mask):return None
    side=float(np.sign(hub[0]))
    if not side:return None
    count=repeat_count(repeat);h,w=mask.shape
    radial=np.linalg.norm(triangles[:,:,1:]-hub[1:],axis=2)
    inner,outer=np.quantile(radial,[.12,.88]);band=outer-inner
    if band<.009:return None
    pitch=2*np.pi/count
    gap=max(pitch*.13,min(np.radians(8.),pitch*.22))
    max_arc=min(np.pi*1.65,pitch-gap)
    requested=band*np.clip(size/100,.15,.95)
    for mid,shrink in ((.50,1.),(.58,.90),(.42,.90),(.50,.74),(.62,.64),(.38,.64),(.50,.52))[attempt:]:
        r=inner+band*mid
        charheight=min(requested*shrink,max_arc*r*h/w)
        arc=charheight*w/(h*r)
        # Subdivide long horizontal strokes where curvature would otherwise
        # let a wide, straight quad sink back through the round tyre.
        max_columns=max(1,int(np.radians(1.6)*w/max(arc,1e-9)))
        grid,cells=_strip_cells(mask,max_columns)
        theta=(grid[:,0]/w-.5)*arc
        rr=r+(.5-grid[:,1]/h)*charheight
        angles=theta[None,:]+np.arange(count)[:,None]*pitch
        q=np.stack((hub[1]+rr[None,:]*np.cos(angles),hub[2]-side*rr[None,:]*np.sin(angles)),axis=-1).reshape(-1,2)
        xs=_outward_depth(triangles,q,side)
        # Never leave partly clipped words/repetitions or paint unsupported
        # sidewall areas. All paths use the same all-or-nothing mesh.
        if not np.isfinite(xs).all():continue
        verts=np.c_[xs,q].astype("f")
        per_copy=cells[:,[0,2,1,0,3,2]].ravel()
        indices=(per_copy[None,:]+np.arange(count)[:,None]*len(grid)).ravel().astype("I")
        norms=np.zeros_like(verts);norms[:,0]=side
        return verts,norms,indices,1.0
    return None
