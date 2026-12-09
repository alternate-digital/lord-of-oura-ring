#!/usr/bin/env bash
# Check a tree before it goes public: strings from the private forbidden list,
# chat-message references ("msg" + number) and secrets found by gitleaks.
#
#   scripts/leak-check.sh DIR              files under DIR (.git skipped)
#   scripts/leak-check.sh --git REPO REF   every commit reachable from REF:
#                                          files, commit messages, authors
#   scripts/leak-check.sh REF              same as --git . REF
#
# Forbidden list: $OURA_FORBIDDEN (default ~/.config/oura-public/forbidden.txt),
# one extended regex per line, case-insensitive; it lives outside the repository.
# Allow list: $OURA_ALLOWED (default ~/.config/oura-public/allowed.txt, optional),
# one literal string per line (e.g. a contact address the owner chose to
# publish); it is cut out of a matching line before the forbidden check.
# Findings are printed as place + rule, never the matched text.
# Exit: 0 clean, 1 findings, 2 usage or missing list/tool.
set -u
LIST=${OURA_FORBIDDEN:-$HOME/.config/oura-public/forbidden.txt}
[ -r "$LIST" ] || { echo "leak-check: no forbidden list $LIST" >&2; exit 2; }
command -v gitleaks >/dev/null || { echo "leak-check: gitleaks not installed" >&2; exit 2; }

W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
grep -vE '^\s*(#|$)' "$LIST" > "$W/pats"
printf '%s\n' 'msg [0-9]{3,5}' >> "$W/pats"
ALLOW=${OURA_ALLOWED:-$HOME/.config/oura-public/allowed.txt}
: > "$W/allow"
[ ! -r "$ALLOW" ] || grep -vE '^\s*(#|$)' "$ALLOW" > "$W/allow"
found=0
hit() { echo "$1"; found=1; }

# grep output "place:text" (place = N colon fields) -> places whose text still
# matches a forbidden pattern after the allowed strings are cut out
still_forbidden() {
  python3 -c '
import re, sys
n = int(sys.argv[2])
allow = [l.strip() for l in open(sys.argv[1]) if l.strip()]
rx = re.compile("|".join(re.escape(a) for a in allow), re.I) if allow else None
for line in sys.stdin:
    parts = line.rstrip("\n").split(":", n)
    if len(parts) <= n:
        continue
    text = rx.sub(" ", parts[n]) if rx else parts[n]
    print(":".join(parts[:n]) + "\0" + text)
' "$W/allow" "$1" | while IFS= read -r -d '' place && IFS= read -r text; do
    printf '%s\n' "$text" | grep -qiE -f "$W/pats" && printf '%s\n' "$place"
  done
}

leaks_report() {  # gitleaks JSON report -> "secret: place rule"
  python3 - "$1" <<'PY'
import json, sys
try:
    items = json.load(open(sys.argv[1]))
except Exception:
    items = []
for x in items or []:
    where = x.get("File", "?")
    if x.get("Commit"):
        where = x["Commit"][:7] + ":" + where
    print(f"secret: {where}:{x.get('StartLine', '?')} {x.get('RuleID', '?')}")
PY
}

if [ "${1:-}" = "--git" ]; then
  [ $# -eq 3 ] || { echo "usage: $0 --git REPO REF" >&2; exit 2; }
  REPO=$2; REF=$3
elif [ $# -eq 1 ] && [ -d "$1" ]; then
  DIR=$1
  while IFS= read -r m; do hit "forbidden: ${m#"$DIR"/}"; done < <(
    grep -rnIiE -f "$W/pats" --exclude-dir=.git "$DIR" | still_forbidden 2)
  gitleaks dir "$DIR" --no-banner --redact -f json -r "$W/gl.json" >/dev/null 2>&1
  rc=$?
  [ "$rc" -le 1 ] || { echo "leak-check: gitleaks failed ($rc)" >&2; exit 2; }
  while IFS= read -r m; do hit "${m/"$DIR"\//}"; done < <(leaks_report "$W/gl.json")
  exit $found
elif [ $# -eq 1 ]; then
  REPO=.; REF=$1
else
  echo "usage: $0 DIR | --git REPO REF | REF" >&2; exit 2
fi

git -C "$REPO" rev-parse -q --verify "$REF^{commit}" >/dev/null || { echo "leak-check: no ref $REF" >&2; exit 2; }
for c in $(git -C "$REPO" rev-list "$REF"); do
  while IFS= read -r m; do hit "forbidden: ${c:0:7}:${m#"$c":}"; done < <(
    git -C "$REPO" grep -nIiE -f "$W/pats" "$c" -- . | still_forbidden 3)
  if git -C "$REPO" log -1 --format='%an%n%ae%n%cn%n%ce%n%B' "$c" | grep -qiE -f "$W/pats"; then
    hit "forbidden: ${c:0:7} commit message or author"
  fi
done
gitleaks git "$REPO" --log-opts="$REF" --no-banner --redact -f json -r "$W/gl.json" >/dev/null 2>&1
rc=$?
[ "$rc" -le 1 ] || { echo "leak-check: gitleaks failed ($rc)" >&2; exit 2; }
while IFS= read -r m; do hit "$m"; done < <(leaks_report "$W/gl.json")
exit $found
