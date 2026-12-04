// 3D twin of the FANUC M-20iD/25: FANUC's official meshes on the URDF joint chain.
// Joint values arrive in controller (teach-pendant) terms; the drawn J3 is J3 + J2 (FANUC J2/J3 interaction).
import * as THREE from 'three';
import { ColladaLoader } from 'three/addons/loaders/ColladaLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import type { RobotInfo } from '../../app/live';

const MESH_BASE = '/models/fanuc-m20id-25/';
const LINK_FILES = ['base', 'j1', 'j2', 'j3', 'j4', 'j5', 'j6'];
const FANUC_YELLOW = new THREE.Color('#f2b800');
const DEG = Math.PI / 180;
const THEMES = {
  dark: { bg: '#0E1116', grid1: '#2b3a4a', grid2: '#1c2530' },
  light: { bg: '#EEF0F3', grid1: '#b8c0cb', grid2: '#d5dbe2' },
};

function retint(material: THREE.MeshStandardMaterial) {
  const hsl = { h: 0, s: 0, l: 0 };
  material.color.getHSL(hsl);
  if (hsl.h > 0.09 && hsl.h < 0.2 && hsl.s > 0.5 && hsl.l > 0.15) material.color.copy(FANUC_YELLOW);
}

export class Twin {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(40, 1, 0.05, 50);
  private controls: OrbitControls;
  private root = new THREE.Group();
  private links: THREE.Object3D[];
  private joints: THREE.Group[] = [];
  private axes: THREE.Vector3[];
  private flange = new THREE.Object3D();
  private grid: THREE.GridHelper;
  private trailPositions: Float32Array;
  private trailCount = 0;
  private trail: THREE.Line;
  private target: number[] | null = null;
  private shown: number[] | null = null;
  private observer: ResizeObserver;
  private ghost = false;
  private canvas: HTMLCanvasElement;

  constructor(canvas: HTMLCanvasElement, robot: RobotInfo, theme: 'dark' | 'light') {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.camera.position.set(2.6, 2.0, 3.0);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.target.set(0.3, 0.8, 0);
    this.controls.enableDamping = true;

    this.scene.add(new THREE.HemisphereLight('#dfe8ff', '#1a1f26', 1.2));
    const sun = new THREE.DirectionalLight('#ffffff', 2.2);
    sun.position.set(3, 5, 2);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    Object.assign(sun.shadow.camera, { left: -3, right: 3, top: 3, bottom: -3 });
    this.scene.add(sun);
    this.grid = new THREE.GridHelper(6, 24);
    this.scene.add(this.grid);
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(6, 6), new THREE.ShadowMaterial({ opacity: 0.3 }));
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    this.scene.add(floor);
    this.setTheme(theme);

    this.root.rotation.x = -Math.PI / 2;           // ROS/FANUC z-up -> three.js y-up
    this.scene.add(this.root);
    this.links = [this.root];
    robot.origins.forEach((origin, i) => {
      const frame = new THREE.Group();
      frame.position.set(origin[0], origin[1], origin[2]);
      const joint = new THREE.Group();
      frame.add(joint);
      this.links[i].add(frame);
      this.joints.push(joint);
      this.links.push(joint);
    });
    this.axes = robot.axis_vectors.map((a) => new THREE.Vector3(a[0], a[1], a[2]));
    this.flange.position.set(robot.flange[0], robot.flange[1], robot.flange[2]);
    this.joints[5].add(this.flange);

    this.trailPositions = new Float32Array(600 * 3);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(this.trailPositions, 3));
    this.trail = new THREE.Line(geometry, new THREE.LineBasicMaterial({ color: '#338ced' }));
    this.trail.frustumCulled = false;
    this.scene.add(this.trail);
    this.apply([0, 0, 0, 0, -90, 0]);

    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(canvas);
    this.resize();
    this.renderer.setAnimationLoop(() => this.frame());
  }

  async load(): Promise<void> {
    const loader = new ColladaLoader();
    const scenes = await Promise.all(LINK_FILES.map((name) => loader.loadAsync(MESH_BASE + name + '.dae')));
    scenes.forEach((collada, i) => {
      const scene = collada!.scene;
      scene.rotation.set(0, 0, 0);                 // already inside the z-up root
      scene.traverse((object) => {
        const mesh = object as THREE.Mesh;
        if (!mesh.isMesh) return;
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        const swap = (m: THREE.Material) => {
          const pbr = new THREE.MeshStandardMaterial({ color: (m as THREE.MeshPhongMaterial).color, roughness: 0.5, metalness: 0.15 });
          retint(pbr);
          return pbr;
        };
        mesh.material = Array.isArray(mesh.material) ? mesh.material.map(swap) : swap(mesh.material);
      });
      this.links[i].add(scene);
    });
  }

  setTheme(theme: 'dark' | 'light') {
    const t = THEMES[theme];
    this.scene.background = new THREE.Color(t.bg);
    const materials = this.grid.material as THREE.LineBasicMaterial;
    materials.color = new THREE.Color(t.grid1);
  }

  /** Controller-terms joints (deg); null = no fresh data (robot drawn semi-transparent, nothing invented). */
  setTarget(q: number[] | null) {
    this.target = q ? q.slice() : null;
    if (q && !this.shown) this.shown = q.slice();
    this.setGhost(q === null);
  }

  private setGhost(on: boolean) {
    if (on === this.ghost) return;
    this.ghost = on;
    this.root.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh) return;
      (Array.isArray(mesh.material) ? mesh.material : [mesh.material]).forEach((m) => {
        m.transparent = on;
        m.opacity = on ? 0.35 : 1;
      });
    });
  }

  clearTrail() {
    this.trailCount = 0;
    this.trail.geometry.setDrawRange(0, 0);
  }

  private apply(q: number[]) {
    const urdf = q.map((v) => v * DEG);
    urdf[2] += urdf[1];
    this.joints.forEach((joint, i) => joint.quaternion.setFromAxisAngle(this.axes[i], urdf[i]));
  }

  private frame() {
    if (this.target && this.shown) {
      const target = this.target;
      this.shown = this.shown.map((v, i) => (Math.abs(target[i] - v) > 20 ? target[i] : v + (target[i] - v) * 0.5));
      this.apply(this.shown);
      this.root.updateMatrixWorld(true);
      const p = new THREE.Vector3();
      this.flange.getWorldPosition(p);
      if (this.trailCount < 600) this.trailCount += 1;
      else this.trailPositions.copyWithin(0, 3);
      this.trailPositions.set([p.x, p.y, p.z], (this.trailCount - 1) * 3);
      this.trail.geometry.setDrawRange(0, this.trailCount);
      this.trail.geometry.attributes.position.needsUpdate = true;
    }
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  }

  private resize() {
    const w = this.canvas.clientWidth;
    const h = this.canvas.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  dispose() {
    this.renderer.setAnimationLoop(null);
    this.observer.disconnect();
    this.controls.dispose();
    this.renderer.dispose();
  }
}
