/**
 * Showcase on the sign-in page: a projector casts an augmented-reality hologram of a V8 car engine into the room. Decorative only — no plant data. Built from code (no model files), so it works offline.
 * The engine turns slowly, the crankshaft and pistons run, and every few seconds it opens into an exploded view.
 */
import * as THREE from 'three';
import { FramePacer } from './framePacer';

export type HoloTheme = 'dark' | 'light';

const PALETTE = {
  dark: { holo: '#5CCBFF', accent: '#F2A93B', base: '#1B2430', fill: 0.07, line: 0.85, beam: 0.20, additive: true },
  light: { holo: '#0B6FB8', accent: '#C77700', base: '#C9D3DE', fill: 0.06, line: 0.75, beam: 0.12, additive: false },
};

const CYCLE_S = 16;           // assembled → exploded → assembled
const EXPLODE = (t: number): number => {
  const p = t % CYCLE_S;
  const ease = (x: number) => x * x * (3 - 2 * x);
  if (p < 6) return 0;
  if (p < 8) return ease((p - 6) / 2);
  if (p < 11) return 1;
  if (p < 13) return 1 - ease((p - 11) / 2);
  return 0;
};

export class EngineHologram {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(30, 1, 0.1, 50);
  private frame = 0;
  private pacer = new FramePacer();
  private size = { width: 0, height: 0 };
  private elapsed = 0;          // animation time in seconds; kept across stop/start
  private startedMs = 0;
  private running = false;
  private engine = new THREE.Group();
  private crank = new THREE.Group();
  private flywheel = new THREE.Group();
  private pistons: { mesh: THREE.Object3D; phase: number }[] = [];
  private parts: { obj: THREE.Object3D; base: THREE.Vector3; out: THREE.Vector3 }[] = [];
  private rings: THREE.Mesh[] = [];
  private particles!: THREE.Points;
  private particleScale = { value: 300 };              // half the drawing height in pixels, for the particle size
  private readonly time = { value: 0 };                 // one time uniform, shared by every shader
  private fills = new Map<string, THREE.ShaderMaterial>();      // materials shared by parts that look the same
  private lines = new Map<string, THREE.LineBasicMaterial>();
  private readonly c: (typeof PALETTE)['dark'];
  private readonly holo: THREE.Color;

  private readonly still: boolean;

  constructor(canvas: HTMLCanvasElement, theme: HoloTheme, still = false) {
    this.still = still;
    this.c = PALETTE[theme];
    this.holo = new THREE.Color(this.c.holo);
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'low-power' });
    this.setPixelRatio(Math.min(1.5, window.devicePixelRatio));   // anti-aliased lines stay sharp; less fill work
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.sortObjects = false;   // fixed draw order: no popping when transparent parts swap depth while turning
    this.camera.position.set(2.9, 1.15, 3.3);
    this.camera.lookAt(0, -0.15, 0);
    this.buildProjector();
    this.buildEngine();
    this.engine.position.y = 0.12;
    this.engine.rotation.x = 0.08;
    this.scene.add(this.engine);
  }

  start(): void {
    if (this.running) return;
    this.running = true;
    if (this.still) { this.draw(3); return; }
    this.startedMs = performance.now() - this.elapsed * 1000;
    this.pacer.reset();
    // Adapts to the screen (see framePacer): every refresh on 60 Hz, every second one on 120/144 Hz, at an even rhythm.
    // The time comes from the refresh timestamp, so motion stays smooth even when a frame is late. When the computer
    // cannot keep up, the resolution steps down (1.5 → 1.25 → 1 pixel ratio); the model and the motion stay the same.
    const loop = (now: number) => {
      if (!this.running) return;
      this.frame = requestAnimationFrame(loop);
      if (!this.pacer.tick(now)) return;
      this.elapsed = (now - this.startedMs) / 1000;
      this.draw(this.elapsed);
      if (this.pacer.tooSlow() && this.renderer.getPixelRatio() > 1) {
        this.setPixelRatio(Math.max(1, this.renderer.getPixelRatio() - 0.25));
        this.resize(this.size.width, this.size.height);
      }
    };
    this.frame = requestAnimationFrame(loop);
  }

  private setPixelRatio(ratio: number): void {
    this.renderer.setPixelRatio(ratio);
    this.renderer.domElement.dataset.pixelRatio = String(ratio);   // visible in the page, for checks
  }

  private draw(t: number): void {
    this.update(t);
    this.renderer.render(this.scene, this.camera);
  }

  stop(): void {
    this.running = false;
    cancelAnimationFrame(this.frame);
  }

  resize(width: number, height: number): void {
    if (width <= 0 || height <= 0) return;
    this.size = { width, height };
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    // the whole scene, from the floor (-1.0) to the lifted intake of the exploded view (about +1.15), stays in view
    const target = new THREE.Vector3(0, 0.08, 0);
    const fitH = 1.14 / Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2));
    const fitW = fitH * Math.max(1, 0.95 / this.camera.aspect);
    const dir = new THREE.Vector3(2.9, 1.15, 3.3).normalize();
    this.camera.position.copy(target).addScaledVector(dir, Math.max(fitH, fitW));
    this.camera.lookAt(target);
    this.camera.updateProjectionMatrix();
    this.particleScale.value = (height * this.renderer.getPixelRatio()) / 2;
    if (this.still) this.draw(3);
  }

  dispose(): void {
    this.stop();
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      const mat = m.material as THREE.Material | THREE.Material[] | undefined;
      (Array.isArray(mat) ? mat : mat ? [mat] : []).forEach((x) => x.dispose());
    });
    this.renderer.dispose();
  }

  // ------------------------------------------------------------------ animation
  private update(t: number): void {
    const k = EXPLODE(t);
    this.engine.rotation.y = -0.6 + t * 0.18;
    this.engine.position.y = 0.12 + Math.sin(t * 0.9) * 0.025;
    const crankAngle = t * 3.2;
    this.crank.rotation.x = crankAngle;
    this.flywheel.rotation.x = crankAngle;
    for (const p of this.pistons) p.mesh.position.y = 0.27 + 0.045 * Math.cos(crankAngle + p.phase);
    for (const p of this.parts) p.obj.position.copy(p.base).addScaledVector(p.out, k);
    this.time.value = t;   // fills, beam and particles animate on the graphics card from this one value
    this.rings.forEach((ring, i) => {
      const h = ((t * 0.22 + i / this.rings.length) % 1);
      ring.position.y = -0.95 + h * 1.15;
      const r = 0.16 + h * 0.66;
      ring.scale.set(r, r, 1);
      (ring.material as THREE.MeshBasicMaterial).opacity = (1 - h) * 0.55;
    });
  }

  // ------------------------------------------------------------------ materials
  private fill(opacityScale = 1, color = this.holo): THREE.ShaderMaterial {
    const key = `${opacityScale}|${color.getHexString()}`;
    const cached = this.fills.get(key);
    if (cached) return cached;
    const m = new THREE.ShaderMaterial({
      uniforms: { uColor: { value: color }, uOpacity: { value: this.c.fill * opacityScale }, uTime: this.time },
      vertexShader: `
        varying vec3 vNormal; varying vec3 vView; varying float vY;
        void main() {
          vec4 world = modelMatrix * vec4(position, 1.0);
          vec4 mv = viewMatrix * world;
          vNormal = normalize(normalMatrix * normal);
          vView = normalize(-mv.xyz);
          vY = world.y;
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: `
        uniform vec3 uColor; uniform float uOpacity; uniform float uTime;
        varying vec3 vNormal; varying vec3 vView; varying float vY;
        void main() {
          float rim = pow(1.0 - abs(dot(normalize(vNormal), normalize(vView))), 2.0);
          // fine scan lines, drifting slowly; faded out where they would be finer than a pixel (no crawling)
          float stripe = sin(vY * 160.0 - uTime * 1.2);
          float lines = 0.85 + 0.15 * stripe * clamp(1.5 - fwidth(vY * 160.0) * 0.5, 0.0, 1.0);
          float sweep = exp(-pow((vY - (mod(uTime * 0.35, 1.6) - 0.6)) * 9.0, 2.0));
          float a = uOpacity * (0.5 + 2.2 * rim) * lines + sweep * 0.12;
          gl_FragColor = vec4(uColor, a);
        }`,
      transparent: true, depthWrite: false, side: THREE.DoubleSide,
      blending: this.c.additive ? THREE.AdditiveBlending : THREE.NormalBlending,
    });
    this.fills.set(key, m);
    return m;
  }

  private line(opacityScale = 1, color = this.holo): THREE.LineBasicMaterial {
    const key = `${opacityScale}|${color.getHexString()}`;
    let m = this.lines.get(key);
    if (!m) {
      m = new THREE.LineBasicMaterial({ color, transparent: true, opacity: this.c.line * opacityScale, depthWrite: false,
        blending: this.c.additive ? THREE.AdditiveBlending : THREE.NormalBlending });
      this.lines.set(key, m);
    }
    return m;
  }

  /** A hologram part: translucent fill with a rim glow, plus its edges. */
  private part(geom: THREE.BufferGeometry, opts: { pos?: [number, number, number]; rot?: [number, number, number];
    edge?: number; fill?: number; lineScale?: number; color?: THREE.Color } = {}): THREE.Mesh {
    const mesh = new THREE.Mesh(geom, this.fill(opts.fill ?? 1, opts.color));
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geom, opts.edge ?? 28), this.line(opts.lineScale ?? 1, opts.color));
    mesh.add(edges);
    if (opts.pos) mesh.position.set(...opts.pos);
    if (opts.rot) mesh.rotation.set(...opts.rot);
    return mesh;
  }

  /** Register a group that moves out by `out` in the exploded view. */
  private explodes(obj: THREE.Object3D, out: [number, number, number]): THREE.Object3D {
    this.parts.push({ obj, base: obj.position.clone(), out: new THREE.Vector3(...out) });
    return obj;
  }

  // ------------------------------------------------------------------ the projector
  private buildProjector(): void {
    const floorY = -0.98;
    const base = new THREE.Group();
    base.position.y = floorY;
    const body = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.4, 0.09, 48),
      new THREE.MeshBasicMaterial({ color: this.c.base, transparent: true, opacity: 0.95 }));
    body.position.y = 0.045;
    body.add(new THREE.LineSegments(new THREE.EdgesGeometry(body.geometry, 20), this.line(0.6)));
    base.add(body);
    const glowRing = new THREE.Mesh(new THREE.TorusGeometry(0.3, 0.008, 8, 96),
      new THREE.MeshBasicMaterial({ color: this.holo, transparent: true, opacity: 0.9,
        blending: this.c.additive ? THREE.AdditiveBlending : THREE.NormalBlending }));
    glowRing.rotation.x = Math.PI / 2;
    glowRing.position.y = 0.092;
    base.add(glowRing);
    const lens = new THREE.Mesh(new THREE.CircleGeometry(0.13, 48),
      new THREE.MeshBasicMaterial({ color: this.holo, transparent: true, opacity: this.c.additive ? 0.85 : 0.5,
        blending: this.c.additive ? THREE.AdditiveBlending : THREE.NormalBlending }));
    lens.rotation.x = -Math.PI / 2;
    lens.position.y = 0.093;
    base.add(lens);
    for (let i = 0; i < 3; i++) {          // status lights on the rim
      const led = new THREE.Mesh(new THREE.SphereGeometry(0.012, 8, 8),
        new THREE.MeshBasicMaterial({ color: i === 0 ? this.c.accent : this.holo }));
      const a = Math.PI * 0.35 + i * 0.12;
      led.position.set(Math.cos(a) * 0.375, 0.06, Math.sin(a) * 0.375);
      base.add(led);
    }
    this.scene.add(base);

    // floor: faint polar grid
    const grid = new THREE.PolarGridHelper(1.7, 16, 6, 96, this.holo, this.holo);
    (grid.material as THREE.Material).transparent = true;
    (grid.material as THREE.Material).opacity = this.c.additive ? 0.14 : 0.18;
    grid.position.y = floorY;
    this.scene.add(grid);

    // the light beam: an open cone, bright at the lens, fading upwards
    const beamH = 1.3;
    const beamGeom = new THREE.CylinderGeometry(0.88, 0.13, beamH, 64, 1, true);
    const beamMaterial = new THREE.ShaderMaterial({
      uniforms: { uColor: { value: this.holo }, uOpacity: { value: this.c.beam }, uTime: this.time },
      vertexShader: `
        varying float vH; varying vec3 vNormal; varying vec3 vView;
        void main() {
          vH = position.y / ${beamH.toFixed(2)} + 0.5;
          vec4 mv = modelViewMatrix * vec4(position, 1.0);
          vNormal = normalize(normalMatrix * normal); vView = normalize(-mv.xyz);
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: `
        uniform vec3 uColor; uniform float uOpacity; uniform float uTime;
        varying float vH; varying vec3 vNormal; varying vec3 vView;
        void main() {
          float edge = pow(1.0 - abs(dot(normalize(vNormal), normalize(vView))), 1.5);
          float fade = pow(1.0 - vH, 1.6);
          float shimmer = 0.9 + 0.1 * sin(vH * 40.0 - uTime * 1.2);
          gl_FragColor = vec4(uColor, uOpacity * fade * (0.35 + edge) * shimmer);
        }`,
      transparent: true, depthWrite: false, side: THREE.DoubleSide,
      blending: this.c.additive ? THREE.AdditiveBlending : THREE.NormalBlending,
    });
    const beam = new THREE.Mesh(beamGeom, beamMaterial);
    beam.position.y = floorY + 0.09 + beamH / 2;
    this.scene.add(beam);

    // rings travelling up the beam
    for (let i = 0; i < 4; i++) {
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.98, 1, 96),
        new THREE.MeshBasicMaterial({ color: this.holo, transparent: true, opacity: 0.4, side: THREE.DoubleSide, depthWrite: false,
          blending: this.c.additive ? THREE.AdditiveBlending : THREE.NormalBlending }));
      ring.rotation.x = -Math.PI / 2;
      this.rings.push(ring);
      this.scene.add(ring);
    }

    // light particles rising in the beam
    const count = 160;
    const pts = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      const h = Math.random();
      const r = (0.13 + h * 0.6) * Math.sqrt(Math.random());
      const a = Math.random() * Math.PI * 2;
      pts.set([Math.cos(a) * r, floorY + 0.1 + h * 1.15, Math.sin(a) * r], i * 3);
    }
    const pg = new THREE.BufferGeometry();
    pg.setAttribute('position', new THREE.BufferAttribute(pts, 3));
    // they rise on the graphics card: no buffer upload per frame, and the same speed at any frame rate
    const bottom = floorY + 0.07, span = 1.18;
    this.particles = new THREE.Points(pg, new THREE.ShaderMaterial({
      uniforms: { uColor: { value: this.holo }, uOpacity: { value: this.c.additive ? 0.8 : 0.6 }, uTime: this.time,
        uScale: this.particleScale },
      vertexShader: `
        uniform float uTime; uniform float uScale;
        void main() {
          vec3 p = position;
          p.y = ${bottom.toFixed(3)} + mod(p.y - ${bottom.toFixed(3)} + uTime * 0.3, ${span.toFixed(2)});
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_PointSize = 0.018 * uScale / -mv.z;
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: `
        uniform vec3 uColor; uniform float uOpacity;
        void main() { gl_FragColor = vec4(uColor, uOpacity); }`,
      transparent: true, depthWrite: false, blending: this.c.additive ? THREE.AdditiveBlending : THREE.NormalBlending,
    }));
    this.scene.add(this.particles);
  }

  // ------------------------------------------------------------------ the engine (V8, crank along x, front at -x)
  private buildEngine(): void {
    const e = this.engine;
    const xs = [-0.33, -0.11, 0.11, 0.33];

    // crankcase and oil pan
    e.add(this.part(new THREE.BoxGeometry(1.0, 0.3, 0.5), { pos: [0, 0, 0] }));
    const pan = this.part(new THREE.BoxGeometry(0.88, 0.13, 0.42), { pos: [0, -0.215, 0] });
    pan.add(this.part(new THREE.BoxGeometry(0.5, 0.06, 0.3), { pos: [0.1, -0.09, 0] }));
    e.add(this.explodes(pan, [0, -0.32, 0]));

    // crankshaft (visible through the block) and flywheel
    const shaft = this.part(new THREE.CylinderGeometry(0.028, 0.028, 1.12, 16), { rot: [0, 0, Math.PI / 2], fill: 2 });
    this.crank.add(shaft);
    xs.forEach((x, i) => {
      const throwArm = this.part(new THREE.BoxGeometry(0.05, 0.13, 0.035), { pos: [x, 0.04, 0], fill: 2 });
      throwArm.rotation.x = (i % 2) * Math.PI;
      this.crank.add(throwArm);
    });
    e.add(this.crank);
    const fw = this.part(new THREE.CylinderGeometry(0.22, 0.22, 0.035, 48), { rot: [0, 0, Math.PI / 2] });
    this.flywheel.add(fw);
    const gear = this.part(new THREE.TorusGeometry(0.225, 0.012, 6, 64), { rot: [0, Math.PI / 2, 0], lineScale: 0.5 });
    this.flywheel.add(gear);
    const fwHolder = new THREE.Group();
    fwHolder.position.set(0.55, 0, 0);
    fwHolder.add(this.flywheel);
    e.add(this.explodes(fwHolder, [0.38, 0, 0]));

    // two cylinder banks at ±45°
    for (const side of [1, -1]) {
      const bank = new THREE.Group();
      bank.rotation.x = side * Math.PI / 4;
      bank.add(this.part(new THREE.BoxGeometry(1.0, 0.32, 0.28), { pos: [0, 0.3, 0] }));
      xs.forEach((x, i) => {
        bank.add(this.part(new THREE.CylinderGeometry(0.058, 0.058, 0.3, 24, 1, true), { pos: [x, 0.3, 0], fill: 0.8, lineScale: 0.6 }));
        const piston = this.part(new THREE.CylinderGeometry(0.052, 0.052, 0.06, 24), { pos: [x, 0.27, 0], fill: 3, color: new THREE.Color(this.c.accent) });
        bank.add(piston);
        this.pistons.push({ mesh: piston, phase: i * Math.PI / 2 + (side > 0 ? 0 : Math.PI / 4) });
      });
      const head = this.part(new THREE.BoxGeometry(1.02, 0.09, 0.32), { pos: [0, 0.505, 0] });
      bank.add(this.explodes(head, [0, 0.12, 0]));
      const cover = new THREE.Group();
      cover.position.set(0, 0.585, 0);
      cover.add(this.part(new THREE.CapsuleGeometry(0.1, 0.78, 6, 16), { rot: [0, 0, Math.PI / 2], edge: 35 }));
      cover.scale.set(1, 0.55, 1.15);
      for (let r = -2; r <= 2; r++) cover.add(this.part(new THREE.BoxGeometry(0.012, 0.03, 0.18), { pos: [r * 0.12, 0.1, 0], lineScale: 0.5 }));
      bank.add(this.explodes(cover, [0, 0.13, 0]));
      const coils = new THREE.Group();
      coils.position.set(0, 0.66, 0.06 * side);
      xs.forEach((x) => coils.add(this.part(new THREE.CylinderGeometry(0.018, 0.022, 0.07, 12), { pos: [x, 0, 0], color: new THREE.Color(this.c.accent) })));
      bank.add(this.explodes(coils, [0, 0.2, 0]));

      // exhaust headers on the outer side, merging into a collector
      const headers = new THREE.Group();
      xs.forEach((x) => {
        const port = new THREE.Vector3(x, 0.46, 0.17).applyAxisAngle(new THREE.Vector3(1, 0, 0), bank.rotation.x);
        const curve = new THREE.CatmullRomCurve3([
          port,
          port.clone().add(new THREE.Vector3(0, -0.05, 0.14 * side)),
          new THREE.Vector3(x * 0.5 + 0.12, -0.02, 0.5 * side),
          new THREE.Vector3(0.3, -0.12, 0.52 * side),
        ]);
        headers.add(this.part(new THREE.TubeGeometry(curve, 24, 0.022, 6), { lineScale: 0.45, edge: 40 }));
      });
      headers.add(this.part(new THREE.CylinderGeometry(0.035, 0.035, 0.3, 16), { pos: [0.44, -0.17, 0.52 * side], rot: [0, 0, Math.PI / 2 + 0.3] }));   // pipe going back and down
      const headerHolder = new THREE.Group();
      headerHolder.add(headers);
      e.add(this.explodes(headerHolder, [0, 0, 0.3 * side]));
      e.add(bank);
    }

    // intake: plenum, eight runners and the throttle body at the front
    const intake = new THREE.Group();
    intake.add(this.part(new THREE.BoxGeometry(0.74, 0.1, 0.2), { pos: [0, 0.72, 0] }));
    intake.add(this.part(new THREE.CylinderGeometry(0.065, 0.065, 0.14, 24), { pos: [-0.44, 0.72, 0], rot: [0, 0, Math.PI / 2], color: new THREE.Color(this.c.accent) }));
    for (const side of [1, -1]) {
      xs.forEach((x) => {
        const port = new THREE.Vector3(x, 0.5, -0.15).applyAxisAngle(new THREE.Vector3(1, 0, 0), side * Math.PI / 4);
        const curve = new THREE.CatmullRomCurve3([
          new THREE.Vector3(x, 0.72, 0.09 * side), new THREE.Vector3(x, 0.74, 0.2 * side), port,
        ]);
        intake.add(this.part(new THREE.TubeGeometry(curve, 16, 0.026, 6), { lineScale: 0.45, edge: 40 }));
      });
    }
    e.add(this.explodes(intake, [0.42, 0.06, 0]));   // sideways: the view stays below the headline

    // front: timing cover and the belt drive (crank, water pump, alternator, AC, idler)
    const front = new THREE.Group();
    front.position.x = -0.53;
    front.add(this.part(new THREE.BoxGeometry(0.04, 0.6, 0.46), { pos: [0, 0.18, 0], fill: 0.7 }));
    const pulleys: [number, number, number][] = [[0, 0, 0.12], [0.3, 0, 0.075], [0.47, 0.27, 0.06], [0.06, -0.3, 0.075], [0.2, 0.2, 0.04]];
    for (const [y, z, r] of pulleys) {
      front.add(this.part(new THREE.CylinderGeometry(r, r, 0.04, 36), { pos: [-0.06, y, z], rot: [0, 0, Math.PI / 2], fill: 1.5 }));
    }
    front.add(this.part(new THREE.CylinderGeometry(0.085, 0.085, 0.16, 24), { pos: [0.04, 0.47, 0.27], rot: [0, 0, Math.PI / 2] }));    // alternator body
    front.add(this.part(new THREE.CylinderGeometry(0.075, 0.075, 0.15, 24), { pos: [0.04, 0.06, -0.3], rot: [0, 0, Math.PI / 2] }));   // AC compressor
    const centre = new THREE.Vector2(0.2, 0);
    const around = pulleys.map(([y, z, r]) => {
      const d = new THREE.Vector2(y, z).sub(centre).normalize();
      return { a: Math.atan2(d.y, d.x), p: new THREE.Vector3(-0.06, y + d.x * (r + 0.008), z + d.y * (r + 0.008)) };
    }).sort((m, n) => m.a - n.a).map((m) => m.p);
    const belt = new THREE.CatmullRomCurve3(around, true, 'centripetal');
    front.add(this.part(new THREE.TubeGeometry(belt, 120, 0.008, 4, true), { lineScale: 0.4, edge: 60, color: new THREE.Color(this.c.accent) }));
    e.add(this.explodes(front, [-0.42, 0, 0]));
  }
}
