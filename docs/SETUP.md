# Setup

This guide takes you from an empty Linux server to a phone that uploads every
night. The short version is in the [README](../README.md#quick-start).

## 1. Server

Requirements: a Linux host with Docker (compose v2), a domain name and a
reverse proxy with TLS. The examples use Caddy.

```sh
git clone https://github.com/alternate-digital/lord-of-oura-ring.git
cd lord-of-oura-ring
cp deploy/.env.example deploy/.env
openssl rand -hex 32          # paste as OURA_PHONE_TOKEN in deploy/.env
docker compose -f deploy/compose.yml up -d --build
```

The container is called `oura-web`, listens on `127.0.0.1:8091` only and keeps
everything in `./data` (mounted as `/data`):

| Path | What |
|------|------|
| `data/oura.db` | raw ring events uploaded by the phone |
| `data/derived.db` | nights, scores, norms, imported history, factors |
| `data/inbox/` | data archives shared from the app |
| `data/imports/` | Oura export archives uploaded through `/upload` |
| `data/recovery/` | your Recovery tracks (see below) |

Back up `data/` — it is the only state.

### Reverse proxy

Copy `deploy/Caddyfile.example` into your Caddy config, change the host name
and the password hash (`caddy hash-password`). `/ingest/*` is open to the
phone and protected by the `X-Oura-Token` header; everything else (dashboard,
history, `/upload`, `/api/*`) must stay behind your own login.

### Environment (`deploy/.env`)

| Variable | Default | Meaning |
|----------|---------|---------|
| `OURA_PHONE_TOKEN` | — (required) | shared secret of the phone app, sent as `X-Oura-Token` |
| `TZ` | `UTC` | time zone of your days and reports |
| `OURA_LANG` | `en` | language of reports and server texts (`en`, `ru`) |
| `OURA_LLM_URL` | empty | optional OpenAI-compatible endpoint for the night briefing |
| `OURA_LLM_MODEL`, `OURA_LLM_MODEL_FALLBACK` | empty | model names for that endpoint |
| `OURA_STT_URL` | `http://stt:8000` | speech recognition service for voice mode (see below) |

`OURA_RAW_DB`, `OURA_DERIVED_DB` and `OURA_INBOX` are set by `compose.yml`;
change them only if you run the server without Docker.

### Scheduled jobs (host cron)

Nights are derived from raw events by `bin/oura-derive.sh` (it skips quietly
while there is no data yet). Times are UTC:

```cron
35 2 * * *       /path/to/repo/bin/oura-derive.sh
*/30 3-20 * * *  /path/to/repo/bin/oura-derive.sh
```

Log: `~/.local/state/oura-derive.log`. Set `OURA_CONTAINER` if you renamed
the container.

To deliver events to an assistant or a chat, add `bin/oura-notify` — see
[ASSISTANT.md](ASSISTANT.md).

### Command line

`bin/oura <module> …` runs a server module inside the container:

```sh
bin/oura ru.report night        # last night as JSON + text
bin/oura ru.report week
bin/oura ru.report correlate
bin/oura-card day|week|stress   # PNG card, prints its path (needs Chrome on the host)
```

`bin/oura-card` renders with headless Chrome, expected at `~/.local/bin/chrome`
(a symlink or wrapper is fine), with network access disabled; exit code 3 means there is not enough data.

## 2. Phone app

Android 12 or newer, arm64. Install the APK from
[Releases](https://github.com/alternate-digital/lord-of-oura-ring/releases) or
build it (README → Building from source).

1. **Factory-reset the ring** (see Oura support). After the reset the ring
   no longer works with the official app until you pair it there again.
2. In this app: menu → **Pair the ring (after reset)**. The app writes a new
   random 16-byte key to the ring and keeps it only on the phone.
3. Menu → **Server: address and token**: `https://your.domain` and the value
   of `OURA_PHONE_TOKEN`. **Check** must say OK; then **Save**.
4. Menu → **Enable sync every 15 min**. **Sync now** uploads immediately.
5. Allow notifications if you want the 21:30 evening diary reminder.

Plain `http://` works only for addresses in your home network (the app warns
otherwise). Builds made with `OURA_SERVER=https://…` in
`phone/scanner/secrets.properties` accept only HTTPS for that host and pin the
Let's Encrypt roots (ISRG Root X1, X2, YE); set `OURA_PIN_LETSENCRYPT=0` if
your certificate comes from another CA.

## 3. Optional features

### Import your Oura history

1. In the official Oura app or website, request your data export and download
   the zip.
2. Open `https://your.domain/upload` (behind your login) and upload it; it
   lands in `data/imports/`.
3. `bin/oura ru.import_oura /data/imports/<file>.zip --since 2025-01-01`

Only files under `App Data/` from a fixed list are read (sleep, readiness,
activity), straight from the zip with size limits. Re-importing does not
create duplicates. Imported nights feed the norms (median of the last 60
nights) and the correlations, and appear at `/history`.

### Recovery tracks

Put MP3 files into `data/recovery/` with a `tracks.json` next to them:

```json
[
  {"id": "nidra-20", "title": "Yoga nidra", "subtitle": "20 min",
   "file": "nidra-20.mp3", "duration_s": 1200, "size": 19200000,
   "sha256": "<sha256 of the file>"}
]
```

`id` matches `^[a-z0-9-]{1,32}$`, `file` matches `^[A-Za-z0-9._-]{1,64}\.mp3$`.
The app downloads each track once (checking size and SHA-256) and plays it
offline.

### Voice mode (experimental, Russian only)

The phone streams 16 kHz mono PCM over a WebSocket to `/ingest/talk`. The
server cuts phrases with a VAD and posts each to `$OURA_STT_URL/recognize`
(raw PCM body, JSON answer `{"text": "…"}`), then hands the text to the host
daemon `talk/talkd.py` over the Unix socket `data/talk/talkd.sock`. The daemon
types the phrase into your assistant's tmux session and speaks the answers
with Silero TTS (`OURA_TTS_MODEL`). Your assistant answers with `bin/oura-say`.

| Variable (daemon) | Default | Meaning |
|-------------------|---------|---------|
| `OURA_TALK_SOCK` | `data/talk/talkd.sock` | socket shared with the container |
| `OURA_TALK_LOG` | `data/talk/log.jsonl` | 30-day conversation log (mode 600) |
| `OURA_TALK_BUSY_TEXT` | Russian "assistant is busy" | said once when the assistant is busy |
| `OURA_TALK_SESSION` | `claude-tg` | tmux session to type into |
| `OURA_TTS_MODEL` | `~/.local/share/tts/v5_ru.pt` | Silero v5 model |

A unit file is in `systemd/pc-user/oura-talkd.service`; adjust the paths to
your Python environment (it needs `torch`).

## 4. Updating

```sh
git pull
docker compose -f deploy/compose.yml up -d --build
```

Missing tables and columns are created on start; your data is kept. Install the new APK over the old
one; the ring key and settings are kept.
