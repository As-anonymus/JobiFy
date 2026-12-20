"""What to call the computer JobiFy runs on, in messages the owner reads ("log in on the PC")."""
from __future__ import annotations

import sys


def machine_name(platform: str = sys.platform) -> str:
    if platform == "darwin":
        return "Mac"
    if platform.startswith("win"):
        return "PC"
    return "computer"


MACHINE = machine_name()
