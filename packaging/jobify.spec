# PyInstaller recipe for the Mac app and the Windows program: python packaging/build.py runs it.
import os
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
ICON = str(ROOT / "frontend" / "public" / "icon-512.png")
MAC = sys.platform == "darwin"

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "backend")],
    datas=[(os.environ.get("JOBIFY_SCREENS") or str(ROOT / "frontend" / "dist"), "frontend/dist"), (str(ROOT / "pyproject.toml"), "."),
           (str(ROOT / "CHANGELOG.md"), "."), (str(ROOT / "LICENSE"), "."), *collect_data_files("jobapp")],
    hiddenimports=[*collect_submodules("jobapp"), *collect_submodules("keyring.backends"),
                   *collect_submodules("uvicorn"), *collect_submodules("pystray")],
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="JobiFy", console=False, icon=ICON)
coll = COLLECT(exe, a.binaries, a.datas, name="JobiFy")
if MAC:
    app = BUNDLE(coll, name="JobiFy.app", icon=ICON, bundle_identifier="com.jobify.app", version=VERSION,
                 info_plist={"LSUIElement": True, "LSMinimumSystemVersion": "12.0", "NSHighResolutionCapable": True})
