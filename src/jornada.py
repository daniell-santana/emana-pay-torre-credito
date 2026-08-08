"""
Jornada da consultora no Emana Pay, cosseta de retencao, perfil de churn e forecast.

Cinco entregas:
  1. funil_jornada()      - convite -> cadastro -> ativa -> churn, com serie no tempo.
  2. cohort_retencao()    - curva de retencao classica por cosseta de cadastro.
  3. churn_perfil()       - quem sai, e o sinal antecedente (queda de GMV antes do churn).
  4. consultoras_em_risco() - lista acionavel para o agente de IA.
  5. holt_forecast() / forecast_serie() - projecao com banda de confianca, sem libs pesadas.
"""
from __future__ import annotations

import math
import statistics

import pandas as pd

from filtros import clausula_consultora, montar_where

# --------------------------------------------------------------- forecast (Holt linear)
def holt_forecast(serie: list[float], periodos: int = 6,
                  alpha: float = 0.5, beta: float = 0.35) -> dict:
    """
    Suavizacao exponencial dupla (Holt, tendencia linear). Sem dependencia externa:
    e uma escolha deliberada para manter o metodo auditavel em uma entrevista - da
    para explicar a formula inteira em duas linhas de quadro branco.

    A banda de confianca vem do erro de backtest (residuo do ajuste 1 passo a frente),
    crescendo com a raiz do horizonte - a mesma logica de um passeio aleatorio.
    """
    serie = [float(v) for v in serie if v is not None]
    n = len(serie)
    if n < 4:
        return {"fitted": serie, "forecast": [], "resid_std": 0.0}

    nivel = serie[0]
    tendencia = serie[1] - serie[0]
    ajustado = [nivel]
    for t in range(1, n):
        nivel_ant, tend_ant = nivel, tendencia
        nivel = alpha * serie[t] + (1 - alpha) * (nivel_ant + tend_ant)
        tendencia = beta * (nivel - nivel_ant) + (1 - beta) * tend_ant
        ajustado.append(nivel_ant + tend_ant)

    residuos = [serie[t] - ajustado[t] for t in range(2, n)]
    resid_std = statistics.pstdev(residuos) if len(residuos) > 1 else abs(serie[-1]) * 0.06

    previsao = []
    for h in range(1, periodos + 1):
        valor = nivel + h * tendencia
        banda = resid_std * math.sqrt(h)
        previsao.append({
            "h": h, "valor": round(valor, 4),
            "inferior_80": round(valor - 1.28 * banda, 4), "superior_80": round(valor + 1.28 * banda, 4),
            "inferior_95": round(valor - 1.96 * banda, 4), "superior_95": round(valor + 1.96 * banda, 4),
        })
    variacao_mensal = tendencia / nivel * 100 if nivel else 0
    return {"fitted": [round(v, 4) for v in ajustado], "forecast": previsao,
            "resid_std": round(resid_std, 4), "nivel_final": round(nivel, 4),
            "tendencia_mensal": round(tendencia, 4), "variacao_mensal_pct": round(variacao_mensal, 2)}


SERIES_SQL = {
    "gmv_core": (lambda w: f"""SELECT f.indice_mes, SUM(f.gmv_core) AS v FROM fato_negocio_mes f
                    {"JOIN dim_consultora c ON c.sk_consultora = f.sk_consultora" if w else ""}
                    {w} GROUP BY 1 ORDER BY 1""", "GMV no core", "moeda"),
    "credito_originado": (lambda w: f"""SELECT t.indice_mes, SUM(f.valor_originado) AS v
                    FROM fato_originacao f JOIN dim_tempo t ON t.sk_mes = f.sk_mes_originacao
                    {"JOIN dim_consultora c ON c.sk_consultora = f.sk_consultora" if w else ""}
                    {w or "WHERE 1=1"} AND f.aprovado GROUP BY 1 ORDER BY 1""", "Crédito originado", "moeda"),
    "consultoras_ativas_emana": (lambda w: f"""
                    WITH base AS (SELECT sk_consultora, indice_cadastro_emana, indice_churn_emana
                                  FROM dim_consultora c {w}),
                         meses AS (SELECT UNNEST(RANGE(0,24)) AS indice_mes)
                    SELECT indice_mes,
                        SUM(CASE WHEN indice_cadastro_emana >= 0 AND indice_cadastro_emana <= indice_mes
                            AND (indice_churn_emana < 0 OR indice_churn_emana > indice_mes)
                            THEN 1 ELSE 0 END) AS v
                    FROM meses CROSS JOIN base GROUP BY 1 ORDER BY 1""",
                    "Consultoras ativas no Emana Pay", "inteiro"),
    "npl90": (lambda w: f"""SELECT sk_mes_referencia AS sk,
                    SUM(saldo_atraso_90)/NULLIF(SUM(saldo_carteira),0)*100 AS v
                    FROM fato_performance_safra GROUP BY 1 ORDER BY 1""", "NPL 90+", "percentual"),
    "taxa_churn_mensal": (lambda w: f"""
                    WITH base AS (SELECT sk_consultora, indice_cadastro_emana, indice_churn_emana
                                  FROM dim_consultora c {w}),
                         meses AS (SELECT UNNEST(RANGE(0,24)) AS indice_mes)
                    SELECT indice_mes,
                        SUM(CASE WHEN indice_churn_emana = indice_mes THEN 1 ELSE 0 END) * 100.0 /
                        NULLIF(SUM(CASE WHEN indice_cadastro_emana >= 0 AND indice_cadastro_emana < indice_mes
                            AND (indice_churn_emana < 0 OR indice_churn_emana >= indice_mes)
                            THEN 1 ELSE 0 END), 0) AS v
                    FROM meses CROSS JOIN base GROUP BY 1 ORDER BY 1""",
                    "Taxa de churn mensal", "percentual"),
}


def forecast_serie(con, chave: str, periodos: int = 6, janela: int = 8,
                   filtros: dict | None = None) -> dict:
    """
    janela: quantos meses recentes alimentam a estimativa de tendencia do Holt.
    Sem essa janela, um evento pontual (como a janela de afrouxamento de credito
    em 2025-08..2025-11) distorce a projecao por varios meses. E pratica comum:
    a tendencia deve refletir o regime atual, nao um choque que ja passou.

    filtros: recorte por consultora (regiao/uf/cidade/nivel/canal/tier/volume).
    NPL 90+ vive em grao de safra sem chave de consultora - nao responde a filtro
    de segmento, so ao metodo em si (mesma limitacao documentada em analytics.kpis).
    """
    if chave not in SERIES_SQL:
        raise ValueError(f"Serie '{chave}' nao cadastrada. Opcoes: {list(SERIES_SQL)}")
    gerador_sql, rotulo, formato = SERIES_SQL[chave]
    filtros = filtros or {}
    partes_c, params_c = clausula_consultora(filtros, alias="c")
    where, params = montar_where((partes_c, params_c)) if chave != "npl90" else ("", [])
    sql = gerador_sql(where)
    df = con.execute(sql, params).fetchdf()
    valores = df["v"].tolist()
    def _valido(v):
        return v is not None and not (isinstance(v, float) and math.isnan(v))
    primeiro_valido = next((i for i, v in enumerate(valores) if _valido(v)), 0)
    valores_validos = [float(v) for v in valores[primeiro_valido:] if _valido(v)]
    entrada_holt = valores_validos[-janela:] if len(valores_validos) > janela else valores_validos
    resultado = holt_forecast(entrada_holt, periodos)

    ultimo_indice = int(df["indice_mes" if "indice_mes" in df.columns else "sk"].iloc[-1]) \
        if "indice_mes" in df.columns else primeiro_valido + len(valores_validos) - 1
    historico = [{"indice_mes": primeiro_valido + i, "valor": round(v, 4)}
                for i, v in enumerate(valores_validos)]
    previsao = [{"indice_mes": ultimo_indice + p["h"], **{k: v for k, v in p.items() if k != "h"}}
               for p in resultado["forecast"]]

    tend = resultado.get("variacao_mensal_pct", 0)
    if chave in ("npl90", "taxa_churn_mensal"):
        direcao = "piorando" if tend > 0.3 else "melhorando" if tend < -0.3 else "estavel"
    else:
        direcao = "crescendo" if tend > 0.3 else "caindo" if tend < -0.3 else "estavel"
    prognostico = (f"Mantida a tendencia dos ultimos meses, {rotulo.lower()} esta {direcao} a um "
                   f"ritmo de {abs(tend):.1f}% ao mes. Projecao para {periodos} meses a frente: "
                   f"{previsao[-1]['valor']:,.1f} (banda de 80% entre "
                   f"{previsao[-1]['inferior_80']:,.1f} e {previsao[-1]['superior_80']:,.1f})."
                   ).replace(",", ".")

    return {"chave": chave, "rotulo": rotulo, "formato": formato,
            "historico": historico, "previsao": previsao, "prognostico": prognostico,
            "tendencia_mensal_pct": tend, "metodo": "Holt (suavizacao exponencial dupla)",
            "filtravel": chave != "npl90"}


# ------------------------------------------------------------------ funil da jornada
def _ano_mes(indice: int) -> str:
    total = 6 + indice  # indice 0 = 2024-07 (mes 7 -> indice de mes 6, 0-based)
    ano, mes = 2024 + total // 12, total % 12 + 1
    return f"{ano}-{mes:02d}"


def funil_jornada(con, filtros: dict | None = None) -> dict:
    filtros = filtros or {}
    partes_c, params_c = clausula_consultora(filtros, alias="c")
    where, params = montar_where((partes_c, params_c))

    ultimo = con.execute(f"""
        SELECT
            COUNT(*) FILTER (WHERE faixa_risco IN ('A','B','C','D')) AS elegiveis,
            COUNT(*) FILTER (WHERE indice_convite_emana >= 0) AS convidadas_acum,
            COUNT(*) FILTER (WHERE indice_cadastro_emana >= 0) AS cadastradas_acum,
            COUNT(*) FILTER (WHERE status_jornada = 'Ativa') AS ativas_no_mes,
            COUNT(*) FILTER (WHERE indice_churn_emana >= 0) AS churn_acum
        FROM dim_consultora c {where}
    """, params).fetchdf().iloc[0]

    etapas = [
        ("Elegíveis", int(ultimo["elegiveis"]), "Faixa de risco A-D, podem receber convite"),
        ("Convidadas", int(ultimo["convidadas_acum"]), "Receberam convite para abrir conta"),
        ("Cadastradas", int(ultimo["cadastradas_acum"]), "Abriram a conta Emana Pay"),
        ("Ativas hoje", int(ultimo["ativas_no_mes"]), "Transacionaram no Emana Pay este mês"),
    ]
    out, anterior = [], None
    for nome, valor, desc in etapas:
        out.append({"etapa": nome, "valor": valor, "descricao": desc,
                    "conversao": round(valor / anterior * 100, 1) if anterior else 100.0})
        anterior = valor

    serie_df = con.execute(f"""
        WITH base AS (
            SELECT indice_convite_emana, indice_cadastro_emana, indice_churn_emana
            FROM dim_consultora c {where}
        ), meses AS (SELECT UNNEST(RANGE(0, 24)) AS m)
        SELECT m AS indice_mes,
            SUM(CASE WHEN indice_convite_emana  >= 0 AND indice_convite_emana  <= m THEN 1 ELSE 0 END) AS convidadas_acum,
            SUM(CASE WHEN indice_cadastro_emana >= 0 AND indice_cadastro_emana <= m THEN 1 ELSE 0 END) AS cadastradas_acum,
            SUM(CASE WHEN indice_cadastro_emana >= 0 AND indice_cadastro_emana <= m
                     AND (indice_churn_emana < 0 OR indice_churn_emana > m) THEN 1 ELSE 0 END) AS ativas_no_mes,
            SUM(CASE WHEN indice_churn_emana >= 0 AND indice_churn_emana <= m THEN 1 ELSE 0 END) AS churn_acum
        FROM meses CROSS JOIN base
        GROUP BY 1 ORDER BY 1
    """, params).fetchdf()
    serie_df["ano_mes"] = serie_df["indice_mes"].map(_ano_mes)
    serie_tempo = serie_df[["indice_mes", "ano_mes", "convidadas_acum", "cadastradas_acum",
                            "ativas_no_mes", "churn_acum"]].to_dict(orient="records")

    return {"etapas": out, "serie": serie_tempo,
            "churn_acumulado": int(ultimo["churn_acum"]),
            "taxa_churn_sobre_cadastradas": round(
                ultimo["churn_acum"] / ultimo["cadastradas_acum"] * 100, 1)
                if ultimo["cadastradas_acum"] else 0.0}


# --------------------------------------------------------------------- cohort/retencao
def cohort_retencao(con, tamanho_minimo: int = 40) -> dict:
    df = con.execute("""
        SELECT cohort, tamanho_cohort, mob, ativas
        FROM vw_cohort WHERE tamanho_cohort >= ? ORDER BY cohort, mob
    """, [tamanho_minimo]).fetchdf()
    df["pct"] = (df["ativas"] / df["tamanho_cohort"] * 100).round(1)

    meses = con.execute("SELECT indice_mes, ano_mes FROM dim_tempo ORDER BY 1").fetchdf()
    rotulo = dict(zip(meses["indice_mes"], meses["ano_mes"]))

    grade = [{"cohort": int(r.cohort), "cohort_label": rotulo.get(int(r.cohort), "?"),
             "tamanho": int(r.tamanho_cohort), "mob": int(r.mob), "pct": float(r.pct)}
            for r in df.itertuples()]

    media_mob = (df.groupby("mob").apply(
        lambda g: (g["ativas"].sum() / g["tamanho_cohort"].sum() * 100))
        .round(1).reset_index(name="pct_medio"))
    curva_media = media_mob.to_dict(orient="records")

    m6 = curva_media[curva_media["mob"] == 6]["pct_medio"] if False else None
    pct_mob6 = next((r["pct_medio"] for r in curva_media if r["mob"] == 6), None)
    pct_mob3 = next((r["pct_medio"] for r in curva_media if r["mob"] == 3), None)

    return {"grade": grade, "curva_media": curva_media,
            "cohorts_incluidos": sorted(df["cohort"].unique().astype(int).tolist()),
            "retencao_mob3": pct_mob3, "retencao_mob6": pct_mob6}


# ----------------------------------------------------------------------- perfil de churn
def churn_perfil(con, filtros: dict | None = None) -> dict:
    filtros = filtros or {}
    partes_c, params_c = clausula_consultora(filtros, alias="dim_consultora")
    extra = (" AND " + " AND ".join(partes_c)) if partes_c else ""

    seg_sql = """
    SELECT '{dominio}' AS dominio, {coluna} AS segmento,
           COUNT(*) FILTER (WHERE indice_cadastro_emana >= 0) AS cadastradas,
           COUNT(*) FILTER (WHERE indice_churn_emana >= 0) AS churned
    FROM dim_consultora
    WHERE indice_cadastro_emana >= 0 """ + extra + """
    GROUP BY 2
    """
    partes = []
    for dominio, coluna in [("Canal de aquisição", "canal_aquisicao"),
                            ("Faixa de risco", "faixa_risco"),
                            ("Nível no plano", "nivel_plano")]:
        df = con.execute(seg_sql.format(dominio=dominio, coluna=coluna), params_c).fetchdf()
        df["taxa_churn"] = (df["churned"] / df["cadastradas"] * 100).round(1)
        partes.append(df)
    segmentos = pd.concat(partes, ignore_index=True).to_dict(orient="records")

    # sinal antecedente: GMV nos ultimos meses antes do churn vs. o inicio da jornada
    cons = con.execute(f"""
        SELECT sk_consultora, indice_cadastro_emana AS cadastro, indice_churn_emana AS churn
        FROM dim_consultora WHERE indice_cadastro_emana >= 0 {extra}
    """, params_c).fetchdf()
    neg = con.execute("""
        SELECT sk_consultora, indice_mes, gmv_core FROM fato_negocio_mes
    """).fetchdf()
    m = neg.merge(cons, on="sk_consultora", how="inner")

    def indice_para(grupo, churned: bool):
        g = grupo.iloc[0]
        base = grupo[(grupo["indice_mes"] >= g["cadastro"]) & (grupo["indice_mes"] <= g["cadastro"] + 1)]
        if churned and g["churn"] >= 0:
            recente = grupo[(grupo["indice_mes"] >= g["churn"] - 3) & (grupo["indice_mes"] < g["churn"])]
        else:
            recente = grupo[grupo["indice_mes"] >= grupo["indice_mes"].max() - 2]
        if base.empty or recente.empty or base["gmv_core"].mean() == 0:
            return None
        return recente["gmv_core"].mean() / base["gmv_core"].mean() * 100

    churned_ids = cons[(cons["churn"] >= 0) & (cons["churn"] - cons["cadastro"] >= 5)]["sk_consultora"]
    ativos_ids = cons[(cons["churn"] < 0) & (cons["cadastro"] <= 18)]["sk_consultora"]

    idx_churn = [indice_para(g, True) for _, g in m[m["sk_consultora"].isin(
        churned_ids.sample(min(1500, len(churned_ids)), random_state=7))].groupby("sk_consultora")]
    idx_ativo = [indice_para(g, False) for _, g in m[m["sk_consultora"].isin(
        ativos_ids.sample(min(1500, len(ativos_ids)), random_state=7))].groupby("sk_consultora")]
    idx_churn = [v for v in idx_churn if v is not None]
    idx_ativo = [v for v in idx_ativo if v is not None]

    return {
        "segmentos": segmentos,
        "sinal_antecedente": {
            "indice_gmv_pre_churn": round(statistics.mean(idx_churn), 1) if idx_churn else None,
            "indice_gmv_ativas": round(statistics.mean(idx_ativo), 1) if idx_ativo else None,
            "amostra_churn": len(idx_churn), "amostra_ativas": len(idx_ativo),
            "definicao": ("Índice 100 = GMV média dos 2 primeiros meses após o cadastro. "
                          "Compara com a GMV média dos 3 meses antes do churn (ou dos últimos "
                          "3 meses disponíveis, para quem segue ativa)."),
        },
    }


# --------------------------------------------------------------------- lista acionavel
def consultoras_em_risco(con, limite: int = 60) -> list[dict]:
    df = con.execute("""
        SELECT cod_consultora, uf, regiao, nivel_plano, canal_aquisicao, faixa_risco,
               score_credito, mes_cadastro_emana, mes_churn_emana, publico_prioritario
        FROM dim_consultora
        WHERE status_jornada = 'Em risco'
        ORDER BY mes_churn_emana DESC
        LIMIT ?
    """, [limite]).fetchdf()
    return df.to_dict(orient="records")


def sinais_jornada(con) -> list[dict]:
    saida = []
    fj = funil_jornada(con)
    conv = fj["etapas"][2]["conversao"]  # cadastro / convite
    if conv < 55:
        saida.append({
            "nivel": "atencao",
            "titulo": "Conversão de convite para cadastro abaixo do esperado",
            "detalhe": f"Só {conv}% das consultoras convidadas chegam a abrir a conta Emana Pay.",
            "acao": "Testar simplificar o onboarding ou reforçar o convite com a equipe de campo.",
            "metrica": "consultoras_ativas_emana",
        })

    perfil = churn_perfil(con)
    pior = max(perfil["segmentos"], key=lambda s: s["taxa_churn"])
    saida.append({
        "nivel": "critico" if pior["taxa_churn"] > 55 else "atencao",
        "titulo": f"Maior taxa de churn: {pior['segmento']} ({pior['dominio']})",
        "detalhe": f"{pior['taxa_churn']}% das consultoras cadastradas nesse segmento já deram churn.",
        "acao": "Priorizar esse segmento na régua de retenção e no agente de diagnóstico.",
        "metrica": "taxa_churn_mensal",
    })

    sinal = perfil["sinal_antecedente"]
    if sinal["indice_gmv_pre_churn"] is not None:
        saida.append({
            "nivel": "oportunidade",
            "titulo": "GMV cai antes do churn — dá para agir antes",
            "detalhe": (f"Quem dá churn já mostra GMV em {sinal['indice_gmv_pre_churn']}% do nível "
                        f"inicial nos 3 meses anteriores, contra {sinal['indice_gmv_ativas']}% de "
                        f"quem segue ativa. A queda de GMV antecede a saída do Emana Pay."),
            "acao": "Acionar a régua de retenção quando o GMV cair 2 meses seguidos, antes do churn.",
            "metrica": "gmv_core",
        })

    em_risco = consultoras_em_risco(con, limite=10_000)
    if em_risco:
        saida.append({
            "nivel": "critico",
            "titulo": f"{len(em_risco)} consultoras em janela de recuperação",
            "detalhe": "Deram churn nos últimos 3 meses — ainda é viável reativar com contato direto.",
            "acao": "Enviar para a fila do agente de diagnóstico e priorizar por segmento de maior valor.",
            "metrica": "consultoras_ativas_emana",
        })
    return saida
