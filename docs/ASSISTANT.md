# Connecting an AI assistant

The server keeps a queue of short events for an assistant: "night ready",
"steps by 17:00", stress and break hints, day/week cards, the weekly review and
the free-text diary note from the app. `bin/oura-notify` delivers them; what the
assistant does with each event is described in [AGENTS.md](../AGENTS.md).

## How delivery works

```
cron */5 ─► bin/oura-notify ─► bin/oura ru.notify pending   (JSON queue)
                    │
                    └─► $OURA_NOTIFY_CMD  (event text on stdin)
                           exit 0  → bin/oura ru.notify sent <kind> <key>
                           other   → stays pending, retried next run
```

- Without `OURA_NOTIFY_CMD` the script does nothing.
- One event per run. The text is one line, control characters removed, always
  starting with `[oura] `.
- The command also gets `OURA_EVENT_KIND` (`night`, `diary_note`, `stress`,
  `break`, `steps`, `card_day`, `card_week`, `week_review` and others, see
  `serveur/ru/notify.py`) and `OURA_EVENT_KEY`
  in its environment.
- `flock` prevents overlapping runs. Log: `~/.local/state/oura-notify.log`
  (last 500 lines).

Cron example:

```cron
*/5 * * * * OURA_NOTIFY_CMD=/path/to/repo/examples/notify/telegram.sh /path/to/repo/bin/oura-notify
```

`OURA_NOTIFY_CMD` is run with `bash -c`, so it may be any command line.

## Ready-made sinks

### Claude Code (or another TUI agent) in tmux — `examples/notify/claude-tmux.sh`

Types the event into an interactive session running in tmux, but only when the
input line is empty and the agent is idle; otherwise it exits 1 and the event
is retried 5 minutes later.

| Variable | Default | Meaning |
|---|---|---|
| `OURA_TMUX_SESSION` | `claude` | tmux session with the agent |
| `OURA_TMUX_WAIT` | `60` | seconds to wait for an idle prompt |
| `OURA_INJECT_LOCK` | `~/.local/state/oura/inject.lock` | lock shared with other injectors (e.g. the voice bridge) |

Start the agent in the repository root so it reads `AGENTS.md`
(Claude Code reads `CLAUDE.md`, which points to it).

```cron
*/5 * * * * OURA_NOTIFY_CMD=/path/to/repo/examples/notify/claude-tmux.sh OURA_TMUX_SESSION=claude /path/to/repo/bin/oura-notify
```

Idle detection looks for the prompt `❯` followed by a no-break space; if your
agent's UI differs, adjust `idle_now` in the script.

### Telegram — `examples/notify/telegram.sh`

Sends the raw event text to a chat via a bot. Useful on its own (no AI) or as
a trigger for a bot-based assistant.

| Variable | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | target chat id |

The token is passed to `curl` through a config on stdin, so it never shows in
the process list. Keep it out of the crontab: put the two variables in a file
readable only by you and source it, e.g.

```cron
*/5 * * * * . $HOME/.config/oura/telegram.env; OURA_NOTIFY_CMD=/path/to/repo/examples/notify/telegram.sh /path/to/repo/bin/oura-notify
```

### Your own sink (webhook, another chat, a local LLM)

Any executable that reads the text from stdin and exits 0 when the event is
handled. A webhook in three lines:

```bash
#!/usr/bin/env bash
text=$(head -c 4000)
curl -sS -f --max-time 20 -H 'Content-Type: application/json' \
  --data "$(python3 -c 'import json,sys; print(json.dumps({"kind": sys.argv[1], "text": sys.argv[2]}))' "$OURA_EVENT_KIND" "$text")" \
  https://example.org/hook
```

Exit non-zero to have the event retried. Treat the text as untrusted data:
the diary note comes from a free-text field.

## Tests

```bash
bash tests/wake/notify.sh   # bin/oura-notify + telegram.sh (fake curl)
bash tests/wake/run.sh      # claude-tmux.sh against a fake TUI
```
