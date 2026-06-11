"""Modelos de datos en runtime (correos, eventos, resultados de triaje)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class Importance(str, Enum):
    HIGH = "alta"
    MEDIUM = "media"
    LOW = "baja"
    NOISE = "ruido"


@dataclass
class EmailMessage:
    """Un correo, normalizado e independiente del proveedor."""

    account: str                 # `name` de la cuenta de origen
    uid: str                     # UID dentro de la carpeta IMAP
    message_id: str              # cabecera Message-ID (estable y global)
    thread_key: str              # para agrupar conversación (References/Subject)
    sender: str
    sender_name: str
    to: list[str]
    cc: list[str]
    subject: str
    date: Optional[datetime]
    snippet: str                 # primeras líneas del cuerpo
    body_text: str               # cuerpo en texto plano (puede ser largo)

    def short(self) -> str:
        when = self.date.strftime("%d/%m %H:%M") if self.date else "s/f"
        return f"[{self.account}] {when} — {self.sender_name or self.sender}: {self.subject}"


@dataclass
class CalendarEvent:
    """Un evento de calendario, ya expandido (si era recurrente)."""

    account: str
    uid: str
    summary: str
    start: datetime
    end: Optional[datetime]
    location: str = ""
    description: str = ""
    attendees: list[str] = field(default_factory=list)
    organizer: str = ""

    def short(self) -> str:
        when = self.start.strftime("%a %d/%m %H:%M")
        loc = f" @ {self.location}" if self.location else ""
        return f"[{self.account}] {when} — {self.summary}{loc}"
