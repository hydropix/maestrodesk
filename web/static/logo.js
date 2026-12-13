'use strict';
/* Maestro's living logo: a sphere with eyes drawn by a WebGL fragment shader in the header.
   MaestroLogo.set(state) with repos | travaille | taches | attend | erreur; the uniforms glide
   from one state to another (no cut). Without WebGL: /logo.svg. "Reduce animations": a
   still image redrawn at each state change. Paused when the tab is hidden. */
(function () {
  var STATES = {
    repos:     { e: 0,   sp: .12, sat: .08, warm: 0, orb: 0, sq: 0,   cl: 1, wan: 0, dim: .45, err: 0 },
    travaille: { e: 1,   sp: 1.6, sat: 1.15, warm: 0, orb: 0, sq: .45, cl: 0, wan: 1, dim: 1.1, err: 0 },
    taches:    { e: .6,  sp: .8,  sat: 1,   warm: 0, orb: 1, sq: .1,  cl: 0, wan: 0, dim: 1,   err: 0 },
    attend:    { e: .55, sp: .5,  sat: 1.05, warm: 1, orb: 0, sq: 0,  cl: 0, wan: 0, dim: 1.05, err: 0 },
    erreur:    { e: .5,  sp: .3,  sat: 1,   warm: 0, orb: 0, sq: 0,   cl: 1, wan: 0, dim: 1,   err: 1 }
  };
  var SIMPLIFY = .35; // ~60 px: less grain, slightly bigger eyes

  var VS = 'attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}';
  var FS = [
    'precision highp float;',
    'uniform vec4 uR;uniform float uErr,uT,uPh,uE,uSat,uWarm,uOrb,uSq,uCl,uWan,uDim,uSimp,uBlink,uLight;uniform vec2 uLook;',
    'float h21(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}',
    'float vn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h21(i),h21(i+vec2(1.,0.)),f.x),mix(h21(i+vec2(0.,1.)),h21(i+vec2(1.,1.)),f.x),f.y);}',
    'float sdRB(vec2 p,vec2 b){float r=min(b.x,b.y);vec2 q=abs(p)-b+r;return length(max(q,0.))+min(max(q.x,q.y),0.)-r;}',
    'float eyeD(vec2 q,vec2 b,float a){float c=cos(a),s=sin(a);return min(sdRB(mat2(c,-s,s,c)*q,b),sdRB(mat2(c,s,-s,c)*q,b));}',
    'vec3 sat(vec3 c,float s){float l=dot(c,vec3(.299,.587,.114));return mix(vec3(l),c,s);}',
    'void main(){',
    ' vec2 p=(gl_FragCoord.xy-uR.xy)/uR.zw*2.-1.;float px=2./uR.z;float t=uT;',
    ' p.y-=.018*sin(t*2.2)*uWarm;',
    ' p.x+=sin(t*53.)*.008*uErr*smoothstep(.82,1.,fract(t*.45));',
    ' float R=.56*(1.+(.012+.014*uE)*sin(t*1.25));',
    ' float d=length(p);',
    ' vec3 cO=vec3(1.,.43,.15),cV=vec3(.76,.40,.97),cT=vec3(.20,.76,.90);',
    ' vec3 halo=vec3(0.);',
    ' for(int i=0;i<3;i++){',
    '  float fi=float(i);',
    '  vec3 c=i==0?cO:(i==1?cV:cT);',
    '  c=mix(c,vec3(1.,.40+.1*fi,.12+.05*fi),uWarm*.8);',
    '  c=mix(c,vec3(1.,.12+.06*fi,.10)*(1.-.12*fi),uErr);',
    '  float ph=fi*2.094+.75+uPh*(.55+.17*fi)*(i==1?-1.:1.);',
    '  vec2 dir=vec2(cos(ph),sin(ph));',
    '  vec2 q=p-dir*(.04+.03*uE);float dq=length(q);vec2 nq=q/max(dq,1e-4);',
    '  float wob=(vn(nq*1.7+vec2(fi*5.3,uPh*.9+fi*2.))-.5)*(1.-uSimp);',
    '  float rr=R*(1.05+.02*fi)+wob*.075*(.5+uE);',
    '  float sec=.5+.5*dot(nq,dir);sec=sec*sec;',
    '  float w=.03+.035*sec+.02*uE+.03*uSimp;',
    '  float ring=exp(-pow((dq-rr)/w,2.));',
    '  float glow=exp(-max(dq-rr,0.)*(7.-2.*uE+4.*uLight))*step(rr*.9,dq);',
    '  halo+=c*(ring*(.22+.75*sec)+glow*.35*sec)*(.6+.35*uE);',
    ' }',
    ' float pr=fract(t*.5);float prr=R*(1.1+pr*.62);',
    ' halo+=cT*exp(-pow((d-prr)/.018,2.))*(1.-pr)*.8*uOrb;',
    ' float ang=atan(p.y,p.x);',
    ' for(int i=0;i<3;i++){',
    '  float fi=float(i);vec3 c=i==0?cO:(i==1?cV:cT);',
    '  float an=t*1.1+fi*2.094;float rO=R*1.4;',
    '  vec2 sp=rO*vec2(cos(an),sin(an));float ds=length(p-sp);',
    '  float dt=.038+.015*uSimp;',
    '  float dd=smoothstep(dt+px,dt-px,ds);',
    '  float da=mod(an-ang+6.2832,6.2832);',
    '  float tr=exp(-da*2.4)*exp(-pow((d-rO)/(.012+.01*uSimp),2.))*(1.-uSimp*.6);',
    '  halo+=c*(dd*1.3+exp(-ds*16.)*.5+tr*.6)*uOrb;',
    ' }',
    ' float hb=pow(.5+.5*sin(t*3.4),4.);',
    ' halo+=vec3(1.,.13,.08)*exp(-abs(d-R*(1.1+.05*hb))*6.)*(.25+.9*hb)*uErr;',
    ' halo+=cO*exp(-abs(d-R*1.12)*7.)*(.45+.35*sin(t*2.6))*.7*uWarm;',
    ' vec2 n2=p/R;float z=sqrt(max(1.-dot(n2,n2),0.));',
    ' vec3 N=vec3(n2,z);float dif=.5+.5*dot(N,normalize(vec3(-.45,.55,.75)));',
    ' float sw=vn(p*3.+vec2(uPh*.35,-uPh*.25))*(1.-uSimp*.7);',
    ' vec3 core=mix(vec3(.012,.055,.06),vec3(.05,.26,.25),dif*.85+sw*.22);',
    ' core+=vec3(.03,.17,.06)*exp(-dot(p,p)*7.)*(.8+.3*uE);',
    ' core+=halo*pow(1.-z,2.5)*.85;',
    ' core=mix(core,core*vec3(1.25,.92,.78)+vec3(.04,.015,0.),uWarm*.4);',
    ' core=mix(core,vec3(.10,.018,.022)+core*vec3(.5,.15,.15)+vec3(.25,.02,.02)*exp(-dot(p,p)*5.)*(.4+.6*hb),uErr*.85);',
    ' vec2 gp=floor(gl_FragCoord.xy*.75);float gk=t*1.2;float gf=fract(gk);gf=gf*gf*(3.-2.*gf);',
    ' float gr=mix(h21(gp+floor(gk)*vec2(17.,31.)),h21(gp+(floor(gk)+1.)*vec2(17.,31.)),gf);',
    ' core+=(gr-.5)*.03*(1.-uSimp);',
    ' float es=1.+.6*uSimp+.16*uWarm;',
    ' vec2 look=uLook*.075*(1.-.4*uWan)+vec2(sin(t*2.1)*.085+sin(t*5.7)*.015,-.025)*uWan;',
    ' float cl=max(uCl,uBlink);',
    ' vec2 b=mix(mix(vec2(.042,.088),vec2(.058,.016),cl),vec2(.062,.018),uErr)*es;b.y*=1.-.45*uSq*(1.-cl);',
    ' vec2 ec=vec2(0.,.03)+look;float ex=.16*mix(1.,1.12,uSimp);',
    ' float ea=.75*uErr;float de=min(eyeD(p-ec+vec2(ex,0.),b,ea),eyeD(p-ec-vec2(ex,0.),b,ea));',
    ' float eye=smoothstep(px*.9,-px*.9,de);',
    ' core+=vec3(.5,1.,.9)*exp(-max(de,0.)*35.)*.14*(1.-uCl);',
    ' core=mix(core,mix(mix(vec3(1.),vec3(.55,.6,.6),uCl*.8),vec3(1.,.72,.68),uErr),eye);',
    ' vec3 hal=sat(halo,uSat)*uDim;',
    ' vec3 cr=sat(core,mix(uSat,1.,.35))*mix(uDim,1.,.45);',
    ' float inC=smoothstep(R+px*1.2,R-px*1.2,d);',
    ' float edge=smoothstep(1.,.86,max(abs(p.x),abs(p.y)));',
    ' hal=min(hal*edge,vec3(1.));float ha=max(hal.r,max(hal.g,hal.b));',
    // On a light background, an unlit halo (additive gray) disappears: it is painted slate gray, more opaque.
    ' float k=uLight*(1.-clamp(uSat,0.,1.));float hk=min(ha*(1.+2.2*k),1.);',
    ' hal=mix(hal,vec3(.26,.28,.30)*hk,k);ha=mix(ha,hk,k);',
    ' vec3 c=mix(hal,clamp(cr+hal*.15,0.,1.),inC);float A=mix(ha,1.,inC);',
    ' gl_FragColor=vec4(c,A);',
    '}'
  ].join('\n');

  var box, cv, img, gl, U = {}, raf = 0, last = 0, reduce = false;
  var mode = 'repos', cur = Object.assign({}, STATES.repos);
  var t = 0, ph = 0, blink = 0, blinkT = -1, nextBlink = 2.5;
  var mouse = null, lx = 0, ly = 0;

  function fallback() { if (cv) cv.hidden = true; if (img) img.hidden = false; gl = null; }

  function init() {
    box = document.querySelector('.logo');
    if (!box) return;
    box.setAttribute('data-state', mode);
    cv =box.querySelector('canvas'); img = box.querySelector('img');
    try { gl = cv.getContext('webgl', { premultipliedAlpha: true, alpha: true, antialias: false }); } catch (e) { gl = null; }
    if (!gl) return fallback();
    var mk = function (type, src) {
      var s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) { console.error('logo :', gl.getShaderInfoLog(s)); return null; }
      return s;
    };
    var vs = mk(gl.VERTEX_SHADER, VS), fs = mk(gl.FRAGMENT_SHADER, FS), pr = gl.createProgram();
    if (vs && fs) { gl.attachShader(pr, vs); gl.attachShader(pr, fs); gl.linkProgram(pr); }
    if (!vs || !fs || !gl.getProgramParameter(pr, gl.LINK_STATUS)) return fallback();
    gl.useProgram(pr);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    var la = gl.getAttribLocation(pr, 'a'); gl.enableVertexAttribArray(la); gl.vertexAttribPointer(la, 2, gl.FLOAT, false, 0, 0);
    ['uErr', 'uR', 'uT', 'uPh', 'uE', 'uSat', 'uWarm', 'uOrb', 'uSq', 'uCl', 'uWan', 'uDim', 'uSimp', 'uBlink', 'uLight', 'uLook']
      .forEach(function (n) { U[n] = gl.getUniformLocation(pr, n); });
    cv.addEventListener('webglcontextlost', function (e) { e.preventDefault(); cancelAnimationFrame(raf); raf = 0; fallback(); });

    var mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    reduce = mq.matches;
    var onMq = function () { reduce = mq.matches; if (reduce) { cancelAnimationFrame(raf); raf = 0; still(); } else start(); };
    if (mq.addEventListener) mq.addEventListener('change', onMq); else if (mq.addListener) mq.addListener(onMq);
    window.addEventListener('pointermove', function (e) { mouse = { x: e.clientX, y: e.clientY }; }, { passive: true });
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) { cancelAnimationFrame(raf); raf = 0; } else start();
    });
    // The theme changes the ink of the unlit halo: redraw the still image
    new MutationObserver(function () { if (reduce) still(); }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    if (reduce) still(); else start();
  }

  function start() {
    if (!gl || raf || reduce || document.hidden) return;
    last = performance.now();
    raf = requestAnimationFrame(loop);
  }
  function loop(now) {
    var dt = Math.min(.05, Math.max(0, (now - last) / 1000)); last = now;
    step(dt); draw();
    raf = requestAnimationFrame(loop);
  }
  function still() { if (!gl) return; Object.assign(cur, STATES[mode]); t = 2; blink = 0; lx = ly = 0; draw(); }

  function step(dt) {
    var tgt = STATES[mode], k = 1 - Math.exp(-dt * 3.2);
    for (var key in tgt) cur[key] += (tgt[key] - cur[key]) * k;
    t += dt; ph += dt * cur.sp;
    if (t > nextBlink && blinkT < 0) blinkT = 0;
    if (blinkT >= 0) {
      blinkT += dt; var x = blinkT / .17;
      blink = x < 1 ? 1 - Math.abs(x * 2 - 1) : 0;
      if (x >= 1) { blinkT = -1; blink = 0; nextBlink = t + (Math.random() < .2 ? .25 : 2.8 + Math.random() * 3.5); }
    }
    // The eyes follow the mouse; without a mouse, they wander gently. While waiting, they look at you.
    var r = box.getBoundingClientRect(), tx = Math.sin(t * .37) * .35, ty = Math.sin(t * .23) * .25;
    if (mouse) {
      var div = Math.max(260, r.width * 1.1);
      tx = (mouse.x - (r.left + r.width / 2)) / div; ty = -(mouse.y - (r.top + r.height / 2)) / div;
      var L = Math.hypot(tx, ty); if (L > 1) { tx /= L; ty /= L; }
    }
    var g = 1 - .55 * cur.warm;
    lx += (tx * g - lx) * .12; ly += (ty * g - ly) * .12;
  }

  function draw() {
    var r = box.getBoundingClientRect();
    if (!r.width) return;
    var dpr = window.devicePixelRatio || 1;
    var W = Math.max(16, Math.min(256, Math.round(r.width * dpr))), H = Math.max(16, Math.min(256, Math.round(r.height * dpr)));
    if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
    gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    var c = cur;
    gl.uniform4f(U.uR, 0, 0, W, H);
    gl.uniform1f(U.uT, t); gl.uniform1f(U.uPh, ph); gl.uniform1f(U.uE, c.e); gl.uniform1f(U.uSat, c.sat);
    gl.uniform1f(U.uWarm, c.warm); gl.uniform1f(U.uOrb, c.orb); gl.uniform1f(U.uSq, c.sq); gl.uniform1f(U.uCl, c.cl);
    gl.uniform1f(U.uWan, c.wan); gl.uniform1f(U.uErr, c.err); gl.uniform1f(U.uDim, c.dim); gl.uniform1f(U.uBlink, blink);
    gl.uniform1f(U.uSimp, SIMPLIFY);
    gl.uniform1f(U.uLight, document.documentElement.getAttribute('data-theme') === 'light' ? 1 : 0);
    gl.uniform2f(U.uLook, lx, ly);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  window.MaestroLogo = {
    set: function (m) {
      if (!STATES[m] || m === mode) return;
      mode = m;
      if (box) box.setAttribute('data-state', m);
      if (reduce) still();
    }
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
