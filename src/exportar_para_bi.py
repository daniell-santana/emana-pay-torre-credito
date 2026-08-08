"""
Exporta o Book de Metricas para os dois destinos de producao.

    python exportar_para_bi.py

Gera em ../saida/:
  - dbt_metrics.yml            (semantic model para dbt, camada gold no Databricks)
  - tableau_campos_calculados.txt  (campos do published data source)
  - contrato_engenharia.md     (requisito funcional de tabela para o time de Eng.)

O ponto: o painel, o dbt e o Tableau nao tem tres definicoes de NPL 90+.
Tem uma, e ela mora no YAML. Este script e o que torna isso verificavel.
"""
from __future__ import annotations

from pathlib import Path

from semantica import Book

SAIDA = Path(__file__).resolve().parent.parent / "saida"
TIPO_DBT = {"moeda": "sum", "inteiro": "count_distinct", "percentual": "derived"}


def dbt_metrics(book: Book) -> str:
    linhas = ["version: 2", "", "# GERADO A PARTIR DE metricas/book_metricas.yml "
              f"(v{book.versao}) - NAO EDITAR A MAO", "", "metrics:"]
    for k, m in book.metricas.items():
        linhas += [
            f"  - name: {k}",
            f"    label: \"{m['rotulo']}\"",
            f"    description: \"{' '.join(m['definicao'].split())}\"",
            f"    type: {TIPO_DBT.get(m['formato'], 'derived')}",
            f"    model: ref('{m['fato']}')",
            f"    expression: \"{m['expressao']}\"",
            "    config:",
            f"      meta:",
            f"        owner: \"{m['dono']}\"",
            f"        grain: \"{m['grao']}\"",
            f"        source: \"{m['fonte']}\"",
            f"        refresh: \"{m['atualizacao']}\"",
            f"        book_version: \"{book.versao}\"",
            "    dimensions:",
        ]
        linhas += [f"      - {d}" for d in book.dimensoes_validas(k)]
        linhas.append("")
    return "\n".join(linhas)


def tableau(book: Book) -> str:
    out = [f"CAMPOS CALCULADOS - PUBLISHED DATA SOURCE 'Emana Pay - Credito'",
           f"Gerado do Book de Metricas v{book.versao}. Nao editar no Tableau Desktop.",
           "=" * 74, ""]
    conv = {
        "SUM(": "SUM(", "COUNT(DISTINCT ": "COUNTD(", "NULLIF(": "ZN(",
        "CASE WHEN": "IF", " THEN ": " THEN ", " ELSE ": " ELSE ", " END": " END",
    }
    for k, m in book.metricas.items():
        expr = m["expressao"].replace("f.", "").replace("c.", "").replace("t.", "")
        for a, b in conv.items():
            expr = expr.replace(a, b)
        out += [f"[{m['rotulo']}]",
                f"  // {' '.join(m['definicao'].split())}",
                f"  // dono: {m['dono']} | atualizacao: {m['atualizacao']}",
                f"  {expr}", ""]
    return "\n".join(out)


def contrato(book: Book) -> str:
    fatos: dict[str, list] = {}
    for k, m in book.metricas.items():
        fatos.setdefault(m["fato"], []).append((k, m))
    linhas = [f"# Requisito funcional de modelagem - Emana Pay",
              f"Book de Metricas v{book.versao} | vigencia {book.raw['vigencia']}", "",
              "Documento de entrada para Analytics Engineering. Descreve o que cada tabela",
              "precisa entregar para sustentar as metricas oficiais, sem prescrever a",
              "implementacao fisica.", ""]
    for fato, metricas in fatos.items():
        m0 = metricas[0][1]
        linhas += [f"## `{fato}`", "",
                   f"- **Grao**: {m0['grao']}",
                   f"- **Origem**: {m0['fonte']}",
                   f"- **SLA de atualizacao**: {m0['atualizacao']}",
                   f"- **Metricas sustentadas** ({len(metricas)}): " +
                   ", ".join(f"`{k}`" for k, _ in metricas),
                   f"- **Recortes exigidos**: " +
                   ", ".join(f"`{d}`" for d in book.dimensoes_validas(metricas[0][0])), ""]
        armadilhas = [m["armadilha"] for _, m in metricas if m.get("armadilha")]
        if armadilhas:
            linhas.append("- **Testes que precisam existir no dbt**:")
            linhas += [f"  - {' '.join(a.split())}" for a in armadilhas]
            linhas.append("")
    return "\n".join(linhas)


if __name__ == "__main__":
    SAIDA.mkdir(exist_ok=True)
    book = Book()
    arquivos = {
        "dbt_metrics.yml": dbt_metrics(book),
        "tableau_campos_calculados.txt": tableau(book),
        "contrato_engenharia.md": contrato(book),
    }
    for nome, conteudo in arquivos.items():
        (SAIDA / nome).write_text(conteudo, encoding="utf-8")
        print(f"  gravado  saida/{nome:32s} {len(conteudo):>6,} caracteres")
    print(f"\n  {len(book.metricas)} metricas exportadas a partir de uma unica fonte.")
