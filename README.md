# Cadastro de Projetos — Timesheet

Cadastro simples (sem login) da estrutura usada pelo timesheet, com API para outros sistemas consumirem a lista de projetos.

- Spec: [SPEC-001](docs/specs/SPEC-001-cadastro-projetos.md) · Decisões: [docs/adr](docs/adr) · Qualidade: [plano de testes](docs/qualidade/plano-de-testes.md)

## Estrutura

```
Tipo de Empresa (apoio)
      │
Empresa ─► Departamento ─► Centro de Custo ─► Contrato ─► Serviço ─► Projeto
```

- Cada nível pertence a **um** nível acima.
- **Projeto pertence a exatamente um Serviço; um Serviço tem N Projetos.**
- Não se exclui registro com filhos (HTTP 409). Para tirar de uso, desmarque **Ativo**.

| Cadastro | Campos (* obrigatório) |
|---|---|
| Tipo de empresa | nome* (único), descrição |
| Empresa | razão social*, nome fantasia, CNPJ (único), tipo de empresa* |
| Departamento | empresa*, código, nome*, responsável |
| Centro de custo | departamento*, código*, nome* |
| Contrato | centro de custo*, número*, descrição, início, fim, valor |
| Serviço | contrato*, código, nome*, descrição |
| Projeto | serviço*, código* (único), nome*, descrição, gerente, status*, início, fim, horas orçadas |

Todos têm `ativo`, `criado_em`, `atualizado_em`. Para incluir um campo: coluna em `app/models.py` e uma linha em `app/recursos.py`; API, Swagger e tela se ajustam sozinhos.

## API para outros sistemas

| Endpoint | Retorno |
|---|---|
| `GET /api/v1/catalogo/projetos` | Projetos ativos com serviço, contrato, centro de custo, departamento e empresa. Filtros: `empresa_id`, `departamento_id`, `centro_custo_id`, `contrato_id`, `servico_id`, `status`, `q`, `incluir_inativos`, `limit`, `offset`. Total em `X-Total-Count`. |
| `GET /api/v1/catalogo/projetos/{codigo}` | Um projeto pelo código |
| `GET /api/v1/catalogo/estrutura` | Árvore completa empresa → … → projetos |
| `GET /openapi.json` · `/docs` | Contrato OpenAPI e Swagger |

Erros seguem RFC 9457 (`application/problem+json`) e trazem `correlation_id`. Envie `X-Correlation-ID` para rastrear sua chamada nos logs. O catálogo só muda de forma aditiva; quebra de contrato vira `/api/v2`.

## Repositório

```
app/                 código (FastAPI + SQLAlchemy) e tela estática
tests/test_api.py    testes de API (SQLite real, sem mocks)
tests/e2e/           testes de tela (Playwright)
docs/specs/          specs (nosso método, SDD)
docs/adr/            decisões de arquitetura
docs/qualidade/      plano de testes, riscos, checklist de segurança
gitops/              manifestos do app e de cada ambiente (o Flux lê daqui; envs gerados por scripts/ambiente.py)
scripts/             gerador de ambientes e verificação pós-deploy
infra/               provisionamento único no Azure (provisionar.sh)
.github/             CI, Dependabot, CODEOWNERS, templates de PR e issue
```

## Desenvolvimento

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt && playwright install chromium
uvicorn app.main:app --port 8080 --reload            # http://localhost:8080

ruff check . && ruff format --check .                # lint
PYTHONPATH=. lint-imports                            # teste de arquitetura
pytest tests/test_api.py --cov=app                   # API, cobertura mínima 85%
pytest tests/e2e --browser chromium                  # E2E (use --headed para ver)
pip-audit -r requirements.txt                        # vulnerabilidades
```

Fluxo: branch → PR (template com Definition of Done) → CI verde → revisão → merge na `main`.

## Entrega no Azure (budo-lab)

Mesmo padrão do luza-users e do luza-timesheet (ADR-004): manifestos neste repositório, Flux lendo o GitHub.

```
PR → ci (lint, arquitetura, testes, E2E, auditoria, Trivy) → merge na main
   → CD: imagem no ACR (tag = commit curto) → commit em gitops/envs/dev → Flux → verificação   [automático; reverte se falhar]
   → Promover hml → commit em gitops/envs/hml → Flux → verificação                           [manual; reverte se falhar]
   → Promover prd → PR de release para a branch prd → aprovação humana → Flux → Verificar prd [manual + aprovação]
```

- O pipeline **só mexe no git**; quem aplica no AKS é o Flux. No cluster, só leitura (DEP-04).
- A mesma imagem passa por dev → hml → prd; prd só recebe a tag verificada em hml.
- Autenticação por **OIDC**, sem segredo guardado.
- Endereço: `http://<IP do ambiente>/projetos/` (Swagger em `/projetos/docs`). O IP é do ingress compartilhado do ambiente, criado pela plataforma no luza-timesheet.
- Sem login (ADR-003): a restrição por IP de origem fica no controlador de ingress do ambiente, gerada pela plataforma a partir de `IPS_PERMITIDOS`; `0.0.0.0/0` é recusado.

| Peça | Arquivo |
|---|---|
| CI | `.github/workflows/ci.yml` |
| Publicação e deploy em dev | `.github/workflows/cd.yml` |
| Promoção hml/prd | `.github/workflows/promover.yml` |
| Verificação de prd após o merge | `.github/workflows/verificar-prd.yml` |
| Ambientes (namespace, imagem, ingress) | `scripts/ambiente.py` (testado em `tests/test_ferramentas.py`) |
| Verificação do ambiente | `scripts/verificar.sh` (testado com dublês) |
| Configuração única do Azure | `infra/provisionar.sh` (depois da plataforma do luza-timesheet) |

**Configuração única:** com `az login` e `gh auth login`, rode `./infra/provisionar.sh`. Ele mostra o plano, pede `sim` e cria as configurações do Flux, a branch `prd` protegida, a identidade OIDC e as variáveis do repositório. Antes disso, o CD fica desligado.

**Rollback:** dev e hml revertem sozinhos se a verificação falhar; manual com `git revert` do commit `deploy(cadastro-projetos): <amb> -> <tag>`. Em prd, PR de revert na branch `prd`.

Custo: 1 disco de 1 GiB por ambiente. Nenhum IP próprio: usa o do ingress do ambiente.

## Decisões em vigor

| ADR | Decisão |
|---|---|
| [ADR-001](docs/adr/ADR-001-monolito-fastapi-sqlite.md) | Monolito FastAPI, SQLite trocável por PostgreSQL via `DATABASE_URL`; exceções conscientes a guardrails |
| [ADR-002](docs/adr/ADR-002-github-actions-e-gitops-aks.md) | CI no GitHub Actions e OIDC sem segredo (a parte do gitops no Azure Repos foi substituída pelo ADR-004) |
| [ADR-004](docs/adr/ADR-004-gitops-no-repositorio-e-ingress-compartilhado.md) | GitOps neste repositório, padrão comum aos serviços da LUZA, ingress compartilhado em `/projetos` |
| [ADR-003](docs/adr/ADR-003-sem-autenticacao-na-v0.md) | v0.1 sem login, restrita por IP de origem (no controlador de ingress do ambiente, ADR-004) |

## Histórico de versões

Cada versão identifica a fonte (commit) e o build (imagem). Trailers dos commits registram quem validou.

| Versão | Data | Fonte | Build | O que mudou | Validado por |
|---|---|---|---|---|---|
| 0.1.0 | 2026-12-09 | tag `v0.1.0` | `cadastro-projetos:<commit curto>` (gerado pelo CI) | Cadastro da hierarquia, tela, catálogo, RFC 9457, logs JSON, CI com qualidade e segurança | Alexandre Budó (pendente) |
