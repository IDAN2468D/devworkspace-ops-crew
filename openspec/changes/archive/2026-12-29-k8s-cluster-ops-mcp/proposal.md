# Proposal: Phase 39 — Kubernetes Cluster Ops MCP & Telegram `/k8s` (`k8s-cluster-ops-mcp`)

## למה השינוי נחוץ?
לאחר Phase 38 (`autonomous-browser-use-agent`), אשכול ה-`k3s` המקומי מריץ בו-זמנית עשרות פודים בשלושה פרויקטים (`devworkspace-ops-crew` עם `29` פודים, `socialflow` עם `12` פודים ו-`wanderlust` עם `4` פודים). כיום בדיקת פודים שנפלו (`CrashLoopBackOff`), שליפת לוגים, בדיקת Kubernetes Events או ביצוע `rollout restart` דורשות גישה ישירה לטרמינל ב-Windows.

Phase 39 מוסיף תפעול Kubernetes מבוקר ומאובטח ישירות מהטלגרם וממערך הסוכנים: **MCP Tool `#85` (`k8s_cluster_ops`)**, **Agent `#46` (`KubernetesClusterOpsAgent`, דומיין `k8s_ops`)**, פקודת טלגרם **`/k8s`** עם כרטיסי HTML מעוצבים, ומדיניות `RBAC` מינימלית ל-`k3s`.

## מה כולל השינוי?
1. **לקוח אשכול תחום (`k8s_cluster_client.py`):** קריאת `status`, `pods`, `logs`, `events` ו-`deployments` על namespaces מורשים בלבד (`devworkspace-ops-crew`, `socialflow`, `wanderlust`, `default`), עם תקרות קשיחות (`<= 100` שורות לוג, `<= 30` פריטים, timeout `<= 15s`) ו-Mock דטרמיניסטי ל-CI.
2. **Zero-Trust K8s Governance:**
   - חסימה קשיחה של `kube-system`, `secrets`, `configmaps` ופקודות `exec`/`delete`/`apply` (`403 K8S_RESOURCE_DENIED`).
   - עיטוף כל פלט אשכול ב-`<untrusted_data source="k8s_cluster">` ומיסוך טוקנים/JWT/סיסמאות/PII מתוך לוגים ו-events.
   - הפרדה מלאה בין `Read-Only` כברירת מחדל (`executed_write=False`) לבין פעולות כתיבה מבוקרות דרך `HITL v2`: `propose_restart` (`HIGH`, `operator`/`admin`) ו-`propose_scale` (תחום `1..5` רפליקות בלבד, `CRITICAL`, `admin` בלבד, `allow_auto_approve=False`, `ttl=600s`, חתימת `AuditLedgerSigner`).
3. **MCP `#85`, Agent `#46` ופקודת טלגרם `/k8s`:**
   - פקודת `/k8s [status | pods [ns] | logs <pod> [ns] | events [ns] | restart <deploy> [ns] | scale <deploy> <n> [ns]]` עם כרטיסי HTML מוגני XSS וכפתורי Inline (`🔄 רענן`, `♻️ הצע Restart`).
   - ניתוב טקסט חופשי מ-`domain_router.py` (`k8s_ops`) ל-`KubernetesClusterOpsAgent` (`#46`).
4. **Least-Privilege RBAC (`infra/k8s/base/rbac-k8s-ops.yaml`):** `ServiceAccount` נפרד לקריאה (`mcp-server-service`) מול הרשאת `patch deployments` בלבד ל-`hitl-service` על ה-namespaces המורשים, ללא גישה ל-`secrets`.

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- **אין תמיכה ב-`kubectl exec`, `delete pod/namespace`, `apply`, קריאת `secrets` או גישה ל-`kube-system`** (חסום קשיח).
- אין שינוי של Ingress, NetworkPolicy, PersistentVolumes או ClusterRoleBindings דרך הבוט.
- כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב לעמוד ב-`<= 200 LOC`.
