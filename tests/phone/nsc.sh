#!/usr/bin/env bash
# tests/phone/nsc.sh — the network security config is generated from OURA_SERVER:
# an https host gets TLS-only + Let's Encrypt root pins; OURA_PIN_LETSENCRYPT=0
# drops the pins; an empty server gets no domain-config at all.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT/phone/scanner"
[ -f secrets.properties ] && { echo "skip: secrets.properties overrides env" >&2; exit 0; }
export JAVA_HOME="${JAVA_HOME:-$HOME/.local/opt/jdk}" ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/sdk}"
OUT=app/build/generated/nsc/xml/network_security_config.xml
fail=0
gen() { env "$@" ./gradlew -q --no-daemon :app:generateNetworkSecurityConfig >/dev/null; }
check() { if grep -q -- "$2" "$OUT"; then echo "ok  $1"; else echo "FAIL $1: no '$2'"; fail=1; fi; }
nocheck() { if grep -q -- "$2" "$OUT"; then echo "FAIL $1: has '$2'"; fail=1; else echo "ok  $1"; fi; }

gen OURA_SERVER=https://ring.example.org/oura
check "host from OURA_SERVER" '<domain includeSubdomains="false">ring.example.org</domain>'
check "cleartext off" 'cleartextTrafficPermitted="false"'
check "ISRG X1 pin" 'C5+lpZ7tcVwmwQIMcRtPbsQtWLABXhQzejna0wHFr8M='
check "expiration" 'expiration="2027-12-01"'

gen OURA_SERVER=https://ring.example.org/oura OURA_PIN_LETSENCRYPT=0
check "host without pins" '<domain includeSubdomains="false">ring.example.org</domain>'
nocheck "pins off" '<pin-set'

gen OURA_SERVER=
nocheck "no server, no domain" '<domain'
check "still a config" '<network-security-config'
exit $fail
