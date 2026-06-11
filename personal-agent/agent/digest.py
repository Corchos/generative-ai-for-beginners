"""Arma el resumen (digest) en Markdown para leer de un vistazo."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .config import AppConfig
from .models import CalendarEvent
from .pipeline import TriagedEmail

_BADGE = {"alta": "🔴", "media": "🟡", "baja": "⚪", "ruido": "🔇"}


def build_digest(
    cfg: AppConfig,
    triaged: list[TriagedEmail],
    events: list[tuple[CalendarEvent, str]],
    drafts_made: int = 0,
) -> str:
    tz = ZoneInfo(cfg.profile.timezone)
    now = datetime.now(tz).strftime("%A %d/%m %H:%M")

    lines: list[str] = []
    lines.append(f"# Resumen para {cfg.profile.display_name} — {now}\n")

    actionable = [t for t in triaged if t.triage.importance != "ruido"]
    high = [t for t in actionable if t.triage.importance == "alta"]
    needs_reply = [t for t in actionable if t.triage.requires_response]

    lines.append(
        f"**{len(triaged)} correos nuevos** · {len(high)} de prioridad alta · "
        f"{len(needs_reply)} esperan respuesta · {drafts_made} borradores listos\n"
    )

    # --- Lo importante primero ---------------------------------------------
    if actionable:
        lines.append("## 📥 Correos a mirar\n")
        for t in actionable:
            m, tr = t.email, t.triage
            badge = _BADGE.get(tr.importance, "•")
            flags = []
            if tr.requires_response:
                flags.append("responder")
            if tr.can_auto_handle:
                flags.append("borrador listo")
            if tr.deadline:
                flags.append(f"plazo: {tr.deadline}")
            flag_str = f" _({', '.join(flags)})_" if flags else ""
            lines.append(
                f"- {badge} **[{m.account}]** {m.sender_name or m.sender} — "
                f"{m.subject}{flag_str}\n"
                f"  - {tr.summary}\n"
                f"  - 👉 {tr.suggested_action}"
            )
        lines.append("")

    # --- Ruido (colapsado) --------------------------------------------------
    noise = [t for t in triaged if t.triage.importance == "ruido"]
    if noise:
        lines.append(f"## 🔇 Ruido ({len(noise)})\n")
        lines.append(
            ", ".join(sorted({t.email.sender_name or t.email.sender for t in noise}))
        )
        lines.append("")

    # --- Agenda -------------------------------------------------------------
    lines.append("## 📅 Agenda\n")
    if not events:
        lines.append("_Sin eventos próximos (o no hay calendarios configurados)._\n")
    else:
        for ev, prep in events:
            when = ev.start.astimezone(tz).strftime("%a %d/%m %H:%M")
            loc = f" · {ev.location}" if ev.location else ""
            lines.append(f"- **{when}** — {ev.summary}{loc} _[{ev.account}]_")
            if prep:
                for prep_line in prep.splitlines():
                    if prep_line.strip():
                        lines.append(f"  - {prep_line.strip().lstrip('-• ')}")
        lines.append("")

    return "\n".join(lines)
