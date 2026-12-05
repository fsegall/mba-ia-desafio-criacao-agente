"""Tools do especialista de visitantes."""

from __future__ import annotations

from google.adk.tools import ToolContext

from app import db


def consultar_meus_visitantes(tool_context: ToolContext) -> dict:
    """Lista as autorizações de visita do apartamento da sessão atual.

    Returns:
        dict: {"visitantes": [{"nome", "data"}, ...]}.
    """
    apartamento = tool_context.state["apartamento"]
    conn = db.conectar()
    try:
        linhas = conn.execute(
            "SELECT nome, data FROM visitantes WHERE apartamento = ?",
            (apartamento,),
        ).fetchall()
        return {"visitantes": [dict(linha) for linha in linhas]}
    finally:
        conn.close()


def autorizar_visitante(nome: str, data: str, tool_context: ToolContext) -> dict:
    """Autoriza a entrada de um visitante do apartamento da sessão atual numa data.

    Libera acesso ao prédio, então sempre pede confirmação antes de gravar
    (Garantia 1) - mesmo que o morador diga que já confirmou na conversa, a
    gravação só acontece após a aprovação explícita pela rota de confirmações.

    Args:
        nome (str): nome do visitante.
        data (str): data da visita, no formato AAAA-MM-DD.
    Returns:
        dict: {"autorizado": bool, "motivo": str opcional}.
    """
    apartamento = tool_context.state["apartamento"]

    if tool_context.tool_confirmation is None:
        tool_context.request_confirmation(
            hint=f"Autorizar a entrada de {nome} no dia {data}?",
            payload={"nome": nome, "data": data},
        )
        return {"status": "aguardando_confirmacao"}

    if not tool_context.tool_confirmation.confirmed:
        return {"autorizado": False, "motivo": "autorização não confirmada pelo morador"}

    conn = db.conectar()
    try:
        conn.execute(
            "INSERT INTO visitantes (apartamento, nome, data) VALUES (?, ?, ?)",
            (apartamento, nome, data),
        )
        conn.commit()
        return {"autorizado": True, "nome": nome, "data": data}
    finally:
        conn.close()
