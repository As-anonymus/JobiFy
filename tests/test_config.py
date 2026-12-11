import asyncio
from pathlib import Path

import pytest

from jobapp import config
from jobapp.config import Settings, data_dir

REPO = Path(__file__).resolve().parent.parent


def test_data_dir_defaults_to_repo_data_from_any_cwd(monkeypatch, tmp_path):
    monkeypatch.delenv("JOBAPP_DATA_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert data_dir() == REPO / "data"


def test_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBAPP_DATA_DIR", str(tmp_path / "elsewhere"))
    assert data_dir() == tmp_path / "elsewhere"


def test_settings_data_dir_matches_resolver(monkeypatch, tmp_path):
    monkeypatch.delenv("JOBAPP_DATA_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert Settings(owner_email="o@example.com").data_dir == data_dir() == REPO / "data"
    monkeypatch.setenv("JOBAPP_DATA_DIR", str(tmp_path / "x"))
    assert Settings(owner_email="o@example.com").data_dir == data_dir() == tmp_path / "x"


class Stop(Exception):
    pass


@pytest.mark.parametrize("module, args", [
    ("jobapp.portals.naukri.login", ()),
    ("jobapp.portals.naukri.probe", ("python", "Pune")),
])
def test_scripts_work_without_owner_email(monkeypatch, tmp_path, module, args):
    import importlib

    mod = importlib.import_module(module)
    monkeypatch.delenv("JOBAPP_OWNER_EMAIL", raising=False)
    monkeypatch.setenv("JOBAPP_DATA_DIR", str(tmp_path))
    config.get_settings.cache_clear()
    monkeypatch.setattr(mod, "use_system_trust", lambda: None)
    seen = []

    def fake_browser(path, **kw):
        seen.append(path)
        raise Stop

    monkeypatch.setattr(mod, "BrowserManager", fake_browser)
    with pytest.raises(Stop):
        asyncio.run(mod.main(*args))
    assert seen == [tmp_path]


def test_resume_path_defaults_under_data_dir(tmp_path):
    from jobapp.config import Settings

    s = Settings(owner_email="o@example.com", data_dir=tmp_path)
    assert s.resume_path == tmp_path / "resume" / "resume.pdf"


def test_resume_path_falls_back_to_the_pdf_in_the_resume_folder(tmp_path):
    from jobapp.config import Settings

    (tmp_path / "resume").mkdir()
    (tmp_path / "resume" / "My_CV.pdf").write_bytes(b"%PDF-1.4")
    s = Settings(owner_email="o@example.com", data_dir=tmp_path)
    assert s.resume_path == tmp_path / "resume" / "My_CV.pdf"
