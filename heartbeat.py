"""Minimal heartbeat emitter for long-running trading bots.

Sends a small JSON POST to any URL you choose, on whatever schedule your bot
already runs on. That's the whole thing.

    from heartbeat import Heartbeat

    hb = Heartbeat("my-bot", "https://example.com/hook")
    hb.send(can_trade=True, open_positions=2)

Design rules, in priority order:

1. It must never crash the bot it is watching. Every failure path is swallowed
   and reported through an optional callback. `send()` cannot raise. A watchdog
   that takes down your bot during a network blip is worse than no watchdog.
2. It must never block for long. Default timeout is 2 seconds, because this
   call may sit inside a loop that also places orders.
3. It must work with any endpoint. The response body is never read or parsed.
   Any 2xx is success. Works with healthchecks.io, a webhook, your own server.
4. It must never handle credentials. There is no key, token, or secret
   anywhere in this file, and none is ever read from your bot.

Python 3.11+, standard library only, no dependencies.
MIT licensed. https://github.com/ApexiaBusinessSolutions/bot-heartbeat
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

__version__ = "0.1.1"
__all__ = ["Heartbeat", "post", "spool"]

DEFAULT_TIMEOUT = 2.0
DEFAULT_USER_AGENT = "bot-heartbeat/%s" % __version__

# Any 2xx means delivered. Endpoints differ wildly in what they return -- 200
# with a body, 204 with nothing -- so the status is the only thing trusted.
_OK = range(200, 300)


def _utcnow():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def redact(url):
    """Return a URL safe to log: scheme, host, and nothing else.

    The path is often the credential. A healthchecks.io URL is
    https://hc-ping.com/<uuid> -- that UUID is the only thing authenticating
    the ping, so it must never reach a log file or an exception message.
    """
    try:
        p = urllib.parse.urlsplit(url)
        return "%s://%s/..." % (p.scheme, p.netloc) if p.netloc else "<url>"
    except Exception:
        return "<url>"


def post(payload, url, timeout=DEFAULT_TIMEOUT, user_agent=DEFAULT_USER_AGENT):
    """POST payload as JSON. Returns True on any 2xx.

    Raises on failure -- this is the low-level call. Use Heartbeat.send() in a
    bot; it never raises.
    """
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status in _OK


def spool(payload, path):
    """Append payload as one JSON line. A local buffer for when the network is
    down, and a complete transport on its own if something else ships the file.
    """
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(payload) + "\n")
    return True


class Heartbeat:
    """Builds and sends heartbeat payloads.

    bot_id      identifies this bot in whatever receives the beat
    url         where to POST. Falls back to the HEARTBEAT_URL env var.
    interval_sec  how often you INTEND to beat. Reported so the receiver can
                  decide what "late" means without you configuring it twice.
    spool_path  optional file to append to when the POST fails, or when no url
                is set at all
    timeout     seconds. Keep it short; this runs inside your bot's loop.
    on_error    optional callable(str). Called instead of raising. The message
                has the URL path redacted.
    """

    def __init__(self, bot_id, url=None, *, interval_sec=None,
                 spool_path=None, timeout=DEFAULT_TIMEOUT,
                 user_agent=DEFAULT_USER_AGENT, on_error=None, now_fn=None):
        self.bot_id = bot_id
        self.url = (url or os.environ.get("HEARTBEAT_URL", "")).strip()
        self.interval_sec = interval_sec
        self.spool_path = spool_path
        self.timeout = timeout
        self.user_agent = user_agent
        self.on_error = on_error
        self._now = now_fn or _utcnow
        self._seq = 0
        self._started = self._now()

    def build(self, **fields):
        """Assemble the payload. Your fields are merged in at the top level.

        Nothing is invented here -- the only keys added are the four below.
        Everything else is what you passed. See the README for the exact bytes.
        """
        self._seq += 1
        now = self._now()
        payload = {
            "bot_id": self.bot_id,
            "ts": _iso(now),
            "seq": self._seq,
            "uptime_sec": int((now - self._started).total_seconds()),
        }
        if self.interval_sec is not None:
            payload["interval_sec"] = self.interval_sec
        payload.update(fields)
        return payload

    def send(self, **fields):
        """Send one heartbeat. NEVER raises, whatever goes wrong.

        Returns True if delivered over HTTP, False otherwise (spooled, failed,
        or unconfigured). A False return is information, not an emergency --
        the next beat supersedes this one, so there is deliberately no retry.
        """
        try:
            payload = self.build(**fields)
        except Exception as e:
            self._report("could not build payload: %s" % e)
            return False

        if self.url:
            try:
                return bool(post(payload, self.url, self.timeout,
                                 self.user_agent))
            except urllib.error.HTTPError as e:
                # HTTPError IS a response object holding an open socket, so it
                # must be closed even though it arrived as an exception.
                # Leaving it to garbage collection leaks the connection and
                # raises a ResourceWarning on 3.13+.
                try:
                    e.close()
                except Exception:
                    pass
                self._report("POST to %s rejected: HTTP %s"
                             % (redact(self.url), e.code))
            except Exception as e:
                self._report("POST to %s failed: %s"
                             % (redact(self.url), type(e).__name__))

        if self.spool_path:
            try:
                spool(payload, self.spool_path)
            except Exception as e:
                self._report("spool write failed: %s" % e)
        elif not self.url:
            self._report("no url and no spool_path -- heartbeat discarded")
        return False

    def _report(self, msg):
        if not self.on_error:
            return
        try:
            self.on_error(msg)
        except Exception:
            pass    # an error handler that raises must not break the bot either


if __name__ == "__main__":
    hb = Heartbeat("demo-bot", interval_sec=60, on_error=print)
    print(json.dumps(hb.build(can_trade=True, open_positions=2), indent=2))
