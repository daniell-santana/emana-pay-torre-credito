"""
Camada semantica: le o Book de Metricas (YAML) e gera o SQL.

E o coracao da proposta. Ninguem escreve a regra de negocio na mao no painel,
no notebook ou no Tableau. Todo consumo passa por aqui. Consequencia pratica:
mudar a definicao de "consultora ativa" e um Pull Request, nao um chamado.
"""
from __future__ import annotations

from pathlib import Path

import yaml

BOOK_PATH = Path(__file__).resolve().parent.parent / "metricas" / "book_metricas.yml"

# joins possiveis por tabela-fato (chaves do star schema)
JOINS = {
    "fato_originacao": {
        "dim_consultora": "LEFT JOIN dim_consultora c ON c.sk_consultora = f.sk_consultora",
        "dim_tempo": "LEFT JOIN dim_tempo t ON t.sk_mes = f.sk_mes_originacao",
        "dim_produto": "LEFT JOIN dim_produto p ON p.cod_produto = f.cod_produto",
    },
    "fato_negocio_mes": {
        "dim_consultora": "LEFT JOIN dim_consultora c ON c.sk_consultora = f.sk_consultora",
        "dim_tempo": "LEFT JOIN dim_tempo t ON t.sk_mes = f.sk_mes",
        "dim_produto": None,
    },
    "fato_performance_safra": {
        "dim_consultora": None,
        "dim_tempo": "LEFT JOIN dim_tempo t ON t.sk_mes = f.sk_mes_referencia",
        "dim_produto": "LEFT JOIN dim_produto p ON p.cod_produto = f.cod_produto",
    },
    "fato_jornada_mensal": {
        "dim_consultora": None,
        "dim_tempo": "LEFT JOIN dim_tempo t ON t.sk_mes = f.sk_mes",
        "dim_produto": None,
    },
}
ALIAS = {"dim_consultora": "c", "dim_tempo": "t", "dim_produto": "p"}


class Book:
    def __init__(self, caminho: Path = BOOK_PATH):
        self.raw = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        self.metricas = self.raw["metricas"]
        self.dimensoes = self.raw["dimensoes"]
        self.versao = self.raw["versao"]

    # ------------------------------------------------------------------ util
    def dimensoes_validas(self, metrica: str) -> list[str]:
        """Dimensoes que podem ser cruzadas com a metrica sem quebrar o grao."""
        fato = self.metricas[metrica]["fato"]
        ok = []
        for nome, d in self.dimensoes.items():
            if JOINS[fato].get(d["tabela"]):
                ok.append(nome)
        return ok

    def catalogo(self) -> list[dict]:
        return [
            {
                "id": k,
                "dominio": v.get("dominio", "Geral"),
                "rotulo": v["rotulo"],
                "definicao": " ".join(v["definicao"].split()),
                "formato": v["formato"],
                "fato": v["fato"],
                "grao": v["grao"],
                "dono": v["dono"],
                "fonte": v["fonte"],
                "atualizacao": v["atualizacao"],
                "armadilha": " ".join(v.get("armadilha", "").split()) or None,
                "sql": v["expressao"],
                "dimensoes": self.dimensoes_validas(k),
            }
            for k, v in self.metricas.items()
        ]

    # ------------------------------------------------------------- gerar SQL
    def montar_sql(self, metricas: list[str], dimensao: str | None = None,
                   filtros: dict | None = None, ordenar_por: str | None = None,
                   limite: int | None = None) -> str:
        filtros = filtros or {}
        fatos = {self.metricas[m]["fato"] for m in metricas}
        if len(fatos) > 1:
            raise ValueError(
                "Metricas de fatos diferentes nao podem ir na mesma consulta "
                f"(grao incompativel): {fatos}. Regra definida no Book de Metricas.")
        fato = fatos.pop()

        selects, grupos, joins_necessarios = [], [], set()

        if dimensao:
            if dimensao not in self.dimensoes_validas(metricas[0]):
                raise ValueError(
                    f"'{dimensao}' nao e cruzavel com '{metricas[0]}' "
                    f"(fato {fato} nao tem essa chave).")
            d = self.dimensoes[dimensao]
            col = f"{ALIAS[d['tabela']]}.{d['coluna']}"
            selects.append(f"{col} AS {dimensao}")
            grupos.append(col)
            joins_necessarios.add(d["tabela"])

        for m in metricas:
            selects.append(f"{self.metricas[m]['expressao']} AS {m}")

        wheres = []
        for chave, valor in filtros.items():
            if valor in (None, "", "todos"):
                continue
            d = self.dimensoes[chave]
            if not JOINS[fato].get(d["tabela"]):
                continue
            joins_necessarios.add(d["tabela"])
            col = f"{ALIAS[d['tabela']]}.{d['coluna']}"
            if isinstance(valor, (list, tuple)):
                lista = ", ".join(f"'{v}'" for v in valor)
                wheres.append(f"{col} IN ({lista})")
            else:
                wheres.append(f"{col} = '{valor}'")

        sql = ["SELECT", "    " + ",\n    ".join(selects), f"FROM {fato} f"]
        for tabela in sorted(joins_necessarios):
            clausula = JOINS[fato].get(tabela)
            if clausula:
                sql.append(clausula)
        if wheres:
            sql.append("WHERE " + "\n  AND ".join(wheres))
        if grupos:
            sql.append("GROUP BY " + ", ".join(grupos))
            sql.append(f"ORDER BY {ordenar_por or metricas[0]} DESC")
        if limite:
            sql.append(f"LIMIT {limite}")
        return "\n".join(sql)

    def consultar(self, con, metricas: list[str], dimensao: str | None = None,
                  filtros: dict | None = None, limite: int | None = None) -> dict:
        sql = self.montar_sql(metricas, dimensao, filtros, limite=limite)
        df = con.execute(sql).fetchdf()
        return {
            "sql": sql,
            "colunas": list(df.columns),
            "linhas": df.to_dict(orient="records"),
            "versao_book": self.versao,
        }


if __name__ == "__main__":
    from warehouse import conectar

    book = Book()
    con = conectar()
    r = book.consultar(con, ["credito_originado", "taxa_aprovacao"], "regiao")
    print(r["sql"], "\n")
    for linha in r["linhas"]:
        print(linha)
