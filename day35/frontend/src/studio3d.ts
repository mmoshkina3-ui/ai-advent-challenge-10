import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import {
  ACESFilmicToneMapping,
  AdditiveBlending,
  AmbientLight,
  BoxGeometry,
  BufferGeometry,
  CapsuleGeometry,
  CircleGeometry,
  Clock,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DoubleSide,
  Float32BufferAttribute,
  FogExp2,
  Group,
  HemisphereLight,
  LatheGeometry,
  Mesh,
  MeshBasicMaterial,
  MeshPhysicalMaterial,
  MeshStandardMaterial,
  Object3D,
  PCFSoftShadowMap,
  PMREMGenerator,
  PerspectiveCamera,
  Plane,
  PlaneGeometry,
  PointLight,
  Raycaster,
  Scene,
  SphereGeometry,
  SpotLight,
  SRGBColorSpace,
  Vector2,
  Vector3,
  WebGLRenderer,
} from "three";
import { cameraChip, kelvinToRgb, PRESET_LABELS, type Brief, type LightRole, type ShootPlan } from "@day35/shared";
import { planToWorld, powerToPercent, subjectKindFromBrief, worldToPlan, type SubjectKind } from "./studio-support.js";

export interface LightPatch {
  x?: number;
  y?: number;
  kelvin?: number;
  power?: string;
}

export interface StudioHooks {
  onSelect: (id: string) => void;
  onPatch: (id: string, patch: LightPatch) => void;
  onCapture: (url: string, caption: string) => void;
}

export interface StudioController {
  sync: (plan: ShootPlan, brief: Brief | null, selectedId: string | null, neon: boolean) => void;
  setRunning: (running: boolean) => void;
  destroy: () => void;
}

const HEIGHT: Record<LightRole, number> = {
  key: 1.9,
  fill: 1.15,
  rim: 2.2,
  window: 1.75,
  practical: 1.4,
};

const NEON: Record<LightRole, { x: number; y: number; kelvin: number; power: number; color: string }> = {
  key: { x: 24, y: 34, kelvin: 7500, power: 170, color: "#35f0ff" },
  fill: { x: 78, y: 58, kelvin: 4500, power: 42, color: "#7d5cff" },
  rim: { x: 66, y: 16, kelvin: 3200, power: 155, color: "#ff2bd6" },
  window: { x: 12, y: 22, kelvin: 6500, power: 85, color: "#3d7dff" },
  practical: { x: 84, y: 28, kelvin: 2700, power: 110, color: "#ff3d8a" },
};

interface Rig {
  id: string;
  role: LightRole;
  group: Group;
  head: Group;
  stand: Mesh;
  spot: SpotLight | null;
  point: PointLight | null;
  glow: MeshStandardMaterial;
  cone: Mesh;
  coneMat: MeshBasicMaterial;
  ring: Mesh;
  kelvin: number;
  power: number;
  height: number;
  enabled: boolean;
  goalX: number;
  goalZ: number;
  goalKelvin: number;
  goalPower: number;
  goalHeight: number;
  goalColor: Color;
  override: boolean;
  gain: number;
}

type ViewName = "wide" | "lens" | "top" | "free";

interface CamGoal {
  pos: Vector3;
  target: Vector3;
  fov: number;
}

export function mountStudio(shell: HTMLElement, hooks: StudioHooks): StudioController {
  const studio = new LightStudio(shell, hooks);
  return studio;
}

class LightStudio implements StudioController {
  private readonly renderer: WebGLRenderer;
  private readonly scene = new Scene();
  private readonly camera: PerspectiveCamera;
  private readonly controls: OrbitControls;
  private readonly clock = new Clock();
  private readonly raycaster = new Raycaster();
  private readonly pointer = new Vector2();
  private readonly aim = new Vector3(0, 1.05, 0);
  private readonly aimNode = new Object3D();
  private readonly scratch = new Vector3();
  private readonly floor = new Plane(new Vector3(0, 1, 0), 0);
  private readonly hit = new Vector3();
  private readonly rigs = new Map<string, Rig>();
  private readonly neonDrag = new Map<string, { x: number; y: number }>();
  private subject: Group | null = null;
  private cameraProp: Group;
  private plan: ShootPlan | null = null;
  private briefId: string | null = null;
  private manualKind: SubjectKind | null = null;
  private kind: SubjectKind = "portrait";
  private selectedId: string | null = null;
  private neon = false;
  private smoke = false;
  private view: ViewName = "wide";
  private camGoal: CamGoal | null = null;
  private running = false;
  private raf = 0;
  private dragging: Rig | null = null;
  private audio: AudioContext | null = null;
  private readonly ui: {
    kelvin: HTMLInputElement;
    power: HTMLInputElement;
    height: HTMLInputElement;
    kelvinRead: HTMLElement;
    powerRead: HTMLElement;
    heightRead: HTMLElement;
    name: HTMLElement;
    panel: HTMLElement;
    toggle: HTMLButtonElement;
    flash: HTMLElement;
  };

  constructor(private readonly shell: HTMLElement, private readonly hooks: StudioHooks) {
    this.shell.replaceChildren();
    let renderer: WebGLRenderer;
    try {
      renderer = new WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true });
    } catch (error) {
      const message = error instanceof Error ? error.message : "WebGL";
      throw new Error(`WebGL недоступен: ${message}`);
    }
    this.renderer = renderer;
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    this.renderer.setClearColor(0x12141c, 1);
    this.renderer.outputColorSpace = SRGBColorSpace;
    this.renderer.toneMapping = ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 0.92;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = PCFSoftShadowMap;
    this.renderer.domElement.dataset.field = "studio-canvas";
    this.renderer.domElement.className = "studio-canvas";
    this.shell.append(this.renderer.domElement);

    this.scene.background = new Color(0x12141c);
    this.camera = new PerspectiveCamera(36, 1, 0.08, 40);
    this.camera.position.set(2.6, 2.05, 3.35);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.enablePan = false;
    this.controls.minDistance = 1.35;
    this.controls.maxDistance = 9;
    this.controls.maxPolarAngle = Math.PI / 2 - 0.06;
    this.controls.target.set(0, 1.05, -0.15);
    this.controls.addEventListener("start", () => {
      this.camGoal = null;
      this.view = "free";
      this.markButtons();
    });

    this.scene.add(new HemisphereLight(0xd5dbe8, 0x2a241c, 0.42));
    this.scene.add(new AmbientLight(0xfff4e8, 0.06));
    this.scene.add(buildCyclorama());
    this.cameraProp = buildCameraProp();
    this.scene.add(this.cameraProp);
    this.aimNode.position.copy(this.aim);
    this.scene.add(this.aimNode);
    this.installEnvironment();

    this.ui = this.buildUi();
    this.bindUi();
    this.resize();
    const observer = new ResizeObserver(() => this.resize());
    observer.observe(this.shell);
    this.shell.dataset.observer = "1";
  }

  sync(plan: ShootPlan, brief: Brief | null, selectedId: string | null, neon: boolean): void {
    const neonChanged = neon !== this.neon;
    this.plan = plan;
    this.neon = neon;
    if (!neon) this.neonDrag.clear();
    const briefId = brief?.id ?? null;
    if (briefId !== this.briefId) {
      this.briefId = briefId;
      this.manualKind = null;
    }
    this.placeSubject(this.manualKind ?? subjectKindFromBrief(brief));
    this.syncRigs(plan);
    const nextSelected = this.rigs.has(selectedId || "") ? selectedId : this.rigs.keys().next().value ?? null;
    this.selectedId = nextSelected ?? null;
    this.applyGoals(neonChanged);
    this.markButtons();
    this.paintPanel(false);
    if (this.view === "lens") this.frame("lens", false);
    this.shell.dataset.studioKind = this.kind;
  }

  setRunning(running: boolean): void {
    this.running = running;
    if (running && !this.raf) this.raf = requestAnimationFrame(this.loop);
  }

  destroy(): void {
    this.running = false;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.controls.dispose();
    this.renderer.dispose();
  }

  private loop = (): void => {
    this.raf = 0;
    if (!this.running) return;
    this.tick();
    this.raf = requestAnimationFrame(this.loop);
  };

  private tick(): void {
    const dt = Math.min(0.05, this.clock.getDelta());
    const k = 1 - Math.exp(-dt * 4.2);
    this.resize();
    for (const rig of this.rigs.values()) {
      if (this.dragging !== rig) {
        rig.group.position.x += (rig.goalX - rig.group.position.x) * k;
        rig.group.position.z += (rig.goalZ - rig.group.position.z) * k;
      }
      rig.height += (rig.goalHeight - rig.height) * k;
      rig.kelvin += (rig.goalKelvin - rig.kelvin) * k;
      rig.power += (rig.goalPower - rig.power) * k;
      rig.gain += ((rig.enabled ? 1 : 0) - rig.gain) * k;
      const target = rig.override ? rig.goalColor : colorFromKelvin(rig.kelvin);
      rig.glow.emissive.lerp(target, k);
      rig.coneMat.color.copy(rig.glow.emissive);
      const spot = rig.spot;
      const point = rig.point;
      if (spot) spot.color.copy(rig.glow.emissive);
      if (point) point.color.copy(rig.glow.emissive);
      const power = Math.max(0, rig.power) / 100 * rig.gain;
      if (spot) spot.intensity = power * 900;
      if (point) point.intensity = power * 18;
      rig.stand.scale.y = Math.max(0.2, rig.height);
      rig.stand.position.y = rig.height / 2;
      rig.head.position.y = rig.height;
      rig.head.lookAt(this.aim.x, this.aim.y, this.aim.z);
      const origin = rig.head.getWorldPosition(this.scratch);
      if (spot) {
        spot.position.copy(origin);
        spot.target = this.aimNode;
      }
      if (point) point.position.copy(origin);
      const distance = Math.max(0.4, origin.distanceTo(this.aim));
      const width = rig.role === "rim" ? 0.38 : rig.role === "window" ? 1.35 : rig.role === "fill" ? 1.15 : 0.9;
      rig.cone.scale.set(width, width, distance);
      const beam = this.smoke ? 0.22 : 0.055;
      rig.coneMat.opacity = beam * rig.gain * Math.min(1, rig.power / 80);
      rig.cone.visible = rig.gain > 0.04 && rig.power > 2;
      rig.ring.visible = rig.id === this.selectedId;
      (rig.ring.material as MeshBasicMaterial).color.copy(rig.glow.emissive);
    }
    const wheel = this.subject?.getObjectByName("wheel");
    if (wheel) wheel.rotation.y += dt * 1.5;
    this.aimNode.position.copy(this.aim);
    this.cameraProp.visible = this.view !== "lens";
    this.cameraProp.position.copy(this.cameraAnchor());
    this.cameraProp.lookAt(this.aim.x, this.aim.y, this.aim.z);
    if (this.camGoal) {
      this.camera.position.lerp(this.camGoal.pos, k);
      this.controls.target.lerp(this.camGoal.target, k);
      this.camera.fov += (this.camGoal.fov - this.camera.fov) * k;
      this.camera.updateProjectionMatrix();
      if (this.camera.position.distanceTo(this.camGoal.pos) < 0.03) this.camGoal = null;
    }
    if (this.smoke) {
      if (!this.scene.fog) this.scene.fog = new FogExp2(0x1a1c24, 0.055);
    } else {
      this.scene.fog = null;
    }
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
    if (this.renderer.domElement.width > 2) this.shell.dataset.studioReady = "1";
    this.paintPanel(true);
  }

  private syncRigs(plan: ShootPlan): void {
    const ids = new Set(plan.lightingSetup.sources.map((source) => source.id));
    for (const [id, rig] of this.rigs) {
      if (ids.has(id)) continue;
      this.scene.remove(rig.group);
      if (rig.spot) this.scene.remove(rig.spot);
      if (rig.point) this.scene.remove(rig.point);
      this.rigs.delete(id);
    }
    for (const source of plan.lightingSetup.sources) {
      if (this.rigs.has(source.id)) continue;
      const rig = createRig(source.id, source.role);
      const world = planToWorld(source.x, source.y);
      rig.group.position.set(world.x, 0, world.z);
      rig.goalX = world.x;
      rig.goalZ = world.z;
      rig.kelvin = source.kelvin;
      rig.goalKelvin = source.kelvin;
      rig.power = powerToPercent(source.power);
      rig.goalPower = rig.power;
      rig.height = HEIGHT[source.role];
      rig.goalHeight = rig.height;
      rig.glow.emissive.copy(colorFromKelvin(source.kelvin));
      this.rigs.set(source.id, rig);
      if (rig.spot) rig.spot.target = this.aimNode;
      this.scene.add(rig.group);
      if (rig.spot) this.scene.add(rig.spot);
      if (rig.point) this.scene.add(rig.point);
    }
  }

  private applyGoals(neonChanged: boolean): void {
    const plan = this.plan;
    if (!plan) return;
    const subject = planToWorld(plan.lightingSetup.subject.x, plan.lightingSetup.subject.y);
    this.aim.set(subject.x, this.kind === "product" ? 0.9 : 1.12, subject.z);
    this.aimNode.position.copy(this.aim);
    if (this.subject) this.subject.position.set(subject.x, 0, subject.z);
    for (const source of plan.lightingSetup.sources) {
      const rig = this.rigs.get(source.id);
      if (!rig) continue;
      if (rig.spot) rig.spot.target = this.aimNode;
      if (this.neon) {
        const neon = NEON[rig.role];
        const dragged = this.neonDrag.get(source.id);
        const world = planToWorld(dragged?.x ?? neon.x, dragged?.y ?? neon.y);
        rig.goalX = world.x;
        rig.goalZ = world.z;
        if (neonChanged) {
          rig.override = true;
          rig.goalColor = new Color(neon.color);
          rig.goalKelvin = neon.kelvin;
          rig.goalPower = neon.power;
        } else if (!rig.override) {
          rig.goalKelvin = source.kelvin;
          rig.goalPower = powerToPercent(source.power);
          rig.goalColor = colorFromKelvin(source.kelvin);
        }
      } else {
        const world = planToWorld(source.x, source.y);
        rig.goalX = world.x;
        rig.goalZ = world.z;
        rig.override = false;
        rig.goalKelvin = source.kelvin;
        rig.goalPower = powerToPercent(source.power);
        rig.goalColor = colorFromKelvin(source.kelvin);
      }
    }
  }

  private placeSubject(kind: SubjectKind): void {
    if (this.subject && this.kind === kind) return;
    if (this.subject) {
      this.scene.remove(this.subject);
      disposeGroup(this.subject);
    }
    this.kind = kind;
    this.subject = kind === "ceramics" ? buildCeramics() : kind === "product" ? buildProduct() : buildPortrait();
    this.scene.add(this.subject);
    this.markButtons();
  }

  private frame(view: ViewName, animate: boolean): void {
    this.view = view;
    const goal = this.goalFor(view);
    this.markButtons();
    if (!animate) {
      this.camera.position.copy(goal.pos);
      this.controls.target.copy(goal.target);
      this.camera.fov = goal.fov;
      this.camera.updateProjectionMatrix();
      this.camGoal = null;
      return;
    }
    this.camGoal = goal;
  }

  private goalFor(view: ViewName): CamGoal {
    if (view === "top") {
      return { pos: new Vector3(0.01, 7.2, 0.02), target: new Vector3(0, 0, 0), fov: 38 };
    }
    if (view === "lens") {
      const eye = this.cameraAnchor();
      const focal = this.plan?.camera.focalLengthMm ?? 50;
      const fov = (2 * Math.atan(12 / Math.max(14, focal)) * 180) / Math.PI;
      return { pos: eye, target: this.aim.clone(), fov: Math.min(55, Math.max(18, fov)) };
    }
    return { pos: new Vector3(2.6, 2.05, 3.35), target: new Vector3(0, 1.05, -0.15), fov: 36 };
  }

  private cameraAnchor(): Vector3 {
    const plan = this.plan;
    const spot = plan ? planToWorld(plan.lightingSetup.cameraPos.x, plan.lightingSetup.cameraPos.y) : { x: 0, z: 2.4 };
    return new Vector3(spot.x, 1.42, spot.z);
  }

  private resize(): void {
    const width = this.shell.clientWidth;
    const height = this.shell.clientHeight;
    if (width < 2 || height < 2) return;
    const pixelWidth = Math.floor(width * Math.min(window.devicePixelRatio || 1, 1.5));
    if (this.renderer.domElement.width === pixelWidth && this.camera.aspect.toFixed(3) === (width / height).toFixed(3)) return;
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
  }

  private installEnvironment(): void {
    try {
      const pmrem = new PMREMGenerator(this.renderer);
      const room = new RoomEnvironment();
      const target = pmrem.fromScene(room, 0.04);
      this.scene.environment = target.texture;
      this.scene.environmentIntensity = 0.16;
      pmrem.dispose();
    } catch {
      this.scene.environment = null;
    }
  }

  private buildUi(): LightStudio["ui"] {
    const toolbar = document.createElement("div");
    toolbar.className = "studio-toolbar";
    toolbar.innerHTML = [
      button("data-subject", "ceramics", "Керамика"),
      button("data-subject", "portrait", "Портрет"),
      button("data-subject", "product", "Предметка"),
      button("data-camera-view", "wide", "Общий вид"),
      button("data-camera-view", "lens", "Из объектива камеры"),
      button("data-camera-view", "top", "Сверху"),
      `<button type="button" data-smoke aria-pressed="false">Дым-машина</button>`,
      `<button type="button" data-capture>Снять кадр</button>`,
    ].join("");
    const panel = document.createElement("aside");
    panel.className = "studio-panel";
    panel.dataset.field = "light-panel";
    panel.hidden = true;
    panel.innerHTML = `
      <p class="sheet">Источник</p>
      <h3 data-field="light-name"></h3>
      <label>Кельвины <b data-field="kelvin-read"></b>
        <input data-field="kelvin" type="range" min="2700" max="7500" step="50" value="5200" />
      </label>
      <label>Мощность <b data-field="power-read"></b>
        <input data-field="power" type="range" min="0" max="200" step="1" value="70" />
      </label>
      <label>Высота <b data-field="height-read"></b>
        <input data-field="height" type="range" min="0.4" max="3.2" step="0.05" value="1.8" />
      </label>
      <button type="button" data-field="power-toggle" aria-pressed="true">Вкл</button>
    `;
    const flash = document.createElement("div");
    flash.className = "studio-flash";
    flash.dataset.field = "flash";
    this.shell.append(toolbar, panel, flash);
    const required = (selector: string): HTMLElement => {
      const node = panel.querySelector<HTMLElement>(selector);
      if (!node) throw new Error("нет панели света");
      return node;
    };
    return {
      kelvin: required("[data-field=kelvin]") as HTMLInputElement,
      power: required("[data-field=power]") as HTMLInputElement,
      height: required("[data-field=height]") as HTMLInputElement,
      kelvinRead: required("[data-field=kelvin-read]"),
      powerRead: required("[data-field=power-read]"),
      heightRead: required("[data-field=height-read]"),
      name: required("[data-field=light-name]"),
      panel,
      toggle: required("[data-field=power-toggle]") as HTMLButtonElement,
      flash,
    };
  }

  private bindUi(): void {
    this.shell.addEventListener("click", (event) => {
      const raw = event.target;
      const target = raw instanceof Element ? raw : raw instanceof Node ? raw.parentElement : null;
      if (!target) return;
      const subject = target.closest<HTMLButtonElement>("button[data-subject]");
      const view = target.closest<HTMLButtonElement>("[data-camera-view]");
      const smoke = target.closest<HTMLButtonElement>("[data-smoke]");
      const capture = target.closest<HTMLButtonElement>("[data-capture]");
      if (subject?.dataset.subject === "ceramics" || subject?.dataset.subject === "portrait" || subject?.dataset.subject === "product") {
        this.manualKind = subject.dataset.subject;
        this.placeSubject(this.manualKind);
        this.applyGoals(false);
        event.stopPropagation();
        return;
      }
      if (view?.dataset.cameraView === "wide" || view?.dataset.cameraView === "lens" || view?.dataset.cameraView === "top") {
        this.frame(view.dataset.cameraView, true);
        event.stopPropagation();
        return;
      }
      if (smoke) {
        this.smoke = !this.smoke;
        smoke.setAttribute("aria-pressed", this.smoke ? "true" : "false");
        smoke.classList.toggle("active", this.smoke);
        event.stopPropagation();
        return;
      }
      if (capture) {
        this.capture();
        event.stopPropagation();
      }
    });
    this.ui.kelvin.addEventListener("input", () => this.commitPanel("kelvin"));
    this.ui.power.addEventListener("input", () => this.commitPanel("power"));
    this.ui.height.addEventListener("input", () => this.commitPanel("height"));
    this.ui.toggle.addEventListener("click", (event) => {
      event.stopPropagation();
      const rig = this.currentRig();
      if (!rig) return;
      rig.enabled = !rig.enabled;
      this.paintPanel(false);
    });
    const canvas = this.renderer.domElement;
    canvas.addEventListener("pointerdown", (event) => this.pointerDown(event), true);
    window.addEventListener("pointermove", (event) => this.pointerMove(event));
    window.addEventListener("pointerup", () => this.pointerUp());
  }

  private pointerDown(event: PointerEvent): void {
    const rig = this.pick(event);
    if (!rig) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    this.dragging = rig;
    this.controls.enabled = false;
    this.selectedId = rig.id;
    this.hooks.onSelect(rig.id);
    this.paintPanel(false);
  }

  private pointerMove(event: PointerEvent): void {
    if (!this.dragging) return;
    const point = this.floorPoint(event);
    if (!point) return;
    this.dragging.group.position.x = point.x;
    this.dragging.group.position.z = point.z;
    this.dragging.goalX = point.x;
    this.dragging.goalZ = point.z;
    const plan = worldToPlan(point.x, point.z);
    if (this.neon) this.neonDrag.set(this.dragging.id, plan);
    else this.hooks.onPatch(this.dragging.id, plan);
  }

  private pointerUp(): void {
    if (!this.dragging) return;
    this.dragging = null;
    this.controls.enabled = true;
  }

  private pick(event: PointerEvent): Rig | null {
    if (!this.setPointer(event)) return null;
    const objects = [...this.rigs.values()].map((rig) => rig.group);
    const hits = this.raycaster.intersectObjects(objects, true);
    for (const hit of hits) {
      let node: Object3D | null = hit.object;
      while (node) {
        const id = node.userData.sourceId;
        if (typeof id === "string" && this.rigs.has(id)) return this.rigs.get(id) ?? null;
        node = node.parent;
      }
    }
    return null;
  }

  private floorPoint(event: PointerEvent): Vector3 | null {
    if (!this.setPointer(event)) return null;
    if (!this.raycaster.ray.intersectPlane(this.floor, this.hit)) return null;
    this.hit.x = Math.max(-3.05, Math.min(3.05, this.hit.x));
    this.hit.z = Math.max(-2.7, Math.min(3.05, this.hit.z));
    return this.hit;
  }

  private setPointer(event: PointerEvent): boolean {
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) return false;
    this.pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    this.pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointer, this.camera);
    return true;
  }

  private commitPanel(field: "kelvin" | "power" | "height"): void {
    const rig = this.currentRig();
    if (!rig || !this.plan) return;
    if (field === "height") {
      rig.goalHeight = Number(this.ui.height.value);
      rig.height = rig.goalHeight;
      this.paintPanel(false);
      return;
    }
    if (field === "kelvin") {
      const kelvin = clampInt(Number(this.ui.kelvin.value), 2700, 7500);
      rig.override = false;
      rig.goalKelvin = kelvin;
      rig.kelvin = kelvin;
      rig.goalColor = colorFromKelvin(kelvin);
      this.hooks.onPatch(rig.id, { kelvin, power: `${Math.round(rig.goalPower)}%` });
    } else {
      const power = clampInt(Number(this.ui.power.value), 0, 200);
      rig.goalPower = power;
      rig.power = power;
      if (this.neon) rig.override = false;
      this.hooks.onPatch(rig.id, { power: `${power}%` });
    }
    this.paintPanel(false);
  }

  private currentRig(): Rig | null {
    if (!this.selectedId) return null;
    return this.rigs.get(this.selectedId) ?? null;
  }

  private paintPanel(fromFrame: boolean): void {
    const rig = this.currentRig();
    this.ui.panel.hidden = !rig;
    if (!rig) return;
    const source = this.plan?.lightingSetup.sources.find((item) => item.id === rig.id);
    this.ui.name.textContent = source?.label || rig.role;
    if (!fromFrame || document.activeElement !== this.ui.kelvin) this.ui.kelvin.value = String(Math.round(rig.kelvin));
    if (!fromFrame || document.activeElement !== this.ui.power) this.ui.power.value = String(Math.round(rig.power));
    if (!fromFrame || document.activeElement !== this.ui.height) this.ui.height.value = rig.height.toFixed(2);
    this.ui.kelvinRead.textContent = `${Math.round(rig.kelvin)}K`;
    this.ui.powerRead.textContent = `${Math.round(rig.power)}%`;
    this.ui.heightRead.textContent = `${rig.height.toFixed(2)} м`;
    this.ui.toggle.textContent = rig.enabled ? "Вкл" : "Выкл";
    this.ui.toggle.setAttribute("aria-pressed", rig.enabled ? "true" : "false");
  }

  private capture(): void {
    if (!this.plan) return;
    this.playShutter();
    this.ui.flash.classList.remove("on");
    void this.ui.flash.offsetWidth;
    this.ui.flash.classList.add("on");
    this.renderer.render(this.scene, this.camera);
    let url = "";
    try {
      url = this.renderer.domElement.toDataURL("image/png");
    } catch {
      return;
    }
    if (!url.startsWith("data:image/png")) return;
    const preset = this.neon ? "Неон / Киберпанк" : PRESET_LABELS[this.plan.preset];
    const caption = `${preset} · ${cameraChip(this.plan.camera)} · ${viewLabel(this.view)}`;
    this.hooks.onCapture(url, caption);
  }

  private playShutter(): void {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    try {
      this.audio ??= new Ctx();
      const ctx = this.audio;
      if (ctx.state === "suspended") void ctx.resume();
      const now = ctx.currentTime;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "square";
      osc.frequency.setValueAtTime(1600, now);
      osc.frequency.exponentialRampToValueAtTime(220, now + 0.05);
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(0.045, now + 0.004);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.07);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.08);
      const length = Math.floor(ctx.sampleRate * 0.035);
      const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
      const data = buffer.getChannelData(0);
      for (let index = 0; index < length; index += 1) data[index] = (Math.random() * 2 - 1) * (1 - index / length);
      const noise = ctx.createBufferSource();
      const noiseGain = ctx.createGain();
      noise.buffer = buffer;
      noiseGain.gain.value = 0.035;
      noise.connect(noiseGain);
      noiseGain.connect(ctx.destination);
      noise.start(now);
    } catch {
      this.audio = null;
    }
  }

  private markButtons(): void {
    this.shell.querySelectorAll<HTMLButtonElement>("[data-subject]").forEach((button) => {
      const on = button.dataset.subject === this.kind;
      button.classList.toggle("active", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
    });
    this.shell.querySelectorAll<HTMLButtonElement>("[data-camera-view]").forEach((button) => {
      const on = button.dataset.cameraView === this.view;
      button.classList.toggle("active", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
}

function createRig(id: string, role: LightRole): Rig {
  const group = new Group();
  group.userData.sourceId = id;
  const standMat = new MeshStandardMaterial({ color: 0x2a3038, metalness: 0.55, roughness: 0.42 });
  const stand = new Mesh(new CylinderGeometry(0.02, 0.025, 1, 10), standMat);
  stand.castShadow = true;
  stand.userData.sourceId = id;
  stand.userData.pick = true;
  const foot = new Mesh(new CylinderGeometry(0.16, 0.18, 0.04, 16), standMat);
  foot.position.y = 0.02;
  foot.userData.sourceId = id;
  foot.userData.pick = true;
  const built = buildHead(role, id);
  const ringMat = new MeshBasicMaterial({ color: 0xfff1d2, side: DoubleSide });
  const ring = new Mesh(ringGeometry(), ringMat);
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = 0.03;
  ring.visible = false;
  group.add(stand, foot, built.head, ring);
  const spot = role === "practical" ? null : new SpotLight(0xffffff, 0, 0, role === "rim" ? 0.28 : role === "window" ? 0.9 : role === "fill" ? 0.72 : 0.5, role === "rim" ? 0.35 : 0.75, 2);
  const point = role === "practical" ? new PointLight(0xffffff, 0, 8, 2) : null;
  if (spot) {
    spot.castShadow = role === "key" || role === "rim";
    spot.shadow.mapSize.set(1024, 1024);
    spot.shadow.bias = -0.0004;
    spot.shadow.normalBias = 0.03;
    spot.shadow.camera.near = 0.2;
    spot.shadow.camera.far = 12;
    spot.penumbra = role === "key" ? 0.72 : spot.penumbra;
  }
  return {
    id,
    role,
    group,
    head: built.head,
    stand,
    spot,
    point,
    glow: built.glow,
    cone: built.cone,
    coneMat: built.coneMat,
    ring,
    kelvin: 5200,
    power: 70,
    height: HEIGHT[role],
    enabled: true,
    goalX: 0,
    goalZ: 0,
    goalKelvin: 5200,
    goalPower: 70,
    goalHeight: HEIGHT[role],
    goalColor: new Color(0xffe1b0),
    override: false,
    gain: 1,
  };
}

function buildHead(role: LightRole, id: string): { head: Group; glow: MeshStandardMaterial; cone: Mesh; coneMat: MeshBasicMaterial } {
  const head = new Group();
  const glow = new MeshStandardMaterial({ color: 0x1a1c22, emissive: 0xffe1b0, emissiveIntensity: 1.6, roughness: 0.42 });
  const coneMat = new MeshBasicMaterial({
    color: 0xffe1b0,
    transparent: true,
    opacity: 0.06,
    blending: AdditiveBlending,
    depthWrite: false,
    side: DoubleSide,
  });
  const cone = new Mesh(beamGeometry(), coneMat);
  cone.raycast = () => undefined;
  head.add(cone);
  const mark = (mesh: Mesh): Mesh => {
    mesh.userData.sourceId = id;
    mesh.userData.pick = true;
    return mesh;
  };
  if (role === "key") {
    const box = mark(new Mesh(new BoxGeometry(0.78, 0.52, 0.12), new MeshStandardMaterial({ color: 0x1c212b, roughness: 0.55, metalness: 0.25 })));
    box.castShadow = true;
    const face = mark(new Mesh(new PlaneGeometry(0.66, 0.4), glow));
    face.position.z = -0.07;
    face.rotation.y = Math.PI;
    head.add(box, face);
  } else if (role === "fill") {
    const disc = mark(new Mesh(new CircleGeometry(0.4, 28), new MeshStandardMaterial({ color: 0xf6f1e8, roughness: 0.42, metalness: 0.12, side: DoubleSide })));
    disc.position.z = -0.02;
    const gel = mark(new Mesh(new CircleGeometry(0.26, 24), glow));
    gel.position.z = -0.04;
    gel.rotation.y = Math.PI;
    head.add(disc, gel);
  } else if (role === "rim") {
    const can = mark(new Mesh(new CylinderGeometry(0.07, 0.11, 0.26, 16), new MeshStandardMaterial({ color: 0x242833, metalness: 0.75, roughness: 0.3 })));
    can.rotation.x = Math.PI / 2;
    can.castShadow = true;
    const lens = mark(new Mesh(new CircleGeometry(0.065, 16), glow));
    lens.position.z = -0.14;
    lens.rotation.y = Math.PI;
    head.add(can, lens);
  } else if (role === "window") {
    const frame = mark(new Mesh(new BoxGeometry(0.72, 0.92, 0.05), new MeshStandardMaterial({ color: 0xd7c4a2, roughness: 0.68 })));
    frame.castShadow = true;
    const pane = mark(new Mesh(new PlaneGeometry(0.56, 0.74), glow));
    pane.position.z = -0.04;
    pane.rotation.y = Math.PI;
    head.add(frame, pane);
  } else {
    const bulb = mark(new Mesh(new SphereGeometry(0.11, 18, 14), glow));
    const shade = mark(new Mesh(new ConeGeometry(0.2, 0.22, 18, 1, true), new MeshStandardMaterial({ color: 0xf3e2c4, side: DoubleSide, roughness: 0.55 })));
    shade.position.y = 0.14;
    head.add(bulb, shade);
  }
  return { head, glow, cone, coneMat };
}

function beamGeometry(): ConeGeometry {
  const geometry = new ConeGeometry(0.42, 1, 28, 1, true);
  geometry.translate(0, -0.5, 0);
  geometry.rotateX(Math.PI / 2);
  return geometry;
}

function ringGeometry(): BufferGeometry {
  const segments = 28;
  const positions: number[] = [];
  const indices: number[] = [];
  for (let index = 0; index <= segments; index += 1) {
    const angle = (index / segments) * Math.PI * 2;
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    positions.push(cos * 0.16, sin * 0.16, 0, cos * 0.23, sin * 0.23, 0);
  }
  for (let index = 0; index < segments; index += 1) {
    const a = index * 2;
    indices.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
  }
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute(positions, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

function buildCyclorama(): Mesh {
  const width = 9;
  const radius = 1.35;
  const wall = 4.15;
  const zJoin = -1.55;
  const front = 3.55;
  const cols = 48;
  const profile: { y: number; z: number }[] = [];
  for (let step = 0; step <= 18; step += 1) {
    const t = step / 18;
    profile.push({ y: 0, z: front + (zJoin - front) * t });
  }
  for (let step = 1; step <= 14; step += 1) {
    const angle = (step / 14) * (Math.PI / 2);
    profile.push({ y: radius - radius * Math.cos(angle), z: zJoin - radius * Math.sin(angle) });
  }
  for (let step = 1; step <= 12; step += 1) {
    const t = step / 12;
    profile.push({ y: radius + (wall - radius) * t, z: zJoin - radius });
  }
  const positions: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];
  for (let row = 0; row < profile.length; row += 1) {
    const point = profile[row];
    if (!point) continue;
    for (let col = 0; col <= cols; col += 1) {
      const x = -width / 2 + (col / cols) * width;
      positions.push(x, point.y, point.z);
      uvs.push(col / cols, row / (profile.length - 1));
    }
  }
  const stride = cols + 1;
  for (let row = 0; row < profile.length - 1; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      const a = row * stride + col;
      indices.push(a, a + 1, a + stride, a + 1, a + stride + 1, a + stride);
    }
  }
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute(positions, 3));
  geometry.setAttribute("uv", new Float32BufferAttribute(uvs, 2));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  const mesh = new Mesh(geometry, new MeshStandardMaterial({ color: 0x8e8880, roughness: 0.94, metalness: 0, side: DoubleSide }));
  mesh.receiveShadow = true;
  mesh.name = "cyclorama";
  return mesh;
}

function buildCeramics(): Group {
  const group = new Group();
  const clay = new MeshStandardMaterial({ color: 0xc47a52, roughness: 0.74, metalness: 0.02 });
  const wood = new MeshStandardMaterial({ color: 0x6a4530, roughness: 0.6 });
  const dark = new MeshStandardMaterial({ color: 0x2b241e, roughness: 0.8 });
  const base = shadowMesh(new CylinderGeometry(0.3, 0.36, 0.38, 24), wood, 0, 0.19, 0.05);
  const wheel = shadowMesh(new CylinderGeometry(0.46, 0.46, 0.045, 36), new MeshStandardMaterial({ color: 0x8d6246, roughness: 0.48 }), 0, 0.4, 0.05);
  wheel.name = "wheel";
  const vase = shadowMesh(lathe([
    [0.02, 0],
    [0.15, 0.02],
    [0.17, 0.14],
    [0.11, 0.3],
    [0.14, 0.42],
    [0.08, 0.5],
  ]), clay, 0, 0.43, 0.05);
  const body = shadowMesh(new CapsuleGeometry(0.2, 0.48, 4, 10), dark, 0, 0.95, -0.58);
  const head = shadowMesh(new SphereGeometry(0.15, 18, 14), dark, 0, 1.48, -0.55);
  group.add(base, wheel, vase, body, head, arm(-1), arm(1));
  return group;
}

function arm(side: number): Mesh {
  const mesh = shadowMesh(new CapsuleGeometry(0.045, 0.38, 3, 8), new MeshStandardMaterial({ color: 0x3a3129, roughness: 0.7 }), side * 0.28, 0.86, -0.2);
  mesh.rotation.z = side * -0.65;
  mesh.rotation.x = 0.85;
  return mesh;
}

function buildPortrait(): Group {
  const plaster = new MeshStandardMaterial({ color: 0xf4ecdf, roughness: 0.55, metalness: 0.02 });
  const group = new Group();
  const stand = shadowMesh(new CylinderGeometry(0.22, 0.28, 0.72, 24), new MeshStandardMaterial({ color: 0x2a2e36, roughness: 0.4, metalness: 0.35 }), 0, 0.36, 0);
  const chest = shadowMesh(new SphereGeometry(0.34, 28, 18), plaster, 0, 0.98, 0);
  chest.scale.set(1.2, 0.7, 0.78);
  const neck = shadowMesh(new CylinderGeometry(0.07, 0.09, 0.16, 16), plaster, 0, 1.24, 0);
  const head = shadowMesh(new SphereGeometry(0.2, 28, 20), plaster, 0, 1.5, 0);
  head.scale.set(0.92, 1.08, 0.96);
  const nose = shadowMesh(new SphereGeometry(0.035, 10, 8), plaster, 0, 1.48, 0.18);
  group.add(stand, chest, neck, head, nose);
  return group;
}

function buildProduct(): Group {
  const group = new Group();
  const podium = shadowMesh(new CylinderGeometry(0.58, 0.66, 0.64, 36), new MeshStandardMaterial({ color: 0x1b1e26, roughness: 0.32, metalness: 0.62 }), 0, 0.32, 0);
  podium.receiveShadow = true;
  const top = shadowMesh(new CylinderGeometry(0.58, 0.58, 0.035, 36), new MeshStandardMaterial({ color: 0x3c4250, roughness: 0.22, metalness: 0.7 }), 0, 0.65, 0);
  const bottle = shadowMesh(lathe([
    [0.02, 0],
    [0.16, 0.02],
    [0.18, 0.22],
    [0.14, 0.4],
    [0.055, 0.52],
    [0.042, 0.7],
    [0.07, 0.76],
    [0.03, 0.8],
  ]), new MeshPhysicalMaterial({
    color: 0xd9fff4,
    roughness: 0.18,
    metalness: 0,
    transmission: 0.78,
    thickness: 0.4,
    ior: 1.45,
    transparent: true,
  }), -0.1, 0.67, 0.02);
  const sphere = shadowMesh(new SphereGeometry(0.2, 36, 28), new MeshStandardMaterial({ color: 0xf4f7fb, metalness: 1, roughness: 0.06 }), 0.28, 0.88, -0.06);
  group.add(podium, top, bottle, sphere);
  return group;
}

function buildCameraProp(): Group {
  const group = new Group();
  group.name = "photo-camera";
  const body = new Mesh(new BoxGeometry(0.28, 0.18, 0.16), new MeshStandardMaterial({ color: 0x16181e, roughness: 0.38, metalness: 0.45 }));
  const lens = new Mesh(new CylinderGeometry(0.06, 0.075, 0.18, 16), new MeshStandardMaterial({ color: 0x101216, metalness: 0.8, roughness: 0.22 }));
  lens.rotation.x = Math.PI / 2;
  lens.position.z = -0.15;
  const glass = new Mesh(new CircleGeometry(0.045, 16), new MeshBasicMaterial({ color: 0xb9dcff }));
  glass.position.z = -0.24;
  group.add(body, lens, glass);
  return group;
}

function lathe(points: number[][]): LatheGeometry {
  return new LatheGeometry(points.map((point) => new Vector2(point[0] ?? 0, point[1] ?? 0)), 28);
}

function shadowMesh(geometry: BufferGeometry, material: MeshStandardMaterial | MeshPhysicalMaterial, x: number, y: number, z: number): Mesh {
  const mesh = new Mesh(geometry, material);
  mesh.position.set(x, y, z);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  return mesh;
}

function disposeGroup(group: Group): void {
  group.traverse((node) => {
    const mesh = node as Mesh;
    mesh.geometry?.dispose?.();
    const material = mesh.material;
    if (Array.isArray(material)) material.forEach((item) => item.dispose());
    else material?.dispose?.();
  });
}

function colorFromKelvin(kelvin: number): Color {
  const rgb = kelvinToRgb(kelvin);
  return new Color(rgb.r / 255, rgb.g / 255, rgb.b / 255);
}

function viewLabel(view: ViewName): string {
  if (view === "lens") return "Из объектива камеры";
  if (view === "top") return "Сверху";
  if (view === "free") return "Свой ракурс";
  return "Общий вид";
}

function button(attr: string, value: string, label: string): string {
  return `<button type="button" ${attr}="${value}">${label}</button>`;
}

function clampInt(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.round(Math.min(max, Math.max(min, value)));
}

declare global {
  interface Window {
    webkitAudioContext?: typeof AudioContext;
  }
}
