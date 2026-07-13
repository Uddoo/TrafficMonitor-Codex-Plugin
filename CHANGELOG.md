# Changelog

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
