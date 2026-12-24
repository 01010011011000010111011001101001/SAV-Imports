"""Compatibility-profile shaders for the Studio preview. All shading is linear."""

VERTEX = """#version 120
varying vec3 N, P;
varying vec4 T, colour;
varying vec2 uv0, uv1, uv2, uv3;
void main(){
    gl_Position=ftransform();
    N=gl_NormalMatrix*gl_Normal;
    P=vec3(gl_ModelViewMatrix*gl_Vertex);
    T=vec4(gl_NormalMatrix*gl_MultiTexCoord4.xyz,gl_MultiTexCoord4.w);
    colour=gl_Color;
    uv0=gl_MultiTexCoord0.xy;
    uv1=gl_MultiTexCoord1.xy;
    uv2=gl_MultiTexCoord2.xy;
    uv3=gl_MultiTexCoord3.xy;
}
"""

FRAGMENT = """#version 120
varying vec3 N, P;
varying vec4 T, colour;
varying vec2 uv0, uv1, uv2, uv3;
uniform sampler2D albedoMap, normalMap, packedMap, glowMap;
uniform vec4 tint, maps, surface;
uniform vec3 emission;
uniform float normalScale, cutoff, opacity, daylight;
uniform bool selected, perspective, unlit;
uniform int mode;

vec3 srgb(vec3 x){
    x=max(vec3(0.),x);
    return mix(12.92*x,1.055*pow(x,vec3(1./2.4))-.055,step(vec3(.0031308),x));
}

vec3 mappedNormal(vec3 n){
    vec3 dp=dFdx(P), dq=dFdy(P);
    vec2 du=dFdx(uv1), dv=dFdy(uv1);
    float det=du.x*dv.y-du.y*dv.x;
    vec3 t=T.xyz;
    float hand=T.w;
    if(abs(hand)<.5){
        if(abs(det)<1.e-12) return n;
        t=(dp*dv.y-dq*du.y)/det;
        hand=sign(dot(cross(n,t),(dq*du.x-dp*dv.x)/det));
    }
    t-=n*dot(n,t);
    if(dot(t,t)<1.e-15) return n;
    t=normalize(t);
    vec3 m=texture2D(normalMap,uv1).xyz*2.-1.;
    return normalize(n*m.z+(t*m.x+cross(n,t)*hand*m.y)*normalScale);
}

// Broad ceiling, horizon and two vertical softboxes in view space.
vec3 studio(vec3 r,float rough){
    float blur=rough*rough;
    float sky=smoothstep(-.18-blur,.2+blur,r.y);
    float strip=abs(r.y-.55);
    float box=abs(abs(r.x)-.78);
    float lights=1.5*(1.-smoothstep(.04,.09+.48*blur,strip))
                +1.25*(1.-smoothstep(.025,.075+.38*blur,box))*sky;
    return mix(vec3(.095,.105,.12),vec3(.69,.73,.77),sky)+lights*(1.-blur);
}
void main(){
    if(mode==3){gl_FragColor=tint;return;}
    if(mode==2){gl_FragColor=vec4(selected?vec3(.28,1.,.84):vec3(.68,.77,.82),opacity);return;}
    vec3 n=normalize(N);
    if(mode==0 && maps.y>.5) n=mappedNormal(n);
    if(!gl_FrontFacing) n=-n;
    vec3 eye=perspective?normalize(vec3(0.,0.,6.)-P):vec3(0.,0.,1.);
    vec4 base=tint*colour;
    float metal=surface.x, rough=surface.y;
    vec3 glow=emission;
    if(mode==1){
        base=vec4(.42,.44,.47,1.);
        metal=0.; rough=.76; glow=vec3(0.);
    }else{
        if(maps.x>.5) base*=texture2D(albedoMap,uv0);
        if(maps.z>.5){
            vec4 packedValues=texture2D(packedMap,uv2);
            metal*=packedValues.b;
            rough*=packedValues.g;
        }
        if(maps.w>.5) glow*=texture2D(glowMap,uv3).rgb;
        if(cutoff>=0. && base.a<cutoff) discard;
    }
    if(selected) base.rgb=mix(base.rgb,vec3(.03,.72,.56),.48);
    rough=clamp(rough,.045,1.);
    vec3 r=reflect(-eye,n);
    float edge=pow(1.-max(0.,dot(n,eye)),5.);
    vec3 f0=mix(vec3(.04*(mode==1?1.:surface.z)),base.rgb,metal);
    vec3 f=mix(f0,max(f0,vec3(1.-rough)),edge);
    float diff=.32+.23*n.y+.59*max(dot(n,normalize(vec3(.46,.79,.52))),0.);
    vec3 lit=base.rgb*diff*(1.-metal)*(1.-f)+studio(r,rough)*f;
    if(mode==0){
        lit+=surface.w*(.035+.15*edge)*studio(r,.16);
        if(unlit) lit=base.rgb;
    }
    vec3 c=lit*daylight+glow;
    // Shoulder for bright paint, softboxes and emissive highlights.
    vec3 high=max(c-.75,0.);
    c=min(c,vec3(.75))+high/(1.+4.*high);
    float alpha=opacity<0.?base.a:opacity;
    gl_FragColor=vec4(srgb(c),alpha);
}
"""
