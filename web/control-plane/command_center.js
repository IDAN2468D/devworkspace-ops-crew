(() => {
  "use strict";

  const API_BASE = "/api/v1/control-plane";
  const byId = (id) => document.getElementById(id);

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node && node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function showToast(message) {
    const toast = byId("toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.remove("hidden");
    window.setTimeout(() => toast.classList.add("hidden"), 2600);
  }

  function setStatusPill(id, ok, text) {
    const pill = byId(id);
    if (!pill) return;
    pill.textContent = text;
    pill.className = `cc-badge ${ok ? "cc-ok" : "cc-offline"}`;
  }

  function renderBridge(bridge) {
    const target = byId("ccBridgeBody");
    if (!target) return;
    clearNode(target);
    if (!bridge || !bridge.online) {
      const mode = (bridge && bridge.mode) || "offline";
      setStatusPill("ccBridgeBadge", false, mode === "unconfigured" ? "לא מוגדר" : "אופליין");
      target.appendChild(el("p", "empty-note", "גשר ה-PC אינו זמין כרגע (דולג בבטחה)."));
      return;
    }
    setStatusPill("ccBridgeBadge", true, "מחובר");
    const grid = el("div", "cc-kv-grid");
    const items = [
      ["CPU", `${bridge.cpu_percent ?? 0}%`],
      ["RAM", `${bridge.ram_percent ?? 0}%`],
      ["דיסק פנוי", `${bridge.disk_free_gb ?? 0} GB`],
    ];
    for (const [label, value] of items) {
      const row = el("div", "comp-row");
      row.appendChild(el("span", "comp-label", label));
      row.appendChild(el("span", "comp-value", value));
      grid.appendChild(row);
    }
    target.appendChild(grid);
  }

  function renderMacros(macros) {
    const target = byId("ccMacrosList");
    if (!target) return;
    clearNode(target);
    if (!Array.isArray(macros) || macros.length === 0) {
      target.appendChild(el("li", "empty-note", "אין שגרות זמינות."));
      return;
    }
    for (const macro of macros) {
      const li = el("li", "comp-row");
      const meta = el("div", "cc-macro-meta");
      meta.appendChild(el("span", "comp-label", `${macro.title || macro.name}`));
      meta.appendChild(el("span", "subtitle", macro.description || ""));
      li.appendChild(meta);
      li.appendChild(el("span", "count-pill", `/macro run ${macro.name}`));
      target.appendChild(li);
    }
  }

  async function decideHitl(actionId, approve) {
    const role = (byId("ccRoleSelect") && byId("ccRoleSelect").value) || "viewer";
    try {
      const resp = await fetch(`${API_BASE}/hitl/${encodeURIComponent(actionId)}/decide`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-User-Role": role,
        },
        body: JSON.stringify({ approve, reviewer: `control-plane-${role}` }),
      });
      if (!resp.ok) {
        const errText = await resp.text();
        showToast(`שגיאה (${resp.status}): ${errText.slice(0, 80)}`);
        return;
      }
      showToast(approve ? `אושר: ${actionId}` : `נדחה: ${actionId}`);
      await loadCommandCenterStatus();
    } catch (err) {
      showToast("hitl-service אינו זמין כרגע.");
    }
  }

  function renderHitl(hitl) {
    const target = byId("ccHitlList");
    if (!target) return;
    clearNode(target);
    const items = (hitl && Array.isArray(hitl.items)) ? hitl.items : [];
    const online = Boolean(hitl && hitl.online);
    setStatusPill("ccHitlBadge", online, online ? `${items.length} ממתינות` : "אופליין");
    if (!online) {
      target.appendChild(el("li", "empty-note", "תור HITL אינו זמין כרגע (מצב אופליין)."));
      return;
    }
    if (items.length === 0) {
      target.appendChild(el("li", "empty-note", "אין פעולות ממתינות לאישור HITL."));
      return;
    }
    for (const item of items) {
      const actionId = item.action_id || item.id || "unknown";
      const li = el("li", "cc-hitl-item");
      const info = el("div", "cc-hitl-info");
      info.appendChild(el("span", "comp-label", item.summary || item.action_type || actionId));
      info.appendChild(el("span", "mono-meta", `${item.agent_name || "agent"} • ${actionId}`));
      const actions = el("div", "action-row");
      const approveBtn = el("button", "action-btn status-ok", "אשר");
      approveBtn.type = "button";
      approveBtn.addEventListener("click", () => decideHitl(actionId, true));
      const rejectBtn = el("button", "action-btn status-danger", "דחה");
      rejectBtn.type = "button";
      rejectBtn.addEventListener("click", () => decideHitl(actionId, false));
      actions.appendChild(approveBtn);
      actions.appendChild(rejectBtn);
      li.appendChild(info);
      li.appendChild(actions);
      target.appendChild(li);
    }
  }

  async function loadCommandCenterStatus() {
    const meta = byId("ccMeta");
    if (meta) meta.textContent = "loading...";
    try {
      const resp = await fetch(`${API_BASE}/status`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      renderHitl(data.hitl);
      renderBridge(data.pc_bridge);
      renderMacros(data.macros);
      if (meta) meta.textContent = `live • ${new Date().toLocaleTimeString("he-IL")}`;
    } catch (err) {
      setStatusPill("ccHitlBadge", false, "אופליין");
      setStatusPill("ccBridgeBadge", false, "אופליין");
      if (meta) meta.textContent = "offline_fallback";
    }
  }

  async function runBriefing(mode) {
    const out = byId("ccBriefingOut");
    if (!out) return;
    clearNode(out);
    out.appendChild(el("p", "empty-note", `מריץ תדריך ${mode} (Read-Only)...`));
    try {
      const resp = await fetch(`${API_BASE}/briefing`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      clearNode(out);
      const sections = Array.isArray(data.sections) ? data.sections : [];
      for (const sec of sections) {
        const row = el("div", "comp-row");
        const icon = sec.status === "degraded" ? "⚠️" : (sec.status === "tip" ? "💡" : "✅");
        row.appendChild(el("span", "comp-label", `${icon} ${sec.title_he || sec.source}`));
        row.appendChild(el("span", "event-detail", sec.summary_he || ""));
        out.appendChild(row);
      }
    } catch (err) {
      clearNode(out);
      out.appendChild(el("p", "empty-note", "שגיאה בטעינת התדריך (אופליין)."));
    }
  }

  function init() {
    const refreshBtn = byId("ccRefreshBtn");
    if (refreshBtn) refreshBtn.addEventListener("click", loadCommandCenterStatus);
    const morningBtn = byId("ccMorningBtn");
    if (morningBtn) morningBtn.addEventListener("click", () => runBriefing("morning"));
    const driveBtn = byId("ccDriveBtn");
    if (driveBtn) driveBtn.addEventListener("click", () => runBriefing("drive"));
    loadCommandCenterStatus();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
