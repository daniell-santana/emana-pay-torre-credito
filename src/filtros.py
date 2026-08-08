"""
Filtros parametrizados, compartilhados por analytics.py e jornada.py.

Uso: cada funcao de consulta aceita um dict `filtros` opcional. Este modulo
converte esse dict em uma clausula SQL com placeholders (`?`) e a lista de
parametros na mesma ordem - nunca em f-string direto no valor, para nao abrir
brecha de injecao mesmo quando o valor vem de querystring.
"""
from __future__ import annotations

CAMPOS_CONSULTORA = {
    "regiao": "regiao",
    "uf": "uf",
    "cidade": "cidade",
    "nivel_plano": "nivel_plano",
    "canal": "canal_aquisicao",
    "tier": "tier_emana",
    "faixa_volume": "faixa_volume",
}


def extrair(query_params: dict) -> dict:
    """Mantem so as chaves conhecidas, descartando vazio/'todos'."""
    chaves_validas = (*CAMPOS_CONSULTORA, "periodo_inicio", "periodo_fim")
    return {k: v for k, v in query_params.items()
            if k in chaves_validas and v not in (None, "", "todos")}


def clausula_consultora(filtros: dict, alias: str = "c") -> tuple[list[str], list]:
    """Partes de WHERE (sem o 'WHERE'/'AND') + parametros, para colunas de dim_consultora."""
    partes, params = [], []
    for chave, coluna in CAMPOS_CONSULTORA.items():
        valor = filtros.get(chave)
        if valor:
            partes.append(f"{alias}.{coluna} = ?")
            params.append(valor)
    return partes, params


def clausula_periodo(filtros: dict, coluna_sk_mes: str) -> tuple[list[str], list]:
    """Partes de WHERE de periodo (formato 'YYYY-MM' -> int YYYYMM) para colunas sk_mes."""
    partes, params = [], []
    if filtros.get("periodo_inicio"):
        partes.append(f"{coluna_sk_mes} >= ?")
        params.append(int(filtros["periodo_inicio"].replace("-", "")))
    if filtros.get("periodo_fim"):
        partes.append(f"{coluna_sk_mes} <= ?")
        params.append(int(filtros["periodo_fim"].replace("-", "")))
    return partes, params


def montar_where(*pares: tuple[list[str], list]) -> tuple[str, list]:
    """Combina varios (partes, params) num unico 'WHERE ... AND ...' (ou '' se vazio)."""
    todas_partes, todos_params = [], []
    for partes, params in pares:
        todas_partes += partes
        todos_params += params
    if not todas_partes:
        return "", []
    return "WHERE " + " AND ".join(todas_partes), todos_params


def opcoes_filtro(con) -> dict:
    """Valores distintos disponiveis para popular os selects do front-end."""
    def col(tabela, coluna, onde=""):
        return [r[0] for r in con.execute(
            f"SELECT DISTINCT {coluna} FROM {tabela} {onde} "
            f"WHERE {coluna} IS NOT NULL ORDER BY 1"
            if not onde else
            f"SELECT DISTINCT {coluna} FROM {tabela} WHERE {coluna} IS NOT NULL {onde} ORDER BY 1"
        ).fetchall()]
    return {
        "regiao": col("dim_consultora", "regiao"),
        "uf": col("dim_consultora", "uf"),
        "cidade": col("dim_consultora", "cidade"),
        "nivel_plano": col("dim_consultora", "nivel_plano"),
        "canal": col("dim_consultora", "canal_aquisicao"),
        "tier": ["Bronze", "Prata", "Ouro", "Platina"],
        "faixa_volume": ["Baixo", "Médio", "Alto"],
        "produto": col("dim_produto", "nome_produto"),
    }
