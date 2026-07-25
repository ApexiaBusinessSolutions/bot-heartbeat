# bot-heartbeat

A single-file heartbeat emitter for long-running trading bots: it POSTs a small JSON status to any URL you choose, so you find out when your bot stops running.

```python
from heartbeat import Heartbeat

hb = Heartbeat("my-bot", "https://hc-ping.com/your-uuid-here", interval_sec=60)
hb.send(can_trade=True, open_positions=2)   # call once per loop
```

No install step. Copy `heartbeat.py` next to your bot, or `pip install` nothing at all — it imports only the standard library.

## What it sends

Exactly this, and nothing else:

```json
{
  "bot_id": "freqtrade-1",
  "ts": "2026-07-24T15:00:00Z",
  "seq": 1,
  "uptime_sec": 0,
  "interval_sec": 60,
  "can_trade": true,
  "open_positions": 2,
  "last_error": null
}
```

The first five keys are everything the library adds:

| key | meaning |
|---|---|
| `bot_id` | the string you passed to the constructor |
| `ts` | UTC timestamp, ISO 8601 |
| `seq` | counter, starts at 1 — a gap means beats were lost |
| `uptime_sec` | seconds since the `Heartbeat` object was created |
| `interval_sec` | how often you *intend* to beat, omitted if you don't set it |

Everything after that is whatever you passed to `send()`. The library defines no schema of its own — `can_trade`, `open_positions` and `last_error` above are just example fields. Send whatever your bot knows.

## What it doesn't do

- **No credentials.** It never reads, stores, or transmits an API key, secret, or token. Your broker credentials are never in scope. Search the file — there is nothing to find.
- **No trading.** It cannot place, cancel, or modify an order. It has no broker client.
- **No dependencies.** Standard library only. Nothing to audit but this file.
- **No telemetry.** It POSTs to the URL you give it and nowhere else. There is no default endpoint, no analytics, no phone-home. If you set no URL, it sends nothing.
- **No crashing your bot.** `send()` cannot raise. Network down, DNS broken, endpoint returning 500, payload unserializable — it returns `False` and your loop continues. This is the point of the library: a watchdog that takes down the bot it's watching during a network blip is worse than no watchdog.
- **No retries.** The next heartbeat supersedes this one, so retrying a stale beat is pointless and costs you loop time.

## Configuration

```python
Heartbeat(
    bot_id,                  # required: identifies this bot to the receiver
    url=None,                # falls back to the HEARTBEAT_URL env var
    interval_sec=None,       # reported in the payload; not a timer
    spool_path=None,         # append to this file when the POST fails
    timeout=2.0,             # seconds; keep it short, this runs in your loop
    on_error=None,           # callable(str) — called instead of raising
)
```

`Heartbeat` does not run a timer. You call `send()` from your existing loop, which means the beat stops when your loop stops — exactly the failure you want detected.

**Keep the URL out of your source.** For services like healthchecks.io the URL path *is* the credential, so read it from the environment:

```bash
export HEARTBEAT_URL="https://hc-ping.com/your-uuid-here"
```

The library redacts the path from every error message it produces, so a URL leaked into your logs is one thing you don't have to worry about.

### Seeing failures

Nothing is printed by default. To find out when a beat doesn't land:

```python
import logging
hb = Heartbeat("my-bot", on_error=logging.getLogger("heartbeat").warning)
```

### Offline buffering

```python
hb = Heartbeat("my-bot", url, spool_path="heartbeat.jsonl")
```

Failed beats append as newline-delimited JSON. Ship or drain that file however you like — it's a complete transport on its own if you'd rather not POST anywhere.

## Examples

- [`examples/generic_loop.py`](examples/generic_loop.py) — any Python bot

### Framework examples wanted

The generic pattern above drops into any loop. Framework-specific examples —
Freqtrade, Hummingbot, Jesse, NautilusTrader — are not included, because we
don't run those frameworks and would rather ship nothing than ship an example
with the wrong hook in it.

If you use one, a PR with a working snippet is very welcome, and so is a
correction to anything here that looks wrong from inside a framework we don't
use. Open an issue if you'd rather just describe the right hook than write it.

## Choosing an endpoint

Anything that accepts a POST and returns a 2xx:

- **[healthchecks.io](https://healthchecks.io)** — free tier, sends you an email or push when a beat is late. Ignores the body, so the JSON is just there if you want it.
- **Your own webhook** — a Flask route, a Cloudflare Worker, an n8n node.
- **A file** — set `spool_path` and no URL.

## Tests

```bash
python -m unittest discover tests
```

18 tests, standard library only. The ones that matter are in `TestNeverRaises` — connection refused, unresolvable host, malformed URL, unserializable payload, unwritable spool file, and an `on_error` handler that itself raises. If `send()` ever escapes with an exception, those fail.

## License

MIT. See [LICENSE](LICENSE).

## Optional: hosted watchdog

This library sends heartbeats to any endpoint you point it at — your own
webhook, healthchecks.io, whatever accepts a POST. If you'd rather not run the
receiving end yourself, [Apexia Sentinel](https://apexiabusinesssolutions.com)
is a hosted service that consumes these heartbeats and alerts you when a bot
goes quiet or stops trading. It never touches your keys, never places a trade,
and never tells you what to trade. It isn't required, and this library doesn't
depend on it.
