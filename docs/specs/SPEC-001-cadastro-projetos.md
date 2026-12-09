# SPEC-001 — Cadastro de projetos e catálogo para o timesheet

Status: Implementada (v0.1.0) · Dono: Alexandre Budó · Arquitetura: Martin · Qualidade: Uncle

## 1. Problema

O timesheet precisa de uma lista confiável de projetos, já com a estrutura organizacional e contratual a que cada um pertence, para apontar e apropriar horas. Outros sistemas também precisam consumir essa lista.

## 2. Escopo

Dentro:
- Cadastro (criar, consultar, alterar, inativar, excluir) de Tipo de Empresa, Empresa, Departamento, Centro de Custo, Contrato, Serviço e Projeto.
- Tela web única, sem login.
- API REST de leitura (catálogo) para outros sistemas.

Fora (nesta versão): autenticação e perfis, apontamento de horas, baseline e alocação de pessoas, auditoria de quem alterou, importação em lote.

## 3. Modelo

```
Tipo de Empresa (apoio)
      │ 1:N
Empresa ─1:N─► Departamento ─1:N─► Centro de Custo ─1:N─► Contrato ─1:N─► Serviço ─1:N─► Projeto
```

| ID | Regra |
|---|---|
| RN-01 | Todo registro (exceto Tipo de Empresa) pertence a exatamente um registro do nível acima. |
| RN-02 | Um projeto pertence a exatamente um serviço; um serviço pode ter vários projetos. |
| RN-03 | Código de projeto é único. CNPJ de empresa é único quando informado. Nome de tipo de empresa é único. |
| RN-04 | Data de fim não pode ser anterior à data de início (contrato e projeto). |
| RN-05 | Registro com filhos não pode ser excluído; deve ser inativado. |
| RN-06 | Status de projeto: `planejado` (padrão), `em_andamento`, `pausado`, `concluido`, `cancelado`. |
| RN-07 | O catálogo mostra somente projetos ativos, salvo pedido explícito (`incluir_inativos=true`). |
| RN-08 | Valores monetários e horas em decimal, nunca ponto flutuante (CC-06). |

Campos de cada cadastro: ver README §Estrutura (fonte única em `app/recursos.py`).

## 4. Contrato da API

- CRUD: `/api/v1/{tipos-empresa|empresas|departamentos|centros-custo|contratos|servicos|projetos}`.
- Catálogo (somente leitura): `/api/v1/catalogo/projetos`, `/api/v1/catalogo/projetos/{codigo}`, `/api/v1/catalogo/estrutura`.
- Contrato formal: `/openapi.json` (gerado). Paginação por `limit`/`offset`, total em `X-Total-Count`.
- Erros em RFC 9457 (`application/problem+json`), com `correlation_id`.
- Evolução: `/api/v1/catalogo/*` só recebe mudanças aditivas. Remover ou renomear campo exige `/api/v2`.

## 5. Critérios de aceite

| ID | Dado / Quando / Então | Teste |
|---|---|---|
| CA-01 | Dado um serviço, quando cadastro dois projetos nele, então ambos aparecem filtrando pelo serviço. | `test_servico_tem_varios_projetos` |
| CA-02 | Quando cadastro projeto sem serviço ou com serviço inexistente, então recebo 422. | `test_projeto_exige_um_servico_valido` |
| CA-03 | Quando repito o código de um projeto, então recebo 409 e a tela mostra o erro. | `test_codigo_de_projeto_unico`, E2E |
| CA-04 | Quando tento excluir serviço com projetos, então recebo 409. | `test_alterar_e_nao_excluir_com_filhos`, E2E |
| CA-05 | Quando consulto o catálogo, então cada projeto traz serviço, contrato, centro de custo, departamento e empresa. | `test_catalogo` |
| CA-06 | Dado um projeto inativo, quando consulto o catálogo, então ele não aparece, a menos que peça `incluir_inativos`. | `test_catalogo_oculta_inativos` |
| CA-07 | Quando ocorre qualquer erro, então a resposta segue RFC 9457 e traz `correlation_id`. | `test_erro_404_no_formato_problem_details` |
| CA-08 | Dado rede lenta, quando troco de aba antes da resposta, então a aba nova não recebe dados da anterior nem quebra. | E2E `test_trocar_de_aba_*`, `test_tabela_da_aba_anterior_*` |

## 6. Requisitos não funcionais (assumidos)

Uso interno, dezenas de usuários, leitura dominante; sem SLA formal no lab. RPO: último backup do disco; RTO: minutos (recriação do pod). Ver ADR-001 e ADR-003.
