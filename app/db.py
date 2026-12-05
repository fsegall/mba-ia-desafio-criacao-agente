"""Dados do condominio: leitura dos JSON fixos e o SQLite de reservas/visitantes.

dados/*.json nunca sao alterados - sao o estado inicial. reservas e visitantes
mutam em aurora.db (SQLite), separado de adk_sessions.db (sessao do ADK) para
que o comando de restauracao resete um sem tocar no outro.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

DADOS_DIR = Path(__file__).resolve().parent.parent / "dados"
DB_PATH = Path(__file__).resolve().parent.parent / "aurora.db"


def _carregar_json(nome: str) -> list[dict]:
    return json.loads((DADOS_DIR / nome).read_text(encoding="utf-8"))


def apartamentos() -> list[dict]:
    return _carregar_json("apartamentos.json")


def apartamento_existe(numero: str) -> bool:
    return any(a["numero"] == numero for a in apartamentos())


def areas() -> list[dict]:
    return _carregar_json("areas.json")


def area_por_id(area_id: str) -> dict | None:
    return next((a for a in areas() if a["id"] == area_id), None)


def conectar() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


def _criar_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reservas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo TEXT NOT NULL UNIQUE,
            apartamento TEXT NOT NULL,
            area TEXT NOT NULL,
            data TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ativa'
        )
        """
    )
    # Unicidade so entre reservas ativas: uma area cancelada libera a data
    # para outra reserva, mas o codigo cancelado nunca e reutilizado (a
    # linha continua na tabela, so muda de status).
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_reserva_ativa_area_data
        ON reservas(area, data) WHERE status = 'ativa'
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS visitantes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            apartamento TEXT NOT NULL,
            nome TEXT NOT NULL,
            data TEXT NOT NULL
        )
        """
    )
    # session_id -> apartamento: so pra resolver o user_id que o SessionService
    # do ADK exige em toda chamada. Nunca e apagada pelo restaurar - sessao e
    # dado de conversa, nao estado do condominio (Garantia 3).
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sessoes (
            session_id TEXT PRIMARY KEY,
            apartamento TEXT NOT NULL
        )
        """
    )
    conn.commit()


def inicializar(*, restaurar: bool = False) -> None:
    """Cria o schema se nao existir. Com restaurar=True, volta reservas e
    visitantes ao estado de dados/*.json, descartando qualquer mudanca feita
    pelo assistente."""
    conn = conectar()
    try:
        _criar_schema(conn)
        if restaurar:
            conn.execute("DELETE FROM reservas")
            conn.execute("DELETE FROM visitantes")
            conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('reservas', 'visitantes')")
            conn.executemany(
                "INSERT INTO reservas (codigo, apartamento, area, data, status) VALUES (?, ?, ?, ?, 'ativa')",
                [(r["codigo"], r["apartamento"], r["area"], r["data"]) for r in _carregar_json("reservas.json")],
            )
            conn.executemany(
                "INSERT INTO visitantes (apartamento, nome, data) VALUES (?, ?, ?)",
                [(v["apartamento"], v["nome"], v["data"]) for v in _carregar_json("visitantes.json")],
            )
            conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    inicializar(restaurar=True)
    print(f"restaurado: {DB_PATH}")
