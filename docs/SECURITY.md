# Security

This project runs on your own server and talks to your own phone. There is no
CI with security scanning, so the checks run locally with one script.

## Reporting a problem

Write to cto@alternate.digital, or use GitHub's private vulnerability
reporting if it is enabled for the repository. Please do not put exploit
details in a public issue.

## Running the checks

```bash
scripts/security.sh              # the repository (gitleaks over the whole history)
scripts/security.sh /path/tree   # an exported tree (gitleaks over files only)
scripts/security.sh --android    # plus Android lint and detekt (slow)
```

Reports go to `reports/security/` (git-ignored). The script exits non-zero if
any check fails and prints `All checks passed` otherwise.

| Tool | What it checks | Settings |
|------|----------------|----------|
| gitleaks | secrets in files and git history | `--redact`, values are never printed |
| semgrep | SAST | rule sets `p/default p/owasp-top-ten p/kotlin p/python p/dockerfile p/rust`, `--metrics=off`, never `--config auto` |
| bandit | Python SAST | `-ll` (medium and up), `serveur` and `talk` without tests |
| pip-audit | Python dependencies | `serveur/requirements.lock`, `--strict` |
| osv-scanner | Cargo and Python lock files | `phone/core/Cargo.lock`, `serveur/requirements.lock` |
| trivy fs | vulnerabilities and misconfiguration | HIGH and CRITICAL only |
| Android lint, detekt | Kotlin app | `--android`; detekt is report only |

Needed on `PATH`: `gitleaks`, `semgrep`, `bandit`, `pip-audit`, `osv-scanner`,
`trivy`; for `--android` also a JDK 17+ and the Android SDK.

## Result for v1.0.0

All checks pass on the release tree, Android lint included; detekt gives style
remarks only. Lint first reported 19 `MissingPermission` errors on Bluetooth
calls in `OuraGatt.kt` and `OuraWorker.kt`. They are suppressed in the code with
a reason: without the permission the ring is not found and no connection starts.

## Result for v0.13.1

gitleaks, semgrep, bandit, pip-audit, osv-scanner and trivy pass on the release
tree. New since v0.9.0: the app reads weight, body fat and lean mass from
Health Connect after you grant access, and sends its log to your server only
when you tap "Send log". Android lint and detekt were not re-run.

## Result for v0.9.0

All checks pass on the release tree. What was changed on the way:

- **rusqlite 0.31 → 0.43** in `phone/core` (vendored `oura-store`): the old
  `libsqlite3-sys` 0.28 bundles an SQLite version the dependency scanners flag
  as vulnerable; 0.40 bundles a fixed one.
- **Forgejo workflow**: `github.*` context values are passed to `run:` steps
  through `env:` instead of being expanded inside the shell script
  (script injection through branch or repository names).
- SHA-1 calls that only build cache keys are marked `usedforsecurity=False`.

### Excluded rule

`rust.lang.security.unsafe-usage.unsafe-usage` is excluded for the whole run.
The only first-party `unsafe` Rust is the JNI boundary of `oura-phone-core`,
which cannot be written without it; the rule would flag every JNI function.

### Suppressed findings

Each suppression is on the line itself (`# nosec BXXX # reason` for bandit,
`nosemgrep: <rule id>` with a reason on the line above for semgrep).

| Rule | Where | Why it is not a problem |
|------|-------|-------------------------|
| formatted SQL (bandit B608, semgrep formatted-sql-query, sqlalchemy raw query) | `serveur/` | table and column names are constants from the code; all values are bound parameters |
| dynamic urllib (bandit B310, semgrep) | `serveur/derive_night.py` | the URL comes from operator configuration (`LLM_URL`), not from a request |
| SHA-1 | `serveur/derive_night.py`, `serveur/oura_web.py` | cache keys, not a security primitive |
| insecure file permissions | `talk/talkd.py` | `0o700`, owner only — stricter than the default |
| insecure Object.assign | `infographic/card.js` | merges a deep copy of the card config, no request input |
| unsanitized `insertAdjacentHTML` | `serveur/static/app.js` | every string goes through `esc()`; colors are code constants |
| missing integrity | `serveur/static/index.html` | same-origin stylesheet, SRI adds nothing |
| exported activity | `AndroidManifest.xml` | the launcher activity has to be exported |
| Host header used | `systemd/serveur/nginx-oura.conf` | `server_name` is fixed, so the Host header is one of our names |

## Manual review

Done by hand for the release, in addition to the tools.

- **Ingest token.** Every `/ingest/*` route checks `X-Oura-Token` with
  `hmac.compare_digest` before reading the body. No token configured on the
  server → `503`; missing or wrong token → `401`. The token is not logged.
- **Uploads and downloads.** Voice files and recovery tracks are served by id:
  the id is matched against `^[a-z0-9-]{1,32}$` (or is an integer from the
  database) and looked up in the index, so a path is never built from request
  text. The request body size is limited by the reverse proxy, not by the app:
  the nginx example sets `client_max_body_size 32m`. If you put the server
  behind another proxy, set a limit there too.
- **SQL.** No query is built from request values; see the suppressions above.
- **Docker.** The image runs as user `oura` (uid 1000); compose publishes the
  port on `127.0.0.1` only, so the server is reachable through your reverse
  proxy with TLS.
- **Android.** Exported: the launcher activity and the boot receiver, which
  ignores everything except `BOOT_COMPLETED`. The FileProvider is not exported.
  `network_security_config.xml` is generated at build time from `OURA_SERVER`:
  for an https server, cleartext is off and the Let's Encrypt roots are pinned
  until 2027-12-01 (`OURA_PIN_LETSENCRYPT=0` turns the pins off).
- **Server address in the app.** Only `http` and `https` with a host are
  accepted. A plain `http` address outside the home network shows a warning,
  because the token would travel unencrypted. With target SDK 36 Android blocks
  cleartext by default, so a plain `http` server works only if you add it to
  the network security config yourself — use https.

## Android lint and detekt (v0.9.0)

Both are report only; the results of the release run:

- **lint `NewApi`** — fixed: the `RuntimeShader` calls in `GlassView` are
  guarded by `SDK_INT >= 33`; on Android 12 the view falls back to a gradient.
- **lint `MissingPermission`** (19 errors, `OuraGatt`, `OuraWorker`) — left as
  is. The Bluetooth permissions are requested by the activities before the
  first sync, and the background worker calls the BLE API inside
  `runCatching`, so a revoked permission ends the sync with a logged failure
  instead of a crash. Lint cannot follow that check across classes.
- **lint warnings** (29) — allocations in `onDraw`, locked orientation,
  newer dependency versions, touch accessibility, locale; none is a security
  issue.
- **detekt** — about 1040 style findings, mostly `MagicNumber` (823) and
  `MaxLineLength` (87) in the drawing code; 11 `TooGenericExceptionCaught` and
  3 `SwallowedException` are deliberate: a failed BLE or network step is
  logged and retried on the next sync.
