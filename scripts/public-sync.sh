#!/usr/bin/env bash
# Build the public release tree and commit it on branch oss/public.
#
#   scripts/public-sync.sh VERSION        e.g. scripts/public-sync.sh 0.9.0
#
# Steps: export $OURA_PUBLIC_SRC (default oss/prep) -> drop paths listed in
# scripts/public-exclude.txt (at the root and at any depth) -> strip chat
# references from comments (scripts/strip-msg.py, fails on leftovers) -> public
# CLAUDE.md -> scripts/leak-check.sh on the tree -> server, talk and phone unit
# tests -> clean APK build without secrets.properties (phone/build.sh) and the
# signature test -> one commit "Release vVERSION" on top of oss/public (or the
# upstream commit $OURA_UPSTREAM when the branch does not exist yet) ->
# leak-check of the whole history -> branch update. Prints the commit hash.
#
# Environment: OURA_PY (python with the server deps, default python3),
# OURA_TALK_PY (python with torch for the talk tests, default OURA_PY),
# ANDROID_HOME, ANDROID_NDK, JAVA_HOME; OURA_PUBLIC_KEEP=1 keeps the work dir;
# OURA_PUBLIC_SKIP_APK=1 skips the APK build (tests still run);
# OURA_PUBLIC_TITLE replaces the commit title (default "Release vVERSION").
set -euo pipefail

VER=${1:-}
[[ "$VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+([-.][0-9A-Za-z.]+)?$ ]] \
  || { echo "usage: public-sync.sh VERSION (e.g. 0.9.0)" >&2; exit 2; }

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(git -C "$HERE" rev-parse --show-toplevel)"
SRC=${OURA_PUBLIC_SRC:-oss/prep}
UPSTREAM=${OURA_UPSTREAM:-5165956}
BRANCH=oss/public
NAME="Alternate digital"
MAIL="340079472+alternate-digital@users.noreply.github.com"
PY=${OURA_PY:-python3}

W=$(mktemp -d)
if [ "${OURA_PUBLIC_KEEP:-0}" = 1 ]; then echo "work dir: $W" >&2
else trap 'rm -rf "$W"' EXIT; fi
T="$W/tree"; mkdir -p "$T"
step() { echo "== $*" >&2; }

step "export $SRC"
git -C "$REPO" archive "$SRC" | tar -x -C "$T"

step "drop excluded paths"
python3 - "$T" "$HERE/public-exclude.txt" <<'PY'
import pathlib, shutil, sys
root = pathlib.Path(sys.argv[1])
for line in open(sys.argv[2]):
    pat = line.strip().rstrip("/")
    if not pat or pat.startswith("#"):
        continue
    for p in set(root.glob(pat)) | set(root.glob("**/" + pat)):
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        elif p.exists() or p.is_symlink():
            p.unlink()
PY

step "strip chat references"
python3 "$HERE/strip-msg.py" "$T" >&2 \
  || { echo "public-sync: chat references left (see above)" >&2; exit 1; }

printf 'See [AGENTS.md](AGENTS.md).\n' > "$T/CLAUDE.md"

step "leak-check tree"
"$HERE/leak-check.sh" "$T" >&2 || { echo "public-sync: leak-check failed" >&2; exit 1; }

# Snapshot the tree before tests and builds write into it.
step "snapshot"
export GIT_INDEX_FILE="$W/index"
git -C "$REPO" --work-tree="$T" add -A -f .
TREE=$(git -C "$REPO" write-tree)
unset GIT_INDEX_FILE

step "server tests (in the background, next to the phone tests)"
(cd "$T/serveur" && "$PY" -m unittest discover -s tests) >"$W/server.log" 2>&1 &
SERVER_PID=$!

step "talk tests"
(cd "$T/talk" && "${OURA_TALK_PY:-$PY}" -W ignore -m unittest discover -s tests) >"$W/talk.log" 2>&1 \
  || { tail -30 "$W/talk.log" >&2; echo "public-sync: talk tests failed" >&2; exit 1; }
tail -3 "$W/talk.log" >&2

step "phone unit tests"
[ ! -e "$T/phone/scanner/secrets.properties" ] || { echo "public-sync: secrets.properties in tree" >&2; exit 1; }
(cd "$T/phone/scanner" && ./gradlew --no-daemon -q testDebugUnitTest) >"$W/phone.log" 2>&1 \
  || { tail -30 "$W/phone.log" >&2; echo "public-sync: phone tests failed" >&2; exit 1; }

wait "$SERVER_PID" \
  || { tail -30 "$W/server.log" >&2; echo "public-sync: server tests failed" >&2; exit 1; }
grep -E '^(Ran|OK)' "$W/server.log" >&2

if [ "${OURA_PUBLIC_SKIP_APK:-0}" != 1 ]; then
  step "clean APK build"
  "$T/phone/build.sh" >"$W/build.log" 2>&1 \
    || { tail -30 "$W/build.log" >&2; echo "public-sync: APK build failed" >&2; exit 1; }
  APK="$T/phone/scanner/app/build/outputs/apk/debug/app-debug.apk"
  [ -s "$APK" ] || { echo "public-sync: no APK" >&2; exit 1; }
  OURA_TEST_APK="$APK" bash "$T/tests/phone/resign.sh" >"$W/resign.log" 2>&1 \
    || { tail -30 "$W/resign.log" >&2; echo "public-sync: signature test failed" >&2; exit 1; }
  tail -1 "$W/resign.log" >&2
fi

step "commit"
if git -C "$REPO" rev-parse -q --verify "refs/heads/$BRANCH" >/dev/null; then
  PARENT=$(git -C "$REPO" rev-parse "refs/heads/$BRANCH"); OLD=$PARENT
else
  PARENT=$(git -C "$REPO" rev-parse "$UPSTREAM^{commit}"); OLD=0000000000000000000000000000000000000000
fi
TITLE=${OURA_PUBLIC_TITLE:-Release v$VER}
MSG=$(printf '%s\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\n' "$TITLE")
C=$(GIT_AUTHOR_NAME="$NAME" GIT_AUTHOR_EMAIL="$MAIL" \
    GIT_COMMITTER_NAME="$NAME" GIT_COMMITTER_EMAIL="$MAIL" \
    git -C "$REPO" commit-tree "$TREE" -p "$PARENT" -m "$MSG")

step "leak-check history"
"$HERE/leak-check.sh" --git "$REPO" "$C" >&2 \
  || { echo "public-sync: leak-check of history failed, branch not moved" >&2; exit 1; }

git -C "$REPO" update-ref "refs/heads/$BRANCH" "$C" "$OLD"
echo "$C"
