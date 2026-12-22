"""Is this computer online? A dropped connection is not a job site's fault: scans and applies ask here before
they blame a site, and the scheduler asks again until the connection is back."""
from __future__ import annotations

import asyncio
import re

from jobapp.portals.base import PortalOffline

NO_INTERNET = "No internet, waiting"
OFFLINE = "offline"  # PortalState.health while the connection is down

# Two sites the app already talks to: one that answers is enough. Only a connection is opened, nothing is sent.
HOSTS = (("www.naukri.com", 443), ("www.google.com", 443))
CONNECT_TIMEOUT_S = 5.0
# Chrome's own words for "this computer lost its connection" (a site that is down reads differently).
_LOST = re.compile(r"ERR_(INTERNET_DISCONNECTED|NETWORK_CHANGED)")


async def _reaches(host: str, port: int) -> bool:
    try:
        async with asyncio.timeout(CONNECT_TIMEOUT_S):
            _, writer = await asyncio.open_connection(host, port)
    except (OSError, TimeoutError):
        return False
    writer.close()
    return True


async def online() -> bool:
    return any(await asyncio.gather(*(_reaches(h, p) for h, p in HOSTS)))


async def caused_by_drop(error: Exception | str | None) -> bool:
    """The failure came from this computer's connection, not from the site."""
    if isinstance(error, PortalOffline) or _LOST.search(str(error or "")):
        return True
    return not await online()
