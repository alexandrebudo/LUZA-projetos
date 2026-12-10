import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/teste.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cliente:
        yield cliente


def _post(c, slug, dados, esperado=201):
    r = c.post(f"/api/v1/{slug}", json=dados)
    assert r.status_code == esperado, r.text
    return r.json()


@pytest.fixture(scope="module")
def estrutura(c):
    te = _post(c, "tipos-empresa", {"nome": "Cliente"})
    em = _post(c, "empresas", {"razao_social": "ACME S.A.", "cnpj": "00.000.000/0001-00", "tipo_empresa_id": te["id"]})
    dp = _post(c, "departamentos", {"nome": "TI", "empresa_id": em["id"]})
    cc = _post(c, "centros-custo", {"codigo": "CC-100", "nome": "Sistemas", "departamento_id": dp["id"]})
    ct = _post(
        c,
        "contratos",
        {
            "numero": "CT-2026-01",
            "centro_custo_id": cc["id"],
            "data_inicio": "2026-01-01",
            "data_fim": "2026-12-31",
            "valor": "150000.00",
        },
    )
    sv = _post(c, "servicos", {"nome": "Sustentação", "contrato_id": ct["id"]})
    p1 = _post(c, "projetos", {"codigo": "PRJ-001", "nome": "Portal", "servico_id": sv["id"], "status": "em_andamento"})
    p2 = _post(c, "projetos", {"codigo": "PRJ-002", "nome": "App", "servico_id": sv["id"]})
    return dict(te=te, em=em, dp=dp, cc=cc, ct=ct, sv=sv, p1=p1, p2=p2)


def test_health(c):
    assert c.get("/health").json()["status"] == "ok"


def test_servico_tem_varios_projetos(c, estrutura):
    r = c.get(f"/api/v1/projetos?pai={estrutura['sv']['id']}")
    assert r.headers["X-Total-Count"] == "2"
    assert estrutura["p2"]["status"] == "planejado"


def test_projeto_exige_um_servico_valido(c, estrutura):
    _post(c, "projetos", {"codigo": "X", "nome": "Sem serviço"}, 422)
    _post(c, "projetos", {"codigo": "X", "nome": "Serviço inexistente", "servico_id": 999}, 422)


def test_codigo_de_projeto_unico(c, estrutura):
    _post(c, "projetos", {"codigo": "PRJ-001", "nome": "Dup", "servico_id": estrutura["sv"]["id"]}, 409)


def test_status_invalido_e_datas(c, estrutura):
    sv = estrutura["sv"]["id"]
    _post(c, "projetos", {"codigo": "Y", "nome": "Y", "servico_id": sv, "status": "xyz"}, 422)
    _post(
        c,
        "projetos",
        {"codigo": "Z", "nome": "Z", "servico_id": sv, "data_inicio": "2026-05-01", "data_fim": "2026-01-01"},
        422,
    )


def test_alterar_e_nao_excluir_com_filhos(c, estrutura):
    sv = estrutura["sv"]
    r = c.put(f"/api/v1/servicos/{sv['id']}", json={"nome": "Sustentação N2", "contrato_id": estrutura["ct"]["id"]})
    assert r.status_code == 200 and r.json()["nome"] == "Sustentação N2"
    assert c.delete(f"/api/v1/servicos/{sv['id']}").status_code == 409


def test_catalogo(c, estrutura):
    r = c.get("/api/v1/catalogo/projetos", params={"empresa_id": estrutura["em"]["id"]})
    assert r.status_code == 200
    p = next(x for x in r.json() if x["codigo"] == "PRJ-001")
    assert p["servico"]["nome"] == "Sustentação N2"
    assert p["centro_custo"]["codigo"] == "CC-100"
    assert p["empresa"]["tipo_empresa"] == "Cliente"
    assert c.get("/api/v1/catalogo/projetos/PRJ-002").json()["contrato"]["codigo"] == "CT-2026-01"
    assert c.get("/api/v1/catalogo/projetos/NAO-EXISTE").status_code == 404


def test_catalogo_oculta_inativos(c, estrutura):
    p2 = estrutura["p2"]
    c.put(
        f"/api/v1/projetos/{p2['id']}",
        json={**{k: p2[k] for k in ("codigo", "nome", "servico_id", "status")}, "ativo": False},
    )
    codigos = [x["codigo"] for x in c.get("/api/v1/catalogo/projetos").json()]
    assert "PRJ-002" not in codigos
    todos = [x["codigo"] for x in c.get("/api/v1/catalogo/projetos?incluir_inativos=true").json()]
    assert "PRJ-002" in todos


def test_estrutura_arvore(c, estrutura):
    arvore = c.get("/api/v1/catalogo/estrutura").json()
    servico = arvore[0]["departamentos"][0]["centros_custo"][0]["contratos"][0]["servicos"][0]
    assert [p["codigo"] for p in servico["projetos"]] == ["PRJ-001"]


def test_excluir_folha(c, estrutura):
    p = _post(c, "projetos", {"codigo": "TMP", "nome": "Temp", "servico_id": estrutura["sv"]["id"]})
    assert c.delete(f"/api/v1/projetos/{p['id']}").status_code == 204
    assert c.get(f"/api/v1/projetos/{p['id']}").status_code == 404


def test_tela_e_meta(c):
    assert "Cadastro de Projetos" in c.get("/").text
    assert [r["slug"] for r in c.get("/api/v1/_meta").json()][-1] == "projetos"


# ---------------------------------------------------------------- Uncle: caminhos tristes e contrato de erro
def test_erro_404_no_formato_problem_details(c):
    r = c.get("/api/v1/projetos/99999", headers={"X-Correlation-ID": "abc123"})
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    corpo = r.json()
    assert corpo["status"] == 404 and corpo["instance"] == "/api/v1/projetos/99999"
    assert corpo["correlation_id"] == "abc123" and r.headers["X-Correlation-ID"] == "abc123"


def test_erro_de_validacao_lista_os_campos(c):
    r = c.post("/api/v1/projetos", json={"nome": ""})
    assert r.status_code == 422
    campos = {e["campo"] for e in r.json()["errors"]}
    assert {"codigo", "servico_id", "nome"} <= campos


def test_texto_acima_do_limite_e_rejeitado(c, estrutura):
    _post(c, "projetos", {"codigo": "X" * 31, "nome": "Longo", "servico_id": estrutura["sv"]["id"]}, 422)


def test_alterar_registro_inexistente_retorna_404(c, estrutura):
    r = c.put("/api/v1/servicos/99999", json={"nome": "N", "contrato_id": estrutura["ct"]["id"]})
    assert r.status_code == 404


def test_paginacao_e_limite_maximo(c, estrutura):
    r = c.get("/api/v1/catalogo/projetos?limit=1&incluir_inativos=true")
    assert len(r.json()) == 1 and int(r.headers["X-Total-Count"]) >= 2
    assert c.get("/api/v1/projetos?limit=5000").status_code == 422


def test_busca_com_caracteres_especiais_nao_quebra(c, estrutura):
    for termo in ["%", "_", "' OR 1=1 --", "<script>"]:
        assert c.get("/api/v1/catalogo/projetos", params={"q": termo}).status_code == 200


def test_catalogo_filtra_por_status(c, estrutura):
    r = c.get("/api/v1/catalogo/projetos?status=em_andamento")
    assert r.json() and all(p["status"] == "em_andamento" for p in r.json())


# ---------------------------------------------------------------- atrás do ingress em /projetos (ADR-004)
def test_swagger_atras_do_ingress_usa_o_prefixo():
    """Com root path /projetos (UVICORN_ROOT_PATH no ingress), o Swagger busca /projetos/openapi.json."""
    with TestClient(app, root_path="/projetos") as cp:
        r = cp.get("/docs")
        assert r.status_code == 200 and "/projetos/openapi.json" in r.text
        assert cp.get("/health").json()["status"] == "ok"


def test_tela_nao_usa_caminhos_absolutos():
    """A tela funciona na raiz e sob /projetos: nenhum href, src ou fetch pode começar com "/"."""
    import re
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "app/static/index.html").read_text()
    assert not re.findall(r"""(?:href|src)=["']/(?!/)""", html)
    assert not re.findall(r"""fetch\(\s*["'`]/""", html)
    assert "location.pathname" in html
