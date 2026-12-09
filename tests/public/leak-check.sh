#!/usr/bin/env bash
# Test for scripts/leak-check.sh: a planted forbidden string, a fake token and a
# chat-message reference are all reported (exit 1); a clean tree passes (exit 0).
# Works on a directory and on a git ref. Uses its own forbidden list, so no
# private string is stored in the repository.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
CHECK=$ROOT/scripts/leak-check.sh
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fail=1; }

printf 'zz%sforbiddenzz\n' "" > "$T/forbidden.txt"
export OURA_FORBIDDEN=$T/forbidden.txt
# fake GitHub token, built at run time so the repo never holds one
tok="ghp_$(head -c 200 /dev/urandom | tr -dc 'A-Za-z0-9' | head -c 36)"

mkdir -p "$T/clean" "$T/dirty/sub"
echo 'print("hello")' > "$T/clean/a.py"
echo 'nothing here' > "$T/dirty/ok.txt"
echo "name = 'xx zzforbiddenzz xx'" > "$T/dirty/sub/name.py"
echo "TOKEN = \"$tok\"" > "$T/dirty/key.py"
printf "# as asked (%s 4070)\n" msg > "$T/dirty/msg.sh"

out=$("$CHECK" "$T/clean" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "clean dir -> 0" || bad "clean dir -> $rc: $out"

out=$("$CHECK" "$T/dirty" 2>&1); rc=$?
[ "$rc" -eq 1 ] && ok "dirty dir -> 1" || bad "dirty dir -> $rc"
echo "$out" | grep -q 'sub/name.py' && ok "forbidden string reported" || bad "forbidden string missing: $out"
echo "$out" | grep -q 'key.py' && ok "fake token reported" || bad "fake token missing: $out"
echo "$out" | grep -q 'msg.sh' && ok "msg reference reported" || bad "msg reference missing: $out"
echo "$out" | grep -q "$tok" && bad "token printed in clear" || ok "token not printed"

# git ref mode: history counts, not only the tip
g=$T/repo; git init -q "$g"
gc() { git -C "$g" -c user.name=t -c user.email=t@example.invalid commit -q "$@"; }
cp "$T/clean/a.py" "$g/"; git -C "$g" add -A; gc -m clean
out=$("$CHECK" --git "$g" HEAD 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "clean ref -> 0" || bad "clean ref -> $rc: $out"
cp "$T/dirty/sub/name.py" "$g/"; git -C "$g" add -A; gc -m planted
git -C "$g" rm -q name.py; gc -m removed
out=$("$CHECK" --git "$g" HEAD 2>&1); rc=$?
[ "$rc" -eq 1 ] && ok "string removed at tip but in history -> 1" || bad "history ref -> $rc: $out"

out=$(OURA_FORBIDDEN=$T/missing.txt "$CHECK" "$T/clean" 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "missing forbidden list -> 2" || bad "missing list -> $rc"

exit $fail
