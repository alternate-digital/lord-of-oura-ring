# Changelog

## 0.9.0 — first public release

Forked from the upstream `retro-ingenieurie-oura-ring` project (ring protocol,
Rust core, original dashboard). Everything below is new in this fork.

### Phone app (0.10-diary)

- Glass main screen: sleep, readiness, heart rate, HRV, stress and activity at
  a glance, with floating cards for voice briefings and ring battery.
- Today screen: hypnogram, daytime stress and heart rate with exact event
  times, plan for the day, last 7 nights.
- Background sync every 15 minutes; ring pairing after factory reset.
- Phone step counter and screen-on intervals sent to the server.
- Evening diary: notification at 21:30, short questionnaire and a free
  “Anything else?” field.
- Recovery: guided audio tracks (meditation, yoga nidra) with a player.
- Voice mode (“figure eight”): live voice conversation with your assistant
  through the server.
- Server settings screen with a connection check; warning for plain `http://`
  outside the home network; optional TLS root pinning in release builds.

### Server

- Docker deployment (`deploy/compose.yml`), dashboard under a path prefix,
  reverse-proxy example.
- Sleep and readiness scores, personal norms from 60 past nights, illness
  alert.
- Daytime stress from heart rate and HRV; break and meditation hints.
- Ring steps calibrated against the phone step counter.
- Reports: night, week and correlations (late bedtime, evening workout,
  meditation, busy day, few steps) as JSON and text.
- Import of the official Oura data export without duplicates; `/history` page.
- Day and week image cards (`bin/oura-card`).
- Event delivery to an assistant or chat (`bin/oura-notify`, examples for
  Telegram and a tmux session).
- Optional LLM briefing and speech recognition through your own endpoints.
- English and Russian texts (`OURA_LANG`).

### Fixes to upstream code

- `/ingest/events` created no `events` table on a fresh database and answered
  500; the table and its indexes are now created on first use.
- Dashboard requests work under a path prefix (relative URLs).
