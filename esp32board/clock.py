"""UK local time. Code calls clock.local_now() (not a copied name) so tests
can patch the clock in one place."""
from datetime import datetime
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Europe/London")


def local_now():
    return datetime.now(LOCAL_TZ)
