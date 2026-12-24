// look.js: the ONE scene file you edit (colours, type, compositions, the subject and how it moves).
// engine.js does the rest (light, camera travel, words, and the finish: clean edges, motion blur, tone mapping,
// a soft backdrop, no banding); you never need to read it.
// Rules: everything moves as a function of t (seconds); no network; words come from video.json.

// One ground, one ink for words, one accent for meaning (keep the accent at 4.5:1 or more on the ground).
// The ground is the lit centre of the backdrop; it darkens softly toward the edges (set COLORS.edge to choose).
export const COLORS = { ground: "#e6e9ef", ink: "#0b0e13", accent: "#1d3fd6" };

// Word size as a share of the frame height, by how many words the beat has. Fewer words, bigger type.
export const TYPE = { font: '-apple-system, "SF Pro Display", "Inter", "Helvetica Neue", Helvetica, Arial, sans-serif',
  weight: 700, short: 0.135, mid: 0.105, long: 0.08 };

// Compositions: where the camera stands (cam), what it looks at (look), where the words go (left, right, bottom, top).
// Looking beside the subject puts the subject on the other side of the frame. Two beats in a row never share one.
// The last beat uses "end" (a calm, centred end frame). A beat in video.json may name one: "layout": "right".
export const LAYOUTS = {
  left:  { cam: [0.5, 0.8, 7.1], look: [-1.75, 0.15, 0], words: "left" },
  right: { cam: [-0.8, 1.3, 7.3], look: [1.9, 0.05, 0], words: "right" },
  low:   { cam: [0.0, 2.3, 9.4], look: [0.0, -1.05, 0], words: "bottom" },
  close: { cam: [1.2, 0.7, 7.9], look: [-1.6, 0.2, 0], words: "left" },
  end:   { cam: [0.0, 1.3, 9.2], look: [0.0, 0.75, 0], words: "top" },
};
export const ORDER = ["left", "right", "low", "close"];

// The finish, optional (engine defaults shown): ss = supersampling, a whole number (2 = clean edges; lowered on small
// machines), blur = motion-blur sub-frames per frame, shutter = share of a frame the shutter is open, grain = dither.
// export const FINISH = { ss: 2, blur: 3, shutter: 0.5, grain: 1 };   (blur 5 at 30 fps)

// The subject. build() makes it once; move() places it at time t (t slows down through the last beat: a calm end).
// beat = index of the current beat, k(i) = 0..1 how far beat i's arrival has come (eased).
export function build(THREE, scene, accent) {
  const g = new THREE.Group();
  scene.add(g);
  // a soft off-white clay (pure white blows out under the key light), a dark glossy ink, the accent as lacquer
  const clay = new THREE.MeshPhysicalMaterial({ color: 0xd9dee6, roughness: 0.48, clearcoat: 0.6, clearcoatRoughness: 0.25, sheen: 0.4 });
  const ink = new THREE.MeshPhysicalMaterial({ color: 0x12161d, roughness: 0.22, metalness: 0.2, clearcoat: 1 });
  const glow = new THREE.MeshPhysicalMaterial({ color: accent, roughness: 0.2, metalness: 0.1, clearcoat: 1 });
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
    const a = t * (0.45 + 0.06 * j) + j * 1.26, r = 1.8 + 0.1 * (j % 3);   // a tight orbit: they never reach the words
    s.position.set(Math.cos(a) * r, -0.1 + 0.35 * Math.sin(a * 1.3 + j), Math.sin(a) * r * 0.8);
    s.scale.setScalar(Math.max(1e-4, k(1 + (j % 3))));
  });
}
