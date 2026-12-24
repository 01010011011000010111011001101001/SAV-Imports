-- SAV Imports procedural motion and orientation helpers; no game data.
local function R(x,y,z)
    local a,b,c=math.rad(x),math.rad(y),math.rad(z)
    local sx,cx,sy,cy,sz,cz=math.sin(a),math.cos(a),math.sin(b),math.cos(b),math.sin(c),math.cos(c)
    return {cz*cy,cz*sy*sx-sz*cx,cz*sy*cx+sz*sx,sz*cy,sz*sy*sx+cz*cx,sz*sy*cx-cz*sx,-sy,cy*sx,cy*cx}
end
local function mul(a,b)
    local q={}
    for i=0,2 do for j=1,3 do q[i*3+j]=a[i*3+1]*b[j]+a[i*3+2]*b[3+j]+a[i*3+3]*b[6+j] end end
    return q
end
local function finite(x) return type(x)=='number' and x==x and math.abs(x)<1e6 end
local atan2=ATAN2


local permutations={{1,2,3},{1,3,2},{2,1,3},{2,3,1},{3,1,2},{3,2,1}}
local function axisR(a,t)
    local c,s=math.cos(t),math.sin(t)
    if a==1 then return {1,0,0,0,c,-s,0,s,c} end
    if a==2 then return {c,0,s,0,1,0,-s,0,c} end
    return {c,-s,0,s,c,0,0,0,1}
end
local function poseFrom(cfg,values)
    local v={}
    for i=1,3 do v[cfg.map[i]]=values[i]*cfg.scale*cfg.sign[i] end
    local i,j,k=cfg.order[1],cfg.order[2],cfg.order[3]
    return mul(mul(axisR(k,v[k]),axisR(j,v[j])),axisR(i,v[i]))
end
local function rotError(a,b)
    local e=0; for i=1,9 do e=e+(a[i]-b[i])^2 end;return e
end
local function coordinates(C,handle,x,y,z)
    local p,q,r=C("ENTITY::GET_OFFSET_FROM_ENTITY_IN_WORLD_COORDS","h,v3->v3",handle,x,y,z)
    if finite(p) and finite(q) and finite(r) then return {p,q,r} end
end
local function unit(v)
    local n=math.sqrt(v[1]^2+v[2]^2+v[3]^2)
    if n<.1 then return end
    return {v[1]/n,v[2]/n,v[3]/n}
end
local function basis(C,handle)
    local o=coordinates(C,handle,0,0,0)
    if not o then return end
    local function along(x,y,z)
        local a=coordinates(C,handle,x,y,z)
        if a then return unit({a[1]-o[1],a[2]-o[2],a[3]-o[3]}) end
    end
    local a,b,c=along(1,0,0),along(0,1,0),along(0,0,1)
    if not (a and b and c) then return end
    return {a[1],b[1],c[1],a[2],b[2],c[2],a[3],b[3],c[3]},o
end
local function framePoint(o,r,x,y,z)
    return {o[1]+r[1]*x+r[2]*y+r[3]*z,
            o[2]+r[4]*x+r[5]*y+r[6]*z,
            o[3]+r[7]*x+r[8]*y+r[9]*z}
end
local function toNative(cfg,b)
    local i,j,k=cfg.order[1],cfg.order[2],cfg.order[3]
    local parity=(j==(i%3)+1) and 1 or -1
    local function m(row,col) return b[(row-1)*3+col] end
    local cy=math.sqrt(m(i,i)^2+m(j,i)^2)
    local v={}
    if cy>1e-6 then
        v[i]=atan2(m(k,j),m(k,k))*parity
        v[k]=atan2(m(j,i),m(i,i))*parity
    else
        v[i]=atan2(-m(j,k),m(j,j))*parity
        v[k]=0
    end
    v[j]=atan2(-m(k,i),cy)*parity
    return v[cfg.map[1]]/cfg.scale*cfg.sign[1],v[cfg.map[2]]/cfg.scale*cfg.sign[2],v[cfg.map[3]]/cfg.scale*cfg.sign[3]
end
local calA,calB={21,-35,47},{-38,51,13}
local function setRaw(C,h,v)
    C("ENTITY::SET_ENTITY_ROTATION","h,v3,i32,b->",h,v[1],v[2],v[3],2,true)
end
local function calibrate(C,state,h)
    if state.calibration then return true end
    if not state.calMeasure then
        state.calMeasure=1;setRaw(C,h,calA);return nil
    end
    local actual=basis(C,h)
    if not actual then return false end
    if state.calMeasure==1 then
        state.calFirst=actual;state.calMeasure=2;setRaw(C,h,calB);return nil
    end
    local best,err=nil,math.huge
    for _,scale in ipairs({PI/180,1}) do
        for _,order in ipairs(permutations) do
            for _,map in ipairs(permutations) do
                for _,x in ipairs({1,-1}) do for _,y in ipairs({1,-1}) do for _,z in ipairs({1,-1}) do
                    local cfg={order=order,map=map,scale=scale,sign={x,y,z}}
                    local e=rotError(poseFrom(cfg,calA),state.calFirst)+rotError(poseFrom(cfg,calB),actual)
                    if e<err then best=cfg;err=e end
                end end end
            end
        end
    end
    if err>.010 then return false end
    local x,y,z=toNative(best,actual)
    if rotError(poseFrom(best,{x,y,z}),actual)>.008 then return false end
    state.calibration=best
    return true
end


-- ATTACHMENT SECTION
local function nativeRoadPart(q,h,base,origin,xyz,pose,wanted)
    if not q.roadLinks then
        if not wanted then return false end
        q.roadLinks={}
    end
    local r=q.roadLinks[h]
    local function detach()
        if not r or not r.bound then return true end
        local ok=pcall(vise.native.call,"ENTITY::DETACH_ENTITY","h,b,b->",h,false,false)
        if not ok or C("ENTITY::IS_ENTITY_ATTACHED_TO_ENTITY","h,h->b",h,q.car)==true then return false end
        freeze(h,true)
        return true
    end
    if not wanted then
        if not detach() then return true end
        q.roadLinks[h]=nil
        return false
    end
    if r and r.bound and q.roadCheck then
        local still=C("ENTITY::IS_ENTITY_ATTACHED_TO_ENTITY","h,h->b",h,q.car)
        -- A failed query is not evidence that the object detached.
        if still==false then q.roadLinks[h]=nil;r=nil end
    end
    if r and not r.bound and not q.roadCheck then return false end
    local dx,dy,dz=xyz[1]-origin[1],xyz[2]-origin[2],xyz[3]-origin[3]
    local x=dx*base[1]+dy*base[4]+dz*base[7]
    local y=dx*base[2]+dy*base[5]+dz*base[8]
    local z=dx*base[3]+dy*base[6]+dz*base[9]
    local inv={base[1],base[4],base[7],base[2],base[5],base[8],base[3],base[6],base[9]}
    local rel=mul(inv,pose)
    if r and r.bound and math.abs(x-r.x)+math.abs(y-r.y)+math.abs(z-r.z)<.0008
        and rotError(rel,r.rel)<.00008 then return true end
    if not (r and r.bound) then freeze(h,false) end
    local rx,ry,rz=toNative(q.calibration,rel)
    local ok=pcall(vise.native.call,"ENTITY::ATTACH_ENTITY_TO_ENTITY","h,h,i32,v3,v3,b,b,b,b,i32->",
        h,q.car,-1,x,y,z,rx,ry,rz,false,false,false,false,2)
    local bound=ok and (r and r.bound and not q.roadCheck or C("ENTITY::IS_ENTITY_ATTACHED_TO_ENTITY","h,h->b",h,q.car)==true)
    if bound then
        q.roadLinks[h]={bound=true,x=x,y=y,z=z,rel=rel}
        return true
    end
    if r and r.bound then
        local still=C("ENTITY::IS_ENTITY_ATTACHED_TO_ENTITY","h,h->b",h,q.car)
        if still~=false then
            -- Keep last known local transform; retry the desired animation pose
            -- next frame rather than detaching and teleporting at speed.
            return true
        end
    end
    freeze(h,true)
    q.roadLinks[h]={bound=false}
    return false
end




