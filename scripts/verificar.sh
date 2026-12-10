#!/usr/bin/env bash
# Verifica um ambiente depois do Flux aplicar (DEP-06): imagem esperada, rollout concluído, health 200
# pelo ingress compartilhado do ambiente, em /projetos (ADR-004).
# Uso: scripts/verificar.sh <dev|hml|prd> <tag>   (precisa de az logado; usa AKS_NAME e AKS_RG)
# Só lê o cluster (get, rollout status): quem aplica é o Flux, nunca este script (DEP-04).
set -euo pipefail
AMB="$1"; TAG="$2"; APP=cadastro-projetos; PREFIXO=/projetos; NS="$APP-$AMB"; LIMITE_S="${LIMITE_S:-600}"
: "${AKS_NAME:?defina AKS_NAME}" "${AKS_RG:?defina AKS_RG}"

if ! command -v kubelogin >/dev/null; then
  mkdir -p "$HOME/.local/bin"
  az aks install-cli --install-location "$HOME/.local/bin/kubectl" \
    --kubelogin-install-location "$HOME/.local/bin/kubelogin" >/dev/null
  export PATH="$HOME/.local/bin:$PATH"
fi
az aks get-credentials -g "$AKS_RG" -n "$AKS_NAME" --overwrite-existing >/dev/null
kubelogin convert-kubeconfig -l azurecli

fim=$((SECONDS + LIMITE_S))
echo "Aguardando o Flux publicar $APP:$TAG em $AMB (até ${LIMITE_S}s)..."
until [[ "$(kubectl -n "$NS" get deploy "$APP" -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null)" == *":$TAG" ]]; do
  (( SECONDS < fim )) || { echo "ERRO: o Flux não aplicou a tag $TAG a tempo"; kubectl -n flux-system get kustomizations || true; exit 1; }
  sleep 10
done

kubectl -n "$NS" rollout status "deploy/$APP" --timeout=300s

IP=""
until [[ -n "$IP" ]]; do
  (( SECONDS < fim )) || { echo "ERRO: ingress sem IP público (o controlador nginx-$AMB da plataforma existe?)"; exit 1; }
  IP=$(kubectl -n "$NS" get ingress "$APP" -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)
  [[ -n "$IP" ]] || sleep 5
done

for caminho in "$PREFIXO/health" "$PREFIXO/api/v1/catalogo/projetos?limit=1" "$PREFIXO/" "$PREFIXO/docs"; do
  codigo=$(curl -sS -o /dev/null -w '%{http_code}' --retry 5 --retry-delay 3 --retry-all-errors "http://$IP$caminho")
  echo "GET $caminho -> HTTP $codigo"
  [[ "$codigo" == 200 ]] || { echo "ERRO: esperado 200"; exit 1; }
done

echo "OK: $AMB publicado com $APP:$TAG em http://$IP$PREFIXO/"
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  {
    echo "### $AMB: $APP:$TAG"
    echo "- Tela: http://$IP$PREFIXO/"
    echo "- Catálogo: http://$IP$PREFIXO/api/v1/catalogo/projetos · Swagger: http://$IP$PREFIXO/docs"
    echo "- Verificação: Flux aplicou, rollout concluído; health, API, tela e Swagger com HTTP 200 pelo ingress"
  } >> "$GITHUB_STEP_SUMMARY"
fi
