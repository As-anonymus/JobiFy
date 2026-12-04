import random
from datetime import datetime, time, timedelta

from .models import PortalSettings
from .timeutil import local_tz


def _hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def next_scan_delay(ps: PortalSettings, rng: random.Random) -> float:
    return rng.uniform(ps.scan_min_minutes * 60, ps.scan_max_minutes * 60)


def is_active(ps: PortalSettings, now: datetime) -> bool:
    local = now.astimezone(local_tz()).time()
    return _hhmm(ps.active_start) <= local < _hhmm(ps.active_end)


def seconds_until_active(ps: PortalSettings, now: datetime, rng: random.Random) -> float:
    if is_active(ps, now):
        return 0.0
    local = now.astimezone(local_tz())
    start = _hhmm(ps.active_start)
    target = local.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
    if target <= local:
        target = (target.replace(tzinfo=None) + timedelta(days=1)).replace(tzinfo=local.tzinfo)
    return (target - local).total_seconds() + rng.uniform(0, 300)
