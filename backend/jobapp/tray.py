"""The icon of the installed app: in the Mac's menu bar, by the clock on Windows. It shows that JobiFy is running and
does the few things that must not need the web page: open, pause, start at sign-in, update, quit."""
from __future__ import annotations

import asyncio
import logging
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from jobapp import login_item
from jobapp.models import Application, AppSettings

log = logging.getLogger(__name__)
REFRESH_S = 3
MAC = sys.platform == "darwin"


class Control:
    """What the menu shows and does; no drawing in here."""

    def __init__(self, app, port: int, quit_app: Callable[[], None]):
        self.app, self.port, self.quit_app = app, port, quit_app
        self.loop: asyncio.AbstractEventLoop | None = None
        self.message = ""

    def _request(self):
        return SimpleNamespace(app=self.app, url=SimpleNamespace(port=self.port))

    def snapshot(self) -> dict:
        from jobapp.api.update import IN_FLIGHT

        with Session(self.app.state.engine) as s:
            row = s.get(AppSettings, 1)
            waiting = s.scalar(select(func.count()).select_from(Application).where(Application.status == "needs_answer")) or 0
            sending = s.scalar(select(func.count()).select_from(Application).where(Application.status.in_(IN_FLIGHT))) or 0
        up = self.app.state.updater.status()
        account = self.app.state.account
        return {"paused": bool(row and row.paused), "waiting": waiting, "sending": sending, "busy": up["busy"],
                "update": up["latest_version"] if up["available"] else None, "at_login": login_item.enabled(),
                "new": account is not None and not account.exists(), "message": self.message}

    @staticmethod
    def title(s: dict) -> str:
        if s["message"]:
            return s["message"]
        if s["busy"]:
            return "Updating JobiFy…"
        if s["new"]:
            return "JobiFy: finish setting up"
        if s["paused"]:
            return "JobiFy is paused"
        if s["waiting"]:
            return f"JobiFy is running · {s['waiting']} need{'s' if s['waiting'] == 1 else ''} your answer"
        return "JobiFy is running"

    def open(self) -> None:
        webbrowser.open(f"http://127.0.0.1:{self.port}/")

    def toggle_pause(self) -> None:
        from jobapp.api import settings

        with Session(self.app.state.engine) as s:
            row = s.get(AppSettings, 1)
            (settings.resume if row and row.paused else settings.pause)(self._request(), s)

    def toggle_login(self) -> None:
        if not login_item.enabled() and login_item.misplaced(login_item.app_path()):
            self.message = "Move JobiFy to Applications first"
            return
        login_item.set_enabled(not login_item.enabled())

    def update(self) -> None:
        from jobapp.api import update

        async def go():
            with Session(self.app.state.engine) as s:
                return await update.start(self._request(), s)

        try:
            asyncio.run_coroutine_threadsafe(go(), self.loop).result(60)
            self.message = ""
        except HTTPException as exc:
            self.message = str(exc.detail)

    def quit(self) -> None:
        """Never in the middle of sending an application; the menu says so instead."""
        if self.snapshot()["sending"]:
            self.message = "Sending an application. Quit when it's done."
            return
        self.quit_app()


def _on_main(work: Callable[[], None]) -> None:
    if MAC:
        from PyObjCTools import AppHelper

        AppHelper.callAfter(work)
    else:
        work()


def _open_again_opens_the_page(open_page: Callable[[], None]) -> None:
    """macOS doesn't start an app twice: opening JobiFy again sends the running one this event."""
    import objc
    from Foundation import NSAppleEventManager, NSObject

    class JobiFyReopen(NSObject):
        def handle_withReply_(self, event, reply):
            open_page()

    code = lambda s: int.from_bytes(s, "big")  # noqa: E731
    handler = JobiFyReopen.alloc().init()
    objc.setAssociatedObject(NSAppleEventManager.sharedAppleEventManager(), "jobify", handler)
    NSAppleEventManager.sharedAppleEventManager().setEventHandler_andSelector_forEventClass_andEventID_(
        handler, b"handle:withReply:", code(b"aevt"), code(b"rapp"))


def run(control: Control, image: Path, alive: Callable[[], bool]) -> None:
    """Show the icon on the main thread until the server has stopped."""
    import pystray
    from PIL import Image

    state = control.snapshot()

    def do(action: Callable[[], None]):
        def clicked(icon, item):
            def work():
                try:
                    control.message = ""
                    action()
                except Exception:
                    log.exception("a menu action failed")

            threading.Thread(target=work, daemon=True).start()  # the menu never waits for the work

        return clicked

    item, menu = pystray.MenuItem, pystray.Menu
    icon = pystray.Icon("JobiFy", Image.open(image), "JobiFy", menu(
        item(lambda _: Control.title(state), None, enabled=False),
        menu.SEPARATOR,
        item("Open JobiFy", do(control.open), default=True),
        item(lambda _: "Resume" if state["paused"] else "Pause", do(control.toggle_pause), visible=lambda _: not state["new"]),
        item("Start when I sign in", do(control.toggle_login), checked=lambda _: state["at_login"]),
        item(lambda _: f"Update to {state['update']}", do(control.update),
             visible=lambda _: bool(state["update"]) and not state["busy"]),
        menu.SEPARATOR,
        item("Quit JobiFy", do(control.quit))))

    def redraw(new: dict) -> None:
        if new != state:
            state.update(new)
            icon.title = Control.title(state)
            icon.update_menu()

    def watch(icon) -> None:
        icon.visible = True
        if MAC:
            _on_main(lambda: _open_again_opens_the_page(control.open))
        wait = threading.Event()
        while alive():
            try:
                new = control.snapshot()
                _on_main(lambda new=new: redraw(new))
            except Exception:
                log.warning("the menu could not be refreshed", exc_info=True)
            for _ in range(REFRESH_S * 2):
                if not alive():
                    break
                wait.wait(0.5)
        _on_main(icon.stop)

    icon.run(setup=watch)
