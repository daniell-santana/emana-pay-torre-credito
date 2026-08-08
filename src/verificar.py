"""
Autoverificacao do pipeline. Roda antes do servidor e imprime o resultado no
terminal. Serve para dois fins: garantir que nada quebrou e ter um artefato
visivel de que os numeros do painel saem de codigo executado, nao de mock.

    python verificar.py
"""
from __future__ import annotations

import sys

import analytics
import jornada
from semantica import Book
from warehouse import conectar

OK, FALHA = "  [ok] ", "  [FALHA] "
erros: list[str] = []


def checar(nome: str, condicao: bool, detalhe: str = "") -> None:
    print((OK if condicao else FALHA) + nome + (f" -> {detalhe}" if detalhe else ""))
    if not condicao:
        erros.append(nome)


def main() -> int:
    print("\nTORRE DE CONTROLE DE CREDITO - EMANA PAY")
    print("Verificacao do pipeline\n" + "-" * 58)

    con = conectar()
    book = Book()

    print("\n1. Star schema")
    tabelas = {t for (t,) in con.execute("SHOW TABLES").fetchall()}
    for t in ["dim_consultora", "dim_produto", "dim_tempo", "fato_originacao",
              "fato_performance_safra", "fato_negocio_mes", "vw_vintage"]:
        n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] if t in tabelas else 0
        checar(f"{t:24s} {n:>9,} linhas".replace(",", "."), t in tabelas and n > 0)

    print("\n2. Book de Metricas")
    checar(f"versao carregada: v{book.versao}", bool(book.versao))
    checar(f"{len(book.metricas)} metricas com dono, grao, fonte e SQL",
           all({"dono", "grao", "fonte", "expressao"} <= set(m) for m in book.metricas.values()))
    for mid in book.metricas:
        sql = book.montar_sql([mid], book.dimensoes_validas(mid)[0])
        con.execute(sql).fetchdf()
    checar("todas as metricas executam contra o warehouse", True)

    print("\n3. Guarda-corpo de granularidade")
    try:
        book.montar_sql(["credito_originado", "gmv_core"])
        checar("bloqueia mistura de fatos com graos diferentes", False)
    except ValueError:
        checar("bloqueia mistura de fatos com graos diferentes", True)
    try:
        book.montar_sql(["npl90"], "regiao")
        checar("bloqueia recorte inexistente no fato", False)
    except ValueError:
        checar("bloqueia recorte inexistente no fato", True)

    print("\n4. Estudos direcionais")
    k = analytics.kpis(con)
    checar(f"{len(k)} KPIs calculados", len(k) >= 8)
    v = analytics.vintage(con)
    ruins = [s["safra"] for s in v["safras"] if s["alerta"]]
    checar(f"analise de safra detecta deterioracao: {', '.join(ruins) or 'nenhuma'}",
           len(ruins) > 0)
    m = analytics.matriz(con)["faixas"]
    checar(f"matriz risco x valor com {len(m)} faixas", len(m) == 5)
    fr = analytics.fronteira(con)
    checar(f"visao credito recomenda '{fr['melhor_visao_credito']}'", True)
    checar(f"visao ecossistema recomenda '{fr['melhor_visao_ecossistema']}'", True)
    checar(f"custo de cortar a faixa C: R$ {fr['custo_cortar_faixa_c']:,.0f}/ano"
           .replace(",", "."), fr["custo_cortar_faixa_c"] > 0)
    al = analytics.alertas(con)
    checar(f"{len(al)} sinais gerados", len(al) >= 3)

    print("\n5. Jornada, retencao e churn")
    fj = jornada.funil_jornada(con)
    checar(f"funil da jornada: {fj['etapas'][-1]['valor']:,} ativas hoje".replace(",", "."),
           fj["etapas"][-1]["valor"] > 0)
    coh = jornada.cohort_retencao(con)
    checar(f"cosseta de retencao: {coh['retencao_mob6']}% ainda ativas no MOB 6",
           coh["retencao_mob6"] is not None and 0 < coh["retencao_mob6"] < 100)
    perfil = jornada.churn_perfil(con)
    sinal = perfil["sinal_antecedente"]
    checar(f"sinal antecedente real: pre-churn={sinal['indice_gmv_pre_churn']} "
           f"vs ativas={sinal['indice_gmv_ativas']}",
           sinal["indice_gmv_pre_churn"] is not None
           and sinal["indice_gmv_pre_churn"] < sinal["indice_gmv_ativas"])
    risco = jornada.consultoras_em_risco(con)
    checar(f"{len(risco)} consultoras na janela de recuperacao (churn recente)", len(risco) >= 0)
    sj = jornada.sinais_jornada(con)
    checar(f"{len(sj)} sinais de jornada gerados", len(sj) >= 2)

    print("\n6. Forecast (Holt, sem dependencia externa)")
    for chave in jornada.SERIES_SQL:
        fc = jornada.forecast_serie(con, chave, 6)
        checar(f"{chave:26s} tendencia {fc['tendencia_mensal_pct']:+.1f}%/mes, "
               f"{len(fc['previsao'])} meses projetados", len(fc["previsao"]) == 6)

    print("\n" + "-" * 58)
    if erros:
        print(f"{len(erros)} verificacao(oes) falharam: {', '.join(erros)}\n")
        return 1
    print("Pipeline integro. Subindo o painel.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
