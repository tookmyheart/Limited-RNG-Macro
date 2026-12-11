/* awaken() eye background - the ASCII eye from awaken.py, drawn on the GPU.

   Pass 1 works out every character cell (glyph + colour) at grid resolution.
   Pass 2 stamps the glyphs at full resolution and adds the glow from a mipmapped light texture.
   Falls back to the old CSS background if WebGL2 is not available.
   "Reduce motion" (body.still) freezes it on one calm frame. */
(function () {
  const canvas = document.getElementById("eyebg");
  if (!canvas) return;
  const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, premultipliedAlpha: false });
  if (!gl) return;
  document.body.classList.add("eye-on");

  const CELL_W = 4, CELL_H = 7;      // css px per character, like awaken.py
  const LOOP = 10.4;
  const FPS = 30;
  const RAMP_SRC = " .`-:=+*%#@";

  // ------------------------------------------------------------------ timeline (same as awaken.py)
  const sm = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
  const easeOutBack = x => { const c = 1.5; return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2; };
  const GAZE = [[0, 0, 0], [2.2, 0, 0], [2.6, -0.06, 0.012], [3.4, 0.07, -0.01], [4.1, 0, 0],
                [5.6, 0.045, 0.012], [6.3, -0.035, 0], [7.0, 0, 0], [99, 0, 0]];
  function gaze(t) {
    let gx = 0, gy = 0;
    for (let i = 0; i < GAZE.length - 1; i++) {
      const [t0, x0, y0] = GAZE[i], [t1, x1, y1] = GAZE[i + 1];
      if (t >= t0 && t < t1) { const k = sm(t1 - 0.16, t1, t); gx = x0 + (x1 - x0) * k; gy = y0 + (y1 - y0) * k; break; }
    }
    return [gx + 0.004 * Math.sin(t * 37), gy + 0.004 * Math.cos(t * 29)];
  }
  function timeline(t) {
    const s = {};
    s.line = sm(0, 0.75, t);
    let o = t < 0.75 ? 0 : t < 1.75 ? easeOutBack((t - 0.75) / 1.0) : 1;
    o *= 1 + 0.08 * sm(5.0, 5.4, t) * (1 - sm(7.0, 7.4, t));
    const q = t - 4.25;
    if (q > 0 && q < 0.6) o *= 1 - 0.72 * Math.sin(Math.PI * q / 0.6);
    o *= 1 - sm(7.45, 8.05, t);
    s.open = o;
    s.tomoe = sm(2.0, 2.8, t);
    s.ring = sm(1.9, 2.5, t);
    s.spin = t < 2 ? 0 : (t - 2) * 2.0 + Math.max(0, t - 4.7) ** 2 * 0.9;
    s.purple = Math.max(sm(3.0, 3.15, t) * (1 - sm(3.5, 3.9, t)), sm(4.2, 4.3, t) * (1 - sm(4.65, 4.95, t)));
    s.flame = sm(4.55, 5.1, t) * (1 - sm(7.2, 7.7, t));
    s.orange = sm(3.0, 4.2, t) * (1 - sm(7.5, 7.9, t));
    s.glitch = Math.max(sm(4.2, 4.35, t) * (1 - sm(4.6, 5.0, t)), sm(7.4, 7.5, t) * (1 - sm(7.7, 8.0, t)),
                        0.5 * sm(3.0, 3.05, t) * (1 - sm(3.15, 3.3, t)));
    s.dissolve = sm(8.15, 9.2, t);
    s.fade = 1 - sm(9.2, 9.7, t);
    s.pupil = 0.21 + 0.015 * Math.sin(t * 1.7) - 0.03 * s.flame;
    return s;
  }

  // ------------------------------------------------------------------ shaders
  const VS = `#version 300 es
  in vec2 p; void main(){ gl_Position = vec4(p, 0., 1.); }`;

  const CELL_FS = `#version 300 es
  precision highp float;
  uniform vec2 uGrid, uPx, uCell, uGaze;
  uniform float uT, uOpen, uTomoe, uRing, uSpin, uPurple, uFlame, uOrange, uGlitch, uDissolve, uFade, uPupil, uLine;
  uniform float uEq, uDash, uN;
  layout(location=0) out vec4 oCell;
  layout(location=1) out vec4 oLight;
  const float PI = 3.14159265;

  float sm(float a, float b, float x){ float t = clamp((x - a) / (b - a), 0., 1.); return t * t * (3. - 2. * t); }
  float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
  float vnoise(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f * f * (3. - 2. * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y); }
  float vnoiseP(vec2 p, float per){ vec2 i = floor(p), f = fract(p); vec2 u = f * f * (3. - 2. * f);
    float a0 = mod(i.x, per), a1 = mod(i.x + 1., per);
    return mix(mix(hash(vec2(a0, i.y)), hash(vec2(a1, i.y)), u.x), mix(hash(vec2(a0, i.y + 1.)), hash(vec2(a1, i.y + 1.)), u.x), u.y); }
  float fbm(vec2 p){ return .55 * vnoise(p) + .3 * vnoise(p * 2.07 + vec2(5.1, 0.)) + .15 * vnoise(p * 4.3 + vec2(0., 9.7)); }
  float wrapA(float a){ return mod(a + PI, 2. * PI) - PI; }

  float B; vec3 col; float force;
  void paint(float b, vec3 c, float g){ if (b > B) { B = b; col = c; force = g; } }

  void main(){
    float c = floor(gl_FragCoord.x), r = uGrid.y - 1. - floor(gl_FragCoord.y);
    if (uGlitch > 0.) {
      float seed = floor(uT * 24.);
      if (hash(vec2(r, seed)) < uGlitch * .45) c = mod(c - floor((hash(vec2(r * 3.1, seed + .5)) - .5) * 30. * uGlitch), uGrid.x);
    }
    float A = min(uPx.x * .43, uPx.y * .78);
    float U = ((c + .5) * uCell.x - uPx.x * .5) / A;
    float V = ((r + .5) * uCell.y - uPx.y * .64) / A;
    B = 0.; col = vec3(0.); force = -1.;

    // eyelids: asymmetric almond
    float p = (clamp(U, -1., 1.) + 1.) * .5;
    float base = .015 + .065 * p;
    float up = pow(max(sin(PI * pow(p, .86)), 0.), .72);
    float lo = pow(max(sin(PI * pow(p, 1.22)), 0.), 1.25);
    bool inU = abs(U) <= 1.;
    float yu = base - uOpen * .6 * up, yl = base + uOpen * .23 * lo;
    float reveal = uLine < 1. ? sm(uLine * 1.12 - .12, uLine * 1.12, 1. - abs(U)) : 1.;
    bool broken = uDissolve > 0. && hash(vec2(c * 1.7, r + floor(uT * 14.))) < uDissolve * 1.3;
    vec3 lid = vec3(238. - 60. * uPurple, 238. - 100. * uPurple, 255.) / 255.;

    // flames above the lid
    if (uFlame > 0.) {
      float above = yu - .03 - V;
      if (above > 0. && above < .95 && abs(U) < 1.18) {
        float n1 = fbm(vec2(U * 5., V * 4. + uT * 2.9));
        float n2 = vnoise(vec2(U * 9. + 3., V * 19. + uT * 5.5));
        float streak = .55 + .45 * vnoise(vec2(V * 55., uT * 3.));
        float tong = pow(abs(sin(U * 6.3 + vnoise(vec2(U * 2., uT * .8)) * 4.)), 1.5);
        float fl = (n1 * 2. + n2 * .45 - .8 - above * 1.7) * (.55 + .45 * tong) * streak;
        fl = clamp(fl * uFlame * 2.4 * (1. - .6 * abs(U)), 0., 1.);
        paint(fl, mix(vec3(1., .09, .14), vec3(.95, .16, .78), sm(0., .55, above)), -1.);
      }
    }

    // crease + upper lashes
    if (uOpen > .15 && inU) {
      float creaseY = base - uOpen * .6 * up - .1 * up * min(1., uOpen);
      paint(sm(.016, 0., abs(V - creaseY)) * .28 * sm(.95, .55, abs(U)) * min(1., uOpen * 1.3) * reveal, lid * .8, -1.);
      float ab = yu - .035 - V;
      float len = .075 * pow(up, .35) * (.5 + .5 * sm(-.7, .6, U));
      float ph = U * 62. - ab * (18. + 30. * clamp(U + .4, 0., 1.4));
      if (fract(ph) < .24 && ab > 0. && ab < len && U > -.75)
        paint(.62 * (1. - ab / max(len, 1e-6)) * min(1., uOpen * 1.5) * reveal, lid, -1.);
    }

    // upper lid band: thick bright dashes
    float th = .022 + .022 * sqrt(up) * min(1., uOpen + .3);
    if (V > yu - th && V <= yu + .004 && inU && !broken) {
      float dash = mod(c, 8.) > 6.5 ? .5 : 1.;
      paint(.98 * dash * (1. - .55 * sm(.8, 1., abs(U))) * reveal, lid, uEq);
    }

    // lower lid: waterline glint + soft lashes
    if (uOpen > .03 && inU) {
      float d = V - yl;
      if (!broken) paint(sm(.016, 0., abs(d - .006)) * .9 * (1. - .6 * sm(.7, 1., abs(U))) * reveal, vec3(.82, .8, .86), uDash);
      float ph2 = U * 70. + d * 25.;
      if (fract(ph2) < .2 && d > .012 && d < .04 * sqrt(lo) && U > -.6) paint(.22 * min(1., uOpen * 1.5), vec3(.75, .72, .8), -1.);
    }

    // the eyeball
    if (uOpen > .01 && V > yu + .004 && V < yl && inU) {
      float depth = clamp((V - yu) / max(yl - yu, 1e-4), 0., 1.);
      float ix = uGaze.x, iy = -.045 + uGaze.y, RI = .405, fore = 1. - .35 * abs(uGaze.x);
      float sph = exp(-((U - ix) * (U - ix) * 1.4 + (V - iy) * (V - iy) * 2.2));
      float sb = (.1 + .3 * sph) * (1. - .55 * sm(.55, 1., abs(U))) * (.35 + .65 * sm(0., .09, V - yu));
      sb *= (.85 + .15 * (1. - depth)) * (1. - .45 * sm(.8, 1., depth));
      sb *= .8 + .2 * hash(vec2(c, r) + .37);
      float vn = fbm(vec2(U * 13., V * 13.));
      float vein = clamp(1. - abs(vn - .5) * 40., 0., 1.) * sm(.35, .95, abs(U));
      vec3 sc = vec3(.82, .82, .88) * (1. - vein * .55) + vec3(.9, .25, .25) * vein * .55;
      sc = sc * (1. - uPurple * .25) + vec3(.7, .55, 1.) * uPurple * .25;
      float car = exp(-(pow((U + .93) / .07, 2.) + pow((V - (base + .01)) / .045, 2.))) * min(1., uOpen * 1.4);
      if (car * .62 > sb && car > .05) { sb = car * .62; sc = vec3(.95, .42, .5); }
      if (sb > B) { B = sb; col = sc; force = -1.; }

      float dx = (U - ix) / fore, dy = V - iy;
      float rho = length(vec2(dx, dy)) / RI, ang = atan(dy, dx);
      if (rho < 1.) {
        float a = (ang + PI) / (2. * PI);
        float fib = vnoiseP(vec2(a * 70., rho * 2.5), 70.) * .6 + vnoiseP(vec2(a * 216., rho * 7.), 216.) * .4;
        float ib = .78 + .32 * (fib - .5) * 2.;
        float coll = .42 + .03 * sin(ang * 9. + 1.3) + .015 * sin(ang * 23.);
        ib += .22 * exp(-pow((rho - coll) / .035, 2.));
        ib *= 1. - .82 * sm(.84, 1., rho);
        ib *= .45 + .55 * sm(0., .14, V - yu);
        ib *= .75 + .25 * sm(.95, .4, rho) * (1. - depth * .3);
        float warm = clamp(.15 * sm(.6, .28, rho) + .6 * uOrange * sm(.55, .24, rho), 0., 1.);
        vec3 ic = vec3(1., .08 + .38 * warm + .04 * fib, .04 + .06 * warm);

        float ink = sm(.032, .012, abs(rho - .63)) * uRing * .92;
        if (uTomoe > 0.) {
          vec2 rr = vec2(dx, dy) / RI;
          for (int k = 0; k < 3; k++) {
            float a0 = uSpin + float(k) * 2. * PI / 3.;
            float head = sm(.15, .11, length(rr - .63 * vec2(cos(a0), sin(a0))));
            float q = -wrapA(ang - a0) / 1.15;
            float w = .115 * pow(clamp(1. - q, 0., 1.), 1.25);
            float tl = (q > 0. && q < 1.) ? sm(w + .01, w * .6, abs(rho - (.63 + .07 * q))) : 0.;
            ink = max(ink, max(head, tl) * uTomoe);
          }
        }
        ib = ib * (1. - ink) + .02 * ink;
        ic *= 1. - ink * .85;

        float pup = sm(uPupil + .03, uPupil - .01, rho);
        float rim = exp(-pow((rho - uPupil - .04) / .03, 2.)) * .25;
        ib = ib * (1. - pup) + rim * (1. - pup);

        float cl = exp(-(pow((U - (ix - .13)) / .035, 2.) + pow((V - (iy - .16)) / .028, 2.)));
        ib = max(ib, cl * min(1., uOpen));
        if (cl > .35) ic = vec3(1., .9, .88);
        B = clamp(ib, 0., 1.); col = ic; force = -1.;
      }
    }

    // dissolve: the closed line breaks into drifting specks
    if (uDissolve > 0.) {
      float k = uDissolve, dv = V - base, spread = k * .22 + .012;
      float prob = (1. - k) * .55 * exp(-dv * dv / (spread * spread)) * (abs(U) < 1. + k * .35 ? 1. : 0.);
      if (hash(vec2(c * .91 + floor(k * 10.), r * 1.37)) < prob * .5)
        paint((1. - k) * (.5 + .5 * hash(vec2(r, c))), vec3(.86, .86, .95), -1.);
    }

    B = clamp(B * uFade, 0., 1.);
    float gi = clamp(floor(B * uN + (hash(vec2(c, r) + .37) - .5) * .9 + .5), 0., uN);
    if (B < .03) gi = 0.; else if (force >= 0.) gi = force;
    float scan = mod(r, 2.) < .5 ? 1. : .8;
    vec3 cout = col * (.3 + .7 * B) * scan;
    oCell = vec4(min(cout * 1.25, vec3(1.)), gi / 255.);
    oLight = vec4(min(cout * B, vec3(1.)), 1.);
  }`;

  const DRAW_FS = `#version 300 es
  precision highp float;
  uniform sampler2D uCells, uLight, uAtlas;
  uniform vec2 uGrid, uCellPx, uSize;
  uniform float uBloom;
  out vec4 o;
  vec3 tap(float lod, vec2 uv){
    vec2 ts = 1. / vec2(textureSize(uLight, int(lod)));
    return (textureLod(uLight, uv + ts * vec2(-.5, -.5), lod).rgb + textureLod(uLight, uv + ts * vec2(.5, -.5), lod).rgb +
            textureLod(uLight, uv + ts * vec2(-.5, .5), lod).rgb + textureLod(uLight, uv + ts * vec2(.5, .5), lod).rgb) * .25;
  }
  void main(){
    vec2 px = vec2(gl_FragCoord.x, uSize.y - gl_FragCoord.y);     // top-left origin
    ivec2 cw = ivec2(uCellPx);
    ivec2 pp = ivec2(px);
    ivec2 cell = pp / cw, sub = pp - cell * cw;
    ivec2 tc = ivec2(cell.x, int(uGrid.y) - 1 - cell.y);
    vec4 cv = texelFetch(uCells, tc, 0);
    int gi = int(cv.a * 255. + .5);
    float m = sub.y >= cw.y - 1 ? 0. : texelFetch(uAtlas, ivec2(gi * cw.x + sub.x, sub.y), 0).r;
    vec3 c = m * cv.rgb;
    vec2 uv = vec2(px.x / (uGrid.x * uCellPx.x), 1. - px.y / (uGrid.y * uCellPx.y));
    vec3 glow = tap(1., uv) * .35 + tap(2., uv) * .45 + tap(3.5, uv) * .55 + tap(5., uv) * .45;
    o = vec4(min(c + glow * uBloom, vec3(1.)), 1.);
  }`;

  function compile(type, src) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  function program(fs) {
    const p = gl.createProgram();
    gl.attachShader(p, compile(gl.VERTEX_SHADER, VS)); gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fs));
    gl.bindAttribLocation(p, 0, "p"); gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    const u = {}; const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
    for (let i = 0; i < n; i++) { const nm = gl.getActiveUniform(p, i).name; u[nm] = gl.getUniformLocation(p, nm); }
    return { p, u };
  }

  let cellProg, drawProg;
  try { cellProg = program(CELL_FS); drawProg = program(DRAW_FS); }
  catch (e) { console.warn("eye background disabled:", e); document.body.classList.remove("eye-on"); return; }

  const vbo = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

  function tex(w, h, filter, mip) {
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mip ? gl.LINEAR_MIPMAP_LINEAR : filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  }

  // ------------------------------------------------------------------ sizing + glyph atlas
  let C = 0, R = 0, cw = 0, ch = 0, W = 0, H = 0, cellTex, lightTex, atlasTex, fbo, eq = 0, dash = 0;
  function buildAtlas() {
    // each glyph drawn large, then shrunk into one cell (like awaken.py's smoothscale)
    const big = document.createElement("canvas"); big.width = 64; big.height = 112;
    const bx = big.getContext("2d");
    const out = document.createElement("canvas"); out.width = cw * RAMP_SRC.length; out.height = ch;
    const ox = out.getContext("2d", { willReadFrequently: true });
    ox.imageSmoothingEnabled = true; ox.imageSmoothingQuality = "high";
    const glyphs = [];
    for (const g of RAMP_SRC) {
      bx.fillStyle = "#000"; bx.fillRect(0, 0, 64, 112);
      bx.fillStyle = "#fff"; bx.font = "bold 104px Consolas, 'Cascadia Mono', 'Courier New', monospace";
      bx.textAlign = "center"; bx.textBaseline = "middle"; bx.fillText(g, 32, 60);
      ox.clearRect(0, 0, cw, ch); ox.fillStyle = "#000"; ox.fillRect(0, 0, cw, ch);
      ox.drawImage(big, 0, 0, 64, 112, 0, 0, cw, ch - 1);
      const d = ox.getImageData(0, 0, cw, ch - 1).data;
      const px = []; let sum = 0;
      for (let i = 0; i < d.length; i += 4) { px.push(d[i]); sum += d[i]; }
      glyphs.push({ g, px, sum });
    }
    glyphs.sort((a, b) => a.sum - b.sum);
    let mx = 1; glyphs.forEach((o, i) => { if (i) mx = Math.max(mx, ...o.px); });
    const data = new Uint8Array(out.width * ch * 4);
    glyphs.forEach((o, gi) => {
      for (let y = 0; y < ch - 1; y++) for (let x = 0; x < cw; x++) {
        const v = gi ? Math.min(255, Math.round(o.px[y * cw + x] * 255 / mx)) : 0;
        const k = (y * out.width + gi * cw + x) * 4; data[k] = data[k + 1] = data[k + 2] = v; data[k + 3] = 255;
      }
    });
    eq = glyphs.findIndex(o => o.g === "="); dash = glyphs.findIndex(o => o.g === "-");
    atlasTex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, atlasTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, out.width, ch, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  }

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = Math.round(innerWidth * dpr); H = Math.round(innerHeight * dpr);
    canvas.width = W; canvas.height = H;
    const ncw = Math.max(3, Math.round(CELL_W * dpr)), nch = Math.max(5, Math.round(CELL_H * dpr));
    C = Math.ceil(W / ncw); R = Math.ceil(H / nch);
    for (const t of [cellTex, lightTex]) if (t) gl.deleteTexture(t);
    cellTex = tex(C, R, gl.NEAREST, false);
    lightTex = tex(C, R, gl.LINEAR, true);
    gl.bindTexture(gl.TEXTURE_2D, lightTex); gl.generateMipmap(gl.TEXTURE_2D);
    if (!fbo) fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, cellTex, 0);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT1, gl.TEXTURE_2D, lightTex, 0);
    gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    if (ncw !== cw || nch !== ch || !atlasTex) { cw = ncw; ch = nch; if (atlasTex) gl.deleteTexture(atlasTex); buildAtlas(); }
  }

  // ------------------------------------------------------------------ frame
  function draw(t) {
    const s = timeline(t), g = gaze(t);
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.viewport(0, 0, C, R);
    gl.useProgram(cellProg.p);
    const u = cellProg.u;
    gl.uniform2f(u.uGrid, C, R); gl.uniform2f(u.uPx, C * cw, R * ch); gl.uniform2f(u.uCell, cw, ch);
    gl.uniform2f(u.uGaze, g[0], g[1]);
    gl.uniform1f(u.uT, t); gl.uniform1f(u.uOpen, s.open); gl.uniform1f(u.uTomoe, s.tomoe); gl.uniform1f(u.uRing, s.ring);
    gl.uniform1f(u.uSpin, s.spin); gl.uniform1f(u.uPurple, s.purple); gl.uniform1f(u.uFlame, s.flame);
    gl.uniform1f(u.uOrange, s.orange); gl.uniform1f(u.uGlitch, s.glitch); gl.uniform1f(u.uDissolve, s.dissolve);
    gl.uniform1f(u.uFade, s.fade); gl.uniform1f(u.uPupil, s.pupil); gl.uniform1f(u.uLine, s.line);
    gl.uniform1f(u.uEq, eq); gl.uniform1f(u.uDash, dash); gl.uniform1f(u.uN, RAMP_SRC.length - 1);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    gl.bindTexture(gl.TEXTURE_2D, lightTex); gl.generateMipmap(gl.TEXTURE_2D);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, W, H);
    gl.useProgram(drawProg.p);
    const d = drawProg.u;
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, cellTex); gl.uniform1i(d.uCells, 0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, lightTex); gl.uniform1i(d.uLight, 1);
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, atlasTex); gl.uniform1i(d.uAtlas, 2);
    gl.uniform2f(d.uGrid, C, R); gl.uniform2f(d.uCellPx, cw, ch); gl.uniform2f(d.uSize, W, H);
    gl.uniform1f(d.uBloom, 1.0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.activeTexture(gl.TEXTURE0);
  }

  resize();
  addEventListener("resize", () => { resize(); if (still()) draw(STILL_T); });

  const STILL_T = 2.9;               // calm, fully open eye with the marks showing
  const still = () => document.body.classList.contains("still");
  let t = 0, last = performance.now(), acc = 0, frozenDrawn = false;
  let paused = false;                 // true while the macro runs: draw nothing, leave the GPU to the game
  window.eyeBg = {
    pause(on) { paused = !!on; },
    seek: v => { t = v % LOOP; frozenDrawn = false; },
    get time() { return t; },
    // ms of GPU+CPU work per frame (draws n frames back to back and waits for the GPU)
    bench(n = 30, at = 5.7) {
      const px = new Uint8Array(4); draw(at); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
      const t0 = performance.now();
      for (let i = 0; i < n; i++) { draw(at + i * 0.01); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); }
      return { msPerFrame: +((performance.now() - t0) / n).toFixed(2), grid: [C, R], canvas: [W, H] };
    },
  };

  function loop(now) {
    requestAnimationFrame(loop);
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    if (document.hidden || paused) return;
    if (still()) { if (!frozenDrawn) { draw(STILL_T); frozenDrawn = true; } return; }
    frozenDrawn = false;
    t = (t + dt) % LOOP;
    acc += dt;
    if (acc < 1 / FPS - 0.004) return;   // cap the frame rate - the macro needs the CPU/GPU more
    acc = 0;
    draw(t);
  }
  requestAnimationFrame(loop);
})();
