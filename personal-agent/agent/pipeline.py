"""Orquestación de alto nivel: triaje, borradores, agenda y digest.

Cada función es independiente y recibe lo que necesita, así son fáciles de
probar y de combinar desde la CLI.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import AppConfig
from .connectors.ics_calendar import fetch_all_events
from .connectors.imap_smtp import EmailConnector, fetch_all_unread
from .llm import Drafter, TriageResult
from .models import CalendarEvent, EmailMessage
from .store import Store

_ORDER = {"alta": 0, "media": 1, "baja": 2, "ruido": 3}


@dataclass
class TriagedEmail:
    email: EmailMessage
    triage: TriageResult


def _is_muted(msg: EmailMessage, cfg: AppConfig) -> bool:
    mute = cfg.rules.mute
    sender = msg.sender.lower()
    if any(s.lower() in sender for s in mute.senders):
        return True
    subject = msg.subject.lower()
    if any(s.lower() in subject for s in mute.subjects_contain):
        return True
    return False


def triage_inbox(
    cfg: AppConfig, store: Store, drafter: Drafter, include_seen: bool = False
) -> list[TriagedEmail]:
    """Lee no leídos de todas las cuentas y los clasifica (saltando los ya vistos)."""
    emails = fetch_all_unread(cfg.accounts, cfg.rules.max_unread_per_account)
    results: list[TriagedEmail] = []

    for msg in emails:
        if not include_seen and store.already_processed(msg.message_id):
            continue
        if _is_muted(msg, cfg):
            triage = TriageResult(
                importance="ruido",
                category="silenciado",
                requires_response=False,
                can_auto_handle=False,
                summary="Coincide con una regla de silenciado.",
                suggested_action="Ignorar / archivar.",
            )
        else:
            triage = drafter.triage(msg)

        store.record_triage(
            msg.message_id, msg.account, msg.subject, triage.model_dump()
        )
        results.append(TriagedEmail(email=msg, triage=triage))

    def _sort_key(t: TriagedEmail) -> tuple[int, float]:
        # Más nuevo primero dentro de cada nivel de importancia. Usamos epoch
        # para evitar comparar datetimes naive vs aware (correos sin Date válido).
        ts = t.email.date.timestamp() if t.email.date else 0.0
        return (_ORDER.get(t.triage.importance, 9), -ts)

    results.sort(key=_sort_key)
    return results


def make_drafts(
    cfg: AppConfig,
    store: Store,
    drafter: Drafter,
    triaged: list[TriagedEmail],
    auto_handle_only: bool = False,
) -> list[tuple[EmailMessage, str]]:
    """Genera borradores y los guarda en la carpeta de borradores de cada cuenta.

    Por defecto draftea todo lo que requiere respuesta. Con `auto_handle_only`
    se limita a lo que el triaje marcó como resoluble sin demasiada intervención.
    """
    drafts: list[tuple[EmailMessage, str]] = []

    # Agrupar por cuenta para reusar la conexión IMAP.
    by_account: dict[str, list[TriagedEmail]] = {}
    for t in triaged:
        if t.triage.importance == "ruido" or not t.triage.requires_response:
            continue
        if auto_handle_only and not t.triage.can_auto_handle:
            continue
        by_account.setdefault(t.email.account, []).append(t)

    for account_name, items in by_account.items():
        account = cfg.account(account_name)
        try:
            with EmailConnector(account) as conn:
                for t in items:
                    examples = store.recent_examples(account=account_name)
                    text = drafter.draft_reply(t.email, t.triage, examples)
                    conn.save_draft(t.email, text)
                    store.mark_draft_saved(t.email.message_id)
                    drafts.append((t.email, text))
        except Exception as exc:
            print(f"  ! No pude guardar borradores en {account.label}: {exc}")

    return drafts


def calendar_brief(
    cfg: AppConfig, drafter: Drafter, days: int = 2, with_prep: bool = True
) -> list[tuple[CalendarEvent, str]]:
    """Eventos de los próximos `days` días, con sugerencia de preparación."""
    tz = ZoneInfo(cfg.profile.timezone)
    now = datetime.now(tz)
    end = now + timedelta(days=days)
    events = fetch_all_events(cfg.accounts, now, end)

    out: list[tuple[CalendarEvent, str]] = []
    for ev in events:
        prep = drafter.event_prep(ev) if with_prep else ""
        out.append((ev, prep))
    return out
