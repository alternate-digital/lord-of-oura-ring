#!/usr/bin/env bash
# OURA_NOTIFY_CMD example: send the event text to a Telegram chat via the Bot API.
#   OURA_NOTIFY_CMD=/path/to/examples/notify/telegram.sh bin/oura-notify
# Needs TELEGRAM_BOT_TOKEN (from @BotFather) and TELEGRAM_CHAT_ID in the environment —
# keep them in your secret store, not in this file. The token is handed to curl through
# a config on stdin, so it never shows up in the process list.
# stdin: the event text. Exit 0 — Telegram accepted the message; otherwise non-zero and
# oura-notify retries the event on its next run.
set -u
: "${TELEGRAM_BOT_TOKEN:=}" "${TELEGRAM_CHAT_ID:=}"
if [ -z "$TELEGRAM_BOT_TOKEN" ] || [ -z "$TELEGRAM_CHAT_ID" ]; then
  echo "telegram.sh: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID" >&2
  exit 1
fi
text=$(head -c 4000)
[ -n "$text" ] || exit 1
printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$TELEGRAM_BOT_TOKEN" |
  curl -sS -f -o /dev/null --max-time 20 --config - \
    --form-string "chat_id=$TELEGRAM_CHAT_ID" --form-string "text=$text"
