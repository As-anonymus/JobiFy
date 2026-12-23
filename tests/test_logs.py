"""Daily log files: a new one each day, 14 days kept, and a size limit."""
import logging
import logging.config
import os
import re
import sys
from datetime import date, timedelta

import pytest

from jobapp import logs

DAY = date(2026, 12, 22)


@pytest.fixture(autouse=True)
def streams(monkeypatch):
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)


def test_a_new_file_starts_each_day(tmp_path):
    now = [DAY]
    out = logs.DailyLog(tmp_path, today=lambda: now[0])
    out.write("Résumé → ok\n")
    now[0] += timedelta(days=1)
    out.write("next\n")
    out.close()
    assert (tmp_path / "server-2026-12-22.log").read_text(encoding="utf-8") == "Résumé → ok\n"
    assert (tmp_path / "server-2026-12-23.log").read_text(encoding="utf-8") == "next\n"


def test_one_day_cannot_grow_past_two_parts(tmp_path):
    out = logs.DailyLog(tmp_path, today=lambda: DAY, max_bytes=100)
    for i in range(100):
        out.write(f"line {i:04}\n")
    out.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["server-2026-12-22.earlier.log", "server-2026-12-22.log"]
    assert sum(p.stat().st_size for p in tmp_path.iterdir()) <= 240
    assert "line 0099" in (tmp_path / "server-2026-12-22.log").read_text()


def test_a_file_held_open_by_its_writer_is_emptied_once_a_day_and_keeps_working(tmp_path):
    fd = os.open(tmp_path / "ollama.err.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    try:
        os.write(fd, b"old\n")
        logs.tidy(tmp_path, DAY)
        os.write(fd, b"new\n")
        logs.tidy(tmp_path, DAY)  # the same day: left alone
        assert (tmp_path / "ollama.err.log").read_bytes() == b"new\n"
        assert (tmp_path / "ollama.err-2026-12-21.log").read_bytes() == b"old\n"
        logs.tidy(tmp_path, DAY + timedelta(days=1))
        assert (tmp_path / "ollama.err-2026-12-22.log").read_bytes() == b"new\n"
        os.write(fd, b"x" * 500)
        logs.tidy(tmp_path, DAY + timedelta(days=1), max_file=100)  # too big: not left until tomorrow
        assert (tmp_path / "ollama.err.log").stat().st_size == 0
        assert (tmp_path / "ollama.err-2026-12-22.log").stat().st_size == 104
    finally:
        os.close(fd)


def test_only_dated_logs_older_than_14_days_go(tmp_path):
    for back in range(20):
        (tmp_path / f"server-{DAY - timedelta(days=back)}.log").write_text("x")
    for other in ("update.log", "notes-2020-01-01.log", "server-old.log"):
        (tmp_path / other).write_text("mine")
    logs.tidy(tmp_path, DAY)
    dated = sorted(p.name for p in tmp_path.glob("server-2*.log"))
    assert len(dated) == 14 and dated[0] == "server-2026-12-09.log"
    assert all((tmp_path / other).exists() for other in ("update.log", "notes-2020-01-01.log", "server-old.log"))


def test_the_oldest_go_first_past_the_total_size(tmp_path):
    for back in range(5):
        (tmp_path / f"server-{DAY - timedelta(days=back)}.log").write_text("x" * 100)
    logs.tidy(tmp_path, DAY, max_total=250)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["server-2026-12-21.log", "server-2026-12-22.log"]


def test_every_line_carries_the_date_and_time(tmp_path):
    root, before = logging.getLogger(), logging.getLogger().handlers[:]
    level = root.level
    stream = logs.log_to(tmp_path)
    try:
        logging.config.dictConfig(logs.config())
        logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/home", "1.1", 200)
        logging.getLogger("uvicorn.error").info("started")
        logging.getLogger("jobapp.scanner").warning("no internet")
    finally:
        root.handlers[:] = before
        root.setLevel(level)
        for name in ("uvicorn", "uvicorn.access"):
            logging.getLogger(name).handlers.clear()
            logging.getLogger(name).propagate = True
        stream.close()
    lines = next(tmp_path.iterdir()).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and all(re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", line) for line in lines)
    assert "GET /api/home" in lines[0] and "jobapp.scanner: no internet" in lines[2]


def test_the_apps_own_info_lines_are_kept_and_other_libraries_stay_quiet():
    cfg = logs.config()
    assert cfg["loggers"]["jobapp"] == {"level": "INFO"}  # no handler of its own: each line is written once
    assert cfg["root"] == {"handlers": ["app"], "level": "WARNING"}
