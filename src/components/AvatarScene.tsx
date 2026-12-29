import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import type { AvatarGesture, AvatarMood, PersonalityProfile } from '../lib/personality';

interface AvatarSceneProps {
  profile: PersonalityProfile;
  speaking: boolean;
  mood: AvatarMood;
  gesture: AvatarGesture;
}

interface AvatarState {
  profile: PersonalityProfile;
  speaking: boolean;
  mood: AvatarMood;
  gesture: AvatarGesture;
}

/**
 * A small, dependency-light 3D character. The scene is intentionally made
 * from primitives so the whole avatar works offline and needs no image assets.
 */
export default function AvatarScene({ profile, speaking, mood, gesture }: AvatarSceneProps) {
  const mountRef = useRef<HTMLDivElement>(null);
  const stateRef = useRef<AvatarState>({ profile, speaking, mood, gesture });

  useEffect(() => {
    stateRef.current = { profile, speaking, mood, gesture };
  }, [profile, speaking, mood, gesture]);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
    camera.position.set(0, 0.65, 6);
    camera.lookAt(0, 0.1, 0);

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      const fallback = document.createElement('div');
      fallback.className = 'avatar-fallback';
      fallback.textContent = profile.initials;
      fallback.setAttribute('aria-label', `3D preview unavailable for ${profile.name}`);
      mount.appendChild(fallback);
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.12;
    renderer.domElement.className = 'avatar-webgl';
    renderer.domElement.setAttribute('aria-label', `3D avatar of ${profile.name}`);
    mount.appendChild(renderer.domElement);

    scene.add(new THREE.HemisphereLight(0xe4e7ff, 0x29233a, 2.1));
    const keyLight = new THREE.DirectionalLight(0xfff0df, 3.1);
    keyLight.position.set(-3, 5, 4);
    scene.add(keyLight);
    const rimLight = new THREE.PointLight(0x9292ff, 22, 12);
    rimLight.position.set(3, 2, -2);
    scene.add(rimLight);
    const fillLight = new THREE.PointLight(0xc4f58a, 8, 8);
    fillLight.position.set(-3, 0, 2);
    scene.add(fillLight);

    const floorMaterial = new THREE.MeshStandardMaterial({
      color: 0x292b3e,
      roughness: 0.82,
      metalness: 0.08,
      transparent: true,
      opacity: 0.88,
    });
    const floor = new THREE.Mesh(new THREE.CircleGeometry(2.25, 64), floorMaterial);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -1.62;
    scene.add(floor);

    const floorRing = new THREE.Mesh(
      new THREE.TorusGeometry(1.58, 0.012, 8, 80),
      new THREE.MeshBasicMaterial({ color: 0xaaa8ff, transparent: true, opacity: 0.38 }),
    );
    floorRing.rotation.x = -Math.PI / 2;
    floorRing.position.y = -1.605;
    scene.add(floorRing);

    const backRing = new THREE.Mesh(
      new THREE.TorusGeometry(1.02, 0.009, 8, 72),
      new THREE.MeshBasicMaterial({ color: 0xaaa8ff, transparent: true, opacity: 0.16 }),
    );
    backRing.position.set(0, 0.55, -0.85);
    scene.add(backRing);

    // A few quiet points give the stage depth without distracting from the face.
    const particlePositions: number[] = [];
    for (let index = 0; index < 34; index += 1) {
      const angle = index * 2.39;
      const radius = 1.5 + (index % 5) * 0.18;
      particlePositions.push(
        Math.cos(angle) * radius,
        -1.1 + ((index * 0.37) % 2.8),
        Math.sin(angle) * radius - 0.6,
      );
    }
    const particleGeometry = new THREE.BufferGeometry();
    particleGeometry.setAttribute('position', new THREE.Float32BufferAttribute(particlePositions, 3));
    const particles = new THREE.Points(
      particleGeometry,
      new THREE.PointsMaterial({ color: 0xc4f58a, size: 0.025, transparent: true, opacity: 0.5 }),
    );
    scene.add(particles);

    const character = new THREE.Group();
    scene.add(character);

    const shirtMaterial = new THREE.MeshStandardMaterial({ color: profile.avatar.shirt, roughness: 0.62 });
    const hairMaterial = new THREE.MeshStandardMaterial({ color: profile.avatar.hair, roughness: 0.78 });
    const skinMaterial = new THREE.MeshStandardMaterial({ color: profile.avatar.skin, roughness: 0.72 });
    const darkMaterial = new THREE.MeshStandardMaterial({ color: 0x24202b, roughness: 0.7 });
    const eyeWhiteMaterial = new THREE.MeshStandardMaterial({ color: 0xfff8f1, roughness: 0.5 });
    const accentMaterial = new THREE.MeshStandardMaterial({
      color: profile.avatar.accent,
      roughness: 0.5,
      emissive: profile.avatar.accent,
      emissiveIntensity: 0.08,
    });
    const cheekMaterial = new THREE.MeshStandardMaterial({
      color: 0xe58e8e,
      transparent: true,
      opacity: 0.28,
      roughness: 0.8,
    });

    const addMesh = (
      geometry: THREE.BufferGeometry,
      material: THREE.Material,
      position: [number, number, number],
      scale: [number, number, number] = [1, 1, 1],
      parent: THREE.Object3D = character,
    ) => {
      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.set(...position);
      mesh.scale.set(...scale);
      parent.add(mesh);
      return mesh;
    };

    // Torso, neck, and a friendly rounded silhouette.
    addMesh(new THREE.CapsuleGeometry(0.53, 0.62, 8, 24), shirtMaterial, [0, -0.25, 0], [1, 1, 0.68]);
    addMesh(new THREE.CylinderGeometry(0.19, 0.21, 0.3, 24), skinMaterial, [0, 0.65, 0]);
    addMesh(new THREE.BoxGeometry(0.18, 0.22, 0.025), accentMaterial, [-0.22, 0.02, 0.365]);
    addMesh(new THREE.SphereGeometry(0.045, 16, 12), accentMaterial, [0.24, 0.08, 0.37]);

    // Legs and shoes keep the character grounded in the stage.
    const pantsMaterial = new THREE.MeshStandardMaterial({ color: 0x292a3a, roughness: 0.8 });
    addMesh(new THREE.CapsuleGeometry(0.18, 0.36, 6, 16), pantsMaterial, [-0.25, -1.24, 0]);
    addMesh(new THREE.CapsuleGeometry(0.18, 0.36, 6, 16), pantsMaterial, [0.25, -1.24, 0]);
    addMesh(new THREE.SphereGeometry(0.2, 20, 12), darkMaterial, [-0.25, -1.55, 0.12], [1, 0.45, 1.35]);
    addMesh(new THREE.SphereGeometry(0.2, 20, 12), darkMaterial, [0.25, -1.55, 0.12], [1, 0.45, 1.35]);

    // Head and hair. The hair cap stops above the eyes so the face stays open.
    const head = new THREE.Group();
    head.position.set(0, 1.18, 0);
    character.add(head);
    addMesh(new THREE.SphereGeometry(0.56, 48, 32), skinMaterial, [0, 0, 0], [0.92, 1.04, 0.9], head);
    addMesh(new THREE.SphereGeometry(0.15, 20, 16), skinMaterial, [-0.5, 0.01, 0], [0.65, 1.1, 0.55], head);
    addMesh(new THREE.SphereGeometry(0.15, 20, 16), skinMaterial, [0.5, 0.01, 0], [0.65, 1.1, 0.55], head);
    addMesh(
      new THREE.SphereGeometry(0.575, 48, 24, 0, Math.PI * 2, 0, Math.PI * 0.43),
      hairMaterial,
      [0, 0.05, -0.025],
      [0.94, 0.95, 0.94],
      head,
    );
    addMesh(new THREE.SphereGeometry(0.5, 32, 20), hairMaterial, [0, -0.02, -0.25], [0.92, 0.92, 0.42], head);
    addMesh(new THREE.SphereGeometry(0.18, 20, 12), hairMaterial, [-0.22, 0.39, 0.32], [1.1, 0.55, 0.65], head);
    addMesh(new THREE.SphereGeometry(0.16, 20, 12), hairMaterial, [0.18, 0.42, 0.31], [1.1, 0.5, 0.65], head);

    // Face.
    const eyeWhiteLeft = addMesh(new THREE.SphereGeometry(0.085, 20, 16), eyeWhiteMaterial, [-0.18, 0.1, 0.475], [1, 0.7, 0.35], head);
    const eyeWhiteRight = addMesh(new THREE.SphereGeometry(0.085, 20, 16), eyeWhiteMaterial, [0.18, 0.1, 0.475], [1, 0.7, 0.35], head);
    const pupilLeft = addMesh(new THREE.SphereGeometry(0.038, 16, 12), darkMaterial, [-0.18, 0.1, 0.515], [1, 1, 0.3], head);
    const pupilRight = addMesh(new THREE.SphereGeometry(0.038, 16, 12), darkMaterial, [0.18, 0.1, 0.515], [1, 1, 0.3], head);
    addMesh(new THREE.SphereGeometry(0.009, 12, 8), eyeWhiteMaterial, [-0.168, 0.118, 0.53], [1, 1, 0.3], head);
    addMesh(new THREE.SphereGeometry(0.009, 12, 8), eyeWhiteMaterial, [0.192, 0.118, 0.53], [1, 1, 0.3], head);
    const browLeft = addMesh(new THREE.BoxGeometry(0.16, 0.025, 0.025), hairMaterial, [-0.18, 0.25, 0.475], [1, 1, 1], head);
    const browRight = addMesh(new THREE.BoxGeometry(0.16, 0.025, 0.025), hairMaterial, [0.18, 0.25, 0.475], [1, 1, 1], head);
    browLeft.rotation.z = -0.08;
    browRight.rotation.z = 0.08;
    addMesh(new THREE.SphereGeometry(0.075, 20, 16), skinMaterial, [0, -0.035, 0.51], [0.7, 0.9, 0.7], head);
    addMesh(new THREE.SphereGeometry(0.11, 20, 12), cheekMaterial, [-0.31, -0.12, 0.425], [1, 0.48, 0.25], head);
    addMesh(new THREE.SphereGeometry(0.11, 20, 12), cheekMaterial, [0.31, -0.12, 0.425], [1, 0.48, 0.25], head);

    const smile = addMesh(
      new THREE.TorusGeometry(0.115, 0.016, 8, 28, Math.PI),
      darkMaterial,
      [0, -0.18, 0.49],
      [1, 1, 1],
      head,
    );
    smile.rotation.z = Math.PI;
    const mouthOpen = addMesh(
      new THREE.SphereGeometry(0.105, 20, 16),
      darkMaterial,
      [0, -0.18, 0.5],
      [1.15, 0.3, 0.25],
      head,
    );
    mouthOpen.visible = false;

    // Arms are separate pivots so wave and thinking gestures read clearly.
    const makeArm = (side: -1 | 1) => {
      const arm = new THREE.Group();
      arm.position.set(side * 0.57, 0.3, 0);
      character.add(arm);
      addMesh(new THREE.CapsuleGeometry(0.14, 0.58, 6, 16), shirtMaterial, [0, -0.38, 0], [1, 1, 0.9], arm);
      addMesh(new THREE.SphereGeometry(0.155, 20, 16), skinMaterial, [0, -0.84, 0], [0.88, 1.08, 0.85], arm);
      arm.rotation.z = side * 0.14;
      return arm;
    };
    const leftArm = makeArm(-1);
    const rightArm = makeArm(1);

    let pointerX = 0;
    let pointerY = 0;
    let targetPointerX = 0;
    let targetPointerY = 0;
    const onPointerMove = (event: PointerEvent) => {
      const bounds = mount.getBoundingClientRect();
      targetPointerX = ((event.clientX - bounds.left) / bounds.width - 0.5) * 2;
      targetPointerY = ((event.clientY - bounds.top) / bounds.height - 0.5) * 2;
    };
    const onPointerLeave = () => {
      targetPointerX = 0;
      targetPointerY = 0;
    };
    mount.addEventListener('pointermove', onPointerMove);
    mount.addEventListener('pointerleave', onPointerLeave);

    const resize = () => {
      const width = Math.max(mount.clientWidth, 1);
      const height = Math.max(mount.clientHeight, 1);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    const resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(mount);
    resize();

    let animationFrame = 0;
    const clock = new THREE.Clock();
    const animate = () => {
      animationFrame = requestAnimationFrame(animate);
      const elapsed = clock.getElapsedTime();
      const state = stateRef.current;
      pointerX += (targetPointerX - pointerX) * 0.045;
      pointerY += (targetPointerY - pointerY) * 0.045;

      shirtMaterial.color.set(state.profile.avatar.shirt);
      hairMaterial.color.set(state.profile.avatar.hair);
      skinMaterial.color.set(state.profile.avatar.skin);
      accentMaterial.color.set(state.profile.avatar.accent);
      accentMaterial.emissive.set(state.profile.avatar.accent);

      const blinkPhase = elapsed % 4.4;
      const blinking = blinkPhase < 0.12;
      const eyeHeight = blinking ? 0.1 : 0.7;
      eyeWhiteLeft.scale.y = eyeHeight;
      eyeWhiteRight.scale.y = eyeHeight;
      pupilLeft.scale.y = blinking ? 0.1 : 1;
      pupilRight.scale.y = blinking ? 0.1 : 1;

      const isSpeaking = state.speaking;
      mouthOpen.visible = isSpeaking;
      smile.visible = !isSpeaking;
      if (isSpeaking) {
        mouthOpen.scale.y = 0.25 + Math.abs(Math.sin(elapsed * 14)) * 0.95;
        mouthOpen.scale.x = 1.05 + Math.sin(elapsed * 9) * 0.12;
      }

      character.position.y = Math.sin(elapsed * 1.35) * 0.018;
      character.rotation.y = pointerX * 0.1 + Math.sin(elapsed * 0.42) * 0.025;
      head.rotation.y = pointerX * 0.14;
      head.rotation.x = pointerY * 0.035;
      head.rotation.z = 0;
      browLeft.rotation.z = -0.08;
      browRight.rotation.z = 0.08;
      leftArm.rotation.set(0, 0, -0.14);
      rightArm.rotation.set(0, 0, 0.14);

      if (state.mood === 'thoughtful') {
        head.rotation.z = -0.07;
        browLeft.rotation.z = 0.04;
        browRight.rotation.z = -0.04;
      } else if (state.mood === 'curious') {
        head.rotation.z = 0.065;
        browLeft.rotation.z = -0.17;
        browRight.rotation.z = 0.17;
      } else if (state.mood === 'playful') {
        head.rotation.z = Math.sin(elapsed * 2) * 0.035;
      }

      if (state.gesture === 'wave') {
        rightArm.rotation.z = 2.45 + Math.sin(elapsed * 8) * 0.18;
        rightArm.rotation.x = -0.18;
        head.rotation.z = 0.06;
      } else if (state.gesture === 'think') {
        rightArm.rotation.z = 0.95;
        rightArm.rotation.x = -1.05;
        head.rotation.z = -0.09;
      } else if (state.gesture === 'nod') {
        head.rotation.x = Math.sin(elapsed * 7) * 0.09;
      }

      if (isSpeaking) {
        head.rotation.x += Math.sin(elapsed * 7) * 0.018;
      }
      backRing.rotation.z = elapsed * 0.08;
      particles.rotation.y = elapsed * 0.018;
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(animationFrame);
      resizeObserver.disconnect();
      mount.removeEventListener('pointermove', onPointerMove);
      mount.removeEventListener('pointerleave', onPointerLeave);
      scene.traverse((object) => {
        if (object instanceof THREE.Mesh || object instanceof THREE.Points) {
          object.geometry.dispose();
          const materials = Array.isArray(object.material) ? object.material : [object.material];
          materials.forEach((material) => material.dispose());
        }
      });
      renderer.dispose();
      if (renderer.domElement.parentNode === mount) mount.removeChild(renderer.domElement);
    };
    // The scene is created once; profile and animation state are read from stateRef.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <div className="avatar-scene" ref={mountRef} />;
}
