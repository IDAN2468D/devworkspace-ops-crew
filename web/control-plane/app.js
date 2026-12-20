(() => {
  const DEMO_URL = "/api/v1/ag-ui/surfaces/demo";
  const STREAM_URL = "/api/v1/ag-ui/stream";
  const UNSAFE_HTML_RE = /<\s*\/?\s*[a-zA-Z][^>]*>|javascript\s*:|on[a-z]+\s*=/i;

  const OFFLINE_SURFACES = [
    {
      surface_id: "surf-hitl-v2-offline",
      kind: "hitl_v2_approval",
      title: "HITL v2 Approval Gate",
      subtitle: "Offline Demo • Production rollout requires approval",
      risk_level: "HIGH",
      components: [
        { id: "h-action", type: "metric", label: "Target Action", value: "kubectl rollout restart deploy/api-gateway" },
        { id: "h-risk", type: "badge", label: "Risk Score", value: "0.86 / HIGH", status: "warn" },
        { id: "h-approve", type: "action_button", label: "Approve", action_id: "hitl.approve", status: "ok" },
        { id: "h-edit", type: "action_button", label: "Edit Params", action_id: "hitl.edit", status: "info" },
        { id: "h-reject", type: "action_button", label: "Reject", action_id: "hitl.reject", status: "danger" },
      ],
    },
    {
      surface_id: "surf-apev-dag-offline",
      kind: "apev_dag_status",
      title: "APEV Pipeline DAG",
      subtitle: "Architect -> Planner -> Executor -> Verifier",
      risk_level: "LOW",
      components: [
        { id: "n-arch", type: "dag_node", label: "Architect", value: "120ms", status: "completed" },
        { id: "n-plan", type: "dag_node", label: "Planner", value: "185ms", status: "completed" },
        { id: "n-exec", type: "dag_node", label: "Executor", value: "410ms", status: "running" },
        { id: "n-verf", type: "dag_node", label: "Verifier", value: "pending", status: "queued" },
      ],
    },
    {
      surface_id: "surf-kg-blast-offline",
      kind: "kg_blast_radius",
      title: "Bi-Temporal KG Blast Radius",
      subtitle: "2-hop impact graph for api-gateway",
      risk_level: "HIGH",
      components: [
        { id: "e-1", type: "graph_edge", label: "api-gateway -> ops-agent-service", value: "hop=1 | weight=0.92", status: "critical" },
        { id: "e-2", type: "graph_edge", label: "api-gateway -> hitl-service", value: "hop=1 | weight=0.88", status: "warn" },
        { id: "e-3", type: "graph_edge", label: "ops-agent-service -> mcp-server-service", value: "hop=2 | weight=0.71", status: "info" },
      ],
    },
    {
      surface_id: "surf-audit-replay-offline",
      kind: "audit_replay_diff",
      title: "Audit Replay Comparison",
      subtitle: "Deterministic replay vs production trace #run-9042",
      risk_level: "MEDIUM",
      components: [
        { id: "d-1", type: "diff_row", label: "Policy Verdict", value: "ALLOW -> REQUIRE_HITL", status: "warn" },
        { id: "d-2", type: "diff_row", label: "Tool Call Sequence", value: "3/3 matched", status: "ok" },
        { id: "d-3", type: "diff_row", label: "Token Cost Delta", value: "-14.2% ($0.0041)", status: "ok" },
      ],
    },
  ];

  const state = { surfaces: [], offline: false, events: [] };
  const el = {
    badge: document.getElementById("connectionBadge"),
    badgeLabel: document.getElementById("connectionLabel"),
    dirToggleBtn: document.getElementById("dirToggleBtn"),
    refreshBtn: document.getElementById("refreshBtn"),
    streamForm: document.getElementById("streamForm"),
    promptInput: document.getElementById("promptInput"),
    riskSelect: document.getElementById("riskSelect"),
    surfaceSelect: document.getElementById("surfaceSelect"),
    runMeta: document.getElementById("runMeta"),
    eventCount: document.getElementById("eventCount"),
    eventTimeline: document.getElementById("eventTimeline"),
    surfaceGrid: document.getElementById("surfaceGrid"),
    toast: document.getElementById("toast"),
  };

  function safeText(input) {
    const text = String(input ?? "");
    return UNSAFE_HTML_RE.test(text) ? "[blocked unsafe content]" : text;
  }

  function showToast(message) {
    el.toast.textContent = safeText(message);
    el.toast.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.toast.classList.add("hidden"), 3200);
  }

  function setStatus(mode, label) {
    el.badge.className = `status-pill status-${mode}`;
    el.badgeLabel.textContent = label;
  }

  function appendEvent(evt) {
    if (state.events.length === 0) el.eventTimeline.textContent = "";
    state.events.push(evt);
    el.eventCount.textContent = String(state.events.length);

    const li = document.createElement("li");
    li.className = `event-item${evt.type === "HITL_INTERRUPT" ? " is-interrupt" : ""}`;

    const tag = document.createElement("span");
    tag.className = "event-type";
    tag.textContent = safeText(evt.type);

    const detail = document.createElement("span");
    detail.className = "event-detail";
    detail.textContent = safeText(
      evt.reason || evt.delta || evt.tool_name || evt.status || (evt.surface ? `surface=${evt.surface.surface_id}` : JSON.stringify(evt.state || {}))
    );

    li.append(tag, detail);
    el.eventTimeline.appendChild(li);
    el.eventTimeline.scrollTop = el.eventTimeline.scrollHeight;
  }

  function handleHitlAction(surface, actionId, cardEl) {
    if (actionId === "hitl.edit") {
      if (cardEl.querySelector(".edit-box")) return;
      const box = document.createElement("div");
      box.className = "edit-box";
      const input = document.createElement("input");
      input.type = "text";
      input.value = surface.components[0]?.value || "";
      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "action-btn status-info";
      saveBtn.textContent = "שמור פרמטרים";
      saveBtn.addEventListener("click", () => {
        if (surface.components[0]) surface.components[0].value = safeText(input.value);
        renderSurfaces();
        showToast(`עודכנו פרמטרים עבור ${surface.surface_id}`);
      });
      box.append(input, saveBtn);
      cardEl.appendChild(box);
      return;
    }
    const verdict = actionId === "hitl.approve" ? "אושר (APPROVED)" : "נדחה (REJECTED)";
    surface.subtitle = `HITL v2 Verdict: ${verdict}`;
    surface.risk_level = actionId === "hitl.approve" ? "LOW" : "CRITICAL";
    renderSurfaces();
    showToast(`${surface.title}: ${verdict}`);
  }

  function renderSurfaces() {
    el.surfaceGrid.textContent = "";
    for (const surface of state.surfaces) {
      const card = document.createElement("article");
      card.className = `surface-card risk-${safeText(surface.risk_level)}`;

      const head = document.createElement("div");
      head.className = "surface-head";
      const titleBox = document.createElement("div");
      const h3 = document.createElement("h3");
      h3.textContent = safeText(surface.title);
      const sub = document.createElement("p");
      sub.className = "subtitle";
      sub.textContent = safeText(surface.subtitle);
      titleBox.append(h3, sub);

      const riskTag = document.createElement("span");
      riskTag.className = `risk-tag risk-${safeText(surface.risk_level)}`;
      riskTag.textContent = safeText(surface.risk_level);
      head.append(titleBox, riskTag);

      const list = document.createElement("div");
      list.className = "component-list";
      const actionRow = document.createElement("div");
      actionRow.className = "action-row";

      for (const comp of surface.components || []) {
        if (comp.type === "action_button") {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = `action-btn status-${safeText(comp.status || "info")}`;
          btn.textContent = safeText(comp.label);
          btn.addEventListener("click", () => handleHitlAction(surface, comp.action_id, card));
          actionRow.appendChild(btn);
          continue;
        }
        const row = document.createElement("div");
        row.className = "comp-row";
        const lbl = document.createElement("span");
        lbl.className = "comp-label";
        lbl.textContent = safeText(comp.label);
        const val = document.createElement("span");
        val.className = `comp-value status-${safeText(comp.status || "muted")}`;
        val.textContent = safeText(comp.value || comp.status || "");
        row.append(lbl, val);
        list.appendChild(row);
      }

      card.append(head, list);
      if (actionRow.childElementCount > 0) card.appendChild(actionRow);
      el.surfaceGrid.appendChild(card);
    }
  }

  function upsertSurface(updated) {
    const idx = state.surfaces.findIndex((s) => s.kind === updated.kind);
    if (idx >= 0) state.surfaces[idx] = updated;
    else state.surfaces.unshift(updated);
    renderSurfaces();
  }

  async function loadDemoSurfaces() {
    try {
      const resp = await fetch(DEMO_URL, { headers: { Accept: "application/json" } });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const payload = await resp.json();
      state.surfaces = payload.surfaces || [];
      state.offline = false;
      setStatus("live", "מחובר ל-AG-UI • Live");
    } catch {
      state.surfaces = structuredClone(OFFLINE_SURFACES);
      state.offline = true;
      setStatus("offline", "מצב הדגמה לא מקוון • Offline Demo");
    }
    renderSurfaces();
  }

  async function replayOfflineStream(reqBody) {
    const runId = `offline-${Date.now().toString(36)}`;
    el.runMeta.textContent = `${runId} (offline)`;
    const base = structuredClone(
      OFFLINE_SURFACES.find((s) => s.kind === reqBody.surface_kind) || OFFLINE_SURFACES[0]
    );
    base.risk_level = reqBody.risk_level;
    const frames = [
      { type: "RUN_STARTED", run_id: runId, status: `risk=${reqBody.risk_level}` },
      { type: "STATE_SNAPSHOT", state: { phase: "planning", active_surface: base.kind } },
      { type: "TOOL_CALL_START", tool_name: "ops_control_plane_evaluate" },
      { type: "A2UI_SURFACE_UPDATE", surface: base },
    ];
    if (reqBody.risk_level === "HIGH" || reqBody.risk_level === "CRITICAL") {
      frames.push({ type: "HITL_INTERRUPT", reason: "High-risk operation paused at HITL v2 gate." });
    }
    frames.push(
      { type: "TEXT_MESSAGE_CONTENT", delta: `[Offline Demo] Processed ${base.kind}.` },
      { type: "RUN_FINISHED", status: reqBody.risk_level === "HIGH" || reqBody.risk_level === "CRITICAL" ? "paused_for_hitl" : "completed" }
    );
    for (const frame of frames) {
      appendEvent(frame);
      if (frame.type === "A2UI_SURFACE_UPDATE" && frame.surface) upsertSurface(frame.surface);
      await new Promise((r) => setTimeout(r, 120));
    }
  }

  async function runStream(evt) {
    evt.preventDefault();
    state.events = [];
    el.eventTimeline.textContent = "";
    el.eventCount.textContent = "0";
    setStatus("streaming", "מזרים אירועי AG-UI...");

    const body = {
      prompt: el.promptInput.value.trim(),
      risk_level: el.riskSelect.value,
      surface_kind: el.surfaceSelect.value,
    };

    try {
      const resp = await fetch(STREAM_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify(body),
      });
      if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() || "";
        for (const chunk of chunks) {
          const dataLine = chunk.split("\n").find((line) => line.startsWith("data:"));
          if (!dataLine) continue;
          const parsed = JSON.parse(dataLine.slice(5).trim());
          if (parsed.run_id) el.runMeta.textContent = parsed.run_id;
          appendEvent(parsed);
          if (parsed.type === "A2UI_SURFACE_UPDATE" && parsed.surface) upsertSurface(parsed.surface);
        }
      }
      setStatus("live", "מחובר ל-AG-UI • Live");
    } catch {
      await replayOfflineStream(body);
      setStatus("offline", "מצב הדגמה לא מקוון • Offline Demo");
    }
  }

  el.dirToggleBtn.addEventListener("click", () => {
    const html = document.documentElement;
    html.dir = html.dir === "rtl" ? "ltr" : "rtl";
    html.lang = html.dir === "rtl" ? "he" : "en";
  });
  el.refreshBtn.addEventListener("click", loadDemoSurfaces);
  el.streamForm.addEventListener("submit", runStream);
  loadDemoSurfaces();

  const FORK_URL = "/api/v1/ag-ui/fork";
  const OFFLINE_CHECKPOINTS = [
    { step_index: 0, event_type: "ops.run.started", agent_name: "OpsSupervisor", model: "gemini-2.5-pro", status: "started", output: "" },
    { step_index: 1, event_type: "hitl.action.requested", agent_name: "OpsSupervisor", model: "gemini-2.5-pro", status: "pending", output: "Proposed rollout restart on api-gateway" },
    { step_index: 2, event_type: "agent_run", agent_name: "OpsSupervisor", model: "gemini-2.5-pro", status: "completed", output: "Production action requested via HITL v2 gate." },
  ];
  const ttState = { checkpoints: [], selectedStep: 0 };
  const ttEl = {
    form: document.getElementById("forkForm"),
    traceInput: document.getElementById("ttTraceInput"),
    modelSelect: document.getElementById("ttModelSelect"),
    dryRunCheck: document.getElementById("ttDryRunCheck"),
    loadBtn: document.getElementById("ttLoadBtn"),
    cpBar: document.getElementById("ttCheckpointBar"),
    patchInput: document.getElementById("ttPatchInput"),
    deltaCount: document.getElementById("ttDeltaCount"),
    deltaList: document.getElementById("ttDeltaList"),
    scoreBadge: document.getElementById("ttScoreBadge"),
    diffPre: document.getElementById("ttDiffPre"),
    meta: document.getElementById("ttStatusMeta"),
  };

  function renderCheckpoints() {
    if (!ttEl.cpBar) return;
    ttEl.cpBar.textContent = "";
    for (const cp of ttState.checkpoints) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `cp-pill${cp.step_index === ttState.selectedStep ? " is-active" : ""}`;
      btn.textContent = safeText(`#${cp.step_index} • ${cp.event_type} (${cp.status})`);
      btn.addEventListener("click", () => { ttState.selectedStep = cp.step_index; renderCheckpoints(); });
      ttEl.cpBar.appendChild(btn);
    }
  }

  function renderForkResult(patchItems, diff) {
    ttEl.deltaList.textContent = "";
    const list = Array.isArray(patchItems) ? patchItems : [];
    ttEl.deltaCount.textContent = String(list.length);
    if (list.length === 0) {
      const li = document.createElement("li");
      li.className = "empty-note";
      li.textContent = "לא זוהו שינויי State בפיצול.";
      ttEl.deltaList.appendChild(li);
    } else {
      for (const op of list) {
        const li = document.createElement("li");
        li.className = "event-item";
        const tag = document.createElement("span");
        tag.className = "event-type";
        tag.textContent = safeText(`${op.op || "replace"} ${op.path || ""}`);
        const detail = document.createElement("span");
        detail.className = "event-detail";
        detail.textContent = safeText(JSON.stringify(op.value));
        li.append(tag, detail);
        ttEl.deltaList.appendChild(li);
      }
    }
    const score = Number(diff.score_delta || 0);
    ttEl.scoreBadge.textContent = safeText(`Δ ${score >= 0 ? "+" : ""}${score.toFixed(2)}`);
    ttEl.diffPre.textContent = safeText(diff.unified_diff || diff.forked_output || "אין הבדלי טקסט (unchanged).");
  }

  async function loadCheckpoints() {
    const traceId = (ttEl.traceInput.value || "").trim();
    if (!traceId) return;
    try {
      const resp = await fetch(`/api/v1/audit/traces/${encodeURIComponent(traceId)}/checkpoints`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      ttState.checkpoints = data.checkpoints || [];
      ttEl.meta.textContent = `${ttState.checkpoints.length} checkpoints (live)`;
    } catch {
      ttState.checkpoints = structuredClone(OFFLINE_CHECKPOINTS);
      ttEl.meta.textContent = `${ttState.checkpoints.length} checkpoints (offline)`;
    }
    ttState.selectedStep = ttState.checkpoints.length ? ttState.checkpoints[ttState.checkpoints.length - 1].step_index : 0;
    renderCheckpoints();
  }

  async function runFork(evt) {
    evt.preventDefault();
    let patchObj = {};
    try { patchObj = JSON.parse(ttEl.patchInput.value || "{}"); }
    catch { showToast("JSON לא תקין בשדה state_patch."); return; }
    const reqBody = {
      trace_id: (ttEl.traceInput.value || "").trim(),
      step_index: ttState.selectedStep,
      state_patch: patchObj,
      model_override: ttEl.modelSelect.value || null,
      dry_run: Boolean(ttEl.dryRunCheck.checked),
    };
    try {
      const resp = await fetch(FORK_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify(reqBody),
      });
      if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = "", patchItems = [], finalDiff = {};
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const chunks = buf.split("\n\n");
        buf = chunks.pop() || "";
        for (const chunk of chunks) {
          const dataLine = chunk.split("\n").find((l) => l.startsWith("data:"));
          if (!dataLine) continue;
          const parsed = JSON.parse(dataLine.slice(5).trim());
          appendEvent(parsed);
          if (parsed.type === "STATE_DELTA") patchItems = parsed.delta || [];
          if (parsed.type === "A2UI_SURFACE_UPDATE" && parsed.surface) upsertSurface(parsed.surface);
          if (parsed.type === "RUN_FINISHED") finalDiff = parsed.diff || {};
        }
      }
      renderForkResult(patchItems, finalDiff);
      ttEl.meta.textContent = `forked @ #${reqBody.step_index} (live)`;
    } catch {
      const cp = ttState.checkpoints.find((c) => c.step_index === reqBody.step_index) || OFFLINE_CHECKPOINTS[1];
      const modelUsed = reqBody.model_override || cp.model;
      const patch = Object.entries(patchObj).map(([k, v]) => ({ op: "add", path: `/${k}`, value: v }));
      if (modelUsed !== cp.model) patch.push({ op: "replace", path: "/model", value: modelUsed });
      const diffText = `--- original\n+++ forked (dry_run=${reqBody.dry_run})\n-${cp.output}\n+[dry_run fork step=${reqBody.step_index} model=${modelUsed}]\n+${cp.output}`;
      renderForkResult(patch, { score_delta: 0.05, unified_diff: diffText });
      ttEl.meta.textContent = `forked @ #${reqBody.step_index} (offline)`;
    }
  }

  if (ttEl.form) {
    ttEl.loadBtn.addEventListener("click", loadCheckpoints);
    ttEl.form.addEventListener("submit", runFork);
    ttState.checkpoints = structuredClone(OFFLINE_CHECKPOINTS);
    ttState.selectedStep = 1;
    renderCheckpoints();
  }
})();
