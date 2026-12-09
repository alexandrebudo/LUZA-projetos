# ADR-001: Construir o cadastro como monolito FastAPI com SQLite trocável por PostgreSQL

Status: Aceito
Data: 2026-12-09
Autor: Martin (revisado por: Alexandre Budó)

## Contexto
Pedido explícito de solução "bem simples". Cadastro com 7 entidades, regras de integridade referencial e leitura dominante. Volume baixo (uso interno). Sem requisitos de escala, alta disponibilidade ou multi-região.

## Decisão
- Um único serviço Python (FastAPI + SQLAlchemy 2), tela estática servida pelo mesmo processo.
- Cadastros descritos uma vez em `app/recursos.py`; rotas CRUD, schemas e formulários são gerados a partir dessa descrição.
- Banco SQLite em disco persistente (1 réplica). `DATABASE_URL` aponta para PostgreSQL sem mudança de código.
- Tabelas criadas no start (`create_all`).

## Alternativas consideradas
- **Azure Database for PostgreSQL desde o início**: correto para produção, mas custo fixo mensal e mais uma peça a operar para um lab. Fica como gatilho abaixo.
- **Camadas completas (domínio / aplicação / infraestrutura, portas e adaptadores)**: hoje quase não há regra de negócio além de integridade. Seria estrutura sem conteúdo (PAT-01).
- **Low-code (Power Apps + Dataverse)**: rápido, mas a API de consumo e o versionamento em git ficariam mais pobres.

## Consequências
- Positivas: um arquivo para incluir campo; custo de infraestrutura quase zero; testes rodam sem nada externo.
- Negativas: uma réplica só (sem alta disponibilidade); deploy com parada curta (`Recreate`); sem migrações versionadas.
- Exceções a guardrails, aceitas conscientemente para v0.1:
  - ARQ-01..04: rotas acessam a sessão do banco direto. Mitigação: contrato `import-linter` impede o modelo de depender da web e fixa a ordem das camadas.
  - OPS-02: sem migrações. Mitigação: obrigatório adotar Alembic antes do primeiro dado real em produção.
  - TXD-03 e TXD-04: sem Idempotency-Key nem lock otimista. Risco: edição simultânea do mesmo registro, a última gravação vence.

## Gatilhos para revisitar
- Primeiro dado real de produção → Alembic e PostgreSQL gerenciado.
- Mais de um usuário editando os mesmos cadastros → lock otimista (coluna `versao`, 409 em conflito).
- Regras de negócio de timesheet (apontamento, aprovação) → separar domínio e aplicação; esse serviço vira contexto "Estrutura de Projetos".

## Guardrails relacionados
ARQ-01..04, ARQ-07, OPS-02, TXD-03, TXD-04, CC-06, API-01..03.
