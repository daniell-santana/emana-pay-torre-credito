# Requisito funcional de modelagem - Emana Pay
Book de Metricas v2.4.0 | vigencia 2026-07-01

Documento de entrada para Analytics Engineering. Descreve o que cada tabela
precisa entregar para sustentar as metricas oficiais, sem prescrever a
implementacao fisica.

## `fato_originacao`

- **Grao**: 1 linha por contrato
- **Origem**: core_credito.contratos (Databricks, camada gold)
- **SLA de atualizacao**: D-1, 06h30 BRT
- **Metricas sustentadas** (3): `credito_originado`, `taxa_aprovacao`, `ticket_medio_originacao`
- **Recortes exigidos**: `regiao`, `uf`, `nivel_plano`, `marca`, `faixa_risco`, `canal`, `publico_prioritario`, `ano_mes`, `trimestre`, `produto`

- **Testes que precisam existir no dbt**:
  - Não somar com fato_negocio_mes: granularidades diferentes, gera fan-out.
  - Denominador é PROPOSTA, não consultora. Uma consultora pode ter várias.

## `fato_performance_safra`

- **Grao**: 1 linha por safra × MOB × produto × faixa × canal
- **Origem**: core_credito.posicao_carteira_mensal
- **SLA de atualizacao**: M+1, 5º dia útil
- **Metricas sustentadas** (4): `npl90`, `npl30`, `saldo_carteira`, `perda_esperada`
- **Recortes exigidos**: `ano_mes`, `trimestre`, `produto`

- **Testes que precisam existir no dbt**:
  - Ler o NPL da carteira total mascara safra ruim: carteira nova dilui o indicador. A leitura correta é por safra × MOB (visão vintage).
  - LGD é parâmetro versionado. Alterar exige nova versão do Book.

## `fato_negocio_mes`

- **Grao**: 1 linha por consultora × mês
- **Origem**: core_vendas.pedidos_consultora
- **SLA de atualizacao**: D-1, 05h00 BRT
- **Metricas sustentadas** (6): `gmv_core`, `tpv`, `receita_mdr`, `consultoras_ativas`, `gmv_por_consultora`, `margem_core_gerada`
- **Recortes exigidos**: `regiao`, `uf`, `nivel_plano`, `marca`, `faixa_risco`, `canal`, `publico_prioritario`, `ano_mes`, `trimestre`

- **Testes que precisam existir no dbt**:
  - Não somar entre meses. É métrica não aditiva no tempo (distinct count).
  - Margem é parâmetro versionado, revista trimestralmente.

## `fato_jornada_mensal`

- **Grao**: 1 linha por mês
- **Origem**: dim_consultora.indice_convite_emana (camada gold)
- **SLA de atualizacao**: D-1, 05h00 BRT
- **Metricas sustentadas** (5): `consultoras_convidadas`, `consultoras_cadastradas_emana`, `consultoras_ativas_emana`, `churn_emana_no_mes`, `churn_emana_acumulado`
- **Recortes exigidos**: `ano_mes`, `trimestre`

- **Testes que precisam existir no dbt**:
  - Não confundir com 'consultoras_ativas' (core Natura/Avon). Este é só uso do Emana Pay.
  - Métrica de estoque (acumulada), não soma entre meses. A taxa de churn mensal correta usa o churn do mês sobre a base ativa do mês anterior, não este total.
