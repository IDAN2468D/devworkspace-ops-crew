# vehicle-ev-maintenance-ops Specification

## Purpose

Adds `VehicleOpsAgent` (#42), MCP tool `#81` (`vehicle_ev_ops`), HITL policy `car_insurance_quote_draft`, and Telegram `/car` commands for Israel vehicle and EV maintenance tracking, renewal alerts (30/14/7 days), insurance hike detection, and cost-per-km analytics.

## ADDED Requirements

### Requirement: Vehicle renewal alerts and cost-per-km tracking per tenant
`services/israel_lifeops_service/vehicle_ev_ops.py` SHALL persist vehicle records, service logs, and charging or fuel entries in SQLite (`CREATE TABLE IF NOT EXISTS`) with strict `tenant_id` isolation, flag renewals due within `30`, `14`, or `7` days, and compute cost per km in ILS.

#### Scenario: EV charging log calculates cost per kilometer in ILS
- **WHEN** `log_energy_session(distance_km=400.0, energy_cost_ils=64.0, tenant_id="default")` is called
- **THEN** it persists the record under `tenant_id="default"` and returns `cost_per_km_ils=0.16`

### Requirement: Insurance renewal hike detection with untrusted input isolation
`vehicle_ev_ops.py` SHALL compare an incoming insurance renewal quote wrapped in `<untrusted_data source="insurance_quote">` against the prior policy amount, flag any increase exceeding `10%`, and mask national ID or plate numbers in telemetry.

#### Scenario: Insurance renewal quote exceeding 10% triggers a hike warning
- **WHEN** `compare_insurance_renewal(previous_ils=5000.0, renewal_ils=5850.0)` is called
- **THEN** it returns `hike_pct=17.0` and `hike_alert=true`

### Requirement: MCP Tool `#81` (`vehicle_ev_ops`) and HITL insurance quote gate
The MCP server SHALL register tool `#81` (`vehicle_ev_ops`, `80 -> 81`) supporting `status`, `log_cost`, `compare_insurance`, and `propose_insurance_draft`, returning `INVALID_ACTION` (`400`) otherwise. `propose_insurance_draft` MUST enforce `hitl_required: true`, `executed: false`, and `allow_auto_approve: false`.

#### Scenario: Proposing an insurance counter-quote requires HITL approval
- **WHEN** `vehicle_ev_ops(action="propose_insurance_draft", insurer="Harel", tenant_id="default")` is called
- **THEN** it returns `ok: true`, `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and `approval_action: "car_insurance_quote_draft"`

### Requirement: Telegram `/car` command routing and error resilience
Telegram `/car` (`car_commands.py`) SHALL support `status`, `log`, `insurance`, and `cost` subcommands, format concise Hebrew RTL cards, and wrap all upstream calls in `try/except`.

#### Scenario: Telegram `/car status` displays upcoming test and insurance renewals
- **WHEN** a user sends `/car status` in Telegram
- **THEN** the bot replies with upcoming renewal countdowns and cost-per-km summary without exposing raw stack traces
