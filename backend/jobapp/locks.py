import asyncio


class PortalLocks:
    """One asyncio.Lock per portal, shared by the scanner and the apply queue.

    Both drive the portal's single browser context, so only one may use it at a time.
    """

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}

    def get(self, portal: str) -> asyncio.Lock:
        return self._locks.setdefault(portal, asyncio.Lock())
