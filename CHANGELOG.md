# Changelog

## v0.1.15 - 2026-12-23

- Add the Standard API price snapshot for GPT-6.3 Astra, including `codex/`-prefixed model IDs.

## v0.1.14 - 2026-12-11

- Estimate API-equivalent cost for Codex-prefixed model IDs such as `codex/gpt-6.2-sol` and preserve the recorded IDs in usage reports.

## v0.1.13 - 2026-12-11

- Update the Standard API pricing snapshot with seven GPT-6 models and current GPT-5.6 Sol rates.
- Show the short-context and 30-minute cache-write assumptions in both tooltip languages.
- Verify that GPT-6.2 Sol usage produces a priced estimate in the status JSON.

## v0.1.12 - 2026-09-20

- Discover the Windows Codex desktop executable when TrafficMonitor's PATH does not contain Codex; share validated, update-aware resolution between quota and account-token queries.
- Record safe live-query failure categories in status JSON and diagnostic logs, and show local fallback warnings with the original quota timestamp in the tooltip.
- Complete the app-server initialization handshake and stop the child before closing its reader pipe to keep timeout cleanup bounded.
- Add regression coverage for missing PATH entries, desktop updates, invalid overrides, stale/fresh fallback, error privacy, real stdio startup, and tooltip rendering.
- Known limitation: live quota and account-token requests retain the existing 6-second timeout. Slow requests can still fall back to local data; the reason and original quota-record timestamp are now visible.

## v0.1.11 - 2026-08-24

- Added local, per-model daily Token attribution from `turn_context.model` and cumulative rollout `token_count` deltas.
- Added a Standard API text-token equivalent-cost estimate, including cached input and supported cache-write prices.
- Report price coverage instead of treating unknown models or unpublished cache-write prices as free.
- Show the top five local models and API-equivalent estimate in the TrafficMonitor tooltip; preserve the full model breakdown in the status JSON.
- Kept account-level daily usage and local model/cost data explicitly separate, and added regression plus real-install validation coverage.

## v0.1.10 - 2026-07-13

- Fixed the weekly quota being mislabeled as the 5-hour quota after Codex temporarily removed the 5-hour limit.
- Classify quota windows from `windowDurationMins` (300 minutes for 5-hour, 10080 minutes for weekly) instead of assuming fixed `primary` / `secondary` positions.
- Preserve positional compatibility for older session and log records without window-duration metadata.
- Added regression coverage and documentation for both the single weekly window and the traditional dual-window response.

## v0.1.9 - 2026-07-04

- Switched the default Today Token source to Codex app-server `account/usage/read`, using account-level daily buckets.
- Added a plugin setting to switch Today Token back to the local rollout-based `Input` / `Output` / `Cached` breakdown.
- Kept quota display as remaining percentage while reading app-server `account/rateLimits/read` used percentages.
- Hardened account daily token bucket fallback so future buckets are not shown as today.
- Updated status JSON documentation and tests for the new token source fields.
