"""Tests de carga de configuración y validación (no requieren red ni API)."""

import os
from pathlib import Path

import pytest
import yaml

from agent.config import AppConfig, load_config


def _write(dirpath: Path, name: str, data: dict) -> None:
    (dirpath / name).write_text(yaml.safe_dump(data), encoding="utf-8")


def _base_accounts():
    return {
        "accounts": [
            {
                "name": "personal",
                "label": "Personal",
                "email": "yo@gmail.com",
                "imap": {"host": "imap.gmail.com", "username": "yo@gmail.com",
                         "password_env": "P_IMAP"},
            }
        ]
    }


def test_load_config_ok(tmp_path):
    _write(tmp_path, "accounts.yaml", _base_accounts())
    _write(tmp_path, "rules.yaml", {"vip_senders": ["jefe@x.com"], "max_unread_per_account": 10})
    _write(tmp_path, "profile.yaml", {"display_name": "Agus", "timezone": "America/Argentina/Buenos_Aires"})

    cfg = load_config(tmp_path)
    assert isinstance(cfg, AppConfig)
    assert cfg.account("personal").email == "yo@gmail.com"
    assert cfg.rules.max_unread_per_account == 10
    assert cfg.profile.models.draft_model == "claude-opus-4-8"  # default


def test_duplicate_account_names_rejected(tmp_path):
    accounts = _base_accounts()
    accounts["accounts"].append(dict(accounts["accounts"][0]))
    _write(tmp_path, "accounts.yaml", accounts)
    _write(tmp_path, "rules.yaml", {})
    _write(tmp_path, "profile.yaml", {"display_name": "Agus"})

    with pytest.raises(Exception):
        load_config(tmp_path)


def test_password_requires_env(tmp_path, monkeypatch):
    _write(tmp_path, "accounts.yaml", _base_accounts())
    _write(tmp_path, "rules.yaml", {})
    _write(tmp_path, "profile.yaml", {"display_name": "Agus"})

    cfg = load_config(tmp_path)
    monkeypatch.delenv("P_IMAP", raising=False)
    with pytest.raises(RuntimeError):
        _ = cfg.account("personal").imap.password

    monkeypatch.setenv("P_IMAP", "secreto")
    assert cfg.account("personal").imap.password == "secreto"


def test_missing_file_message(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path)
