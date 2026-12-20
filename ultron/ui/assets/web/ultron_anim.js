/* ULTRON's small, state-aware motion layer. All motion is decorative and optional. */
(function () {
  "use strict";

  const states = new Set(["idle", "listening", "processing", "thinking", "responding", "speaking", "interrupted", "executing", "success", "error"]);
  let reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let active = true;

  function gsapReady() { return !reducedMotion && active && window.gsap; }

  window.UltronAnim = {
    init: function () {
      document.body.classList.toggle("reduced-motion", reducedMotion);
      const hero = document.getElementById("welcome-hero");
      if (hero && gsapReady()) window.gsap.fromTo(hero, { opacity: 0, y: 10 }, { opacity: 1, y: 0, duration: 0.42, ease: "power2.out" });
    },
    setState: function (state) {
      const clean = states.has(state) ? state : "idle";
      document.body.dataset.state = clean;
      return clean;
    },
    setAudioLevel: function (level) {
      document.body.style.setProperty("--audio-level", String(Math.max(0, Math.min(1, Number(level) || 0))));
    },
    setReducedMotion: function (enabled) {
      reducedMotion = !!enabled;
      document.body.classList.toggle("reduced-motion", reducedMotion);
    },
    setWindowActive: function (enabled) { active = !!enabled; },
    animateMessageIn: function (row) {
      if (!row || !gsapReady()) return;
      window.gsap.fromTo(row, { opacity: 0, y: 8 }, { opacity: 1, y: 0, duration: 0.24, ease: "power2.out" });
    },
    animateStartup: function () {
      const hero = document.getElementById("welcome-hero");
      if (hero && gsapReady()) window.gsap.fromTo(hero, { opacity: 0, y: 6 }, { opacity: 1, y: 0, duration: 0.3, ease: "power2.out" });
    },
  };
})();
