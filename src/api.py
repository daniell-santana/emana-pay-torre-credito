"""
API do painel. Uvicorn serve tanto os endpoints quanto o front estatico.

NOTA DE CONCORRENCIA: FastAPI roda endpoints sincronos (def, nao async def) em
um threadpool - varias requisicoes podem executar em threads diferentes ao
mesmo tempo. Uma unica conexao DuckDB compartilhada entre threads corrompe
estado de consulta sob concorrencia (uma pagina que dispara varias chamadas
em paralelo, como a Visao Geral, expunha isso na pratica). A correcao e usar
`con.cursor()` para obter um cursor independente por requisicao - e o padrao
suportado pelo DuckDB para uso concorrente sobre a mesma conexao base.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import analytics
import agente_ia
import jornada
import tiers
import filtros as filtros_mod
from semantica import Book
from warehouse import conectar

WEB = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="Torre de Controle de Credito - Emana Pay", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

_con_base = conectar()
book = Book()


def db():
    """Cursor novo por requisicao - seguro para chamadas concorrentes do threadpool."""
    return _con_base.cursor()


def filtros_da_query(request: Request) -> dict:
    """Le os filtros (regiao/uf/cidade/nivel_plano/canal/tier/faixa_volume/periodo_*)
    direto da querystring - mesmo mecanismo para todo endpoint que aceita filtro."""
    return filtros_mod.extrair(dict(request.query_params))


class Politica(BaseModel):
    faixas_aceitas: list[str] = ["A", "B", "C", "D"]
    multiplicador_limite: float = 1.0
    taxa_mes: float = 0.0435


class Consulta(BaseModel):
    metricas: list[str]
    dimensao: str | None = None
    filtros: dict = {}
    limite: int | None = 25


class PedidoDiagnostico(BaseModel):
    tipo_segmento: str
    nome_segmento: str


class Aprovacao(BaseModel):
    aprovador: str


class Rejeicao(BaseModel):
    motivo: str = ""


@app.get("/api/saude")
def saude():
    n = db().execute("SELECT COUNT(*) FROM fato_negocio_mes").fetchone()[0]
    return {"status": "ok", "versao_book": book.versao, "linhas_fato_negocio": n}


@app.get("/api/kpis")
def kpis(request: Request):
    f = filtros_da_query(request)
    return {"kpis": analytics.kpis(db(), f), "versao_book": book.versao, "filtros_aplicados": f}


@app.get("/api/book")
def catalogo():
    return {"versao": book.versao, "vigencia": book.raw["vigencia"],
            "aprovacao": book.raw["aprovacao"], "metricas": book.catalogo(),
            "dimensoes": book.dimensoes}


@app.get("/api/funil")
def funil():
    return {"etapas": analytics.funil(db())}


@app.get("/api/vintage")
def vintage(produto: str = "todos", canal: str = "todos"):
    return analytics.vintage(db(), produto, canal)


@app.get("/api/matriz")
def matriz():
    return analytics.matriz(db())


@app.get("/api/fronteira")
def fronteira():
    return analytics.fronteira(db())


@app.get("/api/alertas")
def alertas():
    c = db()
    return {"alertas": analytics.alertas(c) + jornada.sinais_jornada(c)}


@app.get("/api/filtros")
def filtros_disponiveis():
    return filtros_mod.opcoes_filtro(db())


@app.post("/api/simular")
def simular(p: Politica):
    if not p.faixas_aceitas:
        raise HTTPException(400, "Selecione ao menos uma faixa de risco.")
    return analytics.simular(db(), p.faixas_aceitas, p.multiplicador_limite, p.taxa_mes)


@app.post("/api/explorar")
def explorar(c: Consulta):
    try:
        return book.consultar(db(), c.metricas, c.dimensao, c.filtros, c.limite)
    except ValueError as e:
        raise HTTPException(422, str(e))


# ---------------------------------------------------------------- jornada e retenção
@app.get("/api/jornada")
def rota_jornada(request: Request):
    return jornada.funil_jornada(db(), filtros_da_query(request))


@app.get("/api/cohort")
def rota_cohort():
    return jornada.cohort_retencao(db())


@app.get("/api/churn")
def rota_churn(request: Request):
    return jornada.churn_perfil(db(), filtros_da_query(request))


@app.get("/api/em-risco")
def rota_em_risco(limite: int = 60):
    return {"consultoras": jornada.consultoras_em_risco(db(), limite)}


@app.get("/api/sinais-jornada")
def rota_sinais_jornada():
    return {"sinais": jornada.sinais_jornada(db())}


@app.get("/api/forecast/{chave}")
def rota_forecast(chave: str, request: Request, periodos: int = 6):
    try:
        return jornada.forecast_serie(db(), chave, periodos, filtros=filtros_da_query(request))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/forecast")
def rota_forecast_opcoes():
    return {"series": [{"chave": k, "rotulo": v[1], "formato": v[2]}
                       for k, v in jornada.SERIES_SQL.items()]}


# ---------------------------------------------------------------- tiers de maturidade
@app.get("/api/tiers")
def rota_tiers(request: Request):
    return tiers.resumo_tiers(db(), filtros_da_query(request))


@app.get("/api/timeline")
def rota_timeline(request: Request):
    f = filtros_da_query(request)
    return {
        "maturidade": tiers.timeline_maturidade(db(), f),
        "status_geral": tiers.contagem_status_geral(db(), f),
    }


# ---------------------------------------------------------------- agente de IA
@app.get("/api/agente/status")
def agente_status():
    return agente_ia.status_modelo()


@app.post("/api/agente/diagnostico")
def agente_diagnostico(p: PedidoDiagnostico):
    c = db()
    perfil = jornada.churn_perfil(c)
    seg = next((s for s in perfil["segmentos"]
               if s["segmento"] == p.nome_segmento and s["dominio"] == p.tipo_segmento), None)
    if not seg:
        seg = next((s for s in perfil["segmentos"] if s["segmento"] == p.nome_segmento), None)
    if not seg:
        raise HTTPException(404, f"Segmento '{p.nome_segmento}' não encontrado.")
    sinal = perfil["sinal_antecedente"]
    coh = jornada.cohort_retencao(c)
    contexto = {
        "tipo_segmento": seg["dominio"], "nome_segmento": seg["segmento"],
        "tamanho": seg["cadastradas"], "taxa_churn": seg["taxa_churn"],
        "canal_predominante": seg["segmento"] if seg["dominio"] == "Canal de aquisição" else None,
        "faixa_risco_predominante": seg["segmento"] if seg["dominio"] == "Faixa de risco" else None,
        "indice_gmv_pre_churn": sinal["indice_gmv_pre_churn"],
        "indice_gmv_ativas": sinal["indice_gmv_ativas"],
        "retencao_mob6": coh["retencao_mob6"],
    }
    return agente_ia.gerar_diagnostico(contexto)


@app.get("/api/agente/fila")
def agente_fila():
    return {"fila": agente_ia.listar_fila()}


@app.post("/api/agente/{item_id}/aprovar")
def agente_aprovar(item_id: str, a: Aprovacao):
    try:
        return agente_ia.aprovar(item_id, a.aprovador)
    except KeyError:
        raise HTTPException(404, "Item não encontrado.")
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/api/agente/{item_id}/rejeitar")
def agente_rejeitar(item_id: str, r: Rejeicao):
    try:
        return agente_ia.rejeitar(item_id, r.motivo)
    except KeyError:
        raise HTTPException(404, "Item não encontrado.")


@app.post("/api/agente/{item_id}/enviar")
def agente_enviar(item_id: str):
    try:
        return agente_ia.enviar_simulado(item_id)
    except KeyError:
        raise HTTPException(404, "Item não encontrado.")
    except PermissionError as e:
        raise HTTPException(403, str(e))


@app.get("/api/agente/auditoria")
def agente_auditoria():
    return {"eventos": agente_ia.auditoria_recente(80)}


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


app.mount("/web", StaticFiles(directory=WEB), name="web")
