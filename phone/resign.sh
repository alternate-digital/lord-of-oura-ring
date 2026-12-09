#!/usr/bin/env bash
# phone/resign.sh IN.apk OUT.apk — подпись APK, которую принимают и строгие
# установщики прошивок (vivo OriginOS): «нет сертификата» при переподписи поверх.
#
# Рецепт (0.8-glass16s, 0.10-diary-s):
#   1. снять ВСЮ подпись Gradle (META-INF/MANIFEST.MF, *.SF, *.RSA/DSA/EC):
#      переподпись поверх оставляет MANIFEST.MF Gradle («Built-By: Signflinger»);
#   2. zipalign -P 16 4 (.so хранится несжатым, страница 16 КБ);
#   3. apksigner v1+v2+v3 без --min-sdk-version;
#   4. apksigner verify --min-sdk-version 21: v1, v2, v3 — true; .idsig удалить.
#
# Ключ: по умолчанию debug ($OURA_DEBUG_KS или ~/.android/debug.keystore,
# alias androiddebugkey, публичный пароль android). Для выпуска:
#   OURA_SIGN_KS=release.jks OURA_SIGN_ALIAS=имя OURA_SIGN_PASS_ENV=ИМЯ_ПЕРЕМЕННОЙ
# — пароль хранилища и ключа берётся из переменной окружения с этим именем
# (apksigner env:…), в аргументах и выводе его нет.
set -euo pipefail
IN="${1:?IN.apk}"; OUT="${2:?OUT.apk}"
KS="${OURA_SIGN_KS:-${OURA_DEBUG_KS:-$HOME/.android/debug.keystore}}"
ALIAS="${OURA_SIGN_ALIAS:-androiddebugkey}"
PASS_ENV="${OURA_SIGN_PASS_ENV:-}"
export PATH="${JAVA_HOME:-$HOME/.local/opt/jdk}/bin:$PATH"
BT="$(ls -d "${ANDROID_HOME:-$HOME/Android/sdk}"/build-tools/*/ | sort -V | tail -1)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT

if [ -n "$PASS_ENV" ]; then
  [[ $PASS_ENV =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || { echo "resign: bad OURA_SIGN_PASS_ENV" >&2; exit 2; }
  [ -n "${!PASS_ENV:-}" ] || { echo "resign: \$$PASS_ENV is empty" >&2; exit 2; }
  PASS=(--ks-pass "env:$PASS_ENV" --key-pass "env:$PASS_ENV")
else
  PASS=(--ks-pass pass:android --key-pass pass:android)
fi

python3 - "$IN" "$T/unsigned.apk" <<'PY'
import re, sys, zipfile
sig = re.compile(r"META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC))$")
with zipfile.ZipFile(sys.argv[1]) as src, zipfile.ZipFile(sys.argv[2], "w") as dst:
    for e in src.infolist():
        if not sig.match(e.filename):
            dst.writestr(e, src.read(e.filename), compress_type=e.compress_type)
PY
"$BT/zipalign" -f -P 16 4 "$T/unsigned.apk" "$T/aligned.apk"
"$BT/apksigner" sign --ks "$KS" --ks-key-alias "$ALIAS" "${PASS[@]}" \
  --v1-signing-enabled true --v2-signing-enabled true --v3-signing-enabled true \
  --out "$T/signed.apk" "$T/aligned.apk" >/dev/null
V="$("$BT/apksigner" verify -v --min-sdk-version 21 "$T/signed.apk")"
for s in v1 v2 v3; do
  grep -q "Verified using $s scheme.*: true" <<<"$V" || { echo "resign: $s not verified" >&2; exit 1; }
done
mv "$T/signed.apk" "$OUT"; rm -f "$OUT.idsig"
echo "resign: $OUT (v1+v2+v3)"
