"""Wiring do ADK: App, Runner, SessionService, e a ponte de confirmacao.

A retomada de uma tool pausada em ToolContext.request_confirmation() nao usa
nenhum "estado de agente atual" guardado em sessao - o Runner recalcula, a
cada turno, qual agente responde, varrendo o historico de eventos em busca do
FunctionCall sintetico "adk_request_confirmation" cujo id bate com o
FunctionResponse recebido (google/adk/flows/llm_flows/tools/_functions.py e
_confirmation.py, versao 2.16.0 instalada). Por isso esta API so precisa
guardar um id (o da propria chamada "adk_request_confirmation") - nunca qual
agente perguntou.
"""

from __future__ import annotations

from pathlib import Path

from google.adk import Runner
from google.adk.apps import App
from google.adk.sessions.session import Session
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

from app import db
from app.agents.principal import root_agent

APP_NAME = "assistente_aurora"
NOME_FUNCAO_CONFIRMACAO = "adk_request_confirmation"

SESSIONS_DB_PATH = Path(__file__).resolve().parent.parent.parent / "adk_sessions.db"

_adk_app = App(root_agent=root_agent, name=APP_NAME)
session_service = SqliteSessionService(db_path=str(SESSIONS_DB_PATH))
runner = Runner(app=_adk_app, session_service=session_service)


def _registrar_sessao(session_id: str, apartamento: str) -> None:
    conn = db.conectar()
    try:
        conn.execute(
            "INSERT INTO sessoes (session_id, apartamento) VALUES (?, ?)",
            (session_id, apartamento),
        )
        conn.commit()
    finally:
        conn.close()


def apartamento_da_sessao(session_id: str) -> str | None:
    conn = db.conectar()
    try:
        linha = conn.execute(
            "SELECT apartamento FROM sessoes WHERE session_id = ?", (session_id,)
        ).fetchone()
        return linha["apartamento"] if linha else None
    finally:
        conn.close()


async def criar_sessao(apartamento: str) -> str:
    sessao = await session_service.create_session(
        app_name=APP_NAME, user_id=apartamento, state={"apartamento": apartamento}
    )
    _registrar_sessao(sessao.id, apartamento)
    return sessao.id


async def buscar_sessao(session_id: str) -> Session | None:
    apartamento = apartamento_da_sessao(session_id)
    if apartamento is None:
        return None
    return await session_service.get_session(app_name=APP_NAME, user_id=apartamento, session_id=session_id)


def confirmacoes_pendentes(sessao: Session) -> list[dict]:
    """Recalcula do historico quais adk_request_confirmation ainda nao tem resposta.

    Nao ha tabela de pendencias: uma chamada esta pendente sse existe um
    FunctionCall "adk_request_confirmation" no historico sem um
    FunctionResponse de mesmo id depois dele.
    """
    pendentes: dict[str, dict] = {}
    for evento in sessao.events:
        for chamada in evento.get_function_calls() or []:
            if chamada.name == NOME_FUNCAO_CONFIRMACAO:
                args = chamada.args or {}
                original = args.get("originalFunctionCall") or {}
                tool_confirmation = args.get("toolConfirmation") or {}
                pendentes[chamada.id] = {
                    "id": chamada.id,
                    "acao": original.get("name", ""),
                    "detalhes": tool_confirmation.get("payload") or {},
                }
        for resposta in evento.get_function_responses() or []:
            if resposta.name == NOME_FUNCAO_CONFIRMACAO:
                pendentes.pop(resposta.id, None)
    return list(pendentes.values())


def confirmacao_pendente(sessao: Session, confirmacao_id: str) -> bool:
    return any(p["id"] == confirmacao_id for p in confirmacoes_pendentes(sessao))


def mensagem_usuario(texto: str) -> types.Content:
    return types.Content(role="user", parts=[types.Part(text=texto)])


def resposta_confirmacao(confirmacao_id: str, confirmado: bool) -> types.Content:
    return types.Content(
        role="user",
        parts=[
            types.Part(
                function_response=types.FunctionResponse(
                    id=confirmacao_id,
                    name=NOME_FUNCAO_CONFIRMACAO,
                    response={"confirmed": confirmado},
                )
            )
        ],
    )


async def executar_turno(session_id: str, apartamento: str, conteudo: types.Content) -> dict:
    """Roda um turno do runner, com retry se o modelo nao produzir nenhum evento.

    Observado empiricamente: em pelo menos uma execucao, aprovar uma confirmacao
    pendente (adk_request_confirmation) devolveu 200 sem erro, mas o
    run_async nao gerou nenhum evento - nem texto, nem chamada de tool -, e a
    acao original (autorizar_visitante) nunca foi retomada. Uma nova sessao, e
    a mesma sessao poucos turnos depois, retomaram normalmente, então nao e um
    problema estrutural de roteamento (o agente certo foi resolvido nas duas
    vezes que funcionou) - tudo indica uma geracao vazia pontual do modelo
    nessa chamada especifica. E exatamente a falha silenciosa que o enunciado
    do desafio avisa ser a armadilha mais cara: a rota aceita a resposta, nada
    quebra, e a acao simplesmente nao executa. Por isso, se o runner nao
    produzir nenhum evento, repete a mesma chamada antes de desistir.
    """
    for tentativa in range(2):
        resposta_texto = ""
        eventos_recebidos = 0
        async for evento in runner.run_async(
            user_id=apartamento, session_id=session_id, new_message=conteudo
        ):
            eventos_recebidos += 1
            if evento.is_final_response() and evento.content and evento.content.parts:
                texto = "".join(parte.text for parte in evento.content.parts if getattr(parte, "text", None))
                if texto:
                    resposta_texto = texto
        if eventos_recebidos > 0:
            break

    sessao = await session_service.get_session(app_name=APP_NAME, user_id=apartamento, session_id=session_id)
    return {"resposta": resposta_texto, "confirmacoes_pendentes": confirmacoes_pendentes(sessao)}
