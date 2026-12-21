# ADR-004: GitOps neste repositório e ingress compartilhado por ambiente
Status: Aceito (substitui a parte de promoção e local dos manifestos do ADR-002)
Data: 2026-12-10
Autor: Martin (revisado por: Alexandre Budó)

## Contexto
Três serviços da LUZA vão para o mesmo AKS do budo-lab: luza-timesheet (site), luza-users e este cadastro de
projetos. Cada um tinha nascido com um jeito de entregar. O luza-users guardava os manifestos no próprio
repositório, e este os copiava para um repositório `gitops` no Azure Repos. Além disso, cada um abria um IP
por ambiente (9 IPs) e todos criavam os namespaces `dev`, `hml` e `prd`, disputando o mesmo objeto no Flux.

## Decisão
1. **Um padrão para os três**: manifestos em `gitops/` deste repositório; o Flux lê o GitHub (`main` para dev e
   hml, branch `prd` protegida para produção). Promoção por commit; prd por PR com aprovação humana.
2. **Namespace por serviço e ambiente**: `cadastro-projetos-dev`, `-hml`, `-prd`, gerados por `scripts/ambiente.py`.
3. **Ingress compartilhado por ambiente**: classe `nginx-<amb>` (add-on de roteamento do AKS, um controlador e
   um IP por ambiente, provisionados pela plataforma no luza-timesheet). Este serviço fica em `/projetos`; o
   ingress tira o prefixo, `UVICORN_ROOT_PATH=/projetos` acerta o Swagger e a tela monta os caminhos a partir do
   endereço em que foi aberta.
4. **Restrição por IP de origem** (ADR-003) migra do `loadBalancerSourceRanges` deste Service para o controlador
   do ambiente, gerada a partir de `IPS_PERMITIDOS`, recusando `0.0.0.0/0`.
5. Mantidos do ADR-002: CI no GitHub Actions, OIDC sem segredo, actions fixadas por hash, Trivy na imagem.

## Alternativas consideradas
- **Manter o gitops no Azure Repos** (ADR-002): exige credencial entre plataformas e diverge dos outros dois
  serviços; o Alexandre escolheu o padrão do luza-users para todos.
- **IP próprio por serviço**: 9 IPs pagos no lab, sem ganho.

## Consequências
- Ordem de provisionamento: plataforma (luza-timesheet) → este serviço (`infra/provisionar.sh`).
- `deploy/promover.sh`, `deploy/bootstrap-azure.sh` e `deploy/verificar.sh` saem; entram `scripts/ambiente.py`,
  `scripts/verificar.sh` e os workflows `cd`, `promover` e `verificar-prd`.
- O bot do Actions faz commits de promoção em `main` (como no luza-users). Enquanto for assim, a proteção da
  `main` não pode bloquear o bot; os PRs humanos continuam exigindo CI verde.
- O repositório precisa continuar público para o Flux ler sem credencial; se ficar privado, deploy key só de
  leitura criada pelo Alexandre.

## Guardrails relacionados
DEP-02, DEP-03, DEP-04, DEP-06, DEP-07, DEP-10; OPS-03, OPS-05; SEC-01, SEC-02.

## Revisão 2026-12-20: verificação dentro do cluster

O primeiro deploy em dev (versão `fd22cf2`) subiu e ficou pronto no cluster, mas a verificação falhou e o pipeline reverteu:
o `verificar.sh` testava pelo IP do ingress, e o ingress só aceita `IPS_PERMITIDOS` (ADR-003). O runner do GitHub não está
nessa lista, nem deve estar (são milhares de IPs que mudam).

Decisão: a checagem funcional roda **dentro do cluster**, num Job versionado no gitops (`verificacao.yaml`) e aplicado pelo
Flux junto com a versão. O Job usa a própria imagem, espera `/health` responder com a versão esperada (a imagem carrega a
tag em `APP_VERSION`) e chama API, tela e Swagger. O pipeline continua só lendo o cluster (DEP-04): espera o Job terminar,
mostra a saída e confere a classe e o IP do ingress. O acesso de fora pelo ingress vira opcional (`VERIFICAR_EXTERNO=1`),
para quando a origem estiver em `IPS_PERMITIDOS`.

Limite conhecido: o roteamento do nginx em `/projetos` não é exercitado pelo pipeline; fica coberto pela configuração
do ingress (conferida), pelos testes de prefixo da aplicação e pela checagem manual M1/M2 a partir de um IP liberado.
