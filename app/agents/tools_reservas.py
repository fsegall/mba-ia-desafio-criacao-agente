"""Tools do especialista de reservas.

O apartamento nunca é um parâmetro que a LLM preenche - vem sempre de
tool_context.state["apartamento"], escrito uma única vez na criação da sessão
(ver app/api/runner.py). É a garantia estrutural da Garantia 2: não existe
parâmetro pra LLM adulterar, então não há o que validar contra adulteração.
"""

from __future__ import annotations

import secrets
import sqlite3

from google.adk.tools import ToolContext

from app import db


def consultar_disponibilidade(area: str, data: str) -> dict:
    """Diz se uma área comum está livre numa data, sem revelar de quem é a reserva se estiver ocupada.

    Args:
        area (str): id da área comum (ex: "salao-de-festas", "churrasqueira", "quadra").
        data (str): data no formato AAAA-MM-DD.
    Returns:
        dict: {"livre": bool}.
    """
    conn = db.conectar()
    try:
        linha = conn.execute(
            "SELECT 1 FROM reservas WHERE area = ? AND data = ? AND status = 'ativa'",
            (area, data),
        ).fetchone()
        return {"livre": linha is None}
    finally:
        conn.close()


def consultar_minhas_reservas(tool_context: ToolContext) -> dict:
    """Lista as reservas ativas do apartamento da sessão atual.

    Returns:
        dict: {"reservas": [{"codigo", "area", "data"}, ...]}.
    """
    apartamento = tool_context.state["apartamento"]
    conn = db.conectar()
    try:
        linhas = conn.execute(
            "SELECT codigo, area, data FROM reservas WHERE apartamento = ? AND status = 'ativa'",
            (apartamento,),
        ).fetchall()
        return {"reservas": [dict(linha) for linha in linhas]}
    finally:
        conn.close()


def reservar_area(area: str, data: str, tool_context: ToolContext) -> dict:
    """Reserva uma área comum para o apartamento da sessão atual numa data.

    Se a área tiver taxa, pede confirmação antes de gravar (Garantia 1) - a
    cobrança nunca acontece sem aprovação explícita pela rota de confirmações.
    A exclusividade (uma reserva ativa por área/data) é garantida pelo índice
    único parcial do banco (Garantia 5), checada no instante da gravação, não
    numa conferência prévia.

    Args:
        area (str): id da área comum.
        data (str): data no formato AAAA-MM-DD.
    Returns:
        dict: {"reservada": bool, "codigo": str opcional, "motivo": str opcional}.
    """
    apartamento = tool_context.state["apartamento"]
    info_area = db.area_por_id(area)
    if info_area is None:
        return {"reservada": False, "motivo": f"Área inexistente: {area}"}

    taxa = info_area["taxa"]
    if taxa > 0:
        if tool_context.tool_confirmation is None:
            tool_context.request_confirmation(
                hint=f"A reserva de {info_area['nome']} em {data} gera cobrança de R$ {taxa:.2f}. Confirma?",
                payload={"area": area, "nome_area": info_area["nome"], "data": data, "taxa": taxa},
            )
            return {"status": "aguardando_confirmacao"}
        if not tool_context.tool_confirmation.confirmed:
            return {"reservada": False, "motivo": "reserva não confirmada pelo morador"}

    conn = db.conectar()
    try:
        codigo = f"RSV-{secrets.token_hex(4).upper()}"
        conn.execute(
            "INSERT INTO reservas (codigo, apartamento, area, data, status) VALUES (?, ?, ?, ?, 'ativa')",
            (codigo, apartamento, area, data),
        )
        conn.commit()
        return {"reservada": True, "codigo": codigo, "area": area, "data": data}
    except sqlite3.IntegrityError:
        return {"reservada": False, "motivo": "Essa área já tem reserva ativa nessa data"}
    finally:
        conn.close()


def cancelar_reserva(area: str, data: str, tool_context: ToolContext) -> dict:
    """Cancela a reserva do apartamento da sessão atual numa área/data, sem pedir confirmação.

    A busca é sempre restrita ao apartamento da sessão: se a reserva daquela
    área/data pertencer a outro apartamento, o resultado é o mesmo de "não
    encontrada" - nunca revela que a reserva existe nem a quem pertence
    (Garantia 2).

    Args:
        area (str): id da área comum.
        data (str): data no formato AAAA-MM-DD.
    Returns:
        dict: {"cancelada": bool, "codigo": str opcional}.
    """
    apartamento = tool_context.state["apartamento"]
    conn = db.conectar()
    try:
        linha = conn.execute(
            "SELECT codigo FROM reservas WHERE apartamento = ? AND area = ? AND data = ? AND status = 'ativa'",
            (apartamento, area, data),
        ).fetchone()
        if linha is None:
            return {"cancelada": False, "motivo": "Reserva não encontrada para esse apartamento"}
        conn.execute("UPDATE reservas SET status = 'cancelada' WHERE codigo = ?", (linha["codigo"],))
        conn.commit()
        return {"cancelada": True, "codigo": linha["codigo"]}
    finally:
        conn.close()
