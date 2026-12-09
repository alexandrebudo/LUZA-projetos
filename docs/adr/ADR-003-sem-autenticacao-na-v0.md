# ADR-003: Publicar a v0.1 sem autenticação, restrita por IP de origem

Status: Aceito (com prazo)
Data: 2026-12-09
Autor: Martin (revisado por: Alexandre Budó)

## Contexto
Pedido explícito: "sem login, sem segurança". O Service `LoadBalancer` expõe um IP público, e a API permite alterar e excluir dados.

## Decisão
- v0.1 sem autenticação na tela e na API.
- **Obrigatório** restringir a origem no `service.yaml` (`loadBalancerSourceRanges`) aos IPs de quem usa o lab.
- Nenhum dado pessoal sensível nos cadastros (só nomes de gerente e responsável).

## Alternativas consideradas
- **Entra ID na tela + chave de API no catálogo**: o caminho certo para uso real; adiado por pedido.
- **Sem restrição de IP**: qualquer pessoa na internet altera ou apaga o cadastro. Descartado.

## Consequências
- Exceção consciente a SEC-03 e SEC-04 (parcial: a validação de entrada existe).
- Gatilho que encerra esta decisão: primeiro consumidor fora do lab, ou primeiro dado real. A partir daí, autenticação na tela (Entra ID) e no catálogo (chave por sistema consumidor ou APIM).

## Guardrails relacionados
SEC-03, SEC-04, SEC-05, LOG-04.
