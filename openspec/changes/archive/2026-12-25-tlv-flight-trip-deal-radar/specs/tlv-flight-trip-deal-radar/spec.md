# tlv-flight-trip-deal-radar Specification

## Purpose

Adds `TravelDealOpsAgent` (#41), MCP tool `#79` (`tlv_travel_deal_radar`), and Telegram `/trip` commands for Read-Only TLV flight deal tracking, true door-to-door cost calculation (fare + baggage + FX), and trip packing checklists.

## ADDED Requirements

### Requirement: Door-to-door TLV flight cost comparison and Read-Only guarantee
`services/israel_lifeops_service/travel_tlv_radar.py` SHALL compute total trip cost in ILS including base fare, baggage fees, and FX conversion, wrap external listings in `<untrusted_data source="tlv_travel">`, and always enforce `read_only=true` and `auto_booking=false`.

#### Scenario: Comparing TLV to Athens flights computes true ILS cost
- **WHEN** `search_tlv_deals(destination="ATH", base_usd=180.0, baggage_usd=45.0, fx_rate=3.70)` is called
- **THEN** it returns `total_ils=832.5`, `read_only=true`, `auto_booking=false`, and only allowlisted `https://` booking links

### Requirement: Tenant-isolated flight price watchlist and packing checklist
`travel_tlv_radar.py` SHALL store TLV route watches (`destination`, `target_ils`, `tenant_id`) in SQLite with `CREATE TABLE IF NOT EXISTS`, emit price-drop flags when offers fall below `target_ils`, and generate deterministic packing checklists by trip duration and season.

#### Scenario: Flight watchlist isolates routes per tenant
- **WHEN** a watch for `"TLV->FCO"` at `target_ils=950` is created under `tenant_id="default"`
- **THEN** `list_watches(tenant_id="default")` includes `"FCO"` while `list_watches(tenant_id="other")` omits it

### Requirement: MCP Tool `#79` (`tlv_travel_deal_radar`) action validation
The MCP server SHALL register tool `#79` (`tlv_travel_deal_radar`, `78 -> 79`) supporting `search`, `watch`, `list_watches`, and `packing_list`, returning `INVALID_ACTION` (`400`) for any booking or unsupported action.

#### Scenario: Booking action is rejected with HTTP 400
- **WHEN** `tlv_travel_deal_radar(action="book_flight", destination="ATH")` is called
- **THEN** it returns `ok: false`, `status_code: 400`, and `error_code: "INVALID_ACTION"`

### Requirement: Telegram `/trip` command routing and error resilience
Telegram `/trip` (`trip_commands.py`) SHALL support `search`, `watch`, `pack`, and `list` subcommands, format concise Hebrew RTL cards, and wrap all upstream calls in `try/except`.

#### Scenario: Telegram `/trip pack` returns a Hebrew packing checklist
- **WHEN** a user sends `/trip pack Rome 5 winter` in Telegram
- **THEN** the bot replies with a structured Hebrew packing checklist without exposing raw stack traces
