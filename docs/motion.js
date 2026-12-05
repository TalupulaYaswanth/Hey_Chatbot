(() => {
  const THEME_KEY = "heychatbot_web_theme_v2";
  const htmlEl = document.documentElement;
  const themeBtn = document.getElementById("themeModeBtn");
  const themeLabel = document.getElementById("themeModeLabel");

  const applyThemeMode = (mode) => {
    const clean = mode === "dark" ? "dark" : "light";
    htmlEl.setAttribute("data-theme", clean);
    if (themeLabel) {
      themeLabel.textContent = clean === "dark" ? "Daylight Mode" : "Dark IDE";
    }
    try {
      localStorage.setItem(THEME_KEY, clean);
    } catch (_) {}
  };

  let savedTheme = "light";
  try {
    savedTheme = localStorage.getItem(THEME_KEY) || "light";
  } catch (_) {}
  applyThemeMode(savedTheme);

  themeBtn?.addEventListener("click", () => {
    const next = htmlEl.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyThemeMode(next);
  });

  // Zero-Gravity Antigravity Particle Physics Canvas
  const canvas = document.getElementById("gravityCanvas");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (canvas && !reducedMotion) {
    const ctx = canvas.getContext("2d");
    const pointer = { x: -9999, y: -9999, vx: 0, vy: 0, active: false };
    let width = 0;
    let height = 0;
    let dpr = 1;
    let particles = [];

    const PALETTE_LIGHT = ["#3279F9", "#1A73E8", "#10B981", "#6366F1", "#38BDF8", "#FF5A52"];
    const PALETTE_DARK = ["#60A5FA", "#34D399", "#38BDF8", "#A78BFA", "#F472B6", "#FBBF24"];

    const makeParticles = () => {
      const count = Math.min(135, Math.max(55, Math.floor((width * height) / 14500)));
      particles = Array.from({ length: count }, (_, idx) => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.45,
        vy: -0.18 - Math.random() * 0.35,
        len: 4 + Math.random() * 9,
        thick: 1.6 + Math.random() * 1.8,
        angle: Math.random() * Math.PI * 2,
        spin: (Math.random() - 0.5) * 0.015,
        colorIdx: idx % PALETTE_LIGHT.length,
        alpha: 0.28 + Math.random() * 0.42
      }));
    };

    const resize = () => {
      const rect = canvas.parentElement?.getBoundingClientRect() || { width: window.innerWidth, height: 760 };
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(320, rect.width);
      height = Math.max(460, rect.height);
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      makeParticles();
    };

    window.addEventListener("resize", resize);
    resize();

    const heroSection = canvas.parentElement;
    heroSection?.addEventListener("pointermove", (e) => {
      const r = canvas.getBoundingClientRect();
      const nx = e.clientX - r.left;
      const ny = e.clientY - r.top;
      pointer.vx = (nx - pointer.x) * 0.25;
      pointer.vy = (ny - pointer.y) * 0.25;
      pointer.x = nx;
      pointer.y = ny;
      pointer.active = true;
    });
    heroSection?.addEventListener("pointerleave", () => {
      pointer.active = false;
    });

    const tick = () => {
      ctx.clearRect(0, 0, width, height);
      const isDark = htmlEl.getAttribute("data-theme") === "dark";
      const colors = isDark ? PALETTE_DARK : PALETTE_LIGHT;

      for (const p of particles) {
        if (pointer.active) {
          const dx = p.x - pointer.x;
          const dy = p.y - pointer.y;
          const dist = Math.hypot(dx, dy);
          const radius = 170;
          if (dist > 1 && dist < radius) {
            const force = (1 - dist / radius) * 1.45;
            // Radial push + gentle tangential orbit like Antigravity hero field
            p.vx += (dx / dist) * force * 0.52 - (dy / dist) * force * 0.28;
            p.vy += (dy / dist) * force * 0.52 + (dx / dist) * force * 0.28;
          }
        }

        // Gentle upward antigravity drift + damping
        p.vx *= 0.965;
        p.vy = p.vy * 0.965 - 0.012;
        if (p.vy < -1.8) p.vy = -1.8;

        p.x += p.vx;
        p.y += p.vy;
        p.angle += p.spin + p.vx * 0.025;

        if (p.y < -20) {
          p.y = height + 16;
          p.x = Math.random() * width;
          p.vy = -0.25 - Math.random() * 0.3;
        }
        if (p.x < -24) p.x = width + 20;
        if (p.x > width + 24) p.x = -20;

        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(p.angle);
        ctx.globalAlpha = isDark ? p.alpha * 0.9 : p.alpha * 0.72;
        ctx.strokeStyle = colors[p.colorIdx];
        ctx.lineWidth = p.thick;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(-p.len * 0.5, 0);
        ctx.lineTo(p.len * 0.5, 0);
        ctx.stroke();
        ctx.restore();
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  // Interactive IDE Showcase Mode Switcher
  const STAGE_DATA = {
    mission: {
      badge: "Agent Mission Control • Local First",
      headline: "Continuous voice & screen orchestration with strict guardrails",
      cmd: '$ hey-chatbot listen --wake "Hey Chatbot" --storage local-sqlite',
      lines: [
        "[wake-engine] Listening offline for \"Hey Chatbot\"...",
        "[local-vault] Loaded 14 encrypted notes + 3 active triggers",
        "[screen-orb] Corner circular orb active (privacy auto-pause ready)",
        "[gemini-live] Network verified -> streaming concise speaker guidance"
      ],
      metricA: "0 KB Server Chat Logs",
      metricB: "1024x576 RAM Frames",
      metricC: "PBKDF2 + Google OAuth"
    },
    orb: {
      badge: "Circular Floating Orb • Screen Vision",
      headline: "Drag to any corner. Ask aloud and hear spoken steps through speakers",
      cmd: '$ orb-service attach --corner bottom-right --voice-out speakers',
      lines: [
        "[orb-ui] Docked circular emblem on screen corner (x=92%, y=84%)",
        "[user-voice] \"Hey Chatbot, guide me on this submission page\"",
        "[vision-ram] Captured active viewport -> redacted sensitive fields",
        "[tts-speaker] Speaking step 1 of 3... (or offline warning if disconnected)"
      ],
      metricA: "1-Tap Corner Drag",
      metricB: "Offline Voice Guard",
      metricC: "Sensitive Auto-Pause"
    },
    triggers: {
      badge: "Dual Trigger Popup • Link or Installed App",
      headline: "Every new trigger gives 2 native paths: HTTPS Link or Installed App",
      cmd: '$ trigger-wizard --choose "[1] HTTPS Link | [2] Installed App"',
      lines: [
        "[popup] Option 1: Continue with trusted HTTPS link (Meet / Zoom / Docs)",
        "[popup] Option 2: Pick an installed Windows (.exe) or Android package",
        "[scheduler] Bound \"open coding\" -> VS Code + optional T-5m alarm",
        "[audit] All links validated against IP/userinfo/scheme allowlist"
      ],
      metricA: "2-Option Popup",
      metricB: "OS Package Scanner",
      metricC: "Exact Sleep Alarms"
    }
  };

  const stageBtns = document.querySelectorAll("[data-stage]");
  const stageBadge = document.getElementById("stageBadge");
  const stageTitle = document.getElementById("stageHeadline");
  const stageCmd = document.getElementById("stageCmd");
  const stageTerminal = document.getElementById("stageTerminal");
  const stageMetricA = document.getElementById("stageMetricA");
  const stageMetricB = document.getElementById("stageMetricB");
  const stageMetricC = document.getElementById("stageMetricC");

  const setStage = (key) => {
    const data = STAGE_DATA[key] || STAGE_DATA.mission;
    stageBtns.forEach((b) => b.classList.toggle("active", b.dataset.stage === key));
    if (stageBadge) stageBadge.textContent = data.badge;
    if (stageTitle) stageTitle.textContent = data.headline;
    if (stageCmd) stageCmd.textContent = data.cmd;
    if (stageTerminal) {
      stageTerminal.innerHTML = data.lines
        .map((line) => `<div class="term-line">${line.replace(/</g, "&lt;")}</div>`)
        .join("");
    }
    if (stageMetricA) stageMetricA.textContent = data.metricA;
    if (stageMetricB) stageMetricB.textContent = data.metricB;
    if (stageMetricC) stageMetricC.textContent = data.metricC;
  };

  stageBtns.forEach((btn) => {
    btn.addEventListener("click", () => setStage(btn.dataset.stage || "mission"));
  });
  setStage("mission");

  // Scroll-triggered editorial reveal + card cursor spotlight
  const revealEls = document.querySelectorAll(".reveal-up");
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            io.unobserve(entry.target);
          }
        }
      },
      { threshold: 0.12 }
    );
    revealEls.forEach((el) => io.observe(el));
  } else {
    revealEls.forEach((el) => el.classList.add("is-visible"));
  }

  document.querySelectorAll(".bento-card, .surface-card").forEach((card) => {
    card.addEventListener("pointermove", (e) => {
      const r = card.getBoundingClientRect();
      card.style.setProperty("--mx", `${e.clientX - r.left}px`);
      card.style.setProperty("--my", `${e.clientY - r.top}px`);
    });
  });

  // Acoustic Ribbon Wave Canvas inside Vision Orb stage
  const waveCanvas = document.getElementById("waveCanvas");
  if (waveCanvas && !reducedMotion) {
    const wCtx = waveCanvas.getContext("2d");
    let wWidth = 420;
    let wHeight = 150;
    let phase = 0;

    const resizeWave = () => {
      const rect = waveCanvas.parentElement?.getBoundingClientRect();
      wWidth = Math.max(260, Math.floor(rect?.width || 420));
      wHeight = 150;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      waveCanvas.width = wWidth * dpr;
      waveCanvas.height = wHeight * dpr;
      wCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    window.addEventListener("resize", resizeWave);
    resizeWave();

    const drawWave = () => {
      wCtx.clearRect(0, 0, wWidth, wHeight);
      const waves = [
        { amp: 14, freq: 0.018, speed: 0.032, color: "rgba(50, 121, 249, 0.35)" },
        { amp: 10, freq: 0.025, speed: -0.024, color: "rgba(16, 185, 129, 0.32)" },
        { amp: 7, freq: 0.034, speed: 0.042, color: "rgba(99, 102, 241, 0.25)" }
      ];
      waves.forEach((w, idx) => {
        wCtx.beginPath();
        wCtx.strokeStyle = w.color;
        wCtx.lineWidth = 2;
        for (let x = 0; x <= wWidth; x += 6) {
          const y = wHeight * 0.5 + Math.sin(x * w.freq + phase * (w.speed * 35) + idx) * w.amp;
          if (x === 0) wCtx.moveTo(x, y);
          else wCtx.lineTo(x, y);
        }
        wCtx.stroke();
      });
      phase += 0.02;
      requestAnimationFrame(drawWave);
    };
    requestAnimationFrame(drawWave);
  }
})();
