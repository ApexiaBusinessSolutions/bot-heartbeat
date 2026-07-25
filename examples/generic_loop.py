"""Any Python bot: call send() once per cycle, at the END of the cycle.

Beating at the end rather than the start is deliberate. A beat at the top of
the loop proves the process is alive; a beat at the bottom proves a full cycle
actually COMPLETED. A bot wedged mid-cycle on a hung API call is alive and
useless, and only the second placement catches it.
"""

import logging
import time

from heartbeat import Heartbeat

log = logging.getLogger("mybot")

hb = Heartbeat(
    "my-bot",
    interval_sec=60,            # url comes from HEARTBEAT_URL
    spool_path="heartbeat.jsonl",
    on_error=log.warning,
)

while True:
    can_trade, blocked = True, None
    try:
        # ... your scan / decide / trade cycle ...
        positions = 0
    except Exception as e:
        can_trade, blocked, positions = False, str(e)[:120], 0
        log.exception("cycle failed")

    # Reached only if the cycle finished. Send what you actually know:
    # a heartbeat that always says can_trade=True tells you nothing.
    hb.send(can_trade=can_trade, blocked_reason=blocked,
            open_positions=positions)
    time.sleep(60)
