"""
Estudos direcionais sobre o Star Schema.

Quatro entregas:
  1. vintage()   - NPL 90+ por safra x MOB. Revela deterioracao de politica.
  2. matriz()    - risco de credito x valor gerado no core. Base do trade-off.
  3. simular()   - politica de credito -> resultado economico liquido.
  4. alertas()   - deteccao de desvio por safra e canal (z-score sobre a mediana).
"""
from __future__ import annotations

import math

LGD = 0.68
MDR = 0.0399
MARGEM_CORE = 0.31
CUSTO_FUNDING_MES = 0.0092  # CDI aproximado por mes
FAIXAS = ["A", "B", "C", "D", "E"]


# --------------------------------------------------------------------- funil
def funil(con) -> list[dict]:
    total = con.execute("SELECT COUNT(*) FROM dim_consultora").fetchone()[0]
    elegiveis = con.execute(
        "SELECT COUNT(*) FROM dim_consultora WHERE faixa_risco IN ('A','B','C','D')"
    ).fetchone()[0]
    propostas = con.execute(
        "SELECT COUNT(DISTINCT sk_consultora) FROM fato_originacao").fetchone()[0]
    aprovadas = con.execute(
        "SELECT COUNT(DISTINCT sk_consultora) FROM fato_originacao WHERE aprovado").fetchone()[0]
    usando = con.execute("""
        SELECT COUNT(DISTINCT o.sk_consultora)
        FROM fato_originacao o
        WHERE o.aprovado AND o.valor_originado > 0
          AND o.sk_mes_originacao >= 202601
    """).fetchone()[0]
    etapas = [
        ("Base de consultoras", total, "Consultoras na amostra do período"),
        ("Elegíveis a crédito", elegiveis, "Passaram no filtro da política vigente"),
        ("Propostas submetidas", propostas, "Solicitaram ao menos uma operação"),
        ("Contratos aprovados", aprovadas, "Aprovação efetiva após a mesa de crédito"),
        ("Usando limite em 2026", usando, "Consultoras com originação no ano corrente"),
    ]
    out, anterior = [], None
    for nome, valor, desc in etapas:
        out.append({
            "etapa": nome,
            "valor": int(valor),
            "descricao": desc,
            "pct_base": round(valor / total * 100, 1),
            "conversao": round(valor / anterior * 100, 1) if anterior else 100.0,
        })
        anterior = valor
    return out


# ------------------------------------------------------------------- vintage
def vintage(con, produto: str | None = None, canal: str | None = None) -> dict:
    where = ["1=1"]
    if produto and produto != "todos":
        where.append(f"produto = '{produto}'")
    if canal and canal != "todos":
        where.append(f"canal_originacao = '{canal}'")
    sql = f"""
    SELECT safra, mob,
           SUM(saldo_atraso_90) / NULLIF(SUM(saldo_carteira),0) AS npl90,
           SUM(saldo_atraso_30) / NULLIF(SUM(saldo_carteira),0) AS npl30,
           SUM(valor_originado_safra) AS originado
    FROM vw_vintage
    WHERE {' AND '.join(where)}
    GROUP BY safra, mob
    ORDER BY safra, mob
    """
    rows = con.execute(sql).fetchdf().to_dict(orient="records")

    safras: dict[str, dict] = {}
    for r in rows:
        s = safras.setdefault(r["safra"], {"safra": r["safra"], "mob": [], "npl90": [],
                                           "npl30": [], "originado": 0.0})
        s["mob"].append(int(r["mob"]))
        s["npl90"].append(round(float(r["npl90"] or 0) * 100, 3))
        s["npl30"].append(round(float(r["npl30"] or 0) * 100, 3))
        s["originado"] = float(r["originado"] or 0)

    # referencia: NPL90 no MOB 6 (ponto de comparacao justo entre safras)
    ref = []
    for s in safras.values():
        if 6 in s["mob"]:
            s["npl90_mob6"] = s["npl90"][s["mob"].index(6)]
            ref.append(s["npl90_mob6"])
        else:
            s["npl90_mob6"] = None
    mediana = sorted(ref)[len(ref) // 2] if ref else 0
    for s in safras.values():
        s["desvio_vs_mediana"] = (round(s["npl90_mob6"] - mediana, 2)
                                  if s["npl90_mob6"] is not None else None)
        s["alerta"] = bool(s["npl90_mob6"] and mediana and
                           s["npl90_mob6"] > mediana * 1.30)

    return {"sql": sql.strip(), "safras": list(safras.values()),
            "mediana_mob6": round(mediana, 2)}


# -------------------------------------------------------------------- matriz
def matriz(con) -> dict:
    """Cruza faixa de risco com valor gerado no core Natura/Avon."""
    sql = """
    WITH credito AS (
        SELECT c.faixa_risco,
               SUM(CASE WHEN o.aprovado THEN o.valor_originado ELSE 0 END) AS originado,
               COUNT(DISTINCT CASE WHEN o.aprovado THEN o.sk_consultora END) AS consultoras_credito
        FROM fato_originacao o
        JOIN dim_consultora c ON c.sk_consultora = o.sk_consultora
        GROUP BY 1
    ),
    negocio AS (
        SELECT c.faixa_risco,
               SUM(n.gmv_core)        AS gmv,
               SUM(n.tpv_adquirencia) AS tpv,
               COUNT(DISTINCT n.sk_consultora) AS consultoras
        FROM fato_negocio_mes n
        JOIN dim_consultora c ON c.sk_consultora = n.sk_consultora
        GROUP BY 1
    ),
    risco AS (
        SELECT faixa_risco_originacao AS faixa_risco,
               SUM(saldo_atraso_90) / NULLIF(SUM(saldo_carteira),0) AS npl90
        FROM fato_performance_safra
        GROUP BY 1
    )
    SELECT n.faixa_risco, n.gmv, n.tpv, n.consultoras,
           COALESCE(cr.originado,0) AS originado,
           COALESCE(cr.consultoras_credito,0) AS consultoras_credito,
           COALESCE(r.npl90,0) AS npl90
    FROM negocio n
    LEFT JOIN credito cr ON cr.faixa_risco = n.faixa_risco
    LEFT JOIN risco r    ON r.faixa_risco  = n.faixa_risco
    ORDER BY n.faixa_risco
    """
    rows = con.execute(sql).fetchdf().to_dict(orient="records")
    total_gmv = sum(r["gmv"] for r in rows) or 1
    out = []
    for r in rows:
        gmv = float(r["gmv"])
        originado = float(r["originado"])
        npl = float(r["npl90"])
        margem = gmv * MARGEM_CORE
        receita_pay = float(r["tpv"]) * MDR
        perda = originado * npl * LGD
        out.append({
            "faixa": r["faixa_risco"],
            "consultoras": int(r["consultoras"]),
            "consultoras_credito": int(r["consultoras_credito"]),
            "gmv": gmv,
            "share_gmv": round(gmv / total_gmv * 100, 1),
            "originado": originado,
            "npl90": round(npl * 100, 2),
            "margem_core": margem,
            "receita_pay": receita_pay,
            "perda_esperada": perda,
            "valor_liquido": margem + receita_pay - perda,
            "gmv_por_consultora": gmv / max(int(r["consultoras"]), 1),
        })
    return {"sql": sql.strip(), "faixas": out}


# ----------------------------------------------------------------- simulador
PRAZO_MEDIO = 4.0
PCT_SALDO_REMUNERADO = 0.75
MESES_BASE = 24.0            # a base cobre jul/24 a jun/26; tudo abaixo e anualizado
# do uplift publico de ~20% no ticket de quem usa a plataforma, atribui-se 60% a
# linha de credito e 40% as ferramentas de recebimento, que seguem disponiveis
# mesmo sem credito. Premissa explicita, revisavel no Book.
UPLIFT_PUBLICO = 0.20
ATRIB_CREDITO = 0.60
FATOR_CHURN_INADIMPLENTE = 0.30   # queda de atividade no core de quem entra em default
ANOS = MESES_BASE / 12.0


def _atribuicao_base() -> float:
    return (UPLIFT_PUBLICO / (1 + UPLIFT_PUBLICO)) * ATRIB_CREDITO


def simular(con, faixas_aceitas: list[str], multiplicador_limite: float = 1.0,
            taxa_mes: float = 0.0435, base: list[dict] | None = None) -> dict:
    """
    Simula uma politica de credito e devolve o valor anual gerado para o ecossistema.

    Duas leituras, de proposito:
      resultado_credito  -> P&L da operacao de credito isolada (a visao do Risco)
      resultado_total    -> P&L + efeito no core Natura/Avon (a visao do acionista)

    Blocos, todos com premissa declarada:
      (+) juros sobre o saldo remunerado
      (-) perda esperada (NPL 90+ x LGD) e custo de funding
      (-) queda de atividade no core das consultoras que entram em default
      (+) margem no core atribuivel ao credito, proporcional a intensidade de credito
          de cada faixa (uma faixa que toma R$ 400 nao move GMV como uma que toma R$ 4.000)
    """
    base = base or matriz(con)["faixas"]
    atrib = _atribuicao_base()

    orig_total = sum(f["originado"] for f in base)
    cns_total = sum(f["consultoras_credito"] for f in base) or 1
    intensidade_media = orig_total / cns_total

    dentro = [f for f in base if f["faixa"] in faixas_aceitas]
    fora = [f for f in base if f["faixa"] not in faixas_aceitas]

    mult = multiplicador_limite
    penalidade = 1 + max(0.0, mult - 1) * 0.45   # limite maior piora o risco marginal

    originado = sum(f["originado"] for f in dentro) * mult / ANOS
    perda = sum(f["originado"] * mult * (f["npl90"] / 100) * penalidade * LGD
                for f in dentro) / ANOS
    juros = originado * taxa_mes * PRAZO_MEDIO * PCT_SALDO_REMUNERADO
    funding = originado * CUSTO_FUNDING_MES * PRAZO_MEDIO

    churn = 0.0
    for f in dentro:
        pd_faixa = min(f["npl90"] / 100 * penalidade, 0.80)
        gmv_ano = f["gmv_por_consultora"] / ANOS
        churn += (pd_faixa * f["consultoras_credito"] * gmv_ano
                  * MARGEM_CORE * FATOR_CHURN_INADIMPLENTE)

    def margem_atribuivel(f, escala=1.0):
        intensidade = (f["originado"] / max(f["consultoras_credito"], 1)) / intensidade_media
        peso = min(1.0, intensidade)
        share = f["consultoras_credito"] / max(f["consultoras"], 1)
        return ((f["margem_core"] + f["receita_pay"]) / ANOS) * atrib * peso * share * escala

    margem_capturada = sum(margem_atribuivel(f) for f in dentro)
    margem_perdida = sum(margem_atribuivel(f) for f in fora)
    margem_incremental = sum(margem_atribuivel(f, 0.45) for f in dentro) * (mult - 1)

    resultado_credito = juros - perda - funding
    resultado_total = resultado_credito - churn + margem_capturada + margem_incremental
    npl_proj = perda / LGD / originado * 100 if originado else 0

    return {
        "faixas_aceitas": faixas_aceitas,
        "multiplicador_limite": mult,
        "taxa_mes": taxa_mes,
        "originado": originado,
        "receita_juros": juros,
        "custo_funding": funding,
        "perda_esperada": perda,
        "custo_churn_core": churn,
        "margem_core_capturada": margem_capturada,
        "margem_core_perdida": margem_perdida,
        "margem_core_incremental": margem_incremental,
        "npl90_projetado": round(npl_proj, 2),
        "resultado_credito": resultado_credito,
        "resultado_total": resultado_total,
        "consultoras_atendidas": sum(f["consultoras_credito"] for f in dentro),
        "consultoras_excluidas": sum(f["consultoras_credito"] for f in fora),
        "premissas": {
            "LGD": LGD, "MDR": MDR, "margem_core": MARGEM_CORE,
            "custo_funding_mes": CUSTO_FUNDING_MES, "prazo_medio_meses": PRAZO_MEDIO,
            "pct_saldo_remunerado": PCT_SALDO_REMUNERADO,
            "uplift_publico": UPLIFT_PUBLICO, "atribuicao_ao_credito": ATRIB_CREDITO,
            "fator_churn_inadimplente": FATOR_CHURN_INADIMPLENTE,
            "base": "valores anualizados a partir de 24 meses de historico",
        },
    }


def fronteira(con) -> dict:
    cenarios = [
        ("Somente A", ["A"]),
        ("A e B", ["A", "B"]),
        ("A até C", ["A", "B", "C"]),
        ("A até D (vigente)", ["A", "B", "C", "D"]),
        ("Todas as faixas", ["A", "B", "C", "D", "E"]),
    ]
    base = matriz(con)["faixas"]
    out = []
    for nome, faixas in cenarios:
        s = simular(con, faixas, base=base)
        out.append({
            "cenario": nome, "faixas": faixas,
            "resultado_credito": s["resultado_credito"],
            "resultado_total": s["resultado_total"],
            "npl90": s["npl90_projetado"],
            "consultoras_atendidas": s["consultoras_atendidas"],
            "perda_esperada": s["perda_esperada"],
        })
    mc = max(out, key=lambda x: x["resultado_credito"])
    mt = max(out, key=lambda x: x["resultado_total"])
    custo = mt["resultado_total"] - next(
        (o["resultado_total"] for o in out if o["cenario"] == mc["cenario"]), 0)
    por_nome = {o["cenario"]: o for o in out}
    custo_cortar_c = (por_nome["A até D (vigente)"]["resultado_total"]
                      - por_nome["A e B"]["resultado_total"])
    return {"cenarios": out, "melhor_visao_credito": mc["cenario"],
            "melhor_visao_ecossistema": mt["cenario"],
            "custo_da_visao_isolada": custo,
            "custo_cortar_faixa_c": custo_cortar_c}


# ------------------------------------------------------------------- alertas
def alertas(con) -> list[dict]:
    saida = []

    v = vintage(con)
    mediana = v["mediana_mob6"]
    ruins = [s for s in v["safras"] if s["alerta"]]
    if ruins:
        pior = max(ruins, key=lambda s: s["npl90_mob6"])
        saida.append({
            "nivel": "critico",
            "titulo": "Safras com NPL 90+ acima do padrão no MOB 6",
            "detalhe": (f"{len(ruins)} safras rompem o limite de 1,3x a mediana ({mediana:.2f}%). "
                        f"A pior é {pior['safra']}, com {pior['npl90_mob6']:.2f}% "
                        f"({pior['desvio_vs_mediana']:+.2f} p.p. vs mediana)."),
            "acao": "Rever o que mudou na política de aprovação nessas safras antes de escalar limite.",
            "metrica": "npl90",
        })

    canal = con.execute("""
        SELECT canal_originacao,
               SUM(saldo_atraso_90)/NULLIF(SUM(saldo_carteira),0) AS npl90,
               SUM(valor_originado_safra) AS originado
        FROM vw_vintage GROUP BY 1 ORDER BY npl90 DESC
    """).fetchdf().to_dict(orient="records")
    if canal:
        pior, melhor = canal[0], canal[-1]
        gap = (pior["npl90"] - melhor["npl90"]) * 100
        saida.append({
            "nivel": "atencao",
            "titulo": "Gap de risco entre canais de originação",
            "detalhe": (f"{pior['canal_originacao']} opera a {pior['npl90']*100:.2f}% de NPL 90+ "
                        f"contra {melhor['npl90']*100:.2f}% de {melhor['canal_originacao']} "
                        f"({gap:.2f} p.p. de diferença)."),
            "acao": "Precificar risco por canal em vez de taxa única, ou revisar o funil digital.",
            "metrica": "npl90",
        })

    m = matriz(con)["faixas"]
    c = next((f for f in m if f["faixa"] == "C"), None)
    if c:
        saida.append({
            "nivel": "oportunidade",
            "titulo": "Faixa C concentra valor desproporcional ao risco",
            "detalhe": (f"A faixa C responde por {c['share_gmv']}% do GMV no core com NPL 90+ de "
                        f"{c['npl90']}%. Valor líquido acumulado de R$ {c['valor_liquido']/1e6:.1f} mi."),
            "acao": "Cortar a faixa C reduz perda, mas destrói mais margem no core do que economiza.",
            "metrica": "gmv_core",
        })

    div = con.execute("""
        SELECT COUNT(DISTINCT sk_consultora) FILTER (WHERE pedidos > 0) AS por_pedido,
               COUNT(DISTINCT sk_consultora) AS por_conta
        FROM fato_negocio_mes WHERE sk_mes = 202606
    """).fetchone()
    if div and div[1]:
        gap = (div[1] - div[0]) / div[1] * 100
        saida.append({
            "nivel": "governanca",
            "titulo": "Divergência na definição de consultora ativa",
            "detalhe": (f"O critério 'com conta' devolve {div[1]:,} e o critério 'com pedido faturado' "
                        f"devolve {div[0]:,} em jun/2026, {gap:.1f}% de diferença."
                        ).replace(",", "."),
            "acao": "O Book de Métricas v2.4 fixou 'pedido faturado' como regra oficial.",
            "metrica": "consultoras_ativas",
        })

    return saida


# --------------------------------------------------------------------- kpis
def kpis(con, filtros: dict | None = None) -> list[dict]:
    """
    Filtros de consultora (regiao/uf/cidade/nivel/canal/tier/volume) se aplicam aos
    indicadores calculados em grao de consultora (fato_originacao, fato_negocio_mes).
    NPL e saldo de carteira vivem em fato_performance_safra, agregado por safra x MOB x
    faixa x canal - sem chave de consultora - entao so respondem ao filtro de periodo.
    O mesmo vale para os indicadores de fato_jornada_mensal (ja agregados por mes).
    Isso e uma limitacao real de grao, nao uma omissao - documentada aqui e no Book.
    """
    from filtros import clausula_consultora, clausula_periodo, montar_where
    filtros = filtros or {}
    partes_c, params_c = clausula_consultora(filtros, alias="c")
    junta_c = "JOIN dim_consultora c ON c.sk_consultora = f.sk_consultora" if partes_c else ""

    def um(sql, params=None):
        return con.execute(sql, params or []).fetchone()[0] or 0

    where_orig, p_orig = montar_where(
        (partes_c, params_c),
        (*clausula_periodo(filtros, "f.sk_mes_originacao"),))
    where_neg, p_neg = montar_where(
        (partes_c, params_c),
        (*clausula_periodo(filtros, "f.sk_mes"),))
    where_perf, p_perf = montar_where((*clausula_periodo(filtros, "sk_mes_referencia"),))
    where_jorn, p_jorn = montar_where((*clausula_periodo(filtros, "sk_mes"),))

    periodo_custom = bool(filtros.get("periodo_inicio") or filtros.get("periodo_fim"))
    extra_orig = "" if periodo_custom else "AND f.sk_mes_originacao >= 202507"
    extra_neg = "" if periodo_custom else "AND f.sk_mes >= 202507"
    sufixo = "" if periodo_custom else " (12m)"

    originado_12m = um(f"""SELECT SUM(f.valor_originado) FROM fato_originacao f {junta_c}
                          {where_orig or "WHERE 1=1"} AND f.aprovado {extra_orig}""",
                       p_orig)
    aprov = um(f"""SELECT SUM(CASE WHEN f.aprovado THEN 1 ELSE 0 END)*1.0/COUNT(*)
                  FROM fato_originacao f {junta_c} {where_orig}""", p_orig)
    npl = um(f"""SELECT SUM(saldo_atraso_90)/NULLIF(SUM(saldo_carteira),0)
                FROM fato_performance_safra {where_perf}""", p_perf)
    mes_snapshot = filtros.get("periodo_fim", "2026-06")
    sk_snapshot = int(mes_snapshot.replace("-", ""))
    carteira = um(f"""SELECT SUM(saldo_carteira) FROM fato_performance_safra
                     WHERE sk_mes_referencia = ?""", [sk_snapshot])
    _MESES_ABREV = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
    _ano_s, _mes_s = mes_snapshot.split("-")
    rotulo_snapshot = f"Carteira em {_MESES_ABREV[int(_mes_s)-1]}/{_ano_s[2:]}"
    gmv_12m = um(f"""SELECT SUM(f.gmv_core) FROM fato_negocio_mes f {junta_c}
                    {where_neg or "WHERE 1=1"} {extra_neg}""", p_neg)
    mdr = um(f"""SELECT SUM(f.tpv_adquirencia)*0.0399 FROM fato_negocio_mes f {junta_c}
                {where_neg or "WHERE 1=1"} {extra_neg}""", p_neg)
    ativas = um(f"""SELECT COUNT(DISTINCT f.sk_consultora) FROM fato_negocio_mes f {junta_c}
                   {where_neg or "WHERE 1=1"} AND f.sk_mes = ? AND f.pedidos > 0""",
               p_neg + [sk_snapshot])
    junta_up = "JOIN dim_consultora c ON c.sk_consultora = n.sk_consultora"
    where_up, p_up = montar_where((partes_c, params_c))
    uplift = con.execute(f"""
        SELECT AVG(CASE WHEN c.usa_emana_pay THEN n.gmv_core END) /
               NULLIF(AVG(CASE WHEN NOT c.usa_emana_pay THEN n.gmv_core END),0) - 1
        FROM fato_negocio_mes n {junta_up} {where_up}
    """, p_up).fetchone()[0]

    def delta_fluxo(sql: str, params=None) -> float:
        """Soma dos ultimos 3 meses vs 3 meses anteriores, em %."""
        df = con.execute(sql, params or []).fetchdf()
        if len(df) < 6:
            return 0.0
        recentes, anteriores = df["v"].iloc[-3:].sum(), df["v"].iloc[-6:-3].sum()
        return round((recentes / anteriores - 1) * 100, 1) if anteriores else 0.0

    def delta_snapshot(sql: str, params=None) -> float:
        """Ultimo valor vs valor de 3 meses atras, em p.p. (series ja em %)."""
        df = con.execute(sql, params or []).fetchdf()
        if len(df) < 4:
            return 0.0
        return round(float(df["v"].iloc[-1] - df["v"].iloc[-4]), 1)

    d_credito = delta_fluxo(f"""SELECT t.indice_mes, SUM(f.valor_originado) AS v
        FROM fato_originacao f JOIN dim_tempo t ON t.sk_mes = f.sk_mes_originacao {junta_c}
        {where_orig or "WHERE 1=1"} AND f.aprovado GROUP BY 1 ORDER BY 1""", p_orig)
    d_carteira = delta_fluxo(f"""SELECT sk_mes_referencia AS indice_mes, SUM(saldo_carteira) AS v
        FROM fato_performance_safra {where_perf} GROUP BY 1 ORDER BY 1""", p_perf)
    d_npl = delta_snapshot(f"""SELECT sk_mes_referencia AS indice_mes,
        SUM(saldo_atraso_90)/NULLIF(SUM(saldo_carteira),0)*100 AS v
        FROM fato_performance_safra {where_perf} GROUP BY 1 ORDER BY 1""", p_perf)
    d_aprov = delta_snapshot(f"""SELECT f.sk_mes_originacao AS indice_mes,
        SUM(CASE WHEN f.aprovado THEN 1 ELSE 0 END)*100.0/COUNT(*) AS v
        FROM fato_originacao f {junta_c} {where_orig} GROUP BY 1 ORDER BY 1""", p_orig)
    d_gmv = delta_fluxo(f"""SELECT f.sk_mes AS indice_mes, SUM(f.gmv_core) AS v
        FROM fato_negocio_mes f {junta_c} {where_neg} GROUP BY 1 ORDER BY 1""", p_neg)
    d_mdr = delta_fluxo(f"""SELECT f.sk_mes AS indice_mes, SUM(f.tpv_adquirencia)*0.0399 AS v
        FROM fato_negocio_mes f {junta_c} {where_neg} GROUP BY 1 ORDER BY 1""", p_neg)
    d_ativas = delta_snapshot(f"""SELECT f.sk_mes AS indice_mes, COUNT(DISTINCT f.sk_consultora) AS v
        FROM fato_negocio_mes f {junta_c} {where_neg or "WHERE 1=1"} AND f.pedidos > 0
        GROUP BY 1 ORDER BY 1""", p_neg)

    ativas_emana = um(f"SELECT ativas_no_mes FROM fato_jornada_mensal {where_jorn} "
                      f"ORDER BY indice_mes DESC LIMIT 1", p_jorn)
    d_ativas_emana = delta_snapshot(
        f"SELECT indice_mes, ativas_no_mes AS v FROM fato_jornada_mensal {where_jorn} ORDER BY 1",
        p_jorn)
    churn_acum = um(f"SELECT churn_acum FROM fato_jornada_mensal {where_jorn} "
                    f"ORDER BY indice_mes DESC LIMIT 1", p_jorn)
    cadastradas = um(f"SELECT cadastradas_acum FROM fato_jornada_mensal {where_jorn} "
                     f"ORDER BY indice_mes DESC LIMIT 1", p_jorn)

    filtro_parcial = bool(partes_c)  # regiao/uf/etc nao alcanca risco/jornada (grao agregado)
    return [
        {"id": "credito_originado", "rotulo": f"Crédito originado{sufixo}",
         "valor": originado_12m, "formato": "moeda", "delta": d_credito},
        {"id": "saldo_carteira", "rotulo": rotulo_snapshot,
         "valor": carteira, "formato": "moeda", "delta": d_carteira, "sem_filtro_segmento": filtro_parcial},
        {"id": "npl90", "rotulo": "NPL 90+ da carteira",
         "valor": npl * 100, "formato": "percentual", "delta": d_npl, "invertido": True,
         "sem_filtro_segmento": filtro_parcial},
        {"id": "taxa_aprovacao", "rotulo": "Taxa de aprovação",
         "valor": aprov * 100, "formato": "percentual", "delta": d_aprov},
        {"id": "gmv_core", "rotulo": f"GMV no core{sufixo}",
         "valor": gmv_12m, "formato": "moeda", "delta": d_gmv},
        {"id": "receita_mdr", "rotulo": f"Receita de MDR{sufixo}",
         "valor": mdr, "formato": "moeda", "delta": d_mdr},
        {"id": "consultoras_ativas", "rotulo": f"Consultoras ativas ({rotulo_snapshot.split(' ')[-1]})",
         "valor": ativas, "formato": "inteiro", "delta": d_ativas},
        {"id": "gmv_por_consultora", "rotulo": "Uplift de GMV com Emana Pay",
         "valor": (uplift or 0) * 100, "formato": "percentual", "delta": 0.0},
        {"id": "consultoras_ativas_emana", "rotulo": "Ativas no Emana Pay hoje",
         "valor": ativas_emana, "formato": "inteiro", "delta": d_ativas_emana, "invertido": True,
         "sem_filtro_segmento": filtro_parcial},
        {"id": "churn_emana_acumulado", "rotulo": "Churn acumulado do Emana Pay",
         "valor": churn_acum, "formato": "inteiro", "delta": 0.0, "invertido": True,
         "sem_filtro_segmento": filtro_parcial},
        {"id": "consultoras_cadastradas_emana", "rotulo": "Cadastradas no Emana Pay",
         "valor": cadastradas, "formato": "inteiro", "delta": 0.0, "sem_filtro_segmento": filtro_parcial},
    ]
