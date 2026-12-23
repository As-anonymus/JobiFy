"""The app's log files: a new one each day with the time on every line, kept for KEEP_DAYS and never past a size limit.

`server-YYYY-MM-DD.log` is written by this process. Files that something else holds open for us (launchd's
server.out/err.log, the local AI's ollama.out/err.log) are emptied into a dated file once a day instead."""
from __future__ import annotations

import asyncio
import copy
import logging
import re
import shutil
import sys
import threading
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

from uvicorn.config import LOGGING_CONFIG

log = logging.getLogger(__name__)

KEEP_DAYS = 14
MAX_FILE_BYTES = 20_000_000  # one day's file; past it the day starts over, keeping one earlier part
MAX_TOTAL_BYTES = 200_000_000  # all dated files together
TIDY_EVERY_SECONDS = 60 * 60
HELD_OPEN = ("server.out", "server.err", "ollama.out", "ollama.err")
DATED = re.compile(r"^(?:server|(?:server|ollama)\.(?:out|err))-(\d{4}-\d{2}-\d{2})(?:\.earlier)?\.log$")


class DailyLog:
    """A text stream (for stdout and stderr) that moves to a new file at midnight."""

    encoding = "utf-8"

    def __init__(self, folder: Path, name: str = "server", today: Callable[[], date] = date.today,
                 max_bytes: int = MAX_FILE_BYTES) -> None:
        self._folder, self._name, self._today, self._max = Path(folder), name, today, max_bytes
        self._folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._day: date | None = None
        self._file = None

    def _path(self, end: str = ".log") -> Path:
        return self._folder / f"{self._name}-{self._day.isoformat()}{end}"

    def _open(self) -> None:
        day = self._today()
        full = self._file is not None and self._file.tell() > self._max
        if self._file is not None and day == self._day and not full:
            return
        if self._file is not None:
            self._file.close()
        if full and day == self._day:
            self._path().replace(self._path(".earlier.log"))
        self._day = day
        self._file = open(self._path(), "a", encoding="utf-8", errors="replace", buffering=1)  # noqa: SIM115

    def write(self, text: str) -> int:
        with self._lock:
            try:
                self._open()
                self._file.write(text)
            except (OSError, ValueError):  # a full disk must not stop the app
                pass
        return len(text)

    def flush(self) -> None:
        with self._lock:
            try:
                if self._file is not None and not self._file.closed:
                    self._file.flush()
            except OSError:
                pass

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def close(self) -> None:
        with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None


def log_to(folder: Path) -> DailyLog:
    """Send everything this process prints to the day's server log in `folder`."""
    stream = DailyLog(folder)
    sys.stdout = sys.stderr = stream
    return stream


def config() -> dict:
    """uvicorn's logging with the date and time on each line, for the app's own messages too."""
    cfg = copy.deepcopy(LOGGING_CONFIG)
    for name in ("default", "access"):
        f = cfg["formatters"][name]
        f["fmt"], f["use_colors"] = "%(asctime)s " + f["fmt"], False
    cfg["formatters"]["app"] = {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}
    cfg["handlers"]["app"] = {"class": "logging.StreamHandler", "formatter": "app", "stream": "ext://sys.stderr"}
    cfg["root"] = {"handlers": ["app"], "level": "WARNING"}
    cfg["loggers"]["jobapp"] = {"level": "INFO"}  # what the app did, not only what went wrong
    return cfg


def _empty_into(source: Path, dest: Path, max_bytes: int) -> None:
    """Append the end of `source` to `dest`, then empty it (its writer appends, so it carries on from the start)."""
    with open(source, "rb+") as src, open(dest, "ab") as out:
        src.seek(max(0, source.stat().st_size - max_bytes))
        shutil.copyfileobj(src, out)
        src.truncate(0)


def tidy(folder: Path, today: date | None = None, max_file: int = MAX_FILE_BYTES,
         max_total: int = MAX_TOTAL_BYTES) -> None:
    """Date the files others hold open, drop what is older than KEEP_DAYS, and stay under the total size."""
    today = today or date.today()
    folder = Path(folder)
    if not folder.is_dir():
        return
    for name in HELD_OPEN:
        source = folder / f"{name}.log"
        yesterday = folder / f"{name}-{(today - timedelta(days=1)).isoformat()}.log"
        try:
            size = source.stat().st_size
            if size and (size > max_file or not yesterday.exists()):
                _empty_into(source, yesterday, max_file)
        except FileNotFoundError:
            continue
        except OSError as e:
            log.warning("could not tidy %s: %s", source.name, e)
    dated = []
    for p in folder.iterdir():
        if m := DATED.match(p.name):
            dated.append((m.group(1), p.name, p))
    oldest = (today - timedelta(days=KEEP_DAYS - 1)).isoformat()
    total = 0
    for day, _, p in sorted(dated, reverse=True):  # newest first
        try:
            total += p.stat().st_size
            if day < oldest or (total > max_total and day != today.isoformat()):
                p.unlink()
        except OSError as e:
            log.warning("could not remove %s: %s", p.name, e)


async def loop(folder: Path) -> None:
    while True:
        try:
            await asyncio.to_thread(tidy, folder)
        except Exception:
            log.exception("tidying the logs failed")
        await asyncio.sleep(TIDY_EVERY_SECONDS)
