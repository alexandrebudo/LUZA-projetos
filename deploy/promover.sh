#!/usr/bin/env bash
# Promove uma imagem do cadastro-projetos para um ambiente, mexendo SÓ no repositório gitops (DEP-04).
# Quem aplica no cluster é o Flux.
#
#   deploy/promover.sh <dev|hml|prd> <tag>
#
# dev  : commit na main do gitops (automático após o CI).
# hml  : commit na main; exige que a tag seja a que está em dev (mesma imagem, DEP-06).
# prd  : branch release/* a partir de prd + PR com pacote de release; humano aprova (DEP-03).
#
# Variáveis: ACR_NAME, ADO_ORG, ADO_PROJECT, IPS_PERMITIDOS (CIDRs separados por vírgula).
# Opcionais: ADO_REPO (gitops), GITOPS_URL (testes), ADO_TOKEN (senão, obtido via az com OIDC),
#            ORIGEM_URL, EXECUCAO_URL, EVIDENCIA_HML (texto para o PR de prd), DRY_RUN=1 (não faz push).
set -euo pipefail

AMB="${1:?uso: promover.sh <dev|hml|prd> <tag>}"
TAG="${2:?informe a tag (commit curto da imagem)}"
APP=cadastro-projetos
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"

case "$AMB" in dev|hml|prd) ;; *) echo "ambiente inválido: $AMB" >&2; exit 2 ;; esac
[[ "$TAG" =~ ^[0-9a-f]{7,40}$ ]] || { echo "tag inválida: $TAG (esperado commit curto)" >&2; exit 2; }
: "${ACR_NAME:?defina ACR_NAME}"
: "${IPS_PERMITIDOS:?defina IPS_PERMITIDOS: sem login, o serviço só pode abrir para IPs conhecidos (ADR-003)}"

ADO_REPO="${ADO_REPO:-gitops}"
if [[ -z "${GITOPS_URL:-}" ]]; then
  : "${ADO_ORG:?defina ADO_ORG}" "${ADO_PROJECT:?defina ADO_PROJECT}"
  GITOPS_URL="https://dev.azure.com/${ADO_ORG}/${ADO_PROJECT}/_git/${ADO_REPO}"
fi
if [[ "$GITOPS_URL" == https://* && -z "${ADO_TOKEN:-}" ]]; then
  # Recurso do Azure DevOps; o token vem do login OIDC da identidade do pipeline
  ADO_TOKEN="$(az account get-access-token --resource 499b84ac-1321-427f-aa17-267ca6975798 --query accessToken -o tsv)"
fi
git_() {
  if [[ -n "${ADO_TOKEN:-}" ]]; then git -c http.extraHeader="Authorization: Bearer ${ADO_TOKEN}" "$@"; else git "$@"; fi
}

IMAGEM="${ACR_NAME}.azurecr.io/${APP}"
TRAB="$(mktemp -d)"
trap 'rm -rf "$TRAB"' EXIT
REPO="$TRAB/gitops"

tag_em() {  # tag atual do app no ambiente $1, lida do repositório já clonado
  local arq="$REPO/envs/$1/kustomization.yaml"
  [[ -f "$arq" ]] || return 0
  awk -v nome="$APP" '
    $0 ~ "- name: " nome "$" {achou=1; next}
    achou && /newTag:/ {gsub(/.*newTag: */, ""); gsub(/["'\'']/, ""); print; exit}
    achou && /- name:/ {achou=0}' "$arq"
}

echo "==> clonando gitops"
git_ clone -q --no-single-branch --depth 50 "$GITOPS_URL" "$REPO"
cd "$REPO"
git config user.name "pipeline cadastro-projetos"
git config user.email "pipeline@luza-projetos.invalid"

if [[ "$AMB" == prd ]]; then
  git show-ref -q "refs/remotes/origin/prd" || { echo "branch prd não existe no gitops" >&2; exit 1; }
fi

# Regra de promoção: a mesma imagem segue dev -> hml -> prd, nunca reconstruída
git checkout -q main
case "$AMB" in
  hml)
    EM_DEV="$(tag_em dev)"
    [[ "$EM_DEV" == "$TAG" ]] || { echo "hml só recebe a tag que está em dev (dev=$EM_DEV, pedida=$TAG)" >&2; exit 1; }
    ;;
  prd)
    EM_HML="$(tag_em hml)"
    [[ "$EM_HML" == "$TAG" ]] || { echo "prd só recebe a tag que está em hml (hml=$EM_HML, pedida=$TAG)" >&2; exit 1; }
    ;;
esac

if [[ "$AMB" == prd ]]; then
  RAMO="release/${APP}-${TAG}"
  git checkout -q -B "$RAMO" origin/prd
else
  RAMO=main
fi
ANTERIOR="$(tag_em "$AMB")"
if [[ "$ANTERIOR" == "$TAG" ]]; then
  echo "==> $AMB já está em $TAG; nada a fazer"
  exit 0
fi

echo "==> atualizando manifestos (anterior: ${ANTERIOR:-nenhuma})"
mkdir -p "apps/$APP"
rm -rf "apps/$APP/base"
cp -R "$RAIZ/gitops/apps/$APP/base" "apps/$APP/base"

ENV_DIR="envs/$AMB"
if [[ ! -f "$ENV_DIR/kustomization.yaml" ]]; then
  echo "$ENV_DIR/kustomization.yaml não existe no gitops (lab não provisionado?)" >&2
  exit 1
fi

# Acesso por IP de origem (ADR-003), gerado a partir de IPS_PERMITIDOS
{
  echo "# Gerado por deploy/promover.sh a partir de IPS_PERMITIDOS (ADR-003). Não edite à mão."
  echo "apiVersion: v1"
  echo "kind: Service"
  echo "metadata: {name: $APP}"
  echo "spec:"
  echo "  loadBalancerSourceRanges:"
  IFS=',' read -ra IPS <<< "$IPS_PERMITIDOS"
  for ip in "${IPS[@]}"; do
    ip="$(echo "$ip" | tr -d '[:space:]')"
    [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]{1,2}$ ]] || { echo "IP/CIDR inválido em IPS_PERMITIDOS: '$ip'" >&2; exit 1; }
    [[ "$ip" == "0.0.0.0/0" ]] && { echo "0.0.0.0/0 abriria o cadastro sem login para a internet (ADR-003)" >&2; exit 1; }
    echo "    - $ip"
  done
} > "$ENV_DIR/$APP-acesso.yaml"

(
  cd "$ENV_DIR"
  grep -q "../../apps/$APP/base" kustomization.yaml || kustomize edit add resource "../../apps/$APP/base"
  grep -q "$APP-acesso.yaml" kustomization.yaml || kustomize edit add patch --path "$APP-acesso.yaml"
  kustomize edit set image "${APP}=${IMAGEM}:${TAG}"
)

echo "==> validando com kustomize build"
SAIDA="$(kustomize build "$ENV_DIR")"
grep -q "image: ${IMAGEM}:${TAG}" <<< "$SAIDA" || { echo "imagem não aparece no build" >&2; exit 1; }
grep -q "loadBalancerSourceRanges" <<< "$SAIDA" || { echo "restrição de IP não aparece no build" >&2; exit 1; }

git add -A
git commit -q -F - <<EOF
deploy($APP): $AMB -> $TAG

Anterior: ${ANTERIOR:-nenhuma}
Origem: ${ORIGEM_URL:-local}
Execucao: ${EXECUCAO_URL:-local}
EOF
echo "==> commit $(git rev-parse --short HEAD)"

if [[ "${DRY_RUN:-0}" == 1 ]]; then
  echo "==> DRY_RUN: sem push"
  git --no-pager show --stat HEAD | tail -n +1
  exit 0
fi

if [[ "$AMB" != prd ]]; then
  for tentativa in 1 2; do
    git_ push -q origin HEAD:main && break
    [[ $tentativa == 2 ]] && { echo "push recusado duas vezes" >&2; exit 1; }
    echo "==> main andou; rebase e nova tentativa"
    git_ pull -q --rebase origin main
  done
  echo "==> $AMB promovido para $TAG; o Flux aplica em alguns minutos"
  exit 0
fi

# Produção: branch + PR. O pipeline para aqui; a aprovação é humana.
git_ push -q -f origin "HEAD:refs/heads/$RAMO"
DESCRICAO=$(cat <<EOF
## Release $APP -> $TAG

**O que muda:** imagem \`${IMAGEM}:${TAG}\`. Origem: ${ORIGEM_URL:-n/d}

**Evidências de hml:** ${EVIDENCIA_HML:-mesma tag está em envs/hml (verificada pelo pipeline)}

**Versão atual em prd (rollback):** \`${ANTERIOR:-nenhuma}\`. Para reverter, PR de revert deste merge.

**Riscos:** baixo; sem migração de banco nesta versão (ADR-001). **Observar depois:** rollout do Deployment, readiness /health, logs com severity=ERROR.

Pipeline: ${EXECUCAO_URL:-n/d}
EOF
)
API="${GITOPS_URL/\/_git\/*/}/_apis/git/repositories/${ADO_REPO}/pullrequests?api-version=7.1"
CORPO="$(python3 -c 'import json,sys; print(json.dumps({"sourceRefName":"refs/heads/"+sys.argv[1],"targetRefName":"refs/heads/prd","title":sys.argv[2],"description":sys.argv[3][:3900]}))' \
  "$RAMO" "release($APP): prd -> $TAG" "$DESCRICAO")"
RESP="$(curl -sS -X POST "$API" -H "Authorization: Bearer ${ADO_TOKEN}" -H "Content-Type: application/json" -d "$CORPO")"
PR_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("pullRequestId",""))' <<< "$RESP" || true)"
if [[ -z "$PR_ID" ]]; then
  grep -q "TF401179" <<< "$RESP" && { echo "==> já existe PR aberto para $RAMO; branch atualizada"; exit 0; }
  echo "falha ao abrir PR: $RESP" >&2
  exit 1
fi
URL_PR="${GITOPS_URL}/pullrequest/${PR_ID}"
echo "==> PR aberto: $URL_PR (aguarda aprovação humana)"
[[ -n "${GITHUB_STEP_SUMMARY:-}" ]] && echo "### PR de produção: [${PR_ID}](${URL_PR}) — aguarda aprovação" >> "$GITHUB_STEP_SUMMARY"
exit 0
