# Changelog

## 1.0.0

First stable version: runs reliably in daily use on an Oura Ring 4, automated
tests pass. Tried with one ring and one Android 15 phone; other ring models and
phones are untested.

No functional changes since 0.13.1; see that section for what is new.

## 0.13.1

### Phone app

- Activity: weekly points against your own goal, an Activity bubble, active
  stretches with labels (house, walk, workout, other), a nudge to move.
- Food and weight: goal line and zone, weekly treats, guests, your own
  "if … then …" rules, streaks. Off until you set a goal in settings.
- Health Connect: reads weight, body fat and lean mass (30 days once, then the
  last 48 hours). Needs your permission; nothing else is read.
- Stress by day: browse previous days with arrows.
- Sleep bubble shows sleep phases; a Ring bubble shows battery, the last ring
  data and the last server sync.
- Notifications through your own server: morning review, stress and break
  hints, activity, evening diary.
- The evening diary reminder now comes at 19:04 instead of 21:30.
- Diary: "none" for caffeine, dictation of the free text field (Russian only,
  needs the speech service), the field stays above the keyboard.
- Heart rate during movement: the app turns on the ring's exercise heart rate
  and real steps modes.
- Settings: bubble background opacity and color, new buttons and font.
- "Send log" button: the app log goes to your own server, only when you tap it.
- Fixed: empty server settings are filled from the build defaults on start.

### Server

- New modules: activity points, food and body composition, notification feed,
  diary dictation, app logs.
- The morning review waits until the ring has sent at least 20 minutes of data
  after waking, and is updated if sleep turned out longer.
- One bad screen interval no longer rejects the whole phone upload.
- Voice mode: longer pause before a phrase ends, adjustable volume
  (`OURA_TALK_GAIN`), music pauses during a conversation.

### Upgrade from 0.9.0

Rebuild the server first (`docker compose -f deploy/compose.yml up -d --build`),
then install the APK over the old one. Missing tables are created on start.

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
