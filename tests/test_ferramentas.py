"""Ferramentas de entrega (ADR-004): scripts/ambiente.py e scripts/verificar.sh.

O pipeline promove versões só pelo gerador e decide reverter pela verificação; os dois precisam ser à prova de erro.
"""

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("ambiente", RAIZ / "scripts" / "ambiente.py")
ambiente = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ambiente)


def test_ambiente_vazio_tem_so_o_namespace():
    texto = ambiente.conteudo("hml")
    assert (
        "namespace: cadastro-projetos-hml" in texto and "cadastro-projetos/base" not in texto and "newTag" not in texto
    )


def test_ambiente_publicado_aponta_imagem_do_acr_na_tag():
    texto = ambiente.conteudo("dev", "acrbudolab42", "3cc1b5c")
    assert "../../apps/cadastro-projetos/base" in texto
    assert "newName: acrbudolab42.azurecr.io/cadastro-projetos" in texto
    assert "newTag: 3cc1b5c" in texto
    assert "namespace: cadastro-projetos-dev" in texto
    assert "value: nginx-dev" in texto  # ingress compartilhado do ambiente (ADR-004)


def test_cada_ambiente_usa_o_proprio_ingress():
    for amb in ("dev", "hml", "prd"):
        assert f"value: nginx-{amb}" in ambiente.conteudo(amb, "acrbudolab42", "3cc1b5c")


@pytest.mark.parametrize(
    ("amb", "acr", "tag"),
    [
        ("qa", None, None),  # ambiente inexistente
        ("dev", "acrbudolab42", None),  # só um dos dois
        ("dev", None, "3cc1b5c"),
        ("dev", "ACR_Maiusculo", "3cc1b5c"),  # nome de ACR inválido
        ("dev", "acr", "3cc1b5c"),  # curto demais
        ("dev", "acrbudolab42", "latest"),  # tag mutável não entra
        ("dev", "acrbudolab42", "3cc1b5c; rm -rf"),  # injeção
        ("dev", "acrbudolab42", "abc12"),  # SHA curto demais
    ],
)
def test_recusa_parametros_invalidos(amb, acr, tag):
    with pytest.raises(ValueError):
        ambiente.conteudo(amb, acr, tag)


def test_le_a_tag_publicada_e_vazio_quando_nao_ha(tmp_path):
    (tmp_path / "dev").mkdir()
    (tmp_path / "prd").mkdir()
    (tmp_path / "dev" / "kustomization.yaml").write_text(ambiente.conteudo("dev", "acrbudolab42", "3cc1b5c"))
    (tmp_path / "prd" / "kustomization.yaml").write_text(ambiente.conteudo("prd"))
    assert ambiente.tag_publicada("dev", tmp_path) == "3cc1b5c"
    assert ambiente.tag_publicada("prd", tmp_path) == ""


def test_cli_devolve_erro_sem_escrever_arquivo():
    antes = (RAIZ / "gitops/envs/dev/kustomization.yaml").read_text()
    assert ambiente.main(["gerar", "dev", "--acr", "X", "--tag", "zz"]) == 2
    assert (RAIZ / "gitops/envs/dev/kustomization.yaml").read_text() == antes


@pytest.mark.parametrize("amb", ["dev", "hml", "prd"])
def test_arquivos_versionados_estao_como_o_gerador_produziria(amb):
    atual = (RAIZ / f"gitops/envs/{amb}/kustomization.yaml").read_text()
    tag = ambiente.tag_publicada(amb)
    if tag:
        acr = atual.split("newName: ")[1].split(".azurecr.io")[0]
        assert atual == ambiente.conteudo(amb, acr, tag)
    else:
        assert atual == ambiente.conteudo(amb)


@pytest.mark.skipif(not shutil.which("kustomize") and not shutil.which("kubectl"), reason="sem kustomize/kubectl")
@pytest.mark.parametrize("amb", ["dev", "hml", "prd"])
def test_manifestos_renderizam_com_versao_publicada(tmp_path, amb):
    destino = tmp_path / "gitops"
    shutil.copytree(RAIZ / "gitops", destino)
    (destino / "envs" / amb / "kustomization.yaml").write_text(ambiente.conteudo(amb, "acrbudolab42", "3cc1b5c"))
    cmd = ["kustomize", "build"] if shutil.which("kustomize") else ["kubectl", "kustomize"]
    saida = subprocess.run([*cmd, str(destino / "envs" / amb)], capture_output=True, text=True, check=True).stdout  # noqa: S603
    assert f"namespace: cadastro-projetos-{amb}" in saida
    assert "image: acrbudolab42.azurecr.io/cadastro-projetos:3cc1b5c" in saida
    assert "kind: PersistentVolumeClaim" in saida and "runAsNonRoot: true" in saida
    assert f"ingressClassName: nginx-{amb}" in saida and "path: /projetos(/|$)(.*)" in saida
    assert "type: LoadBalancer" not in saida  # IP só no ingress compartilhado
    assert (
        "name: cadastro-projetos-verificacao-3cc1b5c" in saida
        and "name: VERSAO_ESPERADA\n          value: 3cc1b5c" in saida
    )
    assert "app: cadastro-projetos-verificacao" in saida  # pod do Job fora do seletor do Service


# ---------------------------------------------------------------- verificar.sh (dublês de az, kubectl e curl)

DUBLES = {
    "az": "#!/bin/sh\nexit 0\n",
    "kubelogin": "#!/bin/sh\nexit 0\n",
    "kubectl": """#!/bin/sh
[ -n "$KUBECTL_LOG" ] && echo "$*" >> "$KUBECTL_LOG"
case "$*" in
  *"get deploy"*) printf '%s' "$FAKE_IMAGEM" ;;
  *"rollout status"*) exit "${FAKE_ROLLOUT:-0}" ;;
  *"get job"*Complete*) printf '%s' "${FAKE_JOB_OK-True}" ;;
  *"get job"*Failed*) printf '%s' "$FAKE_JOB_FALHOU" ;;
  *"logs job/"*) echo "VERIFICACAO OK: versao abc1234" ;;
  *"get ingress"*ingressClassName*) printf '%s' "${FAKE_CLASSE-nginx-dev}" ;;
  *"get ingress"*) printf '%s' "$FAKE_IP" ;;
  *) exit 0 ;;
esac
""",
    "curl": '#!/bin/sh\n[ -n "$CURL_LOG" ] && echo "$*" >> "$CURL_LOG"\nprintf \'%s\' "${FAKE_HTTP:-200}"\n',
    "sleep": "#!/bin/sh\nexit 0\n",
}


def rodar(tmp_path, **fake):
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for nome, corpo in DUBLES.items():
        (bin_ / nome).write_text(corpo)
        (bin_ / nome).chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "AKS_NAME": "aks",
        "AKS_RG": "rg",
        "LIMITE_S": "2",
        "GITHUB_STEP_SUMMARY": str(tmp_path / "resumo.md"),
        "FAKE_IMAGEM": "acrx.azurecr.io/cadastro-projetos:abc1234",
        "FAKE_IP": "20.1.2.3",
        **fake,
    }
    return subprocess.run(  # noqa: S603
        ["bash", str(RAIZ / "scripts/verificar.sh"), "dev", "abc1234"],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_sucesso_quando_flux_aplicou_rollout_ok_e_job_do_cluster_concluiu(tmp_path):
    curl_log = tmp_path / "curl.log"
    r = rodar(tmp_path, CURL_LOG=str(curl_log))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OK: dev publicado" in r.stdout and "VERIFICACAO OK" in r.stdout
    resumo = (tmp_path / "resumo.md").read_text()
    assert "http://20.1.2.3/projetos/" in resumo and "/projetos/docs" in resumo
    assert not curl_log.exists()  # por padrão não acessa de fora: o ingress só aceita IPS_PERMITIDOS


def test_falha_se_o_flux_nao_aplica_a_tag_no_prazo(tmp_path):
    r = rodar(tmp_path, FAKE_IMAGEM="acrx.azurecr.io/cadastro-projetos:velha00")
    assert r.returncode != 0 and "não aplicou a tag" in r.stdout


def test_falha_se_o_rollout_nao_conclui(tmp_path):
    assert rodar(tmp_path, FAKE_ROLLOUT="1").returncode != 0


def test_falha_se_a_verificacao_no_cluster_falha(tmp_path):
    r = rodar(tmp_path, FAKE_JOB_OK="", FAKE_JOB_FALHOU="True")
    assert r.returncode != 0 and "verificação dentro do cluster falhou" in r.stdout
    assert "saída do Job cadastro-projetos-verificacao-abc1234" in r.stdout  # logs para diagnóstico


def test_falha_se_o_job_de_verificacao_nao_termina(tmp_path):
    r = rodar(tmp_path, FAKE_JOB_OK="", FAKE_JOB_FALHOU="")
    assert r.returncode != 0 and "não terminou a tempo" in r.stdout


def test_falha_se_o_ingress_esta_na_classe_errada(tmp_path):
    r = rodar(tmp_path, FAKE_CLASSE="nginx-prd")
    assert r.returncode != 0 and "esperado nginx-dev" in r.stdout


def test_falha_se_o_ingress_nao_recebe_ip(tmp_path):
    r = rodar(tmp_path, FAKE_IP="")
    assert r.returncode != 0 and "ingress sem IP público" in r.stdout


def test_verificacao_externa_e_opcional_e_explica_falha_de_ip(tmp_path):
    assert rodar(tmp_path, VERIFICAR_EXTERNO="1").returncode == 0
    r = rodar(tmp_path, VERIFICAR_EXTERNO="1", FAKE_HTTP="000")
    assert r.returncode != 0 and "IPS_PERMITIDOS" in r.stdout


def test_consulta_o_namespace_e_o_job_da_versao(tmp_path):
    log = tmp_path / "kubectl.log"
    assert rodar(tmp_path, KUBECTL_LOG=str(log)).returncode == 0
    chamadas = log.read_text()
    assert "-n cadastro-projetos-dev get deploy" in chamadas and "-n cadastro-projetos-dev get ingress" in chamadas
    assert "-n cadastro-projetos-dev get job cadastro-projetos-verificacao-abc1234" in chamadas
    assert "-n dev " not in chamadas
