(() => {
  const RELEASE_BASE = "https://github.com/TalupulaYaswanth/Hey_Chatbot/releases/latest/download";
  const STORAGE_KEY = "heychatbot_web_discussions_v1";

  const escapeHtml = (str) =>
    String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  const PACKAGES = {
    windows: {
      title: "Download HeyChatbot for Windows (EXE)",
      url: `${RELEASE_BASE}/HeyChatbot-Windows.exe`,
      desc: "Portable Windows 10/11 system tray app with offline wake-word engine, Screen Mentor, and local discussions.",
      note: "First launch opens Sign In / Sign Up, then sits cleanly in your Windows system tray. Press Ctrl+Shift+M anytime for Privacy Kill Switch."
    },
    android: {
      title: "Download HeyChatbot for Android (APK)",
      url: `${RELEASE_BASE}/HeyChatbot-Android.apk`,
      desc: "Android 8.0+ (API 26+) APK featuring lock-screen sleep alarms, floating Gemini Sound Orb, and encrypted vault.",
      note: "Open the downloaded .apk on your phone, allow install from browser, then grant Exact Alarms & Display Over Other Apps in the Permissions tab."
    }
  };

  // Theme swatches
  const swatches = document.querySelectorAll(".swatch");
  swatches.forEach((btn) => {
    btn.addEventListener("click", () => {
      const hex = btn.dataset.color || "#10B981";
      document.documentElement.style.setProperty("--accent", hex);
      swatches.forEach((s) => s.classList.remove("active"));
      btn.classList.add("active");
      const codeEl = document.getElementById("previewColorCode");
      if (codeEl) codeEl.textContent = hex.toUpperCase();
      renderCharts();
    });
  });

  // Floating Sound Orb interactive preview
  const orbBtn = document.getElementById("demoOrbBtn");
  const orbStatus = document.getElementById("orbStatus");
  const orbResult = document.getElementById("orbResult");
  let orbStep = 0;
  const orbSamples = [
    {
      status: "Captured active screen frame in memory -> Gemini Flash analyzed",
      html: "<strong>Extracted Trusted Links:</strong><br/>• <a href='https://meet.google.com' target='_blank' rel='noopener'>https://meet.google.com</a> (Verified)<br/>• Blocked 1 untrusted phishing URL automatically."
    },
    {
      status: "Privacy Auto-Pause Active (Sensitive window detected)",
      html: "<strong>Guardrail Triggered:</strong> Screen capture paused automatically because a password manager / banking window was detected."
    }
  ];
  const triggerOrb = () => {
    const sample = orbSamples[orbStep % orbSamples.length];
    orbStep += 1;
    orbStatus.textContent = sample.status;
    orbResult.innerHTML = sample.html;
    orbResult.classList.remove("hidden");
  };
  orbBtn?.addEventListener("click", triggerOrb);
  orbBtn?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      triggerOrb();
    }
  });

  // Download modal & animated handoff
  const modal = document.getElementById("downloadModal");
  const modalTitle = document.getElementById("modalTitle");
  const modalDesc = document.getElementById("modalDesc");
  const progressFill = document.getElementById("progressFill");
  const progressText = document.getElementById("modalProgressText");
  const directLink = document.getElementById("directDownloadLink");
  const installNote = document.getElementById("installNote");
  let progressTimer = null;

  document.querySelectorAll("[data-download]").forEach((el) => {
    el.addEventListener("click", () => {
      const pkg = PACKAGES[el.dataset.download];
      if (!pkg) return;
      modalTitle.textContent = pkg.title;
      modalDesc.textContent = pkg.desc;
      directLink.href = pkg.url;
      installNote.textContent = pkg.note;
      progressFill.style.width = "10%";
      progressText.textContent = "Preparing package stream...";
      modal.classList.remove("hidden");

      if (progressTimer) clearInterval(progressTimer);
      let pct = 10;
      progressTimer = setInterval(() => {
        pct = Math.min(100, pct + 18);
        progressFill.style.width = `${pct}%`;
        if (pct >= 100) {
          clearInterval(progressTimer);
          progressText.textContent = "Ready! Click Start Direct Download below if it does not begin automatically.";
          const anchor = document.createElement("a");
          anchor.href = pkg.url;
          anchor.rel = "noopener";
          anchor.target = "_blank";
          anchor.click();
        }
      }, 180);
    });
  });

  document.getElementById("closeModalBtn")?.addEventListener("click", () => {
    if (progressTimer) clearInterval(progressTimer);
    modal.classList.add("hidden");
  });
  modal?.addEventListener("click", (e) => {
    if (e.target === modal) {
      if (progressTimer) clearInterval(progressTimer);
      modal.classList.add("hidden");
    }
  });

  // Studio tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`)?.classList.add("active");
    });
  });

  // Local discussions + SVG charts
  const defaultDiscussions = [
    { id: "d1", title: "DP on Trees Practice", category: "CODING_MENTOR", notes: "Subtree DP recurrence reviewed.", messages: 3, dayOffset: 0 },
    { id: "d2", title: "Internship OA Shortlist", category: "INTERNSHIP_URGENT", notes: "Meet link verified for 6 PM.", messages: 2, dayOffset: 1 },
    { id: "d3", title: "System Design Sync", category: "MEETING_INVITE", notes: "Prepared questions for team.", messages: 2, dayOffset: 2 }
  ];

  const loadDiscussions = () => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) return JSON.parse(saved);
    } catch (_) {}
    return [...defaultDiscussions];
  };

  const saveDiscussions = (items) => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(items));
    } catch (_) {}
  };

  const renderCharts = () => {
    const items = loadDiscussions();
    const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#10B981";
    const totalMessages = items.reduce((sum, item) => sum + (item.messages || 1), 0);

    const byCat = {
      CODING_MENTOR: 0,
      MEETING_INVITE: 0,
      INTERNSHIP_URGENT: 0,
      ACADEMIC: 0,
      GENERAL: 0
    };
    const days = [0, 0, 0, 0, 0, 0, 0];
    items.forEach((it) => {
      byCat[it.category] = (byCat[it.category] || 0) + 1;
      const idx = 6 - Math.min(6, Math.max(0, it.dayOffset || 0));
      days[idx] += 1;
    });

    document.getElementById("kpiDiscussions").textContent = String(items.length);
    document.getElementById("kpiMessages").textContent = String(totalMessages);
    document.getElementById("kpiCategories").textContent = String(
      Object.values(byCat).filter((v) => v > 0).length
    );

    const maxDay = Math.max(1, ...days);
    const barsSvg = days
      .map((val, idx) => {
        const barH = Math.max(8, Math.round((val / maxDay) * 86));
        const x = 14 + idx * 44;
        const y = 96 - barH;
        const fill = val > 0 ? accent : "#263449";
        return `<rect x="${x}" y="${y}" width="24" height="${barH}" rx="6" fill="${fill}" />
                <text x="${x + 12}" y="114" text-anchor="middle" fill="#94A3B8" font-size="10">D-${6 - idx}</text>`;
      })
      .join("");
    document.getElementById("barChartBox").innerHTML =
      `<svg viewBox="0 0 320 120" width="100%" height="120">${barsSvg}</svg>`;

    const palette = [accent, "#38BDF8", "#A855F7", "#F59E0B", "#F43F5E"];
    const total = Object.values(byCat).reduce((a, b) => a + b, 0) || 1;
    let offset = 0;
    const radius = 38;
    const circ = 2 * Math.PI * radius;
    const entries = Object.entries(byCat);
    const arcs = entries
      .map(([, count], idx) => {
        const frac = count / total;
        const dash = frac * circ;
        const seg = `<circle cx="52" cy="52" r="${radius}" fill="transparent"
          stroke="${palette[idx % palette.length]}" stroke-width="14"
          stroke-dasharray="${dash} ${circ - dash}"
          stroke-dashoffset="${-offset}" transform="rotate(-90 52 52)" />`;
        offset += dash;
        return seg;
      })
      .join("");

    document.getElementById("donutChartBox").innerHTML =
      `<svg width="104" height="104" viewBox="0 0 104 104">
        <circle cx="52" cy="52" r="${radius}" fill="transparent" stroke="#1E293B" stroke-width="14" />
        ${arcs}
        <text x="52" y="57" text-anchor="middle" fill="#F8FAFC" font-weight="700" font-size="16">${items.length}</text>
      </svg>`;

    document.getElementById("donutLegend").innerHTML = entries
      .map(
        ([cat, count], idx) =>
          `<div class="legend-item"><span class="legend-dot" style="background:${palette[idx % palette.length]}"></span>${cat}: <strong>${count}</strong></div>`
      )
      .join("");

    const listEl = document.getElementById("discussionList");
    listEl.innerHTML = items
      .map(
        (it) => `<div class="disc-item">
          <div><strong>${escapeHtml(it.title)}</strong><div class="muted">${escapeHtml(it.category)} • ${escapeHtml(it.notes || "Saved locally")}</div></div>
          <button class="btn btn-outline" data-del="${escapeHtml(it.id)}">Delete</button>
        </div>`
      )
      .join("");
    listEl.querySelectorAll("[data-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = loadDiscussions().filter((d) => d.id !== btn.dataset.del);
        saveDiscussions(next);
        renderCharts();
      });
    });
  };

  document.getElementById("discussionForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const titleEl = document.getElementById("discTitle");
    const catEl = document.getElementById("discCategory");
    const notesEl = document.getElementById("discNotes");
    const title = titleEl.value.trim();
    if (!title) return;
    const next = loadDiscussions();
    next.unshift({
      id: `d_${Date.now()}`,
      title,
      category: catEl.value,
      notes: notesEl.value.trim(),
      messages: 1,
      dayOffset: 0
    });
    saveDiscussions(next);
    titleEl.value = "";
    notesEl.value = "";
    renderCharts();
  });

  renderCharts();

  // Sleep-Wake Alarm Simulator
  const alarmState = document.getElementById("alarmState");
  const alarmBanner = document.getElementById("alarmBanner");
  const dismissBtn = document.getElementById("dismissAlarmBtn");
  let alarmTimer = null;

  document.getElementById("triggerAlarmBtn")?.addEventListener("click", () => {
    if (alarmTimer) clearTimeout(alarmTimer);
    const url = (document.getElementById("alarmUrl").value || "").trim();
    const profile = document.getElementById("alarmProfile").value;
    alarmState.textContent = "Phone Asleep (Armed)...";
    alarmBanner.classList.add("hidden");
    alarmTimer = setTimeout(() => {
      const trusted = /^https:\/\/(meet\.google\.com|([a-z0-9-]+\.)?zoom\.us|([a-z0-9-]+\.)?teams\.microsoft\.com)(\/|$)/i.test(url);
      alarmState.textContent = "ALARM RINGING";
      dismissBtn.classList.remove("hidden");
      alarmBanner.classList.remove("hidden");
      alarmBanner.innerHTML = trusted
        ? `<strong>Wakeup Triggered (${escapeHtml(profile)})!</strong> Verified link ready: <a href="${escapeHtml(url)}" target="_blank" rel="noopener">${escapeHtml(url)}</a>`
        : `<strong>Wakeup Triggered (${escapeHtml(profile)})!</strong> Link blocked by trusted-domain guardrail (must be HTTPS Meet, Zoom, or Teams).`;
    }, 3000);
  });

  dismissBtn?.addEventListener("click", () => {
    alarmState.textContent = "Standby";
    alarmBanner.classList.add("hidden");
    dismissBtn.classList.add("hidden");
  });

  // Profile preview
  document.getElementById("authPreviewForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const uid = document.getElementById("authUserId").value.trim() || "user";
    const email = document.getElementById("authEmail").value.trim() || "user@example.com";
    const name = document.getElementById("authDisplayName").value.trim() || uid;
    document.getElementById("previewName").textContent = name;
    document.getElementById("previewMeta").textContent = `@${uid} • ${email}`;
    document.getElementById("previewAvatar").textContent = name[0].toUpperCase();
  });

  // Backend Health Checker
  const backendInput = document.getElementById("backendUrlInput");
  const backendOut = document.getElementById("backendOutput");
  if (window.location.hostname.endsWith("onrender.com")) {
    backendInput.value = window.location.origin;
  }

  const checkHealth = async () => {
    const base = (backendInput.value || window.location.origin).trim().replace(/\/+$/, "");
    backendOut.textContent = `Checking ${base}/health ...`;
    try {
      const res = await fetch(`${base}/health`);
      const json = await res.json();
      backendOut.textContent = JSON.stringify(json, null, 2);
    } catch (err) {
      backendOut.textContent = `Could not reach ${base}/health (${err.message}). If hosted on GitHub Pages, enter your live Render service URL above.`;
    }
  };
  document.getElementById("checkBackendBtn")?.addEventListener("click", checkHealth);
})();
