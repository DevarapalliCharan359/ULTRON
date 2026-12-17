/* ULTRON Modular Animation Engine: Three.js 3D Neural Lattice + GSAP + Motion + Rive State Machine */
(function () {
  "use strict";

  const STATE_COLORS = {
    idle:       { primary: 0x38bdf8, secondary: 0xef4444, speed: 0.25, pulseAmp: 0.04 },
    listening:  { primary: 0x22d3ee, secondary: 0x10b981, speed: 0.72, pulseAmp: 0.14 },
    thinking:   { primary: 0x60a5fa, secondary: 0x38bdf8, speed: 1.55, pulseAmp: 0.16 },
    responding: { primary: 0x38bdf8, secondary: 0x3b82f6, speed: 1.15, pulseAmp: 0.12 },
    speaking:   { primary: 0xa78bfa, secondary: 0x38bdf8, speed: 0.95, pulseAmp: 0.18 },
    executing:  { primary: 0xf59e0b, secondary: 0x38bdf8, speed: 1.35, pulseAmp: 0.11 },
    success:    { primary: 0x10b981, secondary: 0x34d399, speed: 0.85, pulseAmp: 0.20 },
    error:      { primary: 0xef4444, secondary: 0xf97316, speed: 1.10, pulseAmp: 0.17 },
  };

  const STATE_INDEX = {
    idle: 0,
    listening: 1,
    thinking: 2,
    responding: 3,
    speaking: 4,
    executing: 5,
    success: 6,
    error: 7,
  };

  let currentState = "idle";
  let audioLevel = 0.0;
  let windowActive = true;
  let reducedMotion = false;

  // ------------------------------------------------------------------
  // 1. Optional Rive State-Machine Core Adapter (drop-in ./ultron_core.riv)
  // ------------------------------------------------------------------
  const RiveAdapter = {
    instance: null,
    inputs: {},
    ready: false,
    init: function () {
      const canvas = document.getElementById("rive-hero-canvas");
      if (!canvas || !window.rive) return;
      try {
        if (window.rive.RuntimeLoader && window.rive.RuntimeLoader.setWasmUrl) {
          window.rive.RuntimeLoader.setWasmUrl("./rive.wasm");
        }
        // Only mount .riv if an optional ultron_core.riv asset has been provided
        fetch("./ultron_core.riv", { method: "HEAD" })
          .then(function (resp) {
            if (!resp.ok) return;
            RiveAdapter.instance = new window.rive.Rive({
              src: "./ultron_core.riv",
              canvas: canvas,
              autoplay: true,
              stateMachines: ["State Machine 1", "UltronCore"],
              onLoad: function () {
                RiveAdapter.instance.resizeDrawingSurfaceToCanvas();
                const sms = RiveAdapter.instance.stateMachineNames || [];
                const smName = sms[0];
                if (smName) {
                  const ins = RiveAdapter.instance.stateMachineInputs(smName) || [];
                  ins.forEach(function (inp) {
                    RiveAdapter.inputs[inp.name.toLowerCase()] = inp;
                  });
                }
                RiveAdapter.ready = true;
                canvas.style.display = "block";
                const svg = document.getElementById("hero-core-svg");
                if (svg) svg.style.display = "none";
                RiveAdapter.sync();
              },
            });
          })
          .catch(function () {});
      } catch (_) {}
    },
    sync: function () {
      if (!this.ready || !this.instance) return;
      try {
        const idx = STATE_INDEX[currentState] || 0;
        if (this.inputs.stateidx) this.inputs.stateidx.value = idx;
        if (this.inputs.state) this.inputs.state.value = idx;
        if (this.inputs.audiolevel) this.inputs.audiolevel.value = Math.round(audioLevel * 100);
        const trig = this.inputs[currentState];
        if (trig && typeof trig.fire === "function") trig.fire();
      } catch (_) {}
    },
  };

  // ------------------------------------------------------------------
  // 2. Three.js 3D Neural Particle Lattice & Wireframe Core Backdrop
  // ------------------------------------------------------------------
  const ThreeBackdrop = {
    renderer: null,
    scene: null,
    camera: null,
    points: null,
    wire: null,
    rafId: 0,
    lastFrame: 0,
    targetColor: null,
    targetSecondary: null,
    init: function () {
      const THREE = window.THREE;
      const canvas = document.getElementById("three-bg-canvas");
      if (!THREE || !canvas) return false;
      try {
        const renderer = new THREE.WebGLRenderer({
          canvas: canvas,
          alpha: true,
          antialias: true,
          powerPreference: "low-power",
        });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
        renderer.setSize(window.innerWidth, window.innerHeight, false);

        const scene = new THREE.Scene();
        const camera = new THREE.PerspectiveCamera(48, window.innerWidth / Math.max(1, window.innerHeight), 0.1, 100);
        camera.position.z = 8.2;

        // 3D Particle Cloud on Fibonacci sphere + ambient halo nodes
        const count = 130;
        const positions = new Float32Array(count * 3);
        const golden = Math.PI * (3 - Math.sqrt(5));
        for (let i = 0; i < count; i++) {
          const y = 1 - (i / (count - 1)) * 2;
          const rAtY = Math.sqrt(Math.max(0, 1 - y * y));
          const theta = golden * i;
          const rad = i < 100 ? 2.55 + (i % 5) * 0.14 : 4.2 + (i % 7) * 0.25;
          positions[i * 3] = Math.cos(theta) * rAtY * rad;
          positions[i * 3 + 1] = y * rad;
          positions[i * 3 + 2] = Math.sin(theta) * rAtY * rad;
        }
        const pGeo = new THREE.BufferGeometry();
        pGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
        const pMat = new THREE.PointsMaterial({
          color: STATE_COLORS.idle.primary,
          size: 0.085,
          transparent: true,
          opacity: 0.62,
        });
        const points = new THREE.Points(pGeo, pMat);
        scene.add(points);

        // Inner Holographic Synaptic Wireframe Polyhedron
        const icoGeo = new THREE.IcosahedronGeometry(2.05, 1);
        const wireGeo = new THREE.WireframeGeometry(icoGeo);
        icoGeo.dispose();
        const wireMat = new THREE.LineBasicMaterial({
          color: STATE_COLORS.idle.primary,
          transparent: true,
          opacity: 0.14,
        });
        const wire = new THREE.LineSegments(wireGeo, wireMat);
        scene.add(wire);

        this.renderer = renderer;
        this.scene = scene;
        this.camera = camera;
        this.points = points;
        this.wire = wire;
        this.targetColor = new THREE.Color(STATE_COLORS.idle.primary);
        this.targetSecondary = new THREE.Color(STATE_COLORS.idle.secondary);

        window.addEventListener("resize", function () {
          if (!ThreeBackdrop.renderer || !ThreeBackdrop.camera) return;
          const w = Math.max(1, window.innerWidth);
          const h = Math.max(1, window.innerHeight);
          ThreeBackdrop.camera.aspect = w / h;
          ThreeBackdrop.camera.updateProjectionMatrix();
          ThreeBackdrop.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
          ThreeBackdrop.renderer.setSize(w, h, false);
        });
        this.syncLoop();
        return true;
      } catch (_) {
        canvas.style.display = "none";
        return false;
      }
    },
    applyState: function (st) {
      const THREE = window.THREE;
      if (!THREE || !this.targetColor) return;
      const spec = STATE_COLORS[st] || STATE_COLORS.idle;
      this.targetColor.setHex(spec.primary);
      this.targetSecondary.setHex(spec.secondary);
    },
    syncLoop: function () {
      if (!this.renderer) return;
      const shouldRun = windowActive && !reducedMotion && !document.hidden;
      if (!shouldRun) {
        if (this.rafId) {
          cancelAnimationFrame(this.rafId);
          this.rafId = 0;
        }
        return;
      }
      if (!this.rafId) {
        const self = this;
        const tick = function (now) {
          self.rafId = requestAnimationFrame(tick);
          // Throttle IDLE (~24 FPS) for laptop GPU/battery efficiency; ~50 FPS active states
          const minStep = currentState === "idle" ? 40 : 18;
          if (now - self.lastFrame < minStep) return;
          const dt = Math.min(0.08, (now - (self.lastFrame || now)) / 1000);
          self.lastFrame = now;

          const spec = STATE_COLORS[currentState] || STATE_COLORS.idle;
          const spd = spec.speed;
          const t = now * 0.001;
          const pulse = 1 + (spec.pulseAmp + audioLevel * 0.14) * Math.sin(t * (spd * 2.4));

          self.points.rotation.y += dt * 0.22 * spd;
          self.points.rotation.x = Math.sin(t * 0.3) * 0.16;
          self.points.scale.setScalar(pulse);

          self.wire.rotation.y -= dt * 0.30 * spd;
          self.wire.rotation.z += dt * 0.12 * spd;
          self.wire.scale.setScalar(0.96 + (pulse - 1) * 0.65);

          self.points.material.color.lerp(self.targetColor, 0.08);
          self.wire.material.color.lerp(self.targetColor, 0.08);
          self.wire.material.opacity = currentState === "idle" ? 0.13 : 0.24;

          self.renderer.render(self.scene, self.camera);
        };
        this.rafId = requestAnimationFrame(tick);
      }
    },
  };

  // ------------------------------------------------------------------
  // 3. GSAP Orchestration + Motion Physics Springs
  // ------------------------------------------------------------------
  function gsapAnimateState(st) {
    if (!window.gsap || reducedMotion) return;
    const cores = document.querySelectorAll("#hero-core-svg, #lobby-core-svg");
    if (!cores.length) return;
    if (st === "success") {
      window.gsap.fromTo(
        cores,
        { scale: 0.94 },
        { scale: 1.10, duration: 0.32, yoyo: true, repeat: 1, ease: "power2.out" }
      );
    } else if (st === "error") {
      window.gsap.fromTo(
        cores,
        { x: -5 },
        { x: 0, duration: 0.35, ease: "elastic.out(1.2, 0.3)" }
      );
    } else if (st === "thinking" || st === "executing") {
      window.gsap.to(cores, { scale: 1.04, duration: 0.35, ease: "power2.out" });
    } else {
      window.gsap.to(cores, { scale: 1.0, x: 0, duration: 0.35, ease: "power2.out" });
    }
  }

  function animateMessageIn(el, isUser) {
    if (!el || reducedMotion) return;
    if (window.Motion && typeof window.Motion.animate === "function") {
      try {
        window.Motion.animate(
          el,
          { opacity: [0, 1], x: [isUser ? 14 : -14, 0], y: [8, 0], scale: [0.985, 1] },
          { duration: 0.28, ease: [0.22, 1, 0.36, 1] }
        );
        return;
      } catch (_) {}
    }
    if (window.gsap) {
      window.gsap.fromTo(
        el,
        { opacity: 0, x: isUser ? 14 : -14, y: 8 },
        { opacity: 1, x: 0, y: 0, duration: 0.26, ease: "power2.out" }
      );
    }
  }

  function animateHeroCards() {
    if (reducedMotion) return;
    const cards = document.querySelectorAll("#welcome-hero .hero-card");
    if (!cards.length) return;
    if (window.Motion && typeof window.Motion.animate === "function" && typeof window.Motion.stagger === "function") {
      try {
        window.Motion.animate(
          cards,
          { opacity: [0, 1], y: [12, 0] },
          { duration: 0.30, delay: window.Motion.stagger(0.055), ease: [0.22, 1, 0.36, 1] }
        );
        return;
      } catch (_) {}
    }
    if (window.gsap) {
      window.gsap.fromTo(cards, { opacity: 0, y: 10 }, { opacity: 1, y: 0, duration: 0.28, stagger: 0.05 });
    }
  }

  function syncPauseState() {
    const paused = !windowActive || reducedMotion || document.hidden;
    if (window.gsap && window.gsap.globalTimeline) {
      if (paused) window.gsap.globalTimeline.pause();
      else window.gsap.globalTimeline.resume();
    }
    ThreeBackdrop.syncLoop();
  }

  // Expose public animation API to chat_canvas.py
  window.UltronAnim = {
    init: function () {
      RiveAdapter.init();
      if (window.THREE) {
        ThreeBackdrop.init();
      } else {
        window.addEventListener("ultron-three-ready", function () {
          ThreeBackdrop.init();
        });
      }
      animateHeroCards();
    },
    setState: function (st) {
      const next = STATE_INDEX.hasOwnProperty(st) ? st : "idle";
      currentState = next;
      ThreeBackdrop.applyState(next);
      RiveAdapter.sync();
      gsapAnimateState(next);
    },
    setAudioLevel: function (lvl) {
      audioLevel = Math.max(0, Math.min(1, Number(lvl) || 0));
      RiveAdapter.sync();
    },
    setWindowActive: function (active) {
      windowActive = !!active;
      syncPauseState();
    },
    setReducedMotion: function (enabled) {
      reducedMotion = !!enabled;
      syncPauseState();
    },
    animateMessageIn: animateMessageIn,
    animateHeroCards: animateHeroCards,
  };
})();
