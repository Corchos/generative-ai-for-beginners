"""Conector de calendario de solo lectura vía URL secreta iCal (.ics).

Cualquier calendario que exponga una URL iCal sirve: Google Calendar (Dirección
secreta en formato iCal), Outlook (publicar calendario), iCloud, etc. Expande
eventos recurrentes dentro de la ventana pedida con `recurring_ical_events`.
"""

from __future__ import annotations

import urllib.request
from datetime import datetime, timedelta
from typing import Iterable

from ..config import AccountConfig
from ..models import CalendarEvent


def _as_datetime(value, tz) -> datetime:
    """Normaliza date/datetime de icalendar a un datetime con tzinfo."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=tz)
    # `date` puro (evento de día completo)
    return datetime(value.year, value.month, value.day, tzinfo=tz)


def fetch_events(
    account: AccountConfig,
    start: datetime,
    end: datetime,
) -> list[CalendarEvent]:
    """Eventos de la cuenta entre `start` y `end` (ambos con tzinfo)."""
    url = account.calendar_ics_url
    if not url:
        return []

    import icalendar
    import recurring_ical_events

    with urllib.request.urlopen(url, timeout=30) as resp:
        raw = resp.read()

    cal = icalendar.Calendar.from_ical(raw)
    tz = start.tzinfo
    occurrences = recurring_ical_events.of(cal).between(start, end)

    events: list[CalendarEvent] = []
    for comp in occurrences:
        try:
            dtstart = _as_datetime(comp.get("DTSTART").dt, tz)
            dtend_field = comp.get("DTEND")
            dtend = _as_datetime(dtend_field.dt, tz) if dtend_field else None
        except Exception:
            continue

        attendees_raw = comp.get("ATTENDEE", [])
        if not isinstance(attendees_raw, list):
            attendees_raw = [attendees_raw]
        attendees = [str(a).replace("mailto:", "") for a in attendees_raw]

        organizer = str(comp.get("ORGANIZER", "")).replace("mailto:", "")

        events.append(
            CalendarEvent(
                account=account.name,
                uid=str(comp.get("UID", "")),
                summary=str(comp.get("SUMMARY", "(sin título)")),
                start=dtstart,
                end=dtend,
                location=str(comp.get("LOCATION", "")),
                description=str(comp.get("DESCRIPTION", "")),
                attendees=attendees,
                organizer=organizer,
            )
        )

    events.sort(key=lambda e: e.start)
    return events


def fetch_all_events(
    accounts: Iterable[AccountConfig],
    start: datetime,
    end: datetime,
) -> list[CalendarEvent]:
    out: list[CalendarEvent] = []
    for acc in accounts:
        if not acc.calendar_ics_url:
            continue
        try:
            out.extend(fetch_events(acc, start, end))
        except Exception as exc:
            print(f"  ! No pude leer el calendario de {acc.label}: {exc}")
    out.sort(key=lambda e: e.start)
    return out
