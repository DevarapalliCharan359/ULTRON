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
  const tweens = new Set();
  const faceOpacity = {
    idle: 0.135, listening: 0.17, processing: 0.16, thinking: 0.18, researching: 0.19,
    responding: 0.235, speaking: 0.235, interrupted: 0.17,
    executing: 0.18, success: 0.18, error: 0.18
  };

  function syncFace() {
    const face = document.getElementById("ambient-face");
    if (!face) return;
    face.style.opacity = String((faceOpacity[state] || faceOpacity.idle) * avatarIntensity);
    const mouth = face.querySelector(".face-mouth-cavity");
    const mouthLine = face.querySelector(".face-mouth-lower");
    const jaw = face.querySelector(".face-jaw");
    const level = !reduced && state === "speaking" ? audio : 0;
    const opening = 0.45 + level * 15;
    const jawShift = (level * 3.8).toFixed(2);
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
    if (jaw) jaw.setAttribute("transform", "translate(0 " + jawShift + ")");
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
      const mouthOpen = 0.025 + value * 1.01;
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
  document.addEventListener("visibilitychange", function () {
    window.UltronAnim.setWindowActive(!document.hidden);
  });
})();
