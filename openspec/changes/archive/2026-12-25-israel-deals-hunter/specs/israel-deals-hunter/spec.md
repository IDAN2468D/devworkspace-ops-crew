# israel-deals-hunter Specification

## Purpose

Provides a Read-Only multi-store product deal hunter (`IsraelDealsHunterAgent` #37) and Telegram `/deals` interface comparing Israeli stores (`KSP`, `Ivory`, `Bug`, `LastPrice`, `Zap`) and international stores (`Amazon`, `AliExpress`) normalized to `ILS` (`₪`), with a tenant-isolated price-drop watchlist and scheduled Telegram alerts via `il.deals.price_drop`.

## ADDED Requirements

### Requirement: Multi-store Read-Only deal search with ILS normalization
`services/israel_lifeops_service/deals_il.py` SHALL compare offers across allowlisted stores (`ksp.co.il`, `ivory.co.il`, `bug.co.il`, `lastprice.co.il`, `zap.co.il`, `amazon.com`, `aliexpress.com`), convert `USD`/`EUR` to `ILS`, flag estimated Israel VAT when foreign price exceeds `$75`, sort ascending by `total_ils`, wrap raw external snippets in `<untrusted_data>`, and support deterministic `offline_fallback`.

#### Scenario: Comparing Israeli and global stores normalizes prices to ILS
- **WHEN** `POST /api/v1/il/deals/search` is called with `query="AirPods Pro 2"` and `include_global=true`
- **THEN** the service returns HTTP `200` with `read_only=true`, `auto_purchase=false`, offers sorted ascending by `total_ils`, direct allowlisted URLs only, `vat_note` for foreign offers above `$75`, and `potential_savings_ils >= 0`

#### Scenario: Disallowed store domains or malicious URLs are stripped
- **WHEN** an upstream search result contains a non-allowlisted domain (such as `evil-shop.example` or `javascript:alert(1)`)
- **THEN** the offer is dropped and never returned in `offers`

### Requirement: Tenant-isolated price-drop watchlist and scheduled alerts
`services/israel_lifeops_service/deals_watchlist.py` SHALL persist price watches (`query`, `target_ils`, `tenant_id`, `chat_id`) with automatic DB table initialization and strict `tenant_id` isolation. `services/scheduler_service/deals_watch_job.py` SHALL evaluate active watches and publish `il.deals.price_drop` when the lowest verified `total_ils` is `<= target_ils`.

#### Scenario: Adding and listing a price watch isolates by tenant
- **WHEN** a caller adds a watch for `"RTX 5080"` with `target_ils=4500` under `tenant_id="default"`
- **THEN** `list_watches(tenant_id="default")` returns the watch while `list_watches(tenant_id="other")` does not see it

#### Scenario: Price drop below target emits Kafka alert event
- **WHEN** `deals_watch_job` finds an offer at `4290 ILS` for a watch with `target_ils=4500`
- **THEN** it emits `il.deals.price_drop` containing `watch_id`, `store`, `total_ils=4290`, and the verified store URL

### Requirement: MCP Tool `#74` (`il_deals_hunter`) and Telegram `/deals` commands
The MCP server SHALL register tool `#74` (`il_deals_hunter`, `73 -> 74`) supporting `search_deals`, `add_watch`, `list_watches`, and `remove_watch`, returning `INVALID_ACTION` (`400`) for unsupported actions. Telegram `/deals` (`deals_commands.py`) SHALL handle `/deals <query>`, `/deals watch <query> <target_ils>`, `/deals list`, and `/deals unwatch <id>` with safe error replies and zero silent failures.

#### Scenario: Telegram `/deals <query>` returns ranked ILS deals with store links
- **WHEN** an authorized user sends `/deals AirPods Pro 2` in Telegram
- **THEN** `deals_commands.py` replies in Hebrew with ranked offers in `₪`, savings summary, and allowlisted store links

#### Scenario: Unsupported MCP action returns HTTP 400
- **WHEN** `il_deals_hunter(action="auto_buy_now", query="AirPods")` is called
- **THEN** it returns `ok: false`, `status_code: 400`, and `error_code: "INVALID_ACTION"`
