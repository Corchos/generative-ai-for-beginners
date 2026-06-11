"""Tests de la lógica pura (silenciado, digest, dedupe) sin red ni API."""

from datetime import datetime, timezone

from agent.config import AppConfig, MuteRules, Rules
from agent.digest import build_digest
from agent.llm import TriageResult
from agent.models import EmailMessage
from agent.pipeline import TriagedEmail, _is_muted
from agent.store import Store


def _cfg() -> AppConfig:
    return AppConfig(
        accounts=[{
            "name": "personal", "label": "Personal", "email": "yo@gmail.com",
            "imap": {"host": "h", "username": "yo@gmail.com", "password_env": "X"},
        }],
        rules=Rules(mute=MuteRules(senders=["noreply@"], subjects_contain=["promoción"])),
        profile={"display_name": "Agus", "timezone": "UTC"},
    )


def _email(**kw) -> EmailMessage:
    base = dict(
        account="personal", uid="1", message_id="<a@b>", thread_key="t",
        sender="juan@x.com", sender_name="Juan", to=[], cc=[],
        subject="Hola", date=datetime(2026, 6, 11, tzinfo=timezone.utc),
        snippet="...", body_text="cuerpo",
    )
    base.update(kw)
    return EmailMessage(**base)


def test_mute_by_sender():
    cfg = _cfg()
    assert _is_muted(_email(sender="noreply@news.com"), cfg) is True
    assert _is_muted(_email(sender="juan@x.com"), cfg) is False


def test_mute_by_subject():
    cfg = _cfg()
    assert _is_muted(_email(subject="Gran PROMOCIÓN del día"), cfg) is True


def test_digest_groups_and_counts():
    cfg = _cfg()
    triaged = [
        TriagedEmail(
            _email(subject="Contrato urgente", sender="jefe@x.com", sender_name="Jefe"),
            TriageResult(importance="alta", category="contrato", requires_response=True,
                         can_auto_handle=False, summary="Hay que firmar el contrato.",
                         suggested_action="Revisar y firmar.", deadline="viernes"),
        ),
        TriagedEmail(
            _email(subject="Newsletter"),
            TriageResult(importance="ruido", category="newsletter", requires_response=False,
                         can_auto_handle=False, summary="Boletín semanal.",
                         suggested_action="Ignorar."),
        ),
    ]
    out = build_digest(cfg, triaged, events=[], drafts_made=0)
    assert "Contrato urgente" in out
    assert "1 de prioridad alta" in out
    assert "🔇 Ruido (1)" in out
    assert "plazo: viernes" in out


def test_store_dedupe_and_feedback(tmp_path):
    store = Store(tmp_path / "t.db")
    assert store.already_processed("<a@b>") is False
    store.record_triage("<a@b>", "personal", "Hola", {"importance": "media"})
    assert store.already_processed("<a@b>") is True

    store.add_feedback_example("personal", final="Dale, nos vemos.", category="confirmacion")
    examples = store.recent_examples(account="personal")
    assert examples and examples[0]["final"] == "Dale, nos vemos."
    store.close()
