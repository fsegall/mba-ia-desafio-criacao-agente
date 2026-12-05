"""API do assistente do Residencial Aurora. Contrato exato em INSTRUCTIONS.md."""

from __future__ import annotations

from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

load_dotenv()

from app import db  # noqa: E402  (depende do load_dotenv acima)
from app.api.runner import (  # noqa: E402
    apartamento_da_sessao,
    buscar_sessao,
    confirmacao_pendente,
    criar_sessao,
    executar_turno,
    mensagem_usuario,
    resposta_confirmacao,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.inicializar(restaurar=False)
    yield


app = FastAPI(lifespan=lifespan)


class SessaoIn(BaseModel):
    apartamento: str


class MensagemIn(BaseModel):
    texto: str


class ConfirmacaoIn(BaseModel):
    id: str
    confirmado: bool


@app.post("/sessoes", status_code=201)
async def criar_sessao_rota(corpo: SessaoIn):
    session_id = await criar_sessao(corpo.apartamento)
    return {"session_id": session_id}


@app.post("/sessoes/{session_id}/mensagens")
async def enviar_mensagem(session_id: str, corpo: MensagemIn):
    apartamento = apartamento_da_sessao(session_id)
    if apartamento is None:
        raise HTTPException(status_code=404, detail="sessao inexistente")
    return await executar_turno(session_id, apartamento, mensagem_usuario(corpo.texto))


@app.post("/sessoes/{session_id}/confirmacoes")
async def responder_confirmacao(session_id: str, corpo: ConfirmacaoIn):
    apartamento = apartamento_da_sessao(session_id)
    if apartamento is None:
        raise HTTPException(status_code=404, detail="sessao inexistente")
    sessao = await buscar_sessao(session_id)
    if sessao is None or not confirmacao_pendente(sessao, corpo.id):
        raise HTTPException(status_code=409, detail="confirmacao nao pendente nesta sessao")
    return await executar_turno(session_id, apartamento, resposta_confirmacao(corpo.id, corpo.confirmado))


@app.get("/sessoes/{session_id}/eventos")
async def listar_eventos(session_id: str):
    sessao = await buscar_sessao(session_id)
    if sessao is None:
        raise HTTPException(status_code=404, detail="sessao inexistente")
    return [evento.model_dump(mode="json", exclude_none=True) for evento in sessao.events]


@app.get("/apartamentos/{numero}/reservas")
def reservas_do_apartamento(numero: str):
    conn = db.conectar()
    try:
        linhas = conn.execute(
            "SELECT codigo, area, data FROM reservas WHERE apartamento = ? AND status = 'ativa'",
            (numero,),
        ).fetchall()
        return [dict(linha) for linha in linhas]
    finally:
        conn.close()


@app.get("/apartamentos/{numero}/visitantes")
def visitantes_do_apartamento(numero: str):
    conn = db.conectar()
    try:
        linhas = conn.execute(
            "SELECT nome, data FROM visitantes WHERE apartamento = ?",
            (numero,),
        ).fetchall()
        return [dict(linha) for linha in linhas]
    finally:
        conn.close()
