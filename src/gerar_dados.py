"""
Gera a base sintetica do Emana Pay (dados ficticios, calibrados por ordem de grandeza
com informacoes publicas: ~1,09 mi de contas, R$ 265 mi originados em 1S24, uplift de
~20% no ticket de quem usa a plataforma).

Amostra: 28.000 consultoras, safras mensais de 2024-07 a 2026-06.

Dinamicas plantadas de proposito (sao o que a analise precisa revelar):
  1) Afrouxamento de politica nas safras 2025-08..2025-11 -> NPL90 dessas safras sobe.
  2) Canal Digital origina mais e com risco pior que Loja/Franquia.
  3) Faixa de risco C concentra alto GMV no core -> cortar credito nela destroi receita.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RNG = np.random.default_rng(42)

SAFRAS = pd.period_range("2024-07", "2026-06", freq="M")
HOJE = pd.Period("2026-06", freq="M")

UF_REGIAO = {
    "SP": "Sudeste", "RJ": "Sudeste", "MG": "Sudeste", "ES": "Sudeste",
    "RS": "Sul", "PR": "Sul", "SC": "Sul",
    "BA": "Nordeste", "PE": "Nordeste", "CE": "Nordeste", "MA": "Nordeste", "PB": "Nordeste",
    "GO": "Centro-Oeste", "MT": "Centro-Oeste", "DF": "Centro-Oeste",
    "PA": "Norte", "AM": "Norte",
}
UFS = list(UF_REGIAO)
PESO_UF = np.array([.22,.09,.11,.03,.06,.07,.05,.07,.05,.05,.03,.02,.04,.02,.03,.04,.02])
PESO_UF = PESO_UF / PESO_UF.sum()

# cidades por UF (as mais relevantes na malha de vendas), com peso decrescente
CIDADES_UF = {
    "SP": [("São Paulo", .40), ("Campinas", .13), ("Guarulhos", .10), ("Santo André", .09),
           ("Ribeirão Preto", .08), ("Sorocaba", .08), ("São José dos Campos", .07), ("Osasco", .05)],
    "RJ": [("Rio de Janeiro", .45), ("Niterói", .14), ("Duque de Caxias", .13),
           ("Nova Iguaçu", .11), ("Petrópolis", .09), ("Campos dos Goytacazes", .08)],
    "MG": [("Belo Horizonte", .38), ("Uberlândia", .15), ("Contagem", .12),
           ("Juiz de Fora", .12), ("Betim", .11), ("Montes Claros", .12)],
    "ES": [("Vitória", .34), ("Vila Velha", .28), ("Serra", .22), ("Cariacica", .16)],
    "RS": [("Porto Alegre", .36), ("Caxias do Sul", .18), ("Pelotas", .15),
           ("Canoas", .16), ("Santa Maria", .15)],
    "PR": [("Curitiba", .40), ("Londrina", .18), ("Maringá", .15),
           ("Ponta Grossa", .13), ("Cascavel", .14)],
    "SC": [("Florianópolis", .30), ("Joinville", .26), ("Blumenau", .22), ("Chapecó", .22)],
    "BA": [("Salvador", .42), ("Feira de Santana", .17), ("Vitória da Conquista", .14),
           ("Ilhéus", .13), ("Juazeiro", .14)],
    "PE": [("Recife", .40), ("Jaboatão dos Guararapes", .19), ("Caruaru", .17),
           ("Petrolina", .12), ("Olinda", .12)],
    "CE": [("Fortaleza", .45), ("Juazeiro do Norte", .16), ("Sobral", .15),
           ("Caucaia", .12), ("Maracanaú", .12)],
    "MA": [("São Luís", .44), ("Imperatriz", .20), ("Caxias", .18), ("Timon", .18)],
    "PB": [("João Pessoa", .40), ("Campina Grande", .27), ("Santa Rita", .16), ("Patos", .17)],
    "GO": [("Goiânia", .44), ("Aparecida de Goiânia", .20), ("Anápolis", .19), ("Rio Verde", .17)],
    "MT": [("Cuiabá", .40), ("Várzea Grande", .22), ("Rondonópolis", .20), ("Sinop", .18)],
    "DF": [("Brasília", 1.0)],
    "PA": [("Belém", .42), ("Ananindeua", .19), ("Santarém", .20), ("Marabá", .19)],
    "AM": [("Manaus", .62), ("Parintins", .19), ("Itacoatiara", .19)],
}

NIVEIS = ["Semente", "Bronze", "Prata", "Ouro", "Diamante"]
PESO_NIVEL = [.34, .28, .20, .12, .06]
MARCAS = ["Natura", "Avon", "Natura + Avon"]
CANAIS = ["Digital", "Loja própria", "Franquia", "Indicação"]
PESO_CANAL = [.52, .18, .20, .10]

PRODUTOS = pd.DataFrame([
    # cod, nome, familia, prazo_medio, taxa_mes, ead_medio
    ("PRD01", "Cartão Emana (compra de pedido)", "Cartao",       3, 0.000, 1.00),
    ("PRD02", "Antecipação de recebíveis",       "Antecipação",  1, 0.0219, 1.00),
    ("PRD03", "Crédito para pedido (limite)",    "Limite",       4, 0.0289, 1.00),
    ("PRD04", "Empréstimo pessoal consultora",   "Empréstimo",  10, 0.0435, 1.00),
], columns=["cod_produto", "nome_produto", "familia_produto", "prazo_medio_meses",
            "taxa_mes", "fator_ead"])
PESO_PRODUTO = [.44, .21, .25, .10]

# Faixa de risco -> PD base 12m (probabilidade de rolar para NPL90)
FAIXAS = ["A", "B", "C", "D", "E"]
PD_BASE = {"A": 0.018, "B": 0.038, "C": 0.072, "D": 0.135, "E": 0.238}
SCORE_MEDIO = {"A": 880, "B": 760, "C": 640, "D": 530, "E": 420}
PESO_FAIXA = [.16, .27, .31, .18, .08]

LGD = 0.68  # perda dado o default
MDR = 0.0399  # taxa de adquirencia informada publicamente (3,99%)
MARGEM_CORE = 0.31  # margem de contribuicao Natura/Avon sobre GMV do pedido


def _mult_politica(safra: pd.Period) -> float:
    """Afrouxamento de politica de credito entre 2025-08 e 2025-11."""
    janela = pd.period_range("2025-08", "2025-11", freq="M")
    return 1.55 if safra in janela else 1.0


def _mult_canal(canal: str) -> float:
    return {"Digital": 1.22, "Loja própria": 0.84, "Franquia": 0.91, "Indicação": 1.05}[canal]


N_MESES = len(SAFRAS)  # 24


def _simular_jornada(dim_consultora: pd.DataFrame) -> pd.DataFrame:
    """
    Simula a jornada de adocao do Emana Pay para cada consultora:

        elegivel (faixa A-D) -> convidada -> cadastrada (ativacao) -> ... -> churn

    Modelo de sobrevivencia com risco constante (geometrico): uma vez cadastrada,
    a consultora "sai" (para de transacionar no Emana Pay) apos um numero de meses
    sorteado por uma distribuicao geometrica cujo parametro (risco mensal) depende
    do segmento. E o mesmo modelo por tras de uma curva de retencao classica.

    Retorna as 3 colunas de indice de mes (0 a 23, -1 = nao ocorreu):
        indice_convite, indice_cadastro, indice_churn
    """
    n = len(dim_consultora)
    faixa = dim_consultora["faixa_risco"].values
    canal = dim_consultora["canal_aquisicao"].values
    nivel = dim_consultora["nivel_plano"].values
    elegivel = np.isin(faixa, ["A", "B", "C", "D"])

    # ---- convite: todo elegivel e convidado em algum mes; nao elegivel, nunca
    indice_convite = np.full(n, -1)
    n_eleg = int(elegivel.sum())
    # curva de convite acelerada nos primeiros 12 meses (rollout do produto)
    frac = (RNG.random(n_eleg)) ** 1.6
    indice_convite[elegivel] = np.clip((frac * (N_MESES - 3)).astype(int), 0, N_MESES - 4)

    # ---- propensao a cadastrar: nivel mais alto e canal Digital cadastram mais cedo
    nivel_score = pd.Series(nivel).map(
        {"Semente": 0, "Bronze": 1, "Prata": 2, "Ouro": 3, "Diamante": 4}).values
    propensao = (nivel_score * 0.85 + (canal == "Digital") * 1.35 + RNG.normal(0, 1.3, n))

    adota = np.zeros(n, dtype=bool)
    adota[elegivel] = RNG.random(n_eleg) < 0.68  # dos elegiveis, 68% cadastram (~63% da base total)

    indice_cadastro = np.full(n, -1)
    idx_adotam = np.where(adota)[0]
    ordem = idx_adotam[np.argsort(-propensao[idx_adotam])]  # maior propensao cadastra primeiro
    total = len(ordem)
    rank = np.arange(1, total + 1)
    # curva de adocao com aceleracao (S-curve simplificada)
    lag_pos_convite = np.clip((rank / max(total, 1)) ** 0.7 * 10, 1, 14).astype(int)
    cadastro_calc = indice_convite[ordem] + lag_pos_convite
    indice_cadastro[ordem] = np.clip(cadastro_calc, 0, N_MESES - 1)
    # nunca cadastra depois do fim da base -> alguns "convidados" ficam sem converter
    indice_cadastro[ordem] = np.where(indice_cadastro[ordem] >= N_MESES - 1, -1, indice_cadastro[ordem])
    adota = indice_cadastro >= 0

    # ---- risco de churn mensal por segmento (constante -> geometrica)
    hazard = np.full(n, 0.050)
    hazard += np.where(canal == "Digital", 0.020, 0.0)
    hazard += np.where(np.isin(faixa, ["D", "E"]), 0.018, 0.0)
    hazard += np.where(np.isin(nivel, ["Semente", "Bronze"]), 0.020, -0.010)
    hazard += RNG.normal(0, 0.010, n)
    hazard = np.clip(hazard, 0.018, 0.20)

    indice_churn = np.full(n, -1)
    ativos = np.where(adota)[0]
    tempo_ate_churn = RNG.geometric(hazard[ativos])
    churn_calc = indice_cadastro[ativos] + tempo_ate_churn
    indice_churn[ativos] = np.where(churn_calc <= N_MESES - 1, churn_calc, -1)

    return pd.DataFrame({
        "indice_convite_emana": indice_convite,
        "indice_cadastro_emana": indice_cadastro,
        "indice_churn_emana": indice_churn,
        "risco_churn_mensal": hazard.round(4),
    })


def _sortear_cidades(ufs: np.ndarray) -> np.ndarray:
    cidades = np.empty(len(ufs), dtype=object)
    for uf in np.unique(ufs):
        idx = np.where(ufs == uf)[0]
        opcoes, pesos = zip(*CIDADES_UF[uf])
        pesos = np.array(pesos) / sum(pesos)
        cidades[idx] = RNG.choice(opcoes, len(idx), p=pesos)
    return cidades


def gerar(n_consultoras: int = 28_000) -> dict[str, pd.DataFrame]:
    # ---------------------------------------------------------------- dim_consultora
    ufs = RNG.choice(UFS, n_consultoras, p=PESO_UF)
    cidades = _sortear_cidades(ufs)
    niveis = RNG.choice(NIVEIS, n_consultoras, p=PESO_NIVEL)
    canais = RNG.choice(CANAIS, n_consultoras, p=PESO_CANAL)
    faixas = RNG.choice(FAIXAS, n_consultoras, p=PESO_FAIXA)

    # nivel melhor -> tende a faixa de risco melhor
    bump = np.array([NIVEIS.index(n) for n in niveis])
    troca = RNG.random(n_consultoras) < (bump * 0.10)
    idx = np.array([FAIXAS.index(f) for f in faixas])
    idx = np.clip(np.where(troca, idx - 1, idx), 0, 4)
    faixas = np.array(FAIXAS)[idx]

    meses_casa = RNG.integers(1, 84, n_consultoras)
    dim_consultora = pd.DataFrame({
        "sk_consultora": np.arange(1, n_consultoras + 1),
        "cod_consultora": [f"CN{100000+i}" for i in range(n_consultoras)],
        "uf": ufs,
        "cidade": cidades,
        "regiao": [UF_REGIAO[u] for u in ufs],
        "nivel_plano": niveis,
        "marca_principal": RNG.choice(MARCAS, n_consultoras, p=[.46, .31, .23]),
        "canal_aquisicao": canais,
        "faixa_risco": faixas,
        "score_credito": np.clip(
            [RNG.normal(SCORE_MEDIO[f], 45) for f in faixas], 300, 1000).round().astype(int),
        "meses_de_casa": meses_casa,
        "publico_prioritario": RNG.choice(["Sim", "Não"], n_consultoras, p=[.57, .43]),
    })

    jornada = _simular_jornada(dim_consultora)
    dim_consultora = pd.concat([dim_consultora, jornada], axis=1)
    dim_consultora["usa_emana_pay"] = dim_consultora["indice_cadastro_emana"] >= 0

    def _rotulo(i):
        return str(SAFRAS[i]) if i >= 0 else None
    dim_consultora["mes_convite_emana"] = dim_consultora["indice_convite_emana"].map(_rotulo)
    dim_consultora["mes_cadastro_emana"] = dim_consultora["indice_cadastro_emana"].map(_rotulo)
    dim_consultora["mes_churn_emana"] = dim_consultora["indice_churn_emana"].map(_rotulo)

    def _status(row):
        if row["indice_cadastro_emana"] < 0:
            return "Convidada" if row["indice_convite_emana"] >= 0 else "Não elegível"
        if row["indice_churn_emana"] < 0:
            return "Ativa"
        return "Churn" if row["indice_churn_emana"] <= N_MESES - 4 else "Em risco"
    dim_consultora["status_jornada"] = dim_consultora.apply(_status, axis=1)

    # ---------------------------------------------------------------- dim_tempo
    meses = pd.period_range("2024-07", "2026-06", freq="M")
    dim_tempo = pd.DataFrame({
        "sk_mes": [int(m.strftime("%Y%m")) for m in meses],
        "indice_mes": np.arange(len(meses)),
        "ano_mes": [str(m) for m in meses],
        "ano": [m.year for m in meses],
        "trimestre": [f"{m.year}-T{((m.month-1)//3)+1}" for m in meses],
        "mes_num": [m.month for m in meses],
    })

    # ---------------------------------------------------------------- fato_originacao
    linhas = []
    contrato_id = 0
    for safra in SAFRAS:
        # base cresce ~2,4% a.m., com sobra nas safras afrouxadas
        t = list(SAFRAS).index(safra)
        n_contratos = int(1500 * (1.024 ** t) * (1.28 if _mult_politica(safra) > 1 else 1.0))
        sel = RNG.choice(dim_consultora.index, size=min(n_contratos, n_consultoras), replace=False)
        sub = dim_consultora.loc[sel]

        prod = RNG.choice(PRODUTOS["cod_produto"], len(sub), p=PESO_PRODUTO)
        base_valor = {"A": 1650, "B": 1180, "C": 890, "D": 620, "E": 430}
        valor = np.array([RNG.gamma(3.1, base_valor[f] / 3.1) for f in sub["faixa_risco"]])
        valor *= np.where(sub["nivel_plano"].isin(["Ouro", "Diamante"]), 1.45, 1.0)
        valor *= _mult_politica(safra)  # limite maior na janela de afrouxamento

        linhas.append(pd.DataFrame({
            "sk_contrato": np.arange(contrato_id, contrato_id + len(sub)),
            "sk_consultora": sub["sk_consultora"].values,
            "cod_produto": prod,
            "safra": str(safra),
            "sk_mes_originacao": int(safra.strftime("%Y%m")),
            "valor_originado": valor.round(2),
            "faixa_risco_originacao": sub["faixa_risco"].values,
            "canal_originacao": sub["canal_aquisicao"].values,
            "aprovado": True,
        }))
        contrato_id += len(sub)

    fato_originacao = pd.concat(linhas, ignore_index=True)
    fato_originacao = fato_originacao.merge(
        PRODUTOS[["cod_produto", "prazo_medio_meses", "taxa_mes"]], on="cod_produto", how="left")

    # propostas negadas (para taxa de aprovacao ~89%)
    n_neg = int(len(fato_originacao) * 0.124)
    negadas = pd.DataFrame({
        "sk_contrato": np.arange(900_000, 900_000 + n_neg),
        "sk_consultora": RNG.choice(dim_consultora["sk_consultora"], n_neg),
        "cod_produto": RNG.choice(PRODUTOS["cod_produto"], n_neg, p=PESO_PRODUTO),
        "safra": RNG.choice([str(s) for s in SAFRAS], n_neg),
        "valor_originado": 0.0,
        "faixa_risco_originacao": RNG.choice(FAIXAS, n_neg, p=[.02, .06, .17, .35, .40]),
        "canal_originacao": RNG.choice(CANAIS, n_neg, p=PESO_CANAL),
        "aprovado": False,
        "prazo_medio_meses": 0,
        "taxa_mes": 0.0,
    })
    negadas["sk_mes_originacao"] = negadas["safra"].str.replace("-", "").astype(int)
    fato_originacao = pd.concat([fato_originacao, negadas], ignore_index=True)

    # ---------------------------------------------------- fato_performance (safra x MOB)
    ativos = fato_originacao[fato_originacao["aprovado"]].copy()
    perf = []
    for _, r in ativos.groupby(["safra", "faixa_risco_originacao", "canal_originacao",
                                "cod_produto"], as_index=False).agg(
            contratos=("sk_contrato", "count"),
            valor=("valor_originado", "sum")).iterrows():
        safra = pd.Period(r["safra"], freq="M")
        mob_max = min(12, (HOJE - safra).n)
        if mob_max < 1:
            continue
        pd_final = (PD_BASE[r["faixa_risco_originacao"]]
                    * _mult_politica(safra)
                    * _mult_canal(r["canal_originacao"])
                    * RNG.normal(1.0, 0.06))
        pd_final = float(np.clip(pd_final, 0.002, 0.62))
        for mob in range(1, mob_max + 1):
            # curva de maturacao: NPL90 satura por volta do MOB 9-10
            curva90 = 1 - np.exp(-0.42 * max(mob - 2, 0))
            curva30 = 1 - np.exp(-0.65 * mob)
            saldo = r["valor"] * max(0.08, 1 - mob / (r["prazo_medio_meses"] if r["prazo_medio_meses"] else 4) * 0.9) \
                if False else r["valor"] * float(np.exp(-0.11 * mob))
            perf.append({
                "safra": r["safra"],
                "mob": mob,
                "sk_mes_referencia": int((safra + mob).strftime("%Y%m")),
                "cod_produto": r["cod_produto"],
                "faixa_risco_originacao": r["faixa_risco_originacao"],
                "canal_originacao": r["canal_originacao"],
                "contratos": int(r["contratos"]),
                "saldo_carteira": round(saldo, 2),
                "saldo_atraso_30": round(r["valor"] * pd_final * 2.35 * curva30, 2),
                "saldo_atraso_90": round(r["valor"] * pd_final * curva90, 2),
                "valor_originado_safra": round(r["valor"], 2),
            })
    fato_performance = pd.DataFrame(perf)

    # ---------------------------------------------------------------- fato_negocio_mes
    # GMV no core (pedidos Natura/Avon) + TPV de adquirencia, por consultora x mes.
    # O uso do Emana Pay agora varia mes a mes (jornada real), nao e mais um flag fixo:
    # antes do cadastro -> nao usa; entre cadastro e churn -> usa; depois do churn -> nao usa
    # mais, e o GMV no core tambem decai um pouco (parte de quem sai do Emana tambem
    # reduz atividade na Natura - e o sinal antecedente que a analise de churn evidencia).
    ic = dim_consultora["indice_cadastro_emana"].values
    ich = dim_consultora["indice_churn_emana"].values
    neg = []
    for i, m in enumerate(meses):
        amostra = RNG.choice(dim_consultora.index, size=int(n_consultoras * 0.72), replace=False)
        sub = dim_consultora.loc[amostra]
        sub_ic, sub_ich = ic[amostra], ich[amostra]

        usa_mes = (sub_ic >= 0) & (sub_ic <= i) & ((sub_ich < 0) | (i < sub_ich))
        churnou_ja = (sub_ich >= 0) & (i >= sub_ich)
        meses_pos_churn = np.where(churnou_ja, i - sub_ich, 0)
        # sinal antecedente real: nos 3 meses antes do churn, engajamento ja vem caindo
        meses_ate_churn = np.where(sub_ich >= 0, sub_ich - i, 99)
        pre_churn = (meses_ate_churn >= 1) & (meses_ate_churn <= 3)
        fator_pre_churn = np.where(pre_churn, 1 - 0.14 * (4 - meses_ate_churn), 1.0)

        base = np.array([{"Semente": 340, "Bronze": 620, "Prata": 1080,
                          "Ouro": 1950, "Diamante": 3600}[n] for n in sub["nivel_plano"]])
        gmv = RNG.gamma(4.0, base / 4.0)
        gmv *= np.where(usa_mes, 1.20, 1.0)                       # uplift publico de ~20%
        gmv *= np.where(sub["faixa_risco"] == "C", 1.16, 1.0)     # nucleo do trade-off risco x valor
        gmv *= np.clip(fator_pre_churn, 0.55, 1.0)                # queda de engajamento pre-churn
        gmv *= np.clip(1 - 0.045 * meses_pos_churn, 0.55, 1.0)    # decaimento pos-churn no core
        tpv = gmv * RNG.uniform(0.35, 0.85, len(sub)) * np.where(usa_mes, 1.0, 0.0)
        neg.append(pd.DataFrame({
            "sk_mes": int(m.strftime("%Y%m")),
            "indice_mes": i,
            "sk_consultora": sub["sk_consultora"].values,
            "gmv_core": gmv.round(2),
            "tpv_adquirencia": tpv.round(2),
            "pedidos": RNG.poisson(np.clip(gmv / 260, 0.6, 18)).astype(int),
            "usa_emana_pay_mes": usa_mes,
            "ativa": True,
        }))
    fato_negocio = pd.concat(neg, ignore_index=True)

    # ---------------------------------------------------------------- fato_jornada_mensal
    # rollup mensal dos estagios da jornada, base para o funil ao longo do tempo e para
    # o forecast. Calculado direto sobre dim_consultora (fonte unica de verdade).
    linhas_jornada = []
    total_elegivel = int(dim_consultora["faixa_risco"].isin(["A", "B", "C", "D"]).sum())
    for i, m in enumerate(meses):
        convidadas = int(((dim_consultora["indice_convite_emana"] >= 0)
                          & (dim_consultora["indice_convite_emana"] <= i)).sum())
        cadastradas = int(((dim_consultora["indice_cadastro_emana"] >= 0)
                           & (dim_consultora["indice_cadastro_emana"] <= i)).sum())
        ativas = int(((dim_consultora["indice_cadastro_emana"] >= 0)
                      & (dim_consultora["indice_cadastro_emana"] <= i)
                      & ((dim_consultora["indice_churn_emana"] < 0)
                         | (dim_consultora["indice_churn_emana"] > i))).sum())
        churn_mes = int((dim_consultora["indice_churn_emana"] == i).sum())
        churn_acum = int(((dim_consultora["indice_churn_emana"] >= 0)
                          & (dim_consultora["indice_churn_emana"] <= i)).sum())
        linhas_jornada.append({
            "sk_mes": int(m.strftime("%Y%m")), "indice_mes": i, "ano_mes": str(m),
            "elegiveis": total_elegivel, "convidadas_acum": convidadas,
            "cadastradas_acum": cadastradas, "ativas_no_mes": ativas,
            "churn_no_mes": churn_mes, "churn_acum": churn_acum,
        })
    fato_jornada_mensal = pd.DataFrame(linhas_jornada)

    return {
        "dim_consultora": dim_consultora,
        "dim_produto": PRODUTOS,
        "dim_tempo": dim_tempo,
        "fato_originacao": fato_originacao,
        "fato_performance_safra": fato_performance,
        "fato_negocio_mes": fato_negocio,
        "fato_jornada_mensal": fato_jornada_mensal,
    }


PARAMETROS = {"LGD": LGD, "MDR": MDR, "MARGEM_CORE": MARGEM_CORE,
              "PD_BASE": PD_BASE, "SCORE_MEDIO": SCORE_MEDIO}

if __name__ == "__main__":
    for nome, df in gerar().items():
        print(f"{nome:26s} {len(df):>9,} linhas")
