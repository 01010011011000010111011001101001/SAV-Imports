"""Individually modelled industrial architecture for the Paint-only workshop.

Y-up, physical units. Front/back/left/right groups are retained permanently.
All assets comprise world-space mesh surfaces, never flat camera billboards.
The equipment and turntable are separate modules.
"""
import math
import numpy as np
from math import sin,cos,pi

HEIGHT=3.38

def chamfer_box(w,mat,c,size,bevel=.007):
    """Rounded-looking rectangular metal part with actual bevel geometry."""
    x,y,z=map(float,c)
    a,b,d=np.array(size,dtype=float)*.5
    r=min(float(bevel),a*.45,b*.45,d*.45)
    if r<.0001:
        w.box(mat,c,size);return
    # Six inset faces, 12 bevel strips, 8 corner triangles.
    v={}
    center=np.array(c,float)
    bounds=np.array([a,b,d])
    for k in range(3):
        for s in (-1,1):
            for i in (-1,1):
                for j in (-1,1):
                    ids=[x for x in range(3) if x!=k]
                    q=bounds-r
                    q=q.copy();q[k]=s*bounds[k];q[ids[0]]=i*q[ids[0]];q[ids[1]]=j*q[ids[1]]
                    v[(k,s,i,j)]=tuple(center+q)
    def emit(ps):
        w.quad(mat,*ps) if len(ps)==4 else w.quad(mat,ps[0],ps[1],ps[2],ps[2])
    def fc(k,s,signs):
        a,b=[x for x in range(3) if x!=k]
        q=list(signs)
        return v[(k,s,q[a],q[b])]
    # Emit consistently outward-wound; normal-dependent GLSL specular becomes plausible.
    def face_out(ps):
        q=np.array(ps,dtype=float)
        n=np.cross(q[1]-q[0],q[2]-q[0])
        if np.dot(n,q.mean(axis=0)-center)<0:ps=list(reversed(ps))
        emit(ps)
    for k in range(3):
        for s in (-1,1):
            face_out([v[(k,s,i,j)] for i,j in [(-1,-1),(1,-1),(1,1),(-1,1)]])
    for i in range(3):
        for j in range(i+1,3):
            l=3-i-j
            for s in (-1,1):
                for t in (-1,1):
                    a=[0,0,0];a[i]=s;a[j]=t;a[l]=-1
                    b=a.copy();b[l]=1
                    face_out([fc(i,s,a),fc(i,s,b),fc(j,t,b),fc(j,t,a)])
    for sx in (-1,1):
        for sy in (-1,1):
            for sz in (-1,1):
                sg=(sx,sy,sz)
                face_out([fc(k,sg[k],sg) for k in range(3)])

def tube_between(w,mat,a,b,r=.015,segments=12,caps=True):
    """Circular structural pipe / conduit along arbitrary 3-D endpoints."""
    a=np.asarray(a,float);b=np.asarray(b,float);axis=b-a
    length=np.linalg.norm(axis)
    if length<1e-8:return
    axis/=length
    u=np.cross(axis,(1.,0.,0.) if abs(axis[0])<.7 else (0.,1.,0.));u/=np.linalg.norm(u)
    v=np.cross(axis,u)
    verts=[r*(cos(i*2*pi/segments)*u+sin(i*2*pi/segments)*v) for i in range(segments)]
    for i in range(segments):
        q=verts[i];n=verts[(i+1)%segments]
        w.quad(mat,a+q,a+n,b+n,b+q)
        if caps:
            w.quad(mat,a,a+n,a+q,a+q)
            w.quad(mat,b,b+q,b+n,b+n)

def tapered_bar(w,mat,p0,p1,width=.055,depth=.045):
    """Rolled rectangular truss member with true tiny radiused section corners."""
    a=np.array(p0,float);b=np.array(p1,float);d=b-a
    if np.linalg.norm(d)<1e-8:return
    d/=np.linalg.norm(d);u=np.cross(d,(0.,0.,1.))
    if np.linalg.norm(u)<.05:u=np.cross(d,(1.,0.,0.))
    u/=np.linalg.norm(u);v=np.cross(d,u);v/=np.linalg.norm(v)
    hw=width*.5;hd=depth*.5;r=min(.003,hw*.25,hd*.25);corners=[]
    for sx,sy,t0 in ((1,1,0),(-1,1,pi/2),(-1,-1,pi),(1,-1,3*pi/2)):
        for t in np.linspace(t0,t0+pi/2,4):corners.append((sx*(hw-r)+r*cos(t))*u+(sy*(hd-r)+r*sin(t))*v)
    for i,c in enumerate(corners):
        q=corners[(i+1)%len(corners)];w.quad(mat,a+c,a+q,b+q,b+c)
        w.quad(mat,a,a+q,a+c,a+c);w.quad(mat,b,b+c,b+q,b+q)


def fastener(w,x,y,z,r=.012):
    # Flush-mounted metal washer and hex bolt with projecting head.
    tube_between(w,"silver",(x,y,z-.002),(x,y,z+.004),r*1.42,12)
    tube_between(w,"steel",(x,y,z+.004),(x,y,z+.012),r,6)

def set_wall(w,side,cx,cz,floor,hx,hz):
    w.group=side
    if side=="back":w.transform=lambda p:np.asarray((cx+p[0],floor+p[1],cz+hz-p[2]))
    elif side=="front":w.transform=lambda p:np.asarray((cx-p[0],floor+p[1],cz-hz+p[2]))
    elif side=="left":w.transform=lambda p:np.asarray((cx-hx+p[2],floor+p[1],cz+p[0]))
    else:w.transform=lambda p:np.asarray((cx+hx-p[2],floor+p[1],cz-p[0]))
    return hx if side in ("front","back") else hz

def _cast_tie_recess(w,x,y,r,variant=0):
    # Flush wall face is z=.035. Small conical metal/clay sleeve and dark center
    # map the physical profile of a recessed concrete form tie without changing
    # the slab surface behind it; varying finishes avoid repeated bright spots.
    mouth=r*1.32;inner=r*.58;mat="steel" if variant==1 else "blacksteel"
    for j in range(18):
        a=j*2*pi/18;b=(j+1)*2*pi/18
        def pt(rad,z,t):return (x+rad*cos(t),y+rad*sin(t),z)
        w.quad("blacksteel",pt(mouth,.0356,a),pt(mouth,.0356,b),pt(r,.039,b),pt(r,.039,a))
        w.quad(mat,pt(r,.039,a),pt(r,.039,b),pt(inner,.0363,b),pt(inner,.0363,a))
        w.quad("blacksteel",(x,y,.0366),pt(inner,.0366,a),pt(inner,.0366,b),pt(inner,.0366,b))

def wall_panels(w,span,warehouse=False,phase=0.):
    if warehouse:
        from garage_warehouse_wall import build_warehouse_wall
        build_warehouse_wall(w,span,phase)
    else:
        w.box("blacksteel",(0,HEIGHT*.5,-.12),(2*span+.15,HEIGHT,.22))
        # Precast concrete wall panels with offset butt joints, narrow dark seams,
        # subtle edge chamfers and real mounting hardware rather than broad painted lines.
        count=max(4,round(2*span/1.42));width=2*span/count
        from garage_room_maps import wall_panel_style,wall_panel_uv
        for row,(lo,hi) in enumerate([(0,.93),(.93,2.15),(2.15,HEIGHT)]):
            for i in range(count):
                u=-span+width*(i+.5)
                # separate material panel face with tiling UVs on the principal surfaces
                material,offset,scale=wall_panel_style(w.group,span,row,i)
                centre=(u,(lo+hi)*.5,-.005)
                batch=w.batches[(w.group,material)];start=len(batch[0])
                chamfer_box(w,material,centre,(width-.013,hi-lo-.014,.08),.0035)
                batch[3][start:]=wall_panel_uv(batch[0][start:],batch[1][start:],material,w.transform(centre),offset,scale).tolist()
                # Deep reveal around the panel, thin rubber gasket facing.
                if i:
                    w.box("blacksteel",(u-width*.5,(lo+hi)*.5,.037),(.008,hi-lo-.02,.008))
                for dx in (-width*.38,width*.38):
                    for yy in (lo+.12,hi-.11):
                        # Cast recessed tie sleeve, cast tolerances and subtle
                        # variation: visible shallow bowl rather than repeated shiny disks.
                        driftx=(float(offset[0])-.5)*.028;drifty=(float(offset[1])-.5)*.024
                        _cast_tie_recess(w,u+dx+driftx,yy+drifty,.012+(scale-1.)*.012,variant=(i+row)%3)
        # Recessed rubber seals in concrete panel joints, slightly behind the
        # beveled faces. Real geometry and actual projected photographic texture
        # remain separate; the seams catch genuine light, not thick black lines.
        for y in (.93,2.15):
            w.box("rubber",(0,y,.018),(2*span,.006,.012))
    # Low kickplate, thick sloped shoulder and clean floor-to-wall junction.
    chamfer_box(w,"blacksteel",(0,.057,.057),(2*span,.115,.078),.008)
    w.box("steel",(0,.118,.057),(2*span,.012,.09))
    for u in np.arange(-span+.13,span,.42):fastener(w,float(u),.067,.098,.007)

def _h_profile(x):
    """200mm rolled I/H section: rounded toes, real concave root fillets."""
    outer=.097;halfweb=.016;z0=.035;z1=.234;th=.027;r=.011;b=.0025
    def arc(cx,cz,rad,t0,t1,count=6):
        return [(cx+rad*cos(t),cz+rad*sin(t)) for t in np.linspace(t0,t1,count)]
    # Four physically rounded flange tips, not chamfers or square blocks.
    right=arc(outer-b,z0+b,b,-pi/2,0)+arc(outer-b,z0+th-b,b,0,pi/2)
    right+=arc(halfweb+r,z0+th+r,r,-pi/2,-pi,8)
    right+=arc(halfweb+r,z1-th-r,r,pi,pi/2,8)
    right+=arc(outer-b,z1-th+b,b,-pi/2,0)+arc(outer-b,z1-b,b,0,pi/2)
    return [(x+a,b) for a,b in right]+[(x-a,b) for a,b in reversed(right)]


def _gusset(w,x,side):
    """Triangular base stiffener, shop-fabricated from realistic plate thickness."""
    a=(x+side*.022,.065,.136);b=(x+side*.126,.065,.136);c=(x+side*.022,.202,.136)
    thickness=.009
    lower=[(q[0],q[1],q[2]-thickness*.5) for q in (a,b,c)]
    upper=[(q[0],q[1],q[2]+thickness*.5) for q in (a,b,c)]
    w.quad("blacksteel",lower[0],lower[1],lower[2],lower[2])
    w.quad("blacksteel",upper[2],upper[1],upper[0],upper[0])
    for i in range(3):
        j=(i+1)%3;w.quad("steel",lower[i],upper[i],upper[j],lower[j])
    # Small continuous visible weld fillets at the base and web.
    tube_between(w,"steel",lower[0],lower[1],.0035,8,False)
    tube_between(w,"steel",upper[0],upper[1],.0035,8,False)
    tube_between(w,"steel",lower[0],lower[2],.0035,8,False)

def _anchor_bolt(w,x,z,y=.052):
    """Washers, hexagonal nut, protruding rod and visible thread grooves."""
    w.cylinder("silver",x,z,y,.021,.0045,18)
    w.cylinder("steel",x,z,y+.0045,.0145,.0145,6)
    w.cylinder("steel",x,z,y+.019,.009,.016,14)
    for i in range(5):
        w.cylinder("blacksteel",x,z,y+.020+i*.003,.0098,.0011,12,False)
    w.cylinder("silver",x,z,y+.035,.0078,.0015,12)

def _plate_xy(w,mat,poly,z,thickness=.008):
    """Actual extruded clipped steel plate in XY plane with separate cut edge."""
    p=[(x,y,z-thickness*.5) for x,y in poly];q=[(x,y,z+thickness*.5) for x,y in poly]
    for i in range(1,len(poly)-1):
        w.quad(mat,p[0],p[i+1],p[i],p[i]);w.quad(mat,q[0],q[i],q[i+1],q[i+1])
    for i in range(len(poly)):
        j=(i+1)%len(poly);w.quad("steel",p[i],p[j],q[j],q[i])

def _truss_node(w,x,y,z,upper=False,terminal=False):
    # Gusset faces are paired on the front/back of the triangular truss. Their
    # plate extends inward to the diagonal, never below the existing lower chord.
    s=-1 if upper else 1;hw=.090 if not terminal else .074;dy=.094
    poly=[(x-hw,y-s*.036),(x+hw,y-s*.036),(x+hw,y+s*.044),(x+.043,y+s*dy),(x-.043,y+s*dy),(x-hw,y+s*.044)]
    for side in (-1,1):
        zz=z+side*.067;_plate_xy(w,"blacksteel",poly,zz,.009)
        for dx in (-.053,.053):
            xx=x+dx;yy=y+s*.010
            tube_between(w,"silver",(xx,yy,zz+side*.0045),(xx,yy,zz+side*.008),.015,16)
            tube_between(w,"steel",(xx,yy,zz+side*.008),(xx,yy,zz+side*.021),.0105,6)
            tube_between(w,"blacksteel",(xx,yy,zz+side*.021),(xx,yy,zz+side*.024),.006,12)
        # Visible continuous narrow weld seam at the web/chord contact.
        tube_between(w,"steel",(x-hw+.008,y-s*.033,zz+side*.005),(x+hw-.008,y-s*.033,zz+side*.005),.0026,8,False)

def h_column(w,x,height=HEIGHT):
    contour=_h_profile(x);bottom=.051;top=height-.053
    for i,(a,z) in enumerate(contour):
        b,z2=contour[(i+1)%len(contour)]
        w.quad("blacksteel",(a,bottom,z),(a,top,z),(b,top,z2),(b,bottom,z2))
        # Fillet weld between rolled section and floor plate; physically tiny,
        # irregular texture from scanned steel rather than cartoon decorations.
        tube_between(w,"steel",(a,bottom+.003,z),(b,bottom+.003,z2),.0035,7,False)
    chamfer_box(w,"blacksteel",(x,.026,.136),(.335,.052,.338),.006)
    chamfer_box(w,"steel",(x,.002,.136),(.340,.004,.343),.0015)
    for dx in (-.125,.125):
        for z in (.013,.255):_anchor_bolt(w,x+dx,z)
    for side in (-1,1):_gusset(w,x,side)
    # Welded column end plate with paired bolted splice plates at the roof beam.
    chamfer_box(w,"blacksteel",(x,height-.027,.136),(.266,.054,.265),.006)
    for dx in (-.071,.071):
        for z in (.075,.195):
            w.cylinder("silver",x+dx,z,height-.093,.013,.017,6)
    for dx in (-.058,.058):
        chamfer_box(w,"steel",(x+dx,height-.221,.244),(.062,.22,.016),.0033)
        for yy in (height-.288,height-.225,height-.159):fastener(w,x+dx,yy,.254,.010)
    # Double flange splice plates with gusset wings and threaded studs. The
    # vertical beam remains the same 200mm rolled section and floor location.
    for dx in (-.061,.061):
        chamfer_box(w,"blacksteel",(x+dx,height-.236,.229),(.055,.198,.012),.003)
        for yy in (height-.294,height-.218,height-.159):
            tube_between(w,"steel",(x+dx,yy,.25),(x+dx,yy,.263),.0085,16)
            tube_between(w,"silver",(x+dx,yy,.262),(x+dx,yy,.2655),.0068,10)
    for side in (-1.,1.):
        # Triangular reinforcing haunch under the upper connection, contained
        # in existing beam web dimensions (does not extend into the doorway).
        pts=[(x+side*.020,height-.27),(x+side*.086,height-.135),(x+side*.020,height-.135)]
        _plate_xy(w,"blacksteel",pts,.139,.008)
        tube_between(w,"steel",(pts[0][0],pts[0][1],.143),(pts[2][0],pts[2][1],.143),.0028,8,False)
    # A subtle bolted bracket for wall ties near each end, genuine plates at web.
    for yy in (.58,height-.56):
        chamfer_box(w,"blacksteel",(x,yy,.026),(.145,.10,.05),.004)
        for dx in (-.045,.045):fastener(w,x+dx,yy,.054,.009)

def roller_shutter(w,u,width=2.45,height=2.71):
    """Independent roller shutter, extruded curved slats, tracks and motor."""
    # Door recess, thick overhead drum and bottom seal.
    chamfer_box(w,"blacksteel",(u,height*.5,.057),(width+.22,height+.05,.12),.012)
    left=u-width*.5;right=u+width*.5
    pitch=.068
    for row in range(int(height/pitch)):
        y=.055+row*pitch
        if y+.065>height-.04:break
        # A shallow corrugation with inset seam, rounded outer crown and shadow gap.
        profile=[(0,.112),(.009,.128),(.022,.135),(.045,.135),(.055,.123),(.063,.111)]
        for (a,z),(b,z2) in zip(profile,profile[1:]):
            w.quad("steel",(left,y+a,z),(right,y+a,z),(right,y+b,z2),(left,y+b,z2))
        # Fine continuous black joint inside lip.
        w.box("blacksteel",(u,y+.066,.114),(width,.003,.003))
    for x in (left-.045,right+.045):
        chamfer_box(w,"steel",(x,height*.5,.128),(.086,height,.132),.008)
        chamfer_box(w,"blacksteel",(x,height*.5,.203),(.043,height-.02,.02),.003)
        for y in np.arange(.21,height-.05,.34):fastener(w,x,float(y),.214,.0085)
    chamfer_box(w,"blacksteel",(u,.043,.140),(width,.075,.070),.005)
    w.box("rubber",(u,.010,.149),(width,.021,.050))
    # Recessed pull handles/locks; actual shaped steel tube and mounts.
    for xx in (u-.42,u+.42):
        chamfer_box(w,"blacksteel",(xx,.12,.21),(.105,.052,.035),.006)
        tube_between(w,"silver",(xx-.035,.12,.24),(xx+.035,.12,.24),.008,10)
    chamfer_box(w,"blacksteel",(u,height+.12,.17),(width+.27,.24,.28),.015)
    for xx in (left-.1,right+.1):
        chamfer_box(w,"steel",(xx,height+.12,.325),(.095,.17,.019),.005)
        for yy in (height+.068,height+.174):fastener(w,xx,yy,.337,.008)
    # Motor / gearbox casing at right end with metal reinforcing fins and wiring.
    x=right+.13
    tube_between(w,"steel",(x,height+.12,.17),(x+.14,height+.12,.17),.073,24)
    for iy in range(6):
        xx=x+iy*.024;tube_between(w,"blacksteel",(xx,height+.12,.17),(xx+.008,height+.12,.17),.078,24)
    control=right+.22
    chamfer_box(w,"blacksteel",(control,1.1,.161),(.145,.255,.133),.012)
    chamfer_box(w,"steel",(control,1.1,.234),(.127,.228,.01),.006)
    for y,col in ((1.165,"blacksteel"),(1.09,"red"),(1.02,"yellow")):
        tube_between(w,col,(control,y,.244),(control,y,.254),.018,18)
    tube_between(w,"steel",(control,1.23,.113),(control,height+.22,.113),.009,10)

def wall_light(w,u,y=2.38,length=1.49):
    """Mounting hardware only. Photographed fluorescent model is appended separately."""
    for xx in (u-length*.39,u+length*.39):
        chamfer_box(w,"steel",(xx,y+.015,.083),(.065,.08,.084),.006)
        fastener(w,xx,y+.047,.131,.006)
    tube_between(w,"steel",(u,y+.032,.139),(u,y+.34,.139),.008,12)
    chamfer_box(w,"plastic",(u,y+.38,.088),(.095,.095,.105),.007)
    for dx in (-.026,.026):fastener(w,u+dx,y+.414,.145,.005)

def _curve_cable(w,mat,controls,r=.008,steps=24):
    """Continuous bent cable through cubic Bezier spline segments."""
    a,b,c,d=np.asarray(controls,dtype=float)
    pts=[]
    for t in np.linspace(0,1,steps+1):
        s=1-t;pts.append(s*s*s*a+3*s*s*t*b+3*s*t*t*c+t*t*t*d)
    # Segments meet along the tangential path. Tiny overlap eliminates gaps.
    for i in range(steps):
        v=pts[i+1]-pts[i];length=np.linalg.norm(v)
        if length<1e-8:continue
        off=v*(.08/length*r)
        tube_between(w,mat,pts[i]-off,pts[i+1]+off,r,10,False)

def _gland(w,x,y,z,direction=1):
    """Sealed metal cable entry with locking hex nut and rubber boot."""
    d=float(direction)
    tube_between(w,"steel",(x,y,z),(x,y+d*.014,z),.020,14)
    tube_between(w,"silver",(x,y+d*.014,z),(x,y+d*.029,z),.0155,6)
    tube_between(w,"blacksteel",(x,y+d*.029,z),(x,y+d*.052,z),.0105,12)
    for j in range(3):
        tube_between(w,"steel",(x,y+d*(.031+j*.005),z),(x,y+d*(.033+j*.005),z),.0108,12)

def _warning_label(w,x,y,z):
    # Real little steel rating plate and muted hazard triangle, not neon decals.
    chamfer_box(w,"blacksteel",(x,y,z),(.088,.052,.004),.0007)
    w.quad("marking",(x-.030,y-.018,z+.003),(x+.002,y-.018,z+.003),(x-.014,y+.019,z+.003),(x-.014,y+.019,z+.003))
    w.quad("blacksteel",(x-.014,y+.006,z+.004),(x-.018,y-.003,z+.004),(x-.010,y-.003,z+.004),(x-.010,y-.003,z+.004))
    w.quad("blacksteel",(x-.010,y-.002,z+.004),(x-.018,y-.016,z+.004),(x-.015,y-.002,z+.004),(x-.015,y-.002,z+.004))
    for i in range(3):w.box("steel",(x+.025,y-.013+i*.012,z+.003),(.024,.003,.001))

def junction_box(w,u,y=1.48,loop=False,small=False):
    width=.245 if small else .294;height=.26 if small else .382
    # Weatherproof powder-coated enclosure; rear mounting feet and removable lid.
    for dx in (-width*.34,width*.34):
        chamfer_box(w,"blacksteel",(u+dx,y,.041),(.044,height+.046,.047),.005)
        for yy in (y-height*.52,y+height*.52):fastener(w,u+dx,yy,.069,.008)
    chamfer_box(w,"steel",(u,y,.111),(width,height,.122),.010)
    chamfer_box(w,"rubber",(u,y,.176),(width-.016,height-.016,.006),.002)
    chamfer_box(w,"steel",(u,y,.182),(width-.008,height-.008,.012),.006)
    # Two working-looking steel hinges and a quarter-turn latch.
    for yy in (y-height*.29,y+height*.29):
        chamfer_box(w,"blacksteel",(u-width*.50,yy,.184),(.022,.059,.026),.004)
        tube_between(w,"silver",(u-width*.51,yy-.030,.198),(u-width*.51,yy+.030,.198),.007,12)
        for yyy in (yy-.018,yy+.018):fastener(w,u-width*.46,yyy,.197,.004)
    tube_between(w,"blacksteel",(u+width*.31,y,.194),(u+width*.31,y,.202),.017,18)
    w.box("silver",(u+width*.31,y,.203),(.015,.003,.004))
    for yy in (y-height*.40,y+height*.40):
        for xx in (u-width*.40,u+width*.40):fastener(w,xx,yy,.191,.006)
    _warning_label(w,u-.02,y+height*.22,.192)
    # Threaded top and bottom cable glands. Electrical routes are visible.
    for dx in (-.046,.046):
        _gland(w,u+dx,y+height*.5,.111,1)
        _gland(w,u+dx,y-height*.5,.111,-1)
        top=y+height*.5+.052
        tube_between(w,"steel",(u+dx,top,.111),(u+dx,2.81,.111),.0095,12)
        for yy in np.arange(top+.14,2.65,.42):
            chamfer_box(w,"blacksteel",(u+dx,float(yy),.085),(.043,.029,.032),.003)
            tube_between(w,"silver",(u+dx,float(yy)-.014,.111),(u+dx,float(yy)+.014,.111),.013,12)
        if loop:
            # Drooping flexible black supply lines with strain relief and
            # gravity-shaped slack loops; visible under the reference box.
            start=(u+dx,y-height*.5-.052,.111)
            end=(u+dx+.10,max(.42,y-.84),.118)
            _curve_cable(w,"rubber",[start,(u+dx-.11,y-height*.65-.17,.13),(u+dx-.18,y-.91,.16),end],.009,24)
            _curve_cable(w,"rubber",[end,(u+dx+.14,y-.61,.13),(u+dx+.08,y-.47,.12),(u+dx+.07,y-.42,.111)],.009,24)
            chamfer_box(w,"blacksteel",(u+dx+.07,y-.42,.096),(.042,.032,.038),.004)
        else:
            tube_between(w,"rubber",(u+dx,y-height*.5-.052,.111),(u+dx,.34,.111),.0085,12)
            for yy in (.52,.82):
                if yy<y-height*.5-.08:tube_between(w,"steel",(u+dx,yy-.013,.111),(u+dx,yy+.013,.111),.012,12)

def wall_services(w,span,side):
    # Parallel high runs of galvanized steel conduit with compression couplers,
    # realistic mounting straps and bolt details.
    for yy,zz in ((2.81,.145),(2.98,.17)):
        tube_between(w,"steel",(-span+.09,yy,zz),(span-.09,yy,zz),.014,14)
        for x in np.arange(-span+.23,span-.10,.62):
            tube_between(w,"blacksteel",(x-.017,yy,zz),(x+.017,yy,zz),.019,14)
            chamfer_box(w,"steel",(x,yy-.022,zz-.033),(.055,.030,.04),.004)
            fastener(w,float(x),yy-.035,zz-.008,.0055)
        for x in np.arange(-span+.5,span-.25,1.8):
            tube_between(w,"silver",(x-.035,yy,zz),(x+.035,yy,zz),.017,14)
            for dx in (-.021,.021):
                tube_between(w,"steel",(x+dx-.005,yy,zz),(x+dx+.005,yy,zz),.019,8)
    # Distinct upper electrical pull-box per wall, with slotted inspection cover
    # and a short metal stand-off conduit. Physically connected to existing run.
    if side in ("back","right"):
        q=-span*.58 if side=="back" else span*.56;yy=2.81
        chamfer_box(w,"steel",(q,yy,.13),(.123,.104,.09),.009)
        chamfer_box(w,"blacksteel",(q,yy,.176),(.110,.092,.010),.004)
        for dx in (-.041,.041):fastener(w,q+dx,yy,.183,.0045)
        tube_between(w,"steel",(q,yy-.047,.144),(q,yy-.152,.144),.012,14)
        tube_between(w,"silver",(q,yy-.15,.144),(q,yy-.184,.144),.017,12)
    # Full visible back-wall enclosure and local cable loops matching the
    # reference (high enough to remain visible above work carts).
    u=span-.37
    junction_box(w,u,1.50 if side=="back" else 1.35,loop=side=="back")
    if side=="back":
        junction_box(w,-span*.84,1.62,loop=True,small=True)
    # Socket outlets with separate weatherproof covers, gland & real cable.
    for u in (-span+.29,span*.38):
        chamfer_box(w,"steel",(u,.38,.105),(.105,.13,.10),.008)
        chamfer_box(w,"blacksteel",(u,.40,.165),(.085,.107,.02),.006)
        for dx in (-.021,.021):tube_between(w,"blacksteel",(u+dx,.403,.171),(u+dx,.403,.177),.007,10)
        for yy in (.35,.45):fastener(w,u,yy,.179,.005)
        _gland(w,u,.445,.105,1)
        tube_between(w,"steel",(u,.497,.105),(u,1.15,.105),.0075,10)
        _curve_cable(w,"rubber",[(u,.315,.105),(u-.025,.20,.139),(u+.042,.11,.15),(u+.21,.12,.12)],.0065,20)

def build_wall(w,side,cx,cz,floor,hx,hz,warehouse_walls=True,phase=0.):
    span=set_wall(w,side,cx,cz,floor,hx,hz)
    wall_panels(w,span,warehouse=warehouse_walls,phase=phase)
    # Primary structural I-columns at realistic bay spacing.
    if side=="front":
        # Shutter at left of reference image; no central beam crossing its slats.
        shutter_u=-span+.09+1.27
        roller_shutter(w,shutter_u)
        xcols=[-span+.055,shutter_u+1.46,span*.39,span-.055]
        lights=[span*.69]
    else:
        xcols=np.linspace(-span+.055,span-.055,num=5)
        lights=[-span*.25,span*.25]
    for x in xcols:h_column(w,float(x))
    # Horizontal continuous deep upper beam and trims.
    for zz in (.075,.21):
        chamfer_box(w,"blacksteel",(0,3.20,zz),(2*span,.19,.035),.005)
    chamfer_box(w,"steel",(0,3.20,.143),(2*span,.055,.135),.006)
    # Physical lamp mounting hardware is now appended with its authentic fixture.
    wall_services(w,span,side)

def ceiling_luminaire(w,cx,cz,y,length=2.15):
    """Actual mounting rods and anchor plates, without duplicate lamp housing."""
    for x in (cx-length*.42,cx+length*.42):
        tube_between(w,"steel",(x,y+.024,cz),(x,y+.49,cz),.008,12)
        chamfer_box(w,"blacksteel",(x,y+.032,cz),(.070,.020,.063),.004)
        w.cylinder("silver",x,cz,y+.042,.011,.009,6)
        chamfer_box(w,"steel",(x,y+.47,cz),(.063,.032,.069),.005)
        w.cylinder("silver",x,cz,y+.488,.012,.009,6)

def build_roof(w,cx,cz,floor,hx,hz,*,slab_left_trim=0.,slab_right_trim=0.,fixture_centers=None):
    w.group="ceiling";w.transform=lambda p:np.asarray(p,dtype=float)
    # Solid roof. The reference uses exposed corrugated dark steel and deep trusses.
    y=floor+HEIGHT
    w.box("blacksteel",(cx+(slab_left_trim-slab_right_trim)*.5,y+.055,cz),(2*hx+.28-slab_left_trim-slab_right_trim,.11,2*hz+.28))
    # Corrugated sheeting: triangular ridges running front-to-back;
    # use thin panels below continuous slab, not a transparent open roof.
    for x in np.arange(cx-hx+.06,cx+hx,.115):
        q=float(x)
        a=y-.017;b=y+.009
        for xs,ys,xt,yt in ((q,a,q+.025,b),(q+.025,b,q+.063,b),(q+.063,b,q+.090,a)):
            w.quad("blacksteel",(xs,ys,cz-hz),(xt,yt,cz-hz),(xt,yt,cz+hz),(xs,ys,cz+hz))
    # Thin formed overlapping sheet seams and fixings where metal deck spans
    # meet. The roof remains continuous and the lowest headroom unchanged.
    for z in np.arange(cz-hz+1.85,cz+hz-.3,1.85):
        for xx in np.linspace(cx-hx+.24,cx+hx-.24,7):
            chamfer_box(w,"blacksteel",(float(xx),y-.025,float(z)),(.105,.018,.115),.003)
            for dz in (-.036,.036):
                # Small hex screw heads face the workshop floor.
                w.cylinder("steel",float(xx),float(z)+dz,y-.045,.010,.016,6)
    # Purlins, bolt plates, proper triangular truss web spanning the building.
    for x in np.linspace(cx-hx+.23,cx+hx-.23,7):
        chamfer_box(w,"blacksteel",(float(x),y-.085,cz),(.105,.12,2*hz),.006)
    for z in np.linspace(cz-hz+.18,cz+hz-.18,5):
        z=float(z)
        bottom=y-.42;upper=y-.18
        chamfer_box(w,"blacksteel",(cx,bottom,z),(2*hx,.091,.12),.005)
        chamfer_box(w,"blacksteel",(cx,upper,z),(2*hx,.092,.13),.005)
        xs=np.linspace(cx-hx+.12,cx+hx-.12,13)
        for i,(x0,x1) in enumerate(zip(xs[:-1],xs[1:])):
            tapered_bar(w,"blacksteel",(x0,bottom+.033,z),(x1,upper-.035,z),.055,.048) if i%2==0 else tapered_bar(w,"blacksteel",(x0,upper-.035,z),(x1,bottom+.033,z),.055,.048)
            if i%2==0:tapered_bar(w,"blacksteel",(x0,bottom+.03,z),(x0,upper-.03,z),.035,.046)
        for i,x in enumerate(xs):
            node_y=bottom if i%2==0 else upper
            _truss_node(w,float(x),node_y,z,upper=(i%2==1),terminal=i in (0,len(xs)-1))
        for x in (cx-hx+.17,cx+hx-.17):
            chamfer_box(w,"blacksteel",(x,bottom-.03,z),(.27,.13,.21),.006)
            for dz in (-.067,.067):w.cylinder("silver",x,z+dz,bottom+.036,.012,.018,6)
    # Cable ladder down centre; conduits with mounting clips and a continuous rail.
    for x in (cx-.27,cx+.27):
        chamfer_box(w,"blacksteel",(x,y-.33,cz),(.035,.054,2*hz-.36),.003)
    for z in np.arange(cz-hz+.25,cz+hz-.2,.31):
        chamfer_box(w,"steel",(cx,y-.34,float(z)),(.55,.021,.04),.003)
    for x in (cx-.11,cx+.025,cx+.14):
        tube_between(w,"rubber",(x,y-.298,cz-hz+.15),(x,y-.298,cz+hz-.15),.012,12)
    # Overhead light fixtures arranged in two workshop bays. Long visible diffusers.
    if fixture_centers is None:fixture_centers=[(x,z) for z in (cz-2.35,cz,cz+2.35) for x in (cx-1.58,cx+1.58)]
    # Complete physical suspension/mounts are appended by garage_real_lights.
    # Perimeter beams support both walls and ceiling.
    for x in (cx-hx+.08,cx+hx-.08):
        chamfer_box(w,"blacksteel",(x,y-.18,cz),(.20,.24,2*hz),.008)
    for z in (cz-hz+.10,cz+hz-.10):
        chamfer_box(w,"blacksteel",(cx,y-.18,z),(2*hx,.24,.20),.008)

def build_architecture(workshop,cx,cz,floor,hx,hz,annex=False,lift_count=4,warehouse_walls=True,*,checkpoint=None):
    """Populate a Workshop with all six persistent architectural surfaces."""
    for side in ("back","front","left","right"):
        if annex and side=="left":continue
        if checkpoint is not None:checkpoint("Assembling the "+side+" main wall")
        build_wall(workshop,side,cx,cz,floor,hx,hz,warehouse_walls=warehouse_walls)
    if checkpoint is not None:checkpoint("Assembling the main ceiling")
    build_roof(workshop,cx,cz,floor,hx,hz)
    if annex:
        from garage_annex import build_annex_architecture
        build_annex_architecture(workshop,cx,cz,floor,hx,hz,lift_count,warehouse_walls=warehouse_walls,checkpoint=checkpoint)
    # Subsequent assets can use ordinary world-space coordinates.
    workshop.group="floor";workshop.transform=lambda p:np.asarray(p,dtype=float)
    return workshop.batches
