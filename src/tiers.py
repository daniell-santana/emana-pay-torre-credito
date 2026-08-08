"""
Tiers de maturidade no relacionamento com o Emana Pay - analogia de programa de
fidelidade aereo (Bronze/Prata/Ouro/Platina), calculado sobre tempo de casa da
base ATIVA (quem ja deu churn tem tratamento proprio na aba de Retencao).

Por que essa tela existe: um painel só de funil e churn empurra a leitura para
"tudo esta indo mal". Isso e um vies de indicador de atraso (lagging). Segundo a
literatura de lifecycle de fintech (Mastercard, Gainsight), o antidoto e mapear
indicadores de PROCESSO (leading) por estagio da jornada, nao só o resultado
final. Cada tier tem un conjunto de indicadores e um playbook diferente -
uma consultora nova precisa de ativacao rapida; uma veterana com bom score
precisa de retencao premium e cross-sell, nao de outro incentivo de cadastro.
"""
from __future__ import annotations

from filtros import clausula_consultora, clausula_periodo, montar_where

ORDEM_TIER = "CASE tier_emana WHEN 'Bronze' THEN 1 WHEN 'Prata' THEN 2 WHEN 'Ouro' THEN 3 ELSE 4 END"

PLAYBOOKS = {
    "Bronze": {
        "estagio": "Embarque",
        "janela": "0 a 3 meses de conta",
        "objetivo": "Provar valor rápido e formar o hábito de uso.",
        "indicadores_processo": [
            "Taxa de ativação em 30 dias (1º pedido pago pelo Emana Pay)",
            "% de onboarding concluído sem abandono",
            "Tempo até a 1ª transação",
        ],
        "indicador_resultado": "GMV médio mensal e taxa de adoção de crédito",
        "acao_sugerida": ("Onboarding assistido via loja/franquia (não só digital) e um primeiro "
                          "limite pequeno e rápido, para gerar a primeira experiência positiva "
                          "sem expor a operação a risco alto logo de cara."),
        "risco_se_ignorado": ("É a janela de maior taxa de abandono do funil inteiro — quem não "
                              "ativa em 30–60 dias dificilmente ativa depois."),
        "cor": "bronze",
    },
    "Prata": {
        "estagio": "Em voo",
        "janela": "4 a 9 meses de conta",
        "objetivo": "Consolidar frequência de uso e testar limite de crédito maior.",
        "indicadores_processo": [
            "Frequência de uso mensal (meses ativos consecutivos)",
            "Trajetória de GMV (crescendo, estável ou caindo)",
            "Taxa de graduação de score de crédito",
        ],
        "indicador_resultado": "Crescimento de ticket médio e adoção de crédito",
        "acao_sugerida": ("Oferecer aumento gradual de limite condicionado a uso consistente, e "
                          "introduzir produtos de recebimento (adquirência) para quem só usa o "
                          "cartão."),
        "risco_se_ignorado": ("Quem não aumenta engajamento nessa janela tende a estabilizar baixo "
                              "ou começar a trajetória de queda que antecede o churn."),
        "cor": "prata",
    },
    "Ouro": {
        "estagio": "Cruzeiro",
        "janela": "10 a 18 meses de conta",
        "objetivo": "Manter saúde financeira e aumentar profundidade de produto.",
        "indicadores_processo": [
            "Saúde financeira composta (score + trajetória de GMV)",
            "Utilização do limite de crédito (nem ocioso, nem estourado)",
            "Diversificação de produtos usados (cartão, adquirência, crédito)",
        ],
        "indicador_resultado": "GMV consistente e ticket médio de crédito",
        "acao_sugerida": ("Cross-sell de adquirência e antecipação de recebíveis para quem só usa "
                          "o cartão; monitorar sinais de queda de GMV como gatilho de contato "
                          "proativo antes de virar risco de saída."),
        "risco_se_ignorado": ("Essa é a maior fatia da base ativa — perder eficiência aqui pesa "
                              "mais no resultado agregado do que qualquer outro tier."),
        "cor": "ouro",
    },
    "Platina": {
        "estagio": "Elite",
        "janela": "19+ meses de conta",
        "objetivo": "Reter com tratamento premium e maximizar margem, sem tratar como recém-chegada.",
        "indicadores_processo": [
            "Saúde financeira composta (score + trajetória de GMV + tempo de casa)",
            "Margem gerada no core Natura/Avon",
            "Potencial de indicação/embaixadora",
        ],
        "indicador_resultado": "Margem gerada e receita de MDR",
        "acao_sugerida": ("Atendimento consultivo dedicado (não script de call center), condições "
                          "de crédito diferenciadas e programa de indicação — o custo de perder "
                          "uma Platina é maior que o de adquirir várias Bronze."),
        "risco_se_ignorado": ("É o grupo mais caro de perder e o mais suscetível a ofertas de "
                              "concorrentes se sentir tratado como \"mais um\" cadastro novo."),
        "cor": "platina",
    },
}


def resumo_tiers(con, filtros: dict | None = None) -> dict:
    filtros = filtros or {}
    partes_c, params_c = clausula_consultora(filtros, alias="c")
    where_base, params_base = montar_where(
        (["c.tier_emana IS NOT NULL"] + partes_c, params_c))

    sql = f"""
    WITH base AS (
        SELECT c.sk_consultora, c.tier_emana, c.saude_financeira, c.meses_relacionamento
        FROM dim_consultora c
        {where_base}
    ),
    gmv AS (
        SELECT sk_consultora, AVG(gmv_core) AS gmv_medio, SUM(tpv_adquirencia) AS tpv
        FROM fato_negocio_mes WHERE indice_mes >= 21 GROUP BY 1
    ),
    credito AS (
        SELECT sk_consultora,
               SUM(CASE WHEN aprovado THEN valor_originado ELSE 0 END) AS originado,
               MAX(CASE WHEN aprovado THEN 1 ELSE 0 END) AS usa_credito
        FROM fato_originacao GROUP BY 1
    )
    SELECT b.tier_emana AS tier,
           COUNT(*) AS consultoras,
           ROUND(AVG(b.saude_financeira),1) AS saude_media,
           ROUND(AVG(b.meses_relacionamento),1) AS tempo_medio_meses,
           ROUND(AVG(g.gmv_medio),2) AS gmv_medio_mensal,
           ROUND(AVG(g.tpv),2) AS tpv_medio_mensal,
           ROUND(100.0 * AVG(COALESCE(cr.usa_credito,0)),1) AS pct_usa_credito,
           ROUND(AVG(cr.originado),2) AS credito_medio_originado,
           ROUND(SUM(g.gmv_medio) * 0.31,2) AS margem_estimada_mensal
    FROM base b
    LEFT JOIN gmv g ON g.sk_consultora = b.sk_consultora
    LEFT JOIN credito cr ON cr.sk_consultora = b.sk_consultora
    GROUP BY 1
    ORDER BY {ORDEM_TIER.replace('tier_emana','b.tier_emana')}
    """
    rows = con.execute(sql, params_base).fetchdf().to_dict(orient="records")
    total = sum(r["consultoras"] for r in rows) or 1
    for r in rows:
        r["share"] = round(r["consultoras"] / total * 100, 1)
        r["playbook"] = PLAYBOOKS.get(r["tier"], {})
    return {"tiers": rows, "total_ativas": total, "sql": sql.strip()}


def timeline_maturidade(con, filtros: dict | None = None) -> dict:
    """Distribuicao de meses de relacionamento (para o grafico de linha do tempo)."""
    filtros = filtros or {}
    partes_c, params_c = clausula_consultora(filtros, alias="c")
    where, params = montar_where(
        (["c.tier_emana IS NOT NULL"] + partes_c, params_c))
    sql = f"""
    SELECT meses_relacionamento, tier_emana AS tier, COUNT(*) AS qtd
    FROM dim_consultora c
    {where}
    GROUP BY 1, 2 ORDER BY 1
    """
    linhas = con.execute(sql, params).fetchdf().to_dict(orient="records")
    return {"pontos": linhas, "sql": sql.strip()}


def contagem_status_geral(con, filtros: dict | None = None) -> list[dict]:
    """Visao ainda mais larga: inclui quem nunca foi elegivel, convidada e churn -
    para o card de 'panorama completo' na Visao Geral, nao so a base ativa."""
    filtros = filtros or {}
    partes_c, params_c = clausula_consultora(filtros, alias="c")
    where, params = montar_where((partes_c, params_c))
    sql = f"""
    SELECT status_jornada AS status, COUNT(*) AS qtd
    FROM dim_consultora c
    {where}
    GROUP BY 1
    """
    return con.execute(sql, params).fetchdf().to_dict(orient="records")
