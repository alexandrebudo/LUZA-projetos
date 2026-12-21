# Plano de testes — Cadastro de projetos (v0.1)

Responsável: Uncle · Rastreabilidade: SPEC-001

## 1. Objetivo e escopo
Garantir que a estrutura de projetos é íntegra e que o catálogo entrega a outros sistemas exatamente o que está cadastrado. Fora de escopo nesta versão: autenticação (ADR-003), carga, concorrência de edição (ADR-001).

## 2. Riscos priorizados

| # | Risco | Impacto | Mitigação |
|---|---|---|---|
| R1 | Projeto órfão ou ligado a serviço inexistente | Horas apropriadas no lugar errado | Validação de referência + FK no banco; testes CA-02 |
| R2 | Catálogo diverge do cadastro (hierarquia errada, inativos vazando) | Consumidores apropriam em projeto encerrado | Testes CA-05, CA-06 e filtros |
| R3 | Exclusão em cascata acidental | Perda de dados | Exclusão bloqueada com filhos (CA-04) |
| R4 | Quebra de contrato do catálogo | Integrações param | Regra aditiva (SPEC §4); teste de contrato pendente (L2) |
| R5 | Exposição pública sem login | Alteração ou exclusão por terceiros | Restrição de IP obrigatória (ADR-003); checklist manual M1 |
| R6 | Tela mostra dados de outra aba (corrida assíncrona) | Cadastro no pai errado | Defeito D1 corrigido; E2E com rede lenta (CA-08) |
| R8 | Promoção de imagem não testada, IP aberto ou tag forjada no deploy | Versão errada ou cadastro exposto | `scripts/ambiente.py` recusa tag e ACR inválidos; prd só aceita a tag de hml; verificação reverte dev/hml; IP restrito na plataforma (`0.0.0.0/0` recusado); 25 testes |
| R9 | Verificação de deploy depender de acesso externo bloqueado pela restrição de IP (falso negativo, reverte versão saudável) | Deploy nunca conclui | Job de verificação dentro do cluster (`tests/test_job_verificacao.py` roda o script real); acesso externo opcional |
| R7 | Dependência ou action comprometida | Vazamento de credenciais do pipeline | pip-audit, Trivy, Dependabot, actions fixadas por hash |

## 3. Níveis de teste

| Nível | Ferramenta | Onde | Quantidade |
|---|---|---|---|
| Arquitetura | import-linter | `pyproject.toml` | 2 contratos |
| API (integração em processo, SQLite real) | pytest + TestClient | `tests/test_api.py` | 18 |
| E2E (tela + API + banco) | Playwright | `tests/e2e/` | 3 |
| Entrega (gerador de ambientes, render e verificação com dublês) | pytest + kustomize | `tests/test_ferramentas.py` | 25 |
| Segurança estática | pip-audit, Trivy, ruff (S) | CI | — |

## 4. Casos principais

| ID | Título | Nível | Prioridade | Automatizado |
|---|---|---|---|---|
| CT-EST-01 | Serviço com vários projetos | API | Alta | Sim |
| CT-EST-02 | Projeto sem serviço ou com serviço inexistente é rejeitado | API | Alta | Sim |
| CT-EST-03 | Código de projeto duplicado é rejeitado | API, E2E | Alta | Sim |
| CT-EST-04 | Excluir registro com filhos é bloqueado | API, E2E | Alta | Sim |
| CT-EST-05 | Datas invertidas e status inválido são rejeitados | API | Média | Sim |
| CT-CAT-01 | Catálogo traz a hierarquia completa | API | Alta | Sim |
| CT-CAT-02 | Catálogo oculta inativos por padrão | API | Alta | Sim |
| CT-CAT-03 | Paginação, total e limite máximo | API | Média | Sim |
| CT-CAT-04 | Busca com `%`, `_`, aspas e HTML não quebra | API | Média | Sim |
| CT-ERR-01 | Erros em RFC 9457 com correlation_id | API | Média | Sim |
| CT-UI-01 | Cadastro da hierarquia inteira pela tela até o catálogo | E2E | Alta | Sim |
| CT-UI-02 | Troca rápida de aba com rede lenta não mistura dados | E2E | Alta | Sim |

## 5. Checklist de segurança (aplicado em 2026-12-09)

- [x] Entrada: tamanho máximo por campo, padrão em status, tipos validados na borda
- [x] Injeção: ORM parametrizado; busca com caracteres especiais testada; saída da tela escapada (`esc()`)
- [x] Erros sem detalhes internos; 500 genérico com correlation_id
- [x] Logs JSON sem corpo de requisição (sem PII)
- [x] Container não root, porta 8080, limites de CPU e memória
- [ ] Autenticação: **ausente por decisão** (ADR-003)
- [ ] Cabeçalhos de segurança (CSP, nosniff, frame-ancestors): **pendente**, lacuna L3
- [ ] CORS aberto (`*`): aceitável sem credenciais; revisar junto com a autenticação

## 6. Etapas manuais (registrar quem executou)

| ID | Etapa | Quando |
|---|---|---|
| M1 | Confirmar que o IP do serviço não responde fora dos IPs liberados | A cada ambiente novo |
| M2 | Abrir a tela no ambiente e cadastrar um projeto de ponta a ponta | A cada promoção para hml e prd |

## 7. Defeitos encontrados nesta preparação

| ID | Severidade | Descrição | Status |
|---|---|---|---|
| D1 | Média | Com rede lenta, a lista do filtro, a tabela ou o formulário da aba anterior eram desenhados na aba nova (opções erradas no filtro, erro de script em abas sem filtro). | Corrigido; testes E2E falham na versão anterior e passam na corrigida |
| D3 | Alta | Primeiro deploy em dev revertido: verificação testava pelo IP do ingress, fechado ao runner pelo ADR-003. | Corrigido: verificação dentro do cluster (ADR-004, revisão 2026-12-20) |
| D2 | Alta | Versão fixada do FastAPI trazia Starlette com 4 vulnerabilidades conhecidas. | Corrigido (FastAPI 0.166 / Starlette 1.x); pip-audit no CI |

## 8. Lacunas conhecidas
- L1: sem teste de concorrência (última gravação vence, ADR-001).
- L2: sem teste de contrato formal do catálogo (snapshot do OpenAPI) — próximo passo.
- L3: cabeçalhos de segurança HTTP.

## 9. Critérios de saída
CI verde (todos os jobs), cobertura ≥ 85%, nenhum defeito alto aberto, M1 executado no ambiente alvo.
