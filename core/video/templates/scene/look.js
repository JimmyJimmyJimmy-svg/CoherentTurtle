// look.js: the ONE scene file you edit (colours, type, compositions, the subject and how it moves).
// engine.js does the rest (renderer, light, words, camera travel); you never need to read it.
// Rules: everything moves as a function of t (seconds); no network; words come from video.json.

// One flat ground, one ink for words, one accent for meaning (keep the accent at 4.5:1 or more on the ground).
export const COLORS = { ground: "#e8ebf0", ink: "#0b0e13", accent: "#1d3fd6" };

// Word size as a share of the frame height, by how many words the beat has. Fewer words, bigger type.
export const TYPE = { font: '-apple-system, "SF Pro Display", "Inter", "Helvetica Neue", Helvetica, Arial, sans-serif',
  weight: 700, short: 0.135, mid: 0.105, long: 0.08 };

// Compositions: where the camera stands (cam), what it looks at (look), where the words go (left, right, bottom).
// Looking beside the subject puts the subject on the other side of the frame. Two beats in a row never share one.
// A beat in video.json may name one: "layout": "right".
export const LAYOUTS = {
  left:  { cam: [0.5, 0.8, 7.1], look: [-1.75, 0.15, 0], words: "left" },
  right: { cam: [-0.8, 1.3, 7.3], look: [1.9, 0.05, 0], words: "right" },
  low:   { cam: [0.0, 2.3, 9.4], look: [0.0, -1.05, 0], words: "bottom" },
  close: { cam: [1.4, 0.7, 7.4], look: [-1.9, 0.2, 0], words: "left" },
};
export const ORDER = ["left", "right", "low", "close"];

// The subject. build() makes it once; move() places it at time t.
// beat = index of the current beat, k(i) = 0..1 how far beat i's arrival has come (eased).
export function build(THREE, scene, accent) {
  const g = new THREE.Group();
  scene.add(g);
  const clay = new THREE.MeshPhysicalMaterial({ color: 0xf7f8fa, roughness: 0.28, clearcoat: 1, clearcoatRoughness: 0.12, sheen: 0.5 });
  const ink = new THREE.MeshPhysicalMaterial({ color: 0x12161d, roughness: 0.22, metalness: 0.2, clearcoat: 1 });
  const glow = new THREE.MeshPhysicalMaterial({ color: accent, roughness: 0.18, metalness: 0.15, clearcoat: 1 });
  const pebble = new THREE.Mesh(new THREE.SphereGeometry(1.25, 192, 144), clay);
  pebble.scale.set(1, 0.84, 1);
  const ring = new THREE.Mesh(new THREE.TorusGeometry(1.6, 0.085, 64, 256), glow);
  const sats = [0, 1, 2, 3, 4].map((i) => new THREE.Mesh(new THREE.SphereGeometry(0.2 + 0.06 * (i % 2), 64, 48), ink));
  for (const m of [pebble, ring, ...sats]) { m.castShadow = true; g.add(m); }
  return { g, pebble, ring, sats };
}

export function move(S, t, beat, k) {
  S.g.rotation.y = 0.3 * t;
  S.pebble.rotation.z = 0.1 * Math.sin(t * 0.6);
  S.ring.rotation.x = Math.PI / 2.4 + 0.2 * Math.sin(t * 0.45);
  S.ring.rotation.y = 0.22 * t;
  S.sats.forEach((s, j) => {                       // one thing first, then more: satellites arrive beat by beat
    const a = t * (0.45 + 0.06 * j) + j * 1.26, r = 1.95 + 0.15 * (j % 3);
    s.position.set(Math.cos(a) * r, -0.1 + 0.4 * Math.sin(a * 1.3 + j), Math.sin(a) * r * 0.8);
    s.scale.setScalar(Math.max(1e-4, k(1 + (j % 3))));
  });
}
