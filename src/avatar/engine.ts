import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { AvatarSpec, VisemeFrame } from '../types';
import {
  buildBody,
  buildHead,
  disposeObject,
  NEUTRAL_POSE,
  paletteFromSpec,
  radialSprite,
  type BodyParts,
  type FacePose,
  type HeadParts,
  type AvatarPalette,
} from './geometry';

export type AvatarState = 'idle' | 'listening' | 'thinking' | 'speaking';
export type Emotion =
  | 'neutral' | 'warm' | 'happy' | 'sad' | 'surprised'
  | 'confused' | 'curious' | 'serious' | 'laughing';
export type GestureName = 'wave' | 'nod' | 'shake' | 'shrug' | 'think' | 'explain' | 'palms';
export type Quality = 'low' | 'medium' | 'high';

export interface EngineOptions {
  container: HTMLElement;
  spec?: AvatarSpec | null;
  quality?: Quality;
  ambient?: boolean;
  interactive?: boolean;
  modelUrl?: string | null;
}

interface GestureTrack {
  name: GestureName;
  startedAt: number;
  duration: number;
}

interface QualitySettings {
  pixelRatio: number;
  shadows: boolean;
  shadowSize: number;
  dust: number;
  bokeh: number;
  antialias: boolean;
}

const QUALITY: Record<Quality, QualitySettings> = {
  high: { pixelRatio: 2, shadows: true, shadowSize: 2048, dust: 320, bokeh: 10, antialias: true },
  medium: { pixelRatio: 1.5, shadows: true, shadowSize: 1024, dust: 180, bokeh: 7, antialias: true },
  low: { pixelRatio: 1, shadows: false, shadowSize: 512, dust: 90, bokeh: 5, antialias: false },
};

const EMOTION_TARGETS: Record<Emotion, { smile: number; brow: number; squint: number; tilt: number; jaw: number; gazeY: number }> = {
  neutral:   { smile: 0.08, brow: 0.02, squint: 0.05, tilt: 0.0,  jaw: 0.0,  gazeY: 0.0 },
  warm:      { smile: 0.32, brow: 0.10, squint: 0.10, tilt: 0.01, jaw: 0.0,  gazeY: 0.0 },
  happy:     { smile: 0.55, brow: 0.26, squint: 0.14, tilt: 0.02, jaw: 0.04, gazeY: 0.0 },
  sad:       { smile: -0.22, brow: -0.16, squint: 0.12, tilt: -0.05, jaw: 0.0, gazeY: -0.12 },
  surprised: { smile: 0.06, brow: 0.72, squint: 0.0,  tilt: 0.03, jaw: 0.24, gazeY: 0.03 },
  confused:  { smile: -0.06, brow: -0.22, squint: 0.18, tilt: 0.09, jaw: 0.0, gazeY: -0.05 },
  curious:   { smile: 0.16, brow: 0.38, squint: 0.04, tilt: 0.07, jaw: 0.02, gazeY: 0.02 },
  serious:   { smile: -0.02, brow: -0.1, squint: 0.10, tilt: 0.0,  jaw: 0.0,  gazeY: 0.0 },
  laughing:  { smile: 0.82, brow: 0.3,  squint: 0.42, tilt: 0.03, jaw: 0.3,  gazeY: 0.0 },
};

const VISEME_SHAPES: Record<string, { jaw: number; wide: number; round: number; press: number }> = {
  sil: { jaw: 0.0, wide: 0, round: 0, press: 0.35 },
  PP: { jaw: 0.02, wide: 0, round: 0, press: 1.0 },
  FF: { jaw: 0.06, wide: 0.1, round: 0, press: 0.55 },
  TH: { jaw: 0.1, wide: 0.12, round: 0, press: 0.2 },
  DD: { jaw: 0.12, wide: 0.16, round: 0, press: 0.1 },
  kk: { jaw: 0.16, wide: 0.05, round: 0, press: 0.15 },
  CH: { jaw: 0.14, wide: 0.05, round: 0.45, press: 0.1 },
  SS: { jaw: 0.05, wide: 0.32, round: 0, press: 0.5 },
  nn: { jaw: 0.08, wide: 0.1, round: 0, press: 0.2 },
  RR: { jaw: 0.12, wide: 0.05, round: 0.3, press: 0.05 },
  aa: { jaw: 0.62, wide: 0.3, round: 0, press: 0 },
  E: { jaw: 0.32, wide: 0.55, round: 0, press: 0 },
  I: { jaw: 0.18, wide: 0.7, round: 0, press: 0 },
  O: { jaw: 0.45, wide: 0, round: 0.75, press: 0 },
  U: { jaw: 0.26, wide: 0, round: 0.95, press: 0.05 },
};

const damp = (current: number, target: number, lambda: number, dt: number) =>
  THREE.MathUtils.damp(current, target, lambda, dt);

export class AvatarEngine {
  private container: HTMLElement;
  private renderer: THREE.WebGLRenderer | null = null;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(38, 1, 0.05, 60);
  // Framing: a portrait close-up, so the person occupies the screen instead of
  // standing in the middle of it.
  private cameraTarget = new THREE.Vector3(0, 1.6, 0);
  private cameraDistance = 0.62;
  private clock = new THREE.Clock();
  private frame = 0;
  private disposed = false;
  private observer: ResizeObserver | null = null;

  private human = new THREE.Group();
  private head: HeadParts | null = null;
  private body: BodyParts | null = null;
  private imported: THREE.Object3D | null = null;
  private importedMorphs: Record<string, THREE.Mesh> = {};

  private palette: AvatarPalette;
  private quality: Quality;
  private ambient: boolean;
  private interactive: boolean;

  private state: AvatarState = 'idle';
  private emotion: Emotion = 'neutral';
  private emotionHoldUntil = 0;
  private pose: FacePose = { ...NEUTRAL_POSE };
  private targetPose: FacePose = { ...NEUTRAL_POSE };
  private expressionTilt = 0;
  private gestureTrack: GestureTrack | null = null;
  private nextBlink = 2.5;
  private blinkStart = -1;
  private doubleBlink = false;
  private gaze = new THREE.Vector2(0, 0);
  private gazeTarget = new THREE.Vector2(0, 0);
  private nextSaccade = 1.2;
  private pointer = new THREE.Vector2(0, 0);
  private pointerTarget = new THREE.Vector2(0, 0);
  private headRotation = new THREE.Euler(0, 0, 0);

  private speech: { frames: VisemeFrame[]; startedAt: number; duration: number; amplitude?: () => number } | null = null;
  private onSpeechComplete: (() => void) | null = null;

  private fpsSamples: number[] = [];
  private lastFrameTime = 0;
  private eventCleanup: (() => void) | null = null;
  private sceneObjects: THREE.Object3D[] = [];
  private resizeHandler: (() => void) | null = null;
  private headRoot = new THREE.Group();
  private spec: AvatarSpec | null = null;
  private specKey = '';

  constructor(options: EngineOptions) {
    this.container = options.container;
    this.spec = options.spec ?? null;
    this.specKey = JSON.stringify(this.spec?.proportions ?? null);
    this.palette = paletteFromSpec(options.spec);
    this.quality = options.quality ?? 'medium';
    this.ambient = options.ambient ?? false;
    this.interactive = options.interactive ?? true;
    this.build();
    if (options.modelUrl) void this.setModel(options.modelUrl);
  }

  // -- construction --------------------------------------------------------
  private build() {
    const settings = QUALITY[this.quality];
    const renderer = new THREE.WebGLRenderer({
      antialias: settings.antialias,
      alpha: true,
      powerPreference: 'high-performance',
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, settings.pixelRatio));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.02;
    renderer.shadowMap.enabled = settings.shadows;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.setClearColor(0x05060a, 1);
    renderer.domElement.className = 'avatar-canvas';
    renderer.domElement.setAttribute('aria-label', 'Digital human');
    this.container.appendChild(renderer.domElement);
    this.renderer = renderer;

    this.scene.fog = new THREE.FogExp2(0x05070c, 0.085);
    this.scene.add(this.human);
    this.human.add(this.headRoot);

    this.buildEnvironment();
    this.buildCharacter();
    this.buildCamera();

    const resize = () => this.resize();
    resize();
    this.resizeHandler = resize;
    this.observer = new ResizeObserver(resize);
    this.observer.observe(this.container);
    window.addEventListener('resize', resize);

    if (this.interactive) {
      const onPointer = (event: PointerEvent) => {
        const bounds = this.container.getBoundingClientRect();
        this.pointerTarget.set(
          ((event.clientX - bounds.left) / Math.max(bounds.width, 1) - 0.5) * 2,
          ((event.clientY - bounds.top) / Math.max(bounds.height, 1) - 0.5) * 2,
        );
      };
      const onLeave = () => this.pointerTarget.set(0, 0);
      this.container.addEventListener('pointermove', onPointer);
      this.container.addEventListener('pointerleave', onLeave);
      this.eventCleanup = () => {
        this.container.removeEventListener('pointermove', onPointer);
        this.container.removeEventListener('pointerleave', onLeave);
      };
    }

    this.animate();
  }

  private buildCamera() {
    this.camera.position.set(0, this.cameraTarget.y, this.cameraDistance);
    this.camera.lookAt(this.cameraTarget);
    this.scene.updateMatrixWorld();
  }

  private buildEnvironment() {
    // Backdrop: a huge inverted sphere with a vertical gradient, so the darkness
    // has depth instead of reading as a flat CSS colour.
    const backdropMaterial = new THREE.ShaderMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      uniforms: {
        topColor: { value: new THREE.Color('#101a2b') },
        bottomColor: { value: new THREE.Color('#030406') },
        glowColor: { value: new THREE.Color('#17384a') },
        offset: { value: 1.4 },
      },
      vertexShader: `
        varying vec3 vWorld;
        void main() {
          vWorld = (modelMatrix * vec4(position, 1.0)).xyz;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: `
        uniform vec3 topColor;
        uniform vec3 bottomColor;
        uniform vec3 glowColor;
        uniform float offset;
        varying vec3 vWorld;
        void main() {
          float h = clamp((vWorld.y + offset) / 5.0, 0.0, 1.0);
          vec3 base = mix(bottomColor, topColor, pow(h, 1.4));
          float radial = 1.0 - clamp(length(vWorld.xz + vec2(0.0, 2.0)) / 7.0, 0.0, 1.0);
          base += glowColor * pow(radial, 3.0) * 0.55;
          gl_FragColor = vec4(base, 1.0);
        }
      `,
    });
    const backdrop = new THREE.Mesh(new THREE.SphereGeometry(14, 32, 24), backdropMaterial);
    this.scene.add(backdrop);
    this.sceneObjects.push(backdrop);

    // Floor: dark reflective disc with a soft pool of light.
    const floorMaterial = new THREE.MeshStandardMaterial({
      color: new THREE.Color('#0a0d14'),
      roughness: 0.42,
      metalness: 0.35,
    });
    const floor = new THREE.Mesh(new THREE.CircleGeometry(6, 64), floorMaterial);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = 0;
    floor.receiveShadow = QUALITY[this.quality].shadows;
    this.scene.add(floor);
    this.sceneObjects.push(floor);

    const poolTexture = radialSprite('rgba(120,220,220,0.34)', 'rgba(60,120,160,0)', 256);
    const pool = new THREE.Mesh(
      new THREE.PlaneGeometry(3.4, 3.4),
      new THREE.MeshBasicMaterial({ map: poolTexture, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    pool.rotation.x = -Math.PI / 2;
    pool.position.y = 0.012;
    this.scene.add(pool);
    this.sceneObjects.push(pool);

    // Lighting: warm key, cool rim, dim fill, practical light behind.
    this.scene.add(new THREE.HemisphereLight(0x1d2a3d, 0x030407, 0.55));

    const key = new THREE.DirectionalLight(0xfff0dd, 2.35);
    key.position.set(-1.5, 2.5, 1.9);
    key.castShadow = QUALITY[this.quality].shadows;
    key.shadow.mapSize.set(QUALITY[this.quality].shadowSize, QUALITY[this.quality].shadowSize);
    key.shadow.camera.near = 0.5;
    key.shadow.camera.far = 8;
    key.shadow.camera.left = -1.5;
    key.shadow.camera.right = 1.5;
    key.shadow.camera.top = 2.6;
    key.shadow.camera.bottom = 0.4;
    key.shadow.bias = -0.0008;
    key.shadow.radius = 3;
    key.target.position.set(0, 1.55, 0);
    this.scene.add(key);
    this.scene.add(key.target);
    this.sceneObjects.push(key);

    const rim = new THREE.PointLight(0x5fd8ff, 12, 6.5, 2);
    rim.position.set(1.15, 1.78, -1.25);
    this.scene.add(rim);
    this.sceneObjects.push(rim);

    const rimWarm = new THREE.PointLight(0xffa871, 5.5, 5, 2);
    rimWarm.position.set(-1.25, 1.5, -1.1);
    this.scene.add(rimWarm);
    this.sceneObjects.push(rimWarm);

    const fill = new THREE.PointLight(0x3564a8, 3.2, 4.5, 2);
    fill.position.set(-1.1, 1.35, 1.1);
    this.scene.add(fill);
    this.sceneObjects.push(fill);

    // Practical light: a small glowing bar behind the figure for depth.
    const practical = new THREE.Mesh(
      new THREE.BoxGeometry(1.5, 0.012, 0.012),
      new THREE.MeshBasicMaterial({ color: 0x63e6d6, transparent: true, opacity: 0.55 }),
    );
    practical.position.set(0, 1.35, -2.4);
    this.scene.add(practical);
    this.sceneObjects.push(practical);
    const practicalGlow = new THREE.Sprite(
      new THREE.SpriteMaterial({
        map: radialSprite('rgba(110,235,215,0.32)', 'rgba(110,235,215,0)'),
        transparent: true,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      }),
    );
    practicalGlow.scale.set(3.2, 1.2, 1);
    practicalGlow.position.set(0, 1.35, -2.4);
    this.scene.add(practicalGlow);
    this.sceneObjects.push(practicalGlow);

    // Dust motes
    const settings = QUALITY[this.quality];
    const dustGeometry = new THREE.BufferGeometry();
    const positions = new Float32Array(settings.dust * 3);
    for (let index = 0; index < settings.dust; index += 1) {
      positions[index * 3] = (Math.random() - 0.5) * 3.4;
      positions[index * 3 + 1] = Math.random() * 2.4;
      positions[index * 3 + 2] = (Math.random() - 0.5) * 2.6;
    }
    dustGeometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const dust = new THREE.Points(
      dustGeometry,
      new THREE.PointsMaterial({
        map: radialSprite('rgba(210,240,255,0.9)', 'rgba(210,240,255,0)'),
        size: 0.014,
        transparent: true,
        opacity: 0.5,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        sizeAttenuation: true,
      }),
    );
    dust.name = 'dust';
    this.scene.add(dust);
    this.sceneObjects.push(dust);

    // Out-of-focus background points
    for (let index = 0; index < settings.bokeh; index += 1) {
      const warm = index % 3 === 0;
      const sprite = new THREE.Sprite(
        new THREE.SpriteMaterial({
          map: radialSprite(
            warm ? 'rgba(255,176,120,0.5)' : 'rgba(120,220,240,0.42)',
            'rgba(0,0,0,0)',
          ),
          transparent: true,
          blending: THREE.AdditiveBlending,
          depthWrite: false,
          opacity: 0.7,
        }),
      );
      const size = 0.35 + Math.random() * 0.8;
      sprite.scale.set(size, size, 1);
      sprite.position.set(
        (Math.random() - 0.5) * 5.2,
        0.5 + Math.random() * 2.4,
        -2.4 - Math.random() * 2.2,
      );
      this.scene.add(sprite);
      this.sceneObjects.push(sprite);
    }
  }

  private buildCharacter() {
    const head = buildHead(
      this.palette,
      this.spec?.proportions ?? { faceWidth: 1, jawWidth: 1, foreheadWidth: 1, headHeight: 1 },
      this.quality,
    );
    head.group.position.y = 1.605;
    head.group.scale.setScalar(1);
    this.headRoot.add(head.group);
    this.head = head;

    const body = buildBody(this.palette, head.materials.skin, this.quality);
    this.human.add(body.group);
    this.body = body;

    // Neck joins head and body.
    const neck = new THREE.Mesh(
      new THREE.CylinderGeometry(0.049, 0.058, 0.16, this.quality === 'low' ? 12 : 24),
      head.materials.skin,
    );
    neck.position.y = 1.49;
    neck.castShadow = true;
    this.human.add(neck);
    this.sceneObjects.push(neck);
  }

  // -- public API ----------------------------------------------------------
  setSpec(spec?: AvatarSpec | null) {
    if (!spec) return;
    const key = JSON.stringify(spec.proportions ?? null);
    const rebuild = key !== this.specKey;
    this.spec = spec;
    this.specKey = key;
    this.palette = paletteFromSpec(spec);
    if (rebuild) {
      // Measured face proportions are baked into the skull geometry, so a new
      // measurement means a new head rather than a recoloured one.
      this.disposeScene();
      this.build();
      return;
    }
    const skin = this.head?.materials.skin;
    if (skin) skin.color.set(this.palette.skin);
    if (this.head) {
      this.head.materials.hair.color.set(this.palette.hair);
      this.head.materials.lip.color.set(this.palette.lip);
    }
    if (this.body) {
      this.body.materials.jacket.color.set(this.palette.jacket);
      this.body.materials.shirt.color.set(this.palette.shirt);
    }
  }

  setQuality(quality: Quality) {
    if (quality === this.quality) return;
    this.quality = quality;
    this.disposeScene();
    this.build();
    if (this.imported) {
      this.imported = null;
      this.importedMorphs = {};
    }
  }

  setState(state: AvatarState) {
    if (state === this.state) return;
    this.state = state;
    if (state !== 'speaking') this.speech = null;
    this.nextSaccade = 0.2;
  }

  getState() {
    return this.state;
  }

  setEmotion(emotion: Emotion, holdMs = 0) {
    this.emotion = emotion;
    this.emotionHoldUntil = holdMs > 0 ? performance.now() + holdMs : 0;
  }

  gesture(name: GestureName) {
    this.gestureTrack = {
      name,
      startedAt: performance.now(),
      duration: name === 'think' ? 2600 : name === 'wave' ? 1800 : 1100,
    };
  }

  speak(visemes: VisemeFrame[], options: { amplitude?: () => number; durationMs?: number; onComplete?: () => void } = {}) {
    const duration = options.durationMs
      ?? (visemes.length ? Math.max(600, ...visemes.map((frame) => frame.t + frame.d)) : 1200);
    this.speech = {
      frames: visemes,
      startedAt: performance.now(),
      duration,
      amplitude: options.amplitude,
    };
    this.onSpeechComplete = options.onComplete ?? null;
    this.state = 'speaking';
  }

  stopSpeaking() {
    this.speech = null;
    this.onSpeechComplete = null;
    if (this.state === 'speaking') this.state = 'listening';
  }

  isSpeaking() {
    return this.state === 'speaking';
  }

  getFps() {
    if (this.fpsSamples.length === 0) return 0;
    const sum = this.fpsSamples.reduce((total, value) => total + value, 0);
    return Math.round(sum / this.fpsSamples.length);
  }

  getRenderStats() {
    const info = this.renderer?.info;
    return {
      fps: this.getFps(),
      drawCalls: info?.render.calls ?? 0,
      triangles: info?.render.triangles ?? 0,
      quality: this.quality,
    };
  }

  async setModel(url: string | null) {
    if (!url) {
      if (this.imported) {
        this.human.remove(this.imported);
        disposeObject(this.imported);
        this.imported = null;
        this.importedMorphs = {};
      }
      if (this.head) this.head.group.visible = true;
      if (this.body) this.body.group.visible = true;
      this.cameraTarget.set(0, 1.6, 0);
      this.cameraDistance = 0.62;
      return;
    }
    try {
      const loader = new GLTFLoader();
      const gltf = await loader.loadAsync(url);
      const model = gltf.scene;
      const box = new THREE.Box3().setFromObject(model);
      const size = box.getSize(new THREE.Vector3());
      const centre = box.getCenter(new THREE.Vector3());
      const targetHeight = 1.78;
      const scale = size.y > 0 ? targetHeight / size.y : 1;
      model.scale.setScalar(scale);
      box.setFromObject(model);
      const scaledBox = new THREE.Box3().setFromObject(model);
      model.position.y -= scaledBox.min.y;
      model.position.x -= centre.x * scale;
      model.position.z -= centre.z * scale;
      model.traverse((child) => {
        const mesh = child as THREE.Mesh;
        if (mesh.isMesh) {
          mesh.castShadow = true;
          mesh.receiveShadow = true;
          if (mesh.morphTargetDictionary) {
            for (const key of Object.keys(mesh.morphTargetDictionary)) {
              this.importedMorphs[key.toLowerCase()] = mesh;
            }
          }
        }
      });
      if (this.imported) {
        this.human.remove(this.imported);
        disposeObject(this.imported);
      }
      this.imported = model;
      this.human.add(model);
      // The imported mesh replaces the procedural figure.
      if (this.head) this.head.group.visible = false;
      if (this.body) this.body.group.visible = false;
      // Frame the imported head, not the whole body: ~12% below the top of the
      // bounding box is where a humanoid's head centre sits.
      const importedBox = new THREE.Box3().setFromObject(model);
      this.cameraTarget.set(0, importedBox.max.y - size.y * 0.11, 0);
      this.cameraDistance = Math.max(0.55, size.y * 0.42);
      this.camera.position.set(0, this.cameraTarget.y, this.cameraDistance);
      this.camera.lookAt(this.cameraTarget);
    } catch (error) {
      console.warn('Imported avatar could not be loaded', error);
    }
  }

  // -- animation -----------------------------------------------------------
  private setMorph(name: string, value: number) {
    const mesh = this.importedMorphs[name];
    if (!mesh || !mesh.morphTargetDictionary || !mesh.morphTargetInfluences) return;
    const index = mesh.morphTargetDictionary[name];
    if (index === undefined) return;
    mesh.morphTargetInfluences[index] = value;
  }

  private visemeAt(elapsedMs: number) {
    if (!this.speech) return null;
    const { frames } = this.speech;
    for (const frame of frames) {
      if (elapsedMs >= frame.t && elapsedMs < frame.t + frame.d) return frame;
    }
    return null;
  }

  private updateExpression(now: number, dt: number) {
    const base = EMOTION_TARGETS[this.emotion] ?? EMOTION_TARGETS.neutral;
    if (this.emotionHoldUntil && now > this.emotionHoldUntil) {
      this.emotion = this.state === 'listening' ? 'warm' : 'neutral';
      this.emotionHoldUntil = 0;
    }

    const speaking = this.state === 'speaking' && this.speech !== null;
    let visemeShape = { jaw: 0, wide: 0, round: 0, press: 0 };
    let amplitude = 0;

    if (speaking && this.speech) {
      const elapsed = now - this.speech.startedAt;
      const frame = this.visemeAt(elapsed);
      if (frame) {
        const shape = VISEME_SHAPES[frame.v] ?? VISEME_SHAPES.sil;
        const strength = frame.s;
        // Sample the middle of the viseme so shapes are not interpolated twice.
        visemeShape = {
          jaw: shape.jaw * strength,
          wide: shape.wide * strength,
          round: shape.round * strength,
          press: shape.press * strength,
        };
      }
      amplitude = this.speech.amplitude ? this.speech.amplitude() : 0;
      if (amplitude > 0.01) {
        visemeShape.jaw = Math.max(visemeShape.jaw, Math.min(0.85, amplitude * 1.25));
      }
      if (elapsed > this.speech.duration + 160) {
        const complete = this.onSpeechComplete;
        this.speech = null;
        this.onSpeechComplete = null;
        if (this.state === 'speaking') this.state = 'listening';
        complete?.();
      }
    }

    const thinking = this.state === 'thinking';
    const listening = this.state === 'listening';

    const target: FacePose = {
      jaw: base.jaw + visemeShape.jaw,
      smile: base.smile + (listening ? 0.06 : 0) + (!speaking && this.state === 'idle' ? 0.02 : 0),
      pucker: visemeShape.round * 0.55,
      brow: base.brow + (thinking ? -0.08 : 0) + (listening ? 0.05 : 0),
      squint: base.squint + (visemeShape.press > 0.4 ? 0.05 : 0),
      sneer: 0,
    };

    // Wide mouths read as a horizontal stretch of the lips, not a new geometry pass.
    this.targetPose = target;
    this.pose.jaw = damp(this.pose.jaw, target.jaw, 22, dt);
    this.pose.smile = damp(this.pose.smile, target.smile, 10, dt);
    this.pose.pucker = damp(this.pose.pucker, target.pucker, 16, dt);
    this.pose.brow = damp(this.pose.brow, target.brow, 9, dt);
    this.pose.squint = damp(this.pose.squint, target.squint, 10, dt);

    // Laughing gets a bouncing jaw.
    if (this.emotion === 'laughing') {
      this.pose.jaw = Math.max(this.pose.jaw, 0.22 + Math.abs(Math.sin(now / 120)) * 0.18);
    }

    this.expressionTilt = damp(this.expressionTilt, base.tilt, 5, dt);

    if (this.head) {
      this.head.faceRig.apply(this.pose);
      const wide = visemeShape.wide;
      const round = visemeShape.round;
      this.head.mouth.upperLip.scale.x = 1 + wide * 0.5 - round * 0.25;
      this.head.mouth.lowerLip.scale.x = 1 + wide * 0.42 - round * 0.22;
      this.head.mouth.upperLip.position.y = -0.365 + this.pose.jaw * 0.012 + this.pose.smile * 0.006;
      this.head.mouth.lowerLip.position.y = -0.43 - this.pose.jaw * 0.055 + this.pose.smile * 0.004;
      this.head.mouth.lowerLip.position.z = 0.9 - this.pose.jaw * 0.012;
      const open = Math.max(0, this.pose.jaw);
      const interiorVisible = open > 0.06;
      this.head.mouth.interior.visible = interiorVisible;
      this.head.mouth.upperTeeth.visible = open > 0.14;
      this.head.mouth.lowerTeeth.visible = open > 0.2;
      this.head.mouth.interior.scale.set(1.7 + wide * 0.3, 0.35 + open * 1.4, 0.5);
      this.head.mouth.interior.position.y = -0.4 - open * 0.03;
      this.head.mouth.upperLip.scale.y = 0.62 - this.pose.smile * 0.12;
      this.head.mouth.lowerLip.scale.y = 0.66 - this.pose.smile * 0.1;
      this.head.mouth.upperTeeth.position.y = -0.398 + this.pose.jaw * 0.006;
      this.head.mouth.lowerTeeth.position.y = -0.44 - this.pose.jaw * 0.03;

      // Brows: raise/lower + asymmetry for curiosity and confusion.
      const browLift = this.pose.brow * 0.018;
      const asym = this.emotion === 'curious' ? 0.012 : this.emotion === 'confused' ? -0.01 : 0;
      this.head.brows.left.position.y = browLift + asym;
      this.head.brows.right.position.y = browLift - asym * 0.6;
      this.head.brows.left.rotation.z = this.pose.brow * 0.05;
      this.head.brows.right.rotation.z = -this.pose.brow * 0.05;
      this.head.brows.left.position.z = -this.pose.brow * 0.004;
      this.head.brows.right.position.z = -this.pose.brow * 0.004;

      // Eyelids: blink dominates, squint adds a lower resting lid.
      const blink = this.computeBlink(now);
      const lidAngle = blink * 1.35 + this.pose.squint * 0.24;
      for (const eye of [this.head.eyes.left, this.head.eyes.right]) {
        eye.upperLid.rotation.x = -0.5 + lidAngle;
        eye.lowerLid.rotation.x = 0.22 - this.pose.squint * 0.1 + (this.emotion === 'laughing' ? -0.35 : 0);
      }
    }

    // Imported GLB: drive ARKit-style morph targets when present.
    if (this.imported) {
      this.setMorph('jawopen', this.pose.jaw);
      this.setMorph('mouthsmile', Math.max(0, this.pose.smile));
      this.setMorph('mouthsmileleft', Math.max(0, this.pose.smile));
      this.setMorph('mouthsmileright', Math.max(0, this.pose.smile));
      this.setMorph('mouthfrownleft', Math.max(0, -this.pose.smile));
      this.setMorph('mouthfrownright', Math.max(0, -this.pose.smile));
      this.setMorph('browinnerup', Math.max(0, this.pose.brow));
      this.setMorph('browdownleft', Math.max(0, -this.pose.brow));
      this.setMorph('browdownright', Math.max(0, -this.pose.brow));
      this.setMorph('eyeblinkleft', this.computeBlink(now));
      this.setMorph('eyeblinkright', this.computeBlink(now));
      this.setMorph('mouthpucker', this.pose.pucker);
    }
  }

  private computeBlink(now: number): number {
    if (this.blinkStart < 0) return 0;
    const elapsed = now - this.blinkStart;
    const close = 95;
    const hold = 45;
    const open = 130;
    if (elapsed < close) return elapsed / close;
    if (elapsed < close + hold) return 1;
    if (elapsed < close + hold + open) return 1 - (elapsed - close - hold) / open;
    this.blinkStart = -1;
    if (this.doubleBlink) {
      this.doubleBlink = false;
      this.blinkStart = now + 90;
    }
    return 0;
  }

  private updateHead(now: number, dt: number) {
    // Blink scheduling
    if (this.blinkStart < 0 && now > this.nextBlink) {
      this.blinkStart = now;
      this.doubleBlink = Math.random() < 0.22;
      this.nextBlink = now + 2400 + Math.random() * 3600;
    }

    // Saccades
    if (now > this.nextSaccade) {
      const thinking = this.state === 'thinking';
      const gazing = this.state === 'listening' || this.state === 'speaking';
      const baseY = gazing ? 0 : Math.sin(now / 4200) * 0.12;
      const baseX = gazing ? 0 : Math.sin(now / 3100) * 0.16;
      this.gazeTarget.set(
        thinking ? -0.55 + Math.random() * 0.3 : baseX + (Math.random() - 0.5) * 0.18,
        thinking ? 0.3 + Math.random() * 0.18 : baseY + (Math.random() - 0.5) * 0.1,
      );
      this.nextSaccade = now + (thinking ? 900 + Math.random() * 900 : 500 + Math.random() * 1400);
    }
    this.gaze.x = damp(this.gaze.x, this.gazeTarget.x, 12, dt);
    this.gaze.y = damp(this.gaze.y, this.gazeTarget.y, 12, dt);

    this.pointer.x = damp(this.pointer.x, this.pointerTarget.x, 4, dt);
    this.pointer.y = damp(this.pointer.y, this.pointerTarget.y, 4, dt);

    if (this.head) {
      for (const eye of [this.head.eyes.left, this.head.eyes.right]) {
        eye.look.rotation.y = this.gaze.x * 0.42;
        eye.look.rotation.x = -this.gaze.y * 0.3;
      }
    }

    const speaking = this.state === 'speaking';
    const breath = Math.sin(now / 3800) * 0.5 + 0.5;
    const sway = Math.sin(now / 5200);

    const headYaw = this.pointer.x * 0.16 + this.gaze.x * 0.12 + sway * 0.02 + (this.state === 'thinking' ? -0.05 : 0);
    const headPitch = this.pointer.y * 0.07 - this.gaze.y * 0.08 + (speaking ? Math.sin(now / 260) * 0.012 : 0);
    const headRoll = this.expressionTilt + sway * 0.012 + (this.state === 'listening' ? 0.02 : 0);

    this.headRotation.x = damp(this.headRotation.x, headPitch, 6, dt);
    this.headRotation.y = damp(this.headRotation.y, headYaw, 5, dt);
    this.headRotation.z = damp(this.headRotation.z, headRoll, 4, dt);

    if (this.head) {
      this.head.group.rotation.set(this.headRotation.x, this.headRotation.y, this.headRotation.z);
      this.head.group.position.y = 1.605 + Math.sin(now / 3800) * 0.0025;
      this.head.group.position.x = this.pointer.x * 0.006;
    }
    if (this.imported) {
      this.imported.rotation.y = this.headRotation.y * 0.6;
      this.imported.rotation.x = this.headRotation.x * 0.4;
    }

    if (this.body) {
      this.body.chest.scale.set(1, 1 + breath * 0.006, 1 + breath * 0.01);
      this.body.group.position.y = Math.sin(now / 3800) * 0.0018;
    }
    if (this.human) {
      this.human.rotation.y = damp(this.human.rotation.y, this.pointer.x * 0.05 + sway * 0.01, 3, dt);
    }
  }

  private applyGestures(now: number, dt: number) {
    if (!this.body) return;
    const { shoulderLeft, shoulderRight, arms } = this.body;
    // Resting pose
    const rest = {
      leftShoulderZ: 0.09, rightShoulderZ: -0.09,
      leftElbowX: -0.16, rightElbowX: -0.16,
      leftElbowY: 0.05, rightElbowY: -0.05,
    };
    let lsZ = rest.leftShoulderZ;
    let rsZ = rest.rightShoulderZ;
    let lsX = 0;
    let rsX = 0;
    let leX = rest.leftElbowX;
    let reX = rest.rightElbowX;
    let leY = rest.leftElbowY;
    let reY = rest.rightElbowY;

    const track = this.gestureTrack;
    if (track) {
      const progress = Math.min(1, (now - track.startedAt) / track.duration);
      // Ease in and out so gestures never snap.
      const envelope = Math.sin(Math.PI * Math.min(1, progress)) ** 0.7;
      switch (track.name) {
        case 'wave':
          rsZ = -0.09 - 2.5 * envelope;
          rsX = -0.25 * envelope;
          reX = -0.4 * envelope;
          reY = -0.3 * envelope + Math.sin(now / 90) * 0.22 * envelope;
          break;
        case 'nod':
          break; // handled by the head below
        case 'shake':
          break;
        case 'shrug':
          lsZ = 0.09 + 0.3 * envelope;
          rsZ = -0.09 - 0.3 * envelope;
          leX = -0.7 * envelope;
          reX = -0.7 * envelope;
          leY = 0.35 * envelope;
          reY = -0.35 * envelope;
          break;
        case 'think':
          rsZ = -0.09 - 1.35 * envelope;
          rsX = -0.2 * envelope;
          reX = -2.0 * envelope;
          reY = -0.55 * envelope;
          break;
        case 'explain':
          lsZ = 0.09 + 0.55 * envelope;
          rsZ = -0.09 - 0.55 * envelope;
          leX = -0.95 * envelope + Math.sin(now / 260) * 0.08 * envelope;
          reX = -0.95 * envelope - Math.sin(now / 260) * 0.08 * envelope;
          leY = 0.4 * envelope;
          reY = -0.4 * envelope;
          break;
        case 'palms':
          lsZ = 0.09 + 0.4 * envelope;
          rsZ = -0.09 - 0.4 * envelope;
          leX = -1.1 * envelope;
          reX = -1.1 * envelope;
          leY = 0.5 * envelope;
          reY = -0.5 * envelope;
          break;
      }
      if (progress >= 1) this.gestureTrack = null;
    }

    // Natural arm life while talking, at a low duty cycle.
    const speaking = this.state === 'speaking';
    const idleSwing = Math.sin(now / 2400) * 0.02;
    shoulderLeft.rotation.z = damp(shoulderLeft.rotation.z, lsZ + idleSwing, 9, dt);
    shoulderRight.rotation.z = damp(shoulderRight.rotation.z, rsZ - idleSwing, 9, dt);
    shoulderLeft.rotation.x = damp(shoulderLeft.rotation.x, lsX, 9, dt);
    shoulderRight.rotation.x = damp(shoulderRight.rotation.x, rsX, 9, dt);
    arms.left.rotation.x = damp(arms.left.rotation.x, leX + (speaking ? Math.sin(now / 900) * 0.05 : 0), 8, dt);
    arms.right.rotation.x = damp(arms.right.rotation.x, reX + (speaking ? Math.sin(now / 820) * 0.05 : 0), 8, dt);
    arms.left.rotation.y = damp(arms.left.rotation.y, leY, 8, dt);
    arms.right.rotation.y = damp(arms.right.rotation.y, reY, 8, dt);

    // Head nod / shake gestures
    if (track && this.head) {
      const progress = Math.min(1, (now - track.startedAt) / track.duration);
      const envelope = Math.sin(Math.PI * progress);
      if (track.name === 'nod') {
        this.head.group.rotation.x += Math.sin(progress * Math.PI * 4) * 0.055 * envelope;
      } else if (track.name === 'shake') {
        this.head.group.rotation.y += Math.sin(progress * Math.PI * 5) * 0.075 * envelope;
      }
    }
  }

  private animate = () => {
    if (this.disposed) return;
    this.frame = requestAnimationFrame(this.animate);
    const dt = Math.min(this.clock.getDelta(), 0.05);
    const now = performance.now();

    if (dt > 0) {
      const fps = 1 / dt;
      this.fpsSamples.push(fps);
      if (this.fpsSamples.length > 30) this.fpsSamples.shift();
    }

    this.updateExpression(now, dt);
    this.updateHead(now, dt);
    this.applyGestures(now, dt);

    // Camera: breathing drift + pointer parallax, always looking at the face.
    const drift = Math.sin(now / 6000) * 0.01;
    const targetX = this.pointer.x * 0.045 + drift + (this.ambient ? Math.sin(now / 9000) * 0.05 : 0);
    const targetY = this.cameraTarget.y - this.pointer.y * 0.014 + Math.sin(now / 5200) * 0.004;
    this.camera.position.x = damp(this.camera.position.x, targetX, 2.2, dt);
    this.camera.position.y = damp(this.camera.position.y, targetY, 2.2, dt);
    this.camera.position.z = damp(this.camera.position.z, this.cameraDistance, 2, dt);
    this.camera.lookAt(
      this.pointer.x * 0.02,
      this.cameraTarget.y + this.pointer.y * -0.008,
      0,
    );

    // Environment motion
    for (const object of this.sceneObjects) {
      if (object.name === 'dust') {
        object.rotation.y = now / 90000;
        const material = (object as THREE.Points).material as THREE.PointsMaterial;
        if (material) material.opacity = 0.42 + Math.sin(now / 3000) * 0.08;
      }
    }

    this.renderer?.render(this.scene, this.camera);
  };

  private resize() {
    if (!this.renderer) return;
    const width = Math.max(this.container.clientWidth, 1);
    const height = Math.max(this.container.clientHeight, 1);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    // Keep the head in frame on tall/narrow viewports.
    this.camera.fov = width / height < 0.85 ? 46 : 38;
    this.camera.updateProjectionMatrix();
  }

  private disposeScene() {
    this.observer?.disconnect();
    this.observer = null;
    if (this.resizeHandler) window.removeEventListener('resize', this.resizeHandler);
    this.eventCleanup?.();
    this.eventCleanup = null;
    cancelAnimationFrame(this.frame);
    if (this.head) disposeObject(this.head.group);
    if (this.body) disposeObject(this.body.group);
    this.sceneObjects.forEach((object) => {
      disposeObject(object);
      this.scene.remove(object);
    });
    this.sceneObjects = [];
    this.scene.clear();
    this.scene = new THREE.Scene();
    if (this.renderer) {
      this.renderer.dispose();
      if (this.renderer.domElement.parentNode === this.container) {
        this.container.removeChild(this.renderer.domElement);
      }
      this.renderer = null;
    }
    this.head = null;
    this.body = null;
    this.human = new THREE.Group();
    this.headRoot = new THREE.Group();
    this.scene.add(this.human);
    this.human.add(this.headRoot);
    this.clock = new THREE.Clock();
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.frame);
    this.observer?.disconnect();
    if (this.resizeHandler) window.removeEventListener('resize', this.resizeHandler);
    this.eventCleanup?.();
    if (this.head) disposeObject(this.head.group);
    if (this.body) disposeObject(this.body.group);
    this.sceneObjects.forEach((object) => disposeObject(object));
    if (this.imported) disposeObject(this.imported);
    if (this.renderer) {
      this.renderer.dispose();
      if (this.renderer.domElement.parentNode === this.container) {
        this.container.removeChild(this.renderer.domElement);
      }
    }
  }
}
