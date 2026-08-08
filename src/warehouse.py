"""
Monta o Star Schema em DuckDB.

    dim_consultora ---\
    dim_produto ------ >--- fato_originacao
    dim_tempo --------/      fato_performance_safra
                             fato_negocio_mes

Escolha de modelagem: 3 fatos com graos distintos e explicitos, dimensoes
conformadas (a mesma dim_consultora serve os tres fatos). O grao de cada fato
esta declarado no Book de Metricas, o que evita o fan-out classico de somar
credito originado com GMV na mesma consulta.
"""
from __future__ import annotations

from pathlib import Path

import duckdb

from gerar_dados import gerar

DB_PATH = Path(__file__).resolve().parent.parent / "dados" / "emana.duckdb"

DDL = """
CREATE OR REPLACE TABLE dim_consultora AS SELECT * FROM df_dim_consultora;
CREATE OR REPLACE TABLE dim_produto    AS SELECT * FROM df_dim_produto;
CREATE OR REPLACE TABLE dim_tempo      AS SELECT * FROM df_dim_tempo;

CREATE OR REPLACE TABLE fato_originacao        AS SELECT * FROM df_fato_originacao;
CREATE OR REPLACE TABLE fato_performance_safra AS SELECT * FROM df_fato_performance_safra;
CREATE OR REPLACE TABLE fato_negocio_mes       AS SELECT * FROM df_fato_negocio_mes;
CREATE OR REPLACE TABLE fato_jornada_mensal    AS SELECT * FROM df_fato_jornada_mensal;

-- visao de conveniencia para o Tableau / self-service: carteira x safra x MOB
CREATE OR REPLACE VIEW vw_vintage AS
SELECT
    p.safra,
    p.mob,
    p.canal_originacao,
    p.faixa_risco_originacao        AS faixa_risco,
    pr.nome_produto                 AS produto,
    SUM(p.saldo_carteira)           AS saldo_carteira,
    SUM(p.saldo_atraso_30)          AS saldo_atraso_30,
    SUM(p.saldo_atraso_90)          AS saldo_atraso_90,
    SUM(p.valor_originado_safra)    AS valor_originado_safra
FROM fato_performance_safra p
LEFT JOIN dim_produto pr ON pr.cod_produto = p.cod_produto
GROUP BY 1,2,3,4,5;

-- cosseta de retencao: para cada mes de cadastro (cohort), quantas seguem ativas
-- em cada MOB (meses desde o cadastro). E a base do grafico de retencao classico.
CREATE OR REPLACE VIEW vw_cohort AS
WITH base AS (
    SELECT sk_consultora, indice_cadastro_emana AS cohort, indice_churn_emana AS churn,
           canal_aquisicao, faixa_risco, nivel_plano
    FROM dim_consultora WHERE indice_cadastro_emana >= 0
),
tam AS (SELECT cohort, COUNT(*) AS tamanho_cohort FROM base GROUP BY 1)
SELECT b.cohort, t.tamanho_cohort, mob.mob,
       SUM(CASE WHEN b.churn < 0 OR b.churn > b.cohort + mob.mob THEN 1 ELSE 0 END) AS ativas
FROM base b
JOIN tam t ON t.cohort = b.cohort
CROSS JOIN (SELECT UNNEST(RANGE(0, 12)) AS mob) mob
WHERE b.cohort + mob.mob <= 23
GROUP BY 1,2,3;
"""

# Enriquecimento pos-carga do dim_consultora: tier de maturidade (analogia de programa
# de fidelidade aereo), saude financeira composta e faixa de volume de vendas. Calculado
# em SQL, uma vez, sobre o warehouse ja montado - fica disponivel como dimensao normal
# para filtro e para o Book de Metricas, sem duplicar logica no gerador.
SQL_ENRIQUECIMENTO = """
CREATE OR REPLACE TEMP TABLE _enriquecimento AS
WITH gmv_janelas AS (
    -- so olha para quem esta ATIVA hoje: tier e saude sao sobre a base viva,
    -- nao misturam quem ja deu churn (isso ja tem tratamento proprio em outra tela)
    SELECT c.sk_consultora,
           AVG(CASE WHEN n.indice_mes BETWEEN c.indice_cadastro_emana AND c.indice_cadastro_emana + 1
                    THEN n.gmv_core END) AS gmv_base,
           AVG(CASE WHEN n.indice_mes >= 21 THEN n.gmv_core END) AS gmv_recente
    FROM dim_consultora c
    JOIN fato_negocio_mes n ON n.sk_consultora = c.sk_consultora
    WHERE c.status_jornada = 'Ativa'
    GROUP BY 1
),
volume AS (
    SELECT sk_consultora,
           CASE NTILE(3) OVER (ORDER BY media_gmv)
                WHEN 1 THEN 'Baixo' WHEN 2 THEN 'Médio' ELSE 'Alto' END AS faixa_volume
    FROM (SELECT sk_consultora, AVG(gmv_core) AS media_gmv
          FROM fato_negocio_mes WHERE gmv_core > 0 GROUP BY 1)
)
SELECT
    c.sk_consultora,
    CASE WHEN c.indice_cadastro_emana >= 0 THEN 23 - c.indice_cadastro_emana END AS meses_relacionamento,
    -- tier = analogia de programa de fidelidade aereo, calculado sobre tempo de casa
    -- na base ATIVA (quem ja deu churn sai da tabela de tiers e vira caso de retencao)
    CASE
        WHEN c.status_jornada != 'Ativa' THEN NULL
        WHEN (23 - c.indice_cadastro_emana) <= 3  THEN 'Bronze'
        WHEN (23 - c.indice_cadastro_emana) <= 9  THEN 'Prata'
        WHEN (23 - c.indice_cadastro_emana) <= 18 THEN 'Ouro'
        ELSE 'Platina'
    END AS tier_emana,
    v.faixa_volume,
    -- saude financeira: metade score de credito, 35% trajetoria de GMV (cresceu/caiu
    -- desde os primeiros meses) e 15% bonus de tempo de casa (fidelidade/graduacao -
    -- peso deliberado, nao e um numero escondido: reconhece tempo de relacionamento
    -- como parte da saude, do jeito que um programa de milhagem faz). Calculado so
    -- para quem esta ativa hoje.
    CASE WHEN c.status_jornada = 'Ativa' THEN
        ROUND(
            0.50 * (c.score_credito / 1000.0 * 100)
            + 0.35 * COALESCE(LEAST(100, GREATEST(0,
                    (g.gmv_recente / NULLIF(g.gmv_base, 0) - 0.7) / 0.6 * 100)), 50)
            + 0.15 * LEAST(100, (23 - c.indice_cadastro_emana) * 3.2)
        , 1)
    END AS saude_financeira
FROM dim_consultora c
LEFT JOIN gmv_janelas g ON g.sk_consultora = c.sk_consultora
LEFT JOIN volume v ON v.sk_consultora = c.sk_consultora;

ALTER TABLE dim_consultora ADD COLUMN meses_relacionamento INTEGER;
ALTER TABLE dim_consultora ADD COLUMN tier_emana VARCHAR;
ALTER TABLE dim_consultora ADD COLUMN faixa_volume VARCHAR;
ALTER TABLE dim_consultora ADD COLUMN saude_financeira DOUBLE;

UPDATE dim_consultora SET
    meses_relacionamento = e.meses_relacionamento,
    tier_emana = e.tier_emana,
    faixa_volume = e.faixa_volume,
    saude_financeira = e.saude_financeira
FROM _enriquecimento e
WHERE dim_consultora.sk_consultora = e.sk_consultora;

DROP TABLE _enriquecimento;
"""


def construir(reconstruir: bool = True) -> duckdb.DuckDBPyConnection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if reconstruir and DB_PATH.exists():
        DB_PATH.unlink()
    con = duckdb.connect(str(DB_PATH))
    tabelas = gerar()
    for nome, df in tabelas.items():
        con.register(f"df_{nome}", df)
    con.execute(DDL)
    for nome in tabelas:
        con.unregister(f"df_{nome}")
    con.execute(SQL_ENRIQUECIMENTO)
    return con


def conectar() -> duckdb.DuckDBPyConnection:
    if not DB_PATH.exists():
        return construir()
    return duckdb.connect(str(DB_PATH))


if __name__ == "__main__":
    con = construir()
    print(f"Warehouse gravado em {DB_PATH}\n")
    for (t,) in con.execute("SHOW TABLES").fetchall():
        n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:26s} {n:>9,}")
