# Changelog

## [Unreleased]

## [0.2.2] - 2026-12-19

- Show the installed version with `--version` and report it to Codex; both had stayed at 0.1.4 since 0.2.0.

## [0.2.1] - 2026-12-19

- Repeat the renewal of an expired Claude Code token up to two more times, three seconds apart, when `claude plugin list` ran cleanly but renewed nothing, instead of showing an error until the next check five minutes later.
- Say in the error why the token could not be renewed: `claude` not found, not started, timed out, failed with an exit status, or ran without renewing.

## [0.2.0] - 2026-11-01

- Renew an expired Claude Code access token automatically: the Claude provider lets Claude Code refresh its own login (`claude plugin list`, no model call) and retries once, instead of stopping with "access token has expired".

## 0.1.4 — 2026-09-27

- Replace the live footer timestamp with a seconds countdown to the next scheduled provider check.

## 0.1.3 — 2026-09-27

- Poll Claude every five minutes by default, while Cursor and Codex remain at 20 seconds; add `--claude-interval` for a separate override.
- Show paused-provider status during rate-limit backoff and update retry countdowns without extra API calls.
- Remove duplicate, stale retry durations from HTTP error messages.

## 0.1.2 — 2026-09-27

- Make `agent-usage-pace` the canonical command in help, documentation, provider client identification, and local wrappers.
- Rename the Python package to `agent_usage_pace`; retain `usage-pace` only as a compatibility entry point.

## 0.1.1 — 2026-09-27

- Add `agent-usage-pace` as an executable alias so the project name is discoverable through shell command completion.

## 0.1.0 — 2026-09-27

- Combine Cursor, Claude Code, and Codex usage tracking under `usage-pace`.
- Share pace calculations, progress bars, live refresh, and versioned JSON output.
- Add a combined view with independent provider refresh and error handling.
- Retain the three original command names as installed shortcuts.
- Refresh every 20 seconds by default and respect provider rate-limit backoff.
