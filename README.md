# Lord of Oura Ring

Use your Oura ring without the Oura app and without a subscription.
An Android app reads the ring over Bluetooth, your own server turns the raw
data into sleep, readiness, stress and activity, and nothing leaves the
machines you control.

**Status: 1.0.0, stable.** Runs reliably in daily use on an Oura Ring 4,
automated tests pass. Other ring models are untested.

**Why.** The point of this project is to give AI full access to everything
collected about you: ring data, sleep and activity history, diary factors,
notes — all in one place. With the whole picture, your assistant can run a
meta-analysis across sources, give real wellness advice instead of generic
tips, and help you get better day by day.

> Unofficial, independent project. Not affiliated with, endorsed by or
> supported by Oura Health Oy. "Oura" is their trademark. This is not a
> medical device; see [Disclaimer](#disclaimer).

## How it differs from the Oura app

| | Oura app | Lord of Oura Ring |
|---|---|---|
| Subscription | needed for most scores | none |
| Where data lives | Oura cloud | your phone and your server |
| Account | Oura account | none |
| Scores | Oura's own algorithms | open re-implementations, estimates (see [ARCHITECTURE](docs/ARCHITECTURE.md)) |
| Extras | — | your own recovery tracks, history import, infographics, an optional AI assistant hook |

The ring stays the same; only the software around it changes. Pairing the
ring with this app means a new key, so the ring stops talking to the
official app until you pair it there again.

## Features

- **Glass screen** — one screen with the ring's state: last night, readiness,
  heart rate and HRV against your own norm, steps, stress, battery.
- **Sleep** — bedtime, wake time, stages, awakenings, sleep score and
  readiness (estimates modelled on Oura's published contributors).
- **Stress and heart rate** — daytime stress from heart rate against your
  resting norm, in 5-minute windows.
- **Steps and activity** — steps, light / medium / high activity minutes, and
  weekly activity points against your own goal. Active stretches can be
  labelled (house, walk, workout, other).
- **Food and weight** (off until you set a goal) — weight trend against your
  goal line, a weekly allowance of treats, your own "if … then …" rules and
  evening hints. Weight, body fat and lean mass can come from Health Connect,
  so any scale that writes there works.
- **Recovery tab** — your own audio tracks (for example yoga nidra) served by
  your server, downloaded once and played offline.
- **Reports** — morning night summary, 17:00 steps check, weekly review and
  correlations (late bedtime, evening workout, meditation, busy day, few
  steps) as JSON and text: `bin/oura ru.report night|week|correlate`.
- **Infographics** — day, week and stress cards rendered to PNG by headless
  Chrome without network access (`bin/oura-card`).
- **History import** — bring your past nights from the official Oura data
  export (`data.zip`) so norms and correlations start with months of history.
- **Evening diary** — a short questionnaire in the app (last caffeine,
  meditation, mental load, alcohol, late dinner, workout, walk and a free
  "Anything else?" field) stored as factors for the correlations.
- **App notifications** — morning review ready, time to move, stress and break
  hints, evening diary; delivered by your server, no push service involved.
- **Voice mode (experimental)** — talk to an assistant through the phone.
  Speech recognition and synthesis currently support Russian only.
- **Assistant hook** — the server can hand events (night ready, stress, diary
  note) to any command you choose: a Telegram bot, a tmux session with an AI
  assistant, a shell script. See [docs/ASSISTANT.md](docs/ASSISTANT.md).
- **Languages** — app in English and Russian (System / English / Русский);
  server reports in English or Russian (`OURA_LANG`).

## Quick start

You need: an Android phone (Android 12+, arm64), an Oura ring, a Linux
server with Docker, and a domain name for HTTPS.

1. **Server**

   ```sh
   git clone https://github.com/alternate-digital/lord-of-oura-ring.git
   cd lord-of-oura-ring
   cp deploy/.env.example deploy/.env
   openssl rand -hex 32          # put this value into OURA_PHONE_TOKEN in deploy/.env
   docker compose -f deploy/compose.yml up -d --build
   ```

   The server listens on `127.0.0.1:8091` only. Put a reverse proxy with TLS
   in front of it — [deploy/Caddyfile.example](deploy/Caddyfile.example) is a
   ready Caddy config: `/ingest/*` is protected by the phone token, everything
   else by a password.

   Add the nightly derivation to the host's crontab (times in UTC):

   ```cron
   35 2 * * *       /path/to/lord-of-oura-ring/bin/oura-derive.sh
   */30 3-20 * * *  /path/to/lord-of-oura-ring/bin/oura-derive.sh
   ```

2. **App** — install the APK from
   [Releases](https://github.com/alternate-digital/lord-of-oura-ring/releases)
   (or [build it yourself](#building-from-source)).

3. **Pair the ring** — factory-reset the ring (see Oura support for how),
   then in this app open the menu → **Pair the ring (after reset)**. The app generates a new 16-byte
   key and keeps it on the phone.

4. **Connect the server** — menu → **Server: address and token**: enter
   `https://your.domain` and the same token as `OURA_PHONE_TOKEN`, tap
   **Check**, then **Save**.

5. Tap **Sync now**. After the first night on the ring the server derives
   sleep and readiness; the **Today** tab shows them.

Without a server the app still syncs the ring into the phone's own database
and shows the raw state, but the scores, reports and recovery tracks need
the server.

Full setup, all environment variables, history import and recovery tracks:
[docs/SETUP.md](docs/SETUP.md).

## Building from source

- **Server** — `docker compose -f deploy/compose.yml build`; tests:
  `cd serveur && python -m unittest discover -s tests`.
- **App** — Rust core + Android app:
  1. `rustup target add aarch64-linux-android`, Android NDK r27+
     (`ANDROID_NDK`), JDK 21 and the Android SDK (or Docker).
  2. `cp phone/scanner/secrets.properties.example phone/scanner/secrets.properties`
     — every value there is optional; the server address and token are set
     in the app.
  3. `./phone/build.sh` → `phone/scanner/app/build/outputs/apk/debug/app-debug.apk`.

  If you set `OURA_SERVER=https://…` in `secrets.properties`, the build
  restricts that host to HTTPS and pins the Let's Encrypt roots (ISRG Root
  X1, X2, YE); `OURA_PIN_LETSENCRYPT=0` keeps HTTPS but drops the pins if
  your server uses another CA (see [SETUP](docs/SETUP.md)).

## Security

- **Your data stays with you.** The app talks only to the ring and to the
  server you configured. No analytics, no third-party SDKs.
- **Phone token.** Every upload carries the `X-Oura-Token` header; the
  server compares it in constant time with `OURA_PHONE_TOKEN`. Use a long
  random value and keep it out of git (`deploy/.env` is ignored).
- **HTTPS.** Use TLS in front of the server. The app warns about plain
  `http://` outside your home network; builds made with `OURA_SERVER`
  pin the Let's Encrypt roots for that host. The dashboard and
  everything outside `/ingest/` should sit behind a password
  (see the Caddy example).
- **Untrusted input.** History archives are read from the zip without
  extracting to disk, from a whitelist of files with size limits.
- Found a vulnerability? Please open a private security advisory on GitHub
  or write to cto@alternate.digital rather than opening a public issue.

## Contact

Questions, ideas and feedback: write to
cpo@alternate.digital (product) or cto@alternate.digital (technical and security).

## Limitations

- Tested daily on an **Oura Ring 4** with an arm64 Android phone (Android 12+
  required). The original upstream project targeted newer rings as well; other generations
  are untested by us and may not work.
- Scores are **estimates**. They follow Oura's published contributors and
  weights but are not Oura's algorithms, and they will differ from the
  official app.
- Sleep staging is a heuristic on 30-second epochs, not a clinical
  hypnogram.
- Voice mode supports Russian only (GigaAM recognition, Silero synthesis).
- No iOS app.
- Comments in the code are partly in French (upstream) and Russian; the
  public interfaces, docs and UI are in English.

## Disclaimer

This software is provided "as is", without warranty of any kind (see
[LICENSE](LICENSE)). It is not a medical device and is not intended to
diagnose, treat or prevent any condition. Do not make health decisions based
on it; talk to a doctor. Using it may void your ring's warranty or break its
pairing with the official app. You use it at your own risk.

## Acknowledgements

- paindespik and contributors, upstream project `retro-ingenieurie-oura-ring`
  — the original project this one is forked from: the BLE protocol work, the open_oura bridge, the first
  server and derivation code ([docs/README-fr.md](docs/README-fr.md) is the
  upstream README).
- open_oura by Thomas Marchand — Python library for the ring's protocol.
- AntV Infographic, Comfortaa font and others — see [NOTICE.md](NOTICE.md).

## License

MIT — see [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md) for third-party
components.
