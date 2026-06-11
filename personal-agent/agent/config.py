"""Carga y validación de la configuración (YAML + variables de entorno)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator


class ImapConfig(BaseModel):
    host: str
    port: int = 993
    username: str
    password_env: str

    @property
    def password(self) -> str:
        pwd = os.environ.get(self.password_env, "")
        if not pwd:
            raise RuntimeError(
                f"Falta la variable de entorno {self.password_env} "
                f"(contraseña IMAP de {self.username}). Revisá tu .env."
            )
        return pwd


class SmtpConfig(BaseModel):
    host: str
    port: int = 587
    username: str
    password_env: str

    @property
    def password(self) -> str:
        pwd = os.environ.get(self.password_env, "")
        if not pwd:
            raise RuntimeError(
                f"Falta la variable de entorno {self.password_env} "
                f"(contraseña SMTP de {self.username}). Revisá tu .env."
            )
        return pwd


class AccountConfig(BaseModel):
    name: str
    label: str
    email: str
    imap: ImapConfig
    smtp: Optional[SmtpConfig] = None
    drafts_folder: str = "Drafts"
    calendar_ics_env: Optional[str] = None

    @property
    def calendar_ics_url(self) -> Optional[str]:
        if not self.calendar_ics_env:
            return None
        return os.environ.get(self.calendar_ics_env) or None


class MuteRules(BaseModel):
    senders: list[str] = Field(default_factory=list)
    subjects_contain: list[str] = Field(default_factory=list)


class Rules(BaseModel):
    vip_senders: list[str] = Field(default_factory=list)
    priority_keywords: list[str] = Field(default_factory=list)
    auto_handleable_categories: list[str] = Field(default_factory=list)
    mute: MuteRules = Field(default_factory=MuteRules)
    max_unread_per_account: int = 40


class WorkingHours(BaseModel):
    start: str = "09:00"
    end: str = "18:00"
    workdays: list[str] = Field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri"])


class Models(BaseModel):
    triage_model: str = "claude-opus-4-8"
    draft_model: str = "claude-opus-4-8"
    brief_model: str = "claude-opus-4-8"


class Profile(BaseModel):
    display_name: str
    timezone: str = "UTC"
    working_hours: WorkingHours = Field(default_factory=WorkingHours)
    voice: str = ""
    signatures: dict[str, str] = Field(default_factory=dict)
    quick_facts: str = ""
    models: Models = Field(default_factory=Models)

    def signature_for(self, account_name: str) -> str:
        return self.signatures.get(account_name, "").strip()


class AppConfig(BaseModel):
    accounts: list[AccountConfig]
    rules: Rules
    profile: Profile

    @field_validator("accounts")
    @classmethod
    def _unique_names(cls, accounts: list[AccountConfig]) -> list[AccountConfig]:
        names = [a.name for a in accounts]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"Nombres de cuenta duplicados en accounts.yaml: {dupes}")
        return accounts

    def account(self, name: str) -> AccountConfig:
        for a in self.accounts:
            if a.name == name:
                return a
        raise KeyError(f"No existe la cuenta '{name}' en la configuración.")


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(
            f"No encuentro {path}. Copiá el archivo .example correspondiente "
            f"y completalo (ver README)."
        )
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_config(config_dir: str | Path = "config") -> AppConfig:
    """Carga accounts.yaml, rules.yaml y profile.yaml desde `config_dir`.

    También carga el archivo .env (si existe) para que las contraseñas y la
    clave de la API queden disponibles como variables de entorno.
    """
    load_dotenv()  # busca .env en el cwd o por encima; silencioso si no hay
    cfg = Path(config_dir)
    accounts_raw = _read_yaml(cfg / "accounts.yaml")
    rules_raw = _read_yaml(cfg / "rules.yaml")
    profile_raw = _read_yaml(cfg / "profile.yaml")

    return AppConfig(
        accounts=accounts_raw.get("accounts", []),
        rules=Rules(**rules_raw),
        profile=Profile(**profile_raw),
    )
