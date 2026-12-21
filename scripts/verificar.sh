#!/usr/bin/env bash
# Verifica um ambiente depois do Flux aplicar (DEP-06): imagem esperada, rollout concluído e o Job de verificação
# da versão concluído DENTRO do cluster (health na versão certa, API, tela e Swagger com 200). O ingress é conferido
# pela configuração (classe e IP). Acesso de fora pelo IP do ingress só com VERIFICAR_EXTERNO=1: o ingress aceita apenas
# IPS_PERMITIDOS (ADR-003) e o runner do GitHub não está nessa lista.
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

JOB="$APP-verificacao-${TAG:0:7}"
echo "Aguardando o Job $JOB (verificação dentro do cluster)..."
while :; do
  OK=$(kubectl -n "$NS" get job "$JOB" -o jsonpath='{.status.conditions[?(@.type=="Complete")].status}' 2>/dev/null || true)
  FALHOU=$(kubectl -n "$NS" get job "$JOB" -o jsonpath='{.status.conditions[?(@.type=="Failed")].status}' 2>/dev/null || true)
  [[ "$OK" == True || "$FALHOU" == True ]] && break
  (( SECONDS < fim )) || { FALHOU=True; echo "ERRO: o Job $JOB não terminou a tempo (o Flux aplicou o manifesto?)"; break; }
  sleep 10
done
echo "--- saída do Job $JOB"
kubectl -n "$NS" logs "job/$JOB" --tail=40 2>/dev/null || echo "(logs indisponíveis para esta identidade; veja no cluster)"
echo "---"
[[ "$FALHOU" != True ]] || { echo "ERRO: verificação dentro do cluster falhou"; exit 1; }

CLASSE=$(kubectl -n "$NS" get ingress "$APP" -o jsonpath='{.spec.ingressClassName}' 2>/dev/null || true)
[[ "$CLASSE" == "nginx-$AMB" ]] || { echo "ERRO: ingress com classe '$CLASSE' (esperado nginx-$AMB)"; exit 1; }
IP=""
until [[ -n "$IP" ]]; do
  (( SECONDS < fim )) || { echo "ERRO: ingress sem IP público (o controlador nginx-$AMB da plataforma existe?)"; exit 1; }
  IP=$(kubectl -n "$NS" get ingress "$APP" -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)
  [[ -n "$IP" ]] || sleep 5
done

if [[ "${VERIFICAR_EXTERNO:-0}" == 1 ]]; then
  for caminho in "$PREFIXO/health" "$PREFIXO/api/v1/catalogo/projetos?limit=1" "$PREFIXO/" "$PREFIXO/docs"; do
    codigo=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 20 --retry 3 --retry-delay 3 --retry-all-errors "http://$IP$caminho" || true)
    echo "GET $caminho (externo) -> HTTP $codigo"
    [[ "$codigo" == 200 ]] || { echo "ERRO: esperado 200 pelo ingress (este IP de origem está em IPS_PERMITIDOS?)"; exit 1; }
  done
fi

echo "OK: $AMB publicado com $APP:$TAG em http://$IP$PREFIXO/"
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  {
    echo "### $AMB: $APP:$TAG"
    echo "- Tela: http://$IP$PREFIXO/"
    echo "- Catálogo: http://$IP$PREFIXO/api/v1/catalogo/projetos · Swagger: http://$IP$PREFIXO/docs"
    echo "- Verificação: Flux aplicou, rollout concluído, Job $JOB concluído no cluster (versão $TAG respondendo; API, tela e Swagger com 200); ingress nginx-$AMB com IP"
    echo "- Acesso externo: só pelos IPS_PERMITIDOS (ADR-003)"
  } >> "$GITHUB_STEP_SUMMARY"
fi
