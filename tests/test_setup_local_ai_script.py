"""scripts/setup-local-ai.sh with a fake ollama and curl on PATH (nothing is installed or downloaded)."""
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "setup-local-ai.sh"


def fake(bin_dir: Path, name: str, body: str) -> None:
    p = bin_dir / name
    p.write_text("#!/bin/bash\n" + body)
    p.chmod(0o755)


def test_with_ollama_installed_it_downloads_both_models(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "pulls.log"
    fake(bin_dir, "ollama", f'echo "$@" >> "{log}"\n')
    fake(bin_dir, "curl", "exit 0\n")  # Ollama answers at once
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)}
    r = subprocess.run(["/bin/bash", str(SCRIPT)], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == ["pull hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M",
                                            "pull hf.co/ggml-org/embeddinggemma-300M-GGUF"]
    assert "Profile > Email & AI > Local" in r.stdout


def test_the_models_match_the_ones_the_app_uses():
    from jobapp.bank_similar import EMBED_MODEL
    from jobapp.local_llm import DEFAULT_MODEL
    text = SCRIPT.read_text()
    assert DEFAULT_MODEL in text and EMBED_MODEL.removesuffix(":latest") in text
