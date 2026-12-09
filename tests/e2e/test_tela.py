"""E2E do fluxo crítico pela tela (Playwright). Rodar: pytest tests/e2e --browser chromium"""

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

pytest.importorskip("playwright")


def _porta_livre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def servidor():
    porta = _porta_livre()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{tempfile.mkdtemp()}/e2e.db"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(porta)], env=env)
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


def _cadastrar(page, aba, campos, selects=None):
    page.click(f"nav button[data-s='{aba}']")
    page.wait_for_selector("#form button[type=submit]")
    for nome, valor in (selects or {}).items():
        page.select_option(f"select[name={nome}]", index=valor)
    for nome, valor in campos.items():
        page.fill(f"[name={nome}]", valor)
    page.click("#form button[type=submit]")
    page.wait_for_function("document.querySelector('#msg')?.textContent.length > 0")
    return page.inner_text("#msg")


def test_cadastro_completo_da_hierarquia_ate_o_catalogo(page, servidor):
    erros = []
    page.on("pageerror", lambda e: erros.append(str(e)))  # erros de JavaScript
    page.goto(servidor)
    assert _cadastrar(page, "tipos-empresa", {"nome": "Cliente"}) == "Cadastrado."
    assert _cadastrar(page, "empresas", {"razao_social": "ACME"}, {"tipo_empresa_id": 1}) == "Cadastrado."
    assert _cadastrar(page, "departamentos", {"nome": "TI"}, {"empresa_id": 1}) == "Cadastrado."
    assert (
        _cadastrar(page, "centros-custo", {"codigo": "CC1", "nome": "Sistemas"}, {"departamento_id": 1})
        == "Cadastrado."
    )
    assert _cadastrar(page, "contratos", {"numero": "CT1"}, {"centro_custo_id": 1}) == "Cadastrado."
    assert _cadastrar(page, "servicos", {"nome": "Sustentação"}, {"contrato_id": 1}) == "Cadastrado."
    assert _cadastrar(page, "projetos", {"codigo": "P1", "nome": "Portal"}, {"servico_id": 1}) == "Cadastrado."
    assert "P1" in page.inner_text("#tabela")

    # caminho triste: código duplicado mostra erro na tela
    page.click("#novo")
    msg = _cadastrar(page, "projetos", {"codigo": "P1", "nome": "Outro"}, {"servico_id": 1})
    assert "duplicado" in msg

    # caminho triste: excluir serviço com projeto é bloqueado
    page.click("nav button[data-s='servicos']")
    page.click("tbody tr >> nth=0")
    page.once("dialog", lambda d: d.accept())
    page.click("#excluir")
    page.wait_for_function("document.querySelector('#msg')?.textContent.includes('vinculados')")

    resposta = page.request.get(servidor + "/api/v1/catalogo/projetos/P1").json()
    assert resposta["empresa"]["razao_social"] == "ACME"
    assert erros == []


def test_trocar_de_aba_antes_do_filtro_carregar(page, servidor):
    """Regressão (TST-06): com rede lenta, a lista do filtro da aba anterior caía na aba nova
    (opções erradas no filtro) ou gerava erro de script quando a aba nova não tem filtro."""
    erros = []
    page.on("pageerror", lambda e: erros.append(str(e)))

    def atrasar(route):
        page.wait_for_timeout(400)
        route.continue_()

    page.route("**/api/v1/empresas?limit=1000", atrasar)

    # aba nova COM filtro: não pode receber as empresas
    page.goto(servidor + "/#tipos-empresa")
    page.wait_for_selector("#form button[type=submit]")
    page.click("nav button[data-s='departamentos']")
    page.click("nav button[data-s='contratos']")
    page.wait_for_timeout(1200)
    assert "ACME" not in page.inner_text("#fpai")

    # aba nova SEM filtro: não pode dar erro de script
    page.goto(servidor + "/#tipos-empresa")
    page.wait_for_selector("#form button[type=submit]")
    page.click("nav button[data-s='departamentos']")
    page.click("nav button[data-s='tipos-empresa']")
    page.wait_for_timeout(1200)
    assert erros == []


def test_tabela_da_aba_anterior_nao_aparece_na_aba_nova(page, servidor):
    """Mesma classe de defeito: a listagem atrasada de uma aba não pode ser desenhada em outra."""

    def atrasar(route):
        page.wait_for_timeout(400)
        route.continue_()

    page.goto(servidor + "/#tipos-empresa")
    page.wait_for_selector("#form button[type=submit]")
    page.route("**/api/v1/empresas?ativo=true", atrasar)
    page.click("nav button[data-s='empresas']")
    page.click("nav button[data-s='servicos']")
    page.wait_for_timeout(1200)
    tabela = page.inner_text("#tabela")
    assert "ACME" not in tabela and "Sustentação" in tabela
    assert page.inner_text("#form h2") == "Novo serviço"
