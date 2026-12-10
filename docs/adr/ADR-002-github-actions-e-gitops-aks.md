# ADR-002: Código e CI no GitHub; entrega no AKS do budo-lab via GitOps

Status: Parcialmente substituído pelo ADR-004 (promoção e local dos manifestos); CI e OIDC continuam valendo (revisado em 2026-12-09: CD automatizado)
Data: 2026-12-09
Autor: Martin (revisado por: Alexandre Budó)

## Contexto
O código vai para o GitHub. O lab de deploy é o budo-lab (Azure DevOps, ACR, AKS com Flux, repositório `gitops` no Azure Repos), com a regra de que o agente só mexe no git e produção só entra por PR aprovado por humano.

## Decisão
- **CI no GitHub Actions** (`.github/workflows/ci.yml`): lint, teste de arquitetura, testes de API com cobertura mínima, E2E Playwright, pip-audit, build e varredura da imagem com Trivy.
- **Publicação no ACR** pelo próprio workflow, em push na `main`, autenticando por **OIDC** (credencial federada no Entra ID), sem segredo de longa duração. Fica desligada até as variáveis `ACR_NAME`, `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` e `AZURE_SUBSCRIPTION_ID` existirem no repositório.
- **Promoção** dev → hml → prd pelo repositório `gitops` (Azure Repos) e Flux, conforme a skill de deploy do budo-lab, automatizada por `deploy/promover.sh`:
  - dev: automático após a imagem; hml: workflow manual; prd: workflow manual que abre PR para a branch `prd` (aprovação humana).
  - A mesma identidade OIDC obtém token do Azure DevOps (recurso `499b84ac-…`) para commit e PR: sem PAT.
  - Verificação somente leitura (`deploy/verificar.sh`): imagem aplicada pelo Flux, rollout concluído, pods prontos (readiness em `/health`) e restrição de IP presente.
  - Os manifestos do app ficam versionados aqui em `gitops/apps/cadastro-projetos/base`; o script copia a cada promoção.
- Actions de terceiros **fixadas por hash de commit**.

## Alternativas consideradas
- **Azure Pipelines lendo o GitHub**: mantém tudo no Azure DevOps, mas divide a qualidade do PR entre duas ferramentas. O `azure-pipelines.yml` da v0.1 foi removido.
- **Flux lendo direto do GitHub**: unifica o git, mas foge do padrão já montado no lab. Reavaliar quando o harness for agnóstico de plataforma.

## Consequências
- PR só entra com CI verde (exige proteção de branch, ver README).
- Uma configuração manual única: app registration com credencial federada para `repo:alexandrebudo/LUZA-projetos:ref:refs/heads/main` e papel `AcrPush` no ACR.
- Dois gits (código no GitHub, estado do cluster no Azure Repos): rastreabilidade pela tag da imagem, que é o commit curto daqui.

## Guardrails relacionados
OPS-03, SEC-01, SEC-02; DEP-03 e DEP-04 do budo-lab.
