# Architecture

Lord of Oura Ring has three parts: an Android app that talks to the ring over
Bluetooth, a small web server that stores and analyses the data, and optional
host-side helpers (reports, image cards, notifications, voice mode) that hand
the results to a personal assistant.

```
 Oura Ring ──BLE──▶ Android app ──HTTPS──▶ oura-web (Docker) ──▶ data/oura.db
                    (Kotlin + Rust core)     │                     │
                                             │   derive_night ◀────┘
                                             │        │
                                             │        ▼
                                             │   data/derived.db
                                             ▼        │
                     dashboard, /history ◀── API ◀────┤
                                                      ▼
                    bin/oura ru.report, bin/oura-card, bin/oura-notify
                                                      │
                                                      ▼
                                   your assistant (chat, tmux session, …)
```

## Phone app (`phone/`)

- `phone/core/` — Rust workspace. `oura-phone-core` is a small FFI layer over
  three crates vendored from the upstream `open_oura` project
  (`oura-protocol`, `oura-link`, `oura-store`). It speaks the ring protocol:
  authentication, history sync cursor, event decoding. It is built for
  `aarch64` and packed into the app as a JNI library.
- `phone/scanner/` — Kotlin app (`io.github.paindespik.ourascan`, the package
  name of the upstream fork). Kotlin owns the Bluetooth GATT connection and
  pumps packets between the ring and the Rust core:
  - BLE and keys: `OuraGatt`, `KeyStore`, `Core`;
  - background sync every 15 minutes: `OuraWorker`, `Pusher` (ring events,
    phone step counter, screen-on intervals);
  - screens: the Glass main screen (`GlassActivity`, `GlassView`), `Today`,
    `Recovery` (guided audio, `RecoveryPlayerService`), evening diary
    (`DiaryActivity`, `DiaryAlert`), voice mode (`TalkActivity`, `Figure8`),
    `Checks`, `ServerPrefs`;
  - helpers: `StepCounter`/`StepSensor`, `ScreenIntervals`, `BatteryAlert`,
    `DbShare`.

The app keeps the ring key and the server token in Android storage. It sends
only to the server address you enter; plain `http://` is allowed only on the
home network, and release builds can pin the TLS roots of your server (see
[SETUP](SETUP.md)).

## Server (`serveur/`)

`serveur/oura_web.py` is a FastAPI app (one process, one container,
`deploy/compose.yml`). The directory name and some identifiers are French
because they come from the upstream project.

Phone endpoints (Bearer token `OURA_PHONE_TOKEN`, checked with
`hmac.compare_digest`):

| Endpoint | What it does |
|---|---|
| `POST /ingest/events` | raw ring events; duplicates are dropped by `UNIQUE(serial, tag, ring_timestamp, body)` |
| `POST /ingest/phone` | phone steps and screen-on intervals |
| `POST /ingest/diary` | evening diary answers |
| `GET /ingest/today`, `POST /ingest/refresh` | data for the Today screen |
| `GET /ingest/stress` | stress of one day |
| `POST /ingest/activity/label`, `/ingest/settings`, `/ingest/food/*`, `POST /ingest/body` | activity labels and goal; food marks and plan; weight and body composition |
| `GET /ingest/alerts` | notifications for the app |
| `POST /ingest/dictate` | speech to text for the diary field |
| `POST /ingest/applog` | app log, sent only when you tap the button in settings (1 MiB limit) |
| `GET /ingest/recovery/{id}`, `GET /ingest/voice/{id}` | audio tracks and voice briefings |
| `WS /ingest/talk` | voice mode: 16 kHz PCM from the phone, replies back |

Browser pages (behind the reverse-proxy password): the dashboard `/` with its
`/api/*` JSON, `/history`, `/upload` (Oura export import), `/talk` (voice-mode
log).

Analysis:

- `serveur/derive_night.py` — builds nights from ring events: bedtime period,
  30-second sleep staging, sleep and readiness scores, an optional LLM briefing
  (`OURA_LLM_URL`, `OURA_LLM_MODEL`). Run by `bin/oura-derive.sh` from cron.
- `serveur/ru/` — the newer modules (the folder name is historical; texts are
  English or Russian by `OURA_LANG`):

| Module | Role |
|---|---|
| `schema` | creates missing tables and columns on start |
| `scores`, `illness` | scores, personal norms (median of 60 past nights), illness alert |
| `stress`, `stress_calib` | daytime stress from heart rate and HRV |
| `steps_calib` | ring steps calibrated against the phone step counter |
| `report` | `night`, `week`, `correlate` reports as JSON and text |
| `factors`, `diary` | evening factors (caffeine, workout, …) |
| `activity` | activity points, weekly goal, labelled stretches |
| `food` | weight trend, goal line, treats, rules, body composition |
| `alerts` | notification feed for the app |
| `dictate`, `applog` | diary dictation, app logs |
| `import_oura` | import of the official Oura data export, without duplicates |
| `infographic` | data for the day and week image cards |
| `notify` | what to tell the assistant now: night ready, diary note, stress, break (`pending` / `sent`) |
| `recovery`, `voice` | audio tracks and spoken briefings for the app |
| `talk_relay`, `talk_log` | voice mode relay and its 30-day log |
| `app_today`, `history`, `upload`, `ingest_phone`, `i18n` | endpoints and texts |

## Storage (`data/`)

| Path | Content |
|---|---|
| `data/oura.db` | SQLite: raw ring events, phone data, diary factors |
| `data/derived.db` | SQLite: nights, scores, norms, sent-event log |
| `data/inbox/`, `data/imports/` | uploaded Oura exports |
| `data/recovery/` | audio tracks and `tracks.json` |
| `data/talk/` | voice-mode socket and log |
| `data/applog/` | the last 30 app logs |

Nothing leaves the server except the optional LLM and speech-recognition calls
you configure yourself.

## Host helpers (`bin/`, `talk/`, `examples/`)

- `bin/oura` — runs a server module inside the container
  (`bin/oura ru.report night`).
- `bin/oura-derive.sh` — cron job: derive new nights (`derive_night`).
- `bin/oura-card` — renders the day or week card to PNG with a headless Chrome.
- `bin/oura-notify` — cron job: takes one pending event, pipes its text to
  `$OURA_NOTIFY_CMD` and marks it sent on success. Ready commands:
  `examples/notify/telegram.sh`, `examples/notify/claude-tmux.sh`.
- `bin/oura-voice`, `bin/oura-say` — put a spoken message into the app or the
  live voice-mode call.
- `talk/` — `oura-talkd`, the host daemon of voice mode: voice-activity
  detection, speech recognition through `OURA_STT_URL`, hands the phrase to a
  tmux session (`bin/oura-talk-inject`) and speaks the answer with Silero TTS.
  Unit file: `systemd/pc-user/oura-talkd.service`.
- `systemd/serveur/` and `scripts/` — the upstream way to run the server
  without Docker; kept for reference.

## Data flow, one night

1. The ring records the night. In the morning the app syncs (every 15 minutes
   in the background or on demand) and posts new events to `/ingest/events`.
2. Cron runs `bin/oura-derive.sh`: `derive_night` builds the night in
   `derived.db`.
3. Every few minutes `bin/oura-notify` asks `ru.notify` what is pending,
   finds “night ready” and hands it to your assistant, which runs
   `bin/oura ru.report night` and writes the morning summary.
4. The dashboard, `/history` and the app's Today screen read the same data.
