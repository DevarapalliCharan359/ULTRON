/* State and motion for the local chat surface. No animation loop runs in JavaScript. */
(function () {
  "use strict";

  const labels = {
    idle: "Ready", listening: "Listening", processing: "Processing", thinking: "Thinking", researching: "Researching",
    responding: "Responding", speaking: "Speaking", interrupted: "Interrupted", executing: "Working",
    success: "Complete", error: "Needs attention"
  };
  const media = window.matchMedia("(prefers-reduced-motion: reduce)");
  let requestedReduced = false;
  let reduced = media.matches;
  let active = true;
  let state = "idle";
  let audio = 0;
  let voiceVisualization = true;
  let avatarIntensity = 1;
  let pointerAttention = true;
  let pointerX = 0;
  let pointerY = 0;
  const tweens = new Set();
  function syncFace() {
    const face = document.getElementById("ambient-face");
    if (!face) return;
    face.style.opacity = "1";
    const mouth = face.querySelector(".face-mouth-cavity");
    const mouthLine = face.querySelector(".face-mouth-lower");
    const jaw = face.querySelector(".face-jaw");
    const level = state === "speaking" && voiceVisualization ? audio : 0;
    const opening = 0.3 + level * 9;
    const jawShift = (level * 3.5 * avatarIntensity).toFixed(2);
    const jawRotation = (level * 6 * avatarIntensity).toFixed(2);
    if (mouth) {
      mouth.setAttribute(
        "d",
        "M146 266 Q180 260 214 266 C209 " + (266 + opening).toFixed(2) +
          " 151 " + (266 + opening).toFixed(2) + " 146 266Z"
      );
      mouth.style.opacity = level > 0.025 ? "0.88" : "0.12";
    }
    if (mouthLine) {
      const lowerY = 266 + opening * 0.62;
      mouthLine.setAttribute("d", "M157 " + lowerY.toFixed(2) + " Q180 " +
        (266 + opening * 0.92).toFixed(2) + " 203 " + lowerY.toFixed(2));
    }
    if (jaw) jaw.setAttribute("transform", "translate(0 " + jawShift + ") rotate(" + jawRotation + " 180 285)");
    const stageLabel = document.querySelector(".avatar-state-label");
    if (stageLabel) stageLabel.textContent = "Core · " + labels[state];
    const stateLook = state === "thinking" ? [0.15, -0.22] : state === "researching" ? [-0.14, -0.1] : [0, 0];
    const gazeX = (((pointerAttention && !reduced) ? pointerX : 0) + stateLook[0]) * avatarIntensity;
    const gazeY = (((pointerAttention && !reduced) ? pointerY : 0) + stateLook[1]) * avatarIntensity;
    const leftEye = face.querySelector(".face-eye-core-left");
    const rightEye = face.querySelector(".face-eye-core-right");
    if (leftEye) leftEye.setAttribute("transform", "translate(" + (gazeX * 3.2).toFixed(2) + " " + (gazeY * 2).toFixed(2) + ")");
    if (rightEye) rightEye.setAttribute("transform", "translate(" + (gazeX * 3.2).toFixed(2) + " " + (gazeY * 2).toFixed(2) + ")");
  }

  function onPointerMove(event) {
    if (!pointerAttention || !active || document.hidden) return;
    const stage = document.getElementById("ultron-avatar-stage");
    if (!stage) return;
    const rect = stage.getBoundingClientRect();
    pointerX = Math.max(-0.8, Math.min(0.8, (event.clientX - (rect.left + rect.width / 2)) / Math.max(1, rect.width)));
    pointerY = Math.max(-0.8, Math.min(0.8, (event.clientY - (rect.top + rect.height / 2)) / Math.max(1, rect.height)));
    syncFace();
  }

  function canAnimate() {
    return !reduced && active && !document.hidden && !!window.gsap;
  }

  function stopMotion() {
    for (const tween of tweens) {
      tween.progress(1);
      tween.kill();
    }
    tweens.clear();
  }

  function updateMotionPreference() {
    reduced = requestedReduced || media.matches;
    document.body.classList.toggle("reduced-motion", reduced);
    if (reduced) stopMotion();
    syncFace();
  }

  function track(tween) {
    if (!tween) return;
    tweens.add(tween);
    tween.eventCallback("onComplete", function () { tweens.delete(tween); });
  }

  function startup() {
    const hero = document.getElementById("welcome-hero");
    if (!hero || !canAnimate()) return;
    const intro = hero.querySelector(".hero-intro");
    const cards = hero.querySelectorAll(".hero-card");
    if (intro) {
      track(window.gsap.fromTo(intro, { opacity: 0, y: 9 }, {
        opacity: 1, y: 0, duration: 0.32, ease: "power2.out", clearProps: "opacity,transform"
      }));
    }
    if (cards.length) {
      track(window.gsap.fromTo(cards, { opacity: 0, y: 7 }, {
        opacity: 1, y: 0, duration: 0.26, stagger: 0.025, delay: 0.06,
        ease: "power2.out", clearProps: "opacity,transform"
      }));
    }
  }

  window.UltronAnim = {
    init: function () {
      document.body.classList.toggle("animation-engine-ready", !!window.gsap);
      updateMotionPreference();
      startup();
    },
    setState: function (requested) {
      const clean = Object.prototype.hasOwnProperty.call(labels, requested) ? requested : "idle";
      if (clean !== state) {
        state = clean;
        document.body.dataset.state = state;
        if (state !== "listening" && state !== "speaking") this.setAudioLevel(0);
        const caption = document.querySelector(".identity-caption");
        if (caption) caption.textContent = labels[state];
        syncFace();
      }
      syncFace();
      return clean;
    },
    setAudioLevel: function (level) {
      const rawValue = Math.max(0, Math.min(1, Number(level) || 0));
      const value = voiceVisualization ? rawValue : 0;
      if (Math.abs(value - audio) < 0.002 && value !== 0) {
        syncFace();
        return;
      }
      audio = value;
      const style = document.body.style;
      style.setProperty("--audio-level", String(value));
      style.setProperty("--audio-scale", String(1 + value * 0.13));
      const mouthOpen = 0.025 + value * 1.2;
      const jawShift = (value * 3.8).toFixed(2) + "px";
      style.setProperty("--mouth-open", String(mouthOpen));
      style.setProperty("--jaw-shift", jawShift);
      syncFace();
    },
    setVoiceVisualization: function (enabled) {
      voiceVisualization = !!enabled;
      if (!voiceVisualization) this.setAudioLevel(0);
    },
    setMotionIntensity: function (value) {
      avatarIntensity = value === "subtle" ? 0.55 : value === "expressive" ? 1.3 : 1;
      syncFace();
    },
    setPointerAttention: function (enabled) {
      pointerAttention = !!enabled;
      if (!pointerAttention) { pointerX = 0; pointerY = 0; }
      syncFace();
    },
    setReducedMotion: function (enabled) {
      requestedReduced = !!enabled;
      updateMotionPreference();
    },
    setWindowActive: function (enabled) {
      active = !!enabled;
      document.body.classList.toggle("window-inactive", !active);
      if (!active) stopMotion();
    },
    animateMessageIn: function (row, isUser) {
      if (!row || !canAnimate()) return;
      const rect = row.getBoundingClientRect();
      if (rect.top > window.innerHeight + 100 || rect.bottom < -100) return;
      track(window.gsap.fromTo(row, { opacity: 0, y: 10, x: isUser ? 5 : -5 }, {
        opacity: 1, x: 0, y: 0, duration: 0.24, ease: "power2.out", clearProps: "opacity,transform"
      }));
    },
    animateStartup: startup
  };

  if (media.addEventListener) media.addEventListener("change", updateMotionPreference);
  window.addEventListener("pointermove", onPointerMove, { passive: true });
  window.addEventListener("pagehide", function () { window.removeEventListener("pointermove", onPointerMove); }, { once: true });
  document.addEventListener("visibilitychange", function () {
    window.UltronAnim.setWindowActive(!document.hidden);
  });
})();
