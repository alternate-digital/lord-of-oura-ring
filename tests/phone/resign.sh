#!/usr/bin/env bash
# Тест phone/resign.sh: подпись Gradle снята, v1+v2+v3, MANIFEST.MF без
# Built-By/Created-By, выравнивание 16 КБ. Два прогона: ключ debug по умолчанию
# и свой keystore с паролем из переменной окружения (выпуск релиза).
#   OURA_TEST_APK — входной APK (по умолчанию собранный app-debug.apk).
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IN="${OURA_TEST_APK:-$ROOT/phone/scanner/app/build/outputs/apk/debug/app-debug.apk}"
[ -f "$IN" ] || { echo "SKIP: нет $IN"; exit 0; }
export PATH="${JAVA_HOME:-$HOME/.local/opt/jdk}/bin:$PATH"
BT="$(ls -d "${ANDROID_HOME:-$HOME/Android/sdk}"/build-tools/*/ | sort -V | tail -1)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail=0; ok(){ echo "ok - $1"; }; bad(){ echo "FAIL - $1"; fail=1; }

fp() {  # keystore alias pass -> sha-256 сертификата строчными без двоеточий
  keytool -list -v -keystore "$1" -alias "$2" -storepass "$3" 2>/dev/null \
    | sed -n 's/^\s*SHA256: //p' | tr -d ':' | tr 'A-F' 'a-f'
}

check() {  # out.apk fingerprint label
  local V M
  V="$("$BT/apksigner" verify -v --min-sdk-version 21 --print-certs "$1" 2>&1)"
  for s in v1 v2 v3; do grep -q "Verified using $s scheme.*: true" <<<"$V" && ok "$3: $s" || bad "$3: $s"; done
  [ -n "$2" ] && grep -q "SHA-256 digest: $2" <<<"$V" && ok "$3: ключ" || bad "$3: ключ"
  grep -q "^WARNING" <<<"$(grep -v 'META-INF/' <<<"$V")" && bad "$3: предупреждения" || ok "$3: без предупреждений"
  M="$(unzip -p "$1" META-INF/MANIFEST.MF | head -5)"
  grep -qE "Built-By|Created-By" <<<"$M" && bad "$3: след Gradle в MANIFEST.MF" || ok "$3: MANIFEST.MF чистый"
  [ "$(unzip -l "$1" | grep -cE 'META-INF/[^/]+\.(SF|RSA|EC|DSA)$')" = 2 ] && ok "$3: одна пара SF/RSA" || bad "$3: лишние SF/RSA"
  "$BT/zipalign" -c -P 16 4 "$1" >/dev/null && ok "$3: выравнивание 16K" || bad "$3: выравнивание"
  [ ! -e "$1.idsig" ] && ok "$3: без .idsig" || bad "$3: .idsig"
}

# 1. debug-ключ (свой временный, чтобы не зависеть от ~/.android)
keytool -genkeypair -keystore "$T/debug.jks" -alias androiddebugkey -storepass android \
  -keypass android -keyalg RSA -keysize 2048 -validity 30 -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
OURA_DEBUG_KS="$T/debug.jks" "$ROOT/phone/resign.sh" "$IN" "$T/d.apk" >"$T/log" 2>&1 \
  && ok "debug: код 0" || { bad "debug: код $?"; cat "$T/log"; }
[ -f "$T/d.apk" ] && check "$T/d.apk" "$(fp "$T/debug.jks" androiddebugkey android)" debug

# 2. свой ключ, пароль в переменной окружения; в выводе пароля нет
PW="t$(date +%s%N)x"
keytool -genkeypair -keystore "$T/rel.jks" -alias rel -storepass "$PW" -keypass "$PW" \
  -keyalg RSA -keysize 2048 -validity 30 -dname "CN=Test" >/dev/null 2>&1
TEST_KS_PASS="$PW" OURA_SIGN_KS="$T/rel.jks" OURA_SIGN_ALIAS=rel OURA_SIGN_PASS_ENV=TEST_KS_PASS \
  "$ROOT/phone/resign.sh" "$IN" "$T/r.apk" >"$T/log" 2>&1 && ok "release: код 0" || { bad "release: код $?"; cat "$T/log"; }
grep -qF "$PW" "$T/log" && bad "release: пароль в выводе" || ok "release: пароля нет в выводе"
[ -f "$T/r.apk" ] && check "$T/r.apk" "$(fp "$T/rel.jks" rel "$PW")" release

# 3. переменная с паролем пуста — отказ, файла нет
OURA_SIGN_KS="$T/rel.jks" OURA_SIGN_ALIAS=rel OURA_SIGN_PASS_ENV=NO_SUCH_VAR \
  "$ROOT/phone/resign.sh" "$IN" "$T/n.apk" >/dev/null 2>&1 && bad "нет пароля: код 0" || ok "нет пароля: отказ"
[ ! -e "$T/n.apk" ] && ok "нет пароля: файла нет" || bad "нет пароля: файл есть"
exit $fail
