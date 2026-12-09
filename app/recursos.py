"""Definição dos cadastros (uma especificação por entidade).

A mesma especificação gera os schemas da API, as rotas CRUD e os formulários da tela.
Para incluir um campo: adicione a coluna em models.py e o campo aqui.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, create_model

from . import models as m

STATUS_PROJETO = ["planejado", "em_andamento", "pausado", "concluido", "cancelado"]

_TIPOS = {"str": str, "text": str, "date": date, "decimal": Decimal, "ref": int, "choice": str, "bool": bool}


@dataclass
class Campo:
    nome: str
    rotulo: str
    tipo: str = "str"  # str | text | date | decimal | ref | choice | bool
    obrigatorio: bool = False
    max_len: int | None = None
    ref: str | None = None  # recurso referenciado (tipo == "ref")
    opcoes: list[str] | None = None
    padrao: Any = None


@dataclass
class Recurso:
    slug: str  # usado na URL: /api/v1/<slug>
    rotulo: str
    rotulo_plural: str
    modelo: type
    campos: list[Campo]
    exibir: str  # campo usado para nomear o registro em listas
    filhos: list[tuple[type, str]] = field(default_factory=list)  # (modelo filho, coluna fk)
    schema_entrada: type[BaseModel] | None = None
    schema_saida: type[BaseModel] | None = None

    @property
    def campos_busca(self):
        return [c.nome for c in self.campos if c.tipo in ("str", "text")]

    @property
    def campos_ref(self):
        return [c for c in self.campos if c.tipo == "ref"]


RECURSOS: list[Recurso] = [
    Recurso(
        "tipos-empresa",
        "Tipo de empresa",
        "Tipos de empresa",
        m.TipoEmpresa,
        [
            Campo("nome", "Nome", obrigatorio=True, max_len=100),
            Campo("descricao", "Descrição", "text"),
        ],
        exibir="nome",
        filhos=[(m.Empresa, "tipo_empresa_id")],
    ),
    Recurso(
        "empresas",
        "Empresa",
        "Empresas",
        m.Empresa,
        [
            Campo("razao_social", "Razão social", obrigatorio=True, max_len=200),
            Campo("nome_fantasia", "Nome fantasia", max_len=200),
            Campo("cnpj", "CNPJ", max_len=18),
            Campo("tipo_empresa_id", "Tipo de empresa", "ref", obrigatorio=True, ref="tipos-empresa"),
        ],
        exibir="razao_social",
        filhos=[(m.Departamento, "empresa_id")],
    ),
    Recurso(
        "departamentos",
        "Departamento",
        "Departamentos",
        m.Departamento,
        [
            Campo("empresa_id", "Empresa", "ref", obrigatorio=True, ref="empresas"),
            Campo("codigo", "Código", max_len=30),
            Campo("nome", "Nome", obrigatorio=True, max_len=150),
            Campo("responsavel", "Responsável", max_len=150),
        ],
        exibir="nome",
        filhos=[(m.CentroCusto, "departamento_id")],
    ),
    Recurso(
        "centros-custo",
        "Centro de custo",
        "Centros de custo",
        m.CentroCusto,
        [
            Campo("departamento_id", "Departamento", "ref", obrigatorio=True, ref="departamentos"),
            Campo("codigo", "Código", obrigatorio=True, max_len=30),
            Campo("nome", "Nome", obrigatorio=True, max_len=150),
        ],
        exibir="nome",
        filhos=[(m.Contrato, "centro_custo_id")],
    ),
    Recurso(
        "contratos",
        "Contrato",
        "Contratos",
        m.Contrato,
        [
            Campo("centro_custo_id", "Centro de custo", "ref", obrigatorio=True, ref="centros-custo"),
            Campo("numero", "Número", obrigatorio=True, max_len=50),
            Campo("descricao", "Descrição", "text"),
            Campo("data_inicio", "Início", "date"),
            Campo("data_fim", "Fim", "date"),
            Campo("valor", "Valor (R$)", "decimal"),
        ],
        exibir="numero",
        filhos=[(m.Servico, "contrato_id")],
    ),
    Recurso(
        "servicos",
        "Serviço",
        "Serviços",
        m.Servico,
        [
            Campo("contrato_id", "Contrato", "ref", obrigatorio=True, ref="contratos"),
            Campo("codigo", "Código", max_len=30),
            Campo("nome", "Nome", obrigatorio=True, max_len=150),
            Campo("descricao", "Descrição", "text"),
        ],
        exibir="nome",
        filhos=[(m.Projeto, "servico_id")],
    ),
    Recurso(
        "projetos",
        "Projeto",
        "Projetos",
        m.Projeto,
        [
            Campo("servico_id", "Serviço", "ref", obrigatorio=True, ref="servicos"),
            Campo("codigo", "Código", obrigatorio=True, max_len=30),
            Campo("nome", "Nome", obrigatorio=True, max_len=200),
            Campo("descricao", "Descrição", "text"),
            Campo("gerente", "Gerente", max_len=150),
            Campo("status", "Status", "choice", obrigatorio=True, opcoes=STATUS_PROJETO, padrao="planejado"),
            Campo("data_inicio", "Início", "date"),
            Campo("data_fim", "Fim", "date"),
            Campo("horas_orcadas", "Horas orçadas", "decimal"),
        ],
        exibir="nome",
    ),
]

POR_SLUG = {r.slug: r for r in RECURSOS}


def _nome_classe(slug: str) -> str:
    return "".join(p.capitalize() for p in slug.split("-"))


def _gerar_schemas(r: Recurso):
    entrada: dict[str, Any] = {}
    for c in r.campos:
        py = _TIPOS[c.tipo]
        kw: dict[str, Any] = {"title": c.rotulo}
        if c.max_len:
            kw["max_length"] = c.max_len
        if c.tipo == "str" and c.obrigatorio:
            kw["min_length"] = 1
        if c.tipo == "choice":
            kw["pattern"] = "^(" + "|".join(c.opcoes) + ")$"
        if c.obrigatorio and c.padrao is None:
            entrada[c.nome] = (py, Field(..., **kw))
        else:
            entrada[c.nome] = (py | None, Field(c.padrao, **kw))
    entrada["ativo"] = (bool, Field(True, title="Ativo"))
    nome = _nome_classe(r.slug)
    r.schema_entrada = create_model(f"{nome}Entrada", **entrada)
    saida = {k: (v[0] | None if k != "ativo" else bool, None) for k, v in entrada.items()}
    saida.update(id=(int, ...), criado_em=(datetime | None, None), atualizado_em=(datetime | None, None))
    r.schema_saida = create_model(f"{nome}", __config__=ConfigDict(from_attributes=True), **saida)


for _r in RECURSOS:
    _gerar_schemas(_r)
