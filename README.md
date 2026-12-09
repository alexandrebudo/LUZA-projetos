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
gitops/              manifestos Kustomize do app (o CD copia para o repositório gitops do budo-lab)
deploy/              scripts de promoção, verificação e configuração do Azure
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

```
PR → CI (testes, E2E, auditoria, Trivy) → merge na main
   → imagem no ACR (tag = commit curto) → commit em envs/dev do gitops → Flux → verificação   [automático]
   → workflow "promover" hml  → commit em envs/hml → Flux → verificação                      [manual]
   → workflow "promover" prd  → PR para a branch prd do gitops → aprovação humana → Flux     [manual + aprovação]
```

- O pipeline **só mexe no git** (repositório `gitops` no Azure Repos); quem aplica no AKS é o Flux. No cluster, só leitura (DEP-04).
- A mesma imagem passa por dev → hml → prd; o script recusa promover uma tag que não está no ambiente anterior.
- Autenticação por **OIDC**, sem segredo guardado: a mesma identidade publica no ACR, faz commit no gitops e lê o cluster.
- Sem login (ADR-003): cada ambiente recebe `loadBalancerSourceRanges` gerado de `IPS_PERMITIDOS`; `0.0.0.0/0` é recusado.

| Peça | Arquivo |
|---|---|
| CI + deploy em dev | `.github/workflows/ci.yml` |
| Promoção hml/prd e verificação de prd | `.github/workflows/promover.yml` |
| Commit no gitops / PR de prd | `deploy/promover.sh` (testado em `tests/test_deploy.py`) |
| Verificação do ambiente | `deploy/verificar.sh` |
| Configuração única do Azure | `deploy/bootstrap-azure.sh descobrir` e `configurar` |

**Configuração única:** `az login` com a conta dona do lab, depois `deploy/bootstrap-azure.sh configurar`. O script imprime as variáveis para criar no GitHub (Settings → Secrets and variables → Actions → **Variables**): `ACR_NAME`, `AKS_RG`, `AKS_NAME`, `ADO_ORG`, `ADO_PROJECT`, `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `IPS_PERMITIDOS`. Sem elas, o CI roda tudo e não publica nem faz deploy.

**Proteja a `main`** (Settings → Branches): PR obrigatório, 1 aprovação, CODEOWNERS e os checks do CI.

**Rollback:** `git revert` do commit `deploy(cadastro-projetos): <amb> -> <tag>` no gitops (dev/hml) ou PR de revert na `prd`. O commit traz a tag anterior.

Custo: 1 disco de 1 GiB e 1 IP público por ambiente.

## Decisões em vigor

| ADR | Decisão |
|---|---|
| [ADR-001](docs/adr/ADR-001-monolito-fastapi-sqlite.md) | Monolito FastAPI, SQLite trocável por PostgreSQL via `DATABASE_URL`; exceções conscientes a guardrails |
| [ADR-002](docs/adr/ADR-002-github-actions-e-gitops-aks.md) | CI/CD no GitHub Actions, OIDC sem segredo, deploy via commit no gitops do Azure Repos e Flux no AKS |
| [ADR-003](docs/adr/ADR-003-sem-autenticacao-na-v0.md) | v0.1 sem login, restrita por IP de origem |

## Histórico de versões

Cada versão identifica a fonte (commit) e o build (imagem). Trailers dos commits registram quem validou.

| Versão | Data | Fonte | Build | O que mudou | Validado por |
|---|---|---|---|---|---|
| 0.1.0 | 2026-12-09 | tag `v0.1.0` | `cadastro-projetos:<commit curto>` (gerado pelo CI) | Cadastro da hierarquia, tela, catálogo, RFC 9457, logs JSON, CI com qualidade e segurança | Alexandre Budó (pendente) |
