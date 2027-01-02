# Israel Public Shelters Dataset Attribution

- **Source:** `https://github.com/dev-symbol/Israel-Shelters-Databas` (`israel_shelters.csv`)
- **License:** MIT License
- **Records bundled:** `14,979` open public shelters within Israel WGS84 bounds (`services/israel_lifeops_service/assets/israel_shelters_il.csv`, closed shelters excluded).
- **Data Quality & Honesty:**
  - `accessible: true` (`20` records) only when explicitly flagged as accessible in the source (`נגיש`); otherwise `null` (`unknown`) — never defaulted to `false`.
  - Records without a street address/building name display their type plus rounded coordinates (`מקלט (31.979,34.793)`) so every entry stays distinguishable.
- **Safety Notice:** Community-compiled open dataset, not an official Home Front Command registry. Always rely on `https://www.oref.org.il` and official municipal emergency guidance for life safety.
