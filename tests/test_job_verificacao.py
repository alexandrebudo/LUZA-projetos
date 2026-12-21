"""O script do Job de verificação (gitops/.../verificacao.yaml) rodando de verdade contra a aplicação."""

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
MANIFESTO = RAIZ / "gitops" / "apps" / "cadastro-projetos" / "base" / "verificacao.yaml"


def _script_do_job() -> str:
    texto = MANIFESTO.read_text(encoding="utf-8")
    bloco = texto.split("args:\n            - |\n", 1)[1]
    linhas = [linha[14:] if linha.startswith(" " * 14) else linha.strip() for linha in bloco.splitlines()]
    return "\n".join(linhas)


def _porta_livre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def app_na_versao_abc1234():
    porta = _porta_livre()
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{tempfile.mkdtemp()}/j.db",
        "APP_VERSION": "abc1234",
        "UVICORN_ROOT_PATH": "/projetos",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(porta)],
        cwd=RAIZ,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{porta}"
    for _ in range(50):
        try:
            urllib.request.urlopen(url + "/health", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    yield url
    proc.terminate()
    proc.wait(timeout=10)


def _rodar(base, versao, espera="3"):
    env = {**os.environ, "BASE_URL": base, "VERSAO_ESPERADA": versao, "ESPERA_S": espera}
    return subprocess.run([sys.executable, "-c", _script_do_job()], env=env, capture_output=True, text=True, timeout=60)


def test_passa_quando_a_versao_esperada_responde(app_na_versao_abc1234):
    r = _rodar(app_na_versao_abc1234, "abc1234")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "VERIFICACAO OK: versao abc1234" in r.stdout
    assert "GET /docs -> 200" in r.stdout and "GET /api/v1/catalogo/projetos?limit=1 -> 200" in r.stdout


def test_falha_se_ainda_responde_a_versao_antiga(app_na_versao_abc1234):
    r = _rodar(app_na_versao_abc1234, "fff0000")
    assert r.returncode == 1 and "respondeu abc1234" in r.stdout and "nao respondeu" in r.stdout


def test_falha_se_o_servico_nao_existe():
    r = _rodar(f"http://127.0.0.1:{_porta_livre()}", "abc1234", espera="1")
    assert r.returncode == 1 and "aguardando o servico" in r.stdout
