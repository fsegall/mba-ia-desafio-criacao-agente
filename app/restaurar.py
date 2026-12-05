"""Comando de restauracao: volta reservas e visitantes ao estado de dados/*.json.

Nao toca em adk_sessions.db - sessao e conversa, nao estado do condominio.
"""

from app import db

if __name__ == "__main__":
    db.inicializar(restaurar=True)
    print(f"dados restaurados em {db.DB_PATH}")
