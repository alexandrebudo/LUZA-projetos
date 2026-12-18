#!/usr/bin/env bash
# Provisiona o cadastro de projetos (LUZA-projetos) no budo-lab (AKS + Flux), uma vez, por uma pessoa (DEP-02).
#
# Pré-requisitos na sua máquina: az (logado com `az login`), gh (logado com `gh auth login`) e git.
# É idempotente: reaproveita o que já existir (grupo, ACR, AKS, extensão do Flux) e só cria o que falta.
#
# Uso:  ./infra/provisionar.sh            mostra o plano e pede confirmação
#       ./infra/provisionar.sh --sim      pula a confirmação
set -euo pipefail

# ---------- parâmetros (sobrescreva por variável de ambiente) ----------
RG="${RG:-rg-budo-lab-shared}"
LOC="${LOC:-brazilsouth}"
AKS="${AKS:-aks-budo-lab}"
VM_SIZE="${VM_SIZE:-Standard_D2als_v6}"   # 2 vCPU, 4 GiB (B2s não é liberado em assinaturas novas no brazilsouth)
REPO="${REPO:-alexandrebudo/LUZA-projetos}"
APP_NAME="${APP_NAME:-gh-luza-projetos}"
TAGS=(solucao=budo-lab ambiente=shared dono=alexandre gerenciado-por=humano custo=lab)

log() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
existe() { "$@" >/dev/null 2>&1; }

for cmd in az gh git; do
  command -v "$cmd" >/dev/null || { echo "Falta o comando '$cmd'."; exit 1; }
done
az account show >/dev/null || { echo "Rode 'az login' antes."; exit 1; }
gh auth status >/dev/null 2>&1 || { echo "Rode 'gh auth login' antes."; exit 1; }

log "Preparando a CLI e a assinatura (extensões e provedores)"
az config set extension.use_dynamic_install=yes_without_prompt extension.dynamic_install_allow_preview=false -o none
for ext in k8s-configuration k8s-extension; do
  az extension add --name "$ext" --upgrade --yes -o none
done
for ns in Microsoft.ContainerService Microsoft.ContainerRegistry Microsoft.KubernetesConfiguration Microsoft.Kubernetes; do
  estado=$(az provider show -n "$ns" --query registrationState -o tsv 2>/dev/null || echo NotRegistered)
  if [[ "$estado" != "Registered" ]]; then
    echo "Registrando o provedor $ns (pode levar alguns minutos)..."
    az provider register -n "$ns" --wait -o none
  fi
done

SUB_ID=$(az account show --query id -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)
SUB_NOME=$(az account show --query name -o tsv)

# ACR: reaproveita o primeiro do grupo; senão cria um nome novo
ACR="${ACR:-}"
if [[ -z "$ACR" ]] && existe az group show -n "$RG"; then
  ACR=$(az acr list -g "$RG" --query "[0].name" -o tsv 2>/dev/null || true)
fi
ACR="${ACR:-acrbudolab$(printf '%02d' $((RANDOM % 100)))}"

cat <<EOF

Plano de provisionamento do cadastro de projetos
  Assinatura ........ $SUB_NOME ($SUB_ID)
  Grupo ............. $RG ($LOC)
  ACR ............... $ACR              (Basic: custo baixo)
  AKS ............... $AKS ($VM_SIZE, 1 nó, tier free)   (custo relevante enquanto ligado)
  Flux .............. 3 configurações lendo https://github.com/$REPO
                      dev e hml na branch main; prd na branch prd
  Identidade CI/CD .. app '$APP_NAME' com OIDC do GitHub (sem segredo)
                      papéis: AcrPush no ACR; Cluster User e RBAC Reader no AKS
  GitHub ............ variáveis do repositório e proteção da branch prd (1 aprovação)
  IPs públicos ...... nenhum novo: usa o ingress do ambiente, da plataforma (ADR-004)

EOF
if [[ "${1:-}" != "--sim" ]]; then
  read -r -p "Confirma? (digite sim) " resposta
  [[ "$resposta" == "sim" ]] || { echo "Cancelado."; exit 1; }
fi

# ---------- 1. grupo, registro de imagens e cluster ----------
log "Grupo $RG"
az group create -n "$RG" -l "$LOC" --tags "${TAGS[@]}" -o none

log "ACR $ACR"
existe az acr show -n "$ACR" -g "$RG" || az acr create -n "$ACR" -g "$RG" -l "$LOC" --sku Basic --tags "${TAGS[@]}" -o none
ACR_ID=$(az acr show -n "$ACR" -g "$RG" --query id -o tsv)

log "AKS $AKS (pode levar alguns minutos)"
if ! existe az aks show -n "$AKS" -g "$RG"; then
  az aks create -n "$AKS" -g "$RG" -l "$LOC" --tier free \
    --node-count 1 --node-vm-size "$VM_SIZE" \
    --enable-managed-identity --enable-oidc-issuer --enable-workload-identity \
    --enable-aad --enable-azure-rbac \
    --attach-acr "$ACR" --generate-ssh-keys --tags "${TAGS[@]}" -o none
else
  estado=$(az aks show -n "$AKS" -g "$RG" --query powerState.code -o tsv)
  [[ "$estado" == "Running" ]] || { log "AKS parado; ligando"; az aks start -n "$AKS" -g "$RG"; }
  az aks update -n "$AKS" -g "$RG" --attach-acr "$ACR" -o none
fi
AKS_ID=$(az aks show -n "$AKS" -g "$RG" --query id -o tsv)

log "Acesso de administrador ao cluster para você"
EU=$(az ad signed-in-user show --query id -o tsv)
az role assignment create --assignee-object-id "$EU" --assignee-principal-type User \
  --role "Azure Kubernetes Service RBAC Cluster Admin" --scope "$AKS_ID" -o none 2>/dev/null || true

# ---------- 2. Flux ----------
log "Extensão do Flux"
existe az k8s-extension show -g "$RG" -c "$AKS" -t managedClusters -n flux ||
  az k8s-extension create -g "$RG" -c "$AKS" -t managedClusters --name flux --extension-type microsoft.flux -o none

log "Branch prd no GitHub"
if ! gh api "repos/$REPO/branches/prd" >/dev/null 2>&1; then
  SHA_MAIN=$(gh api "repos/$REPO/git/ref/heads/main" --jq .object.sha)
  gh api -X POST "repos/$REPO/git/refs" -f ref=refs/heads/prd -f sha="$SHA_MAIN" >/dev/null
fi

for AMB in dev hml prd; do
  BRANCH=main; [[ "$AMB" == "prd" ]] && BRANCH=prd
  NOME="cadastro-projetos-$AMB"
  log "Flux: $NOME (branch $BRANCH, gitops/envs/$AMB)"
  if existe az k8s-configuration flux show -g "$RG" -c "$AKS" -t managedClusters -n "$NOME"; then
    echo "já existe"
  else
    # Repositório público: o Flux lê sem credencial. Se ficar privado, ver o README (deploy key).
    az k8s-configuration flux create -g "$RG" -c "$AKS" -t managedClusters -n "$NOME" \
      --namespace flux-system --scope cluster \
      -u "https://github.com/$REPO" --branch "$BRANCH" --interval 1m \
      --kustomization name="$AMB" path="./gitops/envs/$AMB" prune=true sync_interval=1m -o none
  fi
done

# ---------- 3. identidade do GitHub Actions (OIDC, sem segredo) ----------
log "Identidade $APP_NAME"
APP_ID=$(az ad app list --display-name "$APP_NAME" --query "[0].appId" -o tsv)
if [[ -z "$APP_ID" ]]; then
  APP_ID=$(az ad app create --display-name "$APP_NAME" --query appId -o tsv)
fi
existe az ad sp show --id "$APP_ID" || az ad sp create --id "$APP_ID" -o none
SP_ID=$(az ad sp show --id "$APP_ID" --query id -o tsv)

# O GitHub pode apresentar o repositório por nome ou por nome@id (formato novo, imutável): registra os dois.
OWNER_ID=$(gh api "repos/$REPO" --jq .owner.id)
REPO_ID=$(gh api "repos/$REPO" --jq .id)
SUJEITO_ID="repo:${REPO%%/*}@${OWNER_ID}/${REPO##*/}@${REPO_ID}"
for AMB in dev hml prd; do
  for par in "github-$AMB|repo:$REPO:environment:$AMB" "github-$AMB-id|$SUJEITO_ID:environment:$AMB"; do
    NOME_FC="${par%%|*}"; SUJEITO="${par##*|}"
    JA_EXISTE=$(az ad app federated-credential list --id "$APP_ID" --query "[?name=='$NOME_FC'].name" -o tsv)
    if [[ -z "$JA_EXISTE" ]]; then
      az ad app federated-credential create --id "$APP_ID" --parameters "{
        \"name\": \"$NOME_FC\",
        \"issuer\": \"https://token.actions.githubusercontent.com\",
        \"subject\": \"$SUJEITO\",
        \"audiences\": [\"api://AzureADTokenExchange\"]
      }" -o none
    fi
  done
done

log "Papéis da identidade (privilégio mínimo)"
for par in "AcrPush|$ACR_ID" \
           "Azure Kubernetes Service Cluster User Role|$AKS_ID" \
           "Azure Kubernetes Service RBAC Reader|$AKS_ID"; do
  az role assignment create --assignee-object-id "$SP_ID" --assignee-principal-type ServicePrincipal \
    --role "${par%%|*}" --scope "${par##*|}" -o none 2>/dev/null || true
done

# ---------- 4. GitHub: variáveis e proteção de prd ----------
log "Variáveis do repositório $REPO"
gh variable set AZURE_CLIENT_ID       -R "$REPO" -b "$APP_ID"
gh variable set AZURE_TENANT_ID       -R "$REPO" -b "$TENANT_ID"
gh variable set AZURE_SUBSCRIPTION_ID -R "$REPO" -b "$SUB_ID"
gh variable set ACR_NAME              -R "$REPO" -b "$ACR"
gh variable set AKS_NAME              -R "$REPO" -b "$AKS"
gh variable set AKS_RG                -R "$REPO" -b "$RG"

log "Proteção da branch prd (PR com 1 aprovação, sem force push)"
gh api -X PUT "repos/$REPO/branches/prd/protection" --input - >/dev/null <<'JSON'
{
  "required_status_checks": null,
  "enforce_admins": false,
  "required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": true},
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON

log "Permitir que o GitHub Actions abra PRs (para o PR de release em prd)"
gh api -X PUT "repos/$REPO/actions/permissions/workflow" \
  -f default_workflow_permissions=read -F can_approve_pull_request_reviews=true >/dev/null

cat <<EOF

Pronto. Próximos passos:
  0. A plataforma de ingress (um IP por ambiente) vem do luza-timesheet: rode lá
     infra/provisionar-plataforma.sh, se ainda não rodou. Sem ela, o ingress fica sem IP (ADR-004).
  1. Faça um push em main (ou rode o workflow "CD" manualmente): dev é publicado e verificado.
  2. Actions → "Promover" → destino hml.
  3. Actions → "Promover" → destino prd → aprove e mescle o PR de release.
  Para economizar no fim do dia: az aks stop -g $RG -n $AKS
EOF
