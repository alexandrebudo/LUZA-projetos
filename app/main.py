"""Cadastro de Projetos (timesheet) — API + tela.

Sem login, de propósito (lab). Ver README antes de expor fora da rede do lab.
"""

import os
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models as m
from .db import DATABASE_URL, Base, engine, get_session
from .observabilidade import instalar_observabilidade
from .recursos import POR_SLUG, RECURSOS, Recurso

VERSAO = os.getenv("APP_VERSION", "0.1.0")
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def _ciclo(_app):
    if DATABASE_URL.startswith("sqlite:///"):
        Path(DATABASE_URL.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)
    yield


app = FastAPI(
    lifespan=_ciclo,
    title="Cadastro de Projetos — Timesheet",
    version=VERSAO,
    description=(
        "Cadastro da estrutura Tipo de Empresa, Empresa → Departamento → Centro de Custo → "
        "Contrato → Serviço → Projeto.\n\n"
        "**Para outros sistemas:** use os endpoints `/api/v1/catalogo/*` (somente leitura, "
        "dados já com a hierarquia resolvida)."
    ),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Correlation-ID"],
)
instalar_observabilidade(app)


@app.get("/health", tags=["infra"])
def health(session: Session = Depends(get_session)):
    session.execute(select(1))
    return {"status": "ok", "versao": VERSAO}


@app.get("/", include_in_schema=False)
def tela():
    return FileResponse(STATIC / "index.html")


# ---------------------------------------------------------------- metadados (usado pela tela)
@app.get("/api/v1/_meta", tags=["infra"], summary="Definição dos cadastros (campos, rótulos, referências)")
def meta():
    return [
        {
            "slug": r.slug,
            "rotulo": r.rotulo,
            "rotulo_plural": r.rotulo_plural,
            "exibir": r.exibir,
            "campos": [c.__dict__ for c in r.campos],
        }
        for r in RECURSOS
    ]


# ---------------------------------------------------------------- CRUD genérico
def _validar(r: Recurso, dados: dict, session: Session):
    for c in r.campos_ref:
        valor = dados.get(c.nome)
        if valor is not None and session.get(POR_SLUG[c.ref].modelo, valor) is None:
            raise HTTPException(422, f"{c.rotulo} id={valor} não existe")
    ini, fim = dados.get("data_inicio"), dados.get("data_fim")
    if ini and fim and fim < ini:
        raise HTTPException(422, "Data de fim anterior à data de início")


def _salvar(session: Session, obj):
    try:
        session.add(obj)
        session.commit()
        session.refresh(obj)
    except IntegrityError as e:
        session.rollback()
        raise HTTPException(409, "Registro duplicado ou referência inválida") from e
    return obj


def _criar_rotas(r: Recurso) -> APIRouter:
    rt = APIRouter(prefix=f"/api/v1/{r.slug}", tags=[r.rotulo_plural])
    Entrada, Saida, Modelo = r.schema_entrada, r.schema_saida, r.modelo

    def _buscar(id: int, session: Session):
        obj = session.get(Modelo, id)
        if obj is None:
            raise HTTPException(404, f"{r.rotulo} id={id} não encontrado")
        return obj

    filtros_ref = {c.nome: c for c in r.campos_ref}

    @rt.get("", response_model=list[Saida], summary=f"Listar {r.rotulo_plural.lower()}")
    def listar(
        response: Response,
        session: Session = Depends(get_session),
        q: str | None = Query(None, description="Busca por texto"),
        ativo: bool | None = None,
        pai: int | None = Query(None, description="Filtra pelo id do nível acima na hierarquia"),
        limit: int = Query(200, le=1000),
        offset: int = 0,
    ):
        stmt = select(Modelo)
        if ativo is not None:
            stmt = stmt.where(Modelo.ativo == ativo)
        if pai is not None and filtros_ref:
            stmt = stmt.where(getattr(Modelo, next(iter(filtros_ref))) == pai)
        if q:
            stmt = stmt.where(or_(*[getattr(Modelo, c).ilike(f"%{q}%") for c in r.campos_busca]))
        response.headers["X-Total-Count"] = str(session.scalar(select(func.count()).select_from(stmt.subquery())))
        return session.scalars(stmt.order_by(getattr(Modelo, r.exibir)).limit(limit).offset(offset)).all()

    @rt.get("/{id}", response_model=Saida, summary=f"Obter {r.rotulo.lower()}")
    def obter(id: int, session: Session = Depends(get_session)):
        return _buscar(id, session)

    @rt.post("", response_model=Saida, status_code=201, summary=f"Criar {r.rotulo.lower()}")
    def criar(dados: Entrada, session: Session = Depends(get_session)):
        d = dados.model_dump()
        _validar(r, d, session)
        return _salvar(session, Modelo(**d))

    @rt.put("/{id}", response_model=Saida, summary=f"Alterar {r.rotulo.lower()}")
    def alterar(id: int, dados: Entrada, session: Session = Depends(get_session)):
        obj = _buscar(id, session)
        d = dados.model_dump()
        _validar(r, d, session)
        for k, v in d.items():
            setattr(obj, k, v)
        return _salvar(session, obj)

    @rt.delete("/{id}", status_code=204, summary=f"Excluir {r.rotulo.lower()}")
    def excluir(id: int, session: Session = Depends(get_session)):
        obj = _buscar(id, session)
        for filho, fk in r.filhos:
            if session.scalar(select(func.count()).where(getattr(filho, fk) == id)):
                raise HTTPException(
                    409,
                    f"{r.rotulo} possui registros vinculados ({filho.__tablename__}); "
                    "exclua-os ou inative este registro",
                )
        session.delete(obj)
        session.commit()

    return rt


for _r in RECURSOS:
    app.include_router(_criar_rotas(_r))


# ---------------------------------------------------------------- catálogo para outros sistemas
class Ref(BaseModel):
    id: int
    codigo: str | None = None
    nome: str


class EmpresaRef(BaseModel):
    id: int
    razao_social: str
    nome_fantasia: str | None = None
    cnpj: str | None = None
    tipo_empresa: str


class ProjetoCatalogo(BaseModel):
    id: int
    codigo: str
    nome: str
    descricao: str | None = None
    gerente: str | None = None
    status: str
    ativo: bool
    data_inicio: date | None = None
    data_fim: date | None = None
    horas_orcadas: Decimal | None = None
    servico: Ref
    contrato: Ref
    centro_custo: Ref
    departamento: Ref
    empresa: EmpresaRef


def _catalogo_stmt():
    return (
        select(m.Projeto, m.Servico, m.Contrato, m.CentroCusto, m.Departamento, m.Empresa, m.TipoEmpresa)
        .join(m.Servico, m.Projeto.servico_id == m.Servico.id)
        .join(m.Contrato, m.Servico.contrato_id == m.Contrato.id)
        .join(m.CentroCusto, m.Contrato.centro_custo_id == m.CentroCusto.id)
        .join(m.Departamento, m.CentroCusto.departamento_id == m.Departamento.id)
        .join(m.Empresa, m.Departamento.empresa_id == m.Empresa.id)
        .join(m.TipoEmpresa, m.Empresa.tipo_empresa_id == m.TipoEmpresa.id)
    )


def _montar(row) -> ProjetoCatalogo:
    p, s, ct, cc, dp, em, te = row
    return ProjetoCatalogo(
        id=p.id,
        codigo=p.codigo,
        nome=p.nome,
        descricao=p.descricao,
        gerente=p.gerente,
        status=p.status,
        ativo=p.ativo,
        data_inicio=p.data_inicio,
        data_fim=p.data_fim,
        horas_orcadas=p.horas_orcadas,
        servico=Ref(id=s.id, codigo=s.codigo, nome=s.nome),
        contrato=Ref(id=ct.id, codigo=ct.numero, nome=ct.descricao or ct.numero),
        centro_custo=Ref(id=cc.id, codigo=cc.codigo, nome=cc.nome),
        departamento=Ref(id=dp.id, codigo=dp.codigo, nome=dp.nome),
        empresa=EmpresaRef(
            id=em.id, razao_social=em.razao_social, nome_fantasia=em.nome_fantasia, cnpj=em.cnpj, tipo_empresa=te.nome
        ),
    )


cat = APIRouter(prefix="/api/v1/catalogo", tags=["Catálogo (consumo por outros sistemas)"])


@cat.get(
    "/projetos",
    response_model=list[ProjetoCatalogo],
    summary="Lista de projetos com a hierarquia completa",
    description="Por padrão traz só projetos ativos. Total de registros no cabeçalho X-Total-Count.",
)
def catalogo_projetos(
    response: Response,
    session: Session = Depends(get_session),
    empresa_id: int | None = None,
    departamento_id: int | None = None,
    centro_custo_id: int | None = None,
    contrato_id: int | None = None,
    servico_id: int | None = None,
    status: str | None = None,
    incluir_inativos: bool = False,
    q: str | None = None,
    limit: int = Query(500, le=5000),
    offset: int = 0,
):
    stmt = _catalogo_stmt()
    for col, val in [
        (m.Empresa.id, empresa_id),
        (m.Departamento.id, departamento_id),
        (m.CentroCusto.id, centro_custo_id),
        (m.Contrato.id, contrato_id),
        (m.Servico.id, servico_id),
        (m.Projeto.status, status),
    ]:
        if val is not None:
            stmt = stmt.where(col == val)
    if not incluir_inativos:
        stmt = stmt.where(m.Projeto.ativo.is_(True))
    if q:
        stmt = stmt.where(or_(m.Projeto.nome.ilike(f"%{q}%"), m.Projeto.codigo.ilike(f"%{q}%")))
    response.headers["X-Total-Count"] = str(session.scalar(select(func.count()).select_from(stmt.subquery())))
    rows = session.execute(stmt.order_by(m.Projeto.codigo).limit(limit).offset(offset)).all()
    return [_montar(r) for r in rows]


@cat.get("/projetos/{codigo}", response_model=ProjetoCatalogo, summary="Projeto pelo código")
def catalogo_projeto(codigo: str, session: Session = Depends(get_session)):
    row = session.execute(_catalogo_stmt().where(m.Projeto.codigo == codigo)).first()
    if row is None:
        raise HTTPException(404, f"Projeto {codigo} não encontrado")
    return _montar(row)


@cat.get("/estrutura", summary="Árvore completa: empresas → … → projetos (somente ativos)")
def catalogo_estrutura(session: Session = Depends(get_session)):
    def ativos(modelo):
        return session.scalars(select(modelo).where(modelo.ativo.is_(True))).all()

    def agrupar(itens, fk):
        g: dict[int, list] = {}
        for i in itens:
            g.setdefault(getattr(i, fk), []).append(i)
        return g

    tipos = {t.id: t.nome for t in session.scalars(select(m.TipoEmpresa)).all()}
    proj = agrupar(ativos(m.Projeto), "servico_id")
    serv = agrupar(ativos(m.Servico), "contrato_id")
    cont = agrupar(ativos(m.Contrato), "centro_custo_id")
    ccs = agrupar(ativos(m.CentroCusto), "departamento_id")
    deps = agrupar(ativos(m.Departamento), "empresa_id")
    return [
        {
            "id": e.id,
            "razao_social": e.razao_social,
            "nome_fantasia": e.nome_fantasia,
            "cnpj": e.cnpj,
            "tipo_empresa": tipos.get(e.tipo_empresa_id),
            "departamentos": [
                {
                    "id": d.id,
                    "codigo": d.codigo,
                    "nome": d.nome,
                    "centros_custo": [
                        {
                            "id": c.id,
                            "codigo": c.codigo,
                            "nome": c.nome,
                            "contratos": [
                                {
                                    "id": k.id,
                                    "numero": k.numero,
                                    "descricao": k.descricao,
                                    "servicos": [
                                        {
                                            "id": s.id,
                                            "codigo": s.codigo,
                                            "nome": s.nome,
                                            "projetos": [
                                                {"id": p.id, "codigo": p.codigo, "nome": p.nome, "status": p.status}
                                                for p in proj.get(s.id, [])
                                            ],
                                        }
                                        for s in serv.get(k.id, [])
                                    ],
                                }
                                for k in cont.get(c.id, [])
                            ],
                        }
                        for c in ccs.get(d.id, [])
                    ],
                }
                for d in deps.get(e.id, [])
            ],
        }
        for e in ativos(m.Empresa)
    ]


app.include_router(cat)
