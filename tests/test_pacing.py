import random
from datetime import datetime, timezone

from jobapp.models import PortalSettings
from jobapp.pacing import is_active, next_scan_delay, seconds_until_active


def test_next_scan_delay_in_range():
    ps = PortalSettings(portal="naukri", scan_min_minutes=15, scan_max_minutes=25)
    ds = [next_scan_delay(ps, random.Random(i)) for i in range(50)]
    assert all(900 <= d <= 1500 for d in ds) and len(set(ds)) > 1


def test_is_active_kolkata():
    ps = PortalSettings(portal="naukri", active_start="09:00", active_end="21:00")
    assert is_active(ps, datetime(2026, 12, 4, 3, 31, tzinfo=timezone.utc))  # 09:01 IST
    assert not is_active(ps, datetime(2026, 12, 4, 15, 31, tzinfo=timezone.utc))  # 21:01 IST
    assert not is_active(ps, datetime(2026, 12, 4, 15, 30, tzinfo=timezone.utc))  # 21:00 end exclusive
    assert is_active(ps, datetime(2026, 12, 4, 3, 30, tzinfo=timezone.utc))  # 09:00 start inclusive


def test_seconds_until_active():
    ps = PortalSettings(portal="naukri", active_start="09:00", active_end="21:00")
    active = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)
    assert seconds_until_active(ps, active, random.Random(1)) == 0
    evening = datetime(2026, 12, 4, 15, 30, tzinfo=timezone.utc)  # 21:00 IST -> 12h to 09:00
    d = seconds_until_active(ps, evening, random.Random(1))
    assert 12 * 3600 <= d <= 12 * 3600 + 300
    early = datetime(2026, 12, 4, 0, 30, tzinfo=timezone.utc)  # 06:00 IST -> 3h
    d = seconds_until_active(ps, early, random.Random(1))
    assert 3 * 3600 <= d <= 3 * 3600 + 300
