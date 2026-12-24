"""Non-destructive surface seam editor: welded graph and face flood fill."""
import heapq
from collections import defaultdict
import numpy as np

class MeshSeams:
    def __init__(self, triangles, face_ids):
        self.triangles=np.asarray(triangles,float);self.face_ids=np.asarray(face_ids,int)
        verts=self.triangles.reshape(-1,3);_,first,inv=np.unique(np.round(verts/.00015).astype(np.int64),axis=0,return_index=True,return_inverse=True)
        self.vertices=verts[first];self.faces=inv.reshape(-1,3);self.centroids=self.triangles.mean(1)
        self.edges=defaultdict(list);self.adjacency=defaultdict(dict)
        for i,face in enumerate(self.faces):
            for a,b in zip(face,np.roll(face,-1)):
                a,b=int(a),int(b)
                if a==b:continue
                e=tuple(sorted((a,b)));self.edges[e].append(i)
                length=float(np.linalg.norm(self.vertices[a]-self.vertices[b]));self.adjacency[a][b]=length;self.adjacency[b][a]=length
        lengths=np.array([np.linalg.norm(self.vertices[a]-self.vertices[b]) for a,b in self.edges])
        self.step=float(np.median(lengths)) if len(lengths) else .001
        self.strokes=[];self.active=[];self.base=self.regions(set())
    def path(self,start,end,max_length=None):
        if start==end:return [start]
        v=self.vertices;limit=max_length if max_length is not None else max(.025,4*np.linalg.norm(v[start]-v[end])+4*self.step)
        heap=[(float(np.linalg.norm(v[start]-v[end])),0.,start)];g={start:0.};prev={}
        while heap:
            _,cost,a=heapq.heappop(heap)
            if cost>g.get(a,float("inf")):continue
            if a==end:
                p=[a]
                while p[-1]!=start:p.append(prev[p[-1]])
                return p[::-1]
            for b,w in self.adjacency.get(a,{}).items():
                new=cost+w
                if new<g.get(b,float("inf")) and new<=limit:
                    g[b]=new;prev[b]=a;heapq.heappush(heap,(new+float(np.linalg.norm(v[b]-v[end])),new,b))
        return []
    def sample(self,face,point):
        # Snap the actual ray-hit face to a vertex, not an unrelated nearby surface.
        indices=self.faces[int(face)];vertex=int(indices[np.argmin(np.linalg.norm(self.vertices[indices]-point,axis=1))])
        if not self.active:
            # A continuation stroke may meet an existing endpoint on the same
            # mesh; never jump to a distant endpoint across an object.
            endpoints=[i for s in self.strokes for i in (s[0],s[-1])]
            if endpoints:
                near=min(endpoints,key=lambda i:np.linalg.norm(self.vertices[i]-self.vertices[vertex]))
                if np.linalg.norm(self.vertices[near]-self.vertices[vertex])<=max(.004,1.5*self.step):
                    p=self.path(near,vertex,max(.008,3*self.step))
                    if p:self.active=p;return
            self.active=[vertex];return
        last=self.active[-1]
        if last==vertex:return
        path=self.path(last,vertex)
        if not path:
            self.end();self.active=[vertex]
        else:self.active.extend(path[1:])
    def end(self):
        if len(self.active)>=2:
            start,end=self.active[0],self.active[-1]
            if len(self.active)>4 and start!=end and np.linalg.norm(self.vertices[start]-self.vertices[end])<=max(.004,1.5*self.step):
                closer=self.path(end,start,max(.008,3*self.step))
                if closer:self.active.extend(closer[1:])
            self.strokes.append(self.active)
        self.active=[]
    def barriers(self):
        return {tuple(sorted((a,b))) for s in self.strokes for a,b in zip(s[:-1],s[1:]) if a!=b}
    def regions(self,barriers=None):
        barriers=self.barriers() if barriers is None else barriers
        parent=np.arange(len(self.faces))
        def root(a):
            while parent[a]!=a:parent[a]=parent[parent[a]];a=parent[a]
            return a
        for edge,fs in self.edges.items():
            if edge in barriers or len(fs)<2:continue
            a=root(fs[0])
            for f in fs[1:]:parent[root(f)]=a
        return np.array([root(i) for i in range(len(parent))])
    def open_ends(self):
        # A seam can legitimately finish on the original boundary of an open
        # mesh. Only flag dangling endpoints in its interior.
        degree=defaultdict(int);boundary=set()
        for a,b in self.barriers():degree[a]+=1;degree[b]+=1
        for edge,faces in self.edges.items():
            if len(faces)==1:boundary.update(edge)
        return [i for i,d in degree.items() if d%2 and i not in boundary]
    def diagnostics(self):
        labels=self.regions()
        return {"selected_triangles":len(self.faces),"strokes":len(self.strokes),
                "cut_edges":len(self.barriers()),"open_ends":len(self.open_ends()),
                "regions_before":len(np.unique(self.base)),"regions_after":len(np.unique(labels))}
    def split(self):
        labels=self.regions()
        return labels if len(np.unique(labels))>len(np.unique(self.base)) else None
    def select(self,face,labels):
        return self.face_ids[labels==labels[int(face)]]


def lasso_mask(points, outline):
    """Even/odd polygon fill in screen pixels; preserve original face IDs."""
    points=np.asarray(points,dtype=float);outline=np.asarray(outline,dtype=float)
    inside=np.zeros(len(points),dtype=bool)
    if len(outline)<3 or not np.all(np.isfinite(outline)):return inside
    for a,b in zip(outline,np.roll(outline,-1,axis=0)):
        if abs(b[1]-a[1])<1e-10:continue
        inside^=((a[1]>points[:,1])!=(b[1]>points[:,1])) & (points[:,0]<(b[0]-a[0])*(points[:,1]-a[1])/(b[1]-a[1])+a[0])
    return inside & np.isfinite(points).all(axis=1)


def lasso_triangle_mask(triangles, matrix, outline, width, height):
    """Positive area / polygon overlap against visible near-clipped triangles."""
    from PySide6.QtGui import QPainterPath
    from PySide6.QtCore import QPointF
    tri=np.asarray(triangles,dtype=float);outline=np.asarray(outline,dtype=float)
    result=np.zeros(len(tri),dtype=bool)
    if len(outline)<3 or not np.isfinite(outline).all():return result
    path=QPainterPath();path.moveTo(*outline[0]);
    for x,y in outline[1:]:path.lineTo(float(x),float(y))
    path.closeSubpath();lo=outline.min(axis=0);hi=outline.max(axis=0)
    # Clip against the near plane in homogeneous coordinates; ray-pick and
    # lasso use the same displayed geometry even at very close camera distances.
    clip=np.concatenate((tri,np.ones((*tri.shape[:2],1))),axis=2)@np.asarray(matrix).T
    for i,poly in enumerate(clip):
        dist=poly[:,2]+poly[:,3]
        if np.all(dist<0):continue
        if np.any(dist<0):
            clipped=[]
            for a,b,da,db in zip(poly,np.roll(poly,-1,axis=0),dist,np.roll(dist,-1)):
                if da>=0:clipped.append(a)
                if (da>=0)!=(db>=0):clipped.append(a+(b-a)*da/(da-db))
            poly=np.asarray(clipped)
        if len(poly)<3 or np.any(poly[:,3]<=1e-10):continue
        xy=poly[:,:2]/poly[:,3,None];xy=np.c_[(xy[:,0]+1)*width/2,(1-xy[:,1])*height/2]
        if np.any(xy.max(axis=0)<lo) or np.any(xy.min(axis=0)>hi):continue
        shape=QPainterPath();shape.moveTo(*xy[0]);
        for x,y in xy[1:]:shape.lineTo(float(x),float(y))
        shape.closeSubpath();result[i]=path.intersects(shape) or path.contains(QPointF(*xy.mean(axis=0)))
    return result


def visible_lasso_faces(triangles, face_ids, eligible, matrix, outline, width, height):
    """Rasterize depth inside the screen lasso. Only frontmost visible faces enter the selection."""
    tri=np.asarray(triangles,float);ids=np.asarray(face_ids,dtype=np.int64);eligible=np.asarray(eligible,bool);outline=np.asarray(outline,float)
    if len(outline)<3 or not len(tri) or not np.isfinite(outline).all():return np.empty(0,np.int64)
    lo=np.maximum(outline.min(0),[0.,0.]);hi=np.minimum(outline.max(0),[width,height]);span=hi-lo
    if np.any(span<=0):return np.empty(0,np.int64)
    # Supersample small outlines for narrow slivers; bound large selections.
    step=max(.5,float(max(span))/1200.);nx,ny=np.maximum(1,np.ceil(span/step).astype(int))
    xx=lo[0]+(np.arange(nx)+.5)*step;yy=lo[1]+(np.arange(ny)+.5)*step
    gx,gy=np.meshgrid(xx,yy);inside=lasso_mask(np.c_[gx.ravel(),gy.ravel()],outline).reshape(ny,nx)
    if not inside.any():return np.empty(0,np.int64)
    depth=np.full((ny,nx),np.inf);winner=np.full((ny,nx),-1,dtype=np.int64)
    clip=np.concatenate((tri,np.ones((*tri.shape[:2],1))),axis=2)@np.asarray(matrix).T
    dist=clip[:,:,2]+clip[:,:,3];front=(dist>=0).all(1)&(clip[:,:,3]>1e-10).all(1)
    ndc=clip[:,:,:3]/np.where(clip[:,:,3:4]>1e-10,clip[:,:,3:4],1.)
    projected=np.stack(((ndc[:,:,0]+1)*width/2,(1-ndc[:,:,1])*height/2,ndc[:,:,2]),axis=2)
    bounds_min=projected[:,:,:2].min(1);bounds_max=projected[:,:,:2].max(1)
    possible=(front & (bounds_max>=lo).all(1)&(bounds_min<=hi).all(1)) | (~front & (dist>=0).any(1))
    for i in np.flatnonzero(possible):
        if front[i]:poly=projected[i]
        else:
            clipped=[]
            for a,b,da,db in zip(clip[i],np.roll(clip[i],-1,axis=0),dist[i],np.roll(dist[i],-1)):
                if da>=0:clipped.append(a)
                if (da>=0)!=(db>=0):clipped.append(a+(b-a)*da/(da-db))
            poly=np.asarray(clipped)
            if len(poly)<3 or np.any(poly[:,3]<=1e-10):continue
            v=poly[:,:3]/poly[:,3,None];poly=np.c_[(v[:,0]+1)*width/2,(1-v[:,1])*height/2,v[:,2]]
        for j in range(1,len(poly)-1):
            a,b,c=poly[[0,j,j+1]];minimum=np.minimum(np.minimum(a,b),c)[:2];maximum=np.maximum(np.maximum(a,b),c)[:2]
            x0,y0=np.maximum(0,np.floor((minimum-lo)/step-.5).astype(int));x1,y1=np.minimum([nx,ny],np.ceil((maximum-lo)/step+.5).astype(int)+1)
            if x1<=x0 or y1<=y0:continue
            mask=inside[y0:y1,x0:x1]
            if not mask.any():continue
            ab=b-a;ac=c-a;det=ab[0]*ac[1]-ab[1]*ac[0]
            if abs(det)<1e-12:continue
            dx=xx[x0:x1][None,:]-a[0];dy=yy[y0:y1][:,None]-a[1]
            u=(dx*ac[1]-dy*ac[0])/det;v=(ab[0]*dy-ab[1]*dx)/det;z=a[2]+u*ab[2]+v*ac[2]
            old=depth[y0:y1,x0:x1];win=winner[y0:y1,x0:x1]
            hit=mask&(u>=-1e-7)&(v>=-1e-7)&(u+v<=1.0000001)&(z>=-1.0000001)&(z<=1.0000001)&(z<old)
            old[hit]=z[hit];win[hit]=i
    picked=np.unique(winner[winner>=0]);return np.unique(ids[picked[eligible[picked]]])


def toggle_face_selection(previous, clicked):
    """Toggle the clicked triangle or its exactly coincident surface group."""
    previous=np.asarray(previous,dtype=np.int64);clicked=np.asarray(clicked,dtype=np.int64)
    if np.isin(clicked,previous).all():return np.setdiff1d(previous,clicked)
    return np.union1d(previous,clicked)
