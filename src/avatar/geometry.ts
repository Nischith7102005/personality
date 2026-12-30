import * as THREE from 'three';
import type { AvatarSpec } from '../types';

/**
 * Procedural human geometry.
 *
 * The head is a displaced ellipsoid: jaw taper, brow ridge, nasal ridge and tip,
 * cheekbones, eye sockets, chin projection and temple flattening are applied as
 * smooth Gaussian deformations to a dense sphere. That gives real facial
 * topology (a nose that catches light, sockets that sit the eyes in shadow)
 * instead of primitives stuck together.
 *
 * The face rig keeps the undeformed positions in memory and rebuilds the mouth
 * and brow regions every time the jaw / expression changes, which is what drives
 * lip-sync and expressions.
 */

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));
const gauss = (value: number, center: number, spread: number) =>
  Math.exp(-((value - center) ** 2) / (2 * spread * spread));

function smoothstep(edge0: number, edge1: number, x: number) {
  const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

export interface AvatarPalette {
  skin: string;
  hair: string;
  eye: string;
  lip: string;
  accent: string;
  jacket: string;
  shirt: string;
  trim: string;
}

export function paletteFromSpec(spec?: Partial<AvatarSpec> | null): AvatarPalette {
  return {
    skin: spec?.colors?.skin || '#c98f6f',
    hair: spec?.colors?.hair || '#241b17',
    eye: spec?.colors?.eye || '#3a2b22',
    lip: spec?.colors?.lip || '#a2605b',
    accent: spec?.colors?.accent || '#6fe3d0',
    jacket: spec?.clothing?.jacket || '#1e2028',
    shirt: spec?.clothing?.shirt || '#cfd4de',
    trim: spec?.clothing?.trim || '#3c4352',
  };
}

function makeNoiseTexture(size = 256, strength = 0.5): THREE.DataTexture {
  const data = new Uint8Array(size * size * 4);
  let seed = 1337;
  const random = () => {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff;
    return seed / 0x7fffffff;
  };
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      const index = (y * size + x) * 4;
      const course = Math.sin(x * 0.11) * Math.cos(y * 0.13) * 12;
      const fine = (random() - 0.5) * 90 * strength;
      const value = clamp(128 + course + fine, 0, 255);
      data[index] = value;
      data[index + 1] = value;
      data[index + 2] = value;
      data[index + 3] = 255;
    }
  }
  const texture = new THREE.DataTexture(data, size, size, THREE.RGBAFormat);
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(3, 3);
  texture.needsUpdate = true;
  return texture;
}

export function irisTexture(color: string): THREE.CanvasTexture {
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const base = new THREE.Color(color);
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, size, size);
    const gradient = ctx.createRadialGradient(size / 2, size / 2, size * 0.06, size / 2, size / 2, size * 0.5);
    const light = base.clone().offsetHSL(0, 0.05, 0.22);
    const mid = base.clone();
    const dark = base.clone().offsetHSL(0, 0.02, -0.38);
    gradient.addColorStop(0, `#${dark.getHexString()}`);
    gradient.addColorStop(0.35, `#${mid.getHexString()}`);
    gradient.addColorStop(0.78, `#${light.getHexString()}`);
    gradient.addColorStop(1, `#${dark.getHexString()}`);
    ctx.fillStyle = gradient;
    ctx.beginPath();
    ctx.arc(size / 2, size / 2, size * 0.5, 0, Math.PI * 2);
    ctx.fill();
    // fibrous texture
    ctx.globalAlpha = 0.22;
    for (let i = 0; i < 320; i += 1) {
      const angle = Math.random() * Math.PI * 2;
      const inner = size * 0.14;
      const outer = size * (0.3 + Math.random() * 0.2);
      ctx.strokeStyle = Math.random() > 0.5 ? '#ffffff' : '#000000';
      ctx.lineWidth = Math.random() * 1.6;
      ctx.beginPath();
      ctx.moveTo(size / 2 + Math.cos(angle) * inner, size / 2 + Math.sin(angle) * inner);
      ctx.lineTo(size / 2 + Math.cos(angle) * outer, size / 2 + Math.sin(angle) * outer);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
    // limbal ring
    ctx.strokeStyle = 'rgba(0,0,0,0.75)';
    ctx.lineWidth = size * 0.06;
    ctx.beginPath();
    ctx.arc(size / 2, size / 2, size * 0.47, 0, Math.PI * 2);
    ctx.stroke();
    // pupil
    ctx.fillStyle = '#050505';
    ctx.beginPath();
    ctx.arc(size / 2, size / 2, size * 0.2, 0, Math.PI * 2);
    ctx.fill();
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

export function radialSprite(inner: string, outer: string, size = 128): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    gradient.addColorStop(0, inner);
    gradient.addColorStop(1, outer);
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, size, size);
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

// ---------------------------------------------------------------------------
// Facial rig
// ---------------------------------------------------------------------------

export interface FacePose {
  jaw: number;        // 0..1
  smile: number;      // -1 (frown) .. 1 (smile)
  pucker: number;     // 0..1
  brow: number;       // -1 (furrow) .. 1 (raise)
  squint: number;     // 0..1
  sneer: number;      // 0..1
}

export const NEUTRAL_POSE: FacePose = {
  jaw: 0, smile: 0, pucker: 0, brow: 0, squint: 0, sneer: 0,
};

export class FaceRig {
  private geometry: THREE.BufferGeometry;
  private base: Float32Array;
  private lastPose: FacePose = { ...NEUTRAL_POSE };
  private jawGroup: THREE.Object3D | null = null;

  constructor(geometry: THREE.BufferGeometry) {
    this.geometry = geometry;
    const position = geometry.getAttribute('position') as THREE.BufferAttribute;
    this.base = new Float32Array(position.array as Float32Array);
  }

  /** Rebuild deformed vertices for the given pose. Returns true when geometry changed. */
  apply(pose: FacePose): boolean {
    const delta =
      Math.abs(pose.jaw - this.lastPose.jaw) +
      Math.abs(pose.smile - this.lastPose.smile) +
      Math.abs(pose.pucker - this.lastPose.pucker) +
      Math.abs(pose.brow - this.lastPose.brow) +
      Math.abs(pose.squint - this.lastPose.squint) +
      Math.abs(pose.sneer - this.lastPose.sneer);
    if (delta < 0.004) return false;
    this.lastPose = { ...pose };

    const attribute = this.geometry.getAttribute('position') as THREE.BufferAttribute;
    const target = attribute.array as Float32Array;
    const base = this.base;

    for (let index = 0; index < target.length; index += 3) {
      let x = base[index];
      let y = base[index + 1];
      let z = base[index + 2];

      // --- jaw: rotate the lower face around a hinge behind and below the ears
      const jawWeight = smoothstep(-0.12, -0.55, y) * smoothstep(-0.2, 0.35, z);
      if (pose.jaw > 0.001 && jawWeight > 0.001) {
        const angle = pose.jaw * 0.42 * jawWeight;
        const hingeY = 0.02;
        const hingeZ = -0.28;
        const dy = y - hingeY;
        const dz = z - hingeZ;
        y = hingeY + dy * Math.cos(angle) - dz * Math.sin(angle);
        z = hingeZ + dy * Math.sin(angle) + dz * Math.cos(angle);
      }

      // --- mouth corners
      const mouthBand = gauss(y, -0.42, 0.16) * smoothstep(0.35, 0.7, z);
      if (mouthBand > 0.001) {
        const corner = smoothstep(0.12, 0.38, Math.abs(x)) * mouthBand;
        if (pose.smile !== 0) {
          y += pose.smile * 0.055 * corner;
          x += Math.sign(x) * pose.smile * 0.035 * corner;
          z -= Math.abs(pose.smile) * 0.012 * corner;
        }
        if (pose.sneer > 0.001) {
          y += pose.sneer * 0.03 * corner * Math.sign(x || 1);
        }
        if (pose.pucker > 0.001) {
          const centre = gauss(x, 0, 0.28) * mouthBand;
          x -= x * pose.pucker * 0.45 * centre;
          z += pose.pucker * 0.05 * centre;
        }
      }

      // --- brow ridge
      const browBand = gauss(y, 0.34, 0.13) * smoothstep(0.2, 0.55, z) * smoothstep(0.65, 0.25, Math.abs(x));
      if (pose.brow !== 0 && browBand > 0.001) {
        y += pose.brow * 0.05 * browBand;
        z += Math.max(0, pose.brow) * 0.012 * browBand;
        if (pose.brow < 0) z += Math.abs(pose.brow) * 0.018 * browBand;
      }

      // --- eye aperture (squint lowers the upper lid area slightly)
      if (pose.squint > 0.001) {
        const eyeBand =
          gauss(y, 0.18, 0.09) *
          gauss(Math.abs(x), 0.36, 0.14) *
          smoothstep(0.45, 0.8, z);
        y -= pose.squint * 0.02 * eyeBand;
      }

      target[index] = x;
      target[index + 1] = y;
      target[index + 2] = z;
    }
    attribute.needsUpdate = true;
    this.geometry.computeVertexNormals();
    return true;
  }
}

// ---------------------------------------------------------------------------
// Head + face
// ---------------------------------------------------------------------------

export interface HeadParts {
  group: THREE.Group;
  headGeometry: THREE.BufferGeometry;
  faceRig: FaceRig;
  eyes: {
    left: EyeParts;
    right: EyeParts;
  };
  brows: { left: THREE.Mesh; right: THREE.Mesh };
  mouth: {
    upperLip: THREE.Mesh;
    lowerLip: THREE.Mesh;
    interior: THREE.Mesh;
    upperTeeth: THREE.Mesh;
    lowerTeeth: THREE.Mesh;
  };
  hair: THREE.Group;
  materials: {
    skin: THREE.MeshPhysicalMaterial;
    hair: THREE.MeshStandardMaterial;
    lip: THREE.MeshPhysicalMaterial;
  };
}

export interface EyeParts {
  socket: THREE.Group;
  look: THREE.Group;
  upperLid: THREE.Mesh;
  lowerLid: THREE.Mesh;
  iris: THREE.Mesh;
  pupil: THREE.Mesh;
}

const HEAD_SCALE = new THREE.Vector3(0.078, 0.112, 0.099);
const EYE_X = 0.335;
const EYE_Y = 0.13;
const EYE_Z = 0.80;
const EYE_RADIUS = 0.132;

export function buildHead(palette: AvatarPalette, proportions: AvatarSpec['proportions'], quality: 'low' | 'medium' | 'high'): HeadParts {
  const segments = quality === 'high' ? 96 : quality === 'medium' ? 72 : 48;
  const rings = quality === 'high' ? 64 : quality === 'medium' ? 48 : 32;
  const geometry = new THREE.SphereGeometry(1, segments, rings);
  const position = geometry.getAttribute('position') as THREE.BufferAttribute;
  const array = position.array as Float32Array;
  const faceWidth = clamp(proportions?.faceWidth ?? 1, 0.85, 1.15);
  const jawWidth = clamp(proportions?.jawWidth ?? 1, 0.86, 1.12);
  const foreheadWidth = clamp(proportions?.foreheadWidth ?? 1, 0.9, 1.1);

  for (let index = 0; index < array.length; index += 3) {
    let x = array[index];
    let y = array[index + 1];
    let z = array[index + 2];

    // Jaw and chin taper below the eye line.
    if (y < -0.05) {
      const t = smoothstep(-0.05, -0.95, y);
      x *= 1 - 0.26 * t * (1.35 - jawWidth);
      z *= 1 - 0.14 * t;
      y -= 0.02 * t;
    }
    // Flatten the back of the skull and the temples.
    if (z < 0) z *= 0.97;
    x *= 1 - 0.045 * gauss(y, 0.52, 0.22);
    // Forehead width
    x *= 1 + (foreheadWidth - 1) * 0.5 * smoothstep(0.05, 0.6, y) * smoothstep(-0.2, 0.5, z);
    // Overall face width
    x *= faceWidth;

    // Cheekbones
    const cheek =
      gauss(Math.abs(x), 0.58, 0.3) * gauss(y, -0.12, 0.2) * smoothstep(0.05, 0.8, z);
    z += 0.028 * cheek;
    x += Math.sign(x) * 0.016 * cheek;

    // Brow ridge
    z += 0.034 * gauss(y, 0.33, 0.13) * gauss(x, 0, 0.42) * smoothstep(0.25, 0.75, z);

    // Eye sockets (two shallow hollows)
    for (const side of [-1, 1]) {
      const dx = x - side * EYE_X * faceWidth;
      const dy = y - EYE_Y;
      const dist = Math.hypot(dx, dy * 1.15);
      if (dist < 0.34) {
        z -= 0.05 * (1 - dist / 0.34) ** 1.6;
      }
    }

    // Nasal ridge: a narrow vertical bridge that widens at the tip.
    const centreMask = 1 - smoothstep(0.0, 0.15, Math.abs(x));
    const bridge = smoothstep(-0.33, 0.05, y) * smoothstep(0.3, 0.05, y) * centreMask;
    z += 0.085 * bridge;
    z += 0.035 * gauss(x, 0, 0.055) * gauss(y, -0.24, 0.06);
    // Nostril wings
    z += 0.018 * gauss(Math.abs(x), 0.09, 0.05) * gauss(y, -0.27, 0.05);
    // Philtrum dip
    z -= 0.012 * gauss(x, 0, 0.045) * gauss(y, -0.36, 0.04);
    // Chin projection
    z += 0.03 * gauss(x, 0, 0.16) * gauss(y, -0.74, 0.14);

    array[index] = x;
    array[index + 1] = y;
    array[index + 2] = z;
  }
  position.needsUpdate = true;
  geometry.computeVertexNormals();

  const group = new THREE.Group();
  group.name = 'head';

  /**
   * Front surface of the deformed skull at an (x, y) point, in unit space.
   * Features are placed against this instead of guessed z values, so a wider
   * jaw or flatter cheeks cannot leave an eye or a lip floating in the air.
   */
  const frontSurface = (x: number, y: number, radius = 0.1): number => {
    let best = 0;
    for (let index = 0; index < array.length; index += 3) {
      const vx = array[index];
      const vy = array[index + 1];
      const vz = array[index + 2];
      if (vz <= 0) continue;
      if (Math.abs(vx - x) > radius || Math.abs(vy - y) > radius) continue;
      if (Math.hypot(vx - x, vy - y) > radius) continue;
      if (vz > best) best = vz;
    }
    return best || Math.sqrt(Math.max(0.04, 1 - x * x - y * y));
  };

  // Facial features are authored in the unit sphere the skull is built in.
  // One scaled group puts every feature on the same metric scale as the mesh.
  const face = new THREE.Group();
  face.name = 'face';
  face.scale.copy(HEAD_SCALE);
  group.add(face);

  const noise = makeNoiseTexture(256, 0.55);
  const skin = new THREE.MeshPhysicalMaterial({
    color: new THREE.Color(palette.skin),
    roughness: 0.62,
    metalness: 0.0,
    clearcoat: 0.08,
    clearcoatRoughness: 0.6,
    sheen: 0.22,
    sheenRoughness: 0.75,
    sheenColor: new THREE.Color('#ff8f7a'),
    bumpMap: noise,
    bumpScale: 0.012,
  });
  const headMesh = new THREE.Mesh(geometry, skin);
  headMesh.castShadow = true;
  headMesh.receiveShadow = true;
  face.add(headMesh);

  const faceRig = new FaceRig(geometry);

  // ---- ears
  const earMaterial = skin;
  for (const side of [-1, 1] as const) {
    // Unit-space sizes: ~6 cm tall, ~2 cm thick once scaled by HEAD_SCALE.
    const ear = new THREE.Mesh(new THREE.SphereGeometry(0.44, 20, 16), earMaterial);
    ear.position.set(side * 0.92 * faceWidth, 0.0, -0.05);
    ear.scale.set(0.30, 0.64, 0.40);
    ear.rotation.z = side * 0.14;
    ear.rotation.y = side * -0.18;
    ear.castShadow = true;
    face.add(ear);
    const concha = new THREE.Mesh(
      new THREE.TorusGeometry(0.2, 0.05, 8, 20, Math.PI * 1.4),
      earMaterial,
    );
    concha.position.set(side * 0.99 * faceWidth, 0.0, 0.02);
    concha.rotation.set(0.4, side * Math.PI * 0.5, 0);
    face.add(concha);
  }

  // ---- eyes
  const irisMap = irisTexture(palette.eye);
  const eyeX = (side: number) => side * EYE_X * faceWidth;
  const makeEye = (side: -1 | 1): EyeParts => {
    const socket = new THREE.Group();
    // Centre the eyeball so the cornea clears the socket without bulging past
    // the lids: the sphere front ends up ~3 mm proud of the skull surface.
    socket.position.set(eyeX(side), EYE_Y, frontSurface(eyeX(side), EYE_Y) - EYE_RADIUS * 0.75);
    face.add(socket);

    const scleraMaterial = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color('#efe9e2'),
      roughness: 0.22,
      metalness: 0,
      clearcoat: 0.6,
      clearcoatRoughness: 0.15,
    });
    const sclera = new THREE.Mesh(new THREE.SphereGeometry(EYE_RADIUS, 32, 24), scleraMaterial);
    sclera.scale.set(1, 1, 1);
    socket.add(sclera);

    const look = new THREE.Group();
    socket.add(look);
    const irisMaterial = new THREE.MeshPhysicalMaterial({
      map: irisMap,
      roughness: 0.35,
      metalness: 0.0,
      transparent: true,
    });
    const iris = new THREE.Mesh(new THREE.CircleGeometry(EYE_RADIUS * 0.46, 32), irisMaterial);
    iris.position.set(0, 0, EYE_RADIUS * 0.955);
    look.add(iris);

    const pupil = new THREE.Mesh(
      new THREE.CircleGeometry(EYE_RADIUS * 0.19, 24),
      new THREE.MeshBasicMaterial({ color: '#050505' }),
    );
    pupil.position.set(0, 0, EYE_RADIUS * 0.965);
    look.add(pupil);

    const cornea = new THREE.Mesh(
      new THREE.SphereGeometry(EYE_RADIUS * 1.03, 24, 18),
      new THREE.MeshPhysicalMaterial({
        color: '#ffffff',
        transparent: true,
        opacity: 0.12,
        roughness: 0.02,
        metalness: 0,
        clearcoat: 1,
        clearcoatRoughness: 0.02,
        transmission: 0.0,
        depthWrite: false,
      }),
    );
    socket.add(cornea);

    const lidMaterial = skin;
    const upperLid = new THREE.Mesh(
      new THREE.SphereGeometry(EYE_RADIUS * 1.09, 28, 18, 0, Math.PI * 2, 0, Math.PI * 0.52),
      lidMaterial,
    );
    upperLid.rotation.x = -0.5;
    upperLid.castShadow = false;
    socket.add(upperLid);

    const lowerLid = new THREE.Mesh(
      new THREE.SphereGeometry(EYE_RADIUS * 1.08, 28, 18, 0, Math.PI * 2, Math.PI * 0.68, Math.PI * 0.32),
      lidMaterial,
    );
    lowerLid.rotation.x = 0.22;
    socket.add(lowerLid);

    return { socket, look, upperLid, lowerLid, iris, pupil };
  };

  const left = makeEye(-1);
  const right = makeEye(1);

  // ---- brows
  const hair = new THREE.MeshStandardMaterial({
    color: new THREE.Color(palette.hair),
    roughness: 0.82,
    metalness: 0.02,
  });
  const browOrbit = (side: -1 | 1, x: number, y: number) => {
    const px = side * x * faceWidth;
    return new THREE.Vector3(px, y, frontSurface(px, y, 0.07) + 0.012);
  };
  const makeBrow = (side: -1 | 1) => {
    const curve = new THREE.CatmullRomCurve3([
      browOrbit(side, 0.1, 0.215),
      browOrbit(side, 0.28, 0.276),
      browOrbit(side, 0.46, 0.283),
      browOrbit(side, 0.62, 0.252),
    ]);
    const brow = new THREE.Mesh(new THREE.TubeGeometry(curve, 24, 0.03, 8, false), hair);
    brow.scale.set(1, 0.72, 1);
    return brow;
  };
  const leftBrow = makeBrow(-1);
  const rightBrow = makeBrow(1);
  face.add(leftBrow, rightBrow);

  // ---- mouth
  const lipMaterial = new THREE.MeshPhysicalMaterial({
    color: new THREE.Color(palette.lip),
    roughness: 0.42,
    clearcoat: 0.35,
    clearcoatRoughness: 0.4,
    sheen: 0.3,
  });
  const mouth = new THREE.Group();
  mouth.name = 'mouth';
  face.add(mouth);

  // Lip band geometry sits against the measured surface (unit space), with the
  // lips standing ~2 mm proud of the skin and the cavity recessed behind it.
  const lipY = -0.4;
  const surfaceZ = frontSurface(0, lipY, 0.12);
  const upperLip = new THREE.Mesh(new THREE.CapsuleGeometry(0.055, 0.52, 6, 16), lipMaterial);
  upperLip.rotation.z = Math.PI / 2;
  upperLip.position.set(0, -0.362, surfaceZ + 0.012);
  upperLip.scale.set(0.62, 1, 0.78);
  mouth.add(upperLip);

  const lowerLip = new THREE.Mesh(new THREE.CapsuleGeometry(0.058, 0.47, 6, 16), lipMaterial);
  lowerLip.rotation.z = Math.PI / 2;
  lowerLip.position.set(0, -0.428, surfaceZ + 0.008);
  lowerLip.scale.set(0.68, 1, 0.8);
  mouth.add(lowerLip);

  const interior = new THREE.Mesh(
    new THREE.SphereGeometry(0.18, 20, 16),
    new THREE.MeshStandardMaterial({ color: '#28100f', roughness: 0.85 }),
  );
  interior.scale.set(1.75, 0.8, 0.5);
  interior.position.set(0, -0.396, surfaceZ - 0.045);
  interior.visible = false;
  mouth.add(interior);

  const teethMaterial = new THREE.MeshPhysicalMaterial({
    color: '#efe7dc', roughness: 0.28, clearcoat: 0.5, clearcoatRoughness: 0.25,
  });
  const upperTeeth = new THREE.Mesh(new THREE.BoxGeometry(0.54, 0.055, 0.05), teethMaterial);
  upperTeeth.position.set(0, -0.388, surfaceZ - 0.03);
  upperTeeth.visible = false;
  mouth.add(upperTeeth);
  const lowerTeeth = new THREE.Mesh(new THREE.BoxGeometry(0.48, 0.05, 0.045), teethMaterial);
  lowerTeeth.position.set(0, -0.432, surfaceZ - 0.034);
  lowerTeeth.visible = false;
  mouth.add(lowerTeeth);

  // ---- hair
  const hairGroup = new THREE.Group();
  hairGroup.name = 'hair';
  face.add(hairGroup);

  const capGeometry = new THREE.SphereGeometry(1.035, 40, 24, 0, Math.PI * 2, 0, Math.PI * 0.62);
  const cap = new THREE.Mesh(capGeometry, hair);
  cap.rotation.x = 0.12;
  cap.castShadow = true;
  hairGroup.add(cap);

  const backHair = new THREE.Mesh(
    new THREE.SphereGeometry(1.02, 32, 20, Math.PI * 0.15, Math.PI * 1.7, 0, Math.PI * 0.75),
    hair,
  );
  backHair.scale.set(1.04, 1.12, 1.06);
  backHair.position.set(0, -0.08, -0.02);
  hairGroup.add(backHair);

  const strandCount = quality === 'high' ? 900 : quality === 'medium' ? 460 : 180;
  const bladeGeometry = new THREE.PlaneGeometry(0.05, 0.34, 1, 4);
  bladeGeometry.translate(0, -0.17, 0);
  const strands = new THREE.InstancedMesh(bladeGeometry, hair, strandCount);
  strands.castShadow = false;
  const dummy = new THREE.Object3D();
  const color = new THREE.Color();
  let placed = 0;
  let guard = 0;
  while (placed < strandCount && guard < strandCount * 8) {
    guard += 1;
    // Sample the scalp: upper hemisphere, biased to the crown and sides.
    const u = Math.random();
    const v = Math.random();
    const theta = Math.acos(1 - u * 0.92);
    const phi = v * Math.PI * 2;
    const px = Math.sin(theta) * Math.cos(phi);
    const py = Math.cos(theta);
    const pz = Math.sin(theta) * Math.sin(phi);
    if (py < 0.05 && pz > 0.15) continue; // keep the face clear
    if (pz > 0.72 && py < 0.62) continue; // keep the forehead clear
    const normal = new THREE.Vector3(px, py, pz).normalize();
    dummy.position.set(px * 1.02, py * 1.02 + 0.012, pz * 1.02);
    const outward = normal.clone();
    const down = new THREE.Vector3(0, -1, 0);
    const direction = outward.clone().multiplyScalar(0.55).add(down).normalize();
    const quaternion = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, -1, 0), direction);
    dummy.quaternion.copy(quaternion);
    dummy.rotateY((Math.random() - 0.5) * 0.6);
    const scale = 0.7 + Math.random() * 0.7;
    dummy.scale.set(0.7 + Math.random() * 0.5, scale, 1);
    dummy.updateMatrix();
    strands.setMatrixAt(placed, dummy.matrix);
    color.set(palette.hair).offsetHSL(
      (Math.random() - 0.5) * 0.03,
      (Math.random() - 0.5) * 0.1,
      (Math.random() - 0.5) * 0.12,
    );
    strands.setColorAt(placed, color);
    placed += 1;
  }
  strands.count = placed;
  strands.instanceMatrix.needsUpdate = true;
  if (strands.instanceColor) strands.instanceColor.needsUpdate = true;
  hairGroup.add(strands);

  return {
    group,
    headGeometry: geometry,
    faceRig,
    eyes: { left, right },
    brows: { left: leftBrow, right: rightBrow },
    mouth: { upperLip, lowerLip, interior, upperTeeth, lowerTeeth },
    hair: hairGroup,
    materials: { skin, hair, lip: lipMaterial },
  };
}

// ---------------------------------------------------------------------------
// Body
// ---------------------------------------------------------------------------

export interface BodyParts {
  group: THREE.Group;
  chest: THREE.Object3D;
  shoulderLeft: THREE.Object3D;
  shoulderRight: THREE.Object3D;
  arms: { left: THREE.Group; right: THREE.Group };
  hands: { left: THREE.Group; right: THREE.Group };
  collar: THREE.Mesh;
  materials: { jacket: THREE.MeshStandardMaterial; shirt: THREE.MeshStandardMaterial; skin: THREE.MeshPhysicalMaterial };
}

function buildHand(side: -1 | 1, skin: THREE.Material): THREE.Group {
  const hand = new THREE.Group();
  const palm = new THREE.Mesh(new THREE.SphereGeometry(0.045, 20, 14), skin);
  palm.scale.set(0.85, 1.15, 0.42);
  hand.add(palm);
  for (let finger = 0; finger < 4; finger += 1) {
    const length = 0.042 - Math.abs(finger - 1.2) * 0.004;
    const joint = new THREE.Mesh(new THREE.CapsuleGeometry(0.0095, length, 3, 8), skin);
    joint.position.set((finger - 1.5) * 0.021, -0.052, 0.002);
    joint.rotation.z = side * (finger - 1.5) * 0.06;
    joint.rotation.x = 0.16;
    hand.add(joint);
  }
  const thumb = new THREE.Mesh(new THREE.CapsuleGeometry(0.011, 0.032, 3, 8), skin);
  thumb.position.set(side * -0.038, -0.012, 0.006);
  thumb.rotation.set(0.4, 0, side * 0.9);
  hand.add(thumb);
  return hand;
}

export function buildBody(palette: AvatarPalette, skinMaterial: THREE.Material, quality: 'low' | 'medium' | 'high'): BodyParts {
  const group = new THREE.Group();
  group.name = 'body';
  const segments = quality === 'low' ? 12 : 20;

  const jacket = new THREE.MeshStandardMaterial({
    color: new THREE.Color(palette.jacket),
    roughness: 0.68,
    metalness: 0.05,
  });
  const shirt = new THREE.MeshStandardMaterial({
    color: new THREE.Color(palette.shirt),
    roughness: 0.72,
    metalness: 0.0,
  });

  // Chest / torso built from a lathe profile so the silhouette reads human.
  const profile: THREE.Vector2[] = [];
  const torsoProfile: [number, number][] = [
    [0.0, 0.0], [0.17, 0.02], [0.2, 0.12], [0.215, 0.28], [0.225, 0.42],
    [0.235, 0.52], [0.24, 0.58], [0.225, 0.64], [0.19, 0.7], [0.14, 0.74],
    [0.085, 0.77], [0.07, 0.8],
  ];
  for (const [radius, height] of torsoProfile) {
    profile.push(new THREE.Vector2(radius, height));
  }
  const torsoGeometry = new THREE.LatheGeometry(profile, quality === 'low' ? 20 : 36);
  torsoGeometry.scale(1, 1, 0.66);
  const torso = new THREE.Mesh(torsoGeometry, jacket);
  torso.position.y = 0.92;
  torso.castShadow = true;
  torso.receiveShadow = true;
  group.add(torso);

  // Shirt panel under the jacket opening.
  const shirtPanel = new THREE.Mesh(new THREE.CylinderGeometry(0.155, 0.16, 0.4, 20, 1, true, -0.6, 1.2), shirt);
  shirtPanel.position.set(0, 1.22, 0.02);
  shirtPanel.scale.z = 0.72;
  group.add(shirtPanel);

  const collar = new THREE.Mesh(new THREE.TorusGeometry(0.075, 0.017, 8, 24, Math.PI * 1.2), jacket);
  collar.position.set(0, 1.44, 0.01);
  collar.rotation.set(Math.PI * 0.5, 0, Math.PI * 0.1);
  group.add(collar);

  const chest = new THREE.Group();
  chest.position.y = 1.24;
  group.add(chest);

  // Shoulders + arms
  const makeArm = (side: -1 | 1) => {
    const shoulder = new THREE.Group();
    shoulder.position.set(side * 0.235, 1.42, 0);
    group.add(shoulder);

    const deltoid = new THREE.Mesh(new THREE.SphereGeometry(0.075, segments, segments), jacket);
    deltoid.scale.set(1, 1.05, 0.95);
    shoulder.add(deltoid);

    const upper = new THREE.Mesh(new THREE.CapsuleGeometry(0.055, 0.22, 6, segments), jacket);
    upper.position.set(0, -0.17, 0);
    upper.castShadow = true;
    shoulder.add(upper);

    const elbow = new THREE.Group();
    elbow.position.set(0, -0.3, 0);
    shoulder.add(elbow);

    const forearm = new THREE.Mesh(new THREE.CapsuleGeometry(0.046, 0.2, 6, segments), jacket);
    forearm.position.set(0, -0.14, 0);
    forearm.castShadow = true;
    elbow.add(forearm);

    const wrist = new THREE.Group();
    wrist.position.set(0, -0.27, 0);
    elbow.add(wrist);

    const cuff = new THREE.Mesh(new THREE.CylinderGeometry(0.048, 0.046, 0.03, segments), shirt);
    cuff.position.y = 0.01;
    wrist.add(cuff);

    const hand = buildHand(side, skinMaterial);
    hand.position.set(0, -0.05, 0);
    wrist.add(hand);

    shoulder.rotation.z = side * 0.09;
    elbow.rotation.x = -0.16;
    return { shoulder, elbow, hand: wrist as unknown as THREE.Group, upper };
  };

  const left = makeArm(-1);
  const right = makeArm(1);

  return {
    group,
    chest,
    shoulderLeft: left.shoulder,
    shoulderRight: right.shoulder,
    arms: {
      left: left.elbow,
      right: right.elbow,
    },
    hands: { left: left.hand, right: right.hand },
    collar,
    materials: { jacket, shirt, skin: skinMaterial as THREE.MeshPhysicalMaterial },
  };
}

export function disposeObject(object: THREE.Object3D) {
  object.traverse((child) => {
    const mesh = child as THREE.Mesh;
    if (mesh.geometry) mesh.geometry.dispose();
    const material = (mesh as unknown as { material?: THREE.Material | THREE.Material[] }).material;
    if (Array.isArray(material)) material.forEach((entry) => entry.dispose());
    else if (material) material.dispose();
  });
}
