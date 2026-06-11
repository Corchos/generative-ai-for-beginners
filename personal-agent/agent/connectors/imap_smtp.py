"""Conector de correo universal vía IMAP (lectura) y SMTP (envío opcional).

Funciona con cualquier proveedor estándar: Gmail/Workspace, Outlook/Office365,
Zoho, FastMail, etc. Los borradores se crean *appendeando* el mensaje a la
carpeta de borradores con el flag \\Draft — no se envía nada.
"""

from __future__ import annotations

import email
import imaplib
import smtplib
from email.header import decode_header, make_header
from email.message import EmailMessage as PyEmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from typing import Iterable

from ..config import AccountConfig
from ..models import EmailMessage


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _extract_body_text(msg: email.message.Message) -> str:
    """Devuelve el cuerpo en texto plano; si solo hay HTML, lo aplana grosso modo."""
    plain, html = "", ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            if part.get("Content-Disposition", "").startswith("attachment"):
                continue
            ctype = part.get_content_type()
            try:
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                charset = part.get_content_charset() or "utf-8"
                text = payload.decode(charset, errors="replace")
            except Exception:
                continue
            if ctype == "text/plain":
                plain += text
            elif ctype == "text/html":
                html += text
    else:
        try:
            payload = msg.get_payload(decode=True)
            charset = msg.get_content_charset() or "utf-8"
            plain = payload.decode(charset, errors="replace") if payload else ""
        except Exception:
            plain = ""

    if plain.strip():
        return plain.strip()
    if html.strip():
        # Aplanado mínimo de HTML para no arrastrar dependencias pesadas.
        import re

        text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", html)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = re.sub(r"\s+\n", "\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        return text.strip()
    return ""


class EmailConnector:
    """Sesión IMAP/SMTP sobre una cuenta. Usar como context manager."""

    def __init__(self, account: AccountConfig):
        self.account = account
        self._imap: imaplib.IMAP4_SSL | None = None

    def __enter__(self) -> "EmailConnector":
        self._imap = imaplib.IMAP4_SSL(self.account.imap.host, self.account.imap.port)
        self._imap.login(self.account.imap.username, self.account.imap.password)
        return self

    def __exit__(self, *exc) -> None:
        if self._imap is not None:
            try:
                self._imap.logout()
            except Exception:
                pass

    # -- lectura -------------------------------------------------------------

    def fetch_unread(self, folder: str = "INBOX", limit: int = 40) -> list[EmailMessage]:
        """Trae los correos NO leídos más recientes de `folder`.

        No marca nada como leído (usa BODY.PEEK), así que es seguro correrlo
        cuantas veces quieras.
        """
        assert self._imap is not None
        self._imap.select(folder, readonly=True)
        typ, data = self._imap.search(None, "UNSEEN")
        if typ != "OK" or not data or not data[0]:
            return []
        uids = data[0].split()
        uids = uids[-limit:]  # los más recientes

        messages: list[EmailMessage] = []
        for uid in reversed(uids):  # más nuevo primero
            typ, msg_data = self._imap.fetch(uid, "(BODY.PEEK[])")
            if typ != "OK" or not msg_data or not msg_data[0]:
                continue
            raw = msg_data[0][1]
            messages.append(self._parse(uid.decode(), raw))
        return messages

    def _parse(self, uid: str, raw: bytes) -> EmailMessage:
        msg = email.message_from_bytes(raw)
        from_name, from_addr = _split_addr(_decode(msg.get("From")))
        to = [a for _, a in getaddresses([_decode(msg.get("To", ""))]) if a]
        cc = [a for _, a in getaddresses([_decode(msg.get("Cc", ""))]) if a]
        subject = _decode(msg.get("Subject"))
        message_id = (msg.get("Message-ID") or f"{self.account.name}:{uid}").strip()

        try:
            date = parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else None
        except Exception:
            date = None

        body = _extract_body_text(msg)
        snippet = " ".join(body.split())[:280]

        # Clave de hilo: References primero, si no el asunto normalizado.
        refs = (msg.get("References") or msg.get("In-Reply-To") or "").split()
        thread_key = refs[0] if refs else _normalize_subject(subject)

        return EmailMessage(
            account=self.account.name,
            uid=uid,
            message_id=message_id,
            thread_key=thread_key,
            sender=from_addr,
            sender_name=from_name,
            to=to,
            cc=cc,
            subject=subject,
            date=date,
            snippet=snippet,
            body_text=body,
        )

    # -- borradores ----------------------------------------------------------

    def save_draft(self, original: EmailMessage, reply_text: str) -> None:
        """Crea un borrador de respuesta a `original` en la carpeta de borradores."""
        assert self._imap is not None
        draft = PyEmailMessage()
        draft["From"] = self.account.email
        draft["To"] = original.sender
        subj = original.subject or ""
        if not subj.lower().startswith("re:"):
            subj = f"Re: {subj}"
        draft["Subject"] = subj
        if original.message_id:
            draft["In-Reply-To"] = original.message_id
            draft["References"] = original.message_id
        draft.set_content(reply_text)

        self._imap.append(
            self.account.drafts_folder,
            "(\\Draft)",
            imaplib.Time2Internaldate(__import__("time").time()),
            draft.as_bytes(),
        )

    # -- envío (opcional, desactivado por defecto) ---------------------------

    def send(self, original: EmailMessage, reply_text: str) -> None:
        """Envía una respuesta de verdad. Solo se usa en modo auto-envío."""
        if self.account.smtp is None:
            raise RuntimeError(f"La cuenta {self.account.name} no tiene SMTP configurado.")
        reply = PyEmailMessage()
        reply["From"] = self.account.email
        reply["To"] = original.sender
        subj = original.subject or ""
        if not subj.lower().startswith("re:"):
            subj = f"Re: {subj}"
        reply["Subject"] = subj
        if original.message_id:
            reply["In-Reply-To"] = original.message_id
            reply["References"] = original.message_id
        reply.set_content(reply_text)

        smtp = self.account.smtp
        with smtplib.SMTP(smtp.host, smtp.port) as server:
            server.starttls()
            server.login(smtp.username, smtp.password)
            server.send_message(reply)


def _split_addr(value: str) -> tuple[str, str]:
    pairs = getaddresses([value])
    if pairs:
        name, addr = pairs[0]
        return name, addr
    return "", value


def _normalize_subject(subject: str) -> str:
    import re

    s = subject.lower().strip()
    s = re.sub(r"^(re|rv|fwd|fw)\s*:\s*", "", s)
    return s or "(sin asunto)"


def fetch_all_unread(
    accounts: Iterable[AccountConfig], limit_per_account: int = 40
) -> list[EmailMessage]:
    """Recorre todas las cuentas y junta sus correos no leídos."""
    out: list[EmailMessage] = []
    for acc in accounts:
        try:
            with EmailConnector(acc) as conn:
                out.extend(conn.fetch_unread(limit=limit_per_account))
        except Exception as exc:  # una cuenta caída no debe tumbar al resto
            print(f"  ! No pude leer {acc.label} ({acc.name}): {exc}")
    return out
