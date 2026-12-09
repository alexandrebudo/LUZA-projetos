"""Modelo de dados.

Tipo de Empresa (apoio)
Empresa -> Departamento -> Centro de Custo -> Contrato -> Serviço -> Projeto
Um projeto pertence a exatamente um serviço; um serviço pode ter vários projetos.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _agora():
    return datetime.now(UTC)


class Auditoria:
    id: Mapped[int] = mapped_column(primary_key=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora, onupdate=_agora)


class TipoEmpresa(Auditoria, Base):
    __tablename__ = "tipo_empresa"
    nome: Mapped[str] = mapped_column(String(100), unique=True)
    descricao: Mapped[str | None] = mapped_column(Text)


class Empresa(Auditoria, Base):
    __tablename__ = "empresa"
    razao_social: Mapped[str] = mapped_column(String(200))
    nome_fantasia: Mapped[str | None] = mapped_column(String(200))
    cnpj: Mapped[str | None] = mapped_column(String(18), unique=True)
    tipo_empresa_id: Mapped[int] = mapped_column(ForeignKey("tipo_empresa.id"))
    tipo_empresa: Mapped[TipoEmpresa] = relationship()


class Departamento(Auditoria, Base):
    __tablename__ = "departamento"
    codigo: Mapped[str | None] = mapped_column(String(30))
    nome: Mapped[str] = mapped_column(String(150))
    responsavel: Mapped[str | None] = mapped_column(String(150))
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresa.id"))
    empresa: Mapped[Empresa] = relationship()


class CentroCusto(Auditoria, Base):
    __tablename__ = "centro_custo"
    codigo: Mapped[str] = mapped_column(String(30))
    nome: Mapped[str] = mapped_column(String(150))
    departamento_id: Mapped[int] = mapped_column(ForeignKey("departamento.id"))
    departamento: Mapped[Departamento] = relationship()


class Contrato(Auditoria, Base):
    __tablename__ = "contrato"
    numero: Mapped[str] = mapped_column(String(50))
    descricao: Mapped[str | None] = mapped_column(Text)
    data_inicio: Mapped[date | None] = mapped_column(Date)
    data_fim: Mapped[date | None] = mapped_column(Date)
    valor: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    centro_custo_id: Mapped[int] = mapped_column(ForeignKey("centro_custo.id"))
    centro_custo: Mapped[CentroCusto] = relationship()


class Servico(Auditoria, Base):
    __tablename__ = "servico"
    codigo: Mapped[str | None] = mapped_column(String(30))
    nome: Mapped[str] = mapped_column(String(150))
    descricao: Mapped[str | None] = mapped_column(Text)
    contrato_id: Mapped[int] = mapped_column(ForeignKey("contrato.id"))
    contrato: Mapped[Contrato] = relationship()


class Projeto(Auditoria, Base):
    __tablename__ = "projeto"
    codigo: Mapped[str] = mapped_column(String(30), unique=True)
    nome: Mapped[str] = mapped_column(String(200))
    descricao: Mapped[str | None] = mapped_column(Text)
    gerente: Mapped[str | None] = mapped_column(String(150))
    status: Mapped[str] = mapped_column(String(20), default="planejado")
    data_inicio: Mapped[date | None] = mapped_column(Date)
    data_fim: Mapped[date | None] = mapped_column(Date)
    horas_orcadas: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    servico_id: Mapped[int] = mapped_column(ForeignKey("servico.id"))
    servico: Mapped[Servico] = relationship()
