from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import DEFAULT_TZ


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def local_tz() -> ZoneInfo:
    return ZoneInfo(DEFAULT_TZ)


def local_day_bounds(now: datetime) -> tuple[datetime, datetime]:
    """UTC-aware [start, end) of the local calendar day containing `now`."""
    local = now.astimezone(local_tz())
    start = datetime(local.year, local.month, local.day, tzinfo=local.tzinfo)
    end = datetime(*(local + timedelta(days=1)).timetuple()[:3], tzinfo=local.tzinfo)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def local_date(at: datetime):
    """The owner's local calendar date of an (aware) instant."""
    return at.astimezone(local_tz()).date()


def local_midnight_utc(day) -> datetime:
    """UTC-aware start of the local calendar `day` (a date)."""
    return datetime(day.year, day.month, day.day, tzinfo=local_tz()).astimezone(timezone.utc)
