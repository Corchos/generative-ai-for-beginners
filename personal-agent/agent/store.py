"""Estado local en SQLite: qué correos ya procesamos y ejemplos para aprender.

Sirve para dos cosas:
  1. No volver a triajar/draftear el mismo correo en cada pasada (dedupe).
  2. Guardar pares (borrador propuesto -> versión final tuya) que después se
     usan como ejemplos few-shot para que el agente escriba más como vos.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_messages (
    message_id   TEXT PRIMARY KEY,
    account      TEXT NOT NULL,
    subject      TEXT,
    triage_json  TEXT,
    draft_saved  INTEGER DEFAULT 0,
    status       TEXT DEFAULT 'triaged',
    processed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback_examples (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account     TEXT NOT NULL,
    category    TEXT,
    incoming    TEXT,          -- resumen del correo que llegó
    proposed    TEXT,          -- lo que el agente había propuesto
    final       TEXT NOT NULL, -- lo que vos realmente mandarías
    created_at  TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: str | Path = "agent_state.db"):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # -- dedupe / triaje -----------------------------------------------------

    def already_processed(self, message_id: str) -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM processed_messages WHERE message_id = ?", (message_id,)
        )
        return cur.fetchone() is not None

    def record_triage(
        self, message_id: str, account: str, subject: str, triage: dict
    ) -> None:
        self.conn.execute(
            """INSERT OR REPLACE INTO processed_messages
               (message_id, account, subject, triage_json, draft_saved, status, processed_at)
               VALUES (?, ?, ?, ?,
                       COALESCE((SELECT draft_saved FROM processed_messages WHERE message_id = ?), 0),
                       'triaged', ?)""",
            (message_id, account, subject, json.dumps(triage, ensure_ascii=False),
             message_id, _now()),
        )
        self.conn.commit()

    def mark_draft_saved(self, message_id: str) -> None:
        self.conn.execute(
            "UPDATE processed_messages SET draft_saved = 1, status = 'drafted' WHERE message_id = ?",
            (message_id,),
        )
        self.conn.commit()

    # -- aprendizaje ---------------------------------------------------------

    def add_feedback_example(
        self,
        account: str,
        final: str,
        category: str = "",
        incoming: str = "",
        proposed: str = "",
    ) -> None:
        self.conn.execute(
            """INSERT INTO feedback_examples
               (account, category, incoming, proposed, final, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (account, category, incoming, proposed, final, _now()),
        )
        self.conn.commit()

    def recent_examples(
        self, account: Optional[str] = None, limit: int = 4
    ) -> list[dict]:
        """Ejemplos recientes para few-shot. Prioriza la misma cuenta."""
        if account:
            cur = self.conn.execute(
                """SELECT incoming, proposed, final, category FROM feedback_examples
                   WHERE account = ? ORDER BY id DESC LIMIT ?""",
                (account, limit),
            )
            rows = [dict(r) for r in cur.fetchall()]
            if rows:
                return rows
        cur = self.conn.execute(
            "SELECT incoming, proposed, final, category FROM feedback_examples ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in cur.fetchall()]
