// engine.js: the machinery of the starter scene (three.js, MIT). You do not need to read or change this file;
// make the film yours in look.js. Contract: window.render(t) draws time t; window.sceneReady resolves when loaded;
// words come from ../video.json and live in the HTML layer (#words) so the text checks can measure them.
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/RoomEnvironment.js";
import { COLORS, TYPE, LAYOUTS, ORDER, build, move } from "./look.js";

let ready;
window.sceneReady = new Promise((r) => { ready = r; });
const spec = await (await fetch("../video.json")).json();
const beats = spec.beats || [];
const W = innerWidth, H = innerHeight;

const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const easeOutExpo = (x) => (x >= 1 ? 1 : 1 - Math.pow(2, -10 * x));
const easeInOut = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
const mix = (a, b, k) => a + (b - a) * k;
const beatAt = (t) => { for (let i = 0; i < beats.length; i++) if (t < beats[i].end || i === beats.length - 1) return i; return 0; };
const arrived = (t) => (i) => easeOutExpo(clamp((t - (beats[Math.min(i, beats.length - 1)]?.start ?? 0)) / 0.9));

document.body.style.background = COLORS.ground;
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, powerPreference: "high-performance" });
renderer.setPixelRatio(1);
renderer.setSize(W, H);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.NeutralToneMapping;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
document.body.prepend(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(COLORS.ground);
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.8;
const key = new THREE.DirectionalLight(0xffffff, 2.6);          // one light, upper left
key.position.set(-4.5, 7.5, 5);
key.castShadow = true;
key.shadow.mapSize.set(2048, 2048);
key.shadow.radius = 10;
key.shadow.bias = -0.0004;
Object.assign(key.shadow.camera, { left: -6, right: 6, top: 6, bottom: -6, near: 0.5, far: 25 });
scene.add(key);
const rim = new THREE.DirectionalLight(0xffffff, 0.9);           // a soft rim from behind, for edges
rim.position.set(3, 3, -6);
scene.add(rim);
const floor = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), new THREE.ShadowMaterial({ opacity: 0.2 }));
floor.rotation.x = -Math.PI / 2;
floor.position.y = -1.08;
floor.receiveShadow = true;
scene.add(floor);
const subject = build(THREE, scene, new THREE.Color(COLORS.accent));

const camera = new THREE.PerspectiveCamera(32, W / H, 0.1, 100);
const layoutOf = (i) => LAYOUTS[beats[i]?.layout] || LAYOUTS[ORDER[i % ORDER.length]];
function cameraAt(t) {
  const i = beatAt(t), a = layoutOf(Math.max(0, i - 1)), b = layoutOf(i);
  const k = i === 0 ? 1 : easeInOut(clamp((t - beats[i].start + 0.25) / 0.9));
  const drift = 0.06 * Math.sin(t * 0.5);                         // never a dead hold
  camera.position.set(mix(a.cam[0], b.cam[0], k) + drift, mix(a.cam[1], b.cam[1], k),
    mix(a.cam[2], b.cam[2], k) - 0.25 * t / (spec.seconds || 10));
  camera.lookAt(mix(a.look[0], b.look[0], k), mix(a.look[1], b.look[1], k), mix(a.look[2], b.look[2], k));
}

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
    : side === "bottom" ? at(0.08, 0.84, 0.79, "center") : at(0.07, 0.46, 0.5, "left"));
  box.innerHTML = ls.map((l) => `<span class="line"><span>${esc(l).replace(/\*([^*]+)\*/g, '<b class="accent">$1</b>')}</span></span>`).join("");
  shown = i;
}
function wordsAt(t) {
  const i = beatAt(t), b = beats[i];
  if (!b) { box.innerHTML = ""; return; }
  if (shown !== i) showBeat(i);
  box.querySelectorAll(".line > span").forEach((s, j) => {
    const enter = easeOutExpo(clamp((t - b.start - 0.12 - 0.09 * j) / 0.75));        // rises out of its own mask
    const leave = i === beats.length - 1 ? 0 : easeInOut(clamp((t - (b.end - 0.32)) / 0.32));  // pushed up and out
    s.style.transform = `translateY(${(1 - enter) * 112 - leave * 112}%)`;
  });
}

function render(t) {
  move(subject, t, beatAt(t), arrived(t));
  cameraAt(t);
  wordsAt(t);
  renderer.render(scene, camera);
}
window.render = render;
render(0);
ready();
