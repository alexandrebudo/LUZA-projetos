## O que muda
<!-- Uma ou duas frases. Ligue à spec: docs/specs/SPEC-001-cadastro-projetos.md#... -->

## Por quê
<!-- Problema ou requisito. Decisão nova? Registre um ADR em docs/adr/. -->

## Como foi verificado
<!-- Comandos e resultados. Nada de "deve funcionar". -->

## Definition of Done (Uncle)
- [ ] CI verde: lint, arquitetura, testes de API (cobertura ≥ 85%), E2E, pip-audit, Trivy
- [ ] Comportamento novo coberto por teste, incluindo caminho triste
- [ ] Bug corrigido tem teste que o reproduz e falhava antes da correção (TST-06)
- [ ] Contrato da API: mudança só aditiva em `/api/v1/catalogo/*` (ou nova versão)
- [ ] Spec e README (histórico de versões) atualizados
- [ ] Checklist de segurança revisado (docs/qualidade/plano-de-testes.md §5)

## Validado por
<!-- Pessoa que validou o comportamento (human-in-the-loop). -->
