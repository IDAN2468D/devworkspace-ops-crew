(() => {
  "use strict";

  const API_BASE = "/api/v1/memory/conflicts";
  const byId = (id) => document.getElementById(id);

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function currentRole() {
    const sel = byId("ccRoleSelect");
    return (sel && sel.value) || "viewer";
  }

  function currentTenant() {
    const inp = byId("mcTenantInput");
    return (inp && inp.value.trim()) || "default";
  }

  function showStatus(msg) {
    const statusEl = byId("mcStatusMeta");
    if (statusEl) statusEl.textContent = msg;
  }

  async function resolveConflict(conflictId, decision) {
    const role = currentRole();
    const tenantId = currentTenant();
    try {
      const resp = await fetch(`${API_BASE}/${encodeURIComponent(conflictId)}/resolve`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Tenant-ID": tenantId,
          "X-User-Role": role,
        },
        body: JSON.stringify({ decision, tenant_id: tenantId, role }),
      });
      if (!resp.ok) {
        showStatus(`error:${resp.status}`);
        return;
      }
      showStatus(`resolved:${decision}`);
      await loadConflicts();
    } catch (_err) {
      showStatus("offline");
    }
  }

  function buildConflictCard(item) {
    const li = el("li", "event-item mc-card");
    const header = el("div", "mc-card-head");
    header.appendChild(el("span", "event-type", item.subject_key || item.category || "conflict"));
    header.appendChild(el("span", "mono-meta", item.conflict_id || ""));
    li.appendChild(header);

    const oldRow = el("p", "mc-fact-line");
    oldRow.appendChild(el("strong", "", "ישן: "));
    oldRow.appendChild(el("span", "", item.old_fact_text || ""));
    li.appendChild(oldRow);

    const newRow = el("p", "mc-fact-line");
    newRow.appendChild(el("strong", "", "חדש: "));
    newRow.appendChild(el("span", "", item.new_fact_text || ""));
    li.appendChild(newRow);

    const actions = el("div", "action-row");
    const choices = [
      ["keep_new", "Keep New", "primary-btn"],
      ["keep_old", "Keep Old", "ghost-btn"],
      ["forget", "Forget", "ghost-btn"],
    ];
    choices.forEach(([decision, label, cls]) => {
      const btn = el("button", cls, label);
      btn.type = "button";
      btn.addEventListener("click", () => resolveConflict(item.conflict_id, decision));
      actions.appendChild(btn);
    });
    li.appendChild(actions);
    return li;
  }

  async function loadConflicts() {
    const list = byId("mcConflictList");
    if (!list) return;
    const tenantId = currentTenant();
    try {
      const resp = await fetch(`${API_BASE}?tenant_id=${encodeURIComponent(tenantId)}`, {
        headers: { "X-Tenant-ID": tenantId },
      });
      if (!resp.ok) {
        showStatus(`error:${resp.status}`);
        return;
      }
      const data = await resp.json();
      clearNode(list);
      const items = Array.isArray(data.conflicts) ? data.conflicts : [];
      if (items.length === 0) {
        list.appendChild(el("li", "empty-note", "אין סתירות זיכרון פתוחות כרגע."));
        showStatus("open:0");
        return;
      }
      items.forEach((item) => list.appendChild(buildConflictCard(item)));
      showStatus(`open:${data.open_count ?? items.length}`);
    } catch (_err) {
      showStatus("offline");
    }
  }

  function init() {
    const refreshBtn = byId("mcRefreshBtn");
    if (refreshBtn) refreshBtn.addEventListener("click", loadConflicts);
    loadConflicts();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
