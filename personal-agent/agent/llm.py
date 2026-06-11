"""Capa de IA: triaje, redacción de borradores y preparación de eventos.

Usa el SDK oficial de Anthropic. Por defecto el modelo más capaz (Claude Opus
4.8) con thinking adaptativo. El triaje usa salidas estructuradas para obtener
un veredicto JSON validado; los borradores usan streaming (salida larga).
"""

from __future__ import annotations

import textwrap
from typing import Optional

import anthropic
from pydantic import BaseModel, Field

from .config import Profile, Rules
from .models import CalendarEvent, EmailMessage


# ---- Esquema del veredicto de triaje --------------------------------------

class TriageResult(BaseModel):
    importance: str = Field(description="alta | media | baja | ruido")
    category: str = Field(description="categoría corta en snake_case, ej. confirmacion_reunion")
    requires_response: bool = Field(description="¿espera una respuesta tuya?")
    can_auto_handle: bool = Field(
        description="¿se puede resolver con una respuesta breve y de bajo riesgo?"
    )
    summary: str = Field(description="resumen en 1 frase, en español")
    suggested_action: str = Field(description="qué deberías hacer, en pocas palabras")
    deadline: Optional[str] = Field(
        default=None, description="fecha/plazo si el correo menciona uno, si no null"
    )


class Drafter:
    """Cliente de Claude para todas las tareas del agente."""

    def __init__(self, profile: Profile, rules: Rules):
        self.client = anthropic.Anthropic()
        self.profile = profile
        self.rules = rules

    # -- triaje --------------------------------------------------------------

    def triage(self, msg: EmailMessage) -> TriageResult:
        system = textwrap.dedent(
            f"""\
            Sos el asistente de triaje de correo de {self.profile.display_name}.
            Clasificás cada correo para que no se le pase nada importante y para
            decidir qué se puede responder rápido.

            Pistas de prioridad (no son reglas rígidas, usá tu criterio):
            - Remitentes/dominios importantes: {", ".join(self.rules.vip_senders) or "—"}
            - Palabras que suelen marcar urgencia: {", ".join(self.rules.priority_keywords) or "—"}
            - Categorías que SE PUEDEN responder casi solas: {", ".join(self.rules.auto_handleable_categories) or "—"}

            Criterio:
            - "ruido" = newsletters, promos, notificaciones automáticas. No requieren respuesta.
            - "alta" = de un remitente importante, con plazo, o algo que claramente necesita tu acción pronto.
            - can_auto_handle=true solo si una respuesta breve y de bajo riesgo
              alcanza (confirmar, acusar recibo, dato simple). Ante la duda, false.
            - Respondé en español rioplatense, conciso."""
        )

        user = textwrap.dedent(
            f"""\
            Correo a clasificar (cuenta: {msg.account}):
            De: {msg.sender_name} <{msg.sender}>
            Asunto: {msg.subject}
            Fecha: {msg.date}

            Cuerpo:
            {msg.body_text[:4000]}"""
        )

        response = self.client.messages.parse(
            model=self.profile.models.triage_model,
            max_tokens=2000,
            thinking={"type": "adaptive"},
            output_config={"effort": "low"},
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=TriageResult,
        )
        return response.parsed_output

    # -- redacción de borradores --------------------------------------------

    def draft_reply(
        self,
        msg: EmailMessage,
        triage: TriageResult,
        examples: Optional[list[dict]] = None,
    ) -> str:
        """Redacta un borrador de respuesta que suene como vos."""
        signature = self.profile.signature_for(msg.account)

        examples_block = ""
        if examples:
            shots = []
            for ex in examples:
                shots.append(
                    f"— Llegó: {ex.get('incoming', '')}\n"
                    f"  Vos respondés así:\n{ex.get('final', '')}"
                )
            examples_block = (
                "\nEjemplos de cómo respondés vos (imitá este tono y formato):\n"
                + "\n\n".join(shots)
            )

        system = textwrap.dedent(
            f"""\
            Escribís borradores de respuesta de correo en nombre de
            {self.profile.display_name}. El borrador lo revisa una persona antes
            de enviarse, así que priorizá sonar natural y no inventar datos.

            Cómo escribe {self.profile.display_name}:
            {self.profile.voice or "Cordial, directo, en español."}

            Datos que podés usar sin preguntar:
            {self.profile.quick_facts or "—"}
            {examples_block}

            Reglas:
            - Devolvé SOLO el texto del correo, sin asunto ni encabezados.
            - No inventes compromisos, fechas ni datos que no estén en el hilo o
              en los datos de arriba. Si falta algo, dejá un [corchete] para completar.
            - Cerrá con esta firma exacta:
            {signature or self.profile.display_name}"""
        )

        user = textwrap.dedent(
            f"""\
            Resumen del triaje: {triage.summary}
            Acción sugerida: {triage.suggested_action}

            Correo a responder:
            De: {msg.sender_name} <{msg.sender}>
            Asunto: {msg.subject}

            {msg.body_text[:4000]}

            Redactá la respuesta."""
        )

        with self.client.messages.stream(
            model=self.profile.models.draft_model,
            max_tokens=2000,
            thinking={"type": "adaptive"},
            output_config={"effort": "medium"},
            system=system,
            messages=[{"role": "user", "content": user}],
        ) as stream:
            message = stream.get_final_message()

        return "".join(b.text for b in message.content if b.type == "text").strip()

    # -- preparación de eventos ---------------------------------------------

    def event_prep(
        self, event: CalendarEvent, related: Optional[list[EmailMessage]] = None
    ) -> str:
        related_block = ""
        if related:
            related_block = "\n\nCorreos relacionados:\n" + "\n".join(
                f"- {m.subject}: {m.snippet}" for m in related[:5]
            )

        system = (
            f"Ayudás a {self.profile.display_name} a llegar preparado a sus "
            "reuniones. Sé breve y accionable, en español rioplatense."
        )
        user = textwrap.dedent(
            f"""\
            Evento: {event.summary}
            Cuándo: {event.start} a {event.end}
            Lugar: {event.location or "—"}
            Participantes: {", ".join(event.attendees) or "—"}
            Descripción: {event.description or "—"}{related_block}

            Decime en 2-4 viñetas cómo prepararme: qué llevar/leer, qué decidir,
            y si hay algo pendiente. Si no hace falta preparar nada, decilo en una línea."""
        )

        response = self.client.messages.create(
            model=self.profile.models.brief_model,
            max_tokens=1000,
            thinking={"type": "adaptive"},
            output_config={"effort": "low"},
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in response.content if b.type == "text").strip()
