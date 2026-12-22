// engine.js: the machinery of the starter scene (three.js, MIT). You do not need to read or change this file;
// make the film yours in look.js. Contract: window.render(t) draws time t; window.sceneReady resolves when loaded;
// words come from ../video.json and live in the HTML layer (#words) so the text checks can measure them.
//
// Finish (what makes the frames look made, not rendered): the scene is drawn in linear light into a float buffer at
// FINISH.ss times the video size with 4x MSAA (clean edges), several times per frame across half a frame interval
// (motion blur, FINISH.blur sub-frames), averaged, tone mapped (neutral, highlights roll off), laid over a soft
// radial backdrop (depth) and dithered before 8 bits (no banding). The camera travels continuously with eased moves
// and the film settles in its last beat (a calm end frame).
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/RoomEnvironment.js";
import * as LOOK from "./look.js";

const { COLORS, TYPE, LAYOUTS, ORDER, build, move } = LOOK;
let ready;
window.sceneReady = new Promise((r) => { ready = r; });
const spec = await (await fetch("../video.json")).json();
const beats = spec.beats || [];
const W = innerWidth, H = innerHeight;
const SECONDS = spec.seconds || (beats.length ? beats[beats.length - 1].end : 10);
// The renderer tells the scene how it is being shot (render.mjs): fps, and draft (quick, small, no finish).
const SHOT = Object.assign({ fps: spec.fps || 60, draft: false }, window.__video || {});
// 60 fps needs fewer sub-frames than 30 (each frame covers half the time); more is slower, never worse
const FINISH = Object.assign({ ss: 2, blur: SHOT.fps >= 50 ? 3 : 5, shutter: 0.5, grain: 1 }, LOOK.FINISH || {}, SHOT.finish || {});
if (SHOT.draft) Object.assign(FINISH, { ss: 1, blur: 1 });
// ss: a whole number; each output pixel is the average of ss x ss rendered ones. ssMax: the memory cap video.py sets.
const SS = Math.max(1, Math.min(3, FINISH.ssMax || 3, Math.round(FINISH.ss))), NB = Math.max(1, Math.min(16, Math.round(FINISH.blur)));

const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const easeOutExpo = (x) => (x >= 1 ? 1 : 1 - Math.pow(2, -10 * x));
const easeInOut = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
const smooth = (x) => { x = clamp(x); return x * x * (3 - 2 * x); };
const mix = (a, b, k) => a + (b - a) * k;
const beatAt = (t) => { for (let i = 0; i < beats.length; i++) if (t < beats[i].end || i === beats.length - 1) return i; return 0; };
const arrived = (t) => (i) => easeOutExpo(clamp((t - (beats[Math.min(i, beats.length - 1)]?.start ?? 0)) / 0.9));
const LAST = beats.length - 1, END0 = beats.length >= 2 ? beats[LAST].start : SECONDS;

// The subject's own clock slows to a fifth of its speed through the last beat, so the film ends calm.
function settle(t) {
  if (t <= END0) return t;
  const d = Math.max(0.3, SECONDS - END0), n = 48, x = Math.min(t, SECONDS + 1) - END0;
  let s = 0;
  for (let i = 0; i < n; i++) s += 1 - 0.8 * smooth(((i + 0.5) / n) * x / d);
  return END0 + (s / n) * x;
}

const renderer = new THREE.WebGLRenderer({ antialias: false, preserveDrawingBuffer: true, powerPreference: "high-performance" });
renderer.setPixelRatio(1);
renderer.setSize(W, H);
renderer.toneMapping = THREE.NoToneMapping;                       // done in the finish pass
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.shadowMap.autoUpdate = false;                           // once per frame, not per sub-frame (cost)
renderer.setClearColor(0x000000, 0);
renderer.autoClear = false;
document.body.style.background = COLORS.ground;
document.body.prepend(renderer.domElement);

const scene = new THREE.Scene();
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.38;
const key = new THREE.DirectionalLight(0xfff6ec, 3.1);           // one warm key, upper left
key.position.set(-4.5, 7.5, 5);
key.castShadow = true;
key.shadow.mapSize.set(2048, 2048);
key.shadow.bias = -0.0003;
key.shadow.normalBias = 0.02;
Object.assign(key.shadow.camera, { left: -6, right: 6, top: 6, bottom: -6, near: 0.5, far: 25 });
scene.add(key);
const fill = new THREE.DirectionalLight(0xdfe8ff, 0.25);          // a cool, weak fill from the right
fill.position.set(6, 2, 4);
scene.add(fill);
const rim = new THREE.DirectionalLight(0xffffff, 1.8);           // a rim from behind, for edges against the ground
rim.position.set(3, 3.5, -6);
scene.add(rim);
const floor = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), new THREE.ShadowMaterial({ opacity: 0.3 }));
floor.rotation.x = -Math.PI / 2;
floor.position.y = -1.08;
floor.receiveShadow = true;
scene.add(floor);
const subject = build(THREE, scene, new THREE.Color(COLORS.accent));

// ------------------------------------------------------------------ camera: continuous, eased, never dead still
const camera = new THREE.PerspectiveCamera(32, W / H, 0.1, 100);
const layoutName = (i) => beats[i]?.layout && LAYOUTS[beats[i].layout] ? beats[i].layout
  : i === LAST && beats.length >= 3 && LAYOUTS.end ? "end" : ORDER[i % ORDER.length];
const layoutOf = (i) => LAYOUTS[layoutName(i)] || LAYOUTS[ORDER[0]];
// each move takes 0.8 s and starts 0.4 s before its beat: the subject crosses the frame while no words are up, and
// has nearly arrived (94 %) when the new words rise at 0.2 s
const MOVE = 0.8, LEAD = 0.4, WORDS_IN = 0.2;
function cameraAt(t) {
  const p = [...layoutOf(0).cam], l = [...layoutOf(0).look];
  for (let j = 1; j < beats.length; j++) {                         // every join blends on from where the camera is
    const k = easeInOut(clamp((t - (beats[j].start - LEAD)) / MOVE));
    if (k <= 0) break;
    const L = layoutOf(j);
    for (let c = 0; c < 3; c++) { p[c] = mix(p[c], L.cam[c], k); l[c] = mix(l[c], L.look[c], k); }
  }
  // a slow push-in and a small orbit through the whole film (parallax: the eye reads depth), easing to rest at the end
  const u = settle(t) / SECONDS;
  const push = 1 - 0.07 * u, orbit = 0.09 * (u - 0.5);
  const dx = p[0] - l[0], dz = p[2] - l[2];
  const c = Math.cos(orbit), s = Math.sin(orbit);
  camera.position.set(l[0] + (dx * c - dz * s) * push, l[1] + (p[1] - l[1]) * push, l[2] + (dx * s + dz * c) * push);
  camera.lookAt(l[0], l[1], l[2]);
}

// ------------------------------------------------------------------ words (HTML, measured by the checks)
const box = document.getElementById("words");
Object.assign(box.style, { color: COLORS.ink, fontFamily: TYPE.font, fontWeight: TYPE.weight });
document.documentElement.style.setProperty("--accent", COLORS.accent);
let shown = -1;
function lines(words) {                                          // short lines, about 14 characters each
  const out = [], ws = String(words || "").split(/\s+/).filter(Boolean);
  let cur = "";
  for (const w of ws) { if (cur && (cur + " " + w).replace(/\*/g, "").length > 14) { out.push(cur); cur = w; } else cur = cur ? cur + " " + w : w; }
  if (cur) out.push(cur);
  return out;
}
const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
function showBeat(i) {
  const b = beats[i] || {}, ls = lines(b.words), n = String(b.words || "").split(/\s+/).filter(Boolean).length;
  box.style.fontSize = (n <= 3 ? TYPE.short : n <= 6 ? TYPE.mid : TYPE.long) * H + "px";
  const at = (x, w, y, align) => ({ left: x * W + "px", width: w * W + "px", top: y * H + "px", textAlign: align });
  const side = layoutOf(i).words;
  Object.assign(box.style, side === "right" ? at(0.54, 0.4, 0.5, "left")
    : side === "bottom" ? at(0.08, 0.84, 0.79, "center") : side === "top" ? at(0.08, 0.84, 0.2, "center")
    : at(0.07, 0.46, 0.5, "left"));
  box.innerHTML = ls.map((l) => `<span class="line"><span>${esc(l).replace(/\*([^*]+)\*/g, '<b class="accent">$1</b>')}</span></span>`).join("");
  shown = i;
}
function wordsAt(t) {
  const i = beatAt(t), b = beats[i];
  if (!b) { box.innerHTML = ""; return; }
  if (shown !== i) showBeat(i);
  box.querySelectorAll(".line > span").forEach((s, j) => {
    const enter = easeOutExpo(clamp((t - b.start - WORDS_IN - 0.09 * j) / 0.75));    // rises out of its own mask
    const leave = i === beats.length - 1 ? 0 : easeInOut(clamp((t - (b.end - 0.32)) / 0.32));  // pushed up and out
    s.style.transform = `translateY(${(1 - enter) * 112 - leave * 112}%)`;
  });
}

// ------------------------------------------------------------------ the finish pass
const RW = Math.round(W * SS), RH = Math.round(H * SS);
const gl2 = renderer.capabilities.isWebGL2;
const shot = new THREE.WebGLRenderTarget(RW, RH, { type: THREE.HalfFloatType, samples: gl2 ? 4 : 0, depthBuffer: true });
const acc = new THREE.WebGLRenderTarget(RW, RH, { type: THREE.HalfFloatType, depthBuffer: false,
  minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter });
const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const quadGeo = new THREE.PlaneGeometry(2, 2);
const VERT = "varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }";
const addMat = new THREE.ShaderMaterial({ uniforms: { tShot: { value: shot.texture }, uW: { value: 1 } }, vertexShader: VERT,
  fragmentShader: "uniform sampler2D tShot; uniform float uW; varying vec2 vUv; void main() { gl_FragColor = texture2D(tShot, vUv) * uW; }",
  blending: THREE.CustomBlending, blendEquation: THREE.AddEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor,
  blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor, depthTest: false, depthWrite: false, toneMapped: false });
const lin = (hex) => new THREE.Color(hex);                       // THREE.Color holds linear values
const ground = lin(COLORS.ground), edge = COLORS.edge ? lin(COLORS.edge) : ground.clone().multiplyScalar(0.8);
const finMat = new THREE.ShaderMaterial({
  uniforms: { tAcc: { value: acc.texture }, uCentre: { value: ground }, uEdge: { value: edge }, uAspect: { value: W / H },
    uGrain: { value: FINISH.grain }, uTexel: { value: new THREE.Vector2(1 / RW, 1 / RH) } },
  vertexShader: VERT, depthTest: false, depthWrite: false, toneMapped: false,
  fragmentShader: `
    #define SS ${SS}
    uniform sampler2D tAcc; uniform vec3 uCentre, uEdge; uniform float uAspect, uGrain; uniform vec2 uTexel; varying vec2 vUv;
    vec3 neutral(vec3 c) {                          // Khronos PBR Neutral: colours stay true, highlights roll off
      float x = min(c.r, min(c.g, c.b)); float off = x < 0.08 ? x - 6.25 * x * x : 0.04; c -= off;
      float peak = max(c.r, max(c.g, c.b)); const float s0 = 0.76; if (peak < s0) return c;
      float d = 1.0 - s0; float np = 1.0 - d * d / (peak + d - s0); c *= np / peak;
      float g = 1.0 - 1.0 / (0.15 * (peak - np) + 1.0); return mix(c, vec3(np), g); }
    vec3 toSRGB(vec3 c) { c = clamp(c, 0.0, 1.0);
      return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c)); }
    float hash(vec2 p) { p = fract(p * vec2(443.897, 441.423)); p += dot(p, p.yx + 19.19); return fract((p.x + p.y) * p.x); }
    void main() {
      // premultiplied linear light, averaged over the sub-frames; a box of SS x SS rendered pixels per output pixel
      vec2 o0 = (floor(gl_FragCoord.xy) * float(SS) + 0.5) * uTexel;
      vec4 a = vec4(0.0);
      for (int j = 0; j < SS; j++) for (int i = 0; i < SS; i++) a += texture2D(tAcc, o0 + vec2(float(i), float(j)) * uTexel);
      a /= float(SS * SS);
      vec2 q = vec2((vUv.x - 0.5) * uAspect, vUv.y - 0.56);
      float r = length(q) / length(vec2(0.5 * uAspect, 0.56));
      vec3 bg = mix(uCentre, uEdge, smoothstep(0.2, 1.1, r));   // the backdrop: lit centre, darker edges
      vec3 col = a.a > 1e-4 ? neutral(a.rgb / a.a) * a.a : vec3(0.0);
      col += bg * (1.0 - clamp(a.a, 0.0, 1.0));
      vec3 o = toSRGB(col);
      float n = hash(gl_FragCoord.xy) + hash(gl_FragCoord.xy + 17.17) - 1.0;   // triangular dither: no banding
      gl_FragColor = vec4(o + n * uGrain / 255.0, 1.0);
    }` });
const addQuad = new THREE.Mesh(quadGeo, addMat), finQuad = new THREE.Mesh(quadGeo, finMat);
const addScene = new THREE.Scene(), finScene = new THREE.Scene();
addScene.add(addQuad);
finScene.add(finQuad);

function draw(t, first) {                                        // the scene at one instant, into the shot buffer
  move(subject, settle(t), beatAt(t), arrived(t));
  cameraAt(t);
  if (first) renderer.shadowMap.needsUpdate = true;
  renderer.setRenderTarget(shot);
  renderer.clear(true, true, true);
  renderer.render(scene, camera);
}
function render(t) {
  wordsAt(t);
  renderer.setRenderTarget(acc);
  renderer.clear(true, false, false);
  const span = NB > 1 ? FINISH.shutter / SHOT.fps : 0;            // the shutter is open for half a frame, centred on t
  const mid = NB >> 1;                                            // the middle sub-frame first: it draws the shadows
  for (let k = 0; k < NB; k++) {
    const i = k === 0 ? mid : (k <= mid ? k - 1 : k);
    draw(NB > 1 ? Math.max(0, t + span * ((i + 0.5) / NB - 0.5)) : t, k === 0);
    addMat.uniforms.uW.value = 1 / NB;
    renderer.setRenderTarget(acc);
    renderer.render(addScene, quadCam);
  }
  renderer.setRenderTarget(null);
  renderer.clear(true, true, false);
  renderer.render(finScene, quadCam);
}
window.render = render;
cameraAt(0);
renderer.compile(scene, camera);                                  // shaders now; the first frame is drawn when asked
ready();
