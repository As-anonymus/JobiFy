import asyncio

import pytest
import truststore
import uvicorn

from jobapp import tls


class Injected(Exception):
    pass


def test_use_system_trust_injects_truststore(monkeypatch):
    calls = []
    monkeypatch.setattr(truststore, "inject_into_ssl", lambda: calls.append(1))
    tls.use_system_trust()
    assert calls == [1]


def _boom():
    raise Injected


def test_server_main_uses_system_trust_first(monkeypatch):
    import jobapp.__main__ as m

    monkeypatch.setattr(m, "use_system_trust", _boom)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: pytest.fail("server started before TLS setup"))
    with pytest.raises(Injected):
        m.main(["serve"])


@pytest.mark.parametrize("module, args", [
    ("jobapp.portals.naukri.login", ()),
    ("jobapp.portals.naukri.probe", ("python", "Pune")),
])
def test_scripts_use_system_trust_first(monkeypatch, module, args):
    import importlib

    mod = importlib.import_module(module)
    monkeypatch.setattr(mod, "use_system_trust", _boom)
    monkeypatch.setattr(mod, "BrowserManager", lambda *a, **k: pytest.fail("browser started before TLS setup"))
    with pytest.raises(Injected):
        asyncio.run(mod.main(*args))
