#!/usr/bin/env bash
# Local security checks (there is no CI). Run from anywhere inside the repo:
#   scripts/security.sh [--android] [DIR]
# DIR defaults to the repository root (pass an exported tree to check it).
# Reports go to DIR/reports/security/ (git-ignored). Exit code != 0 if any
# check failed. Tools: gitleaks, semgrep, bandit, pip-audit, osv-scanner,
# trivy; with --android also Android lint and detekt (report only).
set -uo pipefail

ANDROID=0
[[ "${1:-}" == "--android" ]] && { ANDROID=1; shift; }
ROOT=${1:-$(git rev-parse --show-toplevel)}
cd "$ROOT" || exit 2
OUT=reports/security
mkdir -p "$OUT"

declare -a FAILED=()
run() {  # run <name> <command...>
  local name=$1; shift
  echo "== $name"
  if timeout 20m "$@" >"$OUT/$name.log" 2>&1; then
    echo "   ok"
  else
    echo "   FAIL (rc=$?) - $OUT/$name.log"
    FAILED+=("$name")
  fi
}

# 1. Secrets; values are never printed (--redact). Whole history in a git
#    checkout, files only in an exported tree.
if git rev-parse --is-inside-work-tree >/dev/null 2>&1 \
   && [ "$(git rev-parse --show-toplevel)" = "$(pwd -P)" ]; then
  run gitleaks gitleaks detect --source . --log-opts=--all --redact \
    --report-format json --report-path "$OUT/gitleaks.json"
else
  run gitleaks gitleaks dir . --redact \
    --report-format json --report-path "$OUT/gitleaks.json"
fi

# 2. SAST: explicit rule sets only, no telemetry. unsafe-usage is excluded:
#    first-party unsafe Rust is only the JNI boundary in oura-phone-core.
run semgrep semgrep scan --metrics=off --error --quiet \
  --config p/default --config p/owasp-top-ten --config p/kotlin \
  --config p/python --config p/dockerfile --config p/rust \
  --exclude-rule rust.lang.security.unsafe-usage.unsafe-usage \
  --json --output "$OUT/semgrep.json" .

run bandit bandit -q -ll -r serveur talk -x serveur/tests,talk/tests \
  -f json -o "$OUT/bandit.json"

# 3. Dependencies
run pip-audit pip-audit --strict --no-deps --disable-pip -r serveur/requirements.lock \
  -f json -o "$OUT/pip-audit.json"

run osv-scanner osv-scanner scan source --format json --output "$OUT/osv.json" \
  --lockfile phone/core/Cargo.lock --lockfile requirements.txt:serveur/requirements.lock

# 4. Vulnerabilities and misconfiguration (Dockerfile, gradle, lock files)
run trivy trivy fs --quiet --scanners vuln,misconfig --exit-code 1 \
  --severity HIGH,CRITICAL \
  --skip-dirs phone/core/target --skip-dirs phone/scanner/app/build --skip-dirs reports \
  --format json --output "$OUT/trivy.json" .

# 5. Android (slow, only with --android)
if (( ANDROID )); then
  export JAVA_HOME=${JAVA_HOME:-$HOME/.local/opt/jdk} ANDROID_HOME=${ANDROID_HOME:-$HOME/Android/sdk}
  run android-lint bash -c 'cd phone/scanner && timeout 40m ./gradlew --no-daemon -q lintRelease'
  cp -f phone/scanner/app/build/reports/lint-results-release.* "$OUT/" 2>/dev/null || true
  # detekt: report only, style debt does not fail the run
  if command -v detekt-cli >/dev/null; then
    detekt-cli --input phone/scanner/app/src/main --build-upon-default-config \
      --report "sarif:$OUT/detekt.sarif" >"$OUT/detekt.log" 2>&1 \
      && echo "== detekt: ok" \
      || echo "== detekt: $(grep -c '' "$OUT/detekt.log") lines of remarks - $OUT/detekt.log (report only)"
  fi
fi

echo
if (( ${#FAILED[@]} )); then
  echo "Failed: ${FAILED[*]}"
  exit 1
fi
echo "All checks passed"
