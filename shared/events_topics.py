"""Canonical Kafka topic names across DevWorkspace Ops Crew microservices."""

TOPIC_OPS_RUN_COMPLETED = "ops.run.completed"
TOPIC_HITL_ACTION_REQUESTED = "hitl.action.requested"
TOPIC_HITL_ACTION_DECIDED = "hitl.action.decided"
TOPIC_HITL_ACTION_EXPIRED = "hitl.action.expired"
TOPIC_HITL_ACTION_UNDONE = "hitl.action.undone"
TOPIC_RAG_DOCUMENT_INGESTED = "rag.document.ingested"
TOPIC_RAG_DOCUMENTS_UPDATED = "rag.documents.updated"
TOPIC_AUTH_USER_AUTHENTICATED = "auth.user.authenticated"
TOPIC_SCHEDULER_JOB_EXECUTED = "scheduler.job.executed"
TOPIC_WEBHOOK_GITHUB_RECEIVED = "webhook.github.received"
TOPIC_WEBHOOK_GMAIL_RECEIVED = "webhook.gmail.received"
TOPIC_NOTIFICATION_SENT = "notification.sent"
TOPIC_CI_DIAGNOSIS_READY = "ci.diagnosis.ready"
TOPIC_SRE_INCIDENT_DIAGNOSED = "sre.incident.diagnosed"
TOPIC_SECURITY_CVE_VERIFIED = "security.cve.verified"
TOPIC_FINOPS_ANOMALY_DETECTED = "finops.anomaly.detected"
TOPIC_SPEC_DRIFT_DETECTED = "spec.drift.detected"
TOPIC_A2A_TASK_UPDATED = "a2a.task.updated"
TOPIC_LIFEOPS_BRIEF_READY = "lifeops.brief.ready"
TOPIC_FINANCE_RECEIPT_FLAGGED = "finance.receipt.flagged"
TOPIC_CRM_FOLLOWUP_DUE = "crm.followup.due"
TOPIC_COMMUTE_ALERT_READY = "commute.alert.ready"
TOPIC_MARKET_THRESHOLD_BREACHED = "market.threshold.breached"
TOPIC_FINANCE_CASHFLOW_ANOMALY = "finance.cashflow.anomaly"
TOPIC_HITL_FEEDBACK_DISTILLED = "hitl.feedback.distilled"
TOPIC_OPS_VOICE_BRIEFING_READY = "ops.voice.briefing.ready"
# Phase 10 topics
TOPIC_MCP_SECURITY_ALERT = "mcp.security.alert"
TOPIC_CI_SANDBOX_VERIFIED = "ci.sandbox.verified"
TOPIC_PLAYBOOK_EXECUTED = "playbook.executed"
TOPIC_REDTEAM_FINDING_DETECTED = "redteam.finding.detected"
# Phase 17 topics
TOPIC_EVAL_REGRESSION_DETECTED = "eval.regression.detected"
TOPIC_BUDGET_THRESHOLD_BREACHED = "budget.threshold.breached"
TOPIC_CHAOS_GAMEDAY_COMPLETED = "chaos.gameday.completed"
TOPIC_AUDIT_RECEIPT_SIGNED = "audit.receipt.signed"
# Phase 18 topics (Local PC Ops Bridge)
TOPIC_PC_ACTION_REQUESTED = "pc.action.requested"
TOPIC_PC_ACTION_EXECUTED = "pc.action.executed"
TOPIC_PC_BRIDGE_KILLED = "pc.bridge.killed"
# Phase 19 topics (Webhook Ingestion Service)
TOPIC_WEBHOOK_RECEIVED = "webhook.received"
TOPIC_WEBHOOK_REJECTED = "webhook.rejected"
TOPIC_WEBHOOK_DLQ_REPLAYED = "webhook.dlq.replayed"
# Phase 20 topics (Document Ingestion Service)
TOPIC_DOC_UPLOADED = "doc.uploaded"
TOPIC_DOC_INGESTED = "doc.ingested"
TOPIC_DOC_FAILED = "doc.failed"
# Phase 21 topics (Memory Consolidation Service)
TOPIC_MEMORY_CONSOLIDATED = "memory.consolidated"
TOPIC_MEMORY_CONFLICT_RESOLVED = "memory.conflict.resolved"
TOPIC_MEMORY_PURGED = "memory.purged"
# Phase 22 topics (Local PC Bridge Layer 2)
TOPIC_PC_GUI_REQUESTED = "pc.gui.requested"
TOPIC_PC_GUI_EXECUTED = "pc.gui.executed"
TOPIC_PC_SCREEN_CAPTURED = "pc.screen.captured"
# Phase 23 topics (Israel Life-Ops Service)
TOPIC_LIFEOPS_IL_ALERT = "lifeops.il.alert"
TOPIC_LIFEOPS_IL_BRIEFING = "lifeops.il.briefing"
# Smart Routines & Context Macros
TOPIC_MACRO_EXECUTED = "macro.executed"
# Proactive Morning & Drive Briefing 2.0
TOPIC_BRIEFING_V2_GENERATED = "briefing.v2.generated"
# Smart Clipboard Relay
TOPIC_CLIPBOARD_RELAYED = "clipboard.relayed"
# Phase 25 Ops Automation Suite
TOPIC_PR_DRIFT_WEBHOOK_EVALUATED = "pr.drift.webhook.evaluated"
TOPIC_FILE_RELAYED = "file.relayed"
TOPIC_PC_VISION_DIAGNOSED = "pc.vision.diagnosed"
TOPIC_PC_HEALTH_ALERT = "pc.health.alert"
# Phase 26 Ops Intelligence Suite
TOPIC_VOICE_HANDSFREE_EXECUTED = "voice.handsfree.executed"
TOPIC_PC_FOCUS_SESSION = "pc.focus.session"
TOPIC_RECEIPT_BUDGET_SYNCED = "receipt.budget.synced"
TOPIC_DEV_DOCTOR_REPORTED = "dev.doctor.reported"
# Phase 27 Israel LifeOps Smart Bills & Gov Radar
TOPIC_IL_BILL_ANOMALY_DETECTED = "il.lifeops.bill.anomaly"
TOPIC_IL_RENEWAL_ALERT = "il.lifeops.renewal.alert"
# Phase 28 External MCP Trio (#66-#68)
TOPIC_MCP_NOTEBOOKLM_QUERIED = "mcp.notebooklm.queried"
TOPIC_MCP_EXA_SCOUTED = "mcp.exa.scouted"
TOPIC_MCP_CALCOM_BOOKING_REQUESTED = "mcp.calcom.booking.requested"
# Phase 29 NotebookLM v2 Workspace Actions (#69)
TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED = "mcp.notebooklm.action.requested"
# Phase 30 AG-UI <-> A2A Live Handoff (#70) & Agent Loop / DoW Guard (#71)
TOPIC_AGUI_A2A_HANDOFF = "agui.a2a.handoff.emitted"
TOPIC_AGUI_A2A_RESUMED = "agui.a2a.interrupt.resumed"
TOPIC_AGENT_LOOP_QUARANTINED = "agent.loop.quarantined"
TOPIC_AGENT_DOW_ALERT = "agent.dow.alert"
# Phase 31 SaaS Multi-Tenant Onboarding & BYOK Vault (#72-#73)
TOPIC_SAAS_TENANT_PROVISIONED = "saas.tenant.provisioned"
TOPIC_SAAS_SECRET_ROTATED = "saas.secret.rotated"
# Phase 32 Israel Deals Hunter (#74)
TOPIC_IL_DEALS_PRICE_DROP = "il.deals.price_drop"
# Phase 33 Israel Deals Hunter v2 (#75)
TOPIC_IL_DEALS_HOT_DIGEST = "il.deals.hot.digest"
# Phase 34A & 34B Contract Redline (#76) & Career Coach (#77)
TOPIC_CONTRACT_AUDIT_COMPLETED = "contract.audit.completed"
TOPIC_CAREER_DRILL_COMPLETED = "career.drill.completed"
TOPIC_DLQ = "ops.dlq"

ALL_TOPICS = [
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_HITL_ACTION_DECIDED,
    TOPIC_HITL_ACTION_EXPIRED,
    TOPIC_HITL_ACTION_UNDONE,
    TOPIC_RAG_DOCUMENT_INGESTED,
    TOPIC_RAG_DOCUMENTS_UPDATED,
    TOPIC_AUTH_USER_AUTHENTICATED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    TOPIC_WEBHOOK_GITHUB_RECEIVED,
    TOPIC_WEBHOOK_GMAIL_RECEIVED,
    TOPIC_NOTIFICATION_SENT,
    TOPIC_CI_DIAGNOSIS_READY,
    TOPIC_SRE_INCIDENT_DIAGNOSED,
    TOPIC_SECURITY_CVE_VERIFIED,
    TOPIC_FINOPS_ANOMALY_DETECTED,
    TOPIC_SPEC_DRIFT_DETECTED,
    TOPIC_A2A_TASK_UPDATED,
    TOPIC_LIFEOPS_BRIEF_READY,
    TOPIC_FINANCE_RECEIPT_FLAGGED,
    TOPIC_CRM_FOLLOWUP_DUE,
    TOPIC_COMMUTE_ALERT_READY,
    TOPIC_MARKET_THRESHOLD_BREACHED,
    TOPIC_FINANCE_CASHFLOW_ANOMALY,
    TOPIC_HITL_FEEDBACK_DISTILLED,
    TOPIC_OPS_VOICE_BRIEFING_READY,
    TOPIC_MCP_SECURITY_ALERT,
    TOPIC_CI_SANDBOX_VERIFIED,
    TOPIC_PLAYBOOK_EXECUTED,
    TOPIC_REDTEAM_FINDING_DETECTED,
    TOPIC_EVAL_REGRESSION_DETECTED,
    TOPIC_BUDGET_THRESHOLD_BREACHED,
    TOPIC_CHAOS_GAMEDAY_COMPLETED,
    TOPIC_AUDIT_RECEIPT_SIGNED,
    TOPIC_PC_ACTION_REQUESTED,
    TOPIC_PC_ACTION_EXECUTED,
    TOPIC_PC_BRIDGE_KILLED,
    TOPIC_WEBHOOK_RECEIVED,
    TOPIC_WEBHOOK_REJECTED,
    TOPIC_WEBHOOK_DLQ_REPLAYED,
    TOPIC_DOC_UPLOADED,
    TOPIC_DOC_INGESTED,
    TOPIC_DOC_FAILED,
    TOPIC_MEMORY_CONSOLIDATED,
    TOPIC_MEMORY_CONFLICT_RESOLVED,
    TOPIC_MEMORY_PURGED,
    TOPIC_PC_GUI_REQUESTED,
    TOPIC_PC_GUI_EXECUTED,
    TOPIC_PC_SCREEN_CAPTURED,
    TOPIC_LIFEOPS_IL_ALERT,
    TOPIC_LIFEOPS_IL_BRIEFING,
    TOPIC_MACRO_EXECUTED,
    TOPIC_BRIEFING_V2_GENERATED,
    TOPIC_CLIPBOARD_RELAYED,
    TOPIC_PR_DRIFT_WEBHOOK_EVALUATED,
    TOPIC_FILE_RELAYED,
    TOPIC_PC_VISION_DIAGNOSED,
    TOPIC_PC_HEALTH_ALERT,
    TOPIC_VOICE_HANDSFREE_EXECUTED,
    TOPIC_PC_FOCUS_SESSION,
    TOPIC_RECEIPT_BUDGET_SYNCED,
    TOPIC_DEV_DOCTOR_REPORTED,
    TOPIC_IL_BILL_ANOMALY_DETECTED,
    TOPIC_IL_RENEWAL_ALERT,
    TOPIC_MCP_NOTEBOOKLM_QUERIED,
    TOPIC_MCP_EXA_SCOUTED,
    TOPIC_MCP_CALCOM_BOOKING_REQUESTED,
    TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED,
    TOPIC_AGUI_A2A_HANDOFF,
    TOPIC_AGUI_A2A_RESUMED,
    TOPIC_AGENT_LOOP_QUARANTINED,
    TOPIC_AGENT_DOW_ALERT,
    TOPIC_SAAS_TENANT_PROVISIONED,
    TOPIC_SAAS_SECRET_ROTATED,
    TOPIC_IL_DEALS_PRICE_DROP,
    TOPIC_IL_DEALS_HOT_DIGEST,
    TOPIC_CONTRACT_AUDIT_COMPLETED,
    TOPIC_CAREER_DRILL_COMPLETED,
]
