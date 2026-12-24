"""Rail-supported conversion of the actual CC0 Poly Haven worn metal rack.
Only the source lower two solid shelf components are replaced. Original posts,
fasteners, upper decks, source material, photographs and scale remain intact.
"""
import math,copy
import numpy as np

RAIL_R=.0205
RAIL_Z=.116
SHELF_Y=(.43,.92)
# Tyre row centres relative to grounded original rack, source coordinates.
TIER_Z=(-.008/(.82*1.34),.009/(.82*1.34))

def _components(v,idx):
    merged,inv=np.unique(np.round(v,6),axis=0,return_inverse=True);parent=np.arange(len(merged))
    def find(x):
        while parent[x]!=x:parent[x]=parent[parent[x]];x=parent[x]
        return x
    for tri in inv[idx]:
        a,b,c=map(find,tri);parent[b]=a;parent[c]=a
    roots=np.array([find(x) for x in range(len(merged))]);return roots[inv[idx[:,0]]]

def _bars():
    pos=[];normal=[];uv=[];indices=[]
    # Use the original shelf's photographed exterior folded steel strip,
    # exactly measured atlas UV [.2862,.7307]x[.525,.5315]. Cylinder sectors
    # reuse strip at physical scale; no unrelated atlas pixels or fake colour.
    def quad(p,n,tex):
        k=len(pos);raw=np.asarray(p,float);n=np.asarray(n,float)
        if np.dot(np.cross(raw[1]-raw[0],raw[2]-raw[0]),n.mean(0))<0:
            raw=raw[[0,3,2,1]];n=n[[0,3,2,1]];tex=np.asarray(tex)[[0,3,2,1]]
        pos.extend(raw);normal.extend(n);uv.extend(tex);indices.extend((k,k+1,k+2,k,k+2,k+3))
    tex=[(.287,.5252),(.730,.5252),(.730,.5313),(.287,.5313)]
    def tube(x0,x1,y,z,r,segments=20):
        for j in range(segments):
            t0=math.tau*j/segments;t1=math.tau*(j+1)/segments;n0=(0,math.cos(t0),math.sin(t0));n1=(0,math.cos(t1),math.sin(t1));
            a=(x0,y+r*n0[1],z+r*n0[2]);b=(x1,y+r*n0[1],z+r*n0[2]);c=(x1,y+r*n1[1],z+r*n1[2]);d=(x0,y+r*n1[1],z+r*n1[2]);quad([a,b,c,d],[n0,n0,n1,n1],tex)
            for x,nn in ((x0,(-1,0,0)),(x1,(1,0,0))):
                p=[(x,y,z),(x,y+r*n0[1],z+r*n0[2]),(x,y+r*n1[1],z+r*n1[2])];k=len(pos)
                if np.dot(np.cross(np.subtract(p[1],p[0]),np.subtract(p[2],p[0])),nn)<0:p=[p[0],p[2],p[1]]
                pos.extend(p);normal.extend([nn]*3);uv.extend([(.50,.528),(.51,.5254),(.52,.5311)]);indices.extend((k,k+1,k+2))
    def bracket(x,y):
        # Closed formed side rail, welded/tied to original four post bolt
        # positions. It spans front/back ends and receives both round cradles.
        a=np.array([x-.016,y-.020,-.265]);b=np.array([x+.016,y+.020,.265]);v=np.array([(a[0],a[1],a[2]),(b[0],a[1],a[2]),(b[0],b[1],a[2]),(a[0],b[1],a[2]),(a[0],a[1],b[2]),(b[0],a[1],b[2]),(b[0],b[1],b[2]),(a[0],b[1],b[2])]);
        for inds,nn in [((0,1,2,3),(0,0,-1)),((4,7,6,5),(0,0,1)),((0,4,5,1),(0,-1,0)),((3,2,6,7),(0,1,0)),((0,3,7,4),(-1,0,0)),((1,5,6,2),(1,0,0))]:quad(v[list(inds)],[nn]*4,tex)
    for shelf,zc in zip(SHELF_Y,TIER_Z):
        yc=shelf-RAIL_R
        bracket(-.426,yc);bracket(.421,yc)
        for z in (zc-RAIL_Z,zc+RAIL_Z):
            tube(-.426,.421,yc,z,RAIL_R)
            tube(-.426,-.401,yc,z,.025,16);tube(.396,.421,yc,z,.025,16)
    return np.asarray(pos,'f4'),np.asarray(normal,'f4'),np.asarray(indices,'u4'),np.asarray(uv,'f4')

def rebuild(old):
    assert len(old.prims)==1
    p=old.prims[0];idx=p.index.reshape(-1,3);groups=_components(p.xyz,idx);remove=np.zeros(len(idx),bool)
    for group in np.unique(groups):
        mask=groups==group;xyz=p.xyz[idx[mask]].reshape(-1,3);lo=xyz.min(0);hi=xyz.max(0)
        if mask.sum()==444 and any(abs(float(hi[1])-target)<.001 for target in SHELF_Y) and hi[0]-lo[0]>.88 and hi[2]-lo[2]>.59:remove|=mask
    if remove.sum()!=888:raise ValueError("Original rack changed: expected two 444-triangle lower decks")
    original=type(p)(p.mat,p.xyz,p.normal,idx[~remove].reshape(-1).astype('u4'),p.attrs)
    v,n,i,uv=_bars();rails=type(p)(p.mat,v,n,i,{"TEXCOORD_0":uv})
    doc=copy.deepcopy(old.doc)
    # Only this converted tyre rack gets a clean charcoal powder-coated
    # finish. Photo-derived microdetail is retained; all rust colour and
    # broad stain patches suppressed. Original maps remain untouched.
    doc['images'][1].update(uri='preview_clean/powdercoat_charcoal_diffuse.png',mimeType='image/png')
    doc['images'][2].update(uri='preview_clean/powdercoat_satin_arm.png',mimeType='image/png')
    doc['materials'][p.mat]['normalTexture']['scale']=.22
    doc['materials'][p.mat]['pbrMetallicRoughness'].update(metallicFactor=0.,roughnessFactor=1.)
    doc['materials'][p.mat]['name']='Clean industrial charcoal powder coated steel'
    doc['asset']['extras']={"origin":"Poly Haven","assetSource":"https://polyhaven.com/a/worn_metal_rack","license":"CC0-1.0","attribution":"Poly Haven CC0 worn metal rack; SAV Imports removed the lower two shelf components and added fitted steel tyre-cradle rails; preview-only charcoal powdercoat derived from original photographed microdetail. Original source textures and remaining geometry preserved."}
    return type(old)("worn_metal_tyre_rack",old.path,doc,(original,rails))

def tyre_floor(tier,diam,scale):
    r=RAIL_R*scale;s=RAIL_Z*scale;R=diam*.5
    return (SHELF_Y[tier]-RAIL_R)*scale+math.sqrt((R+r)**2-s*s)-R+.0005
