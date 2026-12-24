"""Optional attached four-bay garage parking extension, physical metre coordinates."""
import numpy as np
from garage_architecture import (HEIGHT,build_wall,build_roof,set_wall,wall_panels,h_column,chamfer_box,wall_light,wall_services,tube_between)
WIDTH=14.
def width(lift_count=4):
    n=int(lift_count)
    if n!=lift_count or not 4<=n<=8:raise ValueError("Parking wing supports 4 to 8 lifts")
    return .4+3.4*n
def bounds(cx,cz,hx=3.65,hz=4.25,lift_count=4):
    return (cx-hx-width(lift_count),cx+hx,cz-hz,cz+hz)
def lift_placements(cx,cz,floor,hx=3.65,lift_count=4):
    width(lift_count)
    return tuple((cx-hx-1.9-i*3.4,floor,cz+1.55,0.) for i in range(lift_count))
def parking_slots(cx,cz,floor,hx=3.65,lift_count=4):
    # Actual deck width 1.966, length 3.524, cylinder underside 1.082m.
    return tuple(dict(x=x,z=z,y=y+dy,width=1.90,length=3.50,height=h,orientation=0) for x,y,z,_ in lift_placements(cx,cz,floor,hx,lift_count) for dy,h in ((0.,1.05),(1.319,1.50)))
def lamp_centers(cx,cz,hx,lift_count=4):
    return [(x,cz+dz) for x,_,_,_ in lift_placements(cx,cz,0.,hx,lift_count) for dz in (-2.35,2.35)]
def wall_lamp_us(side,span=WIDTH*.5,lift_count=4):
    return tuple(3.4*(i-(lift_count-1)*.5) for i in range(lift_count)) if side in ("front","back") else (-span*.25,span*.25)
def _extension_wall(w,side,cx,cz,floor,hx,hz,lift_count=4,warehouse_walls=True,phase=0.):
    span=set_wall(w,side,cx,cz,floor,hx,hz)
    wall_panels(w,span,warehouse=warehouse_walls,phase=phase)
    cols=np.linspace(-span+.055,span-.055,lift_count+1)
    cols=cols[1:] if side=="front" else cols[:-1]
    for u in cols:h_column(w,float(u))
    for d in (.075,.21):chamfer_box(w,"blacksteel",(0,3.20,d),(2*span,.19,.035),.005)
    chamfer_box(w,"steel",(0,3.20,.143),(2*span,.055,.135),.006)
    # Authentic fixture module now supplies its own detailed wall mounts.
    wall_services(w,span,side)
def build_annex_architecture(w,cx,cz,floor,hx,hz,lift_count=4,warehouse_walls=True,*,checkpoint=None):
    total=width(lift_count);ac=cx-hx-total*.5;ah=total*.5
    if checkpoint is not None:checkpoint("Assembling the parking front wall")
    _extension_wall(w,"front",ac,cz,floor,ah,hz,lift_count,warehouse_walls=warehouse_walls,phase=ac-cx)
    if checkpoint is not None:checkpoint("Assembling the parking rear wall")
    _extension_wall(w,"back",ac,cz,floor,ah,hz,lift_count,warehouse_walls=warehouse_walls,phase=cx-ac)
    if checkpoint is not None:checkpoint("Assembling the parking end wall")
    build_wall(w,"left",ac,cz,floor,ah,hz,warehouse_walls=warehouse_walls)
    lamps=lamp_centers(cx,cz,hx,lift_count)
    # Preserve original 2 x 7m spans; each new pair extends by 6.8m (final
    # single bay by 3.4m). Structural intermediate portal beams join spans.
    spans=[7.,7.];extras=lift_count-4
    while extras:
        count=min(2,extras);spans.append(3.4*count);extras-=count
    edge=cx-hx;joins=[]
    for i,span in enumerate(spans):
        center=edge-span*.5;f=[p for p in lamps if edge-span < p[0] < edge]
        if checkpoint is not None:checkpoint("Assembling the next parking ceiling segment")
        build_roof(w,center,cz,floor,span*.5,hz,slab_right_trim=.28,fixture_centers=f)
        edge-=span
        if i<len(spans)-1:joins.append(edge)
    w.group="ceiling";w.transform=lambda p:np.asarray(p,dtype=float)
    for join in joins:chamfer_box(w,"blacksteel",(join,floor+3.12,cz),(.22,.31,2*hz-.14),.008)
    # Detailed cabinets/workstations and licensed coilovers are appended separately.
    return w.batches

def _coilover_pair(w,x,y,z):
    from math import sin,cos,pi
    # Narrow triangular parts stand, keeps detached struts off dirty floor.
    chamfer_box(w,"blacksteel",(x,y+.017,z),(.50,.034,.37),.005)
    for sx in (-1.,1.):
        tube_between(w,"blacksteel",(x+sx*.23,y+.04,z-.15),(x+sx*.23,y+.18,z),.018,10)
        tube_between(w,"blacksteel",(x+sx*.23,y+.04,z+.15),(x+sx*.23,y+.18,z),.018,10)
    tube_between(w,"steel",(x-.23,y+.18,z),(x+.23,y+.18,z),.018,14)
    for dx in (-.125,.125):
        xx=x+dx;zz=z;yy=y+.035
        # Lower machined fork, bolt through bushing, shock body and chrome rod.
        for d in (-.034,.034):chamfer_box(w,"steel",(xx+d,yy+.04,zz),(.023,.08,.075),.006)
        tube_between(w,"rubber",(xx-.035,yy+.039,zz),(xx+.035,yy+.039,zz),.026,20)
        tube_between(w,"silver",(xx-.047,yy+.039,zz),(xx+.047,yy+.039,zz),.010,16)
        w.cylinder("blacksteel",xx,zz,yy+.07,.031,.40,32)
        w.cylinder("silver",xx,zz,yy+.35,.017,.315,32)
        w.cylinder("steel",xx,zz,yy+.14,.041,.19,32)
        for h in np.arange(.148,.327,.006):w.cylinder("silver",xx,zz,yy+float(h),.042,.002,32)
        # Machined locknut, coil lower seat, spring upper seat and top plate.
        for h,r,th in ((.17,.069,.022),(.194,.065,.017),(.575,.068,.021),(.605,.076,.018)):
            w.cylinder("steel",xx,zz,yy+h,r,th,32)
        # Continuous helical spring with stable analytic cross section normals.
        turns=7.25;ny=round(turns*28);radius=.059;wire=.0098
        def p(t,a):
            radial=np.array((cos(t),0.,sin(t)));vertical=np.array((0.,1.,0.));center=np.array([xx,yy+.208+.357*t/(2*pi*turns),zz])+radius*radial
            return center+wire*(cos(a)*radial+sin(a)*vertical)
        for j in range(ny):
            t0=j*2*pi*turns/ny;t1=(j+1)*2*pi*turns/ny
            for k in range(10):
                a0=k*2*pi/10;a1=(k+1)*2*pi/10
                w.quad("blacksteel",p(t0,a0),p(t0,a1),p(t1,a1),p(t1,a0))
        w.cylinder("rubber",xx,zz,yy+.43,.026,.127,24)
        for h in np.arange(.44,.55,.018):w.cylinder("blacksteel",xx,zz,yy+float(h),.029,.004,28)
        w.cylinder("rubber",xx,zz,yy+.624,.048,.027,28)
        w.cylinder("silver",xx,zz,yy+.652,.025,.020,12)
        for j in range(3):
            a=j*2*pi/3;px=xx+.051*cos(a);pz=zz+.051*sin(a);w.cylinder("silver",px,pz,yy+.626,.007,.028,10)
            w.cylinder("steel",px,pz,yy+.641,.012,.007,6)

def _rolling_cabinet(w,x,y,z,width,drawers):
    depth=.53;front=z+depth*.5
    def b(mat,xx,yy,zz,size,bev=.005):chamfer_box(w,mat,(x+xx,y+yy,z+zz),size,bev)
    # Heavy welded cabinet shell, removable rubber worktop pad, lip/trims.
    b("blacksteel",0,.585,0,(width,.89,depth),.014)
    b("steel",0,1.025,0,(width+.035,.045,depth+.035),.008)
    b("rubber",0,1.054,0,(width-.026,.018,depth-.026),.007)
    b("blacksteel",0,.126,0,(width+.023,.065,depth+.018),.009)
    # Distinct pull-out drawer steel fronts, separate dark gaps, handle rails
    # and genuine round locks. Top two shallow drawers; deeper bottom drawers.
    y0=.198;h=.116 if drawers==7 else .136
    for i in range(drawers):
        yy=y0+h*(i+.5)
        b("blacksteel",0,yy,.271,(width-.048,h-.011,.027),.004)
        b("steel",0,yy+h*.21,.294,(width-.088,.025,.020),.004)
        b("blacksteel",0,yy+h*.17,.305,(width-.108,.010,.011),.002)
        for s in (-1,1):b("silver",s*(width*.5-.055),yy+h*.21,.3,(.015,.022,.008),.002)
    tube_between(w,"silver",(x+width*.4,y+.973,front),(x+width*.4,y+.973,front+.015),.014,14)
    # Round chromed side handle with mounting brackets.
    ss=x+width*.5+.035
    tube_between(w,"silver",(ss,y+.883,z-.18),(ss,y+.883,z+.18),.014,14)
    for dz in (-.18,.18):tube_between(w,"silver",(x+width*.5,y+.883,z+dz),(ss,y+.883,z+dz),.012,14)
    for xx in (-width*.40,width*.40):
        for zz in (-.18,.18):
            # Individual caster assembly: steel mounting plate, rotating fork,
            # wheel tread and hubs, pin/bolt, locking pedal.
            b("steel",xx,.139,zz,(.103,.023,.095),.004)
            tube_between(w,"silver",(x+xx,y+.114,z+zz),(x+xx,y+.145,z+zz),.026,14)
            for dx in (-.034,.034):b("steel",xx+dx,.080,zz,(.013,.11,.085),.003)
            tube_between(w,"rubber",(x+xx-.027,y+.059,z+zz),(x+xx+.027,y+.059,z+zz),.059,32)
            tube_between(w,"steel",(x+xx-.034,y+.059,z+zz),(x+xx+.034,y+.059,z+zz),.034,20)
            tube_between(w,"silver",(x+xx-.042,y+.059,z+zz),(x+xx+.042,y+.059,z+zz),.011,12)
            b("blacksteel",xx,.113,zz+.055,(.065,.018,.062),.004)

def build_annex_floor(w,cx,cz,top,hx,hz,lift_count=4):
    from garage_floor import FLOOR_DROP
    floor=top-FLOOR_DROP;edge=cx-hx;total=width(lift_count)
    # Main slab overhang ends at edge-.18. Exact shared edge, no z-fighting.
    x0=edge-total-.18;x1=edge-.18;z0=cz-hz-.18;z1=cz+hz+.18
    w.group="floor";w.transform=lambda p:np.asarray(p,dtype=float)
    w.box("floor_joint",((x0+x1)*.5,floor-.047,cz),(x1-x0,.09,z1-z0))
    w.quad("floor_slab",(x0,floor,z0),(x0,floor,z1),(x1,floor,z1),(x1,floor,z0))
    for x in np.arange(edge-1.56,edge-total,-1.56):w.box("floor_joint",(float(x),floor+.00035,cz),(.0065,.0007,2*hz-.02))
    for z in np.arange(cz-3.13,cz+3.14,2.08):w.box("floor_joint",((x0+x1)*.5,floor+.00036,float(z)),(x1-x0-.02,.0007,.0065))
    return w.batches
