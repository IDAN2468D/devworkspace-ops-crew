# israel-deals-hunter-v2 Specification

## Purpose

Extends `israel-deals-hunter` with 5 zero-cost shopping intelligence capabilities: 30-day price history and fake-discount detection with in-memory PNG charts, Photo-to-Deals and Link-to-Deals auto-comparison, head-to-head `A vs B` comparison, an updated 18% Israel VAT import calculator, and daily Hot Deals / back-in-stock alerts via MCP tool `#75` (`il_deals_intelligence`) and Telegram `/deals` subcommands.

## ADDED Requirements

### Requirement: 30-day price history, fake-discount scoring, and PNG chart
`services/israel_lifeops_service/deals_history.py` SHALL persist tenant-isolated price snapshots (`query`, `store`, `total_ils`, `captured_at`) with automatic table creation, compute 30-day min/avg/discount-verdict (`historic_low`, `good_deal`, `normal`, `inflated`), and render an in-memory PNG price trend chart without writing temp files to disk.

#### Scenario: Price below 30-day average is flagged as historic low
- **WHEN** `get_price_history(query="AirPods Pro 2", tenant_id="default")` runs with prior 30-day snapshots averaging `750 ILS` and today's lowest price at `660 ILS`
- **THEN** it returns `verdict="historic_low"`, `pct_vs_avg=-12.0`, `min_30d_ils=660.0`, and valid PNG bytes when `include_chart=true`

#### Scenario: Price above 30-day average is flagged as inflated
- **WHEN** today's price (`820 ILS`) exceeds the 30-day average (`710 ILS`) by more than `10%`
- **THEN** it returns `verdict="inflated"` warning the user that the offer is not a genuine discount

### Requirement: Photo-to-Deals and Link-to-Deals auto-comparison
`deals_intelligence.py` and `deals_v2_commands.py` SHALL extract a normalized product model query from any allowlisted store URL (`ksp.co.il`, `ivory.co.il`, `bug.co.il`, `lastprice.co.il`, `zap.co.il`, `amazon.com`, `aliexpress.com`) or product photo caption/vision label, wrap untrusted text in `<untrusted_data>`, and run a cross-store comparison automatically.

#### Scenario: Pasting an allowlisted product URL extracts model and compares stores
- **WHEN** a user sends a valid `ivory.co.il` or `amazon.com` product URL to the Telegram bot
- **THEN** the bot extracts the sanitized product title and replies with ranked cross-store offers in `ILS`

#### Scenario: Disallowed URL domain is rejected safely
- **WHEN** a non-allowlisted or malicious URL (`javascript:` or unknown host) is passed to `extract_product_from_url`
- **THEN** the function rejects it with `INVALID_STORE_URL` (`400`) without making an HTTP request

### Requirement: Head-to-head comparison, 18% Israel VAT import calculator, and Hot Deals
`deals_intelligence.py` SHALL support `compare_products(a, b)` returning ranked live prices and value-for-money verdicts, `calculate_import_cost(price_usd, shipping_usd, local_best_ils)` applying `18%` Israel VAT strictly above `$75` (`0%` up to `$75`), and `fetch_hot_deals(category)` returning allowlisted deals only (`read_only=true`, `auto_purchase=false`).

#### Scenario: Foreign item above $75 applies 18% Israel VAT and compares to local store
- **WHEN** `calculate_import_cost(price_usd=180.0, shipping_usd=15.0, fx_rate=3.65, local_best_ils=749.0)` is called
- **THEN** it applies `18%` VAT (`vat_applied=true`, `vat_rate=0.18`), computes `landed_ils`, and recommends either `"import"` or `"buy_local"` with exact savings in `ILS`

#### Scenario: Foreign item at or below $75 is VAT-exempt
- **WHEN** `calculate_import_cost(price_usd=60.0, shipping_usd=10.0, fx_rate=3.65, local_best_ils=320.0)` is called
- **THEN** it returns `vat_applied=false`, `vat_ils=0.0`, and `recommendation="import"`

### Requirement: MCP Tool `#75` (`il_deals_intelligence`) and Telegram `/deals` v2 subcommands
The MCP server SHALL register tool `#75` (`il_deals_intelligence`, `74 -> 75`) supporting `price_history`, `compare_products`, `import_calculator`, `hot_deals`, and `link_to_deals`, returning `INVALID_ACTION` (`400`) otherwise. Telegram `/deals` SHALL route `history`, `compare`, `import`, and `hot` subcommands via `deals_v2_commands.py` with safe `try/except` error handling.

#### Scenario: Unsupported MCP action returns HTTP 400
- **WHEN** `il_deals_intelligence(action="buy_cheapest")` is called
- **THEN** it returns `ok: false`, `status_code: 400`, and `error_code: "INVALID_ACTION"`
