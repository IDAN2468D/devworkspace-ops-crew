(() => {
  const ACCESS_KEY_STORAGE = "devworkspace_voice_access_key";
  const LAUNCH_TOKEN_STORAGE = "devworkspace_voice_launch_token";
  const LAUNCH_TOKEN_EXP_STORAGE = "devworkspace_voice_launch_token_exp";
  const THIRTY_DAYS_MS = 30 * 24 * 60 * 60 * 1000;
  const params = new URLSearchParams(window.location.search);

  function loadStoredLaunchToken() {
    try {
      const tok = localStorage.getItem(LAUNCH_TOKEN_STORAGE) || "";
      const exp = Number(localStorage.getItem(LAUNCH_TOKEN_EXP_STORAGE) || "0");
      if (!tok || (exp && Date.now() > exp)) {
        localStorage.removeItem(LAUNCH_TOKEN_STORAGE);
        localStorage.removeItem(LAUNCH_TOKEN_EXP_STORAGE);
        return "";
      }
      return tok;
    } catch { return ""; }
  }

  let launchToken = params.get("launch_token") || loadStoredLaunchToken();
  if (params.get("launch_token")) {
    try {
      localStorage.setItem(LAUNCH_TOKEN_STORAGE, launchToken);
      localStorage.setItem(LAUNCH_TOKEN_EXP_STORAGE, String(Date.now() + THIRTY_DAYS_MS));
    } catch { /* private mode */ }
    window.history.replaceState({}, document.title, window.location.pathname);
  }

  const $ = (id) => document.getElementById(id);
  const els = {
    badge: $("statusBadge"), statusText: $("statusText"), stage: $("stageCard"),
    helper: $("helperText"), callBtn: $("callBtn"), callIcon: $("callBtnIcon"),
    callLabel: $("callBtnLabel"), muteBtn: $("muteBtn"), muteIcon: $("muteIcon"),
    muteLabel: $("muteLabel"), visionBtn: $("shareVisionBtn"), visionIcon: $("visionIcon"),
    visionLabel: $("visionLabel"), cameraBtn: $("shareCameraBtn"), cameraIcon: $("cameraIcon"),
    cameraLabel: $("cameraLabel"), visionPreview: $("visionPreview"),
    visionBadge: $("liveVisionBadge"), visionText: $("liveVisionText"), canvas: $("waveformCanvas"), feed: $("taskFeed"),
    count: $("taskCount"), keyToggle: $("keyToggleBtn"), keyPanel: $("keyPanel"),
    keyInput: $("accessKeyInput"), saveKey: $("saveKeyBtn"), audioBox: $("remoteAudioContainer"),
  };

  const MAX_VISION_BYTES = 512 * 1024, VISION_INTERVAL_MS = 100;
  let room = null, isMuted = false, wakeLock = null, audioCtx = null, micStream = null, rafId = null, tasks = 0;
  let visionStream = null, visionTrackPub = null, activeVisionMode = null;
  els.keyInput.value = localStorage.getItem(ACCESS_KEY_STORAGE) || "";

  function setStatus(state, label, helper) {
    els.badge.className = `status-badge status-${state}`;
    els.statusText.textContent = label;
    if (helper) els.helper.textContent = helper;
    const active = state === "connected";
    els.stage.classList.toggle("active-call", active);
    els.callBtn.classList.toggle("in-call", active);
    els.callIcon.textContent = active ? "📞" : "🎙️";
    els.callLabel.textContent = active ? "סיים שיחה" : "התחל שיחה";
    els.muteBtn.disabled = !active;
    if (els.visionBtn) els.visionBtn.disabled = !active;
    if (els.cameraBtn) els.cameraBtn.disabled = !active;
  }

  async function stopVisionShare() {
    if (room && visionTrackPub) {
      try { await room.localParticipant.unpublishTrack(visionTrackPub); } catch { /* ignore */ }
      visionTrackPub = null;
    }
    if (visionStream) { visionStream.getTracks().forEach((t) => t.stop()); visionStream = null; }
    activeVisionMode = null;
    if (els.visionPreview) { els.visionPreview.srcObject = null; els.visionPreview.classList.add("hidden"); }
    if (els.visionBtn) {
      els.visionBtn.classList.remove("sharing");
      els.visionBtn.setAttribute("aria-pressed", "false");
      els.visionIcon.textContent = "🖥️";
      els.visionLabel.textContent = "שתף מסך / מצלמה";
    }
    if (els.cameraBtn) {
      els.cameraBtn.classList.remove("sharing");
      els.cameraBtn.setAttribute("aria-pressed", "false");
      els.cameraIcon.textContent = "📷";
      els.cameraLabel.textContent = "מצלמה";
    }
    if (els.visionBadge) els.visionBadge.classList.add("hidden");
  }

  async function toggleVisionShare(requestedMode = "screen") {
    const mode = requestedMode === "camera" ? "camera" : "screen";
    if (visionStream && activeVisionMode === mode) { await stopVisionShare(); return; }
    if (visionStream) await stopVisionShare();
    if (!room) return;
    try {
      const md = navigator.mediaDevices;
      const targetFps = Math.max(1, Math.round(1000 / VISION_INTERVAL_MS));
      const useCamera = mode === "camera" || !md || !md.getDisplayMedia;
      visionStream = useCamera
        ? await md.getUserMedia({ video: { facingMode: "environment", width: { max: 1280 }, height: { max: 720 }, frameRate: { ideal: targetFps, max: 15 } }, audio: false })
        : await md.getDisplayMedia({ video: { frameRate: { ideal: targetFps, max: 5 }, width: { max: 1280 }, height: { max: 720 } }, audio: false });
      const videoTrack = visionStream.getVideoTracks()[0];
      if (!videoTrack) throw new Error("לא נמצא ערוץ וידאו.");
      videoTrack.addEventListener("ended", () => { stopVisionShare(); });
      const { Track } = window.LivekitClient || {};
      const trackSource = Track && Track.Source ? (useCamera ? Track.Source.Camera : Track.Source.ScreenShare) : undefined;
      if (room.localParticipant && typeof room.localParticipant.publishTrack === "function") {
        const pubOpts = {
          name: useCamera ? "voice_camera" : "voice_screen",
          simulcast: false,
          videoEncoding: { maxFramerate: targetFps, maxBitrate: targetFps > 2 ? 1200000 : Math.min(450000, MAX_VISION_BYTES) },
        };
        if (trackSource !== undefined) pubOpts.source = trackSource;
        visionTrackPub = await room.localParticipant.publishTrack(videoTrack, pubOpts).catch(() => videoTrack);
      }
      activeVisionMode = useCamera ? "camera" : "screen";
      if (els.visionPreview) {
        els.visionPreview.srcObject = visionStream;
        els.visionPreview.classList.remove("hidden");
        els.visionPreview.play().catch(() => {});
      }
      if (useCamera && els.cameraBtn) {
        els.cameraBtn.classList.add("sharing");
        els.cameraBtn.setAttribute("aria-pressed", "true");
        els.cameraIcon.textContent = "⏹️";
        els.cameraLabel.textContent = "עצור מצלמה";
      } else if (els.visionBtn) {
        els.visionBtn.classList.add("sharing");
        els.visionBtn.setAttribute("aria-pressed", "true");
        els.visionIcon.textContent = "⏹️";
        els.visionLabel.textContent = "עצור שיתוף מסך";
      }
      if (els.visionText) {
        els.visionText.textContent = useCamera ? `מצלמה חיה פעילה (≤${targetFps} fps • בזיכרון בלבד)` : `שיתוף מסך חי פעיל (≤${targetFps} fps • בזיכרון בלבד)`;
      }
      els.visionBadge.classList.remove("hidden");
    } catch {
      await stopVisionShare();
      els.helper.textContent = "שיתוף מסך/מצלמה בוטל או נדחה.";
    }
  }

  async function toggleWakeLock(enable) {
    if (enable && "wakeLock" in navigator) {
      try { wakeLock = await navigator.wakeLock.request("screen"); } catch { /* optional */ }
    } else if (!enable && wakeLock) {
      try { await wakeLock.release(); } catch { /* ignore */ }
      wakeLock = null;
    }
  }

  function startWaveform(stream) {
    stopWaveform();
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx || !stream) return;
    audioCtx = new AudioCtx();
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 128;
    audioCtx.createMediaStreamSource(stream).connect(analyser);
    const data = new Uint8Array(analyser.frequencyBinCount);
    const ctx = els.canvas.getContext("2d");
    const draw = () => {
      rafId = requestAnimationFrame(draw);
      analyser.getByteFrequencyData(data);
      const { width, height } = els.canvas;
      ctx.clearRect(0, 0, width, height);
      const barW = width / data.length;
      for (let i = 0; i < data.length; i += 1) {
        const h = (isMuted ? 0.06 : Math.max(0.06, data[i] / 255)) * (height - 18);
        ctx.fillStyle = isMuted ? "#64748b" : "#38bdf8";
        ctx.fillRect(i * barW + 2, (height - h) / 2, Math.max(3, barW - 4), h);
      }
    };
    draw();
  }

  function stopWaveform() {
    if (rafId) cancelAnimationFrame(rafId);
    rafId = null;
    if (audioCtx) { audioCtx.close().catch(() => {}); audioCtx = null; }
    if (micStream) { micStream.getTracks().forEach((t) => t.stop()); micStream = null; }
    els.canvas.getContext("2d").clearRect(0, 0, els.canvas.width, els.canvas.height);
  }

  function appendTask(item) {
    const empty = $("emptyFeedItem");
    if (empty) empty.remove();
    tasks += 1;
    els.count.textContent = String(tasks);
    const li = document.createElement("li");
    li.className = "task-item";
    li.innerHTML = `<div class="task-top"><span class="task-id"></span><span class="task-priority"></span></div>
      <div class="task-title"></div><div class="task-meta"></div>`;
    li.querySelector(".task-id").textContent = item.task_id || `TASK-${tasks}`;
    li.querySelector(".task-priority").textContent = item.priority || "medium";
    li.querySelector(".task-title").textContent = item.title || item.summary || "משימה חדשה";
    li.querySelector(".task-meta").textContent = `פרויקט: ${item.project || "general"}`;
    els.feed.prepend(li);
  }

  async function fetchLiveKitCredentials() {
    const savedKey = localStorage.getItem(ACCESS_KEY_STORAGE) || "";
    const headers = { "Content-Type": "application/json" };
    const body = {};
    if (launchToken) {
      body.launch_token = launchToken;
    } else if (savedKey) {
      headers["X-Voice-Access-Key"] = savedKey;
    } else {
      throw new Error("נדרש קישור מטלגרם (/call) או מפתח גישה שמור.");
    }
    const res = await fetch("/api/v1/voice/token", { method: "POST", headers, body: JSON.stringify(body) });
    if (!res.ok) {
      if (res.status === 401) {
        launchToken = "";
        try {
          localStorage.removeItem(LAUNCH_TOKEN_STORAGE);
          localStorage.removeItem(LAUNCH_TOKEN_EXP_STORAGE);
        } catch { /* ignore */ }
      }
      throw new Error(res.status === 401 ? "אין הרשאה או שהקישור פג תוקף — הפק /call חדש בטלגרם." : `שגיאת שרת (${res.status})`);
    }
    return res.json();
  }

  async function startCall() {
    if (!window.LivekitClient) return setStatus("error", "שגיאה", "ספריית LiveKit לא נטענה.");
    setStatus("connecting", "מתחבר...", "מאמת גישה ומתחבר לחדר הקולי...");
    try {
      const { token, livekit_url: livekitUrl } = await fetchLiveKitCredentials();
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const { Room, RoomEvent, Track } = window.LivekitClient;
      room = new Room({ adaptiveStream: true, dynacast: true });
      room.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === Track.Kind.Audio) {
          const audioEl = track.attach();
          audioEl.autoplay = true;
          audioEl.playsInline = true;
          audioEl.muted = false;
          els.audioBox.appendChild(audioEl);
          audioEl.play().catch(() => {});
        }
      });
      room.on(RoomEvent.DataReceived, (payload) => {
        try {
          const msg = JSON.parse(new TextDecoder().decode(payload));
          if (msg.task_id || msg.type === "task_created") appendTask(msg);
        } catch { /* ignore non-JSON data packets */ }
      });
      room.on(RoomEvent.Disconnected, () => cleanupCall("השיחה הסתיימה."));
      const url = livekitUrl.startsWith("/") ? `${window.location.origin.replace(/^http/, "ws")}${livekitUrl}` : livekitUrl;
      await room.connect(url, token);
      if (typeof room.startAudio === "function") await room.startAudio().catch(() => {});
      await room.localParticipant.setMicrophoneEnabled(true);
      isMuted = false;
      startWaveform(micStream);
      await toggleWakeLock(true);
      setStatus("connected", "מחובר", "דבר בחופשיות — הסוכן מקשיב ומאשר לפני יצירת משימה.");
    } catch (err) {
      const isMicBlocked = err && (err.name === "NotAllowedError" || err.name === "PermissionDeniedError");
      const msg = isMicBlocked
        ? "הגישה למיקרופון נחסמה (בטלגרם ווב לחץ 'פתח בדפדפן' או אשר הרשאת מיקרופון)."
        : (err && err.message) || "החיבור נכשל.";
      await cleanupCall(msg);
      setStatus("error", "שגיאה", msg);
    }
  }

  async function cleanupCall(helperMsg) {
    await stopVisionShare();
    if (room) { try { await room.disconnect(); } catch { /* ignore */ } room = null; }
    els.audioBox.innerHTML = "";
    stopWaveform();
    await toggleWakeLock(false);
    isMuted = false;
    els.muteBtn.classList.remove("muted");
    els.muteIcon.textContent = "🔊";
    els.muteLabel.textContent = "השתק מיקרופון";
    setStatus("idle", "מנותק", helperMsg || "לחץ כדי להתחיל שיחה קולית חופשית בעברית");
  }

  els.callBtn.addEventListener("click", () => (room ? cleanupCall() : startCall()));
  if (els.visionBtn) els.visionBtn.addEventListener("click", () => toggleVisionShare("screen"));
  if (els.cameraBtn) els.cameraBtn.addEventListener("click", () => toggleVisionShare("camera"));
  els.muteBtn.addEventListener("click", async () => {
    if (!room) return;
    isMuted = !isMuted;
    await room.localParticipant.setMicrophoneEnabled(!isMuted);
    els.muteBtn.classList.toggle("muted", isMuted);
    els.muteBtn.setAttribute("aria-pressed", String(isMuted));
    els.muteIcon.textContent = isMuted ? "🔇" : "🔊";
    els.muteLabel.textContent = isMuted ? "בטל השתקה" : "השתק מיקרופון";
  });
  els.keyToggle.addEventListener("click", () => els.keyPanel.classList.toggle("hidden"));
  els.saveKey.addEventListener("click", () => {
    localStorage.setItem(ACCESS_KEY_STORAGE, els.keyInput.value.trim());
    els.keyPanel.classList.add("hidden");
    els.helper.textContent = "מפתח הגישה נשמר מקומית.";
  });
})();
