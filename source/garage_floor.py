"""Detailed independent floor component for the SAV Imports workshop."""
from functools import lru_cache
from math import sin, cos, pi
import io
import numpy as np
from PIL import Image

# Shared dimensions; architecture and equipment use the same lower elevation.
FLOOR_DROP=.10

# sRGB fallback colour, roughness, metalness, emissive intensity.
FLOOR_MATS={
 "floor_slab":((.218,.233,.244),.76,0.0,0),
 "floor_joint":((.052,.058,.064),.79,0.0,0),
 "floor_deck":((.185,.201,.212),.43,.38,0),
 "floor_rim":((.147,.161,.174),.39,.75,0),
 "floor_lip":((.180,.194,.205),.35,.78,0),
 "floor_seal":((.035,.041,.047),.82,.03,0),
 "floor_led":((.91,.955,1.),.18,.03,3.0),
 "floor_led_recess":((.063,.076,.089),.40,.55,0),
 "floor_fastener":((.24,.257,.27),.37,.82,0),
 "floor_socket":((.038,.044,.05),.86,.2,0),
 "floor_drain":((.055,.066,.073),.78,.63,0),
 "floor_grate":((.14,.156,.166),.48,.78,0),
}

def _png(a):
    f=io.BytesIO();Image.fromarray(np.uint8(np.clip(a,0,255))).save(f,format="PNG");return f.getvalue()

def _noise(rng,n,scale):
    a=Image.fromarray(rng.normal(0,1,(scale,scale)).astype("f"))
    return np.asarray(a.resize((n,n),Image.Resampling.BICUBIC))

def _normal(height,strength):
    dy,dx=np.gradient(height.astype(np.float32))
    vec=np.stack([-dx*strength,dy*strength,np.ones_like(height)],-1)
    vec/=np.linalg.norm(vec,axis=2,keepdims=True)
    return (vec*.5+.5)*255.

@lru_cache(maxsize=3)
def floor_maps(kind):
    """glTF baseColor, normal, metallicRoughness PNG bytes.
    
    BaseColorFactor=[1,1,1,1]; roughnessFactor=metallicFactor=1.
    MetallicRoughness channels G=roughness, B=metalness.
    For a renderer without maps, use the FLOOR_MATS color and roughness.
    """
    if kind not in ("floor_slab","floor_deck","floor_rim"):return {}
    n=1536 if kind=="floor_slab" else 1024
    rng=np.random.default_rng({"floor_slab":97,"floor_deck":171,"floor_rim":826}[kind])
    yy,xx=np.mgrid[-1:1:complex(n),-1:1:complex(n)]
    coarse=_noise(rng,n,7);medium=_noise(rng,n,42);fine=_noise(rng,n,195)
    micro=rng.normal(0,1,(n,n))
    if kind=="floor_slab":
        # Trowelled charcoal aggregate with broad nonrepeating mottling, subtle
        # oil/damp patches and microscopic sand. Full-room UVs are continuous.
        cloud=coarse*.64+_noise(rng,n,15)*.33+medium*.12
        height=.30*fine+.11*micro+.22*medium
        base=57+cloud*9+medium*2.5+fine*1.6+micro*.7
        stains=np.zeros_like(base)
        for k in range(17):
            ox,oy=rng.uniform(-1,1,2);sx,sy=rng.uniform(.045,.19,2)
            angle=rng.uniform(0,pi);u=(xx-ox)*cos(angle)+(yy-oy)*sin(angle)
            v=-(xx-ox)*sin(angle)+(yy-oy)*cos(angle)
            shape=(u/sx)**2+(v/sy)**2
            stains+=np.exp(-shape*np.maximum(.5,1+.12*medium))*rng.uniform(.14,.48)
        stains=np.clip(stains,0,1)
        t=np.sqrt((xx+.17)**2+(yy-.11)**2)
        swirl=np.sin(t*240+cloud*1.4)*np.exp(-((t-.66)/.34)**2)
        base=np.clip(base+swirl*.8-stains*7.5,36,81)
        rough=np.clip(.77+cloud*.024+medium*.013-stains*.065,.60,.90)
        metal=np.zeros_like(base)
        rgb=np.stack([base*.93,base*.98,base*1.02],-1)
        normal=_normal(height,.14)
    elif kind=="floor_deck":
        # Blackened bead-blasted steel, soft concentric polishing marks.
        rr=np.sqrt(xx*xx+yy*yy);steps=np.sin(rr*320+medium*.85)
        grain=_noise(rng,n,120);stress=np.exp(-((rr-.73)/.25)**2)
        base=46+coarse*4.2+medium*1.8+grain*1.1+steps*.75*stress+micro*.65
        rough=np.clip(.43+coarse*.03+medium*.023+steps*.012,.28,.62)
        metal=np.full_like(base,.48)
        rgb=np.stack([base*.94,base*.99,base*1.04],-1)
        normal=_normal(.28*fine+.12*micro+steps*.018,.12)
    else:
        # Machined annular access-cover plates with linear/brushed grain.
        rr=np.sqrt(xx*xx+yy*yy);aa=np.arctan2(yy,xx)
        grain=np.sin(rr*590+.3*coarse)*.5+fine*.23
        panel=np.sin(aa*8+.7)*.6
        base=42+coarse*2.6+medium*1.3+grain*2+panel+micro*.65
        rough=np.clip(.37+medium*.035+grain*.015,.25,.54)
        metal=np.full_like(base,.76)
        rgb=np.stack([base*.96,base*1.01,base*1.06],-1)
        normal=_normal(.15*fine+.08*micro+.06*grain,.11)
    mr=np.stack([np.full_like(rough,255.),rough*255.,metal*255.],-1)
    return {"baseColor":_png(rgb),"normal":_png(normal),"metallicRoughness":_png(mr)}

def _disc(w,mat,cx,cz,y,r,n=192,uv_radius=None):
    uv_radius=uv_radius or r
    def pt(radius,a):return (cx+radius*cos(a),y,cz+radius*sin(a))
    def uv(p):return ((p[0]-cx)/(2*uv_radius)+.5,(p[2]-cz)/(2*uv_radius)+.5)
    c=(cx,y,cz)
    for i in range(n):
        a=2*pi*i/n;b=2*pi*(i+1)/n
        q=(c,c,pt(r,b),pt(r,a))
        w.quad(mat,*q,uv=[uv(p) for p in q])

def _ring_profile(w,mat,cx,cz,r0,r1,y0,y1,a0=0.,a1=2*pi,n=192,uv_radius=2.02):
    """Flat or sloping annulus with positive-Y upward-facing normals."""
    def pos(r,a,y):return (cx+r*cos(a),y,cz+r*sin(a))
    for i in range(n):
        a=a0+(a1-a0)*i/n;b=a0+(a1-a0)*(i+1)/n
        q=(pos(r0,a,y0),pos(r0,b,y0),pos(r1,b,y1),pos(r1,a,y1))
        uv=[((p[0]-cx)/(2*uv_radius)+.5,(p[2]-cz)/(2*uv_radius)+.5) for p in q]
        w.quad(mat,*q,uv=uv)

def _curb_segment_cap(w,mat,cx,cz,a,r0,r1,y0,y1,yr):
    def q(r,y):return (cx+r*cos(a),y,cz+r*sin(a))
    w.quad(mat,q(r0,yr),q(r0,y0),q(r1,y1),q(r1,yr))

def _flush_bolt(w,x,z,y,r=.009):
    # Surrounding countersink, hexagonal head and dark socket. <2mm proud.
    _ring_profile(w,"floor_socket",x,z,r*.84,r*1.19,y-.001,y+.0004,n=12,uv_radius=r*1.3)
    _ring_profile(w,"floor_fastener",x,z,r*.49,r*.87,y+.0005,y+.0014,n=6,uv_radius=r)
    _ring_profile(w,"floor_fastener",x,z,r*.87,r*.99,y+.0014,y-.0005,n=6,uv_radius=r)
    _disc(w,"floor_socket",x,z,y+.0006,r*.49,n=6)

def _floor_plane(w,cx,cz,floor,hx,hz):
    x0,x1=cx-hx-.18,cx+hx+.18;z0,z1=cz-hz-.18,cz+hz+.18
    w.box("floor_joint",(cx,floor-.047,cz),(2*hx+.36,.09,2*hz+.36))
    q=((x0,floor,z0),(x0,floor,z1),(x1,floor,z1),(x1,floor,z0))
    w.quad("floor_slab",*q,uv=[(0,0),(0,1),(1,1),(1,0)])
    # 6.5mm low contrast, sparse concrete bays, not black graph paper.
    for x in np.arange(cx-2.35,cx+2.36,1.56):
        w.box("floor_joint",(float(x),floor+.00035,cz),(.0065,.0007,2*hz-.02))
    for z in np.arange(cz-3.13,cz+3.14,2.08):
        w.box("floor_joint",(cx,floor+.00036,float(z)),(2*hx-.02,.0007,.0065))

def _round_outer_shoulder(w,cx,cz,r_in,r_out,high,low,segments=384,profile_steps=18):
    """Continuous machined shoulder with a wide, rounded sloped profile.

    Analytic vertex normals across both curve axes eliminate faceted bands.
    The previous textured rim material and planar mapping are preserved.
    """
    width=r_out-r_in;rise=high-low
    def point(t,a):
        r=r_in+width*t
        y=high-rise*(3*t*t-2*t*t*t)
        return (cx+r*cos(a),y,cz+r*sin(a))
    def norm(t,a):
        slope=-rise*6*t*(1-t)/width
        n=np.array([-slope*cos(a),1.,-slope*sin(a)],dtype=float)
        return (n/np.linalg.norm(n)).tolist()
    for k in range(profile_steps):
        t0=k/profile_steps;t1=(k+1)/profile_steps
        for j in range(segments):
            a0=j*2*pi/segments;a1=(j+1)*2*pi/segments
            params=((t0,a0),(t0,a1),(t1,a1),(t1,a0))
            q=[point(t,a) for t,a in params]
            uv=[((v[0]-cx)/(2*r_out)+.5,(v[2]-cz)/(2*r_out)+.5) for v in q]
            w.quad("floor_rim",*q,uv=uv)
            # Workshop.quad supplies face normals; replace only this quad's
            # normals with the continuous analytic turntable shoulder normals.
            normals=w.batches[(w.group,"floor_rim")][1]
            normals[-4:]=[norm(t,a) for t,a in params]

def _turntable(w,cx,cz,floor,top,r=2.02):
    # The original rotating deck and tyre contact reference remain exactly
    # top-.002 and radius 1.754. The surrounding slab is 100mm lower.
    # Return to the wide round sloped perimeter while retaining that depth:
    # a 240mm-wide smooth curved shoulder descends to the garage floor.
    r_out=r+.229
    _ring_profile(w,"floor_seal",cx,cz,r_out-.001,r_out+.018,floor+.0014,floor+.001,n=384)
    _round_outer_shoulder(w,cx,cz,r-.011,r_out,top+.010,floor+.0016)
    _ring_profile(w,"floor_seal",cx,cz,r-.165,r-.016,top-.007,top-.007,n=384)

    # Sixteen removable, thick, individually beveled steel cover plates.
    # A 4mm joint opens down to the dark substrate, not another coplanar line.
    for j in range(16):
        halfgap=.0020/r
        a0=j*2*pi/16+halfgap;a1=(j+1)*2*pi/16-halfgap
        # Same segmented access-cover top, before the rounded shoulder.
        _ring_profile(w,"floor_rim",cx,cz,r-.154,r-.011,top+.010,top+.010,a0,a1,32)
        _ring_profile(w,"floor_lip",cx,cz,r-.165,r-.154,top+.002,top+.010,a0,a1,32)
        for a in (a0,a1):
            # Closed radial end faces keep the access-cover gaps visible.
            _curb_segment_cap(w,"floor_rim",cx,cz,a,r-.165,r-.154,top+.002,top+.010,top-.007)
            _curb_segment_cap(w,"floor_rim",cx,cz,a,r-.154,r-.011,top+.010,top+.010,top-.007)
            _curb_segment_cap(w,"floor_seal",cx,cz,a,r-.165,r-.154,top-.007,top-.007,floor+.001)
        for a in (a0+.045,a1-.045):
            rb=r-.089
            _flush_bolt(w,cx+rb*cos(a),cz+rb*sin(a),top+.010,.011)

    # Open recessed LED channel: separate dark shoulder, vertical sidewalls,
    # lower anodized metal trough, narrow luminous diffuser and bevel trims.
    # The emitting face is 22mm below the 10mm raised outer plate, yet the
    # channel width is 80mm, so the ring is still visible from a low angle.
    _ring_profile(w,"floor_lip",cx,cz,r-.176,r-.165,top+.004,top+.002,n=384)
    _ring_profile(w,"floor_led_recess",cx,cz,r-.183,r-.176,top-.002,top+.004,n=384)
    # Actual near-vertical wall of the outer recess, not just a painted stripe.
    _ring_profile(w,"floor_led_recess",cx,cz,r-.185,r-.183,top-.019,top-.002,n=384)
    _ring_profile(w,"floor_seal",cx,cz,r-.243,r-.185,top-.019,top-.019,n=384)
    # Recessed diffuser side faces and glowing top (actual 32mm wide face).
    _ring_profile(w,"floor_led_recess",cx,cz,r-.201,r-.201,top-.012,top-.019,n=384)
    _ring_profile(w,"floor_led",cx,cz,r-.233,r-.201,top-.012,top-.012,n=384)
    _ring_profile(w,"floor_led_recess",cx,cz,r-.233,r-.233,top-.019,top-.012,n=384)
    # Inner channel wall, slim machined chamfer and an elastomer gasket.
    _ring_profile(w,"floor_led_recess",cx,cz,r-.249,r-.243,top+.001,top-.019,n=384)
    _ring_profile(w,"floor_lip",cx,cz,r-.257,r-.249,top+.001,top+.001,n=384)
    _ring_profile(w,"floor_lip",cx,cz,r-.266,r-.257,top-.002,top+.001,n=384)
    _disc(w,"floor_deck",cx,cz,top-.002,r-.266,n=384,uv_radius=r-.266)
    _ring_profile(w,"floor_seal",cx,cz,r-.273,r-.266,top-.0018,top-.0018,n=384)

def _trench_drain(w,cx,cz,floor,hx,hz):
    # Flush side-wall drainage with slats, frame lips, recess, and fasteners.
    for xx in (cx-hx+.20,cx+hx-.20):
        width=.153;length=hz*2-.94;z0=cz-length*.5
        w.box("floor_drain",(xx,floor+.002,cz),(width,.004,length))
        for s in (-1,1):
            w.box("floor_grate",(xx+s*(width*.5-.009),floor+.005,cz),(.017,.010,length))
        for z in (z0,z0+length):
            w.box("floor_grate",(xx,floor+.004,z),(width,.008,.021))
        for z in np.arange(z0+.028,z0+length-.012,.052):
            w.box("floor_grate",(xx,floor+.0048,float(z)),(width-.032,.0096,.024))
        for z in np.arange(z0+.13,z0+length-.11,.82):
            for s in (-1,1):
                _flush_bolt(w,xx+s*(width*.5-.010),float(z),floor+.009,.0055)

def build_floor(workshop,cx,cz,top,hx=3.65,hz=4.25,*,checkpoint=None):
    """Assemble the full static floor; tyre-ground remains top-.002."""
    w=workshop;w.group="floor";w.transform=lambda p:np.asarray(p,dtype=float)
    floor=top-FLOOR_DROP
    _floor_plane(w,cx,cz,floor,hx,hz)
    if checkpoint is not None:checkpoint("Assembling the turntable podium")
    _turntable(w,cx,cz,floor,top)
    if checkpoint is not None:checkpoint("Assembling the main floor drain")
    _trench_drain(w,cx,cz,floor,hx,hz)
    return w.batches

if __name__=="__main__":
    from garage_scene import Workshop
    w=Workshop();build_floor(w,0.,0.,1.)
    assert all(group=="floor" for group,mat in w.batches)
    tri=0
    for (group,mat),(positions,normals,indices,uv) in w.batches.items():
        assert mat in FLOOR_MATS
        assert len(positions)==len(normals)==len(uv)
        assert np.isfinite(positions).all() and np.isfinite(normals).all()
        assert max(indices)<len(positions)
        assert len(indices)%3==0
        tri+=len(indices)//3
    for mat in ("floor_slab","floor_deck","floor_rim"):
        maps=floor_maps(mat)
        assert all(Image.open(io.BytesIO(data)).mode=="RGB" for data in maps.values())
        print(mat,{k:len(v) for k,v in maps.items()})
    print("FLOOR PASS:",len(w.batches),"material batches,",tri,"triangles")

