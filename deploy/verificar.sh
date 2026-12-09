#!/usr/bin/env bash
# Verifica um ambiente depois da promoção (DEP-06). Somente leitura no cluster: get, rollout status.
#
#   deploy/verificar.sh <dev|hml|prd> <tag>
#
# Sucesso: o Deployment roda a imagem <tag>, o rollout concluiu e os pods estão prontos
# (a readiness probe chama GET /health dentro do cluster).
# Variáveis: AKS_RG, AKS_NAME, ACR_NAME. Opcional: ESPERA_MAX (segundos, padrão 600).
set -euo pipefail

AMB="${1:?uso: verificar.sh <dev|hml|prd> <tag>}"
TAG="${2:?informe a tag}"
APP=cadastro-projetos
: "${AKS_RG:?defina AKS_RG}" "${AKS_NAME:?defina AKS_NAME}" "${ACR_NAME:?defina ACR_NAME}"
ESPERA_MAX="${ESPERA_MAX:-600}"
ESPERADA="${ACR_NAME}.azurecr.io/${APP}:${TAG}"

if [[ -z "${KUBECONFIG_PRONTO:-}" ]]; then
  az aks get-credentials -g "$AKS_RG" -n "$AKS_NAME" --overwrite-existing --only-show-errors >/dev/null
  kubelogin convert-kubeconfig -l azurecli >/dev/null
fi

echo "==> aguardando o Flux aplicar $ESPERADA em $AMB (até ${ESPERA_MAX}s)"
inicio=$SECONDS
while :; do
  ATUAL="$(kubectl -n "$AMB" get deploy "$APP" -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null || true)"
  [[ "$ATUAL" == "$ESPERADA" ]] && break
  if (( SECONDS - inicio > ESPERA_MAX )); then
    echo "ERRO: após ${ESPERA_MAX}s o Deployment ainda está em '${ATUAL:-inexistente}'" >&2
    kubectl get kustomizations.kustomize.toolkit.fluxcd.io -A 2>/dev/null \
      || echo "(sem permissão para ler o estado do Flux; veja no portal: Kubernetes → GitOps)" >&2
    exit 1
  fi
  sleep 15
done
echo "==> Flux aplicou após $((SECONDS - inicio))s"

kubectl -n "$AMB" rollout status "deploy/$APP" --timeout=300s
PRONTOS="$(kubectl -n "$AMB" get deploy "$APP" -o jsonpath='{.status.readyReplicas}')"
[[ "${PRONTOS:-0}" -ge 1 ]] || { echo "ERRO: nenhum pod pronto (readiness /health falhando)" >&2; exit 1; }

IP=""
for _ in $(seq 1 20); do
  IP="$(kubectl -n "$AMB" get svc "$APP" -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)"
  [[ -n "$IP" ]] && break
  sleep 15
done
RANGES="$(kubectl -n "$AMB" get svc "$APP" -o jsonpath='{.spec.loadBalancerSourceRanges}')"
[[ -n "$RANGES" ]] || { echo "ERRO: serviço sem loadBalancerSourceRanges (ADR-003)" >&2; exit 1; }

echo "==> OK: $AMB em $TAG, ${PRONTOS} pod(s) pronto(s), http://${IP:-<IP pendente>}/ liberado para ${RANGES}"
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  {
    echo "### ${AMB}: \`${TAG}\` no ar"
    echo "- Tela: http://${IP:-pendente}/ · API: http://${IP:-pendente}/docs"
    echo "- Pods prontos: ${PRONTOS} · Acesso liberado para: \`${RANGES}\`"
  } >> "$GITHUB_STEP_SUMMARY"
fi
