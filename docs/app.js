(() => {
  const RELEASE_BASE = "https://github.com/TalupulaYaswanth/Hey_Chatbot/releases/download/latest";
  const DEFAULT_RENDER_URL = "https://hey-chatbot-backend.onrender.com";
  const STORAGE_KEY = "heychatbot_web_discussions_v1";
  const TOKEN_KEY = "heychatbot_web_token_v1";
  const PROFILE_KEY = "heychatbot_web_profile_v1";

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
      note: "Open the downloaded .apk on your phone, allow install from browser, then grant Permissions (Microphone, Exact Alarms & Overlay) in Setup."
    }
  };

  const backendInput = document.getElementById("backendUrlInput");
  const backendOut = document.getElementById("backendOutput");
  const dbSyncPill = document.getElementById("dbSyncPill");
  const previewDbChip = document.getElementById("previewDbChip");

  const resolveApiBase = () => {
    const typed = (backendInput?.value || "").trim().replace(/\/+$/, "");
    if (typed) return typed;
    if (
      window.location.hostname.endsWith("onrender.com") ||
      window.location.hostname === "localhost" ||
      window.location.hostname === "127.0.0.1"
    ) {
      return window.location.origin;
    }
    return DEFAULT_RENDER_URL;
  };

  if (backendInput && !backendInput.value) {
    backendInput.value = resolveApiBase();
  }

  let sessionToken = sessionStorage.getItem(TOKEN_KEY) || "";
  let currentProfile = null;
  try {
    currentProfile = JSON.parse(sessionStorage.getItem(PROFILE_KEY) || "null");
  } catch (_) {
    currentProfile = null;
  }

  const ensureSessionToken = async () => {
    if (sessionToken) return sessionToken;
    const res = await fetch(`${resolveApiBase()}/auth/device-session`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ deviceLabel: "webportal" })
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    sessionToken = data.sessionToken || "";
    if (sessionToken) sessionStorage.setItem(TOKEN_KEY, sessionToken);
    return sessionToken;
  };

  // Theme swatches
  const swatches = document.querySelectorAll(".swatch");
  const applyAccent = (hex) => {
    document.documentElement.style.setProperty("--accent", hex);
    swatches.forEach((s) => s.classList.toggle("active", (s.dataset.color || "").toUpperCase() === hex.toUpperCase()));
    const codeEl = document.getElementById("previewColorCode");
    if (codeEl) codeEl.textContent = hex.toUpperCase();
  };

  swatches.forEach((btn) => {
    btn.addEventListener("click", () => {
      applyAccent(btn.dataset.color || "#10B981");
      renderChartsFromLocal();
    });
  });

  // Floating Sound Orb interactive preview
  const orbBtn = document.getElementById("demoOrbBtn");
  const orbStatus = document.getElementById("orbStatus");
  const orbResult = document.getElementById("orbResult");
  let orbStep = 0;
  const orbSamples = [
    {
      status: "Captured active screen frame in memory -> Render AI analyzed",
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

  // Download modal & handoff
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

  // Discussions + Live Charts (Backend SQLite first, localStorage fallback)
  const defaultDiscussions = [
    { discussionId: "d1", title: "DP on Trees Practice", category: "CODING_MENTOR", messages: [{ text: "Subtree DP recurrence reviewed." }], dayOffset: 0 },
    { discussionId: "d2", title: "Internship OA Shortlist", category: "INTERNSHIP_URGENT", messages: [{ text: "Meet link verified for 6 PM." }], dayOffset: 1 },
    { discussionId: "d3", title: "System Design Sync", category: "MEETING_INVITE", messages: [{ text: "Prepared questions for team." }], dayOffset: 2 }
  ];
  let cachedItems = [];

  const loadLocalDiscussions = () => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) return JSON.parse(saved);
    } catch (_) {}
    return [...defaultDiscussions];
  };

  const saveLocalDiscussions = (items) => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(items));
    } catch (_) {}
  };

  const renderAnalyticsAndList = (items, analytics = null) => {
    cachedItems = items;
    const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#10B981";
    const totalMessages = analytics
      ? analytics.totalMessages
      : items.reduce((sum, item) => sum + ((item.messages && item.messages.length) || 1), 0);

    const byCat = analytics?.byCategory || {
      CODING_MENTOR: 0,
      MEETING_INVITE: 0,
      INTERNSHIP_URGENT: 0,
      ACADEMIC: 0,
      GENERAL: 0
    };
    let days = [0, 0, 0, 0, 0, 0, 0];
    if (analytics?.last7Days) {
      days = Object.values(analytics.last7Days);
    } else {
      items.forEach((it) => {
        byCat[it.category] = (byCat[it.category] || 0) + 1;
        const idx = 6 - Math.min(6, Math.max(0, it.dayOffset || 0));
        days[idx] += 1;
      });
    }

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
      .map((it) => {
        const id = it.discussionId || it.id;
        const note = (it.messages && it.messages[0] && it.messages[0].text) || it.notes || "Saved in SQLite DB";
        return `<div class="disc-item">
          <div><strong>${escapeHtml(it.title)}</strong><div class="muted">${escapeHtml(it.category)} • ${escapeHtml(note)}</div></div>
          <button class="btn btn-outline" data-del="${escapeHtml(id)}">Delete</button>
        </div>`;
      })
      .join("");
    listEl.querySelectorAll("[data-del]").forEach((btn) => {
      btn.addEventListener("click", () => deleteDiscussion(btn.dataset.del));
    });
  };

  const renderChartsFromLocal = () => {
    renderAnalyticsAndList(cachedItems.length ? cachedItems : loadLocalDiscussions());
  };

  const syncDiscussionsFromBackend = async () => {
    try {
      const tok = await ensureSessionToken();
      const res = await fetch(`${resolveApiBase()}/discussions`, {
        headers: { Authorization: `Bearer ${tok}` }
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (dbSyncPill) dbSyncPill.textContent = "Synced with Render SQLite DB";
      renderAnalyticsAndList(data.discussions || [], data.analytics || null);
    } catch (_) {
      if (dbSyncPill) dbSyncPill.textContent = "Local Cache Mode";
      renderAnalyticsAndList(loadLocalDiscussions());
    }
  };

  const deleteDiscussion = async (id) => {
    try {
      const tok = await ensureSessionToken();
      const res = await fetch(`${resolveApiBase()}/discussions/${encodeURIComponent(id)}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${tok}` }
      });
      if (res.ok) {
        await syncDiscussionsFromBackend();
        return;
      }
    } catch (_) {}
    const next = loadLocalDiscussions().filter((d) => (d.discussionId || d.id) !== id);
    saveLocalDiscussions(next);
    renderAnalyticsAndList(next);
  };

  document.getElementById("discussionForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const titleEl = document.getElementById("discTitle");
    const catEl = document.getElementById("discCategory");
    const notesEl = document.getElementById("discNotes");
    const title = titleEl.value.trim();
    if (!title) return;
    const category = catEl.value;
    const notes = notesEl.value.trim();

    try {
      const tok = await ensureSessionToken();
      const res = await fetch(`${resolveApiBase()}/discussions`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${tok}`
        },
        body: JSON.stringify({ title, category, notes })
      });
      if (res.ok) {
        titleEl.value = "";
        notesEl.value = "";
        await syncDiscussionsFromBackend();
        return;
      }
    } catch (_) {}

    const next = loadLocalDiscussions();
    next.unshift({
      discussionId: `d_${Date.now()}`,
      title,
      category,
      messages: notes ? [{ text: notes }] : [],
      dayOffset: 0
    });
    saveLocalDiscussions(next);
    titleEl.value = "";
    notesEl.value = "";
    renderAnalyticsAndList(next);
  });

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

  // Live Auth & Profile connected to Render SQLite DB
  const authStatusEl = document.getElementById("authSyncStatus");
  const saveProfileBtn = document.getElementById("authSaveProfileBtn");
  const logoutBtn = document.getElementById("authLogoutBtn");

  const renderProfileCard = () => {
    const p = currentProfile;
    if (!p) {
      document.getElementById("previewName").textContent = "Guest Session";
      document.getElementById("previewMeta").textContent = "Sign in or create an account to persist to SQLite DB";
      document.getElementById("previewAvatar").textContent = "H";
      saveProfileBtn?.classList.add("hidden");
      logoutBtn?.classList.add("hidden");
      return;
    }
    const name = p.displayName || p.userId || "User";
    document.getElementById("previewName").textContent = name;
    document.getElementById("previewMeta").textContent = `@${p.userId} • ${p.email}`;
    document.getElementById("previewAvatar").textContent = name[0].toUpperCase();
    if (p.accentColorHex) applyAccent(p.accentColorHex);
    saveProfileBtn?.classList.remove("hidden");
    logoutBtn?.classList.remove("hidden");
  };

  const handleAuthSubmit = async (endpoint) => {
    const userId = document.getElementById("authUserId").value.trim();
    const email = document.getElementById("authEmail").value.trim();
    const password = document.getElementById("authPassword").value;
    const displayName = document.getElementById("authDisplayName").value.trim() || userId;
    try {
      const payload = endpoint === "/auth/signup"
        ? { userId, email, password, displayName }
        : { identifier: userId || email, password };
      const res = await fetch(`${resolveApiBase()}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || data.detail || `HTTP ${res.status}`);
      sessionToken = data.sessionToken;
      currentProfile = data.profile;
      sessionStorage.setItem(TOKEN_KEY, sessionToken);
      sessionStorage.setItem(PROFILE_KEY, JSON.stringify(currentProfile));
      if (authStatusEl) authStatusEl.textContent = `Authenticated against Render SQLite DB (@${currentProfile.userId}).`;
      renderProfileCard();
      await syncDiscussionsFromBackend();
    } catch (err) {
      if (authStatusEl) authStatusEl.textContent = `Auth error: ${err.message}`;
    }
  };

  document.getElementById("authPreviewForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    handleAuthSubmit("/auth/signup");
  });
  document.getElementById("authLoginBtn")?.addEventListener("click", () => handleAuthSubmit("/auth/login"));
  document.getElementById("authGoogleBtn")?.addEventListener("click", async () => {
    const base = resolveApiBase();
    try {
      const cfgRes = await fetch(`${base}/auth/google/config`);
      const cfg = await cfgRes.json();
      if (!cfg.webFlowReady) {
        if (authStatusEl) {
          authStatusEl.textContent = cfg.missingReason || "Google OAuth web flow not configured on Render.";
        }
        return;
      }
      const cleanSelf = window.location.href.split("#")[0].split("?")[0];
      window.location.href = `${base}/auth/google/start?platform=web&redirect_uri=${encodeURIComponent(cleanSelf)}`;
    } catch (err) {
      if (authStatusEl) authStatusEl.textContent = `Google Auth error: ${err.message}`;
    }
  });
  saveProfileBtn?.addEventListener("click", async () => {
    const displayName = document.getElementById("authDisplayName").value.trim();
    const accentColorHex = (document.getElementById("previewColorCode")?.textContent || "#10B981").trim();
    try {
      const res = await fetch(`${resolveApiBase()}/auth/profile`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${sessionToken}`
        },
        body: JSON.stringify({ displayName, accentColorHex })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || data.detail || `HTTP ${res.status}`);
      currentProfile = data.profile;
      sessionStorage.setItem(PROFILE_KEY, JSON.stringify(currentProfile));
      if (authStatusEl) authStatusEl.textContent = "Profile saved in Render SQLite DB.";
      renderProfileCard();
    } catch (err) {
      if (authStatusEl) authStatusEl.textContent = `Update failed: ${err.message}`;
    }
  });
  logoutBtn?.addEventListener("click", () => {
    sessionToken = "";
    currentProfile = null;
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(PROFILE_KEY);
    if (authStatusEl) authStatusEl.textContent = "Signed out.";
    renderProfileCard();
    syncDiscussionsFromBackend();
  });

  // Backend Health & Database Checker
  const checkHealth = async () => {
    const base = resolveApiBase();
    if (backendOut) backendOut.textContent = `Checking ${base}/health ...`;
    try {
      const res = await fetch(`${base}/health`);
      const json = await res.json();
      if (backendOut) backendOut.textContent = JSON.stringify(json, null, 2);
      if (previewDbChip) {
        const db = json.database;
        previewDbChip.textContent = db?.connected
          ? `DB: ${db.engine} (${db.users} users, ${db.discussions} discussions)`
          : "DB: Ready";
      }
    } catch (err) {
      if (backendOut) {
        backendOut.textContent = `Could not reach ${base}/health (${err.message}).`;
      }
      if (previewDbChip) previewDbChip.textContent = "DB: Offline";
    }
  };
  document.getElementById("checkBackendBtn")?.addEventListener("click", checkHealth);

  const handleGoogleRedirectReturn = async () => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("googleCode");
    const err = params.get("googleError");
    if (!code && !err) return;
    const cleanUrl = `${window.location.pathname}${window.location.hash || "#tab-auth"}`;
    window.history.replaceState({}, document.title, cleanUrl);
    document.querySelector('[data-tab="tab-auth"]')?.click();
    if (err) {
      if (authStatusEl) authStatusEl.textContent = `Google Sign-In error: ${err}`;
      return;
    }
    try {
      const res = await fetch(`${resolveApiBase()}/auth/google/exchange`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || data.detail || `HTTP ${res.status}`);
      sessionToken = data.sessionToken;
      currentProfile = data.profile;
      sessionStorage.setItem(TOKEN_KEY, sessionToken);
      sessionStorage.setItem(PROFILE_KEY, JSON.stringify(currentProfile));
      if (authStatusEl) authStatusEl.textContent = `Signed in with Google (@${currentProfile.userId}).`;
      renderProfileCard();
      await syncDiscussionsFromBackend();
    } catch (exchangeErr) {
      if (authStatusEl) authStatusEl.textContent = `Google exchange failed: ${exchangeErr.message}`;
    }
  };

  renderProfileCard();
  checkHealth();
  syncDiscussionsFromBackend();
  handleGoogleRedirectReturn();
})();
