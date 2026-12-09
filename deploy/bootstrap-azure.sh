#!/usr/bin/env bash
# Configuração única do Azure para o CI/CD do LUZA-projetos (ADR-002). Rodar com uma conta de dono
# da assinatura e administradora da organização budo-lab no Azure DevOps (az login).
#
#   deploy/bootstrap-azure.sh descobrir     # somente leitura: o que existe no lab
#   deploy/bootstrap-azure.sh configurar    # cria a identidade do pipeline e dá as permissões mínimas
#
# O que "configurar" cria (custo zero):
#   - App registration + service principal "gh-luza-projetos" com credencial federada (OIDC) para a main do repo
#   - Papéis: AcrPush no ACR; AKS Cluster User + AKS RBAC Reader no cluster (só leitura, DEP-04)
#   - Usuário da identidade na organização do Azure DevOps, como Contributor do projeto (commit no gitops e PRs;
#     a branch prd continua protegida pela branch policy)
set -euo pipefail

MODO="${1:-descobrir}"
RG="${AKS_RG:-rg-budo-lab-shared}"
ADO_ORG="${ADO_ORG:-budo-lab}"
ADO_PROJECT="${ADO_PROJECT:-harness}"
GH_REPO="${GH_REPO:-alexandrebudo/LUZA-projetos}"
APP_NOME="${APP_NOME:-gh-luza-projetos}"
ADO_RES=499b84ac-1321-427f-aa17-267ca6975798

ado() {  # chamada REST no Azure DevOps com o token do az login
  local metodo="$1" url="$2"; shift 2
  az rest --method "$metodo" --url "$url" --resource "$ADO_RES" "$@"
}

ACR="$(az acr list -g "$RG" --query "[0].name" -o tsv 2>/dev/null || true)"
AKS="$(az aks list -g "$RG" --query "[0].name" -o tsv 2>/dev/null || true)"

if [[ "$MODO" == descobrir ]]; then
  echo "== Assinatura";  az account show --query "{nome:name, id:id, tenant:tenantId, usuario:user.name}" -o table
  echo "== Grupo $RG";   az group show -n "$RG" --query "{local:location, estado:properties.provisioningState}" -o table || echo "GRUPO NÃO EXISTE"
  echo "== ACR";         echo "${ACR:-NÃO ENCONTRADO}"
  echo "== AKS"
  if [[ -n "$AKS" ]]; then
    az aks show -g "$RG" -n "$AKS" --query "{nome:name, estado:powerState.code, versao:kubernetesVersion, aad:aadProfile.managed, azureRbac:aadProfile.enableAzureRbac, nos:agentPoolProfiles[0].count}" -o table
    echo "== Flux (configurações GitOps)"
    az k8s-configuration flux list -g "$RG" -c "$AKS" -t managedClusters \
      --query "[].{nome:name, branch:repositoryRef.branch, url:gitRepository.url, estado:complianceState}" -o table || true
  else
    echo "NÃO ENCONTRADO"
  fi
  echo "== Azure DevOps: repositório gitops em $ADO_ORG/$ADO_PROJECT"
  ado get "https://dev.azure.com/$ADO_ORG/$ADO_PROJECT/_apis/git/repositories/gitops?api-version=7.1" \
    --query "{nome:name, branchPadrao:defaultBranch}" -o table || echo "REPOSITÓRIO gitops NÃO ENCONTRADO"
  ado get "https://dev.azure.com/$ADO_ORG/$ADO_PROJECT/_apis/git/repositories/gitops/refs?filter=heads/&api-version=7.1" \
    --query "value[].name" -o tsv || true
  echo "== Identidade do pipeline"
  az ad app list --display-name "$APP_NOME" --query "[].{nome:displayName, appId:appId}" -o table
  exit 0
fi

[[ "$MODO" == configurar ]] || { echo "modo inválido: $MODO" >&2; exit 2; }
[[ -n "$ACR" && -n "$AKS" ]] || { echo "ACR ou AKS não encontrados em $RG; rode 'descobrir' primeiro" >&2; exit 1; }

echo "== 1/4 identidade $APP_NOME"
APP_ID="$(az ad app list --display-name "$APP_NOME" --query "[0].appId" -o tsv)"
if [[ -z "$APP_ID" ]]; then
  APP_ID="$(az ad app create --display-name "$APP_NOME" --query appId -o tsv)"
fi
SP_ID="$(az ad sp show --id "$APP_ID" --query id -o tsv 2>/dev/null || az ad sp create --id "$APP_ID" --query id -o tsv)"
SUBJECT="repo:${GH_REPO}:ref:refs/heads/main"
if ! az ad app federated-credential list --id "$APP_ID" --query "[?subject=='$SUBJECT'] | [0].name" -o tsv | grep -q .; then
  az ad app federated-credential create --id "$APP_ID" --parameters "{\"name\":\"github-main\",\"issuer\":\"https://token.actions.githubusercontent.com\",\"subject\":\"$SUBJECT\",\"audiences\":[\"api://AzureADTokenExchange\"]}" -o none
fi

echo "== 2/4 papéis no Azure (mínimos)"
ACR_ID="$(az acr show -n "$ACR" --query id -o tsv)"
AKS_ID="$(az aks show -g "$RG" -n "$AKS" --query id -o tsv)"
for par in "AcrPush|$ACR_ID" "Azure Kubernetes Service Cluster User Role|$AKS_ID" "Azure Kubernetes Service RBAC Reader|$AKS_ID"; do
  papel="${par%%|*}"; escopo="${par#*|}"
  az role assignment create --assignee-object-id "$SP_ID" --assignee-principal-type ServicePrincipal \
    --role "$papel" --scope "$escopo" -o none 2>/dev/null || echo "   ($papel já atribuído)"
done

echo "== 3/4 Azure DevOps: identidade como Contributor de $ADO_PROJECT"
PROJ_ID="$(ado get "https://dev.azure.com/$ADO_ORG/_apis/projects/$ADO_PROJECT?api-version=7.1" --query id -o tsv)"
ado post "https://vsaex.dev.azure.com/$ADO_ORG/_apis/serviceprincipalentitlements?api-version=7.1-preview.1" \
  --headers "Content-Type=application/json" \
  --body "{\"accessLevel\":{\"accountLicenseType\":\"express\"},\"projectEntitlements\":[{\"group\":{\"groupType\":\"projectContributor\"},\"projectRef\":{\"id\":\"$PROJ_ID\"}}],\"servicePrincipal\":{\"origin\":\"aad\",\"originId\":\"$SP_ID\",\"subjectKind\":\"servicePrincipal\"}}" \
  --query "{ok:operationResult.isSuccess, erros:operationResult.errors}" -o json

echo "== 4/4 variáveis para o GitHub ($GH_REPO → Settings → Secrets and variables → Actions → Variables)"
cat <<EOF
ACR_NAME=$ACR
AKS_RG=$RG
AKS_NAME=$AKS
ADO_ORG=$ADO_ORG
ADO_PROJECT=$ADO_PROJECT
AZURE_CLIENT_ID=$APP_ID
AZURE_TENANT_ID=$(az account show --query tenantId -o tsv)
AZURE_SUBSCRIPTION_ID=$(az account show --query id -o tsv)
IPS_PERMITIDOS=<seu IP público>/32
EOF
