"""Testes do deploy/promover.sh contra um repositório gitops falso (git local, sem Azure)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "deploy" / "promover.sh"
pytestmark = pytest.mark.skipif(not shutil.which("kustomize"), reason="kustomize não instalado")


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _env_kustomization(amb):
    return f"namespace: {amb}\nresources:\n  - namespace.yaml\n"


@pytest.fixture
def gitops(tmp_path):
    """Repositório gitops no layout do budo-lab: main com envs/dev e envs/hml; branch prd com envs/prd."""
    origem = tmp_path / "gitops.git"
    trabalho = tmp_path / "semente"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origem))
    _git(tmp_path, "clone", "-q", str(origem), str(trabalho))
    _git(trabalho, "config", "user.email", "t@t")
    _git(trabalho, "config", "user.name", "t")
    for amb in ("dev", "hml"):
        d = trabalho / "envs" / amb
        d.mkdir(parents=True)
        (d / "kustomization.yaml").write_text(_env_kustomization(amb))
        (d / "namespace.yaml").write_text(f"apiVersion: v1\nkind: Namespace\nmetadata: {{name: {amb}}}\n")
    _git(trabalho, "add", "-A")
    _git(trabalho, "commit", "-q", "-m", "inicial")
    _git(trabalho, "push", "-q", "origin", "main")
    _git(trabalho, "checkout", "-q", "-b", "prd")
    d = trabalho / "envs" / "prd"
    d.mkdir(parents=True)
    (d / "kustomization.yaml").write_text(_env_kustomization("prd"))
    (d / "namespace.yaml").write_text("apiVersion: v1\nkind: Namespace\nmetadata: {name: prd}\n")
    _git(trabalho, "add", "-A")
    _git(trabalho, "commit", "-q", "-m", "prd")
    _git(trabalho, "push", "-q", "origin", "prd")
    return origem


def _promover(gitops, amb, tag, **extra):
    env = {
        **os.environ,
        "GITOPS_URL": str(gitops),
        "ACR_NAME": "acrbudolab42",
        "IPS_PERMITIDOS": "200.100.50.25/32, 10.0.0.0/8",
        **extra,
    }
    env.pop("ADO_TOKEN", None)
    return subprocess.run(["bash", str(SCRIPT), amb, tag], env=env, capture_output=True, text=True)


def _arquivo(gitops, ramo, caminho, tmp_path):
    destino = tmp_path / f"leitura-{ramo.replace('/', '-')}"
    if not destino.exists():
        _git(tmp_path, "clone", "-q", "-b", ramo, str(gitops), str(destino))
    else:
        _git(destino, "pull", "-q")
    return (destino / caminho).read_text()


def _build(gitops, ramo, amb, tmp_path):
    destino = tmp_path / f"build-{amb}"
    _git(tmp_path, "clone", "-q", "-b", ramo, str(gitops), str(destino))
    return subprocess.run(
        ["kustomize", "build", str(destino / "envs" / amb)], capture_output=True, text=True, check=True
    ).stdout


def test_dev_recebe_imagem_e_restricao_de_ip(gitops, tmp_path):
    r = _promover(gitops, "dev", "abc1234")
    assert r.returncode == 0, r.stderr
    saida = _build(gitops, "main", "dev", tmp_path)
    assert "image: acrbudolab42.azurecr.io/cadastro-projetos:abc1234" in saida
    assert "200.100.50.25/32" in saida and "10.0.0.0/8" in saida
    assert "namespace: dev" in saida


def test_commit_registra_anterior_e_origem(gitops, tmp_path):
    _promover(gitops, "dev", "abc1234")
    _promover(gitops, "dev", "def5678", ORIGEM_URL="https://github.com/x/y/commit/def5678")
    trabalho = tmp_path / "log"
    _git(tmp_path, "clone", "-q", str(gitops), str(trabalho))
    msg = subprocess.run(["git", "log", "-1", "--format=%B"], cwd=trabalho, capture_output=True, text=True).stdout
    assert msg.startswith("deploy(cadastro-projetos): dev -> def5678")
    assert "Anterior: abc1234" in msg and "commit/def5678" in msg


def test_mesma_tag_nao_gera_commit(gitops):
    _promover(gitops, "dev", "abc1234")
    r = _promover(gitops, "dev", "abc1234")
    assert r.returncode == 0 and "nada a fazer" in r.stdout


def test_hml_recusa_tag_que_nao_passou_em_dev(gitops):
    _promover(gitops, "dev", "abc1234")
    r = _promover(gitops, "hml", "fff9999")
    assert r.returncode != 0 and "hml só recebe a tag que está em dev" in r.stderr


def test_hml_aceita_a_tag_de_dev(gitops, tmp_path):
    _promover(gitops, "dev", "abc1234")
    r = _promover(gitops, "hml", "abc1234")
    assert r.returncode == 0, r.stderr
    assert "cadastro-projetos:abc1234" in _build(gitops, "main", "hml", tmp_path)


def test_prd_recusa_tag_que_nao_esta_em_hml(gitops):
    _promover(gitops, "dev", "abc1234")
    r = _promover(gitops, "prd", "abc1234", DRY_RUN="1")
    assert r.returncode != 0 and "prd só recebe a tag que está em hml" in r.stderr


def test_prd_prepara_release_a_partir_da_branch_prd(gitops):
    _promover(gitops, "dev", "abc1234")
    _promover(gitops, "hml", "abc1234")
    r = _promover(gitops, "prd", "abc1234", DRY_RUN="1")
    assert r.returncode == 0, r.stderr
    assert "deploy(cadastro-projetos): prd -> abc1234" in r.stdout
    assert "envs/prd/kustomization.yaml" in r.stdout and "DRY_RUN" in r.stdout


@pytest.mark.parametrize("ips", ["0.0.0.0/0", "meu-ip", "300.1.1/32", ""])
def test_ips_invalidos_ou_abertos_bloqueiam_o_deploy(gitops, ips):
    r = _promover(gitops, "dev", "abc1234", IPS_PERMITIDOS=ips)
    assert r.returncode != 0
    assert "IPS_PERMITIDOS" in r.stderr or "0.0.0.0/0" in r.stderr


@pytest.mark.parametrize("tag", ["latest", "ABC1234", "abc", "abc1234; rm -rf /"])
def test_tag_invalida_e_recusada(gitops, tag):
    r = _promover(gitops, "dev", tag)
    assert r.returncode == 2 and "tag inválida" in r.stderr


def test_ambiente_inexistente_no_gitops_falha_com_mensagem(gitops, tmp_path):
    # remove envs/dev para simular lab não provisionado
    trabalho = tmp_path / "quebra"
    _git(tmp_path, "clone", "-q", str(gitops), str(trabalho))
    _git(trabalho, "config", "user.email", "t@t")
    _git(trabalho, "config", "user.name", "t")
    shutil.rmtree(trabalho / "envs" / "dev")
    _git(trabalho, "commit", "-qam", "remove dev")
    _git(trabalho, "push", "-q", "origin", "main")
    r = _promover(gitops, "dev", "abc1234")
    assert r.returncode != 0 and "lab não provisionado" in r.stderr
