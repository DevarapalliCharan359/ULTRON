import * as THREE from "./three.module.js";

(() => {
  "use strict";

  const STATES = new Set([
    "idle", "listening", "processing", "thinking", "researching", "responding", "speaking",
    "executing", "success", "error", "interrupted"
  ]);
  const EYE_TINT = {
    idle: "#a93540",
    listening: "#df5660",
    processing: "#b73b48",
    thinking: "#b8444e",
    researching: "#a83d48",
    responding: "#c34954",
    speaking: "#f05d68",
    executing: "#cf4c56",
    success: "#b8c5c3",
    error: "#f06a70",
    interrupted: "#d7aeb0"
  };

  function start() {
    if (window.ULTRON_DISABLE_3D) return;
    const canvas = document.getElementById("ultron-avatar-canvas");
    if (!canvas || !THREE || !THREE.WebGLRenderer) return;

    const preferences = window.__ultronAvatarPrefs || {};
    const initialQuality = preferences.visualQuality === "performance" ? "performance" : "balanced";
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas,
        alpha: true,
        antialias: initialQuality !== "performance",
        powerPreference: "low-power",
        stencil: false,
        depth: true
      });
    } catch (_) {
      return; // The existing vector face remains visible as a complete fallback.
    }

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(29, 1, 0.1, 30);
    camera.position.set(0, 0.02, 5.9);

    renderer.setClearColor(0x000000, 0);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, initialQuality === "performance" ? 1 : 1.25));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.1;

    // A small procedural studio environment gives the metal readable reflections
    // without loading an HDR asset or adding a network dependency.
    const environmentCanvas = document.createElement("canvas");
    environmentCanvas.width = 256;
    environmentCanvas.height = 128;
    const environmentContext = environmentCanvas.getContext("2d");
    const environmentGradient = environmentContext.createLinearGradient(0, 0, 0, environmentCanvas.height);
    environmentGradient.addColorStop(0, "#343a42");
    environmentGradient.addColorStop(0.18, "#101317");
    environmentGradient.addColorStop(0.36, "#858c94");
    environmentGradient.addColorStop(0.48, "#292e34");
    environmentGradient.addColorStop(0.62, "#a1a8af");
    environmentGradient.addColorStop(0.82, "#15191e");
    environmentGradient.addColorStop(1, "#444a51");
    environmentContext.fillStyle = environmentGradient;
    environmentContext.fillRect(0, 0, environmentCanvas.width, environmentCanvas.height);
    environmentContext.fillStyle = "rgba(233, 237, 241, .82)";
    environmentContext.fillRect(25, 0, 30, environmentCanvas.height);
    environmentContext.fillRect(183, 0, 19, environmentCanvas.height);
    environmentContext.fillStyle = "rgba(189, 45, 58, .48)";
    environmentContext.fillRect(112, 0, 7, environmentCanvas.height);
    const environment = new THREE.CanvasTexture(environmentCanvas);
    environment.mapping = THREE.EquirectangularReflectionMapping;
    environment.colorSpace = THREE.SRGBColorSpace;
    scene.environment = environment;
    scene.environmentIntensity = 0.7;

    scene.add(new THREE.HemisphereLight(0xc6cbd1, 0x15181d, 1.25));
    const keyLight = new THREE.DirectionalLight(0xf0f2f4, 2.0);
    keyLight.position.set(-2.4, 2.7, 4);
    scene.add(keyLight);
    const rimLight = new THREE.DirectionalLight(0x9ba3ac, 1.45);
    rimLight.position.set(2.4, 0.5, -1.8);
    scene.add(rimLight);
    const redRim = new THREE.PointLight(0x922934, 0.48, 6);
    redRim.position.set(0, -0.2, 2.1);
    scene.add(redRim);

    const head = new THREE.Group();
    head.position.y = 0.02;
    scene.add(head);

    const darkMetal = new THREE.MeshStandardMaterial({
      color: "#24292e", metalness: 0.72, roughness: 0.3, envMapIntensity: 0.78
    });
    const faceMetal = new THREE.MeshStandardMaterial({
      color: "#939aa1", metalness: 0.7, roughness: 0.26, envMapIntensity: 0.9
    });
    const bevelMetal = new THREE.MeshStandardMaterial({
      color: "#c3c8cd", metalness: 0.74, roughness: 0.2, envMapIntensity: 1.0
    });
    const insetMetal = new THREE.MeshStandardMaterial({
      color: "#41474e", metalness: 0.68, roughness: 0.35, envMapIntensity: 0.68
    });

    function addShape(points, material, z, depth = 0.1, bevel = 0.025, parent = head) {
      const shape = new THREE.Shape();
      shape.moveTo(points[0][0], points[0][1]);
      for (let i = 1; i < points.length; i += 1) shape.lineTo(points[i][0], points[i][1]);
      shape.closePath();
      const geometry = new THREE.ExtrudeGeometry(shape, {
        depth,
        bevelEnabled: true,
        bevelSegments: 2,
        steps: 1,
        bevelSize: bevel,
        bevelThickness: bevel,
        curveSegments: 3
      });
      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.z = z;
      parent.add(mesh);
      return mesh;
    }

    const cranium = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 18), darkMetal);
    cranium.scale.set(0.72, 1.12, 0.48);
    cranium.position.set(0, 0.02, -0.09);
    head.add(cranium);

    addShape([
      [-0.48, 0.96], [-0.26, 1.12], [0.26, 1.12], [0.48, 0.96],
      [0.63, 0.65], [0.65, 0.14], [0.54, -0.49], [0.38, -0.91],
      [0, -1.12], [-0.38, -0.91], [-0.54, -0.49], [-0.65, 0.14], [-0.63, 0.65]
    ], faceMetal, 0.32, 0.16, 0.035);

    // Layered cheek plates and a narrow brow give the face a distinct machined silhouette.
    addShape([[-0.60, 0.33], [-0.44, 0.48], [-0.48, -0.25], [-0.34, -0.57], [-0.55, -0.43]], insetMetal, 0.51, 0.075, 0.016);
    addShape([[0.60, 0.33], [0.44, 0.48], [0.48, -0.25], [0.34, -0.57], [0.55, -0.43]], insetMetal, 0.51, 0.075, 0.016);
    addShape([[-0.58, 0.65], [-0.14, 0.57], [-0.02, 0.49], [-0.08, 0.39], [-0.48, 0.45]], darkMetal, 0.62, 0.09, 0.012);
    addShape([[0.58, 0.65], [0.14, 0.57], [0.02, 0.49], [0.08, 0.39], [0.48, 0.45]], darkMetal, 0.62, 0.09, 0.012);

    const eyeMaterial = new THREE.MeshStandardMaterial({
      color: "#7f202b", emissive: "#b83241", emissiveIntensity: 1.15,
      metalness: 0.12, roughness: 0.34
    });
    const pupils = [];
    const glints = [];
    const pupilMaterial = new THREE.MeshBasicMaterial({ color: "#ed5360" });
    const glintMaterial = new THREE.MeshBasicMaterial({ color: "#ffe4e5" });
    for (const sign of [-1, 1]) {
      const eye = addShape(
        sign < 0
          ? [[-0.46, 0.32], [-0.06, 0.27], [-0.14, 0.17], [-0.44, 0.20]]
          : [[0.46, 0.32], [0.06, 0.27], [0.14, 0.17], [0.44, 0.20]],
        eyeMaterial,
        0.72,
        0.025,
        0.006
      );
      const pupil = new THREE.Mesh(new THREE.BoxGeometry(0.17, 0.022, 0.012), pupilMaterial);
      pupil.position.set(sign * 0.27, 0.235, 0.77);
      head.add(pupil);
      pupils.push({ mesh: pupil, sign });

      const glint = new THREE.Mesh(new THREE.BoxGeometry(0.045, 0.008, 0.008), glintMaterial);
      glint.position.set(sign * 0.27 - 0.035, 0.253, 0.815);
      head.add(glint);
      glints.push({ mesh: glint, sign });
    }

    addShape([[-0.12, 0.26], [0, 0.36], [0.12, 0.26], [0.08, -0.10], [0.19, -0.20], [0, -0.26], [-0.19, -0.20], [-0.08, -0.10]], insetMetal, 0.67, 0.12, 0.018);
    addShape([[-0.13, -0.16], [-0.08, -0.29], [0, -0.36], [0.08, -0.29], [0.13, -0.16], [0, -0.20]], bevelMetal, 0.76, 0.04, 0.008);

    const mouth = new THREE.Mesh(
      new THREE.SphereGeometry(1, 18, 10),
      new THREE.MeshBasicMaterial({ color: "#100b11" })
    );
    mouth.scale.set(0.245, 0.025, 0.055);
    mouth.position.set(0, -0.52, 0.735);
    head.add(mouth);

    const jawPivot = new THREE.Group();
    jawPivot.position.set(0, -0.64, 0);
    head.add(jawPivot);
    const jaw = addShape([
      [-0.39, -0.01], [-0.30, -0.17], [-0.12, -0.32], [0, -0.38],
      [0.12, -0.32], [0.30, -0.17], [0.39, -0.01], [0.20, -0.10],
      [0, -0.15], [-0.20, -0.10]
    ], faceMetal, 0.59, 0.10, 0.02, jawPivot);
    const jawAccent = addShape([[-0.23, -0.19], [0, -0.25], [0.23, -0.19], [0.16, -0.27], [-0.16, -0.27]], insetMetal, 0.71, 0.025, 0.005, jawPivot);

    // Small temple vents and a restrained central crown seam complete the original armor design.
    for (const sign of [-1, 1]) {
      for (let i = 0; i < 3; i += 1) {
        const vent = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.018, 0.022), bevelMetal);
        vent.position.set(sign * (0.48 + i * 0.025), -0.15 - i * 0.052, 0.64);
        vent.rotation.z = sign * -0.28;
        head.add(vent);
      }
    }
    const crownSeam = new THREE.Mesh(new THREE.BoxGeometry(0.018, 0.20, 0.018), bevelMetal);
    crownSeam.position.set(0, 0.92, 0.61);
    head.add(crownSeam);

    const state = {
      name: document.body.dataset.state || "idle",
      audio: 0,
      mouth: 0,
      active: !document.hidden,
      visible: preferences.avatarVisible !== false,
      voiceVisualization: preferences.voiceVisualization !== false,
      pointerAttention: preferences.pointerAttention !== false,
      intensity: preferences.motionIntensity === "subtle" ? 0.55 : preferences.motionIntensity === "expressive" ? 1.3 : 1,
      quality: initialQuality,
      gazeX: 0,
      gazeY: 0,
      targetGazeX: 0,
      targetGazeY: 0,
      stateLookX: 0,
      stateLookY: 0,
      targetEyeTint: new THREE.Color(EYE_TINT[document.body.dataset.state || "idle"] || EYE_TINT.idle),
      currentEyeTint: new THREE.Color(EYE_TINT[document.body.dataset.state || "idle"] || EYE_TINT.idle),
      reduced: document.body.classList.contains("reduced-motion") || Boolean(
        window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ),
      lastFrame: 0,
      frame: 0,
      ready: true
    };

    function applyState() {
      state.targetEyeTint.set(EYE_TINT[state.name] || EYE_TINT.idle);
      state.stateLookX = state.name === "thinking" ? 0.18 : state.name === "researching" ? -0.13 : 0;
      state.stateLookY = state.name === "thinking" || state.name === "researching" ? -0.12 : 0;
      state.targetGazeX = state.stateLookX;
      state.targetGazeY = state.stateLookY;
      if (state.name === "interrupted") {
        state.audio = 0;
        state.mouth = 0;
        mouth.scale.y = 0.025;
        jawPivot.rotation.x = 0;
      }
    }

    function resize() {
      if (!state.ready) return;
      try {
        const rect = canvas.getBoundingClientRect();
        const width = Math.max(1, Math.round(rect.width));
        const height = Math.max(1, Math.round(rect.height));
        renderer.setSize(width, height, false);
        camera.aspect = width / height;
        camera.updateProjectionMatrix();
        schedule();
      } catch (_) {
        dispose();
        document.body.classList.remove("webgl-avatar-ready");
      }
    }

    function animate(now) {
      state.frame = 0;
      if (!state.active || !state.visible || !state.ready) return;
      const fpsLimit = state.quality === "performance" ? 20 : (state.reduced ? 15 : 30);
      if (now - state.lastFrame < 1000 / fpsLimit) {
        schedule();
        return;
      }
      state.lastFrame = now;
      const seconds = now * 0.001;
      const audioOpen = state.voiceVisualization && state.name === "speaking" ? Math.min(1, state.audio * 1.2) : 0;
      state.mouth += (audioOpen - state.mouth) * (state.reduced ? 0.42 : 0.28);
      mouth.scale.y = 0.025 + state.mouth * 0.20;
      jawPivot.position.y = -0.64 - state.mouth * 0.035;
      jawPivot.rotation.x = -state.mouth * 0.16;

      const eyePulse = state.name === "listening" && state.voiceVisualization ? state.audio * 0.65 : 0;
      eyeMaterial.emissive.set(state.currentEyeTint.lerp(state.targetEyeTint, 0.12));
      eyeMaterial.color.copy(state.currentEyeTint).multiplyScalar(0.58);
      eyeMaterial.emissiveIntensity = (state.name === "listening" ? 1.05 : 1.45) + eyePulse;

      if (state.pointerAttention && !state.reduced) {
      state.gazeX += (state.targetGazeX - state.gazeX) * 0.08;
        state.gazeY += (state.targetGazeY - state.gazeY) * 0.08;
      } else {
        state.gazeX *= 0.9;
        state.gazeY *= 0.9;
      }
      for (const pupil of pupils) {
        pupil.mesh.position.x = pupil.sign * 0.27 + state.gazeX * 0.025 * state.intensity;
        pupil.mesh.position.y = 0.235 - state.gazeY * 0.018 * state.intensity;
      }
      for (const glint of glints) {
        glint.mesh.position.x = glint.sign * 0.27 - 0.035 + state.gazeX * 0.025 * state.intensity;
        glint.mesh.position.y = 0.253 - state.gazeY * 0.018 * state.intensity;
      }

      if (state.reduced) {
        head.rotation.set(0, 0, 0);
      } else {
        const idle = state.name === "idle" ? 1 : 0;
        const listening = state.name === "listening" ? 1 : 0;
        const thinking = state.name === "thinking" || state.name === "researching" ? 1 : 0;
        const talking = state.name === "speaking" ? 1 : 0;
        const intensity = state.intensity;
        head.rotation.y = Math.sin(seconds * 0.38) * (0.012 * idle + 0.016 * listening + 0.019 * thinking + 0.008 * talking) * intensity + state.gazeX * 0.024;
        head.rotation.x = Math.sin(seconds * 0.52) * (0.005 * idle + 0.008 * listening) * intensity + state.gazeY * 0.012;
        head.position.y = 0.02 + Math.sin(seconds * 0.62) * (0.008 * idle) * intensity;
        head.rotation.z = Math.sin(seconds * 0.23) * (0.004 * idle + 0.006 * thinking) * intensity;
      }

      try {
        renderer.render(scene, camera);
        schedule();
      } catch (_) {
        dispose();
        document.body.classList.remove("webgl-avatar-ready");
      }
    }

    function schedule() {
      if (state.active && state.visible && state.ready && !state.frame) state.frame = window.requestAnimationFrame(animate);
    }

    function setState(value) {
      const next = String(value || "idle").toLowerCase();
      state.name = STATES.has(next) ? next : "idle";
      applyState();
      schedule();
    }

    function setAudioLevel(value) {
      state.audio = state.voiceVisualization ? Math.max(0, Math.min(1, Number(value) || 0)) : 0;
      schedule();
    }

    function setWindowActive(value) {
      state.active = Boolean(value) && !document.hidden;
      if (!state.active && state.frame) {
        window.cancelAnimationFrame(state.frame);
        state.frame = 0;
      } else {
        schedule();
      }
    }

    function setReducedMotion(value) {
      state.reduced = Boolean(value);
      schedule();
    }

    function setVisible(value) {
      state.visible = Boolean(value);
      if (!state.visible && state.frame) {
        window.cancelAnimationFrame(state.frame);
        state.frame = 0;
      } else if (state.visible) {
        resize();
        schedule();
      }
    }

    function setVoiceVisualization(value) {
      state.voiceVisualization = Boolean(value);
      if (!state.voiceVisualization) state.audio = 0;
      schedule();
    }

    function setMotionIntensity(value) {
      state.intensity = value === "subtle" ? 0.55 : value === "expressive" ? 1.3 : 1;
      schedule();
    }

    function setVisualQuality(value) {
      state.quality = value === "performance" ? "performance" : "balanced";
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, state.quality === "performance" ? 1 : 1.25));
      resize();
      schedule();
    }

    function setPointerAttention(value) {
      state.pointerAttention = Boolean(value);
      if (!state.pointerAttention) {
        state.targetGazeX = state.stateLookX;
        state.targetGazeY = state.stateLookY;
      }
    }

    function onPointerMove(event) {
      if (!state.pointerAttention || !state.active || !state.visible || !canvas.isConnected) return;
      const rect = canvas.getBoundingClientRect();
      state.targetGazeX = state.stateLookX + Math.max(-0.8, Math.min(0.8, (event.clientX - (rect.left + rect.width / 2)) / Math.max(1, rect.width / 2)));
      state.targetGazeY = state.stateLookY + Math.max(-0.8, Math.min(0.8, (event.clientY - (rect.top + rect.height / 2)) / Math.max(1, rect.height / 2)));
    }

    function onVisibility() { setWindowActive(!document.hidden); }
    function onContextLost(event) {
      event.preventDefault();
      dispose();
      document.body.classList.remove("webgl-avatar-ready");
    }
    function dispose() {
      if (!state.ready) return;
      state.ready = false;
      if (state.frame) window.cancelAnimationFrame(state.frame);
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pagehide", dispose);
      document.removeEventListener("visibilitychange", onVisibility);
      canvas.removeEventListener("webglcontextlost", onContextLost);
      scene.traverse((object) => {
        if (object.geometry) object.geometry.dispose();
        if (object.material) {
          const materials = Array.isArray(object.material) ? object.material : [object.material];
          materials.forEach((material) => material.dispose());
        }
      });
      environment.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
    }

    window.addEventListener("resize", resize, { passive: true });
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("pagehide", dispose, { once: true });
    document.addEventListener("visibilitychange", onVisibility);
    canvas.addEventListener("webglcontextlost", onContextLost, { passive: false });
    resize();
    applyState();
    document.body.classList.add("webgl-avatar-ready");
    window.UltronAvatar3D = {
      setState,
      setAudioLevel,
      setWindowActive,
      setReducedMotion,
      setVisible,
      setVoiceVisualization,
      setMotionIntensity,
      setVisualQuality,
      setPointerAttention,
      getSnapshot: () => ({ state: state.name, audioLevel: state.audio, mouthOpen: state.mouth, active: state.active }),
      dispose
    };
    setVisible(state.visible);
    schedule();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }
})();
