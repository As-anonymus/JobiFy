from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TIMEZONE = "Asia/Kolkata"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def local_tz() -> ZoneInfo:
    return ZoneInfo(TIMEZONE)


def local_day_bounds(now: datetime) -> tuple[datetime, datetime]:
    """UTC-aware [start, end) of the local calendar day containing `now`."""
    local = now.astimezone(local_tz())
    start = datetime(local.year, local.month, local.day, tzinfo=local.tzinfo)
    end = datetime(*(local + timedelta(days=1)).timetuple()[:3], tzinfo=local.tzinfo)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)
